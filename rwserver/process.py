"""Inspect only the dedicated process associated with the requested data directory."""

from datetime import datetime, timezone
import re
import subprocess
from pathlib import Path
from typing import Optional

from .config import read_object


class UpdatingStatus(ValueError):
    """The same server may publish a readable status again on its next tick."""


def game_dir(root: Path) -> Path:
    return root / "LocalRuntime/RimWorld.app/Contents/MacOS"


def launch_args(root: Path) -> list:
    return ["./RimWorld", "-Headless", f"-savedatafolder={root}", f"-rwserver={root / 'server.json'}"]


def _run(*args) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, errors="replace", timeout=10)


def pids(name: str) -> list:
    result = _run("/usr/bin/pgrep", "-x", name)
    if result.returncode not in (0, 1):
        raise OSError("无法核对进程。")
    return [int(pid) for pid in result.stdout.split()]


def find_pid(root: Path) -> Optional[int]:
    """No reliance on a stale PID file, including during the pre-status startup window."""
    args = launch_args(root)
    found = []
    for pid in pids("RimWorld"):
        result = _run("/bin/ps", "-ww", "-p", str(pid), "-o", "command=")
        if result.returncode:
            if pid in pids("RimWorld"):
                raise OSError("无法读取游戏进程参数。")
            continue
        command = result.stdout.strip()
        if (args[-1] not in command and args[-2] + " -" not in command
                and not command.endswith(args[-2])):
            continue
        if command != " ".join(args):
            raise ValueError("发现引用相同实例但启动参数不同的进程，请先核对。")
        found.append(pid)
    if len(found) > 1:
        raise ValueError("有多个进程指向同一实例，请手动核对。")
    return found[0] if found else None


def listening(pid: int, port: int) -> bool:
    result = _run("/usr/sbin/lsof", "-nP", "-a", "-p", str(pid),
                  f"-iTCP:{port}", "-sTCP:LISTEN", "-t")
    return result.returncode == 0 and str(pid) in result.stdout.splitlines()


def timestamp(value: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError("状态缺少时间。")
    # The mod can emit seven fractional digits. Python 3.9 accepts three or six.
    normalized = re.sub(r"\.(\d+)", lambda m: "." + m[1][:6].ljust(6, "0"), value)
    try:
        parsed = datetime.fromisoformat(normalized.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError("状态中的时间格式无效。") from None
    if parsed.tzinfo is None:
        raise ValueError("状态时间缺少时区。")
    return parsed


def read_status(root: Path, pid: int) -> dict:
    try:
        state = read_object(root / "server-status.json")
    except (FileNotFoundError, ValueError):
        raise UpdatingStatus("状态尚未写完或文件不可读，请稍后核对。") from None
    if state.get("ProcessId") != pid or not state.get("Started"):
        raise ValueError("状态文件不属于当前进程。")
    age = (datetime.now(timezone.utc) - timestamp(state.get("Updated"))).total_seconds()
    if not -5 <= age <= 25:
        raise ValueError("状态时间异常或超过 25 秒未刷新，请检查加载进度和系统时钟。")
    return state


def active_state(root: Path) -> dict:
    pid = find_pid(root)
    if pid is None:
        raise ValueError("实例未运行。")
    state = read_status(root, pid)
    if state.get("Stage") not in ("gathering", "playing") or state.get("Step"):
        raise UpdatingStatus("实例正在加载、停服或尚未就绪。")
    if not isinstance(state.get("Players"), list):
        raise ValueError("无法确认在线人数。")
    port = state.get("Port")
    if type(port) is not int or not 1024 <= port <= 65535 or not listening(pid, port):
        raise ValueError("未确认该进程正在监听状态中报告的 TCP 端口。")
    return state
