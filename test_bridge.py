"""Public fixtures are synthetic and require neither game."""

import gzip
import json
import os
import pickle
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from profile_io import (
    backup,
    restore,
    fingerprint,
    catalogue,
    free_slots,
    install,
    merge,
    varint,
)
from source import Line, decode, match


def fake_catalogue(names):
    raw = json.dumps(
        {"Entries": [{"Path": s, "Visible": True} for s in names]},
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode()
    return b"header" + varint(len(raw)) + raw + b"\x00tail"


class Tests(unittest.TestCase):
    def test_route_independence(self):
        for name in ("natsuki", "sayori", "yuri", "monika"):
            line = Line(name, 3, 101, "mc", "A green bicycle!")
            self.assertEqual(
                match([line], name, "mc", "A {i}green{/i} bicycle.", []), (line, True)
            )

    def test_duplicate(self):
        lines = [Line("scene", i, i, "x", "hello") for i in range(2)]
        with self.assertRaises(ValueError):
            match(lines, "scene", "x", "hello", [])

    def test_cross_speaker(self):
        with self.assertRaises(ValueError):
            match([Line("room", 1, 5, "n", "Test")], "room", "s", "Test", [])

    def test_reject_pickle_globals(self):
        with self.assertRaises(ValueError):
            decode(pickle.dumps(os.system, protocol=2))

    def test_pickle_data(self):
        data = {"score": [3, 1, 1], "name": "Тест"}
        self.assertEqual(decode(pickle.dumps(data, protocol=2)), data)

    def test_catalogue(self):
        old = fake_catalogue(["save_0.sav", "日" * 40])
        stage = fake_catalogue(["save_5.sav"])
        pre, _, post, entries = catalogue(merge(old, stage, 5))
        self.assertEqual((pre, post), (b"header", b"\x00tail"))
        self.assertEqual(entries[:-1], catalogue(old)[3])
        self.assertEqual(entries[-1]["Path"], "save_5.sav")
        for bad in (0, -1, 54):
            with self.assertRaises(ValueError):
                merge(old, stage, bad)
        with self.assertRaises(ValueError):
            merge(stage, stage, 5)

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.live = root / "live"
        self.before = root / "before"
        self.stage = root / "stage"
        self.before.mkdir()
        (self.before / "save_launcher.sav").write_bytes(fake_catalogue(["save_0.sav"]))
        (self.before / "save_0.sav").write_bytes(b"original")
        shutil.copytree(self.before, self.live)
        patcher = patch("profile_io.data_dir", return_value=root / "app")
        patcher.start()
        self.addCleanup(patcher.stop)
        with patch("profile_io.closed"):
            self.before = backup(self.live) / "plus"
        self.stage.mkdir()
        (self.stage / "save_launcher.sav").write_bytes(fake_catalogue(["save_5.sav"]))
        (self.stage / "save_5.sav").write_bytes(gzip.compress(b"\x00\x01\x00\x00demo"))
        (self.stage / "save_screenshot_5.png").write_bytes(b"\x89PNG\r\n\x1a\n")

    @patch("profile_io.closed")
    def test_commit(self, closed):
        install(self.live, self.stage, 5, self.before)
        self.assertNotIn(5, free_slots(self.live))
        self.assertEqual((self.live / "save_0.sav").read_bytes(), b"original")

    @patch("profile_io.closed")
    def test_interrupted_commit(self, closed):
        with (
            patch("profile_io.os.replace", side_effect=OSError),
            self.assertRaises(OSError),
        ):
            install(self.live, self.stage, 5, self.before)
        self.assertIn(5, free_slots(self.live))
        self.assertEqual(
            (self.live / "save_launcher.sav").read_bytes(),
            (self.before / "save_launcher.sav").read_bytes(),
        )

    @patch("profile_io.closed")
    def test_cloud_race(self, closed):
        (self.live / "save_0.sav").write_bytes(b"new")
        with self.assertRaises(ValueError):
            install(self.live, self.stage, 5, self.before)

    @patch("profile_io.closed")
    def test_restore_and_undo(self, closed):
        install(self.live, self.stage, 5, self.before)
        imported = fingerprint(self.live)
        undo = restore(self.live, self.before.parent, (imported, {"owner": ""}))
        self.assertEqual(fingerprint(self.live), fingerprint(self.before))
        restore(self.live, undo, (fingerprint(self.live), {"owner": ""}))
        self.assertEqual(fingerprint(self.live), imported)

    @patch("profile_io.closed")
    def test_damaged_snapshot(self, closed):
        (self.before / "save_0.sav").write_bytes(b"bad")
        state = fingerprint(self.live)
        with self.assertRaises(ValueError):
            restore(self.live, self.before.parent, (state, {"owner": ""}))
        self.assertEqual(fingerprint(self.live), state)

    @patch("profile_io.closed")
    def test_cloud_index_changed(self, closed):
        with (
            patch("cloud.stamp", return_value={"owner": "", "index": "changed"}),
            self.assertRaises(ValueError),
        ):
            install(self.live, self.stage, 5, self.before)
        self.assertIn(5, free_slots(self.live))

    @patch("profile_io.closed")
    def test_late_conflict_preserves_other_writer(self, closed):
        def race():
            if (self.live / "save_5.sav").exists():
                (self.live / "save_5.sav").write_bytes(b"external")

        closed.side_effect = race
        with self.assertRaises(ValueError):
            install(self.live, self.stage, 5, self.before)
        self.assertEqual((self.live / "save_5.sav").read_bytes(), b"external")
        self.assertFalse((self.live / "save_screenshot_5.png").exists())

    def test_gui(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from bridge import QApplication, Window

        app = QApplication.instance() or QApplication([])
        with patch("bridge.locations", return_value=([], None, self.live)):
            w = Window()
            self.assertEqual(w.slot.count(), 53)
            self.assertEqual(w.baseline.count(), 1)
            w.close()
            w.deleteLater()
            from PySide6.QtCore import QEvent

            app.sendPostedEvents(None, QEvent.DeferredDelete)
        app.processEvents()

    def test_choice_checkpoint(self):
        from scripts import Script, Speech, resolve

        key = ("fixture", 1, 12)
        job = dict(choice=key, identifier="scene_deadbeef")
        src = Script({"scene": [Speech(job["identifier"], "a", "Anchor")]}, {key: 2})
        anchor = Line("scene", 0, 10, "a", "Anchor")
        caption = Line("scene", 1, 11, "", "Prompt")
        menu = Line("scene", 2, 2, "@menu", "")
        query = ("scene", "a", "Anchor", [])
        self.assertEqual(
            resolve([anchor, caption, menu], job, query, src)[:2], (menu, True)
        )
        for lines in (
            [menu],
            [anchor, Line("scene", 2, 3, "@menu", "")],
            [anchor, menu, anchor, menu],
        ):
            with self.assertRaises(ValueError):
                resolve(lines, job, query, src)
        with self.assertRaises(ValueError):
            resolve([anchor, menu], job, query)

    def test_translated_block(self):
        from scripts import Script, Speech, resolve

        src = Script(
            {"scene": [Speech(str(i), tag, "Alpha") for i, tag in enumerate("abcab")]},
            {},
        )
        dest = [Line("scene", i, i, tag, "Beta") for i, tag in enumerate("abcab")]
        args = (dict(choice=None, identifier="3"), ("scene", "a", "Alpha", []), src)
        self.assertEqual(resolve(dest, *args)[:2], (dest[3], False))
        with self.assertRaises(ValueError):
            resolve(dest[:-1], *args)

    def test_history_is_opt_in(self):
        from scripts import extras

        links = {i: Line("room", i, i, "a", "") for i in range(7)}
        job = dict(
            seen=set(range(5)), clear=[1] * 10, first_poem=True, first_load=False, act=0
        )
        extras(self.stage, job, links, False, False)
        self.assertFalse((self.stage / "flags").exists())
        self.assertFalse((self.stage / "read.tsv").exists())
        extras(self.stage, job, links, True, True)
        self.assertEqual((self.stage / "flags").read_text(), "111111111010")
        self.assertEqual(
            (self.stage / "read.tsv").read_text().splitlines(),
            [f"room\t{i}" for i in range(5)],
        )
        with self.assertRaises(ValueError):
            extras(self.stage, dict(job, act=1), links, True, False)
        with self.assertRaises(ValueError):
            extras(self.stage, job, {}, False, True)

    @patch("profile_io.closed")
    def test_optional_exports(self, closed):
        blob = b"\x00\x01\x00\x00test"
        for changes in ({"save_0.sav": blob}, {"save_text.sav": b"bad"}):
            with self.assertRaises(ValueError):
                install(self.live, self.stage, 5, self.before, changes)
            self.assertEqual(fingerprint(self.live), fingerprint(self.before))
        install(self.live, self.stage, 5, self.before, {"save_text.sav": blob})
        self.assertEqual((self.live / "save_text.sav").read_bytes(), blob)
        self.assertFalse((self.live / "save_persistent.sav").exists())

    def test_local_archive(self):
        import struct
        import zlib
        from scripts import blocks

        payload = zlib.compress(pickle.dumps(({}, ["fixture"]), protocol=2))
        script = b"RENPY RPC2" + struct.pack("<III", 2, 22, len(payload)) + payload
        header = f"RPA-3.0 {34 + len(script):016x} 00000000\n".encode()
        # Protocol 2 Python 2 byte strings, one entry and one span.
        records = (
            b"\x80\x02}U\x0bscript.rpyc]K"
            + bytes([len(header)])
            + b"K"
            + bytes([len(script)])
            + b"U\x00\x87as."
        )
        path = self.stage / "test.rpa"
        path.write_bytes(header + script + zlib.compress(records))
        self.assertEqual(list(blocks(path)), [["fixture"]])
