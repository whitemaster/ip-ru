import unittest
from tempfile import TemporaryDirectory
from unittest.mock import patch
from ip import (
    load,
    Path,
    date,
    generate,
    connect,
    entries,
    import_rows,
    read,
    calculate,
    books,
    export_xml,
    fields,
)
from icalendar import Calendar
from openpyxl import load_workbook
from lxml import etree


class Demo(unittest.TestCase):
    def setUp(self):
        d = TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path = Path(d.name)
        self.p = load(Path("examples/demo.json"))
        self.db = connect(self.path)
        self.addCleanup(self.db.close)
        self.rows = read(Path("examples/demo.csv"))
        import_rows(self.db, self.rows)

    def test_import(self):
        import_rows(self.db, self.rows)
        with self.assertRaises(ValueError):
            import_rows(
                self.db, [dict(self.rows[0], id="X"), dict(self.rows[1], amount=1)]
            )
        self.assertEqual(len(entries(self.db, 2026)), 3)

    def test_bank(self):
        file = self.path / "bank.txt"
        file.write_text(
            "1CClientBankExchange\nРасчСчет=123\nСекцияДокумент=Поручение\nНомер=1\nДатаПоступило=03.02.2026\nСумма=10.50\nПлательщикСчет=321\nПолучательСчет=123\nКонецДокумента",
            encoding="cp1251",
        )
        rows = read(file)
        import_rows(self.db, rows)
        with self.assertRaises(ValueError):
            calculate(self.p, entries(self.db, 2026))
        import_rows(self.db, [dict(rows[0], mode="USN", kind="sale")])
        self.assertEqual(
            calculate(self.p, entries(self.db, 2026))["actual"]["USN"], 1000010.5
        )

    def test_books(self):
        report = calculate(self.p, self.rows)
        self.assertEqual(report["extra"], 13000)
        self.assertEqual(report["quarters"][3]["accrued"], 38610)
        target = self.path / "books.xlsx"
        books(self.p, self.rows, report, target)
        workbook = load_workbook(target)
        self.assertEqual(workbook["КУД 1"]["D2"].value, 2000000)
        self.assertEqual(workbook["КУДиР I"]["D2"].value, 1000000)

    def test_negative(self):
        self.p["patents"][0].update(cost=60000, deduction=60000)
        with self.assertRaises(ValueError):
            calculate(self.p, self.rows)

    def test_limit(self):
        with self.assertRaises(ValueError):
            calculate(
                self.p,
                [
                    dict(self.rows[0], amount=21000000),
                    dict(self.rows[0], kind="refund", amount=-19000000),
                ],
            )

    def test_net(self):
        self.p.update(object="net", rate=15)
        self.rows[2]["amount"] = -999000
        result = calculate(self.p, self.rows)
        self.assertEqual(result["extra"], 3010)
        self.assertEqual(result["quarters"][-1]["accrued"], 10000)

    def test_xml(self):
        template = self.path / "demo.xml"
        schema = self.path / "demo.xsd"
        template.write_text('<Файл ИдФайл="TEST_ab"><Документ КНД="1152017"/></Файл>')
        schema.write_text(
            '<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema"><xs:element name="Файл"><xs:complexType><xs:sequence><xs:element name="Документ"><xs:complexType><xs:attribute name="КНД"/><xs:attribute name="Сумма" type="xs:integer" use="required"/></xs:complexType></xs:element></xs:sequence><xs:attribute name="ИдФайл"/></xs:complexType></xs:element></xs:schema>'
        )
        export_xml(
            template,
            schema,
            {"Документ@Сумма": "q4.accrued"},
            fields(calculate(self.p, self.rows)),
            self.path,
        )
        self.assertEqual(
            etree.parse(str(next(self.path.glob("TEST*"))))
            .find("Документ")
            .get("Сумма"),
            "38610",
        )

    @patch.dict(
        "os.environ",
        CALDAV_URL="https://example.org/cal",
        CALDAV_USER="demo",
        CALDAV_PASSWORD="test",
    )
    @patch("calendar_ru.requests.put")
    def test_calendar(self, put):
        put.return_value.status_code = 201
        raw = generate(self.p, date(2026, 12, 19), date(2027, 12, 31), True)
        events = Calendar.from_ical(raw).walk("VEVENT")
        self.assertEqual(len(events), 26)
        self.assertEqual(len(events), put.call_count)
        self.assertEqual(len({str(e["uid"]) for e in events}), 26)
        self.assertTrue(all(len(e.walk("VALARM")) == 2 for e in events))
        self.assertEqual(
            len(Calendar.from_ical(put.call_args.kwargs["data"]).walk("VEVENT")), 1
        )
        self.assertIn(date(2027, 4, 26), [e.decoded("dtstart").date() for e in events])


class Formats(unittest.TestCase):
    @unittest.skipUnless(__import__("os").getenv("FNS_TEST"), "Live FNS")
    def test_live(self):
        from forms import form

        with TemporaryDirectory() as tmp:
            p = load(Path("examples/demo.json"))
            p.update(
                inn="99" + "0" * 10,
                office="4700",
                oktmo="41000000",
                fio={"Фамилия": "Пример", "Имя": "Тест"},
            )
            for obj, rate in [("income", 6), ("net", 15)]:
                p.update(object=obj, rate=rate)
                for kind in ("usn", "notice"):
                    self.assertTrue(
                        form(
                            kind,
                            p,
                            calculate(p, read(Path("examples/demo.csv"))),
                            Path(tmp),
                        ).exists()
                    )

    @patch.dict("os.environ", GOOGLE_CALENDAR_ID="test")
    @patch("calendar_ru.google_session")
    def test_google(self, session):
        from calendar_ru import publish_google

        client = session.return_value
        client.post.return_value.status_code = 409
        data = generate(
            load(Path("examples/demo.json")), date(2026, 12, 28), date(2026, 12, 28)
        )
        publish_google(data, None)
        self.assertEqual(client.post.call_count, 2)
        body = client.post.call_args.kwargs["json"]
        self.assertEqual(
            [r["minutes"] for r in body["reminders"]["overrides"]], [10080, 1440]
        )
