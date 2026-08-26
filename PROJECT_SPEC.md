# Project specification

## Objective

Find the deepest directories responsible for Linux disk consumption without modifying the scanned filesystem. Support `/` safely, preserve truthful progress, and expose stable human and machine output.

## Invariants

- Traversal never follows symlinks or performs a filesystem mutation.
- One-filesystem mode is default; Linux pseudo-filesystems are excluded by default only when scanning `/`.
- Every long scan emits discovery before reading, then reading, aggregation, and a terminal state.
- Allocated and apparent byte modes are explicit; hard links do not inflate totals.
- Direct-byte ranking identifies storage-bearing deep directories without repeating only their ancestors.
- Entry/depth/output bounds and cancellation are deliberate and observable.
- Permission errors and truncation remain visible; no scan silently claims completeness.
- Exports use temporary-file replacement and never overwrite with a partial report.

## Acceptance evidence

- Bash syntax and Python compilation pass.
- Eleven deterministic unit/integration tests cover aggregation, hard links, symlinks, excludes, entry/depth bounds, cancellation, errors, progress, serialization, and demo execution.
- The bundled demo performs a real scan of a generated multi-level fixture.
- The full PySide6 window constructs offscreen in CI on Python 3.11 and 3.13.
- Privacy and excluded-project scans pass before publication.
