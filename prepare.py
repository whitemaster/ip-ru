"""Set up local tools on demand without reading or creating taxpayer data."""

import subprocess
import sys
import venv
from pathlib import Path


def main():
    root = Path(__file__).resolve().parent
    env = root / ".venv"
    python = env / "bin/python"
    if sys.platform == "win32":
        raise SystemExit("Для работы с защищённой папкой нужны Linux или macOS.")
    if sys.version_info < (3, 12):
        raise SystemExit("Нужен Python 3.12 или новее.")
    if env.is_symlink() or (env.exists() and not (env / "pyvenv.cfg").is_file()):
        raise SystemExit(
            "Проверьте существующий каталог .venv. Он оставлен без изменений."
        )
    if not env.exists():
        venv.create(env, with_pip=True)
    pip = [
        str(python),
        "-I",
        "-m",
        "pip",
        "--require-virtualenv",
        "--disable-pip-version-check",
    ]
    subprocess.run(
        pip + ["install", "--quiet", "-r", "requirements.txt"], cwd=root, check=True
    )
    subprocess.run(pip + ["check"], cwd=root, check=True)
    subprocess.run(
        [str(python), "ip.py", "--help"],
        cwd=root,
        check=True,
        stdout=subprocess.DEVNULL,
    )
    print("Можно работать с документами и расчётами.")


if __name__ == "__main__":
    main()
