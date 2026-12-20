import argparse
import csv
import json
import os
import sys
from contextlib import closing
from datetime import date
from decimal import Decimal as D
from pathlib import Path
from uuid import uuid4

import tasks
from calendar_ru import generate, publish_google
from ledger import (
    FIELDS,
    RULES,
    calculate,
    connect,
    entries,
    import_rows,
    number,
    read,
    registration,
)
from reports import books, export_xml, fields
from storage import check_private, default_folder


def load(path):
    return json.loads(path.read_text(encoding="utf8"), parse_float=D)


def dump(data):
    return json.dumps(data, ensure_ascii=False, default=str, indent=2)


def write(path, data):
    path.write_text(dump(data), encoding="utf8")


def onboarding(profile):
    """Return missing field names only. Never echo private profile values."""
    if not profile.exists():
        return {"state": "new"}
    p = load(profile)
    if p.get("demo") or p.get("name") == "Учебный ИП":
        return {"state": "demo"}

    def missing(keys):
        result = []
        for key in keys.split():
            value = p
            for part in key.split("."):
                value = value.get(part) if isinstance(value, dict) else None
            if value is None or not str(value).strip():
                result.append(key)
        return result

    calc = missing("year region object rate employees vat previous_vat_income")
    if p.get("full_year") is not True and not p.get("registration_date"):
        calc.append("registration_date")
    if p.get("patents"):
        calc += missing("previous_sales")
    elif p.get("uses_patents") is not False:
        calc.append("patents" if p.get("uses_patents") else "uses_patents")
    identity = missing("inn fio.Фамилия fio.Имя")
    office = [] if not missing("patent_office") else missing("office")
    return {
        "state": "existing",
        "calculate": calc,
        "bank": missing("bik bank_name correspondent_account account"),
        "books": missing("name inn address account"),
        "usn": identity + missing("office oktmo"),
        "patent": identity + office + missing("ogrnip"),
        "reduce": identity + office,
    }


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description="ИП РФ • локальный учёт")
    parser.add_argument(
        "--dir",
        type=Path,
        default=default_folder(),
    )
    parser.add_argument(
        "command",
        choices="tasks onboard review patent reduce optimize init demo import journal ens reconcile calculate books calendar xml usn notice finance".split(),
    )
    parser.add_argument("files", nargs="*", type=Path)
    parser.add_argument("--year", type=int, choices=sorted(RULES))
    parser.add_argument("--start", type=date.fromisoformat, default=date.today())
    parser.add_argument("--end", type=date.fromisoformat, default=date(2027, 12, 31))
    parser.add_argument("--publish-caldav", action="store_true")
    parser.add_argument("--publish-google", action="store_true")
    parser.add_argument("--quarter", type=int, choices=[1, 2, 3])
    parser.add_argument("--role", choices=("supplier", "buyer", "unknown", "other"))
    parser.add_argument("--goal", action="append")
    tasks.add_options(parser)
    args = parser.parse_args()
    folder = args.dir.expanduser().resolve()
    if folder.is_relative_to(Path(__file__).resolve().parent) or any(
        (d / ".git").exists() for d in (folder, *folder.parents)
    ):
        raise ValueError("Хранилище должно быть вне Git")
    check_private(folder, create=args.command in ("init", "demo", "review"))
    profile = folder / "profile.json"
    cmd = args.command
    if cmd == "onboard":
        print(dump(onboarding(profile)))
        return
    if args.year is not None and cmd != "init":
        parser.error("--year применяется только при создании профиля")
    if cmd == "review":
        from contract_review import review

        print(review(args.files, folder, args.role, args.goal))
        return
    if cmd in ("init", "demo"):
        if profile.exists() or (folder / "ledger.sqlite").exists():
            raise ValueError("Профиль уже есть")
        examples = Path(__file__).parent / "examples"
        p = load(examples / "demo.json")
        p["calendar_id"] = uuid4().hex
        if cmd == "init":
            p.update(
                year=args.year if args.year is not None else p["year"],
                uses_patents=None,
                patents=[],
                name="",
                region="",
                object=None,
                rate=None,
                employees=None,
                vat=None,
                full_year=None,
                registration_date=None,
                previous_sales=None,
                previous_vat_income=None,
            )
        else:
            p["demo"] = True
            with closing(connect(folder)) as db:
                import_rows(db, read(examples / "demo.csv"))
        write(profile, p)
        print(profile)
        return
    p = load(profile)
    if cmd in (
        "calculate",
        "calendar",
        "usn",
        "notice",
        "patent",
        "reduce",
        "optimize",
        "xml",
    ) and not p.get("demo"):
        from law_watch import local_alert

        warning = local_alert()
        if warning:
            print(warning, file=sys.stderr)
    if cmd == "tasks":
        print(dump(tasks.run(folder, p, args)))
        return
    if cmd == "patent":
        from patent import draft

        draft(p, folder)
        return
    if cmd == "calendar":
        if not date(2026, 1, 1) <= args.start <= args.end <= date(2027, 12, 31):
            raise ValueError("Сроки проверены для 2026–2027")
        data = generate(p, args.start, args.end, args.publish_caldav)
        target = folder / "tax.ics"
        target.write_bytes(data)
        if args.publish_google:
            publish_google(data, folder)
        print(target, data.count(b"BEGIN:VEVENT"), "событий")
        return
    db = connect(folder)
    if cmd == "import":
        if not args.files:
            raise ValueError("Нужна выписка")
        import_rows(
            db,
            [row for path in args.files for row in read(path)],
            registered=registration(p),
        )
    rows = entries(db, p["year"])
    if cmd in ("journal", "import"):
        with (folder / "journal.csv").open(
            "w", encoding="utf-8-sig", newline=""
        ) as stream:
            writer = csv.DictWriter(stream, FIELDS, delimiter=";")
            writer.writeheader()
            writer.writerows(rows)
        print(
            len(rows),
            "операций за год, требуют разбора:",
            sum(r["mode"] == "?" for r in rows),
        )
    elif cmd == "ens":
        planned, actual = args.files

        def by_key(path):
            totals = {}
            for line in read(path):
                key = "/".join(line[k] for k in ("kbk", "oktmo", "period", "due"))
                totals[key] = totals.get(key, 0) + number(line["amount"])
            return totals

        a, b = by_key(planned), by_key(actual)
        delta = {
            k: a.get(k, 0) - b.get(k, 0)
            for k in sorted(a.keys() | b.keys())
            if a.get(k, 0) != b.get(k, 0)
        }
        write(folder / "ens.json", delta)
        print(dump(delta))
    elif cmd == "reconcile":
        expected = {r["id"]: number(r["amount"]) for r in rows}
        actual = {}
        for source in read(args.files[0]):
            key = str(source["id"])
            if key in actual:
                raise ValueError("Дубль " + key)
            actual[key] = number(source["amount"])
        print(
            dump(
                {
                    k: [expected.get(k), actual.get(k)]
                    for k in sorted(actual.keys() | expected.keys())
                    if expected.get(k) != actual.get(k)
                }
            )
        )
    elif cmd == "finance":
        cash = number(p["opening"])
        months = {}
        for row in rows:
            month = row["date"][:7]
            value = number(row["amount"])
            cash += value
            months[month] = months.get(month, 0) + value
        print(dump(dict(cash=cash, monthly_net=months)))
    else:
        if (p["patents"] and p.get("previous_sales") is None) or any(
            p.get(k) is None for k in ("previous_vat_income", "rate", "object")
        ):
            raise ValueError("Заполните профиль")
        if cmd == "optimize":
            from patent import optimize

            print(dump(optimize(p, rows)))
            return
        report = calculate(p, rows)
        if cmd == "reduce":
            from patent import draft

            draft(p, folder, report)
            return
        write(folder / "calculation.json", report)
        write(folder / "fields.json", fields(report))
        if cmd in ("notice", "usn"):
            from forms import form

            if cmd == "notice" and args.quarter is None:
                raise ValueError("Нужен --quarter 1, 2 или 3")
            print(form(cmd, p, report, folder, args.quarter))
        elif cmd == "books":
            books(p, rows, report, folder / "books.xlsx")
        elif cmd == "xml":
            template, schema, mapping = args.files
            export_xml(template, schema, load(mapping), fields(report), folder)
        else:
            print(dump(report))


if __name__ == "__main__":
    main()
