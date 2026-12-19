from datetime import date
from uuid import uuid4
from lxml import etree as xml
from ledger import rub, number
from hashlib import sha256
import requests

SCHEMAS = {
    "usn": (
        "files/about_fts/docs/xsd/NO_USN_1_030_00_05_09_01.xsd",
        "df903e5cf615e2b4825f1ee7fd5ce724cc34b624910f5b54dcc9d455b7c8af04",
        "5.09",
        "1152017",
    ),
    "notice": (
        "xsd/1047/UT_UVISCHSUMNAL_1_263_00_05_02_01.xsd",
        "b1c409bd43a8db9f8ad446e16803bfe7fbb964fa753031666478870e6d6c9a89",
        "5.02",
        "1110355",
    ),
}
BASE = "https://www.nalog.gov.ru/html/sites/www.new.nalog.ru/"


def schema_for(kind, folder):
    path, digest, *_ = SCHEMAS[kind]
    file = folder / path.split("/")[-1]
    if not file.exists():
        response = requests.get(BASE + path, timeout=20)
        response.raise_for_status()
        if sha256(response.content).hexdigest() != digest:
            raise ValueError("Сверить новую версию XSD")
        file.write_bytes(response.content)
    raw = file.read_bytes()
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
    pay = xml.SubElement(
        usn,
        "СумНалПУ_НП" if income else "СумНалПУ_СмНП",
        ОКТМО=p["oktmo"],
        АвПУКв=changes[0],
        АвПУУменПг=changes[1],
        АвПУУмен9м=changes[2],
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
            dict(zip(["СумЗаКв", "СумЗаПг", "СумЗа9м", "СумЗаНалПер"], values)),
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
        {
            k: str(int(number(p["rate"])))
            for k in ("СтавкаКв", "СтавкаПг", "Ставка9м", "СтавкаНалПер")
        },
    )
    series("Исчисл", "gross")
    if income:
        series("УменНал", "deduction")
    used = q[-1]["deduction"] if income else rub(r["available_usn"])
    if used:
        fixed = min(used, max(0, r["fixed"] - r["used_psn"]))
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
    schema_for(kind, folder).assertValid(root)
    target = folder / (name + ".xml")
    target.write_bytes(
        xml.tostring(root, encoding="windows-1251", xml_declaration=True)
    )
    return target
