"""Build a fresh configuration. Never store real instance settings in the checkout."""

import json
from pathlib import Path
import secrets

TEMPLATE = Path(__file__).with_name("server.example.json")
MODES = ("Separate", "Shared", "World")


def read_object(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (ValueError, UnicodeError):
        raise ValueError(f"{path.name} 不是有效的 JSON。") from None
    if not isinstance(data, dict):
        raise ValueError(f"{path.name} 需要 JSON 对象。")
    return data


def validate(config: dict) -> None:
    settings = config.get("Settings")
    if not isinstance(settings, dict):
        raise ValueError("缺少 Settings。")
    name = settings.get("ServerName")
    if not isinstance(name, str) or not name.strip() or not name.isprintable():
        raise ValueError("ServerName 需要非空的可显示名称。")
    if settings.get("Colonies") not in MODES:
        raise ValueError("Colonies 仅支持 Separate、Shared 或 World。")
    for source, key, low, high in (
        (settings, "Port", 1024, 65535),
        (settings, "MaxPlayers", 2, 16),
        (config, "MinPlayers", 1, settings.get("MaxPlayers")),
        (config, "AutosaveMinutes", 0, 1440),
        (config, "KeepAutosaves", 1, 100),
        (config, "KeepSaves", 1, 1000),
    ):
        value = source.get(key)
        if type(value) is not int or not low <= value <= high:
            raise ValueError(f"{key} 需要 {low} 到 {high} 之间的整数。")
    password = config.get("Password")
    if (not isinstance(password, str) or not password.strip() or not password.isprintable()
            or len(password.encode("utf-16-le")) > 512):
        raise ValueError("须设置非空、可显示且不超过 256 个 UTF-16 单元的密码。")
    if (settings.get("Visibility") != "Private" or config.get("OpenRouterPort") is not False
            or config.get("SteamRelay") is not False):
        raise ValueError("请使用 Private 并关闭 OpenRouterPort 和 SteamRelay。")
    load = config.get("Load")
    if (not isinstance(load, str) or not load.strip() or not load.isprintable()
            or "/" in load or "\\" in load or load in (".", "..") or load.lower().endswith(".rws")):
        raise ValueError("Load 请填 latest 或不含目录和 .rws 后缀的存档名。")


def new_config(**settings) -> dict:
    config = read_object(TEMPLATE)
    config["Settings"].update({k: v for k, v in settings.items() if v is not None})
    config["Password"] = secrets.token_urlsafe(18)
    validate(config)
    return config
