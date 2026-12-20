from tempfile import TemporaryDirectory
from unittest import TestCase

from ip import Path, calculate, load, read
from patent import draft, optimize, xml


def sample():
    p = load(Path("examples/demo.json"))
    p.update(
        inn="99" + "0" * 10,
        ogrnip="3" + "0" * 14,
        office="4700",
        fio={"Имя": "Пример", "Фамилия": "Тест"},
        usn_reserved=0,
        application=dict(
            sheet="A",
            start="2027-01-01",
            end="2027-12-31",
            code="624701",
            region="47",
            workers=0,
            registration_office="4700",
            activity="Разработка компьютерного программного обеспечения",
        ),
    )
    p["patents"][0].update(number="1", deduction=10000)
    p["reduction"] = {"P1": 20000}
    return p


class Patents(TestCase):
    def setUp(self):
        self.p = sample()
        self.rows = read(Path("examples/demo.csv"))
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)

    def test_apply(self):
        path = draft(self.p, self.folder)
        self.assertEqual(xml.parse(str(path)).find(".//ЗПУСН").get("КодВД"), "624701")
        self.assertTrue(path.with_suffix(".pdf").exists())

    def test_reduce(self):
        self.p["patents"].append(dict(self.p["patents"][0], id="P2", number="2"))
        self.p["reduction"]["P2"] = 3000
        path = draft(self.p, self.folder, calculate(self.p, self.rows))
        node = xml.parse(str(path)).find(".//УвУмНалСумСВ")
        self.assertEqual(len(node.findall("СвПатентУмНал")), 2)
        self.assertEqual(node.find("СумСВУмНал").get("СумСВОст"), "14390")

    def test_double(self):
        self.p["usn_reserved"] = 30000
        with self.assertRaises(ValueError):
            draft(self.p, self.folder, calculate(self.p, self.rows))

    def test_compare(self):
        result = optimize(self.p, self.rows)
        self.assertEqual(result["saving"], 0)
        self.assertEqual(self.p["patents"][0]["deduction"], 10000)
