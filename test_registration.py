from datetime import date
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from lxml import etree

from calendar_ru import deadlines
from forms import form
from ip import onboarding, write
from ledger import calculate, connect, entries, import_rows, read
from patent import optimize
from test_patent import sample


class Registration(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.p = sample()
        self.p.update(
            full_year=False,
            registration_date="2026-07-15",
            patents=[],
            oktmo="41000000",
        )
        self.row = dict(
            date="2026-07-15", mode="USN", kind="sale", amount=1000000, doc="1"
        )

    def test_dates(self):
        for year, day, expected in [
            (2026, "2026-02-28", "47995.80"),
            (2026, "2026-04-16", "40651.25"),
            (2026, "2026-07-01", "28695.00"),
            (2026, "2026-07-15", "26535.16"),
            (2026, "2026-12-31", "154.27"),
            (2027, "2027-07-01", "30577.00"),
        ]:
            with self.subTest(day=day):
                self.p.update(year=year, registration_date=day)
                r = calculate(self.p, [])
                self.assertEqual(r["fixed"], Decimal(expected))
                self.assertEqual(r["extra"], 0)
                self.assertEqual(r["period_start"], day)
        self.p.update(full_year=True, registration_date="2026-07-01")
        self.assertEqual(calculate(self.p, [])["fixed"], 61154)

    def test_errors(self):
        for day in (None, "2026-02-30", "2027-01-01", "2025-12-01"):
            with self.assertRaises(ValueError):
                calculate(dict(self.p, registration_date=day), [])
        with self.assertRaises(ValueError):
            calculate(dict(self.p, closure_date="2026-11-01"), [])
        with self.assertRaises(ValueError):
            calculate(self.p, [dict(self.row, date="2026-07-14")])
        with self.assertRaises(ValueError):
            calculate(dict(self.p, patents=sample()["patents"]), [])

    def test_import_rollback(self):
        db = connect(self.folder)
        self.addCleanup(db.close)
        row = read(Path("examples/demo.csv"))[1]
        with self.assertRaises(ValueError):
            import_rows(
                db,
                [dict(row, id="new", date="2026-07-15"), row],
                registered=date(2026, 7, 15),
            )
        self.assertEqual(entries(db, 2026), [])

    def test_forms(self):
        for obj, rate in [("income", 6), ("net", 15)]:
            p = dict(self.p, object=obj, rate=rate)
            result = calculate(p, [self.row])
            self.assertEqual(result["extra"], 7000)
            self.assertEqual(result["quarters"][0]["tax_expense"], 0)
            self.assertEqual(result["quarters"][1]["change"], 0)
            tree = etree.parse(str(form("usn", p, result, self.folder)))
            self.assertFalse(
                tree.xpath("//@СумЗаКв | //@СумЗаПг | //@СтавкаКв | //@СтавкаПг")
            )
            self.assertEqual(tree.xpath("//@ФиксРазм"), ["26535"])
            with self.assertRaises(ValueError):
                form("notice", p, result, self.folder, 2)
            form("notice", p, result, self.folder, 3)

    def test_patent_balance(self):
        patent = dict(
            sample()["patents"][0], start="2026-07-15", due=["2026-12-28"], deduction=0
        )
        self.p.update(patents=[patent])
        res = optimize(self.p, [self.row])
        self.assertEqual(res["additional_patent_deductions"], {"P1": 26535})
        patent["deduction"] = 26536
        with self.assertRaises(ValueError):
            calculate(self.p, [self.row])

    def test_calendar(self):
        events = list(deadlines(self.p))
        self.assertTrue(all(day >= date(2026, 7, 15) for day, _ in events))
        self.assertFalse(
            any("2025" in t or (d.year == 2026 and "полугодие" in t) for d, t in events)
        )
        self.assertTrue(any("декларация ИП за 2026" in t for _, t in events))
        self.p.update(registration_date="2026-12-31")
        self.assertTrue(any("уточнить срок" in t for _, t in deadlines(self.p)))

    def test_onboarding(self):
        path = self.folder / "profile.json"
        self.p.update(name="", registration_date=None)
        write(path, self.p)
        self.assertIn("registration_date", onboarding(path)["calculate"])
        self.p.update(registration_date="2026-06-01")
        write(path, self.p)
        self.assertNotIn("registration_date", onboarding(path)["calculate"])
