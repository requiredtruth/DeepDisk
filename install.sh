#!/usr/bin/env bash

set -Eeuo pipefail
ROOT="$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

printf '[DISCOVER] checking Python and GUI runtime\n'
command -v python3 >/dev/null 2>&1 || { printf 'ERROR: Python 3.11+ is required.\n' >&2; exit 1; }
python3 -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)' || { printf 'ERROR: Python 3.11+ is required.\n' >&2; exit 1; }

if [[ "$(uname -s)" == 'Linux' ]] && ! ldconfig -p 2>/dev/null | grep -q 'libEGL\.so\.1'; then
    printf '[INSTALL] PySide6 requires the system EGL runtime\n'
    if command -v apt-get >/dev/null 2>&1; then
        if [[ "$(id -u)" -eq 0 ]]; then
            apt-get update
            apt-get install -y --no-install-recommends libegl1
        elif command -v sudo >/dev/null 2>&1; then
            sudo apt-get update
            sudo apt-get install -y --no-install-recommends libegl1
        else
            printf 'ERROR: install libegl1, then rerun install.sh.\n' >&2
            exit 1
        fi
    else
        printf 'ERROR: libEGL.so.1 is missing; install the distribution EGL runtime, then rerun install.sh.\n' >&2
        exit 1
    fi
fi

printf '[INSTALL] creating or repairing the local virtual environment\n'
python3 -m venv .venv
.venv/bin/python -m pip install --disable-pip-version-check -e '.[gui]'

printf '[VERIFY] running syntax, tests, demo, and offscreen GUI smoke test\n'
.venv/bin/python -m compileall -q deepdisk tests
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python -m deepdisk.cli demo >/dev/null
QT_QPA_PLATFORM=offscreen DEEPDISK_GUI_SMOKE=1 .venv/bin/python -m deepdisk.gui
printf 'schema=1\nversion=0.1.0\n' >.venv/.deepdisk-setup-v1.tmp
mv -f .venv/.deepdisk-setup-v1.tmp .venv/.deepdisk-setup-v1
printf 'Setup complete. run.sh launches the GUI; cli.sh provides automation.\n'

