"""Stable command-line interface for scans, automation, and the synthetic demo."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from .demo import run_demo
from .scanner import ROOT_EXCLUDES, ScanCancelled, ScanError, ScanOptions, cumulative_directories, deep_hotspots, human_bytes, scan, write_csv, write_json


def parser() -> argparse.ArgumentParser:
    command = argparse.ArgumentParser(prog="deepdisk", description="Find the deep directories actually consuming Linux disk space.")
    sub = command.add_subparsers(dest="command", required=True)
    scan_parser = sub.add_parser("scan", help="perform a bounded read-only scan")
    scan_parser.add_argument("path", nargs="?", default="/")
    scan_parser.add_argument("--apparent", action="store_true", help="use logical file sizes instead of allocated blocks")
    scan_parser.add_argument("--cross-filesystems", action="store_true", help="cross mount/device boundaries")
    scan_parser.add_argument("--include-pseudo", action="store_true", help="include /proc, /sys, /dev, and /run when scanning /")
    scan_parser.add_argument("--exclude", action="append", default=[], metavar="PATH")
    scan_parser.add_argument("--max-entries", type=int, default=2_000_000)
    scan_parser.add_argument("--max-depth", type=int, default=128)
    scan_parser.add_argument("--min-depth", type=int, default=2)
    scan_parser.add_argument("--top", type=int, default=20)
    scan_parser.add_argument("--rank", choices=("direct", "cumulative"), default="direct")
    scan_parser.add_argument("--format", choices=("table", "json", "csv"), default="table")
    scan_parser.add_argument("--output", type=Path, help="write output atomically to this file")
    sub.add_parser("demo", help="run a synthetic end-to-end scan")
    return command


def _options(args: argparse.Namespace) -> ScanOptions:
    root = Path(args.path)
    excludes = [Path(item) for item in args.exclude]
    try:
        if root.expanduser().resolve(strict=True) == Path("/") and not args.include_pseudo:
            excludes.extend(Path(item) for item in ROOT_EXCLUDES)
    except OSError as exc:
        raise ScanError(f"cannot resolve scan root: {type(exc).__name__}") from exc
    return ScanOptions(root, args.apparent, not args.cross_filesystems, tuple(excludes), args.max_entries, args.max_depth)


def _atomic_output(path: Path, render) -> None:  # type: ignore[no-untyped-def]
    path = path.expanduser().resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    try:
        with temporary.open("w", encoding="utf-8", newline="") as handle:
            render(handle)
            handle.flush()
            os.fsync(handle.fileno())
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _table(result, records) -> str:  # type: ignore[no-untyped-def]
    lines = [
        f"DeepDisk {result.mode} scan: {result.root}",
        f"entries={result.entries} files={result.files} directories={result.directories} errors={len(result.errors)} elapsed={result.elapsed_seconds:.3f}s truncated={str(result.truncated).lower()}",
        f"{'DIRECT':>12}  {'TOTAL':>12}  {'FILES':>8}  {'DEPTH':>5}  PATH",
    ]
    for item in records:
        lines.append(f"{human_bytes(item.self_bytes):>12}  {human_bytes(item.total_bytes):>12}  {item.files:>8}  {item.depth:>5}  {item.path}")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        if args.command == "demo":
            result = run_demo()
            records = deep_hotspots(result, 20, 1)
            print(_table(result, records), end="")
            return 0
        result = scan(_options(args), progress=lambda item: print(
            json.dumps({"phase": item.phase, "entries": item.entries, "bytes": item.bytes_read, "elapsed_seconds": round(item.elapsed_seconds, 3), "current": item.current_path}, sort_keys=True),
            file=sys.stderr, flush=True,
        ))
        records = deep_hotspots(result, args.top, args.min_depth) if args.rank == "direct" else cumulative_directories(result, args.top, args.min_depth)
        if args.output:
            if args.format == "json":
                _atomic_output(args.output, lambda handle: write_json(result, handle))
            elif args.format == "csv":
                _atomic_output(args.output, lambda handle: write_csv(records, handle))
            else:
                _atomic_output(args.output, lambda handle: handle.write(_table(result, records)))
        elif args.format == "json":
            write_json(result, sys.stdout)
        elif args.format == "csv":
            write_csv(records, sys.stdout)
        else:
            print(_table(result, records), end="")
        return 3 if result.truncated else 0
    except ScanCancelled as exc:
        print(json.dumps({"error": {"code": "CANCELLED", "message": str(exc)}}), file=sys.stderr)
        return 130
    except (ScanError, OSError, ValueError) as exc:
        print(json.dumps({"error": {"code": type(exc).__name__, "message": str(exc)[:512]}}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
