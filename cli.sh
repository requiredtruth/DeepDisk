#!/usr/bin/env bash

set -Eeuo pipefail
ROOT="$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"
PYTHON=python3
[[ -x .venv/bin/python ]] && PYTHON=.venv/bin/python
exec "$PYTHON" -m deepdisk.cli "$@"

