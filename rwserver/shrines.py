"""Opt-in World-only hook. Never inherit unrelated startup hooks."""

import hashlib
import os
from pathlib import Path

from .config import read_object


def startup_environment(root: Path) -> dict:
    env = dict(os.environ, DOTNET_gcServer="1")
    env.pop("DOTNET_STARTUP_HOOKS", None)
    if read_object(root / "server.json")["Settings"]["Colonies"] != "World":
        return env
    directory = root / "LocalRuntime/WorldShrines"
    if not directory.exists() and not directory.is_symlink():
        return env
    dll = directory / "WorldShrines.dll"
    digest = directory / "WorldShrines.sha256"
    if os.pathsep in str(dll) or not directory.is_dir():
        raise ValueError("远古遗迹模块路径无效。")
    for path in (directory, dll, digest):
        if path.is_symlink() or (path != directory and not path.is_file()):
            raise ValueError("远古遗迹模块缺少文件或存在符号链接。")
        info = path.stat()
        if info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError("请核对远古遗迹模块的所有者和私有权限。")
    if hashlib.sha256(dll.read_bytes()).hexdigest() != digest.read_text().strip():
        raise ValueError("远古遗迹模块校验失败。")
    env["DOTNET_STARTUP_HOOKS"] = str(dll)
    return env


def check_started(root: Path, pid: int) -> None:
    with (root / "console.log").open("rb") as log:
        lines = log.read(1024 * 1024).splitlines()
    if f"[world-shrines] installed pid={pid}".encode() not in lines:
        raise ValueError("专服已运行，但未确认远古遗迹补丁。请核对日志，勿重复开服。")
