"""Énumération des sources et sorties audio via PipeWire / PulseAudio (pactl)."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class AudioEndpoint:
    name: str
    description: str
    kind: str  # "source" ou "sink"
    is_monitor: bool = False
    bus: str | None = None
    driver: str | None = None
    state: str = ""
    form_factor: str = ""

    @property
    def icon(self) -> str:
        d = (self.description + " " + self.name).lower()
        if self.is_monitor:
            return "audio-card-symbolic"
        if "usb" in d or (self.bus or "").lower() == "usb":
            return "audio-headset-symbolic"
        if "hdmi" in d:
            return "video-display-symbolic"
        if "blue" in d:
            return "audio-headphones-symbolic"
        return "audio-speakers-symbolic" if self.kind == "sink" else "audio-input-microphone-symbolic"

    @property
    def short_name(self) -> str:
        return self.name.split(".")[-1][:28]

    def label(self) -> str:
        desc = self.description or self.name
        if self.is_monitor:
            return f"{desc} (moniteur)"
        return desc

    def to_dict(self) -> dict:
        return {"name": self.name, "description": self.description, "kind": self.kind,
                "monitor": self.is_monitor, "bus": self.bus}


def find_pactl() -> str | None:
    env = os.environ.get("HDMIC_PACTL")
    for candidate in (env, "/usr/bin/pactl", shutil.which("pactl"), "/home/linuxbrew/.linuxbrew/bin/pactl"):
        if candidate and os.path.exists(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


def _run_pactl(args: list[str]) -> list[dict] | None:
    pactl = find_pactl()
    if not pactl:
        return None
    try:
        proc = subprocess.run([pactl, "-f", "json"] + args, capture_output=True, text=True, timeout=3.0)
    except Exception:
        return None
    if proc.returncode != 0:
        return None
    try:
        data = json.loads(proc.stdout or "[]")
        return data if isinstance(data, list) else None
    except Exception:
        return None


def parse_sources(data: list[dict]) -> list[AudioEndpoint]:
    out: list[AudioEndpoint] = []
    for item in data or []:
        try:
            props = item.get("properties") or {}
            name = str(item.get("name", ""))
            desc = str(item.get("description", "")) or name
            is_monitor = (
                bool(props.get("device.class") == "monitor")
                or name.endswith(".monitor")
                or desc.lower().startswith("monitor of")
            )
            bus = props.get("device.bus")
            out.append(
                AudioEndpoint(
                    name=name,
                    description=desc,
                    kind="source",
                    is_monitor=is_monitor,
                    bus=str(bus) if bus else None,
                    driver=str(item.get("driver", "")) or None,
                    state=str(item.get("state", "")),
                    form_factor=str(props.get("device.form_factor", "")),
                )
            )
        except Exception:
            continue
    return out


def parse_sinks(data: list[dict]) -> list[AudioEndpoint]:
    out: list[AudioEndpoint] = []
    for item in data or []:
        try:
            props = item.get("properties") or {}
            name = str(item.get("name", ""))
            desc = str(item.get("description", "")) or name
            bus = props.get("device.bus")
            out.append(
                AudioEndpoint(
                    name=name,
                    description=desc,
                    kind="sink",
                    is_monitor=False,
                    bus=str(bus) if bus else None,
                    driver=str(item.get("driver", "")) or None,
                    state=str(item.get("state", "")),
                    form_factor=str(props.get("device.form_factor", "")),
                )
            )
        except Exception:
            continue
    return out


def list_sources(include_monitors: bool = False) -> list[AudioEndpoint]:
    eps = parse_sources(_run_pactl(["list", "sources"]) or [])
    if not include_monitors:
        eps = [e for e in eps if not e.is_monitor]
    return eps


def list_sinks() -> list[AudioEndpoint]:
    return parse_sinks(_run_pactl(["list", "sinks"]) or [])


def guess_capture_source(device, sources: list[AudioEndpoint]) -> AudioEndpoint | None:
    """Devine la source audio du dongle de capture (audio embarqué dans le HDMI)."""
    candidates = [s for s in sources if not s.is_monitor]
    if not candidates:
        return None
    scored: list[tuple[int, AudioEndpoint]] = []
    dev_name = (getattr(device, "name", "") or "").lower()
    for s in candidates:
        hay = f"{s.description} {s.name}".lower()
        score = 0
        if (s.bus or "").lower() == "usb":
            score += 40
        if "usb" in hay:
            score += 25
        for word in ("capture", "video", "hdmi", "game", "av", "grabber", "dongle"):
            if word in hay:
                score += 8
        if "monitor of" in hay:
            score -= 100
        if s.form_factor in ("microphone", "headset", "webcam"):
            score += 2
        # mots du nom du dongle (souvent « USB Video », « UVC Camera »…)
        for token in ("uvc", "capture", "hdmi"):
            if token in dev_name and token in hay:
                score += 6
        if score >= 25:
            scored.append((score, s))
    if not scored:
        return None
    scored.sort(key=lambda t: -t[0])
    return scored[0][1]


def default_sink(sinks: list[AudioEndpoint]) -> AudioEndpoint | None:
    if not sinks:
        return None
    for s in sinks:
        if s.state.upper() == "RUNNING":
            return s
    return sinks[0]


__all__ = [
    "AudioEndpoint",
    "default_sink",
    "find_pactl",
    "guess_capture_source",
    "list_sinks",
    "list_sources",
    "parse_sinks",
    "parse_sources",
]
