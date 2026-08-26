# DeepDisk

DeepDisk is a read-only Linux disk-usage explorer for the question ordinary shallow `du` output leaves unanswered: **which deep subdirectories are actually holding the bytes?** It safely scans from `/` or any selected directory, reports direct and cumulative usage, preserves live progress from the first discovery step, and never deletes or modifies scanned files.

## Run the desktop explorer

```bash
./install.sh
./run.sh
```

`run.sh` repairs missing setup and launches the PySide6 GUI. Choose a root, start or cancel the scan, sort the deep results, and atomically export full JSON or ranked CSV. The table ranks **direct bytes** by default—where regular-file storage physically lives—while also showing each directory's cumulative subtree total.

On Debian/Ubuntu, setup visibly installs `libegl1` if PySide6 needs it. It never hides privilege use. Scanning `/` does not require root; inaccessible paths are counted as explicit errors instead of disappearing from the report.

## Exact CLI queries

```bash
./cli.sh demo
./cli.sh scan / --top 30 --min-depth 2
./cli.sh scan / --rank cumulative --top 50
./cli.sh scan /var --apparent --format json --output scan.json
./cli.sh scan / --format csv --output deep-consumers.csv
```

These cover searches such as “find deepest directories consuming disk space Linux,” “recursive disk usage from root without crossing mounts,” and “allocated size vs apparent size Python.” Progress is stable JSON on stderr; the requested table, JSON, or CSV is on stdout or atomically written with `--output`.

Exit codes are `0` for a complete scan, `2` for invalid input/failure, `3` when the configured entry bound truncates a valid partial result, and `130` for cancellation.

## Safety and accounting

- Read-only metadata traversal using `os.scandir`; no delete, cleanup, chmod, or ownership action exists.
- Symlinks are never followed.
- Hard-linked regular files are counted once by device/inode.
- Allocated blocks are the default; `--apparent` uses logical file length.
- One-filesystem traversal is the default. `--cross-filesystems` is explicit.
- When the root is `/`, `/proc`, `/sys`, `/dev`, and `/run` are excluded unless `--include-pseudo` is explicit.
- `--exclude`, `--max-entries`, and `--max-depth` bound the scan.
- Permission and transient filesystem errors are retained with bounded path and error code.

The scanner holds directory aggregates in memory, so a very large tree should use an appropriate `--max-entries` bound. Files that change during the scan can make the result a non-atomic point-in-time approximation. Network and virtual filesystems can block or report unusual metadata if explicitly included.

## Direct versus cumulative ranking

`--rank direct` answers where file bytes actually reside and avoids filling the list with the same shallow parent chain. `--rank cumulative` answers which subtrees are largest; use `--min-depth` to suppress broad parents. Both reports include direct bytes, cumulative bytes, recursive file/subdirectory counts, error counts, depth, and path.

## Existing tools and concrete distinction

[ncdu](https://github.com/rofl0r/ncdu), [dust](https://github.com/bootandy/dust), [gdu](https://github.com/dundee/gdu), and [dua-cli](https://github.com/Byron/dua-cli) are mature and often faster or more feature-rich. DeepDisk is intentionally narrower: a Python-standard-library core, explicit root-safe boundaries, direct-byte deep ranking that avoids ancestor repetition, machine-readable progress/results, a desktop control room, and a deterministic no-privilege demo. It does not claim their performance, deletion workflows, interactive terminal navigation, or platform breadth.

## Verification

```bash
bash -n install.sh run.sh cli.sh
python3 -m compileall -q deepdisk tests
python3 -m unittest discover -s tests -v
python3 -m deepdisk.cli demo
```

CI runs the core checks and complete offscreen GUI construction on Python 3.11 and 3.13. See [PROJECT_SPEC.md](PROJECT_SPEC.md), [CHANGELOG.md](CHANGELOG.md), and [SUPPORT.md](SUPPORT.md).

