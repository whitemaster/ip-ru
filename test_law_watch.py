import json
import os
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

import requests
from lxml import etree

import law_watch as law

TODAY = date(2026, 12, 20)
PAGE = "".join(f"<p>налоговый срок {i}</p>" for i in range(5)).encode()


class Watch(unittest.TestCase):
    def test_partial(self):
        def read(key):
            if key == "vat":
                raise requests.HTTPError(response=Mock(status_code=403))
            return "new"

        old = {"vat": {"last": "2026-12-10", "sha256": "old"}}
        baseline = {"vat": {"url": law.URLS["vat"], "sha256": "base"}}
        state = law.snapshot(["vat", "usn"], old, TODAY, read)
        text, missing, proposal = law.report(state, baseline, TODAY)
        self.assertIn("HTTP 403", text)
        self.assertIn("устарели", text)
        self.assertIn("vat", missing)
        self.assertNotIn("usn", missing)
        self.assertEqual(proposal["vat"], baseline["vat"])
        self.assertEqual(proposal["usn"]["sha256"], "new")
        self.assertEqual(law.remote_dates(text)["vat"]["last"], "2026-12-10")
        self.assertEqual(state["vat"]["sha256"], "old")

    def test_invalid(self):
        for k in ["usn", "code_part2", "tax_changes_2026", "notice_xsd"]:
            with self.assertRaises((ValueError, etree.LxmlError)):
                law.fingerprint(k, b"<html>schema: access denied</html>")
        self.assertEqual(len(law.fingerprint("usn", PAGE)), 64)
        self.assertEqual(
            len(
                law.fingerprint("usn_xsd", (law.ROOT / "schemas/usn.xsd").read_bytes())
            ),
            64,
        )

    def test_recovery_and_age(self):
        state = law.snapshot(
            law.URLS, {"vat": {"error": "HTTP 403"}}, TODAY, lambda key: "same"
        )
        self.assertFalse(law.report(state, {}, TODAY + timedelta(days=8))[1])
        self.assertEqual(
            set(law.report(state, {}, TODAY + timedelta(days=9))[1]), set(law.URLS)
        )

    def test_browser(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / "state.json"
            src = Path(tmp) / "saved.html"
            src.write_bytes(PAGE)
            with (
                patch.object(law, "STATE", state),
                patch("sys.argv", ["law_watch.py", "--from-browser", "usn", str(src)]),
                patch("builtins.print"),
            ):
                law.main()
            data = json.loads(state.read_text(encoding="utf8"))
            self.assertEqual(data["usn"]["sha256"], law.fingerprint("usn", PAGE))
            self.assertNotIn(str(src), str(data))

    @patch.dict(os.environ, {"GH_TOKEN": "test", "GITHUB_REPOSITORY": "owner/repo"})
    @patch("law_watch.requests")
    def test_issue_reuse(self, api):
        body, missing, _ = law.report({}, {}, TODAY)
        api.get.return_value.json.return_value = [
            dict(
                number=1,
                user={"login": "github-actions[bot]"},
                title=law.ISSUE,
                body=body,
            )
        ]
        _, publish = law.github()
        publish(body, missing)
        api.post.assert_not_called()
        self.assertEqual(api.patch.call_args.kwargs["json"]["state"], "open")
        publish("ok", [])
        self.assertEqual(api.patch.call_args.kwargs["json"]["state"], "closed")
