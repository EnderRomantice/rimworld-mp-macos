"""Run with python3 -m rwserver from the repository root."""

import argparse
import math
import os
from pathlib import Path
import subprocess
import sys

from . import lifecycle, process, saves
from .config import MODES, new_config, read_object, validate
from .install import install

SUPPORT = Path.home() / "Library/Application Support"
DEFAULT_ROOT = SUPPORT / "RimWorldMP-Dedicated"


def parser() -> argparse.ArgumentParser:
    cli = argparse.ArgumentParser(prog="python3 -m rwserver", description="RimWorld Multiplayer · macOS 专服管理")
    cli.add_argument("--root", type=Path, default=os.environ.get("RW_SERVER_ROOT") or DEFAULT_ROOT,
                     help="实例目录，默认位于当前账户的 Application Support")
    commands = cli.add_subparsers(dest="action", required=True)
    init = commands.add_parser("init", help="从本机 Steam 安装生成独立实例")
    init.add_argument("--steamapps", type=Path, default=SUPPORT / "Steam/steamapps")
    init.add_argument("--port", type=int, help="TCP 端口，默认 29544")
    init.add_argument("--max-players", type=int, help="人数上限，默认 8")
    init.add_argument("--from-backup", type=Path, help="从已校验的 .rws 备份恢复到全新实例")
    init.add_argument("--name", help="服务器显示名")
    init.add_argument("--colonies", choices=MODES, help="殖民地模式，默认 Separate")
    commands.add_parser("start", help="启动并等待就绪")
    commands.add_parser("status", help="核对进程、状态和监听端口")
    commands.add_parser("ping", help="查看匿名游戏内延迟样本")
    commands.add_parser("join", help="仅在私密交互终端显示加入信息")
    commands.add_parser("save", help="请求并验证新存档")
    commands.add_parser("backup", help="保存并创建独立的可校验副本")
    verify = commands.add_parser("verify", help="离线核验备份和 SHA-256 文件")
    verify.add_argument("path", type=Path, help="备份的 .rws 文件")
    stop = commands.add_parser("stop", help="通过 Mod 正常停服，默认拒绝中断在线玩家")
    stop.add_argument("--allow-players", action="store_true", help="即便有在线玩家也请求保存并停服")
    return cli


def summary(state: dict) -> None:
    last = state.get("LastSaveTime")
    when = process.timestamp(last).astimezone().isoformat(timespec="seconds") if last else "暂无"
    stage = "保存中" if state.get("SavingSince") else state["Stage"]
    print(f"{stage}  ·  PID {state['ProcessId']}  ·  TCP {state['Port']}  ·  "
          f"在线 {len(state['Players'])} 人  ·  最近保存 {when}")


def latency(state: dict) -> None:
    rows = state.get("PlayerRows") or []
    if not rows:
        print("暂无延迟样本。" if state["Players"] else "当前无人在线。")
    for i, row in enumerate(rows, 1):
        ms = row.get("Ping") if isinstance(row, dict) else None
        available = type(ms) in (float, int) and math.isfinite(ms) and ms >= 0
        print(f"玩家 {i}  ·  " + (f"{ms} ms" if available else "等待采样"))


def join(root: Path, state: dict) -> None:
    if not sys.stdout.isatty() or not sys.stdin.isatty():
        raise ValueError("加入信息只能在私密交互终端查看，SSH 请使用 -t。")
    config = read_object(root / "server.json")
    validate(config)
    code = state.get("JoinCode")
    if isinstance(code, str) and code.isprintable() and code.strip():
        print("加入码", code)
    else:
        print("暂无加入码，请使用游戏内的地址连接。")
    print("配置中的密码", config["Password"])


def run(args: argparse.Namespace) -> None:
    action = args.action
    if action == "verify":
        print("备份校验通过  SHA-256", saves.verify(args.path.expanduser()))
        return
    if sys.platform != "darwin":
        raise ValueError("请在 macOS 服务器上运行。")
    raw = args.root.expanduser()
    if raw.is_symlink():
        raise ValueError("实例目录不能是符号链接。")
    root = raw.resolve()
    if not str(root).isprintable():
        raise ValueError("请使用不含控制字符的实例路径。")
    if action == "init":
        checkout = Path(__file__).resolve().parents[1]
        if root == checkout or checkout in root.parents:
            raise ValueError("实例必须放在代码仓库之外。")
        config = new_config(Port=args.port, MaxPlayers=args.max_players, ServerName=args.name,
                            Colonies=args.colonies)
        backup = args.from_backup.expanduser() if args.from_backup else None
        install(root, args.steamapps.expanduser(), config, backup)
        print("已初始化独立实例，尚未启动。配置位于", root / "server.json")
        if backup:
            print("Load 已指定 restore。验证世界、生成新存档并正常停服后，须将 Load 改回 latest。")
        return
    lifecycle.check_instance(root)
    if action in ("status", "ping", "join"):
        state = process.active_state(root)
        if action == "join":
            join(root, state)
        elif action == "ping":
            latency(state)
        else:
            summary(state)
        return
    with lifecycle.control_lock(root):
        if action == "start":
            summary(lifecycle.start(root))
        elif action == "stop":
            lifecycle.stop(root, args.allow_players)
            print("进程已退出，已核对 Mod 的停服回执。")
        elif action in ("save", "backup"):
            path = saves.snapshot(root, lambda: process.active_state(root), keep=action == "backup")
            print("备份已校验" if action == "backup" else "新存档已校验", path)


def main() -> int:
    args = parser().parse_args()
    os.umask(0o077)
    try:
        run(args)
    except (ValueError, OSError, subprocess.TimeoutExpired) as error:
        print(f"操作未完成。{error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("已停止等待，已提交的命令可能仍会执行。请先检查 status。", file=sys.stderr)
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
