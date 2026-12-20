"""Generate Claude Code project skills from their Codex sources."""

import argparse
from pathlib import Path

root = Path(__file__).resolve().parent
target = root / ".claude/skills"


def sync(check):
    sources = sorted((root / ".agents/skills").glob("ip-*/SKILL.md"))
    if not sources:
        raise SystemExit("Нет исходных навыков")
    expected = set()
    for source in sources:
        name = source.parent.name
        data = source.read_bytes()
        if (
            not data.startswith(f"---\nname: {name}\ndescription: ".encode())
            or b"\n---\n" not in data
        ):
            raise SystemExit(f"Проверьте заголовок {name}")
        dest = target / name / "SKILL.md"
        expected.add(dest)
        if not dest.resolve().is_relative_to(root) or dest.is_symlink():
            raise SystemExit("Небезопасный путь")
        if check:
            if not dest.exists() or dest.read_bytes() != data:
                raise SystemExit(f"Обновите {name} через python sync_skills.py")
        else:
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
    if set(target.glob("ip-*/SKILL.md")) != expected:
        raise SystemExit("Проверьте устаревшие навыки Claude")
    print(f"Синхронизировано навыков: {len(expected)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    sync(parser.parse_args().check)
