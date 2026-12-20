import io
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from ip import load, main, onboarding, write


class FirstRun(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name) / "Мой учёт"
        self.profile = self.folder / "profile.json"

    def run_command(self, *args):
        argv = ["ip.py", "--dir", str(self.folder), *args]
        with (
            patch("sys.argv", argv),
            patch("sys.stdout", new_callable=io.StringIO) as out,
        ):
            main()
            return out.getvalue()

    def test_new_resume(self):
        self.assertIn("new", self.run_command("onboard"))
        self.assertFalse(self.folder.exists())
        self.run_command("init", "--year", "2027")
        p = load(self.profile)
        self.assertEqual(p["year"], 2027)
        p.update(employees=False, rate=0, fio={"Имя": "Синтетика"}, uses_patents=False)
        write(self.profile, p)
        before = self.profile.read_bytes()
        status = onboarding(self.profile)
        self.assertNotIn("employees", status["calculate"])
        self.assertNotIn("rate", status["calculate"])
        self.assertNotIn("uses_patents", status["calculate"])
        self.assertIn("fio.Фамилия", status["usn"])
        self.assertNotIn("fio.Имя", status["usn"])
        self.assertNotIn("Синтетика", self.run_command("onboard"))
        self.assertIn("ogrnip", status["patent"])
        self.assertIn("account", status["bank"])
        self.assertNotIn("bik", status["calculate"])
        self.assertNotIn("ogrnip", status["reduce"])
        self.assertEqual(before, self.profile.read_bytes())

    def test_patents(self):
        self.run_command("init")
        p = load(self.profile)
        p.update(uses_patents=True)
        write(self.profile, p)
        self.assertIn("patents", onboarding(self.profile)["calculate"])
        p.update(patents=[{"id": "P1"}], patent_office="0000")
        write(self.profile, p)
        state = onboarding(self.profile)
        self.assertIn("previous_sales", state["calculate"])
        self.assertNotIn("office", state["patent"])
        self.assertIn("office", state["usn"])

    @unittest.skipUnless(os.name == "nt", "Windows NTFS")
    def test_inherited_acl(self):
        self.folder.mkdir()
        with self.assertRaises(ValueError):
            self.run_command("init")
        self.assertFalse(self.profile.exists())

    def test_demo(self):
        self.run_command("demo")
        self.assertEqual(onboarding(self.profile), {"state": "demo"})
        with self.assertRaises(ValueError):
            self.run_command("init")
