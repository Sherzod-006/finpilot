import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch

from finance_bot.api import ApiError
from finance_bot.bot import Bot, schedule_keys
from finance_bot.domain import (
    BRANCHES, EXPENSE, INCOME, OWE, OWED, REPAYMENT, RIGA, SALARY, Debt, Entry,
    InputError, Work, monthly_summary, parse_entry, parse_work, payment_status,
)
from finance_bot.notion import DEBTS, DEBT_LINK, KEY, LEDGER, SCHEMAS, STATUS, WORK, WORK_LINK, Notion, plain
from finance_bot.storage import State

DEC15 = date(2026, 12, 15)
JAN3 = date(2027, 1, 3)
TODAY = date(2027, 1, 20)
REPORT = "15/12/2026\nNal 165\nKarta 69,35\nKopa 234,35\nSherzod 50-30"


class DomainTests(unittest.TestCase):
    def test_branches_and_totals(self):
        for alias, branch in zip(("imanta", "agenskalns", "plavnieki"), BRANCHES):
            for text in (f"{REPORT}\nFilial {alias}", REPORT.replace("15/12/2026", f"15/12/2026 {alias}")):
                with self.subTest(alias=alias, text=text):
                    work = parse_work(text, TODAY)
                    self.assertEqual((work["branch"], work["kopa"], work["received"]), (branch, 23435, 3000))
        self.assertEqual(parse_work(REPORT, TODAY)["branch"], "")
        self.assertEqual(parse_work(REPORT + "\nimanta va plavnieki", TODAY)["branch"], "")
        with self.assertRaisesRegex(InputError, "Farq"):
            parse_work(REPORT.replace("234,35", "235,35"), TODAY)

    def test_three_statuses(self):
        for text, paid, status in (
                ("50", 0, "Money not get"),
                ("50-30", 3000, "Partially paid"),
                ("50-50", 5000, "Money get")):
            work = parse_work(REPORT.replace("50-30", text), TODAY)
            self.assertEqual(work["received"], paid)
            self.assertEqual(payment_status(work["expected"], paid), status)

    def test_decimal_and_expense_categories(self):
        expense = parse_entry("15/12/2026 12,50 taksi", EXPENSE, TODAY)
        self.assertEqual((expense["amount"], expense["category"], expense["day"]),
                         (1250, "Transport", "2026-12-15"))
        self.assertEqual(parse_entry("0,10 kitob", EXPENSE, TODAY)["category"], "Boshqa")
        with self.assertRaises(InputError):
            parse_entry("2027-01-21 100 sovg‘a", INCOME, TODAY)

    def test_month_cutoffs_for_salary_and_debts(self):
        work = [Work("w", DEC15, "Imanta", 16500, 6935, 23435, 5000, 3000)]
        debts = [Debt("a", DEC15, "Ali", OWE, 10000, False),
                 Debt("b", DEC15, "Vali", OWED, 5000, False),
                 Debt("c", DEC15, "Olim", OWE, 1000, True)]
        entries = [
            Entry(DEC15, 1250, EXPENSE, category="Transport"),
            Entry(JAN3, 2000, SALARY, work="w"),
            Entry(JAN3, 3000, REPAYMENT, debt="a"),
            Entry(JAN3, 5000, REPAYMENT, debt="b"),
        ]
        dec = monthly_summary("2026-12", work, debts, entries)
        jan = monthly_summary("2027-01", work, debts, entries)
        self.assertIn("Olingan daromad 30,00 EUR", dec)
        self.assertIn("To‘lanmagan ish haqi".lower(), dec)
        self.assertIn("Oy yakunida to‘lanmagan ish haqi 20,00 EUR", dec)
        self.assertIn("Kelgan 100,00 EUR · Ketgan 50,00 EUR", dec)
        self.assertIn("Oy yakunida men qarzdorman 110,00 EUR", dec)
        self.assertIn("Olingan daromad 20,00 EUR", jan)
        self.assertIn("Kelgan 50,00 EUR · Ketgan 30,00 EUR", jan)
        self.assertIn("Sof pul harakati 40,00 EUR", jan)
        self.assertIn("Oy yakunida to‘lanmagan ish haqi 0,00 EUR", jan)
        self.assertIn("Oy yakunida men qarzdorman 80,00 EUR", jan)
        self.assertIn("Oy yakunida menga qarzdorlar 0,00 EUR", jan)

    def test_riga_schedule(self):
        started = datetime(2026, 12, 15, 12, tzinfo=RIGA)
        current = datetime(2027, 1, 4, 19, tzinfo=RIGA)
        self.assertEqual(list(schedule_keys(started, current)), [
            ("monthly:2026-12", "2026-12"), ("weekly:2027-01-04", None)])
        current = datetime(2027, 1, 1, 8, 59, tzinfo=RIGA)
        self.assertNotIn(("monthly:2026-12", "2026-12"), list(schedule_keys(started, current)))


class FakeTelegram:
    owner = 42

    def __init__(self):
        self.sent = []
        self.failure = None

    def send(self, message, markup=None):
        self.sent.append((message, markup))
        if self.failure:
            failure, self.failure = self.failure, None
            raise failure

    def answer(self, callback_id):
        pass


class FakeNotion:
    def __init__(self):
        self.saved = {}
        self.work = None
        self.entries = []
        self.debts = []
        self.after_write_failure = False

    def work_on(self, day):
        return self.work if self.work and self.work.day.isoformat() == day else None

    def find_page(self, source, key):
        return self.saved.get(key)

    def save_work(self, key, work, existing):
        self.saved[key] = work
        self.work = Work("work-1", date.fromisoformat(work["day"]), work["branch"], work["nal"],
                         work["karta"], work["kopa"], work["expected"], work["received"], key)

    def save_entry(self, key, draft):
        self.saved[key] = draft
        self.entries.append(Entry(date.fromisoformat(draft["day"]), draft["amount"], draft["kind"],
                                  work=draft.get("work", ""), debt=draft.get("debt", "")))
        if self.after_write_failure:
            raise ApiError("Notion", 502)

    def save_debt(self, key, draft):
        self.saved[key] = draft
        self.debts.append(Debt(f"debt-{key}", date.fromisoformat(draft["day"]), draft["person"],
                               draft["direction"], draft["amount"], draft["opening"]))

    def debt_snapshot(self):
        return self.debts, self.entries

    def debt_by_id(self, identifier):
        return next(debt for debt in self.debts if debt.id == identifier)

    def payments(self, relation, identifier):
        return [entry for entry in self.entries if identifier in (entry.work, entry.debt)]


class ConversationTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "state.sqlite3"
        self.state = State(self.path)
        self.addCleanup(lambda: self.state.close())
        self.telegram = FakeTelegram()
        self.notion = FakeNotion()
        self.bot = Bot(self.telegram, self.notion, self.state)
        clock = patch("finance_bot.bot.now", return_value=datetime(2027, 1, 20, 12, tzinfo=RIGA))
        clock.start()
        self.addCleanup(clock.stop)

    def test_work_branch_selection_and_later_salary(self):
        self.bot.message(REPORT, "1")
        self.assertIn("Qaysi filial", self.telegram.sent[-1][0])
        self.assertIn("Āgenskalns", str(self.telegram.sent[-1][1]))
        self.bot.callback("branch:1:1")
        self.bot.callback("save:1")
        self.bot.message("/kun 15/12/2026", "2")
        self.assertIn("Partially paid", self.telegram.sent[-1][0])
        self.bot.message("ishhaqi 15/12/2026 20 03/01/2027", "3")
        self.bot.callback("save:3")
        self.bot.message("/kun 15/12/2026", "4")
        self.assertIn("Money get", self.telegram.sent[-1][0])
        self.assertIn("Āgenskalns", self.telegram.sent[-1][0])

    def test_repeat_close_and_ambiguous_write_recovery(self):
        self.bot.message("chiqim 12,50 taksi", "1")
        self.notion.after_write_failure = True
        with self.assertRaises(ApiError):
            self.bot.callback("save:1")
        self.state.close()
        self.state = State(self.path)
        self.bot = Bot(self.telegram, self.notion, self.state)
        self.bot.callback("save:1")
        self.bot.callback("save:1")
        self.assertEqual(len(self.notion.entries), 1)
        self.assertIn("saqlangan", self.telegram.sent[-1][0])

    def test_duplicate_work_draft_cannot_overwrite_newer_report(self):
        self.bot.message(REPORT + "\nImanta", "1")
        self.bot.message(REPORT + "\nPļavnieki", "2")
        self.bot.callback("save:2")
        with self.assertRaisesRegex(InputError, "o‘zgargan"):
            self.bot.callback("save:1")
        self.assertEqual(self.notion.work.branch, "Pļavnieki")

    def test_debt_directions_repayments_and_opening_balance(self):
        self.bot.callback("debt_new:owe:new")
        self.bot.message("Ali | 100 | 15/12/2026", "1")
        self.bot.callback("save:1")
        self.bot.callback("debt_new:owed:opening")
        self.bot.message("Ali | 55 | 15/12/2026", "2")
        self.bot.callback("save:2")
        self.assertTrue(self.notion.debts[1].opening)
        self.bot.callback("repay:debt-1")
        with self.assertRaisesRegex(InputError, "qoldiqdan katta"):
            self.bot.message("110", "3")
        self.bot.message("30 03/01/2027", "4")
        self.bot.callback("save:4")
        self.bot.callback("debts:owe")
        self.assertIn("70,00 EUR", self.telegram.sent[-1][0])
        self.bot.callback("repay:debt-1")
        self.bot.message("70", "5")
        self.bot.callback("save:5")
        self.bot.callback("debts:owe")
        self.assertIn("Ochiq qarz yo‘q", self.telegram.sent[-1][0])
        self.bot.callback("debts:owed")
        self.assertIn("55,00 EUR", self.telegram.sent[-1][0])

    def test_owner_only(self):
        self.bot.handle({"message": {"from": {"id": 41}, "chat": {"type": "private", "id": 41},
                                     "text": "chiqim 10 taksi", "message_id": 1}})
        self.bot.handle({"message": {"from": {"id": 42}, "chat": {"type": "group", "id": -1},
                                     "text": "chiqim 10 taksi", "message_id": 1}})
        self.assertEqual(self.telegram.sent, [])
        self.assertIsNone(self.state.get("draft:1"))

    def test_scheduled_delivery_restarts_without_duplicate(self):
        self.state.put("activated", "2026-12-20T12:00:00+02:00")
        current = datetime(2027, 1, 4, 19, tzinfo=RIGA)
        self.bot.summary_text = lambda month: f"Summary {month}"
        self.bot.reminder_text = lambda: "Pay reminder"
        self.bot.scheduled(current)
        self.state.close()
        self.state = State(self.path)
        self.bot.state = self.state
        self.bot.scheduled(current)
        self.assertEqual([text for text, _ in self.telegram.sent], ["Summary 2026-12", "Pay reminder"])

    def test_scheduled_ambiguous_send_not_repeated(self):
        self.state.put("activated", "2026-12-20T12:00:00+02:00")
        current = datetime(2027, 1, 1, 9, tzinfo=RIGA)
        self.bot.summary_text = lambda month: f"Summary {month}"
        self.bot.reminder_text = lambda: ""
        self.telegram.failure = ApiError("Telegram")
        with self.assertLogs("finance_bot.bot", level="ERROR"):
            self.bot.scheduled(current)
        self.bot.scheduled(current)
        self.assertEqual(len(self.telegram.sent), 1)


class NotionTests(unittest.TestCase):
    def test_setup_creates_three_databases_and_reuses_them_after_restart(self):
        class FakeApi:
            def __init__(self):
                self.databases = {}
                self.schemas = {}

            def call(self, method, path, body=None):
                if path.startswith("/blocks/"):
                    return {"has_more": False, "results": [
                        {"id": db, "type": "child_database", "child_database": {"title": title}}
                        for db, title in self.databases.items()
                    ]}
                if path == "/databases" and method == "POST":
                    title = plain(body["title"])
                    db = f"db-{title}"
                    self.databases[db] = title
                    fields = body["initial_data_source"]["properties"]
                    self.schemas[title] = {name: {"type": next(iter(spec)), **spec}
                                           for name, spec in fields.items()}
                    return {"data_sources": [{"id": title}]}
                if path.startswith("/databases/"):
                    return {"data_sources": [{"id": self.databases[path.split("/")[-1]]}]}
                fields = self.schemas[path.split("/")[-1]]
                if method == "PATCH":
                    for name, spec in body["properties"].items():
                        if "relation" in spec:
                            spec["relation"]["dual_property"]["synced_property_name"] = "Linked payments"
                        fields[name] = {"type": next(iter(spec)), **spec}
                return {"properties": fields}

        with tempfile.TemporaryDirectory() as folder:
            state = State(Path(folder) / "state.sqlite3")
            try:
                api = FakeApi()
                for _ in range(2):
                    notion = Notion("unused", "parent", state)
                    notion.call = api.call
                    notion.setup()
                self.assertEqual(len(api.databases), 3)
                self.assertEqual(set(api.schemas), set(SCHEMAS))
                self.assertEqual(api.schemas[LEDGER][WORK_LINK]["relation"]["data_source_id"], WORK)
                self.assertEqual(api.schemas[LEDGER][DEBT_LINK]["relation"]["data_source_id"], DEBTS)
                self.assertIn("Partially paid", api.schemas[WORK][STATUS]["formula"]["expression"])
            finally:
                state.close()

    def test_page_create_uncertain_response_requires_reconciliation(self):
        with tempfile.TemporaryDirectory() as folder:
            state = State(Path(folder) / "state.sqlite3")
            try:
                notion = Notion("unused", "unused", state)
                notion.sources[LEDGER] = "ledger-id"
                row = {"id": "entry-id"}
                calls = []

                def fake_call(method, path, body):
                    calls.append((method, path, body))
                    if path.endswith("/query"):
                        return {"has_more": False, "results": [row] if self.visible else []}
                    self.assertEqual(body["properties"][KEY]["rich_text"][0]["text"]["content"], "42")
                    raise ApiError("Notion", 502)

                self.visible = False
                notion.call = fake_call
                with self.assertRaises(ApiError):
                    notion.create_page(LEDGER, "42", {})
                with self.assertRaisesRegex(InputError, "kaliti: 42"):
                    notion.create_page(LEDGER, "42", {})
                self.visible = True
                self.assertEqual(notion.create_page(LEDGER, "42", {}), row)
                self.assertEqual(sum(path == "/pages" for _, path, _ in calls), 1)
            finally:
                state.close()
