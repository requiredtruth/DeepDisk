"""PySide6 control room for read-only DeepDisk scans."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from threading import Event

from .demo import run_demo
from .scanner import ROOT_EXCLUDES, ScanCancelled, ScanOptions, ScanResult, deep_hotspots, human_bytes, scan, write_csv, write_json


def main() -> int:
    from PySide6.QtCore import Qt, QThread, QTimer, Signal
    from PySide6.QtWidgets import (
        QApplication, QCheckBox, QFileDialog, QGridLayout, QHBoxLayout, QLabel,
        QLineEdit, QMainWindow, QMessageBox, QProgressBar, QPushButton, QSpinBox,
        QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
    )

    class ScanThread(QThread):
        progress = Signal(object)
        completed = Signal(object)
        failed = Signal(str, str)

        def __init__(self, options: ScanOptions, demo: bool = False) -> None:
            super().__init__()
            self.options = options
            self.demo = demo
            self.cancel_event = Event()

        def run(self) -> None:
            try:
                result = run_demo() if self.demo else scan(self.options, self.progress.emit, self.cancel_event)
                self.completed.emit(result)
            except ScanCancelled:
                self.failed.emit("CANCELLED", "Scan cancelled; no filesystem data was changed.")
            except Exception as exc:
                self.failed.emit(type(exc).__name__, str(exc)[:512])

        def cancel(self) -> None:
            self.cancel_event.set()

    class NumericItem(QTableWidgetItem):
        def __init__(self, display: str, number: int) -> None:
            super().__init__(display)
            self.number = number

        def __lt__(self, other) -> bool:  # type: ignore[no-untyped-def]
            if isinstance(other, NumericItem):
                return self.number < other.number
            return super().__lt__(other)

    class Window(QMainWindow):
        def __init__(self) -> None:
            super().__init__()
            self.worker: ScanThread | None = None
            self.result: ScanResult | None = None
            self.setWindowTitle("DeepDisk — Deep Linux disk usage")
            self.resize(1120, 720)

            root = QWidget()
            layout = QVBoxLayout(root)
            controls = QGridLayout()
            controls.addWidget(QLabel("Scan root"), 0, 0)
            self.path = QLineEdit("/")
            controls.addWidget(self.path, 0, 1, 1, 4)
            browse = QPushButton("Choose…")
            browse.clicked.connect(self.choose_root)
            controls.addWidget(browse, 0, 5)

            self.apparent = QCheckBox("Apparent sizes")
            self.same_fs = QCheckBox("Stay on one filesystem")
            self.same_fs.setChecked(True)
            self.include_pseudo = QCheckBox("Include Linux pseudo-filesystems")
            controls.addWidget(self.apparent, 1, 0, 1, 2)
            controls.addWidget(self.same_fs, 1, 2, 1, 2)
            controls.addWidget(self.include_pseudo, 1, 4, 1, 2)

            controls.addWidget(QLabel("Minimum result depth"), 2, 0)
            self.min_depth = QSpinBox()
            self.min_depth.setRange(0, 1024)
            self.min_depth.setValue(2)
            controls.addWidget(self.min_depth, 2, 1)
            controls.addWidget(QLabel("Maximum entries"), 2, 2)
            self.max_entries = QSpinBox()
            self.max_entries.setRange(1, 50_000_000)
            self.max_entries.setValue(2_000_000)
            controls.addWidget(self.max_entries, 2, 3)
            controls.addWidget(QLabel("Top results"), 2, 4)
            self.top = QSpinBox()
            self.top.setRange(1, 10_000)
            self.top.setValue(100)
            controls.addWidget(self.top, 2, 5)
            layout.addLayout(controls)

            actions = QHBoxLayout()
            self.start_button = QPushButton("Start read-only scan")
            self.start_button.clicked.connect(self.start_scan)
            self.cancel_button = QPushButton("Cancel")
            self.cancel_button.clicked.connect(self.cancel_scan)
            self.cancel_button.setEnabled(False)
            demo = QPushButton("Run synthetic demo")
            demo.clicked.connect(self.start_demo)
            self.export_json = QPushButton("Export full JSON…")
            self.export_json.clicked.connect(lambda: self.export("json"))
            self.export_csv = QPushButton("Export table CSV…")
            self.export_csv.clicked.connect(lambda: self.export("csv"))
            for button in (self.start_button, self.cancel_button, demo, self.export_json, self.export_csv):
                actions.addWidget(button)
            layout.addLayout(actions)

            self.status = QLabel("Ready. No scan has run.")
            self.progress = QProgressBar()
            self.progress.setRange(0, 1)
            self.progress.setValue(0)
            layout.addWidget(self.status)
            layout.addWidget(self.progress)

            self.table = QTableWidget(0, 7)
            self.table.setHorizontalHeaderLabels(("Direct", "Cumulative", "Files", "Subdirs", "Errors", "Depth", "Path"))
            self.table.setSortingEnabled(True)
            layout.addWidget(self.table)
            self.setCentralWidget(root)
            self._set_exports(False)

        def choose_root(self) -> None:
            selected = QFileDialog.getExistingDirectory(self, "Choose scan root", self.path.text())
            if selected:
                self.path.setText(selected)

        def options(self) -> ScanOptions:
            scan_root = Path(self.path.text()).expanduser().resolve(strict=True)
            excludes: tuple[Path, ...] = ()
            if scan_root == Path("/") and not self.include_pseudo.isChecked():
                excludes = tuple(Path(value) for value in ROOT_EXCLUDES)
            return ScanOptions(
                root=scan_root, apparent=self.apparent.isChecked(),
                one_file_system=self.same_fs.isChecked(), exclude=excludes,
                max_entries=self.max_entries.value(), max_depth=128,
            )

        def start_scan(self) -> None:
            try:
                options = self.options()
            except Exception as exc:
                QMessageBox.critical(self, "Invalid scan root", str(exc)[:512])
                return
            self._launch(ScanThread(options), "Discovering directories…")

        def start_demo(self) -> None:
            self._launch(ScanThread(ScanOptions(Path(tempfile.gettempdir())), demo=True), "Building and scanning synthetic fixture…")

        def _launch(self, worker: ScanThread, message: str) -> None:
            if self.worker and self.worker.isRunning():
                return
            self.worker = worker
            self.result = None
            self.table.setRowCount(0)
            self._set_exports(False)
            self.start_button.setEnabled(False)
            self.cancel_button.setEnabled(True)
            self.progress.setRange(0, 0)
            self.status.setText(message)
            worker.progress.connect(self.on_progress)
            worker.completed.connect(self.on_completed)
            worker.failed.connect(self.on_failed)
            worker.start()

        def cancel_scan(self) -> None:
            if self.worker and self.worker.isRunning():
                self.status.setText("Cancellation requested; finishing the current filesystem entry…")
                self.cancel_button.setEnabled(False)
                self.worker.cancel()

        def on_progress(self, item) -> None:  # type: ignore[no-untyped-def]
            self.status.setText(
                f"{item.phase}: {item.entries:,} entries, {human_bytes(item.bytes_read)}, "
                f"{item.elapsed_seconds:.1f}s — {item.current_path}"
            )

        def on_completed(self, result: ScanResult) -> None:
            self.result = result
            records = deep_hotspots(result, self.top.value(), self.min_depth.value())
            self.table.setSortingEnabled(False)
            self.table.setRowCount(len(records))
            for row, item in enumerate(records):
                values = (
                    human_bytes(item.self_bytes), human_bytes(item.total_bytes), str(item.files),
                    str(item.directories), str(item.errors), str(item.depth), item.path,
                )
                for column, value in enumerate(values):
                    numbers = (item.self_bytes, item.total_bytes, item.files, item.directories, item.errors, item.depth)
                    cell = NumericItem(value, numbers[column]) if column < 6 else QTableWidgetItem(value)
                    self.table.setItem(row, column, cell)
            self.table.setSortingEnabled(True)
            self.table.sortItems(0, Qt.SortOrder.DescendingOrder)
            self.progress.setRange(0, 1)
            self.progress.setValue(1)
            suffix = " Result was truncated at the configured bound." if result.truncated else ""
            self.status.setText(
                f"Complete: {result.entries:,} entries, {result.files:,} files, {len(result.errors):,} errors, "
                f"{result.elapsed_seconds:.2f}s.{suffix}"
            )
            self.start_button.setEnabled(True)
            self.cancel_button.setEnabled(False)
            self._set_exports(True)

        def on_failed(self, code: str, message: str) -> None:
            self.progress.setRange(0, 1)
            self.progress.setValue(0)
            self.status.setText(f"{code}: {message}")
            self.start_button.setEnabled(True)
            self.cancel_button.setEnabled(False)
            self._set_exports(False)

        def _set_exports(self, enabled: bool) -> None:
            self.export_json.setEnabled(enabled)
            self.export_csv.setEnabled(enabled)

        def export(self, kind: str) -> None:
            if not self.result:
                return
            extension = "json" if kind == "json" else "csv"
            path, _ = QFileDialog.getSaveFileName(self, "Export scan", f"deepdisk-scan.{extension}", f"{extension.upper()} (*.{extension})")
            if not path:
                return
            destination = Path(path)
            temporary = destination.with_name(f".{destination.name}.tmp")
            try:
                with temporary.open("w", encoding="utf-8", newline="") as handle:
                    if kind == "json":
                        write_json(self.result, handle)
                    else:
                        write_csv(deep_hotspots(self.result, self.top.value(), self.min_depth.value()), handle)
                    handle.flush()
                    os.fsync(handle.fileno())
                temporary.replace(destination)
                self.status.setText(f"Export complete: {destination}")
            except OSError as exc:
                temporary.unlink(missing_ok=True)
                QMessageBox.critical(self, "Export failed", f"{type(exc).__name__}: {exc}")

        def closeEvent(self, event) -> None:  # type: ignore[no-untyped-def]
            if self.worker and self.worker.isRunning():
                self.worker.cancel()
                if not self.worker.wait(3000):
                    self.status.setText("Cancellation pending; waiting for the current filesystem call to return…")
                    event.ignore()
                    return
            event.accept()

    app = QApplication([])
    window = Window()
    window.show()
    if os.environ.get("DEEPDISK_GUI_SMOKE") == "1":
        QTimer.singleShot(100, app.quit)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
