import argparse
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import tasks
from ip import load


class Tasks(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.profile = load(Path("examples/demo.json"))
        self.parser = argparse.ArgumentParser()
        tasks.add_options(self.parser)

    def call(self, *args):
        return tasks.run(
            self.folder, self.profile, self.parser.parse_args(list(map(str, args)))
        )

    def test_list(self):
        original = self.call()
        self.assertEqual(original, self.call())
        self.assertTrue(
            any("декларация ИП за 2026" in r["title"] and r["report"] for r in original)
        )
        self.profile["patents"] = []
        self.assertFalse(any("ПСН •" in r["title"] for r in self.call()))
        task = self.call("--title", "Сверить выписку", "--due", "2026-12-20")[0]
        key = task["id"]
        self.call("--task-id", key, "--status", "doing")
        self.call("--task-id", key, "--status", "done")
        self.assertNotIn(key, [r["id"] for r in self.call()])
        self.assertIn(key, [r["id"] for r in self.call("--all")])
        self.call("--task-id", key, "--status", "open")
        self.assertIn(key, [r["id"] for r in self.call()])
        with self.assertRaises(ValueError):
            self.call("--task-id", key, "--status", "sent")

    def test_receipts(self):
        report = self.call("--title", "Отчёт", "--report")[0]["id"]
        args = ["--task-id", report, "--status"]
        doc = self.folder / "receipt.xml"
        doc.write_bytes(b"<test/>")
        with self.assertRaises(ValueError):
            self.call(*args, "accepted", "--evidence", doc)
        self.call(*args, "sent")
        with self.assertRaises(ValueError):
            self.call(*args, "done")
        with self.assertRaises(ValueError):
            self.call(*args, "accepted")
        self.call(*args, "rejected", "--evidence", doc)
        self.assertEqual(self.call()[0]["status"], "rejected")
        self.call(*args, "sent")
        with self.assertRaises(ValueError):
            self.call(*args, "accepted", "--evidence", doc)
        doc.write_bytes(b"<test2/>")
        self.call(*args, "accepted", "--evidence", doc)
        self.assertNotIn(report, [r["id"] for r in self.call()])
        timeline = self.call("--task-id", report, "--history")
        self.assertEqual(
            [r["status"] for r in timeline],
            ["open", "sent", "rejected", "sent", "accepted"],
        )
        second = self.call("--title", "Другой", "--report", "--status", "sent")[0]
        with self.assertRaises(ValueError):
            self.call(
                "--task-id", second["id"], "--status", "accepted", "--evidence", doc
            )
        self.assertEqual(self.call("--task-id", second["id"])[0]["status"], "sent")
