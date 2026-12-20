"""Local evidence index for a contextual contract review."""

import json
import re
from pathlib import Path
from tempfile import mkdtemp
from zipfile import ZipFile

from lxml import etree
from pypdf import PdfReader

TOPICS = {
    "Предмет и объём": r"предмет|техническ\w* задани|обязуется|спецификац|приложени",
    "Оплата": r"оплат|цен[ауые]|стоимост|аванс|расч[её]т|вознагражден|ндс",
    "Срок и приёмка": r"при[её]м|подписани\w* акта|замечани|срок|счита\w+ принят",
    "Ответственность": r"ответствен|штраф|пен[яиеюь]|неустой|убыт|ущерб|возмещен",
    "Изменение и выход": r"односторонн|расторж|отказ|изменени|пролонг",
    "Права на результат": r"исключительн|лиценз|исходн|интеллектуальн|репозитор|авторск",
    "Конфиденциальность и ПД": r"персональн|конфиденц|разглаш|коммерческ\w+ тайн",
    "Споры": r"подсудност|арбитраж|претензи|применимое право|спор",
}
# Signals locate clauses for follow-up. Their effect depends on surrounding text.
SIGNALS = [
    (
        r"в одностороннем порядке|без согласия|по своему усмотрению",
        "Кто может менять условия и как возразить?",
    ),
    (
        r"упущенн\w+ выгод|в полном объ[её]ме|без ограничени|за каждый день",
        "У кого возникает ответственность и каков совокупный предел?",
    ),
    (
        r"все права|с момента создан|исключительн\w+ прав",
        "Какие результаты и прежние разработки охвачены?",
    ),
    (
        r"безвозмезд|без дополнительной оплаты|любые доработки",
        "Где граница включённых работ?",
    ),
    (
        r"поступлени\w+ (?:денежных )?средств от|после подписания акта",
        "От чего зависит срок расчёта, если третье лицо или сторона бездействует?",
    ),
    (
        r"счита\w+ принят|молчани|автоматически продле",
        "Что произойдёт при пропуске срока возражений?",
    ),
]
ROLES = {
    "supplier": "Исполнитель или поставщик",
    "buyer": "Заказчик или покупатель",
    "other": "Иная роль — уточнить по контексту",
    "unknown": "Роль требует уточнения",
}
FOCUS = {
    "supplier": "Срок оплаты, предел доработок, задержки заказчика, права на прежние наработки.",
    "buyer": "Измеримый результат, возврат аванса, приёмка, гарантия, исходники и права использования.",
    "other": "Уточнить выгоду и обязанности стороны по виду договора.",
    "unknown": "Сопоставить последствия для обеих сторон до уточнения роли.",
}


def extract(path, warnings):
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        for n, page in enumerate(PdfReader(path).pages, 1):
            text = page.extract_text() or ""
            if len(re.sub(r"\s", "", text)) < 40:
                warnings.append(f"Страница {n} требует визуальной проверки или OCR")
            yield f"стр. {n}", text
    elif suffix == ".docx":
        ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        with ZipFile(path) as archive:
            parts = ["word/document.xml"] + sorted(
                name
                for name in archive.namelist()
                if re.fullmatch(
                    r"word/(header\d+|footer\d+|footnotes|endnotes|comments)\.xml", name
                )
            )
            for part in parts:
                root = etree.fromstring(
                    archive.read(part),
                    etree.XMLParser(resolve_entities=False, no_network=True),
                )
                if any(
                    root.find(".//" + ns + tag) is not None
                    for tag in ("ins", "del", "moveFrom", "moveTo", "drawing", "pict")
                ):
                    warnings.append(
                        f"{part} содержит правки или графику. Сверьте отображаемую версию."
                    )
                for n, para in enumerate(root.iter(ns + "p"), 1):
                    yield (
                        f"{Path(part).stem} ¶{n}",
                        "".join(
                            t.text or ""
                            for t in para.iter(ns + "t")
                            if not any(
                                a.tag in (ns + "del", ns + "moveFrom")
                                for a in t.iterancestors()
                            )
                        ),
                    )
    elif suffix in (".txt", ".md"):
        yield "текст", path.read_text(encoding="utf-8-sig")
    else:
        raise ValueError("Поддерживаются DOCX, PDF с текстовым слоем, TXT и MD")


def review(files, folder, role, goals):
    if not files:
        raise ValueError("Приложите договор")
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    settings = folder / "interests.json"
    prefs = json.loads(settings.read_text(encoding="utf8")) if settings.exists() else {}
    role = role or prefs.get("role", "unknown")
    goals = goals or prefs.get("goals", [])
    if (
        role not in ROLES
        or not isinstance(goals, list)
        or not all(isinstance(g, str) for g in goals)
    ):
        raise ValueError("Проверьте роль и список целей в interests.json")
    sources = []
    index = {title: [] for title in TOPICS}
    for i, path in enumerate(files, 1):
        warnings = []
        lines = []
        for location, content in extract(path, warnings):
            for n, line in enumerate(content.splitlines(), 1):
                text = " ".join(line.split())
                if not text:
                    continue
                ref = f"Д{i} {location} строка {n}"
                for title, pattern in TOPICS.items():
                    if re.search(pattern, text, re.I):
                        index[title].append(ref)
                lines.append(
                    dict(
                        ref=ref,
                        text=text,
                        questions=[
                            q
                            for pattern, q in SIGNALS
                            if re.search(pattern, text, re.I)
                        ],
                    )
                )
        if not lines:
            warnings.append("Текст отсутствует. Нужен читаемый оригинал или OCR.")
        sources.append(dict(id=f"Д{i}", name=path.name, warnings=warnings, lines=lines))
    result = dict(
        role=ROLES[role], focus=FOCUS[role], goals=goals, sources=sources, index=index
    )
    target = Path(mkdtemp(prefix="review-", dir=folder)) / "evidence.json"
    target.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf8")
    return target
