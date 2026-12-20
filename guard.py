"""Check indexed blobs only. Never display matched data."""

import re
import subprocess


def git(*args):
    return subprocess.check_output(["git", *args])


allowed = set(
    "test_registration.py test_law_watch.py tasks.py test_tasks.py bootstrap.sh bootstrap.ps1 .gitattributes storage.py test_onboarding.py prepare.py CLAUDE.md sync_skills.py CONTRIBUTING.md CODE_OF_CONDUCT.md SECURITY.md CHANGELOG.md .github/dependabot.yml .github/PULL_REQUEST_TEMPLATE.md .github/ISSUE_TEMPLATE/bug.md .github/ISSUE_TEMPLATE/feature.md AGENTS.md contract_review.py test_contract_review.py patent.py test_patent.py schemas/usn.xsd schemas/notice.xsd README.md LICENSE .gitignore requirements.txt sources.json ip.py forms.py reports.py ledger.py calendar_ru.py test_ip.py law_watch.py guard.py examples/demo.csv examples/demo.json .github/workflows/check.yml .github/workflows/law.yml .githooks/pre-commit".split()
)
pattern = re.compile(
    r"(?<![\da-fA-F])(?:\d{10}|\d{12}|\d{15}|\d{20}|\+7[\d ()-]{10,17})(?![\da-fA-F])|[a-zA-Z0-9_.+-]+@[\w.-]+\.\w+|-----BE[G]IN .*PRIVATE KEY|github_pat_[A-Za-z0-9_]{30,}|gh[pousr]_[a-zA-Z0-9]{20,}"
)
for path in git("ls-files", "-z").decode().split("\0"):
    if not path:
        continue
    if path not in allowed and not re.fullmatch(
        r"\.claude/skills/ip-[a-z-]+/SKILL.md|\.agents/skills/ip-[a-z-]+/(SKILL.md|agents/openai.yaml)",
        path,
    ):
        raise SystemExit("Файл вне списка публикации")
    if git("ls-files", "-s", "--", path).startswith(b"120000"):
        raise SystemExit("Запрещены ссылки")
    content = git("show", ":" + path).decode()
    for found in pattern.finditer(content):
        if (path.startswith("schemas/") or path == "guard.py") and found.group() in {
            "0400400007",
            "0400300003",
            "0400300001",
        }:
            continue
        if found.group() not in {
            "18210501011011000110",
            "18210501021011000110",
            "bot@example.invalid",
        }:
            raise SystemExit("Проверьте возможные ПД или секреты в " + path)
