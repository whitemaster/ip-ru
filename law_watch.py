"""Detect changes in official public sources. Never load a taxpayer profile."""

import concurrent.futures
import hashlib
import json
import re
from pathlib import Path

import requests
from lxml import html

from forms import BASE, SCHEMAS

SOURCES = {
    "usn": "taxation/taxes/usn/",
    "patent": "taxation/taxes/patent/",
    "vat": "taxation/taxes/nds_usn/",
    "usn_form": "about_fts/docs/16598752/",
    "advance_form": "about_fts/docs/12964598/",
    "patent_form": "about_fts/docs/11129120/",
    "insurance": "taxation/insprem/",
    "calendar": "service/calendar/",
}


def inspect_source(pair):
    key, url = pair
    response = requests.get(url, timeout=25)
    response.raise_for_status()
    raw = response.content
    if url.endswith(".xsd"):
        if b"schema" not in raw:
            raise ValueError(key)
        data = raw
    else:
        page = html.fromstring(raw.decode("utf-8"))
        for node in page.xpath("//script|//style|//nav|//footer|//header|//noscript"):
            node.drop_tree()
        parts = page.xpath("//p|//li[not(.//li)]|//td|//h2|//h3")
        lines = [" ".join(x.text_content().split()) for x in parts]
        matched = sorted(
            set(
                line
                for line in lines
                if re.search(
                    "взнос|патент|УСН|НДС|срок|декларац|уведомлен|налогов|приказ",
                    line,
                    re.I,
                )
            )
        )
        links = sorted(set(page.xpath('//a[contains(@href,".xsd")]/@href')))
        if len(matched) < 4:
            raise ValueError(key)
        data = "\n".join(matched + links).encode()
    return key, {"url": url, "sha256": hashlib.sha256(data).hexdigest()}


if __name__ == "__main__":
    sources = {k: "https://www.nalog.gov.ru/rn77/" + v for k, v in SOURCES.items()}
    sources.update({k + "_xsd": BASE + v[0] for k, v in SCHEMAS.items()})
    results = {}
    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        for key, future in [
            (k, pool.submit(inspect_source, (k, v))) for k, v in sources.items()
        ]:
            try:
                results[key] = future.result()[1]
            except Exception as error:
                print(key, str(error))
    if len(results) != len(sources):
        raise SystemExit("Неполная проверка ФНС")
    Path("sources.json").write_text(
        json.dumps(results, indent=2, sort_keys=True) + "\n"
    )
