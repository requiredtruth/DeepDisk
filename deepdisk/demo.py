"""Licensed-free deterministic demo fixture for DeepDisk."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from .scanner import ScanOptions, ScanResult, scan


def run_demo() -> ScanResult:
    with tempfile.TemporaryDirectory(prefix="deepdisk-demo-") as temporary:
        root = Path(temporary) / "synthetic-root"
        deep = root / "var/lib/example/cache/shards"
        other = root / "opt/example/logs"
        deep.mkdir(parents=True)
        other.mkdir(parents=True)
        (deep / "part-a.bin").write_bytes(b"a" * 32_768)
        (deep / "part-b.bin").write_bytes(b"b" * 16_384)
        (other / "events.log").write_bytes(b"c" * 4_096)
        os.symlink(deep / "part-a.bin", root / "ignored-link")
        result = scan(ScanOptions(root=root, apparent=True))
        if result.files != 3 or result.symlinks_skipped != 1 or result.records[0].total_bytes <= 0:
            raise RuntimeError("synthetic demo verification failed")
        return result

