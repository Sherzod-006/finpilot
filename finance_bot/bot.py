"""Private Telegram conversation, Notion writes and scheduled reports."""

import logging
import re
import textwrap
import time
from datetime import date, datetime, time as wall_time, timedelta

from .api import ApiError, request_json
from .domain import (
    BRANCHES, EXPENSE, INCOME, OWE, OWED, REPAYMENT, RIGA, SALARY, InputError,
    amount, calendar_day, day_label, money, month_bounds, monthly_summary, now,
    parse_entry, parse_payment, parse_work, payment_totals, work_text,
)
from .notion import DEBTS, DEBT_LINK, LEDGER, WORK, WORK_LINK

LOGGER = logging.getLogger(__name__)
MENU = {"keyboard": [[{"text": "Chiqim"}, {"text": "Kirim"}],
                     [{"text": "Ish hisoboti"}, {"text": "Qarzlar"}, {"text": "Xulosa"}]],
        "resize_keyboard": True}
EXAMPLE = "15/12/2026\nImanta\nNal 165\nKarta 69,35\nKopa 234,35\nSherzod 50-30"
HELP = ("Chiqim va kirim uchun «chiqim 12,50 taksi» yoki «kirim 100 sovg‘a» yozing. "
        "Oldingi sanani summa oldidan yozing.\n\n"
        f"Ish hisobotini quyidagicha yuboring.\n{EXAMPLE}\n\n"
        "Ish haqi keyin olinsa «ishhaqi 15/12/2026 20» yozing. "
        "To‘lov sanasini summa ortidan yozish mumkin.\n\n"
        "/kun 15/12/2026 · kunlik hisobot\n/summary 2026-12 · oylik xulosa\n"
        "Qarz qo‘shish yoki qaytarish uchun Qarzlar menyusini oching.")


def keyboard(*rows):
    return {"inline_keyboard": [
        [{"text": label, "callback_data": value} for label, value in row] for row in rows
    ]}


def chunks(text):
    # Telegram counts message size in characters. Staying below its limit also
    # accommodates surrogate pairs and preserves whole lines where possible.
    lines = (part for line in text.split("\n") for part in
             (textwrap.wrap(line, width=1600, replace_whitespace=False, drop_whitespace=False) or [""]))
    result, current = [], []
    size = 0
    for line in lines:
        length = len(line.encode("utf-16-le")) // 2 + 1
        if current and size + length > 4000:
            result.append("\n".join(current))
            current, size = [], 0
        current.append(line)
        size += length
    if current:
        result.append("\n".join(current))
    return result


class Telegram:
    def __init__(self, token, owner):
        self.base = f"https://api.telegram.org/bot{token}/"
        self.owner = owner

    def call(self, method, payload, timeout=15):
        result = request_json("Telegram", self.base + method, payload=payload, timeout=timeout)
        if not result.get("ok"):
            raise ApiError("Telegram", result.get("error_code"),
                           result.get("parameters", {}).get("retry_after", 0))
        return result["result"]

    def send(self, text, markup=None):
        data = {"chat_id": self.owner, "text": text}
        if markup:
            data["reply_markup"] = markup
        return self.call("sendMessage", data)

    def answer(self, callback_id):
        try:
            self.call("answerCallbackQuery", {"callback_query_id": callback_id})
        except ApiError as error:
            LOGGER.info("Telegram tugmasiga javob yuborilmadi: %s", error)


class Bot:
    def __init__(self, telegram, notion, state):
        self.telegram, self.notion, self.state = telegram, notion, state

    def say(self, text, markup=None):
        parts = chunks(text)
        for index, part in enumerate(parts):
            self.telegram.send(part, markup if index == len(parts) - 1 else None)

    def flow(self, **fields):
        self.state.put("flow", fields)

    def handle(self, update):
        callback = update.get("callback_query")
        message = callback.get("message", {}) if callback else update.get("message", {})
        sender = callback.get("from", {}) if callback else message.get("from", {})
        chat = message.get("chat", {})
        if (sender.get("id") != self.telegram.owner or chat.get("id") != self.telegram.owner
                or chat.get("type") != "private"):
            return
        try:
            if callback:
                self.telegram.answer(callback["id"])
                self.callback(callback.get("data", ""))
            elif message.get("text", "").strip():
                self.message(message["text"].strip(), str(message["message_id"]))
        except InputError as error:
            self.say(str(error))
        except ApiError as error:
            if error.service == "Telegram":
                raise
            LOGGER.warning("%s", error)
            self.say("Notion bilan bog‘lanishda muammo bo‘ldi. Shu amalni birozdan keyin qayta urinib ko‘ring.")

    def message(self, text, key):
        today = now().date()
        head, *parts = text.split(maxsplit=1)
        rest = parts[0] if parts else ""
        command = head.split("@", 1)[0].casefold()
        state = self.state.get("flow", {})
        if command in ("/start", "/help"):
            if command == "/start" and not self.state.get("activated"):
                self.state.put("activated", now().isoformat())
            self.flow()
            self.say(HELP, MENU)
        elif command == "/cancel":
            self.flow()
            self.say("Joriy kiritish bekor qilindi.", MENU)
        elif command == "/kun":
            day = calendar_day(rest.strip(), today) if rest.strip() else today
            work = self.notion.work_on(day.isoformat())
            if not work:
                self.say(f"{day_label(day)} uchun ish hisoboti topilmadi.")
                return
            later, _ = payment_totals(self.notion.payments(WORK_LINK, work.id))
            self.say(work_text(work, later[work.id]))
        elif command == "/summary":
            self.summary(rest.strip() or today.strftime("%Y-%m"))
        elif text == "Xulosa":
            previous = today.replace(day=1) - timedelta(days=1)
            self.say("Oyni tanlang yoki /summary 2026-12 yozing.", keyboard((
                ("Joriy oy", f"month:{today:%Y-%m}"), ("Oldingi oy", f"month:{previous:%Y-%m}"))))
        elif text == "Qarzlar":
            self.debt_menu()
        elif text in ("Chiqim", "Kirim"):
            self.flow(action="entry", kind=text)
            example = "12,50 taksi" if text == EXPENSE else "100 sovg‘a"
            self.say(f"Summa va izohni yozing. Masalan, {example}.")
        elif text == "Ish hisoboti":
            self.flow()
            self.say(f"Ish hisobotingizni shu shaklda yuboring.\n\n{EXAMPLE}")
        elif command in ("chiqim", "kirim"):
            draft = parse_entry(rest, EXPENSE if command == "chiqim" else INCOME, today)
            self.start_draft(key, "entry", draft)
        elif command == "ishhaqi":
            parts = rest.split(maxsplit=1)
            if len(parts) != 2:
                raise InputError("Masalan, ishhaqi 15/12/2026 20 03/01/2027.")
            work_day = calendar_day(parts[0], today)
            cents, day = parse_payment(parts[1], today)
            work = self.notion.work_on(work_day.isoformat())
            if not work:
                raise InputError(f"{day_label(work_day)} uchun ish hisoboti topilmadi.")
            draft = {"kind": SALARY, "amount": cents, "day": day.isoformat(),
                     "note": f"{day_label(work_day)} ish haqi · {work.branch}",
                     "work": work.id, "work_day": work_day.isoformat()}
            self.validate_payment(draft)
            self.start_draft(key, "entry", draft)
        elif "\n" in text and re.match(r"[0-9]{1,4}[-/]", text):
            draft = parse_work(text, today)
            existing = self.notion.work_on(draft["day"])
            draft["previous_key"] = existing.key if existing else None
            self.start_draft(key, "work", draft)
        elif state.get("action") == "entry":
            self.start_draft(key, "entry", parse_entry(text, state["kind"], today))
        elif state.get("action") == "new_debt":
            parts = [part.strip() for part in text.split("|")]
            if len(parts) not in (2, 3) or not parts[0] or len(parts[0]) > 120:
                raise InputError("Ism | summa | sana shaklida yozing. Masalan, Ali | 100 | 15/12/2026.")
            day = calendar_day(parts[2], today) if len(parts) == 3 else today
            draft = {"person": parts[0], "amount": amount(parts[1], positive=True),
                     "day": day.isoformat(), "direction": state["direction"], "opening": state["opening"]}
            self.start_draft(key, "debt", draft)
        elif state.get("action") == "repay":
            cents, day = parse_payment(text, today)
            draft = {"kind": REPAYMENT, "amount": cents, "day": day.isoformat(),
                     "debt": state["debt"], "note": f"Qarz to‘lovi · {state['person']}"}
            self.validate_payment(draft)
            self.start_draft(key, "entry", draft)
        else:
            self.say("Menyudan amal tanlang yoki /help orqali yozish namunalarini ko‘ring.", MENU)

    def start_draft(self, key, action, draft):
        self.flow()
        existing = self.state.get(f"draft:{key}")
        if existing and existing.get("status") == "saved":
            self.say("Bu yozuv saqlangan.")
            return
        draft["action"] = action
        self.state.put(f"draft:{key}", draft)
        self.preview(key, draft)

    def preview(self, key, draft):
        action = draft["action"]
        label = day_label(date.fromisoformat(draft["day"]))
        if action == "work":
            if not draft["branch"]:
                self.say("Qaysi filialda ishladingiz?", keyboard(*(
                    ((branch, f"branch:{key}:{index}"),) for index, branch in enumerate(BRANCHES)),
                    (("Bekor qilish", f"cancel:{key}"),)))
                return
            update = "Mavjud hisobotni yangilash" if draft["previous_key"] is not None else "Ish hisoboti"
            text = (f"{update} · {label} · {draft['branch']}\n"
                    f"Nal {money(draft['nal'])} · Karta {money(draft['karta'])}\n"
                    f"Kopa {money(draft['kopa'])}\n"
                    f"Ish haqi {money(draft['expected'])} · O‘sha kuni olingan {money(draft['received'])}")
        elif action == "debt":
            opening = "\nBoshlang‘ich qoldiq" if draft["opening"] else ""
            text = f"{draft['direction']} · {label}\n{draft['person']} · {money(draft['amount'])}{opening}"
        else:
            suffix = f"\nToifa · {draft['category']}" if draft.get("category") else ""
            text = f"{draft['kind']} · {label}\n{money(draft['amount'])} · {draft['note']}{suffix}"
        self.say(text, keyboard((("Saqlash", f"save:{key}"), ("Bekor qilish", f"cancel:{key}"))))

    def callback(self, data):
        command, *args = data.split(":")
        if command == "month" and len(args) == 1:
            self.summary(args[0])
        elif command == "debts" and len(args) == 1:
            self.debt_list(OWE if args[0] == "owe" else OWED)
        elif command == "debt_menu":
            self.debt_menu()
        elif command == "debt_new" and len(args) == 2:
            direction = OWE if args[0] == "owe" else OWED
            self.flow(action="new_debt", direction=direction, opening=args[1] == "opening")
            self.say(f"{direction}\nIsm | summa | sana shaklida yozing.\nMasalan, Ali | 100 | 15/12/2026. "
                     "Sana yozilmasa, bugungi sana olinadi.")
        elif command == "repay_page" and len(args) == 2:
            self.repay_options(OWE if args[0] == "owe" else OWED, int(args[1]))
        elif command == "repay" and len(args) == 1:
            debt = self.debt_by_id(args[0])
            self.flow(action="repay", person=debt.person, debt=debt.id)
            self.say(f"{debt.person} · {day_label(debt.day)}\nTo‘lov summasini yozing. "
                     "Masalan, 30 yoki 30 03/01/2027.")
        elif command in ("save", "cancel", "branch") and args:
            key = args[0]
            draft = self.state.get(f"draft:{key}")
            if not draft or draft.get("status") == "cancelled":
                raise InputError("Bu yozuv bekor qilingan yoki topilmadi.")
            if draft.get("status") == "saved":
                self.say("Bu yozuv saqlangan.")
                return
            if command == "cancel":
                if self.state.get(f"create:{key}") or draft.get("submitted"):
                    raise InputError("Yozuv Notion’ga yuborilgan. Natijani tekshirish uchun Saqlash tugmasini bosing.")
                self.state.put(f"draft:{key}", {"status": "cancelled"})
                self.say("Yozuv bekor qilindi.")
            elif command == "branch" and len(args) == 2 and draft["action"] == "work":
                if draft.get("submitted") or self.state.get(f"create:{key}"):
                    raise InputError("Bu yozuv Notion’ga yuborilgan. Natijani tekshirish uchun Saqlash tugmasini bosing.")
                draft["branch"] = BRANCHES[int(args[1])]
                self.state.put(f"draft:{key}", draft)
                self.preview(key, draft)
            elif command == "save":
                self.save(key, draft)

    def validate_payment(self, draft):
        day = date.fromisoformat(draft["day"])
        if draft.get("work"):
            work = self.notion.work_on(draft["work_day"])
            if not work or work.id != draft["work"]:
                raise InputError("Ish hisoboti o‘zgargan. To‘lovni qaytadan kiriting.")
            later, _ = payment_totals(self.notion.payments(WORK_LINK, work.id))
            outstanding, origin = work.expected - work.received - later[work.id], work.day
        else:
            debt = self.debt_by_id(draft["debt"])
            _, repaid = payment_totals(self.notion.payments(DEBT_LINK, debt.id))
            outstanding, origin = debt.principal - repaid[debt.id], debt.day
        if day < origin:
            raise InputError(f"To‘lov sanasi {day_label(origin)} dan oldin bo‘lishi mumkin emas.")
        if draft["amount"] > outstanding:
            raise InputError(f"To‘lov qoldiqdan katta. Qoldiq {money(max(outstanding, 0))}.")

    def save(self, key, draft):
        action = draft["action"]
        source = {"work": WORK, "debt": DEBTS, "entry": LEDGER}[action]
        lock = None
        if action == "work" or draft.get("work"):
            lock = f"work:{draft.get('work_day', draft['day'])}"
        elif draft.get("debt"):
            lock = f"debt:{draft['debt']}"
        if lock and self.state.get(lock) not in (None, key):
            raise InputError("Bu kun yoki qarz uchun oldingi saqlash natijasi hali aniqlanmagan. "
                             "Oldingi yozuvdagi Saqlash tugmasini bosing.")

        if draft.get("submitted") or self.state.get(f"create:{key}"):
            found = self.notion.find_page(source, key)
            if found:
                self.saved(key, lock)
                return

        existing = None
        if action == "work":
            if not draft["branch"]:
                raise InputError("Avval filialni tanlang.")
            existing = self.notion.work_on(draft["day"])
            if (existing.key if existing else None) != draft["previous_key"]:
                raise InputError("Bu sanadagi hisobot o‘zgargan. Ish hisobotini qaytadan yuboring.")
            if existing:
                later, _ = payment_totals(self.notion.payments(WORK_LINK, existing.id))
                if draft["received"] + later[existing.id] > draft["expected"]:
                    raise InputError("Olingan va keyin to‘langan pullar jami yangi ish haqidan katta.")
        elif draft.get("work") or draft.get("debt"):
            self.validate_payment(draft)

        if lock:
            self.state.put(lock, key)
        draft["submitted"] = True
        self.state.put(f"draft:{key}", draft)
        try:
            if action == "work":
                self.notion.save_work(key, draft, existing)
            elif action == "debt":
                self.notion.save_debt(key, draft)
            else:
                self.notion.save_entry(key, draft)
        except ApiError as error:
            if not error.uncertain:
                draft.pop("submitted", None)
                self.state.put(f"draft:{key}", draft)
                if lock:
                    self.state.delete(lock)
            raise
        self.saved(key, lock)

    def saved(self, key, lock):
        self.state.finish_save(key, lock)
        self.say("Notion’ga saqlandi.")

    def debt_menu(self):
        self.flow()
        self.say("Qarzlar", keyboard((("Men qarzdorman", "debts:owe"), ("Menga qarzdorlar", "debts:owed"))))

    def debt_by_id(self, identifier):
        return self.notion.debt_by_id(identifier)

    def debt_rows(self, direction):
        debts, entries = self.notion.debt_snapshot()
        _, repaid = payment_totals(entries)
        return [(debt, repaid[debt.id], debt.principal - repaid[debt.id])
                for debt in sorted(debts, key=lambda debt: (debt.day, debt.id))
                if debt.direction == direction and debt.principal > repaid[debt.id]]

    def debt_list(self, direction):
        rows = self.debt_rows(direction)
        scope = "owe" if direction == OWE else "owed"
        lines = [direction, f"Jami qoldiq {money(sum(row[2] for row in rows))}", ""]
        lines.extend(f"{debt.person} · {day_label(debt.day)}\n"
                     f"Boshlang‘ich {money(debt.principal)} · Qaytarilgan {money(paid)} · Qoldiq {money(due)}"
                     for debt, paid, due in rows)
        options = [(("Yangi qarz", f"debt_new:{scope}:new"), ("Boshlang‘ich qoldiq", f"debt_new:{scope}:opening"))]
        if rows:
            options.append((("To‘lov qo‘shish", f"repay_page:{scope}:0"),))
        else:
            lines.append("Ochiq qarz yo‘q.")
        options.append((("Orqaga", "debt_menu"),))
        self.say("\n".join(lines), keyboard(*options))

    def repay_options(self, direction, page):
        rows = self.debt_rows(direction)
        scope = "owe" if direction == OWE else "owed"
        page = max(0, min(page, (len(rows) - 1) // 8))
        choices = [((f"{debt.person[:28]} · {day_label(debt.day)} · {money(due)}", f"repay:{debt.id}"),)
                   for debt, _, due in rows[page * 8:(page + 1) * 8]]
        nav = []
        if page:
            nav.append(("Oldingi", f"repay_page:{scope}:{page - 1}"))
        if (page + 1) * 8 < len(rows):
            nav.append(("Keyingi", f"repay_page:{scope}:{page + 1}"))
        if nav:
            choices.append(nav)
        choices.append((("Orqaga", f"debts:{scope}"),))
        self.say("To‘lov uchun qarzni tanlang." if rows else "Ochiq qarz yo‘q.", keyboard(*choices))

    def summary_text(self, month):
        start, end = month_bounds(month)
        if start > now().date():
            raise InputError("Bu oy hali boshlanmagan.")
        return monthly_summary(month, *self.notion.snapshot(end))

    def summary(self, month):
        self.say(self.summary_text(month))

    def reminder_text(self):
        work, entries = self.notion.work_snapshot(now().date() + timedelta(days=1))
        later, _ = payment_totals(entries)
        rows = [(item, item.expected - item.received - later[item.id])
                for item in sorted(work, key=lambda item: item.day)]
        open_rows = [(item, due) for item, due in rows if due > 0]
        if not open_rows:
            return ""
        lines = ["To‘lanmagan ish haqi", ""]
        lines.extend(f"{day_label(item.day)} · {item.branch} · {money(due)}" for item, due in open_rows)
        lines.append(f"Jami {money(sum(due for _, due in open_rows))}")
        return "\n".join(lines)

    def scheduled(self, current):
        started = self.state.get("activated")
        if not started:
            return
        for key, month in schedule_keys(datetime.fromisoformat(started), current):
            stored = self.state.get(key)
            if not stored:
                report = self.summary_text(month) if month else self.reminder_text()
                stored = {"parts": chunks(report) if report else [], "next": 0}
            while stored["next"] < len(stored["parts"]):
                index = stored["next"]
                # Telegram has no idempotency key. Reserve the part before sending
                # so a timeout following delivery cannot produce a duplicate.
                stored["next"] += 1
                self.state.put(key, stored)
                try:
                    self.telegram.send(stored["parts"][index])
                except ApiError as error:
                    if not error.uncertain:
                        stored["next"] = index
                        self.state.put(key, stored)
                        raise
                    LOGGER.error("Rejalangan xabar yetib borgani tasdiqlanmadi: %s (%s)", key, index + 1)
            if stored["parts"] or not self.state.get(key):
                self.state.put(key, {"parts": [], "next": 0})

    def run(self):
        while True:
            try:
                self.scheduled(now())
            except ApiError as error:
                LOGGER.warning("Rejalangan jo‘natma: %s", error)
                if error.retry_after:
                    time.sleep(error.retry_after)
            except InputError as error:
                LOGGER.warning("Rejalangan jo‘natma: %s", error)
            try:
                updates = self.telegram.call("getUpdates", {
                    "offset": self.state.get("offset", 0), "timeout": 25,
                    "allowed_updates": ["message", "callback_query"],
                }, timeout=35)
                for update in updates:
                    self.handle(update)
                    self.state.put("offset", update["update_id"] + 1)
            except ApiError as error:
                LOGGER.warning("Telegram yangilanishi: %s", error)
                time.sleep(max(error.retry_after, 2))


def schedule_keys(started, current):
    current = current.astimezone(RIGA)
    started = started.astimezone(RIGA)
    first = started.date().replace(day=1)
    while first <= current.date():
        due = datetime.combine(first, wall_time(9), RIGA)
        if started <= due <= current:
            month = (first - timedelta(days=1)).strftime("%Y-%m")
            yield f"monthly:{month}", month
        _, first = month_bounds(first.strftime("%Y-%m"))
    monday = current.date() - timedelta(days=current.weekday())
    due = datetime.combine(monday, wall_time(19), RIGA)
    if due > current:
        due -= timedelta(days=7)
    if started <= due <= current:
        yield f"weekly:{due.date().isoformat()}", None
