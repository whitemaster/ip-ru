import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from zipfile import ZipFile

from reportlab.pdfgen.canvas import Canvas

from contract_review import review


class ReviewTest(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)

    def test_roles(self):
        doc = self.folder / "deal.md"
        doc.write_text(
            "4. Оплата после подписания акта.\n5. Исключительные права с момента создания."
        )
        (self.folder / "interests.json").write_text(
            '{"role":"supplier","goals":["Сохранить библиотеку"]}'
        )
        first = review([doc], self.folder, None, None)
        second = review([doc], self.folder, "buyer", ["Получить исходники"])
        a, b = [json.loads(f.read_text()) for f in (first, second)]
        self.assertNotEqual(a["focus"], b["focus"])
        self.assertEqual(b["goals"], ["Получить исходники"])
        self.assertEqual(a["goals"], ["Сохранить библиотеку"])
        self.assertEqual(a["index"]["Оплата"], ["Д1 текст строка 1"])
        self.assertTrue(a["sources"][0]["lines"][1]["questions"])

    def test_attachments(self):
        doc = self.folder / "deal.docx"
        with ZipFile(doc, "w") as z:
            z.writestr(
                "word/document.xml",
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:tbl><w:p><w:r><w:t>Техническое задание</w:t></w:r><w:del><w:r><w:delText>Удалено</w:delText></w:r></w:del></w:p></w:tbl></w:document>',
            )
        pdf = self.folder / "appendix.pdf"
        canvas = Canvas(str(pdf))
        canvas.showPage()
        canvas.save()
        result = json.loads(review([doc, pdf], self.folder, "unknown", []).read_text())
        first, second = result["sources"]
        self.assertTrue(first["warnings"])
        self.assertEqual(first["lines"][0]["text"], "Техническое задание")
        self.assertIn("Страница 1", second["warnings"][0])
