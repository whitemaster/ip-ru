from decimal import Decimal
from uuid import uuid4

from lxml import etree as xml
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from ledger import number


def sheet(book, title, headers, rows):
    page = book.create_sheet(title)
    page.append(headers)
    for row in rows:
        page.append(row)
        for cell in page[page.max_row]:
            if cell.data_type == "f":
                cell.data_type = "s"
            if cell.data_type == "n":
                cell.number_format = "#,##0.00"
    for cell in page[1]:
        cell.font = Font(color="FFFFFF", bold=True)
        cell.fill = PatternFill("solid", fgColor="13525C")
    page.freeze_panes = "B2"
    for i, col in enumerate(page.columns, 1):
        page.column_dimensions[get_column_letter(i)].width = min(
            65, max(len(str(cell.value)) for cell in col) + 5
        )
    page.sheet_properties.pageSetUpPr.fitToPage = True
    page.page_setup.orientation = "landscape"
    page.page_setup.fitToHeight = 0
    page.print_title_rows = "1:1"
    return page


def books(p, rows, report, path):
    book = Workbook()
    book.remove(book.active)
    sheet(
        book,
        "Титул",
        ["Рабочие регистры ИП", "Значение"],
        [
            [k, p[k]]
            for k in ("year", "name", "inn", "address", "account", "object", "rate")
        ],
    )
    book["Титул"].append(["Начало расчёта", report["period_start"]])
    book["Титул"].append(["Фиксированные взносы", report["fixed"]])
    for i, key in enumerate(report["actual"]):
        lines = []
        total = out = Decimal(0)
        for quarter in range(1, 5):
            before, spent = total, out
            for r in rows:
                if (
                    r["mode"] != key
                    or (int(r["date"][5:7]) - 1) // 3 + 1 != quarter
                    or r["kind"] == "cost"
                ):
                    continue
                value = number(r["amount"])
                if r["kind"] == "expense":
                    if p["object"] == "income":
                        continue
                    out -= value
                    lines.append(
                        [
                            len(lines) + 1,
                            r["date"] + " № " + r["doc"],
                            r["description"],
                            None,
                            -value,
                        ]
                    )
                else:
                    total += value
                    lines.append(
                        [
                            len(lines) + 1,
                            r["date"] + " № " + r["doc"],
                            r["description"],
                            value,
                            None,
                        ]
                    )
            lines.append(
                [None, None, f"Итого за {quarter} квартал", total - before, out - spent]
            )
            lines.append([None, None, "С начала года", total, out])
        header = [
            "№",
            "Дата и документ",
            "Содержание операции",
            "Доходы, ₽",
            "Расходы, ₽",
        ]
        if i:
            header = header[:-1]
            lines = [line[:-1] for line in lines]
        seq = 0
        for line in lines:
            if line[0]:
                seq += 1
                line[0] = seq
        page = sheet(book, "КУДиР I" if not i else f"КУД {i}", header, lines)
        page.oddHeader.center.text = "Черновик • " + key
        if i:
            book["Титул"].append([f"КУД {i}", key])
    sheet(
        book,
        "Расчёт УСН",
        list(report["quarters"][0]),
        [list(q.values()) for q in report["quarters"]],
    )
    book.save(path)


def export_xml(template, schema, mapping, values, output):
    parser = xml.XMLParser(resolve_entities=False, no_network=True)
    tree = xml.parse(str(template), parser)
    if tree.docinfo.doctype:
        raise ValueError("DTD запрещён")
    root = tree.getroot()
    doc = root.find("Документ")
    if doc is None or doc.get("КНД") not in ("1152017", "1110355", "1112021"):
        raise ValueError("Неизвестная форма")
    if not mapping:
        raise ValueError("Пустая карта")
    for attr, key in mapping.items():
        path, field = attr.rsplit("@", 1)
        nodes = root.findall(path)
        if len(nodes) != 1:
            raise ValueError("Нужен один узел " + path)
        nodes[0].set(field, str(values[key]))
    prefix, sep, old = root.attrib["ИдФайл"].rpartition("_")
    if not sep or not prefix.replace("_", "").isalnum():
        raise ValueError("ИдФайл")
    name = prefix + "_" + str(uuid4())
    root.set("ИдФайл", name)
    xml.XMLSchema(xml.parse(str(schema), parser)).assertValid(tree)
    target = output / (name + ".xml")
    with target.open("xb") as stream:
        tree.write(stream, encoding="windows-1251", xml_declaration=True)
    print("Проверено по предоставленной XSD. Сверить все перенесённые поля:", target)


def fields(report):
    data = {"year": report["year"], "fixed": report["fixed"], "extra": report["extra"]}
    for q in report["quarters"]:
        for k, v in q.items():
            data[f"q{q['period']}.{k}"] = v
    for key, value in report["patent_tax"].items():
        data["patent." + key] = value
    return data
