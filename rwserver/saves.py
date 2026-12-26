"""Dedicated server commands and independently verifiable save copies."""

import hashlib
import io
import os
from pathlib import Path
import tempfile
import time
from typing import Callable
import uuid
from xml.etree import ElementTree as ET

from .process import UpdatingStatus


def _write_new(path: Path, data: bytes) -> None:
    """Publish a complete, private file without replacing an existing entry."""
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".pending-") as temp:
        temp.write(data)
        temp.flush()
        os.fsync(temp.fileno())
        os.link(temp.name, path)


def request_command(root: Path, command: str) -> None:
    """Publish a complete command once. The mod reads and deletes the mailbox."""
    if command not in ("save", "stop"):
        raise ValueError("只支持 save 或 stop 命令")
    try:
        _write_new(root / "server-commands.txt", (command + "\n").encode("ascii"))
    except FileExistsError:
        raise ValueError("已有待处理的命令文件，请核对执行结果后再操作") from None


def _valid_save(data: bytes) -> bool:
    """Parse to EOF while discarding completed subtrees of large saves."""
    stack = []
    found = False
    try:
        for event, element in ET.iterparse(io.BytesIO(data), events=("start", "end")):
            if event == "start":
                stack.append(element.tag)
                continue
            if stack == ["savegame", "game", "tickManager", "ticksGame"]:
                found = (element.text or "").strip().isdecimal()
            stack.pop()
            element.clear()
    except ET.ParseError:
        return False
    return found


def _checksum_file(path: Path) -> Path:
    return path.with_name(path.name + ".sha256")


def verify(path: Path) -> str:
    """Check a .rws file and its adjacent SHA-256 record, without a running game."""
    record = _checksum_file(path)
    if path.suffix != ".rws" or path.is_symlink() or record.is_symlink():
        raise ValueError("请指定备份的 .rws 普通文件，不能使用符号链接")
    if not path.is_file() or not record.is_file():
        raise ValueError("找不到备份或对应的 .rws.sha256 校验文件")
    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if record.read_bytes() != f"{digest}  {path.name}\n".encode("utf-8"):
        raise ValueError("备份 SHA-256 校验失败")
    if not _valid_save(data):
        raise ValueError("备份存档 XML 不完整或缺少游戏时间")
    return digest


def _backup(folder: Path, data: bytes) -> Path:
    folder.mkdir(mode=0o700, exist_ok=True)
    if folder.is_symlink():
        raise ValueError("备份目录不能是符号链接")
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    path = folder / f"save-{stamp}-{uuid.uuid4().hex[:12]}.rws"
    digest = hashlib.sha256(data).hexdigest()
    _write_new(path, data)
    _write_new(_checksum_file(path), f"{digest}  {path.name}\n".encode("utf-8"))
    verify(path)
    return path


def _stamp(path: Path) -> tuple:
    info = path.stat()
    return info.st_ino, info.st_mtime_ns, info.st_size


def snapshot(root: Path, state: Callable[[], dict], keep: bool, timeout: float = 90) -> Path:
    """Request one save under the caller's control lock, then await publication."""
    folder = root / "Saves"
    if not folder.is_dir() or folder.is_symlink():
        raise ValueError("找不到独立的 Saves 目录，或目录是符号链接")
    if timeout <= 0:
        raise ValueError("保存超时必须为正数")
    before = {p: _stamp(p) for p in folder.glob("*.rws") if not p.is_symlink() and p.is_file()}
    initial = state()
    if initial.get("Stage") != "playing" or initial.get("Step") or initial.get("SavingSince"):
        raise ValueError("请等服务器进入游戏并完成加载、保存后再操作")
    request_command(root, "save")
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        time.sleep(min(0.5, max(0, deadline - time.monotonic())))
        try:
            current = state()
        except UpdatingStatus:
            continue  # Do not enqueue another save while the mod publishes progress.
        if (current.get("Stage") != "playing" or
                any(current.get(k) != initial.get(k) for k in ("ProcessId", "Started"))):
            raise ValueError("服务器已切换运行状态，保存结果未确认，请勿直接重试")
        if current.get("Step") or current.get("SavingSince") or (root / "server-commands.txt").exists():
            continue
        # LastSave in the mod's status is a filename without its extension.
        stem = current.get("LastSave")
        if not isinstance(stem, str) or not stem or Path(stem).name != stem or "autosave" in stem.lower():
            continue
        if not current.get("LastSaveTime") or all(
            current.get(k) == initial.get(k) for k in ("LastSave", "LastSaveTime")
        ):
            continue
        path = folder / (stem + ".rws")
        try:
            if path.is_symlink() or not path.is_file():
                continue
            stamp = _stamp(path)
            if stamp == before.get(path):
                continue
            data = path.read_bytes()
            if _stamp(path) != stamp or not _valid_save(data):
                continue
        except FileNotFoundError:
            continue  # Server-side retention may remove a file between polls.
        return _backup(root / "Backups", data) if keep else path
    raise TimeoutError("未确认新存档，命令可能已执行，请先核对服务器状态和存档")
