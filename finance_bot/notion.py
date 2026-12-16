"""Notion schemas and storage. Amounts are converted to cents when read."""

import json
import time
from datetime import date
from decimal import Decimal
from urllib.parse import urlencode

from .api import ApiError, request_json
from .domain import BRANCHES, OWE, OWED, REPAYMENT, SALARY, Debt, Entry, InputError, Work

LEDGER, WORK, DEBTS = "Kirim va chiqimlar", "Ish hisobotlari", "Qarzlar"
NAME, DAY, KEY = "Nomi", "Sana", "Bot kaliti"
TOTAL, EXPECTED, SAME_DAY = "Summa", "Olish kerak", "O‘sha kuni olingan"
PAID, DUE, STATUS = "Olingan", "Qoldiq", "To‘lov holati"
WORK_LINK, DEBT_LINK = "Ish kuni", "Qarz"
KIND, CATEGORY, NOTE = "Tur", "Toifa", "Izoh"
DIRECTION, OPENING, RAW = "Yo‘nalish", "Boshlang‘ich qoldiq", "Asl hisobot"


def select_options(*names):
    return {"select": {"options": [{"name": name} for name in names]}}


CURRENCY = {"number": {"format": "euro"}}
BASE = {NAME: {"title": {}}, DAY: {"date": {}}, KEY: {"rich_text": {}}}
SCHEMAS = {
    LEDGER: {**BASE, TOTAL: CURRENCY, KIND: select_options("Kirim", "Chiqim", "Ish haqi", "Qarz to‘lovi"),
             CATEGORY: {"rich_text": {}}, NOTE: {"rich_text": {}}},
    WORK: {**BASE, "Filial": select_options(*BRANCHES), "Nal": CURRENCY, "Karta": CURRENCY,
           "Kopa": CURRENCY, EXPECTED: CURRENCY, SAME_DAY: CURRENCY, RAW: {"rich_text": {}}},
    DEBTS: {**BASE, DIRECTION: select_options(OWE, OWED), TOTAL: CURRENCY, OPENING: {"checkbox": {}}},
}


def rich(text):
    return [{"type": "text", "text": {"content": text[index:index + 1800]}}
            for index in range(0, len(text), 1800)]


def plain(parts):
    return "".join(part.get("plain_text", part.get("text", {}).get("content", "")) for part in parts)


def formula(expression):
    return {"formula": {"expression": expression}}


def ref(name):
    return f"prop({json.dumps(name, ensure_ascii=False)})"


def unique(rows, label):
    if len(rows) > 1:
        raise InputError(f"Notion’da «{label}» uchun bir nechta yozuv bor. Ularni tekshiring.")
    return rows[0] if rows else None


class Notion:
    def __init__(self, token, parent, state):
        self.headers = {"Authorization": f"Bearer {token}", "Notion-Version": "2026-03-11"}
        self.parent = parent
        self.state = state
        self.sources = {}
        self.last_call = 0

    def call(self, method, path, body=None):
        time.sleep(max(0, 0.35 - (time.monotonic() - self.last_call)))
        self.last_call = time.monotonic()
        return request_json("Notion", "https://api.notion.com/v1" + path, method, body, self.headers)

    def pages(self, path, body=None):
        query = {"page_size": 100, **(body or {})}
        while True:
            result = (self.call("GET", path + "?" + urlencode(query)) if body is None
                      else self.call("POST", path, query))
            yield from result["results"]
            if not result["has_more"]:
                break
            query["start_cursor"] = result["next_cursor"]

    def setup(self):
        children = list(self.pages(f"/blocks/{self.parent}/children"))
        for title, properties in SCHEMAS.items():
            existing = unique([block for block in children if block["type"] == "child_database"
                               and block["child_database"]["title"] == title], title)
            if existing:
                database = self.call("GET", f"/databases/{existing['id']}")
                self.state.delete(f"create:database:{title}")
            else:
                database = self.create_once(f"database:{title}", "/databases", {
                    "parent": {"type": "page_id", "page_id": self.parent},
                    "title": rich(title),
                    "initial_data_source": {"properties": properties},
                })
            source = unique(database["data_sources"], title)
            if not source:
                raise RuntimeError(f"«{title}» bazasida ma’lumot manbasi bo‘lishi kerak.")
            self.sources[title] = source["id"]
            self.ensure_fields(title, properties)

        for column, target in ((WORK_LINK, WORK), (DEBT_LINK, DEBTS)):
            ledger = self.ensure_fields(LEDGER, {column: {"relation": {
                "data_source_id": self.sources[target], "type": "dual_property", "dual_property": {},
            }}})
            relation = ledger[column]["relation"]
            if relation["data_source_id"].replace("-", "") != self.sources[target].replace("-", ""):
                raise RuntimeError(f"«{column}» boshqa Notion bazasiga bog‘langan.")
            reverse = relation.get("dual_property", {}).get("synced_property_name")
            if not reverse:
                raise RuntimeError(f"«{column}» Notion’da ikki tomonlama bog‘lanish bo‘lishi kerak.")
            linked_paid = f"{ref(reverse)}.map(current.{ref(TOTAL)}).sum()"
            if target == WORK:
                paid = f"{ref(SAME_DAY)} + {linked_paid}"
                due = f"{ref(EXPECTED)} - {ref(PAID)}"
                status = (f'if({ref(DUE)} == 0, "Money get", '
                          f'if({ref(PAID)} > 0, "Partially paid", "Money not get"))')
            else:
                paid = linked_paid
                due = f"{ref(TOTAL)} - {ref(PAID)}"
                status = f'if({ref(DUE)} == 0, "Yopilgan", "Ochiq")'
            self.ensure_fields(target, {PAID: formula(f"round(({paid}) * 100) / 100")})
            self.ensure_fields(target, {DUE: formula(f"max(0, round(({due}) * 100) / 100)")})
            self.ensure_fields(target, {STATUS: formula(status)})

    def ensure_fields(self, title, fields):
        path = f"/data_sources/{self.sources[title]}"
        existing = self.call("GET", path)["properties"]
        missing = {}
        for name, spec in fields.items():
            if name not in existing:
                missing[name] = spec
            elif existing[name]["type"] not in spec:
                raise RuntimeError(f"«{title}» bazasida «{name}» ustunining turi mos emas.")
        if missing:
            return self.call("PATCH", path, {"properties": missing})["properties"]
        return existing

    def query(self, source, condition=None):
        path = f"/data_sources/{self.sources[source]}/query"
        return list(self.pages(path, {"filter": condition} if condition else {}))

    def snapshot(self, before=None):
        condition = {"property": DAY, "date": {"before": before.isoformat()}} if before else None
        return ([self.decode_work(row) for row in self.query(WORK, condition)],
                [self.decode_debt(row) for row in self.query(DEBTS, condition)],
                [self.decode_entry(row) for row in self.query(LEDGER, condition)])

    def work_snapshot(self, before):
        condition = {"property": DAY, "date": {"before": before.isoformat()}}
        return ([self.decode_work(row) for row in self.query(WORK, condition)],
                [self.decode_entry(row) for row in self.query(LEDGER, {"and": [
                    condition, {"property": KIND, "select": {"equals": SALARY}},
                ]})])

    def debt_snapshot(self):
        return ([self.decode_debt(row) for row in self.query(DEBTS)],
                [self.decode_entry(row) for row in self.query(
                    LEDGER, {"property": KIND, "select": {"equals": REPAYMENT}})])

    def debt_by_id(self, identifier):
        try:
            row = self.call("GET", f"/pages/{identifier}")
        except ApiError as error:
            if error.status == 404:
                raise InputError("Qarz topilmadi.") from None
            raise
        if (row.get("in_trash") or row.get("archived")
                or row["parent"].get("data_source_id") != self.sources[DEBTS]):
            raise InputError("Qarz topilmadi.")
        return self.decode_debt(row)

    def work_on(self, day):
        rows = self.query(WORK, {"property": DAY, "date": {"equals": day}})
        row = unique(rows, day)
        return self.decode_work(row) if row else None

    def payments(self, relation, page_id):
        return [self.decode_entry(row) for row in self.query(
            LEDGER, {"property": relation, "relation": {"contains": page_id}})]

    def create_once(self, key, path, body):
        pending = f"create:{key}"
        if self.state.get(pending):
            raise InputError(f"Oldingi yozuv yuborilgan bo‘lishi mumkin. Notion’ni tekshirib, "
                             f"shu tugmani yana bosing. Yozuv kaliti: {key}.")
        self.state.put(pending, True)
        try:
            result = self.call("POST", path, body)
        except ApiError as error:
            if not error.uncertain:
                self.state.delete(pending)
            raise
        # The caller clears the marker only after it has recorded the returned ID
        # or can recover the created object from Notion.
        return result

    def find_page(self, source, key):
        rows = self.query(source, {"property": KEY, "rich_text": {"equals": key}})
        return unique(rows, key)

    def create_page(self, source, key, properties):
        row = self.find_page(source, key)
        if not row:
            row = self.create_once(key, "/pages", {
                "parent": {"type": "data_source_id", "data_source_id": self.sources[source]},
                "properties": {**properties, KEY: {"rich_text": rich(key)}},
            })
        return row

    def save_work(self, key, draft, existing):
        properties = {
            NAME: {"title": rich(f"{draft['day']} · {draft['branch']}")},
            DAY: {"date": {"start": draft["day"]}}, "Filial": {"select": {"name": draft["branch"]}},
            RAW: {"rich_text": rich(draft["raw"])},
        }
        for field, attr in (("Nal", "nal"), ("Karta", "karta"), ("Kopa", "kopa"),
                            (EXPECTED, "expected"), (SAME_DAY, "received")):
            properties[field] = {"number": draft[attr] / 100}
        if existing:
            return self.call("PATCH", f"/pages/{existing.id}", {
                "properties": {**properties, KEY: {"rich_text": rich(key)}},
            })
        return self.create_page(WORK, key, properties)

    def save_debt(self, key, draft):
        return self.create_page(DEBTS, key, {
            NAME: {"title": rich(draft["person"])}, DAY: {"date": {"start": draft["day"]}},
            DIRECTION: {"select": {"name": draft["direction"]}},
            TOTAL: {"number": draft["amount"] / 100}, OPENING: {"checkbox": draft["opening"]},
        })

    def save_entry(self, key, draft):
        properties = {
            NAME: {"title": rich(draft["note"] or draft["kind"])},
            DAY: {"date": {"start": draft["day"]}}, KIND: {"select": {"name": draft["kind"]}},
            TOTAL: {"number": draft["amount"] / 100},
            NOTE: {"rich_text": rich(draft["note"])},
            CATEGORY: {"rich_text": rich(draft.get("category", ""))},
        }
        for field, target in ((WORK_LINK, "work"), (DEBT_LINK, "debt")):
            if draft.get(target):
                properties[field] = {"relation": [{"id": draft[target]}]}
        return self.create_page(LEDGER, key, properties)

    @staticmethod
    def decode_work(row):
        fields = row["properties"]
        return Work(row["id"], get_day(fields), fields["Filial"]["select"]["name"],
                    get_amount(fields, "Nal"), get_amount(fields, "Karta"), get_amount(fields, "Kopa"),
                    get_amount(fields, EXPECTED), get_amount(fields, SAME_DAY), plain(fields[KEY]["rich_text"]))

    @staticmethod
    def decode_debt(row):
        fields = row["properties"]
        return Debt(row["id"], get_day(fields), plain(fields[NAME]["title"]),
                    fields[DIRECTION]["select"]["name"], get_amount(fields, TOTAL),
                    fields[OPENING]["checkbox"])

    @staticmethod
    def decode_entry(row):
        fields = row["properties"]
        links = [(fields[name]["relation"] or [{"id": ""}])[0]["id"] for name in (WORK_LINK, DEBT_LINK)]
        return Entry(get_day(fields), get_amount(fields, TOTAL), fields[KIND]["select"]["name"],
                     plain(fields[NOTE]["rich_text"]), plain(fields[CATEGORY]["rich_text"]), *links)


def get_day(fields):
    return date.fromisoformat(fields[DAY]["date"]["start"])


def get_amount(fields, name):
    return int(round(Decimal(str(fields[name]["number"])) * 100))
