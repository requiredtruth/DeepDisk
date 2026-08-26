"""Filesystem scanner with truthful progress and deterministic aggregation."""

from __future__ import annotations

import csv
import json
import os
import stat
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from threading import Event
from typing import Callable, Iterable, TextIO

Progress = Callable[["ScanProgress"], None]
ROOT_EXCLUDES = ("/dev", "/proc", "/run", "/sys")


class ScanError(RuntimeError):
    """A bounded validation or scanning failure."""


class ScanCancelled(ScanError):
    """Raised after an explicit cancellation request."""


@dataclass(slots=True)
class ScanOptions:
    root: Path
    apparent: bool = False
    one_file_system: bool = True
    exclude: tuple[Path, ...] = ()
    max_entries: int = 2_000_000
    max_depth: int = 128

    def normalized(self) -> "ScanOptions":
        root = self.root.expanduser().resolve(strict=True)
        if not root.is_dir():
            raise ScanError("scan root must be an existing directory")
        if not 1 <= self.max_entries <= 50_000_000:
            raise ScanError("max_entries must be between 1 and 50000000")
        if not 1 <= self.max_depth <= 1024:
            raise ScanError("max_depth must be between 1 and 1024")
        excludes = tuple(sorted({item.expanduser().resolve(strict=False) for item in self.exclude}, key=str))
        if _is_below(root, excludes):
            raise ScanError("scan root may not be inside an excluded path")
        return ScanOptions(root, self.apparent, self.one_file_system, excludes, self.max_entries, self.max_depth)


@dataclass(slots=True)
class DirectoryUsage:
    path: str
    depth: int
    self_bytes: int = 0
    total_bytes: int = 0
    files: int = 0
    directories: int = 0
    errors: int = 0


@dataclass(slots=True)
class ScanProgress:
    phase: str
    entries: int
    bytes_read: int
    elapsed_seconds: float
    current_path: str
    message: str


@dataclass(slots=True)
class ScanResult:
    schema: int
    root: str
    mode: str
    one_file_system: bool
    started_at_epoch: float
    elapsed_seconds: float
    entries: int
    files: int
    directories: int
    symlinks_skipped: int
    mounts_skipped: int
    hardlinks_deduplicated: int
    excluded_skipped: int
    errors: list[dict[str, str]]
    errors_omitted: int
    truncated: bool
    records: list[DirectoryUsage] = field(repr=False)

    def to_dict(self, include_records: bool = True) -> dict[str, object]:
        value = asdict(self)
        if not include_records:
            value.pop("records")
        return value


def byte_size(info: os.stat_result, apparent: bool) -> int:
    """Return apparent bytes or allocated bytes from one stat result."""
    if apparent:
        return max(0, int(info.st_size))
    blocks = getattr(info, "st_blocks", None)
    return max(0, int(blocks) * 512) if blocks is not None else max(0, int(info.st_size))


def _is_below(path: Path, parents: tuple[Path, ...]) -> bool:
    return any(path == parent or path.is_relative_to(parent) for parent in parents)


def scan(options: ScanOptions, progress: Progress | None = None, cancel: Event | None = None) -> ScanResult:
    """Scan a tree without following symlinks and aggregate bytes into each ancestor.

    The traversal is iterative, bounded by entry count and depth, and optionally stays
    on the root device. Permission and transient filesystem errors are recorded rather
    than hidden. ``cancel`` is checked between entries and raises ``ScanCancelled``.
    """
    opts = options.normalized()
    started = time.time()
    root_info = opts.root.stat(follow_symlinks=False)
    root_device = root_info.st_dev
    root_string = str(opts.root)
    records: dict[str, DirectoryUsage] = {root_string: DirectoryUsage(root_string, 0)}
    parents: dict[str, str | None] = {root_string: None}
    stack: list[tuple[Path, int]] = [(opts.root, 0)]
    seen_hardlinks: set[tuple[int, int]] = set()
    errors: list[dict[str, str]] = []
    entries = files = symlinks = mounts = hardlinks = excluded = scanned_bytes = 0
    truncated = False
    errors_omitted = 0
    last_emit = 0.0

    def emit(phase: str, current: Path, message: str, force: bool = False) -> None:
        nonlocal last_emit
        now = time.monotonic()
        if progress and (force or now - last_emit >= 0.10):
            progress(ScanProgress(phase, entries, scanned_bytes, time.time() - started, str(current)[-512:], message))
            last_emit = now

    def record_error(path: Path | str, exc: BaseException | str) -> None:
        nonlocal errors_omitted
        code = exc if isinstance(exc, str) else type(exc).__name__
        if len(errors) < 10_000:
            errors.append({"path": str(path)[-512:], "code": code})
        else:
            errors_omitted += 1

    emit("discovering", opts.root, "Starting bounded directory discovery", True)
    while stack:
        if cancel and cancel.is_set():
            emit("cancelled", opts.root, "Cancellation acknowledged", True)
            raise ScanCancelled("scan cancelled")
        directory, depth = stack.pop()
        directory_string = str(directory)
        current = records[directory_string]
        try:
            iterator = os.scandir(directory)
        except OSError as exc:
            current.errors += 1
            record_error(directory_string, exc)
            emit("reading", directory, f"Skipped unreadable directory ({type(exc).__name__})")
            continue
        try:
            with iterator:
                for entry in iterator:
                    if cancel and cancel.is_set():
                        emit("cancelled", directory, "Cancellation acknowledged", True)
                        raise ScanCancelled("scan cancelled")
                    entries += 1
                    if entries > opts.max_entries:
                        truncated = True
                        stack.clear()
                        break
                    entry_path = Path(entry.path)
                    if _is_below(entry_path, opts.exclude):
                        excluded += 1
                        continue
                    try:
                        info = entry.stat(follow_symlinks=False)
                    except OSError as exc:
                        current.errors += 1
                        record_error(entry_path, exc)
                        continue
                    mode = info.st_mode
                    if stat.S_ISLNK(mode):
                        symlinks += 1
                        continue
                    if stat.S_ISDIR(mode):
                        if opts.one_file_system and info.st_dev != root_device:
                            mounts += 1
                            continue
                        child_string = str(entry_path)
                        parents[child_string] = directory_string
                        records[child_string] = DirectoryUsage(child_string, depth + 1)
                        current.directories += 1
                        if depth + 1 < opts.max_depth:
                            stack.append((entry_path, depth + 1))
                        else:
                            records[child_string].errors += 1
                            truncated = True
                            record_error(child_string, "MAX_DEPTH")
                        continue
                    if not stat.S_ISREG(mode):
                        continue
                    if info.st_nlink > 1:
                        identity = (info.st_dev, info.st_ino)
                        if identity in seen_hardlinks:
                            hardlinks += 1
                            continue
                        seen_hardlinks.add(identity)
                    size = byte_size(info, opts.apparent)
                    current.self_bytes += size
                    scanned_bytes += size
                    current.files += 1
                    files += 1
                    emit("reading", entry_path, "Reading filesystem metadata")
        except OSError as exc:
            current.errors += 1
            record_error(directory_string, exc)

    emit("aggregating", opts.root, "Aggregating deep usage into parent directories", True)
    ordered = sorted(records.values(), key=lambda item: item.depth, reverse=True)
    for record in ordered:
        record.total_bytes += record.self_bytes
        parent = parents[record.path]
        if parent is not None:
            records[parent].total_bytes += record.total_bytes
            records[parent].files += record.files
            records[parent].directories += record.directories
            records[parent].errors += record.errors
    elapsed = time.time() - started
    emit("complete", opts.root, "Scan complete", True)
    return ScanResult(
        schema=1, root=root_string, mode="apparent" if opts.apparent else "allocated",
        one_file_system=opts.one_file_system, started_at_epoch=started, elapsed_seconds=elapsed,
        entries=min(entries, opts.max_entries), files=files, directories=len(records),
        symlinks_skipped=symlinks, mounts_skipped=mounts,
        hardlinks_deduplicated=hardlinks, excluded_skipped=excluded,
        errors=errors, errors_omitted=errors_omitted, truncated=truncated,
        records=sorted(records.values(), key=lambda item: item.path),
    )


def deep_hotspots(result: ScanResult, limit: int = 20, min_depth: int = 1) -> list[DirectoryUsage]:
    """Rank where files physically live, using cumulative bytes as a stable tiebreaker."""
    if not 1 <= limit <= 10_000:
        raise ScanError("limit must be between 1 and 10000")
    if min_depth < 0:
        raise ScanError("min_depth must be non-negative")
    candidates = [item for item in result.records if item.depth >= min_depth and item.self_bytes > 0]
    return sorted(candidates, key=lambda item: (-item.self_bytes, -item.total_bytes, -item.depth, item.path))[:limit]


def cumulative_directories(result: ScanResult, limit: int = 20, min_depth: int = 1) -> list[DirectoryUsage]:
    """Rank cumulative directory totals while letting callers exclude shallow parents."""
    if not 1 <= limit <= 10_000:
        raise ScanError("limit must be between 1 and 10000")
    candidates = [item for item in result.records if item.depth >= min_depth]
    return sorted(candidates, key=lambda item: (-item.total_bytes, -item.depth, item.path))[:limit]


def human_bytes(value: int) -> str:
    units = ("B", "KiB", "MiB", "GiB", "TiB", "PiB")
    amount = float(value)
    for unit in units:
        if amount < 1024 or unit == units[-1]:
            return f"{amount:.1f} {unit}" if unit != "B" else f"{int(amount)} B"
        amount /= 1024
    return f"{value} B"


def write_json(result: ScanResult, output: TextIO) -> None:
    json.dump(result.to_dict(), output, indent=2, sort_keys=True)
    output.write("\n")


def write_csv(records: Iterable[DirectoryUsage], output: TextIO) -> None:
    writer = csv.DictWriter(output, fieldnames=("path", "depth", "self_bytes", "total_bytes", "files", "directories", "errors"))
    writer.writeheader()
    for record in records:
        writer.writerow(asdict(record))
