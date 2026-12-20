from datetime import date
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from lxml import etree as xml

from ledger import number, rub

SCHEMAS = {
    "usn": (
        "files/about_fts/docs/xsd/NO_USN_1_030_00_05_09_01.xsd",
        "347cd22afc402ab9b213a876fa3c311a0cb70335f5c42909280d044a196d7a43",
        "5.09",
        "1152017",
    ),
    "notice": (
        "xsd/1047/UT_UVISCHSUMNAL_1_263_00_05_02_01.xsd",
        "bc6b9216a1d69178e698cb9ef0af93cbacd9b4ad86fce60f88ea332b965f58d0",
        "5.02",
        "1110355",
    ),
}
BASE = "https://www.nalog.gov.ru/html/sites/www.new.nalog.ru/"


def schema_for(kind):
    digest = SCHEMAS[kind][1]
    raw = (Path(__file__).parent / "schemas" / (kind + ".xsd")).read_bytes()
    if sha256(raw).hexdigest() != digest:
        raise ValueError("Неверная контрольная сумма XSD")
    return xml.XMLSchema(xml.fromstring(raw))


def declaration(doc, p, r):
    income = p["object"] == "income"
    if number(p["rate"]) != (6 if income else 15):
        raise ValueError("Нужен код основания льготы")
    usn = xml.SubElement(doc, "УСН", ОбНал="1" if income else "2")
    q = r["quarters"]
    changes = [str(x["change"]) for x in q]
    first = (date.fromisoformat(r["period_start"]).month - 1) // 3

    def active_attrs(names, values):
        return dict(zip(names[first:], values[first:]))

    pay = xml.SubElement(
        usn,
        "СумНалПУ_НП" if income else "СумНалПУ_СмНП",
        ОКТМО=p["oktmo"],
        **active_attrs(["АвПУКв", "АвПУУменПг", "АвПУУмен9м"], changes),
    )
    if income:
        pay.set("НалПУУменПер", changes[3])
        calc = xml.SubElement(pay, "РасчНал1", ПризНП="2")
    else:
        xml.SubElement(
            pay,
            (
                "НалПУМин"
                if q[-1]["minimum"] > q[-1]["gross"] and q[-1]["change"] > 0
                else "НалПУУменПер"
            ),
        ).text = changes[3]
        calc = xml.SubElement(pay, "РасчНал2", ИсчислМин=str(q[-1]["minimum"]))

    def series(tag, key):
        values = [str(rub(x[key])) for x in q]
        xml.SubElement(
            calc,
            tag,
            active_attrs(["СумЗаКв", "СумЗаПг", "СумЗа9м", "СумЗаНалПер"], values),
        )

    series("Доход", "receipts")
    if not income:
        for row in q:
            row["base"] = row["receipts"] - row["tax_expense"]
        series("Расход", "tax_expense")
        series("НалБазаУбыт", "base")
    xml.SubElement(
        calc,
        "Ставка",
        active_attrs(
            ["СтавкаКв", "СтавкаПг", "Ставка9м", "СтавкаНалПер"],
            [str(int(number(p["rate"])))] * 4,
        ),
    )
    series("Исчисл", "gross")
    if income:
        series("УменНал", "deduction")
    used = q[-1]["deduction"] if income else rub(r["available_usn"])
    if used:
        fixed = min(used, max(0, rub(r["fixed"] - r["used_psn"])))
        rest = used - fixed
        prior = min(rest, rub(p["prior_extra_used"]))
        xml.SubElement(
            calc,
            "Стр143Разд2.1.1" if income else "Стр223Разд2.2",
            ФиксРазм=str(fixed),
            ДохПрев300=str(rest),
            РасПерТекГод=str(rest - prior),
            РасПерПредГод=str(prior),
        )


def form(kind, p, r, folder, quarter=1):
    path, _, version, knd = SCHEMAS[kind]
    today = date.today()
    office = p["office"]
    inn = p["inn"]
    if (
        not inn
        or not p["oktmo"]
        or not all(p["fio"].get(x) for x in ["Фамилия", "Имя"])
    ):
        raise ValueError("Заполните реквизиты")
    prefix = path.split("/")[-1].split("_1_")[0]
    name = f"{prefix}_{office}_{office}_{inn}_{today:%Y%m%d}_{uuid4()}"
    root = xml.Element("Файл", ИдФайл=name, ВерсПрог="ip-ru 0.1", ВерсФорм=version)
    doc = xml.SubElement(
        root, "Документ", КНД=knd, ДатаДок=today.strftime("%d.%m.%Y"), КодНО=office
    )
    person = xml.SubElement(
        xml.SubElement(doc, "СвНП"), "НПФЛ" if kind == "usn" else "НПИП", ИННФЛ=inn
    )
    signer = xml.SubElement(doc, "Подписант", ПрПодп="1")
    xml.SubElement(person if kind == "usn" else signer, "ФИО", p["fio"])
    if kind == "usn":
        doc.attrib.update(
            dict(Период="34", ОтчетГод=str(p["year"]), НомКорр="0", ПоМесту="120")
        )
        declaration(doc, p, r)
    else:
        if quarter * 3 < date.fromisoformat(r["period_start"]).month:
            raise ValueError("Отчётный период закончился до регистрации ИП")
        value = r["quarters"][quarter - 1]["change"]
        if not value:
            raise ValueError("Нулевой аванс. Уточните необходимость корректировки")
        xml.SubElement(
            doc,
            "УвИсчСумНалог",
            ОКТМО=p["oktmo"],
            КБК=(
                "18210501011011000110"
                if p["object"] == "income"
                else "18210501021011000110"
            ),
            СумНалогАванс=str(value),
            Период="34",
            НомерМесКварт=f"{quarter:02d}",
            Год=str(p["year"]),
        )
    schema_for(kind).assertValid(root)
    target = folder / (name + ".xml")
    target.write_bytes(
        xml.tostring(root, encoding="windows-1251", xml_declaration=True)
    )
    return target
