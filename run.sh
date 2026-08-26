#!/usr/bin/env bash

set -Eeuo pipefail
ROOT="$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"
if [[ ! -x .venv/bin/python || ! -f .venv/.deepdisk-setup-v1 ]]; then
    ./install.sh
fi
exec .venv/bin/python -m deepdisk.gui "$@"

