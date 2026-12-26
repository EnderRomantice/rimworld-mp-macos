import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from rwserver import shrines


class ShrineTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="World test ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.folder = self.root / "LocalRuntime/WorldShrines"
        self.dll = self.folder / "WorldShrines.dll"
        self.digest = self.folder / "WorldShrines.sha256"
        self.mode("World")

    def mode(self, name):
        (self.root / "server.json").write_text(json.dumps({"Settings": {"Colonies": name}}))

    def install(self):
        self.folder.mkdir(mode=0o700, parents=True)
        self.dll.write_bytes(b"fixture")
        self.digest.write_text(hashlib.sha256(self.dll.read_bytes()).hexdigest() + "\n")
        for file in (self.dll, self.digest):
            file.chmod(0o600)

    @patch.dict(os.environ, DOTNET_STARTUP_HOOKS="foreign")
    def test_world_only_and_opt_in(self):
        self.assertNotIn("DOTNET_STARTUP_HOOKS", shrines.startup_environment(self.root))
        self.install()
        self.assertEqual(shrines.startup_environment(self.root)["DOTNET_STARTUP_HOOKS"], str(self.dll))
        for mode in ("Separate", "Shared"):
            self.mode(mode)
            self.assertNotIn("DOTNET_STARTUP_HOOKS", shrines.startup_environment(self.root))

    def test_reject_unsafe_or_incomplete_module(self):
        self.install()
        self.dll.chmod(0o644)
        with self.assertRaises(ValueError):
            shrines.startup_environment(self.root)
        self.dll.chmod(0o600)
        self.dll.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            shrines.startup_environment(self.root)
        self.dll.unlink()
        with self.assertRaises(ValueError):
            shrines.startup_environment(self.root)
        self.dll.symlink_to(self.digest)
        with self.assertRaises(ValueError):
            shrines.startup_environment(self.root)

    def test_exact_process_receipt(self):
        (self.root / "console.log").write_bytes(b"[world-shrines] installed pid=123\n")
        shrines.check_started(self.root, 123)
        with self.assertRaises(ValueError):
            shrines.check_started(self.root, 12)
