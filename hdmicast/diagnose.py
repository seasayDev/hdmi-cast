"""Diagnostic texte (--diagnose) et conseils dynamiques partagés avec l'interface."""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys

from .audio import default_sink, find_pactl, guess_capture_source, list_sinks, list_sources
from .i18n import tr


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
        tips.append(("info", tr("Source de démonstration : mire SMPTE 1280×720 à 30 i/s + tonalité 330 Hz, sans matériel.")))
        tips.append(("info", tr("Pour la clé Firestick : débranchez la démo, choisissez le dongle USB puis « Mode optimal ».")))
        return tips
    if device is None:
        tips.append(("warn", tr("Aucun dongle de capture détecté. Branchez le dongle USB (HDMI → USB) puis actualisez.")))
        tips.append(("info", tr("En attendant, activez « Source de démonstration » pour tester le cadrage et le son.")))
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
        tips.append(("info", tr("Débit USB inconnu (périphérique interne ou virtuel) : le mode retenu est celui annoncé par le pilote.")))
    elif device.is_usb2:
        if compressed:
            tips.append(("good", tr("Lien {} : MJPEG est le bon choix — le dongle compresse en matériel et GStreamer décode (jpegdec).").format(device.speed_label)))
            if w >= 1920 and h >= 1080 and fps >= 29:
                tips.append(("good", tr("Full HD 1080p en MJPEG sur USB 2.0 : c'est le réglage recommandé pour un Firestick.")))
        else:
            tips.append(("warn", tr("Lien {} avec un format brut ({}) : au-delà de 720p le bus sature (images perdues, latence).").format(device.speed_label, fourcc)))
            tips.append(("info", tr("Cliquez sur « Mode optimal » : MJPEG 1080p sera proposé si le dongle l'annonce.")))
    elif device.is_usb3:
        if not compressed:
            tips.append(("good", tr("Lien {} : flux brut {} privilégié, aucun décodage → latence minimale.").format(device.speed_label, fourcc)))
        else:
            tips.append(("info", tr("Lien {} : MJPEG retenu (le dongle n'annonce pas de format brut à cette résolution/cadence).").format(device.speed_label)))
            tips.append(("info", tr("Branchez le dongle sur un port USB 3 bleu et vérifiez qu'un câble USB 3 est utilisé pour débloquer le flux brut.")))

    if w >= 3840:
        tips.append(("warn", tr("4K (2160p) : très exigeant. Sur USB 2.0 c'est impossible ; sur USB 3, surveillez les images perdues.")))
    elif w >= 1920 and fps >= 50:
        tips.append(("good", tr("1080p60 : parfait pour une Firestick réglée en 1080p 60 Hz (Réglages → Affichage → Résolution).")))

    if speed is not None and device.is_usb2 and (w, h) == (1280, 720) and fps >= 29:
        tips.append(("info", tr("Le 1080p n'est pas annoncé par le dongle : 720p est le maximum de ce périphérique en MJPEG.")))
    if speed is not None and device.is_usb2 and not compressed and w <= 1280:
        tips.append(("info", tr("Astuce : sur USB 2.0, préférez le port arrière (direct carte mère) et évitez les concentrateurs USB.")))

    tips.append(("info", tr("Évitez les contenus protégés HDCP (Netflix, Prime Video…) : un dongle non HDCP affichera un écran noir.")))
    return tips


def audio_advice(enabled: bool, demo: bool, source_name: str, source_desc: str,
                 sink_desc: str, monitor_on: bool, delay_ms: int) -> list[tuple[str, str]]:
    tips: list[tuple[str, str]] = []
    if not enabled:
        tips.append(("info", tr("Son désactivé : la vidéo est diffusée sans audio (aucun pipeline audio créé, latence minimale).")))
    elif demo:
        tips.append(("info", tr("Démo : tonalité 330 Hz à faible niveau, envoyée vers la sortie choisie.")))
    elif not source_name:
        tips.append(("warn", tr("Aucune source audio sélectionnée : la vidéo sera muette. Choisissez la source USB du dongle si elle existe.")))
    else:
        tips.append(("good", tr("Source audio : {}.").format(source_desc or source_name)))
        if "usb" in (source_name + " " + source_desc).lower():
            tips.append(("good", tr("Source USB détectée : c'est l'audio HDMI embarqué dans le flux du dongle.")))
        tips.append(("info", tr("L'indicateur « micro » de GNOME s'allume pendant la lecture : c'est la captation "
                                "de l'audio HDMI du dongle (entrée USB), nécessaire pour l'entendre — pas le micro du portable.")))
    if enabled:
        if monitor_on:
            tips.append(("info", tr("Écoute active (type OBS « Monitor and Output ») vers la sortie : {}.").format(sink_desc or tr("sortie par défaut"))))
            tips.append(("info", tr("Décochez « Écouter sur la sortie » pour couper le son sans arrêter le pipeline (type OBS « Monitor Off »).")))
        else:
            tips.append(("info", tr("Mode muet (type OBS « Monitor Off ») : l'audio est analysé mais pas envoyé à la sortie.")))
        if abs(delay_ms) > 0:
            sens = tr("retarde l'audio") if delay_ms > 0 else tr("avance l'audio")
            tips.append(("info", tr("Délai A/V : {:+d} ms ({}) via identity ts-offset.").format(delay_ms, sens)))
        else:
            tips.append(("info", tr("Délai A/V à 0 ms. Si le son est en avance/retard sur l'image, ajustez par pas de 10 ms.")))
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

    add(tr("HDMI Cast — diagnostic"))
    add("=" * 60)
    add(tr("Python          : {} ({})").format(sys.version.split()[0], sys.executable))
    add(tr("Système         : {}").format(platform.platform()))
    add(tr("Session         : {} / {}").format(os.environ.get('XDG_SESSION_TYPE', '?'), os.environ.get('XDG_CURRENT_DESKTOP', '?')))
    add(tr("Wayland/X11     : WAYLAND_DISPLAY={} DISPLAY={}").format(os.environ.get('WAYLAND_DISPLAY', '—'), os.environ.get('DISPLAY', '—')))
    vers = _gtk_versions()
    add(tr("GTK             : {}").format(vers.get('gtk', '?')))
    add(tr("GStreamer       : {}").format(vers.get('gstreamer', '?')))
    add(tr("Configuration   : {}").format(config_path()))

    add("")
    add(tr("— GStreamer : éléments requis —"))
    miss = missing_elements()
    if miss:
        add(tr("  ✖ Manquants : {}").format(', '.join(miss)))
    else:
        add(tr("  ✔ Tous présents ({} éléments) : {}").format(len(REQUIRED_ELEMENTS), ', '.join(REQUIRED_ELEMENTS)))

    add("")
    from .engine import RECORD_ELEMENTS, missing_record_elements
    add(tr("— Enregistrement (MKV vidéo JPEG + audio Vorbis) —"))
    miss_rec = missing_record_elements()
    if miss_rec:
        add(tr("  ✖ Indisponible — manquants : {}").format(', '.join(miss_rec)))
        add(tr("      installez gstreamer1-plugins-base et gstreamer1-plugins-good"))
    else:
        add(tr("  ✔ Disponible ({} éléments) : {}").format(len(RECORD_ELEMENTS), ', '.join(RECORD_ELEMENTS)))

    add("")
    add(tr("— Périphériques de capture V4L2 (/dev/video*) —"))
    devices = scan_devices()
    if not devices:
        add(tr("  • Aucun périphérique de capture détecté (normal si le dongle n'est pas branché)."))
    for d in devices:
        add(tr("  • {} : {}").format(d.path, d.display_name))
        add(tr("      pilote={} carte={} bus={}").format(d.driver or '?', d.card or '?', d.bus_info or '?'))
        add(tr("      USB={} {} clé={}").format(d.usb_label, d.speed_label, d.key))
        for f in d.supported_formats():
            add(tr("      format {} ({}) : {} résolutions — {}").format(f.fourcc, f.label, len(f.sizes), f.summary()))
        if not d.formats:
            add(tr("      aucun format lisible") + (f" ({d.error})" if d.error else ""))
        best = choose_optimal_mode(d)
        add(tr("      mode optimal : {}").format(best.label if best else '—') + (f" [{best.reason}]" if best else ""))

    add("")
    add(tr("— Audio (PulseAudio / PipeWire via pactl) —"))
    pactl = find_pactl()
    add(tr("  pactl : {}").format(pactl or tr("ABSENT")))
    sources = list_sources(include_monitors=False)
    sinks = list_sinks()
    if not sources:
        add(tr("  • Aucune source audio."))
    for s in sources:
        add(tr("  source : {} — {}").format(s.name, s.description) + (" [USB]" if (s.bus or '').lower() == 'usb' else ""))
    if not sinks:
        add(tr("  • Aucune sortie audio."))
    for s in sinks:
        add(tr("  sortie : {} — {}").format(s.name, s.description))
    if devices:
        guess = guess_capture_source(devices[0], sources)
        add(tr("  source devinée pour le dongle : {}").format(guess.name if guess else '—'))
    dflt = default_sink(sinks)
    add(tr("  sortie par défaut : {}").format(dflt.name if dflt else '—'))

    add("")
    add(tr("— Utilitaires —"))
    for tool in ("gst-inspect-1.0", "gst-launch-1.0", "ffmpeg", "v4l2-ctl", "wpctl", "pactl"):
        add(tr("  {:18s} : {}").format(tool, shutil.which(tool) or tr("absent")))

    cfg = load_config()
    add("")
    add(tr("— Configuration actuelle —"))
    add(tr("  démo={} appareil={}").format(cfg.get('demo'), cfg.get('device_key') or '—'))
    add(tr("  mode={}").format(cfg.get('mode')))
    add(tr("  audio: activé={} source={} sortie={} écoute={} volume={} délai={} ms").format(
        cfg.get('audio_enabled', True), cfg.get('audio_source') or '—', cfg.get('audio_sink') or '—',
        cfg.get('audio_monitor'), cfg.get('volume'), cfg.get('audio_delay_ms')))

    if extra:
        add("")
        add(tr("— Complément —"))
        for key, value in extra.items():
            add(f"  {key} : {value}")
    return "\n".join(lines)


__all__ = ["audio_advice", "device_advice", "text_report"]
