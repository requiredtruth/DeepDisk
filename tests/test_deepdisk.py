from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import patch

from deepdisk.cli import main
from deepdisk.demo import run_demo
from deepdisk.scanner import (
    ScanCancelled, ScanError, ScanOptions, cumulative_directories,
    deep_hotspots, human_bytes, scan, write_csv, write_json,
)


class DeepDiskTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(prefix="deepdisk-test-")
        self.root = Path(self.temporary.name) / "root"
        (self.root / "a/deep").mkdir(parents=True)
        (self.root / "b").mkdir()
        (self.root / "a/deep/large.bin").write_bytes(b"x" * 8192)
        (self.root / "b/small.bin").write_bytes(b"y" * 1024)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_deep_apparent_aggregation_and_ranking(self) -> None:
        result = scan(ScanOptions(self.root, apparent=True))
        by_path = {item.path: item for item in result.records}
        self.assertEqual(by_path[str(self.root)].total_bytes, 9216)
        self.assertEqual(by_path[str(self.root / "a/deep")].self_bytes, 8192)
        self.assertEqual(deep_hotspots(result, 1, 1)[0].path, str(self.root / "a/deep"))
        self.assertEqual(cumulative_directories(result, 1, 1)[0].path, str(self.root / "a/deep"))

    def test_symlinks_are_not_followed_and_hardlinks_are_deduplicated(self) -> None:
        os.symlink(self.root / "a", self.root / "linked-directory")
        os.link(self.root / "a/deep/large.bin", self.root / "b/hardlink.bin")
        result = scan(ScanOptions(self.root, apparent=True))
        self.assertEqual(result.symlinks_skipped, 1)
        self.assertEqual(result.hardlinks_deduplicated, 1)
        self.assertEqual(result.files, 2)
        self.assertEqual(next(item for item in result.records if item.path == str(self.root)).total_bytes, 9216)

    def test_excludes_remove_an_entire_subtree(self) -> None:
        result = scan(ScanOptions(self.root, apparent=True, exclude=(self.root / "a",)))
        self.assertEqual(result.files, 1)
        self.assertEqual(result.excluded_skipped, 1)
        self.assertFalse(any(item.path.startswith(str(self.root / "a")) for item in result.records))

    def test_entry_bound_is_explicit(self) -> None:
        result = scan(ScanOptions(self.root, apparent=True, max_entries=1))
        self.assertTrue(result.truncated)
        self.assertEqual(result.entries, 1)

    def test_depth_bound_is_explicit(self) -> None:
        result = scan(ScanOptions(self.root, apparent=True, max_depth=1))
        self.assertTrue(result.truncated)
        self.assertTrue(any(item["code"] == "MAX_DEPTH" for item in result.errors))

    def test_pre_requested_cancellation_stops_before_work(self) -> None:
        cancel = Event()
        cancel.set()
        with self.assertRaises(ScanCancelled):
            scan(ScanOptions(self.root, apparent=True), cancel=cancel)

    def test_permission_error_is_recorded_without_path_details_in_code(self) -> None:
        real_scandir = os.scandir

        def guarded(path):  # type: ignore[no-untyped-def]
            if Path(path) == self.root / "a":
                raise PermissionError("synthetic denied")
            return real_scandir(path)

        with patch("deepdisk.scanner.os.scandir", side_effect=guarded):
            result = scan(ScanOptions(self.root, apparent=True))
        self.assertTrue(any(item["code"] == "PermissionError" for item in result.errors))

    def test_progress_starts_before_scan_and_reports_real_bytes(self) -> None:
        events = []
        scan(ScanOptions(self.root, apparent=True), progress=events.append)
        self.assertEqual(events[0].phase, "discovering")
        self.assertEqual(events[-1].phase, "complete")
        self.assertEqual(events[-1].bytes_read, 9216)

    def test_json_and_csv_are_machine_readable(self) -> None:
        result = scan(ScanOptions(self.root, apparent=True))
        json_output = io.StringIO()
        write_json(result, json_output)
        self.assertEqual(json.loads(json_output.getvalue())["schema"], 1)
        csv_output = io.StringIO()
        write_csv(deep_hotspots(result, 5, 1), csv_output)
        self.assertIn("self_bytes,total_bytes", csv_output.getvalue())

    def test_bounds_and_human_sizes(self) -> None:
        with self.assertRaises(ScanError):
            ScanOptions(self.root, max_entries=0).normalized()
        with self.assertRaises(ScanError):
            deep_hotspots(scan(ScanOptions(self.root)), 0)
        self.assertEqual(human_bytes(1024), "1.0 KiB")

    def test_synthetic_demo_and_cli(self) -> None:
        result = run_demo()
        self.assertEqual(result.files, 3)
        self.assertEqual(main(["demo"]), 0)


if __name__ == "__main__":
    unittest.main()
