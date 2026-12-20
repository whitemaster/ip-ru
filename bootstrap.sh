#!/bin/sh
# No Python, pip, git or root required.
set -eu
umask 077
cd "$(dirname "$0")"
runtime=.runtime-3.12.16
if [ -x .venv/bin/python ]; then
    exec .venv/bin/python prepare.py
fi
if [ -x "$runtime/bin/python3" ]; then
    exec "$runtime/bin/python3" prepare.py
fi
if [ "${1:-}" != "--standalone" ]; then
    for candidate in python3.12 python3 python; do
        if "$candidate" -I -c 'import sys, venv, ensurepip; sys.exit(sys.version_info[:2] != (3, 12))' 2>/dev/null; then
            exec "$candidate" prepare.py
        fi
    done
fi

case "$(uname -s)-$(uname -m)" in
    Linux-x86_64)
        platform=x86_64-unknown-linux-gnu
        digest=482ab7e324d42b0701f9ae88a8a86e9591b84a9a89d69e91d760796474609aad ;;
    Linux-aarch64)
        platform=aarch64-unknown-linux-gnu
        digest=377068f63325422b75679c9c1b3f9a73d5630ea545b289cfe4bc6b969dfd1c20 ;;
    Darwin-arm64)
        platform=aarch64-apple-darwin
        digest=608715a9847420a9928bdf8d2fb8138b85fdd688880a5f957c25513160597255 ;;
    Darwin-x86_64)
        platform=x86_64-apple-darwin
        digest=c6383b7e07bfda82bde259e716b1a66b57e794601bc883c4a60a14d5685fa995 ;;
    *) echo "Нет сборки Python для этой платформы" >&2; exit 1 ;;
esac
if [ -e "$runtime" ] || [ -L "$runtime" ]; then
    echo "Проверьте существующую папку Python" >&2
    exit 1
fi
tmp=$(mktemp -d ./.bootstrap-XXXXXXXX)
trap 'rm -rf "$tmp"' EXIT
url="https://github.com/astral-sh/python-build-standalone/releases/download/20261215/cpython-3.12.16%2B20261215-$platform-install_only_stripped.tar.gz"
curl -q -fsSL --proto '=https' --retry 2 --max-time 300 -o "$tmp/python.tar.gz" "$url"
if command -v sha256sum >/dev/null; then
    actual=$(sha256sum "$tmp/python.tar.gz")
else
    actual=$(shasum -a 256 "$tmp/python.tar.gz")
fi
if [ "${actual%% *}" != "$digest" ]; then
    echo "Контрольная сумма Python не совпала" >&2
    exit 1
fi
tar -xzf "$tmp/python.tar.gz" -C "$tmp"
"$tmp/python/bin/python3" -I -c 'import ensurepip, venv'
mv "$tmp/python" "$runtime"
"$runtime/bin/python3" prepare.py
