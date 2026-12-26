"""Persistance de la configuration (~/.config/hdmicast/config.json)."""
from __future__ import annotations

import copy
import json
import os
from typing import Any

DEFAULTS: dict[str, Any] = {
    "demo": True,
    "device_key": "",
    "mode": {"fourcc": "MJPG", "width": 1920, "height": 1080, "fps_num": 30, "fps_den": 1},
    "framing": {},
    "audio_enabled": True,
    "audio_source": "",
    "audio_sink": "",
    "audio_monitor": True,
    "volume": 1.0,
    "audio_delay_ms": 0,
    "low_latency": True,
    "language": "auto",
    "auto_recovery": True,
    "monitor": "",
    "tab": 0,
    "guides": True,
    "window_width": 1320,
    "window_height": 840,
}


def config_dir() -> str:
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.join(base, "hdmicast")


def config_path() -> str:
    return os.path.join(config_dir(), "config.json")


def default_config() -> dict[str, Any]:
    return copy.deepcopy(DEFAULTS)


def _merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


def load_config(path: str | None = None) -> dict[str, Any]:
    target = path or config_path()
    try:
        with open(target, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, dict):
            return default_config()
        return _merge(DEFAULTS, data)
    except Exception:
        return default_config()


def save_config(cfg: dict[str, Any], path: str | None = None) -> bool:
    target = path or config_path()
    try:
        os.makedirs(os.path.dirname(target), exist_ok=True)
        tmp = target + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(cfg, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, target)
        return True
    except Exception:
        return False


__all__ = ["DEFAULTS", "config_dir", "config_path", "default_config", "load_config", "save_config"]
