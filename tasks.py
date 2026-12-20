"""Local task list. Receipt status is recorded after review, never inferred from a date."""

import hashlib
import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path

from calendar_ru import deadlines

LABELS = {
    "open": "Открыто",
    "doing": "В работе",
    "done": "Выполнено",
    "skip": "Не требуется",
    "sent": "Отправлено, ждём ответ",
    "accepted": "Принято ФНС",
    "rejected": "Отказ, требуется исправление",
}


def add_options(parser):
    parser.add_argument("--task-id", type=int)
    parser.add_argument("--title")
    parser.add_argument("--due", type=date.fromisoformat)
    parser.add_argument("--status", choices=LABELS)
    parser.add_argument("--report", action="store_true")
    parser.add_argument("--evidence", type=Path)
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--history", action="store_true")


def planned(profile):
    year = profile["year"]
    # Keep custom dates separate from generated tax reminders.
    for day, title in deadlines({**profile, "events": []}):
        if title.startswith("ПСН") and not (
            profile.get("patents") or profile.get("uses_patents")
        ):
            continue
        if title.startswith("ПСН • проверить остаток по патенту №"):
            n = int(title.split("№")[1].split()[0])
            patent = profile["patents"][n - 1]
            title = f"ПСН • проверить остаток по патенту {patent['id']}"
        elif day.year != year and not title.endswith(
            (f"за {year}", f"за {year}, если есть")
        ):
            continue
        yield (
            day,
            title,
            title.startswith(("УСН • декларация", "УСН • проверить уведомление")),
        )
    for row in profile.get("events", []):
        yield date.fromisoformat(row["date"]), row["title"], False


def transition(task, status, evidence):
    old = task["status"]
    if status == old:
        raise ValueError("Статус уже установлен")
    if task["report"]:
        if status == "done" or (
            status == "skip" and old in {"sent", "rejected", "accepted"}
        ):
            raise ValueError("Укажите результат приёма отчёта")
        if status in ("accepted", "rejected") and old != "sent":
            raise ValueError("Сначала подтвердите отправку конкретного отчёта")
    elif status in ("sent", "accepted", "rejected"):
        raise ValueError("Это не отчёт")
    if status in ("accepted", "rejected"):
        if not evidence or not evidence.is_file() or not evidence.stat().st_size:
            raise ValueError("Нужен проверенный документ ФНС")
        path = evidence.resolve()
        if path.is_relative_to(Path(__file__).resolve().parent) or any(
            (p / ".git").exists() for p in path.parents
        ):
            raise ValueError("Документы ФНС храните вне проекта и Git")
        with path.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()
    if evidence:
        raise ValueError("Документ нужен для приёма или отказа")
    return None


def run(folder, profile, args):
    with closing(sqlite3.connect(folder / "tasks.sqlite")) as db, db:
        db.row_factory = sqlite3.Row
        db.executescript("""
        CREATE TABLE IF NOT EXISTS tasks(
          id INTEGER PRIMARY KEY, source TEXT UNIQUE, title TEXT, due TEXT,
          report INTEGER, status TEXT DEFAULT 'open', active INTEGER DEFAULT 1);
        CREATE TABLE IF NOT EXISTS history(
          seq INTEGER PRIMARY KEY, task INTEGER, status TEXT, evidence TEXT UNIQUE,
          time_utc TEXT DEFAULT CURRENT_TIMESTAMP);
        """)
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "UPDATE tasks SET active=0 WHERE source IS NOT NULL AND status='open'"
        )
        for day, title, report in planned(profile):
            db.execute(
                """INSERT INTO tasks(source,title,due,report) VALUES(?,?,?,?)
                ON CONFLICT(source) DO UPDATE SET active=1""",
                (f"{day}/{title}", title, day.isoformat(), report),
            )
        key = args.task_id
        if args.title is not None:
            if key is not None or not args.title.strip() or args.history:
                raise ValueError("Нужна новая задача с названием")
            key = db.execute(
                "INSERT INTO tasks(title,due,report) VALUES(?,?,?)",
                (
                    args.title.strip(),
                    args.due.isoformat() if args.due else None,
                    args.report,
                ),
            ).lastrowid
            db.execute("INSERT INTO history(task,status) VALUES(?,'open')", (key,))
        elif args.due or args.report:
            raise ValueError("Для новой задачи укажите название")
        if key is not None:
            task = db.execute("SELECT * FROM tasks WHERE id=?", (key,)).fetchone()
            if not task:
                raise ValueError("Задача не найдена")
        if args.history:
            if key is None or args.status or args.evidence:
                raise ValueError("Для истории нужен только номер задачи")
            return [
                dict(r)
                for r in db.execute(
                    "SELECT time_utc,status,evidence FROM history WHERE task=? ORDER BY seq",
                    (key,),
                )
            ]
        if args.status:
            if key is None:
                raise ValueError("Укажите задачу")
            proof = transition(task, args.status, args.evidence)
            if (
                proof
                and db.execute(
                    "SELECT 1 FROM history WHERE evidence=?", (proof,)
                ).fetchone()
            ):
                raise ValueError("Этот документ уже зарегистрирован")
            db.execute(
                "INSERT INTO history(task,status,evidence) VALUES(?,?,?)",
                (key, args.status, proof),
            )
            db.execute(
                "UPDATE tasks SET status=?,active=1 WHERE id=?", (args.status, key)
            )
        elif args.evidence:
            raise ValueError("Укажите результат обработки")
        result = []
        for row in db.execute(
            """SELECT id,title,due,report,status,active FROM tasks
            WHERE id=? OR (? IS NULL AND (? OR (active AND status NOT IN ('accepted','done','skip'))))
            ORDER BY status='rejected' DESC, status='sent' DESC, due IS NULL, due, id""",
            (key, key, args.all),
        ):
            result.append({**row, "label": LABELS[row["status"]]})
        return result
