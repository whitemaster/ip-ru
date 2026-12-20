import csv
import io
import sqlite3
from datetime import date
from decimal import ROUND_HALF_UP
from decimal import Decimal as D

from openpyxl import load_workbook

FIELDS = "id date amount mode kind doc description".split()
RULES = {2026: (57390, 321818, 20000000), 2027: (61154, 342923, 15000000)}


def number(value):
    value = D(str(value).replace(" ", "").replace("\xa0", "").replace(",", "."))
    if not value.is_finite() or value != value.quantize(D(".01")):
        raise ValueError("Требуется сумма до копеек")
    return value


def rub(value):
    return int(D(value).quantize(D("1"), rounding=ROUND_HALF_UP))


def read(path):
    if path.suffix.lower() == ".xlsx":
        rows = iter(load_workbook(path, read_only=True, data_only=True).active.values)
        header = next(rows)
        return [dict(zip(header, row)) for row in rows if any(row)]
    raw = path.read_bytes()
    try:
        content = raw.decode("utf-8-sig")
    except UnicodeError:
        content = raw.decode("cp1251")
    if content.startswith("1CClientBankExchange"):
        return client_bank(content)
    return list(
        csv.DictReader(
            io.StringIO(content),
            delimiter=";" if ";" in content.splitlines()[0] else ",",
        )
    )


def normalize(row):
    if "id" not in row:
        amount = number(row.get("Приход") or 0) - number(row.get("Расход") or 0)
        row = dict(
            id=row["ID"],
            date=row["Дата"],
            amount=amount,
            mode="?",
            kind="?",
            doc=row["Номер"],
            description=row["Назначение платежа"],
        )
    data = {k: str(row[k] if row[k] is not None else "").strip() for k in FIELDS}
    day = data["date"].split(" ")[0]
    if "." in day:
        day = "-".join(reversed(day.split(".")))
    data["date"] = date.fromisoformat(day).isoformat()
    data["amount"] = str(number(data["amount"]).quantize(D(".01")))
    if not data["id"] or not number(data["amount"]):
        raise ValueError("Пустой ID или нулевая операция")
    return data


def connect(folder):
    db = sqlite3.connect(folder / "ledger.sqlite")
    db.execute(
        "CREATE TABLE IF NOT EXISTS entries(id TEXT PRIMARY KEY,date TEXT,amount TEXT,mode TEXT,kind TEXT,doc TEXT,description TEXT)"
    )
    db.row_factory = sqlite3.Row
    return db


def import_rows(db, rows):
    with db:
        for source in rows:
            row = normalize(source)
            old = db.execute(
                "SELECT * FROM entries WHERE id=?", (row["id"],)
            ).fetchone()
            if old:
                if any(
                    old[k] != row[k]
                    for k in FIELDS
                    if not (k in ("mode", "kind") and (row[k] == "?" or old[k] == "?"))
                ):
                    raise ValueError("Конфликт ID " + row["id"])
                if row["mode"] != "?" and old["mode"] == "?":
                    db.execute(
                        "UPDATE entries SET mode=?,kind=? WHERE id=?",
                        (row["mode"], row["kind"], row["id"]),
                    )
            else:
                db.execute(
                    "INSERT INTO entries VALUES(?,?,?,?,?,?,?)", tuple(row.values())
                )


def entries(db, year):
    return [
        dict(row)
        for row in db.execute(
            "SELECT * FROM entries WHERE substr(date,1,4)=? ORDER BY date,id",
            (str(year),),
        )
    ]


def calculate(p, rows):
    year = p["year"]
    fixed, cap, limit = RULES[year]
    if (
        any(p[k] is not False for k in ("employees", "vat"))
        or p["full_year"] is not True
    ):
        raise ValueError(
            "Расчёт требует отдельной проверки персонала, НДС или неполного года"
        )
    income = p["object"] == "income"
    rate = number(p["rate"])
    if p["object"] not in ("income", "net") or not 0 <= rate <= (6 if income else 15):
        raise ValueError("Объект или ставка")
    patents = {}
    for item in p["patents"]:
        key = item["id"]
        if not key or key in ("USN", "?", "OUT") or key in patents:
            raise ValueError("ID патента")
        start, end = map(date.fromisoformat, [item["start"], item["end"]])
        if not start.year == end.year == year or end < start or not item["due"]:
            raise ValueError("Период патента")
        if not 0 <= item["deduction"] <= item["cost"] or item["potential_period"] < 0:
            raise ValueError("Вычет ПСН")
        patents[key] = item
    totals = {key: D(0) for key in ["USN", *patents]}
    expense = other = D(0)

    def check():
        sales = sum(totals.values())
        if min(totals.values()) < 0:
            raise ValueError("Возвраты требуют проверки")
        if patents and max(sales, p["previous_sales"]) > limit:
            raise ValueError("Превышен лимит ПСН")
        if max(sales + other, p["previous_vat_income"]) > 20000000:
            raise ValueError("Проверить НДС и дату перехода")

    check()
    quarters = []
    for quarter in range(1, 5):
        for row in rows:
            day = date.fromisoformat(row["date"])
            if day.year != year:
                raise ValueError("Период операции")
            if (day.month - 1) // 3 + 1 != quarter:
                continue
            mode, kind, value = row["mode"], row["kind"], number(row["amount"])
            if mode == "OUT" and kind in ("transfer", "tax", "ignore"):
                continue
            if (
                mode not in totals
                or kind not in ("sale", "refund", "expense", "other", "cost")
                or not row["doc"]
                or (value > 0) != (kind in ("sale", "other"))
            ):
                raise ValueError("Проверьте операцию " + row["id"])
            if mode in patents and (
                kind in ("other", "expense")
                or not patents[mode]["start"] <= row["date"] <= patents[mode]["end"]
            ):
                raise ValueError("Неоднозначная операция ПСН " + row["id"])
            if kind == "expense":
                expense -= value
            elif kind == "other":
                other += value
            elif kind != "cost":
                totals[mode] += value
            check()
        sales = sum(totals.values())
        quarters.append(
            dict(
                period=quarter,
                receipts=totals["USN"] + other,
                expenses=expense,
                sales=sales,
            )
        )
    base = totals["USN"] + other + sum(x["potential_period"] for x in patents.values())
    if not income:
        base -= expense
    extra = min(D(cap), max(0, number(base) - 300000) * D(".01")).quantize(
        D(".01"), rounding=ROUND_HALF_UP
    )
    if (
        not 0 <= p["extra_used"] <= extra
        or not 0 <= p["prior_extra_used"] <= p["prior_extra_available"]
    ):
        raise ValueError("Проверьте использование 1% между годами")
    used = sum(x["deduction"] for x in patents.values())
    available = fixed + p["extra_used"] + p["prior_extra_used"] - used
    if available < 0:
        raise ValueError("Двойной вычет взносов")
    previous = 0
    for q in quarters:
        outlay = 0 if income else q["expenses"] + available
        gross = rub(max(0, q["receipts"] - outlay) * rate / 100)
        minimum = rub(q["receipts"] / 100) if not income and q["period"] == 4 else 0
        deduction = min(gross, rub(available)) if income else 0
        accrued = max(minimum, gross - deduction)
        q.update(
            tax_expense=outlay,
            gross=gross,
            minimum=minimum,
            deduction=deduction,
            accrued=accrued,
            change=accrued - previous,
        )
        previous = accrued
    return dict(
        year=year,
        quarters=quarters,
        actual=totals,
        fixed=fixed,
        extra=extra,
        used_psn=used,
        available_usn=available,
        patent_tax={k: v["cost"] - v["deduction"] for k, v in patents.items()},
        next_psn_check=quarters[-1]["sales"] > (15000000 if year == 2026 else 10000000),
    )


def client_bank(content):
    accounts = set()
    docs = []
    current = None
    for line in content.splitlines():
        key, _, value = line.partition("=")
        if key == "СекцияДокумент":
            current = {"Тип": value}
        elif key == "КонецДокумента":
            docs.append(current)
            current = None
        elif current is not None:
            current[key] = value
        elif key == "РасчСчет":
            accounts.add(value)
    if len(accounts) != 1 or not docs or current is not None:
        raise ValueError("Нужен полный файл одного счёта")
    account = accounts.pop()
    result = []
    for doc in docs:
        incoming = doc.get("ПолучательСчет") == account
        outgoing = doc.get("ПлательщикСчет") == account
        if incoming == outgoing:
            raise ValueError("Проверьте счета документа " + doc["Номер"])
        day = doc["ДатаПоступило" if incoming else "ДатаСписано"]
        amount = number(doc["Сумма"])
        uid = "/".join(
            [
                account,
                day,
                doc["Тип"],
                doc["Номер"],
                doc["ПлательщикСчет"],
                doc["ПолучательСчет"],
            ]
        )
        result.append(
            dict(
                id=uid,
                date=day,
                amount=amount if incoming else -amount,
                mode="?",
                kind="?",
                doc=doc["Номер"],
                description=doc.get("НазначениеПлатежа", ""),
            )
        )
    if len({r["id"] for r in result}) != len(result):
        raise ValueError("Неоднозначные ID выписки")
    return result
