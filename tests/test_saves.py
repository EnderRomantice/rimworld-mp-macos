import hashlib
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from rwserver.process import UpdatingStatus
from rwserver.saves import request_command, snapshot, verify


SAVE = b"<savegame><game><tickManager><ticksGame>42</ticksGame></tickManager></game></savegame>"


class SaveTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="server test ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.folder = self.root / "Saves"
        self.folder.mkdir()
        self.command = self.root / "server-commands.txt"
        self.path = self.folder / "Server save #2.rws"
        self.initial = dict(Stage="playing", ProcessId=100, Started="session",
                            LastSave="Old", LastSaveTime="previous", Step="", SavingSince=None)
        self.final = dict(self.initial, LastSave=self.path.stem, LastSaveTime="now")
        self.now = 0.0
        clock = patch("rwserver.saves.time", wraps=time)
        fake = clock.start()
        self.addCleanup(clock.stop)
        fake.monotonic.side_effect = lambda: self.now
        fake.sleep.side_effect = self.advance

    def advance(self, duration):
        self.now += duration

    def publish(self):
        if not self.command.exists():
            return self.initial
        self.assertEqual(self.command.read_bytes(), b"save\n")
        self.command.unlink()
        self.path.write_bytes(SAVE)
        return self.final

    def test_save_only(self):
        self.assertEqual(snapshot(self.root, self.publish, False), self.path)
        self.assertFalse((self.root / "Backups").exists())

    def test_private_backup_survives_source_changes(self):
        path = snapshot(self.root, self.publish, True)
        self.assertEqual(path.parent, self.root / "Backups")
        self.assertNotIn(self.path.stem, path.name)
        self.path.write_bytes(b"changed")
        self.assertEqual(verify(path), hashlib.sha256(SAVE).hexdigest())
        for file in (path, path.with_suffix(".rws.sha256")):
            self.assertEqual(file.stat().st_mode & 0o077, 0)
        path.write_bytes(SAVE.replace(b"42", b"43"))
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            verify(path)

    def test_verify_requires_record_and_valid_xml(self):
        self.path.write_bytes(SAVE[:-5])
        with self.assertRaisesRegex(ValueError, "校验文件"):
            verify(self.path)
        digest = hashlib.sha256(self.path.read_bytes()).hexdigest()
        self.path.with_suffix(".rws.sha256").write_text(f"{digest}  {self.path.name}\n")
        with self.assertRaisesRegex(ValueError, "XML"):
            verify(self.path)

    def test_pending_command_never_overwritten(self):
        request_command(self.root, "stop")
        with self.assertRaisesRegex(ValueError, "待处理"):
            snapshot(self.root, lambda: self.initial, True)
        self.assertEqual(self.command.read_bytes(), b"stop\n")
        self.assertEqual(self.command.stat().st_mode & 0o077, 0)
        with self.assertRaises(ValueError):
            request_command(self.root, "save\nstop")

    def test_reject_busy_before_issuing_command(self):
        for changes in (dict(Stage="gathering"), dict(Step="loading"), dict(SavingSince="now")):
            with self.assertRaises(ValueError):
                snapshot(self.root, lambda: dict(self.initial, **changes), False)
        self.assertFalse(self.command.exists())

    def test_transient_loading_state_does_not_resubmit(self):
        def state():
            if self.now == 0.5:
                self.command.unlink()
                raise UpdatingStatus("updating")
            if self.now == 1:
                self.assertFalse(self.command.exists())
                self.path.write_bytes(SAVE)
                return self.final
            return self.initial

        self.assertEqual(snapshot(self.root, state, False, timeout=2), self.path)

    def test_restart_during_save(self):
        states = iter([self.initial, dict(self.final, Started="new session")])
        with self.assertRaisesRegex(ValueError, "运行状态"):
            snapshot(self.root, lambda: next(states), True)
        self.assertFalse((self.root / "Backups").exists())

    def test_waits_for_completed_and_reported_manual_save(self):
        def state():
            if self.now == 0:
                return self.initial
            if self.now == 0.5:
                self.command.unlink()
                auto = self.folder / "Server Autosave.rws"
                auto.write_bytes(SAVE)
                return dict(self.final, LastSave=auto.stem)
            if self.now == 1:
                self.path.write_bytes(SAVE[:-3])
                return self.final
            self.path.write_bytes(SAVE)
            if self.now == 1.5:
                return dict(self.final, SavingSince="now")
            return self.final

        self.assertEqual(snapshot(self.root, state, False), self.path)
        self.assertEqual(self.now, 2)

    def test_stale_file_and_unreported_new_file_do_not_count(self):
        self.path.write_bytes(SAVE)

        def state():
            if self.now == 0:
                return self.initial
            self.command.unlink(missing_ok=True)
            (self.folder / "unrelated.rws").write_bytes(SAVE)
            return self.final

        with self.assertRaises(TimeoutError):
            snapshot(self.root, state, True, timeout=1)
        self.assertFalse(self.command.exists())
        self.assertFalse((self.root / "Backups").exists())

    def test_save_not_credited_until_command_is_consumed(self):
        def state():
            if self.now == 0:
                return self.initial
            self.path.write_bytes(SAVE)
            return self.final

        with self.assertRaises(TimeoutError):
            snapshot(self.root, state, False, timeout=1)
        self.assertEqual(self.command.read_bytes(), b"save\n")

    def test_untrusted_status_cannot_select_external_file(self):
        def state():
            if self.now == 0:
                return self.initial
            self.command.unlink(missing_ok=True)
            outside = self.root / "outside.rws"
            outside.write_bytes(SAVE)
            if self.now == 0.5:
                return dict(self.final, LastSave="../outside")
            self.path.symlink_to(outside)
            return self.final

        with self.assertRaises(TimeoutError):
            snapshot(self.root, state, True, timeout=1)
        self.assertFalse((self.root / "Backups").exists())
