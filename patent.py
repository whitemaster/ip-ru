"""Patent drafts for a registered sole proprietor signing personally."""

import os
import re
from copy import deepcopy
from datetime import date
from uuid import uuid4

from lxml import etree as xml
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import simpleSplit
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

from ledger import calculate, number


def digits(value, n):
    if not re.fullmatch("[0-9]{" + str(n) + "}", str(value)):
        raise ValueError(f"Ожидалось {n} цифр")
    return str(value)


def amount(value):
    value = number(value)
    if value < 0 or value != int(value) or value >= 10**13:
        raise ValueError("Введите целые рубли от нуля")
    return int(value)


def period(item):
    start, end = [date.fromisoformat(item[k]) for k in ("start", "end")]
    if start.year != end.year or end < start:
        raise ValueError("Проверьте срок патента")
    return start.strftime("%d.%m.%Y"), end.strftime("%d.%m.%Y")


def application(doc, p):
    a = p["application"]
    start, end = period(a)
    code = digits(a["code"], 6)
    region = digits(a["region"], 2)
    if (
        code[2:4] != region
        or code[:2] in ("10", "11", "32", "33", "19", "45", "46", "47", "48", "65")
        or a["sheet"] != "A"
    ):
        raise ValueError("Проверьте регион и применимость листа А")
    if not 1 <= len(a["activity"].strip()) <= 1200:
        raise ValueError("Укажите вид деятельности по региональному закону")
    office = digits(a["registration_office"], 4)
    if a.get("address") or a.get("workers") != 0:
        raise ValueError("Только лист А без определённого адреса и работников")
    node = xml.SubElement(
        doc,
        "ЗПУСН",
        ПрПат="1",
        ДатаНачПат=start,
        ДатаОкПат=end,
        НаимВД=a["activity"],
        КодВД=code,
        ПрНаемРаб="2",
        ЧислНаемРаб="0",
    )
    place = xml.SubElement(node, "СвМестПД", КодРегион=region)
    xml.SubElement(place, "КодНОУчет").text = office
    return [
        ("ОГРНИП", p["ogrnip"]),
        ("Период", start + " — " + end),
        ("Вид деятельности", a["activity"]),
        ("Код деятельности", code),
        ("Регион", region),
        ("Инспекция по месту учёта", office),
        ("Количество работников", "0"),
    ]


def free_funds(p, r):
    reserved = amount(p["usn_reserved"])
    # Only whole rubles can be allocated without exceeding the balance.
    total = amount(int(r["fixed"] + p["extra_used"] + p["prior_extra_used"]))
    if reserved + amount(r["used_psn"]) > total:
        raise ValueError("Взносы уже использованы")
    return total - reserved


def reduction(doc, p, r):
    requested = p["reduction"]
    if not requested or set(requested) - set(r["patent_tax"]):
        raise ValueError("Проверьте список патентов")
    total = free_funds(p, r)
    prior = amount(r["used_psn"])
    current = sum(amount(x) for x in requested.values())
    remain = total - prior - current
    if remain < 0:
        raise ValueError("Превышен доступный остаток взносов")
    node = xml.SubElement(doc, "УвУмНалСумСВ", ГодДействПат=str(p["year"]))
    lines = [("Налоговый год", p["year"])]
    seen = set()
    for item in p["patents"]:
        key = item["id"]
        num = str(item["number"])
        if num in seen or not re.fullmatch("[0-9]{1,13}", num):
            raise ValueError("Неверный или повторный номер патента")
        seen.add(num)
        if key not in requested:
            continue
        start, end = period(item)
        old = amount(item["deduction"])
        cost = amount(item["cost"])
        new = amount(requested[key])
        if not 0 < new <= cost - old:
            raise ValueError("Проверьте остаток патента")
        xml.SubElement(
            node,
            "СвПатентУмНал",
            НомерПат=num,
            ДатаНачПат=start,
            ДатаКонПат=end,
            ПрНП="2",
            СумНалПатУм=str(cost),
            СумСВУмНал=str(new),
            СумСВУменУчт=str(old),
        )
        lines.extend(
            [
                ("Патент № " + num, start + " — " + end),
                ("Стоимость / ранее учтено", f"{cost} / {old} ₽"),
                ("Уменьшение сейчас", f"{new} ₽"),
            ]
        )
    xml.SubElement(
        node,
        "СумСВУмНал",
        ОбщСумУплСВ=str(total),
        ОбщСумСВУмен=str(current),
        ОбщСумСВУменУчт=str(prior),
        СумСВОст=str(remain),
    )
    return lines + [
        ("Взносы для ПСН", total),
        ("Ранее учтено по ПСН", prior),
        ("Всего к уменьшению", current),
        ("Остаток взносов", remain),
    ]


def optimize(p, rows):
    r = calculate(p, rows)
    funds = free_funds(p, r) - r["used_psn"]
    proposal = deepcopy(p)
    allocation = {}
    for item in proposal["patents"]:
        add = min(amount(funds), amount(item["cost"] - item["deduction"]))
        if add:
            allocation[item["id"]] = add
        item["deduction"] += add
        funds -= add

    def taxes(report):
        return report["quarters"][-1]["accrued"] + sum(report["patent_tax"].values())

    before = taxes(r)
    after = taxes(calculate(proposal, rows))
    return dict(
        current_tax=before,
        patent_first_tax=after,
        saving=before - after,
        additional_patent_deductions=allocation,
    )


def preview(path, title, knd, lines):
    default_font = (
        os.path.join(os.environ["SystemRoot"], "Fonts", "arial.ttf")
        if os.name == "nt"
        else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
    )
    font = os.environ.get("IP_FONT", default_font)
    pdfmetrics.registerFont(TTFont("Body", font))
    canvas = Canvas(str(path), pagesize=A4)

    def header():
        canvas.setFillColorRGB(0.06, 0.35, 0.34)
        canvas.setFont("Body", 10)
        canvas.drawString(
            40,
            795,
            "ИП    /    КНД " + knd + "    •    ДЛЯ СВЕРКИ    •    НЕ ДЛЯ ПОДАЧИ",
        )
        canvas.setFont("Body", 18)
        canvas.drawString(40, 754, title)
        return 712

    y = header()
    for key, value in lines:
        parts = simpleSplit(str(value), "Body", 11, 298)
        if y - len(parts) * 16 < 40:
            canvas.showPage()
            y = header()
        canvas.setFillColorRGB(0.23, 0.37, 0.43)
        canvas.setFont("Body", 10)
        canvas.drawString(40, y, key)
        canvas.setFillColorRGB(0.07, 0.15, 0.21)
        canvas.setFont("Body", 11)
        for part in parts:
            canvas.drawString(255, y, part)
            y -= 16
        y -= 16
    canvas.save()


def draft(p, folder, report=None):
    new = report is None
    prefix, version, knd, title = (
        ("SR_ZPUSN", "5.10", "1150010", "Заявление на получение патента")
        if new
        else ("UT_UVUMNALPNS", "5.02", "1112021", "Уведомление об уменьшении патента")
    )
    office = digits(p.get("patent_office") or p["office"], 4)
    inn = digits(p["inn"], 12)
    today = date.today()
    name = f"{prefix}_{office}_{office}_{inn}_{today:%Y%m%d}_{uuid4()}"
    root = xml.Element("Файл", ИдФайл=name, ВерсФорм=version, ВерсПрог="ip-ru")
    doc = xml.SubElement(
        root, "Документ", КНД=knd, ДатаДок=today.strftime("%d.%m.%Y"), КодНО=office
    )
    person = xml.SubElement(xml.SubElement(doc, "СвНП"), "НПИП")
    if new:
        person.attrib.update(dict(ИННИП=inn, ОГРНИП=digits(p["ogrnip"], 15)))
    else:
        person.set("ИННФЛ", inn)
    fio = {
        key: p["fio"][key]
        for key in ("Фамилия", "Имя", "Отчество")
        if p["fio"].get(key)
    }
    if not {"Фамилия", "Имя"} <= fio.keys() or any(len(v) > 60 for v in fio.values()):
        raise ValueError("ФИО")
    xml.SubElement(person, "ФИО" if new else "ФИОИП", fio)
    xml.SubElement(doc, "Подписант", ПрПодп="1")
    lines = [
        ("Дата", doc.get("ДатаДок")),
        ("ИП", " ".join(fio.values())),
        ("ИНН", inn),
        ("ИФНС", office),
    ]
    lines += application(doc, p) if new else reduction(doc, p, report)
    schema = folder / (knd + ".xsd")
    if schema.exists():
        parser = xml.XMLParser(no_network=True, resolve_entities=False)
        xml.XMLSchema(xml.parse(str(schema), parser)).assertValid(root)
        status = "Проверено по предоставленной XSD"
    else:
        status = "Черновик без проверки XSD"
    raw = xml.tostring(root, encoding="windows-1251", xml_declaration=True)
    xml.fromstring(raw)
    preview(folder / (name + ".pdf"), title, knd, lines + [("Статус XML", status)])
    target = folder / (name + ".xml")
    target.write_bytes(raw)
    print(status, target)
    return target
