"""Monitor public documents independently. No taxpayer profile or credentials."""

import argparse
import concurrent.futures
import hashlib
import json
import os
import re
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

import requests
from lxml import etree, html

from forms import BASE, SCHEMAS

ROOT = Path(__file__).resolve().parent
BASELINE = ROOT / "sources.json"
STATE = ROOT / ".law-watch.json"
MAX_AGE = timedelta(days=8)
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
PRIMARY = {k: "https://www.nalog.gov.ru/rn77/" + v for k, v in SOURCES.items()}
PRIMARY.update({k + "_xsd": BASE + v[0] for k, v in SCHEMAS.items()})
BACKUP = {
    "code_part2": "https://pravo.gov.ru/proxy/ips/?docbody=&nd=102067058",
    "tax_changes_2026": "https://www.nalog.gov.ru/rn77/promo/new2026/",
}
URLS = {**PRIMARY, **BACKUP}
PUBLICATIONS = "https://publication.pravo.gov.ru/"
ISSUE = "Мониторинг законодательства ИП"
LIMIT = 32 * 1024 * 1024


def fingerprint(key, raw):
    if not raw or len(raw) > LIMIT:
        raise ValueError(key)
    if key.endswith("_xsd"):
        schema = etree.fromstring(
            raw, etree.XMLParser(resolve_entities=False, no_network=True)
        )
        if (
            schema.tag != "{http://www.w3.org/2001/XMLSchema}schema"
            or not schema.findall(".//{http://www.w3.org/2001/XMLSchema}element")
        ):
            raise ValueError(key)
        data = raw
    else:
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("cp1251")
        page = html.fromstring(text)
        for node in page.xpath("//script|//style|//nav|//footer|//header|//noscript"):
            node.drop_tree()
        if key in BACKUP:
            body = " ".join(page.text_content().split())
            required = (
                ("налоговый кодекс", "346.12", "346.43")
                if key == "code_part2"
                else ("2026", "УСН", "НДС")
            )
            if (
                not all(term.casefold() in body.casefold() for term in required)
                or len(body) < 1000
            ):
                raise ValueError(key)
            data = body.encode()
        else:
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
    return hashlib.sha256(data).hexdigest()


def fetch(key):
    url = URLS[key]
    with requests.get(url, timeout=(8, 25), stream=True) as response:
        response.raise_for_status()
        dest = urlsplit(response.url)
        if dest.scheme != "https" or dest.hostname != urlsplit(url).hostname:
            raise ValueError(key)
        raw = bytearray()
        for chunk in response.iter_content(65536):
            raw.extend(chunk)
            if len(raw) > LIMIT:
                raise ValueError(key)
        return fingerprint(key, bytes(raw))


def snapshot(keys, previous, today, read=fetch):
    state = dict(previous)
    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        jobs = {k: pool.submit(read, k) for k in keys}
        for k, job in jobs.items():
            item = dict(previous.get(k, {}))
            item["attempt"] = today.isoformat()
            try:
                digest = job.result()
            except requests.HTTPError as exc:
                item["error"] = f"HTTP {exc.response.status_code}"
            except (requests.RequestException, OSError):
                item["error"] = "Ошибка доступа"
            except (ValueError, etree.LxmlError):
                item["error"] = "Не удалось проверить содержимое"
            else:
                item = {
                    "attempt": today.isoformat(),
                    "last": today.isoformat(),
                    "sha256": digest,
                }
            state[k] = item
    return state


def save(path, data):
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf8", dir=path.parent, delete=False
    ) as f:
        json.dump(data, f, indent=2, sort_keys=True)
        f.write("\n")
    os.replace(f.name, path)


def report(state, baseline, today):
    lines = [
        "Дата проверки статуса " + today.isoformat(),
        "",
        "| Источник | Доступ | Последний успех | Сравнение |",
        "|---|---|---|---|",
    ]
    proposed = dict(baseline)
    problems = []
    for k, url in URLS.items():
        row = state.get(k, {})
        last = row.get("last")
        stale = (
            not last or not timedelta(0) <= today - date.fromisoformat(last) <= MAX_AGE
        )
        error = row.get("error")
        status = error or ("Доступен" if last else "Нет проверки")
        if stale or error:
            problems.append(k)
        if stale and last:
            status += " · данные устарели"
        comparison = "—"
        if not (stale or error) and row.get("sha256"):
            entry = {"url": url, "sha256": row["sha256"]}
            comparison = "Совпадает"
            if baseline.get(k) != entry:
                comparison = "Изменение" if k in baseline else "Первая фиксация"
                proposed[k] = entry
        name = ("Резерв " if k in BACKUP else "") + k
        lines.append(
            f"| [{name}]({url}) | {status} | {last or 'нет данных'} | {comparison} |"
        )
    lines += [
        "",
        f"[Официальное опубликование правовых актов]({PUBLICATIONS})",
        "Резервные публикации не подтверждают актуальность недоступных страниц и XSD. Изменения требуют проверки человеком.",
    ]
    if problems:
        lines.insert(0, "⚠ Неполная проверка. Проверьте источники в браузере.\n")
    return "\n".join(lines), problems, proposed


def remote_dates(body):
    result = {}
    for key, url in URLS.items():
        match = re.search(
            re.escape("](" + url + ") | ") + r"[^|]+\| (\d{4}-\d{2}-\d{2}) \|", body
        )
        if match:
            result[key] = {"last": date.fromisoformat(match[1]).isoformat()}
    return result


def github():
    repo = os.environ["GITHUB_REPOSITORY"]
    api = f"https://api.github.com/repos/{repo}/issues"
    headers = {"Authorization": "Bearer " + os.environ["GH_TOKEN"]}
    response = requests.get(
        api,
        params={"creator": "github-actions[bot]", "state": "all", "per_page": 100},
        headers=headers,
        timeout=20,
    )
    response.raise_for_status()
    issue = next(
        (
            x
            for x in response.json()
            if x["title"] == ISSUE
            and "pull_request" not in x
            and x["user"]["login"] == "github-actions[bot]"
        ),
        None,
    )

    def publish(body, problems):
        payload = {"title": ISSUE, "body": body}
        if issue:
            payload["state"] = "open" if problems else "closed"
            response = requests.patch(
                api + "/" + str(issue["number"]),
                headers=headers,
                json=payload,
                timeout=20,
            )
        else:
            response = requests.post(api, headers=headers, json=payload, timeout=20)
        response.raise_for_status()
        print(response.json()["html_url"])
        if issue and problems:

            def alerts(text):
                return {
                    line.split(" | ")[0]: line.split(" | ")[1]
                    for line in text.splitlines()
                    if line.startswith("| [")
                    and " | " in line
                    and " | Доступен |" not in line
                }

            if alerts(issue.get("body") or "") != alerts(body):
                requests.post(
                    api + "/" + str(issue["number"]) + "/comments",
                    headers=headers,
                    timeout=20,
                    json={
                        "body": "Изменился список недоступных или устаревших источников. Проверьте таблицу в описании."
                    },
                ).raise_for_status()

    return remote_dates(issue["body"] or "") if issue else {}, publish


def local_alert():
    """Return an offline warning without interrupting local work."""
    if not STATE.exists():
        return "Источники не проверены в этой копии. Проверьте сроки и формы перед подачей."
    try:
        state = json.loads(STATE.read_text(encoding="utf8"))
        baseline = json.loads(BASELINE.read_text(encoding="utf8"))
        _, missing, proposed = report(
            state, baseline, datetime.now(timezone(timedelta(hours=3))).date()
        )
    except (OSError, ValueError, TypeError, AttributeError):
        return "Не удалось прочитать историю проверок. Повторите сверку источников."
    warnings = []
    if missing:
        warnings.append(
            f"Нет актуальной проверки для {len(missing)} из {len(URLS)} источников."
        )
    if proposed != baseline:
        warnings.append("Обнаружены изменения публикаций, нужна сверка.")
    return " ".join(warnings)


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--status", action="store_true")
    mode.add_argument("--browser", action="store_true")
    mode.add_argument("--from-browser", nargs=2, metavar=("KEY", "FILE"))
    mode.add_argument("--ci", action="store_true")
    parser.add_argument("--propose", action="store_true")
    args = parser.parse_args()
    today = datetime.now(timezone(timedelta(hours=3))).date()
    baseline = json.loads(BASELINE.read_text(encoding="utf8"))
    if args.ci:
        state, publish = github()
    else:
        state = json.loads(STATE.read_text(encoding="utf8")) if STATE.exists() else {}
    if args.from_browser:
        k, filename = args.from_browser
        if k not in URLS:
            parser.error("Неизвестный источник")

        path = Path(filename)
        if (
            not path.is_file()
            or date.fromtimestamp(path.stat().st_mtime) != date.today()
        ):
            parser.error("Нужен файл, сохранённый сегодня из официального источника")

        def read(key):
            with path.open("rb") as f:
                return fingerprint(key, f.read(LIMIT + 1))

        state = snapshot([k], state, today, read)
    elif not (args.status or args.browser):
        state = snapshot(URLS, state, today)
    if not (args.ci or args.browser or args.status):
        save(STATE, state)
    text, problems, proposed = report(state, baseline, today)
    if args.browser:
        print(
            json.dumps(
                {k: URLS[k] for k in problems} | {"publications": PUBLICATIONS},
                indent=2,
            )
        )
        return
    print(text)
    if args.propose and proposed != baseline:
        save(BASELINE, proposed)
    if args.ci:
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf8") as summary:
            print(text, file=summary)
        publish(text, problems)
        if problems:
            print("::warning::Проверены не все источники. См. отчёт мониторинга.")
    elif (
        problems
        and not args.status
        and (not args.from_browser or args.from_browser[0] in problems)
    ):
        raise SystemExit(2)


if __name__ == "__main__":
    main()
