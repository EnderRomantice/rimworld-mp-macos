"""Serialize lifecycle changes and use the mod's own save-on-stop protocol."""

from contextlib import contextmanager
import fcntl
import os
from pathlib import Path
import socket
import subprocess
import time

from . import process, shrines
from .config import read_object, validate
from .install import MODS
from .saves import request_command


@contextmanager
def control_lock(root: Path):
    with (root / "control.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("另一个管理操作尚未结束，请稍后再试。") from None
        yield


def check_instance(root: Path) -> None:
    if not root.is_dir() or not (root / "server.json").is_file():
        raise ValueError("未找到实例，请先运行 init 或核对 --root。")
    for path in (root, root / "server.json"):
        info = path.stat()
        if path.is_symlink() or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError("请核对实例目录及配置的所有者和权限，目录应为 700，配置为 600。")


def preflight(root: Path) -> int:
    config = read_object(root / "server.json")
    validate(config)
    game = process.game_dir(root)
    if not os.access(game / "RimWorld", os.X_OK):
        raise ValueError("找不到可执行的游戏副本。")
    if not (root / "Config/ModsConfig.xml").is_file() or not (root / "Saves").is_dir():
        raise ValueError("缺少 ModsConfig.xml 或 Saves 目录。")
    if (any((root / name).is_symlink() for name in ("Saves", "Config", "Config/ModsConfig.xml",
                                                       "LocalRuntime", "LocalRuntime/RimWorld.app"))
            or any(path.is_symlink() for path in (root / "Saves").glob("*.rws"))):
        raise ValueError("运行目录、配置和存档不能链接到外部文件。")
    for item, _, assembly in MODS:
        mod = game.parents[1] / "Mods" / item
        if not all((mod / name).is_file() for name in ("About/About.xml", assembly)):
            raise ValueError(f"缺少创意工坊项目 {item} 的运行文件。")
    load = config["Load"]
    if load != "latest" and not (root / "Saves" / (load + ".rws")).is_file():
        raise ValueError("Load 指向的存档不存在，请检查 Saves。")
    if process.pids("steam_osx"):
        raise ValueError("Steam 正在运行。请先正常退出 Steam，避免专服占用账号。")
    port = config["Settings"]["Port"]
    with socket.socket() as probe:
        try:
            probe.bind(("", port))
        except OSError:
            raise ValueError(f"无法绑定 TCP {port}，请检查端口占用和权限。") from None
    return port


def start(root: Path, timeout: float = 180) -> dict:
    if process.find_pid(root) is not None:
        raise ValueError("进程已存在，未重复启动。请用 status 检查。")
    port = preflight(root)
    env = shrines.startup_environment(root)
    # Preserve old files for diagnosis. Never replay a previous session's mailbox.
    for name in ("console.log", "server-commands.txt", "server-stopped.txt", "server-status.json"):
        path = root / name
        if path.exists() or path.is_symlink():
            path.replace(root / (name + ".prev"))
    with (root / "console.log").open("xb") as output:
        child = subprocess.Popen(
            process.launch_args(root), cwd=process.game_dir(root), env=env,
            stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if child.poll() is not None:
            raise ValueError("进程已退出，请在本机检查 console.log 和 server.log。")
        if (root / "server-status.json").is_file():
            try:
                state = process.active_state(root)
            except ValueError:
                pass  # A partial status or a still-loading world is not ready.
            else:
                if state["ProcessId"] != child.pid or state["Port"] != port:
                    raise ValueError("就绪的进程或端口与预期不符，请核对配置。")
                if "DOTNET_STARTUP_HOOKS" in env:
                    shrines.check_started(root, child.pid)
                return state
        time.sleep(1)
    raise TimeoutError("启动超时，进程可能仍在加载。请检查 status 和日志，勿重复启动。")


def stop(root: Path, allow_players: bool = False, timeout: float = 120) -> None:
    state = process.active_state(root)
    if state.get("SavingSince"):
        raise ValueError("正在保存，请等待保存结束再停服。")
    if state["Players"] and not allow_players:
        raise ValueError("仍有在线玩家，已取消。确认维护窗口后可用 stop --allow-players。")
    pid = state["ProcessId"]
    marker = root / "server-stopped.txt"
    if marker.exists():
        raise ValueError("发现已有停服回执，请核对进程和日志。")
    request_command(root, "stop")
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        time.sleep(0.5)
        if process.find_pid(root) != pid:
            if marker.is_file() and marker.read_text().strip() == str(pid):
                return
            raise ValueError("进程已改变或退出，但缺少匹配的停服回执，请核对末次存档。")
        try:
            current = process.read_status(root, pid)
        except (FileNotFoundError, ValueError):
            continue
        if current.get("StopRefused", 0) != state.get("StopRefused", 0):
            raise ValueError("Mod 拒绝停服，请检查保存失败原因和剩余空间。")
    raise TimeoutError("尚未确认停服，未强制结束进程。请核对状态和日志。")
