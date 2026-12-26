"""Diagnostic texte (--diagnose) et conseils dynamiques partagés avec l'interface."""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys

from .audio import default_sink, find_pactl, guess_capture_source, list_sinks, list_sources


def _gtk_versions() -> dict:
    out = {"gtk": "?", "gstreamer": "?"}
    try:
        import gi

        gi.require_version("Gtk", "4.0")
        gi.require_version("Gst", "1.0")
        from gi.repository import Gst, Gtk

        out["gtk"] = f"{Gtk.get_major_version()}.{Gtk.get_minor_version()}.{Gtk.get_micro_version()}"
        if not Gst.is_initialized():
            Gst.init(None)
        out["gstreamer"] = ".".join(str(x) for x in Gst.version())
    except Exception as exc:  # pragma: no cover - dépend de l'environnement
        out["error"] = str(exc)
    return out


def device_advice(device, mode: dict | None, demo: bool = False) -> list[tuple[str, str]]:
    """Conseils (niveau, texte) pour la source vidéo sélectionnée."""
    tips: list[tuple[str, str]] = []
    if demo:
        tips.append(("info", "Source de démonstration : mire SMPTE 1280×720 à 30 i/s + tonalité 330 Hz, sans matériel."))
        tips.append(("info", "Pour la clé Firestick : débranchez la démo, choisissez le dongle USB puis « Mode optimal »."))
        return tips
    if device is None:
        tips.append(("warn", "Aucun dongle de capture détecté. Branchez le dongle USB (HDMI → USB) puis actualisez."))
        tips.append(("info", "En attendant, activez « Source de démonstration » pour tester le cadrage et le son."))
        return tips

    fourcc = (mode or {}).get("fourcc") or ""
    w = int((mode or {}).get("width") or 0)
    h = int((mode or {}).get("height") or 0)
    fps_num = int((mode or {}).get("fps_num") or 1)
    fps_den = int((mode or {}).get("fps_den") or 1)
    fps = fps_den / fps_num if fps_num else 0.0
    compressed = fourcc.upper() in ("MJPG", "JPEG")
    speed = device.usb_speed_mbps

    if speed is None:
        tips.append(("info", "Débit USB inconnu (périphérique interne ou virtuel) : le mode retenu est celui annoncé par le pilote."))
    elif device.is_usb2:
        if compressed:
            tips.append(("good", f"Lien {device.speed_label} : MJPEG est le bon choix — le dongle compresse en matériel et GStreamer décode (jpegdec)."))
            if w >= 1920 and h >= 1080 and fps >= 29:
                tips.append(("good", "Full HD 1080p en MJPEG sur USB 2.0 : c'est le réglage recommandé pour un Firestick."))
        else:
            tips.append(("warn", f"Lien {device.speed_label} avec un format brut ({fourcc}) : au-delà de 720p le bus sature (images perdues, latence)."))
            tips.append(("info", "Cliquez sur « Mode optimal » : MJPEG 1080p sera proposé si le dongle l'annonce."))
    elif device.is_usb3:
        if not compressed:
            tips.append(("good", f"Lien {device.speed_label} : flux brut {fourcc} privilégié, aucun décodage → latence minimale."))
        else:
            tips.append(("info", f"Lien {device.speed_label} : MJPEG retenu (le dongle n'annonce pas de format brut à cette résolution/cadence)."))
            tips.append(("info", "Branchez le dongle sur un port USB 3 bleu et vérifiez qu'un câble USB 3 est utilisé pour débloquer le flux brut."))

    if w >= 3840:
        tips.append(("warn", "4K (2160p) : très exigeant. Sur USB 2.0 c'est impossible ; sur USB 3, surveillez les images perdues."))
    elif w >= 1920 and fps >= 50:
        tips.append(("good", "1080p60 : parfait pour une Firestick réglée en 1080p 60 Hz (Réglages → Affichage → Résolution)."))

    if speed is not None and device.is_usb2 and (w, h) == (1280, 720) and fps >= 29:
        tips.append(("info", "Le 1080p n'est pas annoncé par le dongle : 720p est le maximum de ce périphérique en MJPEG."))
    if speed is not None and device.is_usb2 and not compressed and w <= 1280:
        tips.append(("info", "Astuce : sur USB 2.0, préférez le port arrière (direct carte mère) et évitez les concentrateurs USB."))

    tips.append(("info", "Évitez les contenus protégés HDCP (Netflix, Prime Video…) : un dongle non HDCP affichera un écran noir."))
    return tips


def audio_advice(enabled: bool, demo: bool, source_name: str, source_desc: str,
                 sink_desc: str, monitor_on: bool, delay_ms: int) -> list[tuple[str, str]]:
    tips: list[tuple[str, str]] = []
    if not enabled:
        tips.append(("info", "Son désactivé : la vidéo est diffusée sans audio (aucun pipeline audio créé, latence minimale)."))
    elif demo:
        tips.append(("info", "Démo : tonalité 330 Hz à faible niveau, envoyée vers la sortie choisie."))
    elif not source_name:
        tips.append(("warn", "Aucune source audio sélectionnée : la vidéo sera muette. Choisissez la source USB du dongle si elle existe."))
    else:
        tips.append(("good", f"Source audio : {source_desc or source_name}."))
        if "usb" in (source_name + " " + source_desc).lower():
            tips.append(("good", "Source USB détectée : c'est l'audio HDMI embarqué dans le flux du dongle."))
    if enabled:
        if monitor_on:
            tips.append(("info", f"Écoute active (type OBS « Monitor and Output ») vers la sortie : {sink_desc or 'sortie par défaut'}."))
            tips.append(("info", "Décochez « Écouter sur la sortie » pour couper le son sans arrêter le pipeline (type OBS « Monitor Off »)."))
        else:
            tips.append(("info", "Mode muet (type OBS « Monitor Off ») : l'audio est analysé mais pas envoyé à la sortie."))
        if abs(delay_ms) > 0:
            sens = "retarde l'audio" if delay_ms > 0 else "avance l'audio"
            tips.append(("info", f"Délai A/V : {delay_ms:+d} ms ({sens}) via identity ts-offset."))
        else:
            tips.append(("info", "Délai A/V à 0 ms. Si le son est en avance/retard sur l'image, ajustez par pas de 10 ms."))
    return tips


def _level_icon(level: str) -> str:
    return {"good": "✔", "warn": "⚠", "bad": "✖", "info": "•"}.get(level, "•")


def text_report(extra: dict | None = None) -> str:
    """Rapport de diagnostic complet destiné à la console (--diagnose)."""
    from .config import config_path, load_config
    from .devices import choose_optimal_mode, scan_devices
    from .engine import REQUIRED_ELEMENTS, missing_elements

    lines: list[str] = []
    add = lines.append

    add("HDMI Cast — diagnostic")
    add("=" * 60)
    add(f"Python          : {sys.version.split()[0]} ({sys.executable})")
    add(f"Système         : {platform.platform()}")
    add(f"Session         : {os.environ.get('XDG_SESSION_TYPE', '?')} / {os.environ.get('XDG_CURRENT_DESKTOP', '?')}")
    add(f"Wayland/X11     : WAYLAND_DISPLAY={os.environ.get('WAYLAND_DISPLAY', '—')} DISPLAY={os.environ.get('DISPLAY', '—')}")
    vers = _gtk_versions()
    add(f"GTK             : {vers.get('gtk', '?')}")
    add(f"GStreamer       : {vers.get('gstreamer', '?')}")
    add(f"Configuration   : {config_path()}")

    add("")
    add("— GStreamer : éléments requis —")
    miss = missing_elements()
    if miss:
        add(f"  ✖ Manquants : {', '.join(miss)}")
    else:
        add(f"  ✔ Tous présents ({len(REQUIRED_ELEMENTS)} éléments) : {', '.join(REQUIRED_ELEMENTS)}")

    add("")
    from .engine import RECORD_ELEMENTS, missing_record_elements
    add("— Enregistrement (MKV vidéo JPEG + audio Vorbis) —")
    miss_rec = missing_record_elements()
    if miss_rec:
        add(f"  ✖ Indisponible — manquants : {', '.join(miss_rec)}")
        add("      installez gstreamer1-plugins-base et gstreamer1-plugins-good")
    else:
        add(f"  ✔ Disponible ({len(RECORD_ELEMENTS)} éléments) : {', '.join(RECORD_ELEMENTS)}")

    add("")
    add("— Périphériques de capture V4L2 (/dev/video*) —")
    devices = scan_devices()
    if not devices:
        add("  • Aucun périphérique de capture détecté (normal si le dongle n'est pas branché).")
    for d in devices:
        add(f"  • {d.path} : {d.display_name}")
        add(f"      pilote={d.driver or '?'} carte={d.card or '?'} bus={d.bus_info or '?'}")
        add(f"      USB={d.usb_label} {d.speed_label} clé={d.key}")
        for f in d.supported_formats():
            add(f"      format {f.fourcc} ({f.label}) : {len(f.sizes)} résolutions — {f.summary()}")
        if not d.formats:
            add("      aucun format lisible" + (f" ({d.error})" if d.error else ""))
        best = choose_optimal_mode(d)
        add(f"      mode optimal : {best.label if best else '—'}" + (f" [{best.reason}]" if best else ""))

    add("")
    add("— Audio (PulseAudio / PipeWire via pactl) —")
    pactl = find_pactl()
    add(f"  pactl : {pactl or 'ABSENT'}")
    sources = list_sources(include_monitors=False)
    sinks = list_sinks()
    if not sources:
        add("  • Aucune source audio.")
    for s in sources:
        add(f"  source : {s.name} — {s.description}" + (" [USB]" if (s.bus or '').lower() == 'usb' else ""))
    if not sinks:
        add("  • Aucune sortie audio.")
    for s in sinks:
        add(f"  sortie : {s.name} — {s.description}")
    if devices:
        guess = guess_capture_source(devices[0], sources)
        add(f"  source devinée pour le dongle : {guess.name if guess else '—'}")
    dflt = default_sink(sinks)
    add(f"  sortie par défaut : {dflt.name if dflt else '—'}")

    add("")
    add("— Utilitaires —")
    for tool in ("gst-inspect-1.0", "gst-launch-1.0", "ffmpeg", "v4l2-ctl", "wpctl", "pactl"):
        add(f"  {tool:18s} : {shutil.which(tool) or 'absent'}")

    cfg = load_config()
    add("")
    add("— Configuration actuelle —")
    add(f"  démo={cfg.get('demo')} appareil={cfg.get('device_key') or '—'}")
    add(f"  mode={cfg.get('mode')}")
    add(f"  audio: activé={cfg.get('audio_enabled', True)} source={cfg.get('audio_source') or '—'} sortie={cfg.get('audio_sink') or '—'} écoute={cfg.get('audio_monitor')} volume={cfg.get('volume')} délai={cfg.get('audio_delay_ms')} ms")

    if extra:
        add("")
        add("— Complément —")
        for key, value in extra.items():
            add(f"  {key} : {value}")
    return "\n".join(lines)


__all__ = ["audio_advice", "device_advice", "text_report"]
