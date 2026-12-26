import hashlib
import json
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

from rwserver import install as installer


class InstallationTests(unittest.TestCase):
    def setUp(self):
        sandbox = tempfile.TemporaryDirectory()
        self.addCleanup(sandbox.cleanup)
        self.base = Path(sandbox.name)
        self.steam = self.base / "Steam Library/steamapps"
        self.target = self.base / "Application Support/专服 副本"
        self.app = self.steam / "common/RimWorld/RimWorld.app"
        self.mods = self.steam / "workshop/content/294100"
        self.config = {"Settings": {"ServerName": "测试实例", "LanDiscovery": False}}
        self.write(self.app / "Version.txt", "1.7.5041 rev1065\r\n")
        self.write(self.app / "Contents/MacOS/RimWorld").chmod(0o755)
        self.write(self.app / "Contents/MacOS/Assembly-CSharp.dll")
        self.write(self.app / "Data/Core/About/About.xml", "<ModMetaData/>")
        self.write(self.app / "Data/Royalty/About/About.xml", "<ModMetaData/>")
        for item, package, assembly in installer.MODS:
            self.write(self.mods / item / assembly)
            self.write(self.mods / item / "About/About.xml",
                       f"<ModMetaData><packageId>{package.upper()}</packageId>"
                       "<supportedVersions><li>1.7</li></supportedVersions></ModMetaData>")

    @staticmethod
    def write(path, value="fixture"):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value, encoding="utf-8")
        return path

    def run_install(self):
        installer.install(self.target, self.steam, self.config)

    def assert_clean(self):
        self.assertFalse(self.target.exists())
        self.assertFalse(list(self.target.parent.glob(".rwserver-*")))

    def test_fresh_private_install_without_client_data(self):
        for name in ("Mods/Custom/About/About.xml", "Config/ModsConfig.xml", "Saves/test.rws",
                     "Data/Unofficial/About/About.xml", "Contents/MacOS/player.identity",
                     "Contents/MacOS/server.json", "Contents/MacOS/save.rws"):
            self.write(self.app / name, "client data")
        self.run_install()
        bundle = self.target / "LocalRuntime/RimWorld.app"
        self.assertEqual(sorted(p.name for p in (bundle / "Mods").iterdir()),
                         ["2009463077", "3825809806"])
        self.assertEqual({p.name for p in (bundle / "Data").iterdir()}, {"Core", "Royalty"})
        self.assertTrue((bundle / "Contents/MacOS/RimWorld").stat().st_mode & stat.S_IXUSR)
        self.assertFalse(any(p.read_bytes() == b"client data"
                             for p in self.target.rglob("*") if p.is_file()))
        for directory in (self.target, self.target / "Saves", self.target / "Backups"):
            self.assertEqual(stat.S_IMODE(directory.stat().st_mode), 0o700)
        for name in ("server.json", "Config/ModsConfig.xml"):
            self.assertEqual(stat.S_IMODE((self.target / name).stat().st_mode), 0o600)
        self.assertEqual(json.loads((self.target / "server.json").read_text()), self.config)
        xml = ET.parse(self.target / "Config/ModsConfig.xml")
        self.assertEqual(xml.getroot().tag, "ModsConfigData")
        self.assertEqual(xml.findtext("version"), "1.7.5041 rev1065")
        self.assertEqual([x.text for x in xml.findall("activeMods/li")],
                         ["brrainz.harmony", "ludeon.rimworld", "rimworld.multiplayer"])
        self.assertIn("ludeon.rimworld.royalty", [x.text for x in xml.findall("knownExpansions/li")])
        self.write(self.app / "Contents/MacOS/Assembly-CSharp.dll", "a later update")
        self.assertEqual((bundle / "Contents/MacOS/Assembly-CSharp.dll").read_text(), "fixture")

    def test_restore_into_new_instance_only(self):
        data = b"<savegame><game><tickManager><ticksGame>8</ticksGame></tickManager></game></savegame>"
        backup = self.base / "backup.rws"
        backup.write_bytes(data)
        record = self.base / "backup.rws.sha256"
        record.write_text(f"{hashlib.sha256(data).hexdigest()}  {backup.name}\n")
        installer.install(self.target, self.steam, self.config, backup)
        self.assertEqual((self.target / "Saves/restore.rws").read_bytes(), data)
        self.assertEqual(json.loads((self.target / "server.json").read_text())["Load"], "restore")
        self.assertNotIn("Load", self.config)
        with self.assertRaises(ValueError):
            installer.install(self.target, self.steam, self.config, backup)
        backup.write_bytes(b"damaged")
        self.target = self.base / "alternative"
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            installer.install(self.target, self.steam, self.config, backup)
        self.assert_clean()

    def test_existing_empty_directory_and_broken_link_are_protected(self):
        self.target.mkdir(parents=True)
        with self.assertRaises(ValueError):
            self.run_install()
        self.assertFalse(list(self.target.iterdir()))
        self.target.rmdir()
        self.target.symlink_to(self.base / "missing")
        with self.assertRaises(ValueError):
            self.run_install()
        self.assertTrue(self.target.is_symlink())

    def test_concurrent_directory_creation_is_protected(self):
        publish = installer._publish

        def race(stage, root):
            root.mkdir()
            publish(stage, root)

        with patch.object(installer, "_publish", race), self.assertRaises(FileExistsError):
            self.run_install()
        self.assertFalse(list(self.target.iterdir()))
        self.assertFalse(list(self.target.parent.glob(".rwserver-*")))

    def test_dest_inside_steam_is_rejected(self):
        self.target = self.app / "LocalRuntime"
        with self.assertRaises(ValueError):
            self.run_install()
        self.assert_clean()

    def test_wrong_game_version_or_mod_fails_before_install(self):
        for path, bad_text in ((self.app / "Version.txt", "1.6.1234"),
                               (self.mods / "3825809806/About/About.xml", "<broken"),
                               (self.mods / "2009463077/About/About.xml", "<ModMetaData/>")):
            with self.subTest(path=path.name):
                previous = path.read_bytes()
                self.write(path, bad_text)
                with self.assertRaises(ValueError):
                    self.run_install()
                self.assert_clean()
                path.write_bytes(previous)

    def test_missing_assembly_fails_before_install(self):
        (self.mods / "3825809806/Assemblies/ColonyTogether.Prototype.dll").unlink()
        with self.assertRaises(ValueError):
            self.run_install()
        self.assert_clean()

    def test_symlink_into_client_data_is_not_copied(self):
        target = self.write(self.base / "outside")
        (self.mods / "2009463077/linked").symlink_to(target)
        with self.assertRaises(ValueError):
            self.run_install()
        self.assert_clean()
        self.assertEqual(target.read_text(), "fixture")

    def test_interrupted_copy_or_bad_binary_leaves_no_instance(self):
        with patch.object(installer.shutil, "copytree", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                self.run_install()
        self.assert_clean()
        with patch.object(installer.filecmp, "cmp", return_value=False):
            with self.assertRaises(ValueError):
                self.run_install()
        self.assert_clean()


if __name__ == "__main__":
    unittest.main()
