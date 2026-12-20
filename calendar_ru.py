"""Календарь расчётов ИП. Даты патентов берутся из выданных документов."""

import os
from datetime import date, datetime, timedelta, timezone
from uuid import NAMESPACE_URL, uuid5

import requests
from icalendar import Alarm, Calendar, Event

from ledger import registration


def deadlines(profile):
    registered = registration(profile) or date.min
    for day, title in scheduled(profile, registered):
        if day >= registered:
            yield day, title
    for row in profile.get("events", []):
        yield date.fromisoformat(row["date"]), row["title"]


def scheduled(profile, registered):
    for year in (2026, 2027):
        if year < registered.year:
            continue
        for month in (4, 7, 10):
            notice = date(year, month, 25)
            while notice.weekday() > 4:
                notice += timedelta(days=1)
            if month == 4 and year > registered.year:
                yield notice, f"УСН • декларация ИП за {year - 1}"
                yield date(year, 4, 28), f"УСН • доплата за {year - 1}, если есть"
            if date(year, month, 1) <= registered:
                continue
            period = {4: "I квартал", 7: "полугодие", 10: "9 месяцев"}[month]
            yield notice, f"УСН • проверить уведомление за {period}"
            yield date(year, month, 28), f"УСН • аванс за {period}, если есть"
        if year > registered.year:
            yield date(year, 7, 1), f"ИП • допвзнос 1% за {year - 1}, если есть"
        if registered > date(year, 12, 28):
            yield (
                registered,
                f"ИП • уточнить срок фиксированных взносов за {year} в ФНС",
            )
        else:
            yield date(year, 12, 28), f"ИП • фиксированные взносы за {year}"
        yield date(year, 12, 1), "ПСН • проверить лимит и заявление на следующий год"
        if not any(x["end"].startswith(str(year)) for x in profile.get("patents", [])):
            yield (
                date(year, 12, 28),
                "ПСН • проверить остаток по патентам до 31 декабря",
            )
        for month in range(1, 13):
            yield date(year, month, 15), "ИП • сверить ЕНС, выписки, лимиты ПСН и НДС"
    for index, patent in enumerate(profile.get("patents", []), 1):
        if date.fromisoformat(patent["start"]) < registered:
            raise ValueError("Патент начинается до регистрации ИП")
        for due in patent["due"]:
            yield (
                date.fromisoformat(due),
                f"ПСН • проверить остаток по патенту №{index} в профиле",
            )


def generate(profile, start, stop, sync=False):
    cal = Calendar()
    cal.add("prodid", "-//IP RU//Calendar//RU")
    cal.add("version", "2.0")
    if sync:
        url = os.environ["CALDAV_URL"].rstrip("/") + "/"
        if not url.startswith("https://"):
            raise ValueError("Нужен HTTPS")
        auth = (os.environ["CALDAV_USER"], os.environ["CALDAV_PASSWORD"])
    for day, title in sorted(set(deadlines(profile))):
        if not start <= day <= stop:
            continue
        event = Event()
        uid = str(
            uuid5(
                NAMESPACE_URL,
                "ip-ru/" + profile["calendar_id"] + "/" + str(day) + title,
            )
        )
        event.add("uid", uid)
        event.add("dtstamp", datetime.now(timezone.utc))
        moment = datetime(day.year, day.month, day.day, 6, tzinfo=timezone.utc)
        event.add("dtstart", moment)
        event.add("dtend", moment + timedelta(minutes=15))
        event.add("summary", title)
        event.add("transp", "TRANSPARENT")
        for days in (7, 1):
            alarm = Alarm()
            alarm.add("action", "DISPLAY")
            alarm.add("description", title)
            alarm.add("trigger", -timedelta(days=days))
            event.add_component(alarm)
        cal.add_component(event)
        if sync:
            single = Calendar(dict(cal))
            single.add_component(event)
            response = requests.put(
                url + uid + ".ics",
                auth=auth,
                headers={
                    "Content-Type": "text/calendar; charset=utf-8",
                    "If-None-Match": "*",
                },
                data=single.to_ical(),
                timeout=20,
                allow_redirects=False,
            )
            if response.status_code not in (200, 201, 204, 412):
                raise ValueError(f"CalDAV {day}: HTTP {response.status_code}")
            print(
                day, "уже есть" if response.status_code == 412 else "добавлено", title
            )
    return cal.to_ical()


def google_session(folder):
    from google.auth.transport.requests import AuthorizedSession, Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow

    scopes = ["https://www.googleapis.com/auth/calendar.events"]
    token = folder / "google-token.json"
    if token.exists():
        credentials = Credentials.from_authorized_user_file(str(token), scopes)
        if not credentials.valid:
            credentials.refresh(Request())
    else:
        flow = InstalledAppFlow.from_client_secrets_file(
            str(folder / "google-client.json"), scopes
        )
        credentials = flow.run_local_server(port=0, authorization_prompt_message="")
    token.write_text(credentials.to_json())
    token.chmod(0o600)
    return AuthorizedSession(credentials)


def publish_google(data, folder):
    from urllib.parse import quote

    calendar_id = quote(os.environ["GOOGLE_CALENDAR_ID"], safe="")
    endpoint = (
        "https://www.googleapis.com/calendar/v3/calendars/" + calendar_id + "/events"
    )
    session = google_session(folder)
    for event in Calendar.from_ical(data).walk("VEVENT"):
        payload = {
            "id": str(event["uid"]).replace("-", ""),
            "summary": str(event["summary"]),
            "transparency": "transparent",
            "start": {"dateTime": event.decoded("dtstart").isoformat()},
            "end": {"dateTime": event.decoded("dtend").isoformat()},
            "reminders": {
                "useDefault": False,
                "overrides": [{"method": "popup", "minutes": n * 1440} for n in (7, 1)],
            },
        }
        response = session.post(endpoint, json=payload, timeout=20)
        if response.status_code not in (200, 201, 409):
            raise ValueError(f"Google Calendar HTTP {response.status_code}")
        print(
            "уже есть" if response.status_code == 409 else "добавлено",
            payload["summary"],
        )
