"""DDLC Save Bridge desktop application."""

import re
import sys
import threading
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QScrollArea,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

import cloud
from profile_io import free_slots, snapshots, restore, fingerprint, verified
from runner import convert, locations, find_archive
from source import extract


class Worker(QThread):
    progress = Signal(str)
    prompt = Signal(str)
    problem = Signal(str)

    def __init__(self, args):
        super().__init__()
        self.args = args
        self.ready = threading.Event()

    def ask(self, text):
        self.ready.clear()
        self.prompt.emit(text)
        self.ready.wait()
        return self.answer

    def run(self):
        try:
            convert(*self.args, self.progress.emit, self.ask)
        except Exception as exc:
            self.problem.emit(str(exc))


class Window(QWidget):
    def __init__(self):
        super().__init__()
        self.worker = None
        self.setWindowTitle("DDLC Save Bridge 0.3.0")
        self.resize(820, 740)
        self.setMinimumWidth(660)
        self.setStyleSheet("""
            QWidget { background:#fff8fb; color:#372840; font-size:14px; }
            QLabel#title { font-size:29px; font-weight:750; }
            QLabel#sub { color:#785673; }
            QLabel#preview { background:#f7e6f1; border-radius:8px; padding:12px; }
            QLineEdit,QComboBox { background:white; padding:9px; border:1px solid #dfc7d9; border-radius:6px; }
            QPushButton { background:#f2e3ef; padding:10px 15px; border-radius:7px; font-weight:600; }
            QPushButton:hover { background:#ead2e4; }
            QPushButton#run { background:#933364; color:white; padding:14px; }
            QPushButton#run:hover { background:#7d2652; }
            QPushButton#run:disabled { background:#ba9eb1; }
            QProgressBar { border:0; background:#f2e3ef; max-height:5px; }
            QProgressBar::chunk { background:#b6427c; }
        """)
        root = QVBoxLayout(self)
        root.setContentsMargins(30, 26, 30, 26)
        root.setSpacing(14)
        title = QLabel("DDLC Save Bridge")
        title.setObjectName("title")
        root.addWidget(title)
        sub = QLabel(
            "ORIGINAL   →   PLUS!     /     Experimental local transfer   ·   0.3.0"
        )
        sub.setObjectName("sub")
        root.addWidget(sub)
        self.panel = QFrame()
        form = QFormLayout(self.panel)
        form.setContentsMargins(0, 8, 0, 4)
        form.setSpacing(11)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(self.panel)
        root.addWidget(scroll, 1)
        saves, game, profile = locations()
        self.source = QComboBox()
        self.source.setMinimumWidth(300)
        self.source.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        for f in saves:
            self.add(f)
        self.game = QLineEdit(str(game or ""))
        self.profile = QLineEdit(str(profile or ""))
        for label, field in [
            ("Original save", self.source),
            ("Plus installation", self.game),
            ("Plus profile", self.profile),
        ]:
            row = QHBoxLayout()
            row.addWidget(field, 1)
            btn = QPushButton("Browse…")
            btn.clicked.connect(lambda _, f=field: self.browse(f))
            row.addWidget(btn)
            form.addRow(label, row)
        self.preview = QLabel()
        self.preview.setObjectName("preview")
        self.preview.setWordWrap(True)
        self.preview.setTextFormat(Qt.PlainText)
        form.addRow(self.preview)
        self.baseline = QComboBox()
        self.slot = QComboBox()
        form.addRow("Existing Plus save", self.baseline)
        form.addRow("New manual save", self.slot)
        self.guided = QCheckBox(
            "Guided replay from an earlier Plus save in the same chapter"
        )
        form.addRow(self.guided)
        self.archive = QLineEdit(str(find_archive(game) or ""))
        self.archive.setPlaceholderText(
            "Optional for dialogue, required for choices and read history"
        )
        row = QHBoxLayout()
        row.addWidget(self.archive, 1)
        browse = QPushButton("Browse…")
        browse.clicked.connect(self.browse_archive)
        row.addWidget(browse)
        form.addRow("Original scripts.rpa", row)
        self.flags = QCheckBox("Earlier scene and tutorial flags")
        self.read = QCheckBox("Matched read history")
        for field in (self.flags, self.read):
            field.setToolTip(
                "Optional. Applies across all slots, including progress made after this save."
            )
        row = QHBoxLayout()
        row.addWidget(self.flags)
        row.addWidget(self.read)
        form.addRow("Merge profile data", row)
        self.cloud = QLabel()
        self.cloud.setWordWrap(True)
        self.cloud.setObjectName("sub")
        form.addRow(self.cloud)
        self.history = QComboBox()
        self.restore_button = QPushButton("Restore…")
        self.restore_button.clicked.connect(self.restore_snapshot)
        row = QHBoxLayout()
        row.addWidget(self.history, 1)
        row.addWidget(self.restore_button)
        form.addRow("Profile backups", row)
        self.status = QLabel(
            "Close Plus and let Steam Cloud finish syncing. Use only your own trusted local saves."
        )
        self.status.setTextFormat(Qt.PlainText)
        self.status.setWordWrap(True)
        self.status.setMinimumHeight(55)
        root.addWidget(self.status)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.hide()
        root.addWidget(self.progress)
        self.go = QPushButton("Back up and prepare transfer")
        self.go.setObjectName("run")
        self.go.clicked.connect(self.start)
        root.addWidget(self.go)
        self.source.currentIndexChanged.connect(self.inspect)
        self.profile.editingFinished.connect(self.refresh)
        self.refresh()
        self.inspect()

    def add(self, path):
        stamp = datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d  %H:%M")
        self.source.addItem(f"{path.name}    ·    {stamp}", str(path))
        self.source.setItemData(self.source.count() - 1, str(path), Qt.ToolTipRole)

    def browse(self, field):
        if field == self.source:
            name, _ = QFileDialog.getOpenFileName(
                self, "Choose Ren’Py save", "", "Save (*.save)"
            )
            if name:
                self.add(Path(name))
                field.setCurrentIndex(field.count() - 1)
        else:
            name = QFileDialog.getExistingDirectory(self, "Select folder", field.text())
            if name:
                field.setText(name)
                self.refresh()

    def browse_archive(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Select original script archive", "", "Ren’Py (scripts.rpa)"
        )
        if path:
            self.archive.setText(path)

    def inspect(self):
        try:
            src = Path(self.source.currentData())
            self.source.setToolTip(str(src))
            job, q = extract(src)
            player = next(p["value"] for p in job["values"] if p["key"] == "player")
            self.preview.setText(
                player
                + "    ·    "
                + ("Choice checkpoint" if job["choice"] else q[2][:135])
            )
        except Exception as e:
            self.preview.setText(
                str(e)
                if self.source.count()
                else "Choose an original manual dialogue save."
            )

    def restore_snapshot(self):
        try:
            profile = Path(self.profile.text()).resolve()
            base = Path(self.history.currentData())
            info = verified(base, profile)
            current = fingerprint(profile)
            guard = (current, cloud.stamp(profile))
            changed = sum(current.get(k) != v for k, v in info["files"].items())
            removed = len(current.keys() - info["files"].keys())
            if not (removed or changed):
                self.status.setText("This profile already matches the backup.")
                return
            question = (
                f"Restore the entire Plus profile from {self.history.currentText()}?\n"
                f"{changed} files will be restored and {removed} newer files removed. "
                "A verified backup of the current profile will be kept.\n"
                "Close Plus and wait for Steam Cloud before restoring."
            )
            if (
                QMessageBox.question(
                    self,
                    "Restore profile",
                    question,
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.No,
                )
                != QMessageBox.Yes
            ):
                return
            undo = restore(profile, base, guard)
            self.status.setText("Profile restored. Undo backup • " + str(undo))
            self.refresh()
        except Exception as exc:
            self.status.setText(str(exc))

    def refresh(self):
        self.history.clear()
        self.cloud.clear()
        self.restore_button.setEnabled(False)
        self.baseline.clear()
        self.slot.clear()
        if not self.profile.text():
            return
        d = Path(self.profile.text())
        try:
            self.cloud.setText(cloud.status(d))
            for base in snapshots(d):
                stamp = datetime.strptime(base.name, "%Y%m%d-%H%M%S-%f")
                self.history.addItem(stamp.strftime("%Y-%m-%d  %H:%M:%S"), str(base))
            self.restore_button.setEnabled(self.history.count() > 0)
            occupied = sorted(
                int(m[1])
                for f in d.glob("save_*.sav")
                if (m := re.fullmatch(r"save_(\d+)\.sav", f.name))
            )
            for box, slots in ((self.baseline, occupied), (self.slot, free_slots(d))):
                for i in slots:
                    box.addItem(
                        f"Page {i // 6 + 1}   ·   Cell {i % 6 + 1}     (save_{i}.sav)",
                        i,
                    )
        except Exception as e:
            self.status.setText("Check the Plus profile folder. " + str(e))

    def start(self):
        if not all(
            [
                self.source.count(),
                self.baseline.count(),
                self.slot.count(),
                self.game.text(),
            ]
        ):
            self.status.setText(
                "Choose an original save, Plus installation, initialized profile and empty slot."
            )
            return
        src = Path(self.source.currentData())
        args = (
            src,
            Path(self.game.text()).resolve(),
            Path(self.profile.text()).resolve(),
            self.baseline.currentData(),
            self.slot.currentData(),
            self.guided.isChecked(),
            Path(self.archive.text()).resolve() if self.archive.text() else None,
            self.flags.isChecked(),
            self.read.isChecked(),
        )
        self.worker = Worker(args)
        self.worker.progress.connect(self.status.setText)
        self.worker.prompt.connect(self.answer)
        self.worker.problem.connect(self.status.setText)
        self.worker.finished.connect(self.finish)
        self.panel.setEnabled(False)
        self.go.setEnabled(False)
        self.progress.show()
        self.worker.start()

    def answer(self, text):
        box = QMessageBox(self)
        box.setWindowTitle("Confirm transfer")
        box.setTextFormat(Qt.PlainText)
        box.setText(text)
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
        box.setDefaultButton(QMessageBox.No)
        self.worker.answer = box.exec() == QMessageBox.Yes
        self.worker.ready.set()

    def finish(self):
        self.go.setEnabled(True)
        self.panel.setEnabled(True)
        self.progress.hide()
        self.refresh()

    def closeEvent(self, event):
        if self.worker and self.worker.isRunning():
            self.status.setText(
                "Close the temporary game first, then wait for cleanup."
            )
            event.ignore()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = Window()
    window.show()
    sys.exit(app.exec())
