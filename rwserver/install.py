"""Create a private macOS server tree from an existing Steam installation."""

import ctypes
import filecmp
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
from typing import Optional
from xml.etree import ElementTree as ET

from .saves import verify


# Workshop item, package ID, assembly relative to the item.
MODS = (
    ("2009463077", "brrainz.harmony", "1.7/Assemblies/0Harmony.dll"),
    ("3825809806", "rimworld.multiplayer", "Assemblies/ColonyTogether.Prototype.dll"),
)
EXPANSIONS = ("Royalty", "Ideology", "Biotech", "Anomaly", "Odyssey")
BUNDLE_FILES = {
    "Contents", "Data", "Version.txt", "EULA.txt", "Licenses.txt",
    "ThirdPartyNoticesDotNetRuntime.txt", "Readme.txt", "ScenarioPreview.jpg",
    "SteamInputDefaultConfiguration.vdf", "SteamInputDefaultConfiguration_SteamDeck.vdf",
    "SteamInputDefaultConfiguration_SteamFrame.vdf",
}
PRIVATE_NAMES = {
    "mods", "saves", "backups", "config", "userdata", "colonytogetherprivate",
    "colonytogetherprofile.json", "player.identity", "player.copy", "prefs.xml",
    "modsconfig.xml", "server.json", "server-status.json", "server-chat.json",
    "server-commands.txt",
}


def _copy_tree(source: Path, dest: Path, *, game: bool = False) -> None:
    """Never follow links or bring the player's local Mods directory into the copy."""
    def ignore(directory, names):
        folder = Path(directory)
        allowed = None
        if game and folder == source:
            allowed = BUNDLE_FILES
        elif game and folder == source / "Data":
            allowed = {"Core", *EXPANSIONS}
        skip = set()
        for name in names:
            if ((allowed is not None and name not in allowed)
                    or name.startswith(".") or name.lower() in PRIVATE_NAMES
                    or name.lower().endswith((".rws", ".log"))):
                skip.add(name)
            elif (folder / name).is_symlink():
                raise ValueError("安装源包含符号链接，请在 Steam 验证文件后重试。")
        return skip

    if source.is_symlink() or not source.is_dir():
        raise ValueError(f"需要本地安装目录：{source.name}")
    shutil.copytree(source, dest, ignore=ignore, symlinks=True)


def _check_files(source: Path, copy: Path, files) -> None:
    for name in files:
        path = copy / name
        if (path.is_symlink() or not path.is_file() or not path.stat().st_size
                or not filecmp.cmp(source / name, path, shallow=False)):
            raise ValueError(f"缺少文件或副本校验失败：{name}")


def _install_runtime(steamapps: Path, bundle: Path) -> str:
    app = steamapps / "common/RimWorld/RimWorld.app"
    workshop = steamapps / "workshop/content/294100"
    version = (app / "Version.txt").read_text(encoding="utf-8-sig").strip()
    if not re.fullmatch(r"1\.7\.\d+(?: rev\d+)?", version):
        raise ValueError("需要 RimWorld 1.7 系列的 macOS 版。")
    if not os.access(app / "Contents/MacOS/RimWorld", os.X_OK):
        raise ValueError("缺少可执行的 RimWorld 程序。请在 Steam 验证游戏文件。")
    for item, package, assembly in MODS:
        src = workshop / item
        try:
            about = ET.parse(src / "About/About.xml")
        except ET.ParseError as exc:
            raise ValueError(f"创意工坊项目 {item} 的 About.xml 格式错误。") from exc
        versions = {node.text for node in about.findall("supportedVersions/li")}
        if (about.findtext("packageId", "").strip().lower() != package
                or "1.7" not in versions or not (src / assembly).is_file()):
            raise ValueError(f"请检查创意工坊项目 {item} 的包名、版本和程序集。")

    _copy_tree(app, bundle, game=True)
    _check_files(app, bundle, ("Version.txt", "Contents/MacOS/RimWorld",
                               "Contents/MacOS/Assembly-CSharp.dll", "Data/Core/About/About.xml"))
    for item, _, assembly in MODS:
        src, dest = workshop / item, bundle / "Mods" / item
        _copy_tree(src, dest)
        _check_files(src, dest, ("About/About.xml", assembly))
    return version


def _write_mods(path: Path, version: str) -> None:
    doc = ET.Element("ModsConfigData")
    ET.SubElement(doc, "version").text = version
    active = ET.SubElement(doc, "activeMods")
    for package in (MODS[0][1], "ludeon.rimworld", MODS[1][1]):
        ET.SubElement(active, "li").text = package
    # Recognize installed DLC without automatically enabling them on first launch.
    known = ET.SubElement(doc, "knownExpansions")
    for expansion in EXPANSIONS:
        ET.SubElement(known, "li").text = "ludeon.rimworld." + expansion.lower()
    ET.indent(doc)
    ET.ElementTree(doc).write(path, encoding="utf-8", xml_declaration=True)
    path.chmod(0o600)


def _publish(stage: Path, root: Path) -> None:
    # Plain rename() may replace a directory created by another installer, even
    # after a final existence check. Use the OS's atomic no-replace operation.
    libc = ctypes.CDLL(None, use_errno=True)
    src, dst = os.fsencode(stage), os.fsencode(root)
    if sys.platform == "darwin":
        result = libc.renamex_np(src, dst, 0x00000004)  # RENAME_EXCL
    elif sys.platform.startswith("linux") and hasattr(libc, "renameat2"):
        result = libc.renameat2(-100, src, -100, dst, 1)  # AT_FDCWD, RENAME_NOREPLACE
    else:
        raise OSError("当前系统不支持安全发布，请在 macOS 上安装。")
    if result:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error), str(root))


def install(root: Path, steamapps: Path, config: dict, backup: Optional[Path] = None) -> None:
    """Install into a new directory only. No changes to the original installation."""
    if root.is_symlink() or root.exists():
        raise ValueError("目标目录已存在，未覆盖。请指定新的实例目录。")
    root, steamapps = root.resolve(), steamapps.resolve()
    if root == steamapps or steamapps in root.parents:
        raise ValueError("实例目录必须位于 steamapps 之外。")
    if backup is not None:
        digest = verify(backup)
    root.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".rwserver-", dir=root.parent) as temporary:
        stage = Path(temporary) / "instance"
        stage.mkdir(mode=0o700)
        for name in ("LocalRuntime", "Saves", "Backups", "Config"):
            (stage / name).mkdir(mode=0o700)
        version = _install_runtime(steamapps, stage / "LocalRuntime/RimWorld.app")
        _write_mods(stage / "Config/ModsConfig.xml", version)
        if backup is not None:
            restored = stage / "Saves/restore.rws"
            shutil.copyfile(backup, restored)
            restored.chmod(0o600)
            if hashlib.sha256(restored.read_bytes()).hexdigest() != digest:
                raise ValueError("恢复副本与校验值不一致，已取消初始化。")
            config = dict(config, Load=restored.stem)
        with (stage / "server.json").open("x", encoding="utf-8") as output:
            os.fchmod(output.fileno(), 0o600)
            json.dump(config, output, ensure_ascii=False, indent=2, allow_nan=False)
            output.write("\n")
        _publish(stage, root)
