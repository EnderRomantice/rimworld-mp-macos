from contextlib import redirect_stdout
from datetime import datetime, timezone, timedelta
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from rwserver import config, lifecycle, process
from rwserver.__main__ import join, latency, summary


class ServerTests(unittest.TestCase):
    def setUp(self):
        sandbox = tempfile.TemporaryDirectory(prefix="test server ")
        self.addCleanup(sandbox.cleanup)
        self.root = Path(sandbox.name).resolve()
        self.config = config.new_config()
        self.file = self.root / "server.json"
        self.file.write_text(json.dumps(self.config))
        self.file.chmod(0o600)
        self.status = self.root / "server-status.json"
        self.state = dict(ProcessId=42, Started="session", Updated=datetime.now(timezone.utc).isoformat(),
                          Stage="playing", Port=29544, Players=[], Step="", StopRefused=0)
        self.status.write_text(json.dumps(self.state))

    def test_secret_is_generated_per_install(self):
        self.assertEqual(config.read_object(config.TEMPLATE)["Password"], "")
        self.assertGreaterEqual(len(self.config["Password"]), 20)
        self.assertNotEqual(self.config["Password"], config.new_config()["Password"])
        self.assertEqual(self.config["Settings"]["Visibility"], "Private")
        self.assertFalse(self.config["OpenRouterPort"])

    def test_unsafe_config_fails_closed(self):
        cases = [dict(Password=""), dict(Load="../elsewhere"), dict(Load=""),
                 dict(MinPlayers=9), dict(OpenRouterPort=True), dict(SteamRelay=True)]
        for override in cases:
            with self.assertRaises(ValueError):
                config.validate(dict(self.config, **override))
        for setting in [dict(Visibility="Public"), dict(Port=True), dict(Port=1023),
                        dict(MaxPlayers=17), dict(Colonies="unknown")]:
            with self.assertRaises(ValueError):
                config.new_config(**setting)

    def test_private_permissions(self):
        lifecycle.check_instance(self.root)
        self.file.chmod(0o644)
        with self.assertRaises(ValueError):
            lifecycle.check_instance(self.root)

    def test_distinguish_sibling_instances_and_client(self):
        other = self.root.with_name(self.root.name + " Test")
        commands = ["./RimWorld", " ".join(process.launch_args(other)),
                    " ".join(process.launch_args(self.root))]
        results = [subprocess.CompletedProcess([], 0, c) for c in commands]
        with patch.object(process, "pids", return_value=[10, 20, 42]), \
                patch.object(process, "_run", side_effect=results):
            self.assertEqual(process.find_pid(self.root), 42)

    def test_refuse_conflicting_arguments(self):
        cmd = " ".join(process.launch_args(self.root)) + " -unexpected"
        with patch.object(process, "pids", return_value=[42]), \
                patch.object(process, "_run", return_value=subprocess.CompletedProcess([], 0, cmd)), \
                self.assertRaises(ValueError):
            process.find_pid(self.root)

    def test_status_requires_current_process_and_fresh_timestamp(self):
        self.assertEqual(process.read_status(self.root, 42), self.state)
        with self.assertRaises(ValueError):
            process.read_status(self.root, 43)
        for delta in (-60, 60):
            stamp = datetime.now(timezone.utc) + timedelta(seconds=delta)
            self.status.write_text(json.dumps(dict(self.state, Updated=stamp.isoformat())))
            with self.assertRaises(ValueError):
                process.read_status(self.root, 42)
        self.assertEqual(process.timestamp("2025-01-01T00:00:00.1234567Z").microsecond, 123456)

    def test_port_must_belong_to_process(self):
        with patch.object(process, "find_pid", return_value=42), \
                patch.object(process, "listening", return_value=False) as check, \
                self.assertRaises(ValueError):
            process.active_state(self.root)
        check.assert_called_once_with(42, 29544)

    def test_output_redacts_players_and_credentials(self):
        state = dict(self.state, Players=["test-user"], JoinCode="private-code",
                     AdminSession="private-session", PlayerRows=[{"Name": "test-user", "Ping": -1}])
        output = io.StringIO()
        with redirect_stdout(output):
            summary(state)
            latency(state)
            with self.assertRaises(ValueError):
                join(self.root, state)
        self.assertIn("等待采样", output.getvalue())
        for secret in ("test-user", "private-code", "private-session", self.config["Password"]):
            self.assertNotIn(secret, output.getvalue())

    def test_control_lock_excludes_other_actions(self):
        with lifecycle.control_lock(self.root), self.assertRaises(ValueError):
            with lifecycle.control_lock(self.root):
                self.fail("lock must be exclusive")

    def test_no_duplicate_launch_or_automatic_steam_exit(self):
        with patch.object(process, "find_pid", return_value=42), \
                patch.object(subprocess, "Popen") as spawn, self.assertRaises(ValueError):
            lifecycle.start(self.root)
        spawn.assert_not_called()
        game = process.game_dir(self.root)
        game.mkdir(parents=True)
        (game / "RimWorld").touch(mode=0o700)
        (self.root / "Config").mkdir()
        (self.root / "Config/ModsConfig.xml").touch()
        (self.root / "Saves").mkdir()
        with patch.object(lifecycle, "MODS", ()), patch.object(process, "pids", return_value=[10]):
            with self.assertRaisesRegex(ValueError, "Steam"):
                lifecycle.preflight(self.root)
            (self.root / "Saves/link.rws").symlink_to(self.root / "outside.rws")
            with self.assertRaisesRegex(ValueError, "链接"):
                lifecycle.preflight(self.root)

    def test_stop_refuses_players_and_in_progress_save(self):
        for change in (dict(Players=["test-user"]), dict(SavingSince="now")):
            with patch.object(process, "active_state", return_value=dict(self.state, **change)), \
                    self.assertRaises(ValueError):
                lifecycle.stop(self.root)
        self.assertFalse((self.root / "server-commands.txt").exists())

    def test_stop_requires_matching_receipt(self):
        marker = self.root / "server-stopped.txt"
        with patch.object(process, "active_state", return_value=self.state), \
                patch.object(process, "find_pid", return_value=None), \
                patch.object(lifecycle.time, "sleep", side_effect=lambda _: marker.write_text("42")):
            lifecycle.stop(self.root)
        self.assertEqual((self.root / "server-commands.txt").read_text(), "stop\n")
        marker.unlink()
        (self.root / "server-commands.txt").unlink()
        with patch.object(process, "active_state", return_value=self.state), \
                patch.object(process, "find_pid", return_value=None), \
                patch.object(lifecycle.time, "sleep"), self.assertRaisesRegex(ValueError, "回执"):
            lifecycle.stop(self.root)

    def test_stop_refused_by_mod(self):
        with patch.object(process, "active_state", return_value=self.state), \
                patch.object(process, "find_pid", return_value=42), \
                patch.object(process, "read_status", return_value=dict(self.state, StopRefused=1)), \
                patch.object(lifecycle.time, "sleep"), self.assertRaisesRegex(ValueError, "拒绝"):
            lifecycle.stop(self.root)
