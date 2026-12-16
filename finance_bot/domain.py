"""Parsing and calculations shared by the Telegram and Notion workflows."""

import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

RIGA = ZoneInfo("Europe/Riga")
BRANCHES = ("Imanta", "Āgenskalns", "Pļavnieki")
OWE = "Men qarzdorman"
OWED = "Menga qarzdorlar"
INCOME, EXPENSE, SALARY, REPAYMENT = "Kirim", "Chiqim", "Ish haqi", "Qarz to‘lovi"
CATEGORIES = {
    "Transport": ("taksi", "taxi", "avtobus", "tramvay", "benzin", "yoqilg‘i", "bolt"),
    "Oziq-ovqat": ("ovqat", "non", "lidl", "rimi", "maxima", "restoran", "kafe", "oziq"),
    "Uy-joy": ("ijara", "kommunal", "elektr", "suv"),
    "Sog‘liq": ("dori", "dorixona", "shifokor", "apteka"),
    "Aloqa": ("internet", "telefon", "tele2", "bite"),
}


class InputError(ValueError):
    pass


def now():
    return datetime.now(RIGA)


def amount(value, *, positive=False):
    if not re.fullmatch(r"[0-9]{1,9}(?:[.,][0-9]{1,2})?", value.strip()):
        raise InputError("Summani EUR’da yozing. Masalan, 12,50.")
    cents = int(Decimal(value.strip().replace(",", ".")) * 100)
    if positive and cents == 0:
        raise InputError("Summa noldan katta bo‘lsin.")
    return cents


def money(cents):
    sign = "−" if cents < 0 else ""
    whole, fraction = divmod(abs(cents), 100)
    return f"{sign}{whole:,}".replace(",", " ") + f",{fraction:02d} EUR"


def calendar_day(value, today=None):
    try:
        if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
            parsed = date.fromisoformat(value)
        elif re.fullmatch(r"[0-9]{1,2}/[0-9]{1,2}/[0-9]{4}", value):
            parsed = datetime.strptime(value, "%d/%m/%Y").date()
        else:
            raise ValueError
    except ValueError:
        raise InputError("Sanani 15/12/2026 yoki 2026-12-15 shaklida yozing.") from None
    if today and parsed > today:
        raise InputError("Kelajakdagi sanani kiritib bo‘lmaydi.")
    return parsed


def day_label(value):
    return value.strftime("%d/%m/%Y")


def month_bounds(month):
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}", month):
        raise InputError("Oyni YYYY-MM shaklida yozing. Masalan, /summary 2026-12.")
    try:
        start = date.fromisoformat(month + "-01")
        next_month = (start.replace(day=28) + timedelta(days=4)).replace(day=1)
    except (ValueError, OverflowError):
        raise InputError("Oy yoki yil xato.") from None
    return start, next_month


def normalize(text):
    return "".join(char for char in unicodedata.normalize("NFKD", text.casefold())
                   if not unicodedata.combining(char))


def category(note):
    words = set(re.findall(r"[^\W_]+(?:[‘’'][^\W_]+)*", normalize(note)))
    return next((name for name, keys in CATEGORIES.items() if words.intersection(keys)), "Boshqa")


def parse_entry(text, kind, today):
    parts = text.split(maxsplit=1)
    if not parts:
        raise InputError("Summa va izohni yozing. Masalan, 12,50 taksi.")
    first, *rest = parts
    tail = rest[0] if rest else ""
    day = today
    if "/" in first or "-" in first:
        day = calendar_day(first, today)
        parts = tail.split(maxsplit=1)
        if not parts:
            raise InputError("Sanadan keyin summa va izohni yozing.")
        first, *rest = parts
        tail = rest[0] if rest else ""
    cents = amount(first, positive=True)
    note = tail.strip()
    if not note or len(note) > 250:
        raise InputError("Summadan keyin 250 belgigacha izoh yozing. Masalan, chiqim 12,50 taksi.")
    return {"day": day.isoformat(), "amount": cents, "kind": kind, "note": note,
            "category": category(note) if kind == EXPENSE else ""}


def parse_work(text, today):
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        raise InputError("Ish hisobotini sana bilan boshlang.")
    day = calendar_day(lines[0].split()[0], today)
    branch_names = {normalize(branch): branch for branch in BRANCHES}
    words = set(re.findall(r"[^\W_]+", normalize(text)))
    branches = [branch for alias, branch in branch_names.items() if alias in words]
    values = {}
    for line in lines[1:]:
        match = re.fullmatch(r"(Nal|Karta|Kopa|Sherzod)\s*[:=]?\s*(.*)", line, re.I)
        if not match:
            continue
        label, value = match[1].lower(), match[2]
        tokens = value.rsplit(maxsplit=1)
        if len(tokens) == 2 and normalize(tokens[1]) in branch_names:
            value = tokens[0]
        if label in values:
            raise InputError(f"{match[1]} qatorini bir marta yozing.")
        values[label] = value
    missing = [label.title() for label in ("nal", "karta", "kopa", "sherzod") if label not in values]
    if missing:
        raise InputError("Quyidagi qatorlarni qo‘shing: " + ", ".join(missing) + ".")
    pay = re.split(r"\s*[-–—]\s*", values["sherzod"])
    if len(pay) > 2:
        raise InputError("Ish haqini «Sherzod 50» yoki «Sherzod 50-30» shaklida yozing.")
    expected = amount(pay[0])
    received = amount(pay[1]) if len(pay) == 2 else 0
    if received > expected:
        raise InputError("Olingan ish haqi olish kerak bo‘lgan summadan katta.")
    nal, karta, kopa = (amount(values[label]) for label in ("nal", "karta", "kopa"))
    if nal + karta != kopa:
        raise InputError(f"Nal + Karta = {money(nal + karta)}, Kopa = {money(kopa)}. "
                         f"Farq {money(abs(nal + karta - kopa))}. Tuzatib qayta yuboring.")
    return {"day": day.isoformat(), "branch": branches[0] if len(branches) == 1 else "",
            "nal": nal, "karta": karta, "kopa": kopa, "expected": expected,
            "received": received, "raw": text}


def parse_payment(text, today):
    parts = text.split()
    if len(parts) not in (1, 2):
        raise InputError("Summani va kerak bo‘lsa sanani yozing. Masalan, 20 03/01/2027.")
    day = calendar_day(parts[1], today) if len(parts) == 2 else today
    return amount(parts[0], positive=True), day


@dataclass(frozen=True)
class Work:
    id: str
    day: date
    branch: str
    nal: int
    karta: int
    kopa: int
    expected: int
    received: int
    key: str = ""


@dataclass(frozen=True)
class Debt:
    id: str
    day: date
    person: str
    direction: str
    principal: int
    opening: bool


@dataclass(frozen=True)
class Entry:
    day: date
    amount: int
    kind: str
    note: str = ""
    category: str = ""
    work: str = ""
    debt: str = ""


def payment_status(expected, received):
    if received >= expected:
        return "Money get"
    return "Partially paid" if received else "Money not get"


def payment_totals(entries):
    salary, repayment = defaultdict(int), defaultdict(int)
    for entry in entries:
        if entry.kind == SALARY:
            salary[entry.work] += entry.amount
        elif entry.kind == REPAYMENT:
            repayment[entry.debt] += entry.amount
    return salary, repayment


def work_text(work, later):
    received = work.received + later
    return (f"{day_label(work.day)} · {work.branch}\n"
            f"Nal {money(work.nal)} · Karta {money(work.karta)}\n"
            f"Kopa {money(work.kopa)}\n\n"
            f"Olish kerak {money(work.expected)}\n"
            f"Olingan {money(received)}\n"
            f"Qoldiq {money(max(work.expected - received, 0))}\n"
            f"{payment_status(work.expected, received)}")


def monthly_summary(month, work, debts, entries):
    start, end = month_bounds(month)
    opening_work = [item for item in work if item.day < end]
    period_work = [item for item in opening_work if item.day >= start]
    active_debts = {item.id: item for item in debts if item.day < end}
    eligible_entries = [
        item for item in entries if item.day < end
        and (item.kind != REPAYMENT or item.debt in active_debts)
    ]
    salary, repayment = payment_totals(eligible_entries)
    earned = sum(item.expected for item in period_work)
    income = sum(item.received for item in period_work)
    debt_in = debt_out = 0
    remaining = defaultdict(int)
    for item in active_debts.values():
        remaining[item.direction] += max(item.principal - repayment[item.id], 0)
        if item.day >= start and not item.opening:
            if item.direction == OWE:
                debt_in += item.principal
            else:
                debt_out += item.principal
    categories = defaultdict(int)
    for entry in eligible_entries:
        if entry.day < start:
            continue
        if entry.kind in (SALARY, INCOME):
            income += entry.amount
        elif entry.kind == EXPENSE:
            categories[entry.category or "Boshqa"] += entry.amount
        elif entry.kind == REPAYMENT:
            if active_debts[entry.debt].direction == OWE:
                debt_out += entry.amount
            else:
                debt_in += entry.amount
    expense = sum(categories.values())
    due = sum(max(item.expected - item.received - salary[item.id], 0) for item in opening_work)
    lines = [f"{month} · Oylik xulosa", "",
             f"Olingan daromad {money(income)}", f"Chiqim {money(expense)}"]
    lines.extend(f"  {name} · {money(total)}"
                 for name, total in sorted(categories.items(), key=lambda pair: (-pair[1], pair[0])))
    lines.extend([
        f"Kirim va chiqim farqi {money(income - expense)}", "",
        f"Ish kunlari {len(period_work)}",
        f"Ish aylanmasi {money(sum(item.kopa for item in period_work))}",
        f"Ishlab topilgan ish haqi {money(earned)}",
        f"Oy yakunida to‘lanmagan ish haqi {money(due)}", "",
        "Qarz bo‘yicha pul harakati",
        f"  Kelgan {money(debt_in)} · Ketgan {money(debt_out)}",
        f"Sof pul harakati {money(income - expense + debt_in - debt_out)}",
        f"Oy yakunida men qarzdorman {money(remaining[OWE])}",
        f"Oy yakunida menga qarzdorlar {money(remaining[OWED])}",
    ])
    return "\n".join(lines)
