"""Moteur de lecture GStreamer : pipeline vidéo + audio, statistiques et incident.

Le pipeline est volontairement simple et à faible latence :

    v4l2src → [jpegdec] → videoconvert → tee ─ queue fuyante(2) → gtk4paintablesink
                                               └ queue → valve(fermée) → videoconvert
                                                 → jpegenc ─┐
    pulsesrc → audioconvert → tee ─ level → [délai A/V] → volume → pulsesink
                                    └ queue → valve(fermée) → vorbisenc ─┴→ matroskamux
                                                                            → filesink

La branche d'enregistrement est construite en permanence mais sa valve est
fermée : ouvrir la valve lance l'enregistrement **sans interrompre la
diffusion** ; la fermer plus un EOS finalisent le fichier Matroska.

Le rendu vidéo est exposé sous forme de ``Gdk.Paintable`` (gtk4paintablesink) :
l'aperçu et l'écran de diffusion réutilisent le même flux décodé, et le cadrage
est appliqué au moment de l'affichage (aucun redémarrage du pipeline).
"""
from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass, field, replace
from typing import Callable, Optional

import gi

gi.require_version("Gst", "1.0")
from gi.repository import GLib, Gst  # noqa: E402

Gst.init(None)

DEMO_SOURCE = "__demo__"

REQUIRED_ELEMENTS = (
    "videotestsrc",
    "textoverlay",
    "jpegdec",
    "videoconvert",
    "queue",
    "gtk4paintablesink",
    "pulsesrc",
    "pulsesink",
    "audiotestsrc",
    "audioconvert",
    "audioresample",
    "volume",
    "level",
    "identity",
)


# Gain d'écoute maximal (1.0 = 100 %). Au-delà, l'audio entrant est amplifié
# numériquement : utile pour les dongles au niveau faible, au risque de saturer.
# 6.0 = +15,6 dB — le bouton « Optimiser le gain » reste sous le seuil de saturation.
MAX_VOLUME = 6.0

# Éléments nécessaires pour l'enregistrement (MKV : vidéo JPEG + audio Vorbis).
# Optionnels : l'application fonctionne sans, le bouton Enregistrer est alors masqué.
RECORD_ELEMENTS = (
    "tee",
    "valve",
    "jpegenc",
    "matroskamux",
    "vorbisenc",
    "filesink",
)


@dataclass
class StreamSpec:
    demo: bool = True
    device_path: Optional[str] = None
    fourcc: Optional[str] = None
    width: int = 1920
    height: int = 1080
    fps_num: int = 30
    fps_den: int = 1
    audio_source: Optional[str] = None  # None → pas d'audio ; DEMO_SOURCE → tonalité de test ; sinon nom PulseAudio
    audio_sink: Optional[str] = None
    audio_monitor: bool = True  # True = écoute (monitoring), False = muet
    volume: float = 1.0
    audio_delay_ms: int = 0
    low_latency: bool = True

    @property
    def fps(self) -> float:
        """Cadence en images/s (la fraction GStreamer framerate vaut fps_num/fps_den)."""
        return self.fps_num / self.fps_den if self.fps_den else 0.0

    @property
    def has_audio(self) -> bool:
        return self.audio_source is not None

    def sanitized(self) -> "StreamSpec":
        s = replace(self)
        s.width = max(64, int(s.width))
        s.height = max(64, int(s.height))
        if s.fps_num <= 0 or s.fps_den <= 0:
            s.fps_num, s.fps_den = 30, 1
        s.volume = max(0.0, min(MAX_VOLUME, float(s.volume)))
        s.audio_delay_ms = max(-2000, min(2000, int(s.audio_delay_ms)))
        return s


def _q(value: str) -> str:
    """Échappe une valeur pour la syntaxe gst-launch."""
    v = str(value)
    if re.fullmatch(r"[A-Za-z0-9_.:/+@\-]+", v):
        return v
    return "'" + v.replace("\\", "\\\\").replace("'", "\\'") + "'"


def video_caps(spec: StreamSpec) -> str:
    """Caps GStreamer imposées à v4l2src (ou à la mire de démonstration)."""
    w, h = int(spec.width), int(spec.height)
    fps = f"{int(spec.fps_num)}/{int(spec.fps_den)}"
    if spec.demo:
        return f"video/x-raw,width={w},height={h},framerate={fps}"
    info = fourcc_info_or_raise(spec.fourcc)
    if info.compressed:
        return f"image/jpeg,width={w},height={h},framerate={fps}"
    return f"video/x-raw,format={info.gst_format},width={w},height={h},framerate={fps}"


def fourcc_info_or_raise(fourcc: str | None):
    from .devices import fourcc_info

    if not fourcc:
        raise ValueError("aucun format vidéo sélectionné")
    info = fourcc_info(fourcc)
    if info is None:
        raise ValueError(f"format vidéo non pris en charge : {fourcc}")
    return info


def build_video_chain(spec: StreamSpec, record: bool = False) -> str:
    spec = spec.sanitized()
    w, h = spec.width, spec.height
    if spec.demo:
        fps = spec.fps
        fps_txt = f"{fps:.0f}" if abs(fps - round(fps)) < 0.01 else f"{fps:.2f}".replace(".", ",")
        from .i18n import tr
        label = tr("DÉMO Firestick · {}×{} @ {} i/s").format(w, h, fps_txt)
        chain = [
            "videotestsrc is-live=true pattern=smpte",
            video_caps(spec),
            f"textoverlay text={_q(label)} valignment=top halignment=left font-desc={_q('Sans Bold 22')} shaded-background=true",
            f"timeoverlay halignment=right valignment=bottom font-desc={_q('Sans Bold 26')} shaded-background=true",
            # Le format de sortie est négocié avec gtk4paintablesink : les versions
            # anciennes (0.13) n'acceptent pas NV12 en mémoire système, les récentes si.
            "videoconvert",
        ]
    else:
        if not spec.device_path:
            raise ValueError("aucun périphérique de capture sélectionné")
        info = fourcc_info_or_raise(spec.fourcc)
        chain = [
            f"v4l2src device={_q(spec.device_path)} do-timestamp=true",
            video_caps(spec),
        ]
        if info.compressed:
            chain.append("jpegdec")
        chain.append("videoconvert")

    if record:
        # tee : une branche temps réel (affichage), une branche enregistrement
        # (valve fermée). Le videoconvert de la branche enregistrement évite de
        # contraindre la négociation de gtk4paintablesink : le tee sort le format
        # du sink, l'enregistreur reconvertit vers l'espace couleur JPEG.
        # Syntaxe gst-launch : les branches d'un tee nommé suivent l'élément,
        # séparées par des espaces (pas par des « ! »).
        return " ".join(
            [
                " ! ".join(chain + ["tee name=rec_vtee"]),
                "rec_vtee. ! queue leaky=downstream max-size-buffers=2 max-size-bytes=0 max-size-time=0 "
                "! gtk4paintablesink name=video_sink sync=false max-lateness=-1 qos=false",
                "rec_vtee. ! queue name=rec_vqueue max-size-buffers=0 max-size-bytes=0 "
                "max-size-time=5000000000 leaky=downstream "
                "! valve name=rec_vvalve drop=true ! videoconvert name=rec_vconv "
                "! jpegenc name=rec_venc quality=90 ! rec_mux.",
            ]
        )
    chain.extend(
        [
            "queue leaky=downstream max-size-buffers=2 max-size-bytes=0 max-size-time=0",
            "gtk4paintablesink name=video_sink sync=false max-lateness=-1 qos=false",
        ]
    )
    return " ! ".join(chain)


def build_audio_chain(spec: StreamSpec, record: bool = False) -> str | None:
    if not spec.has_audio:
        return None
    spec = spec.sanitized()
    low = (
        " buffer-time=200000 latency-time=20000"
        if spec.low_latency
        else ""
    )
    if spec.audio_source == DEMO_SOURCE:
        chain = [
            "audiotestsrc is-live=true wave=sine freq=330 volume=0.06",
            "audio/x-raw,format=F32LE,rate=48000,channels=2",
        ]
    else:
        chain = [
            f"pulsesrc device={_q(spec.audio_source or '')}{low}",
            "audioconvert",
            "audio/x-raw,format=F32LE,rate=48000,channels=2",
            "audioresample",
        ]
    delay_ns = int(spec.audio_delay_ms) * 1_000_000
    mute = "false" if spec.audio_monitor else "true"
    vol = f"{float(spec.volume):.3f}"
    live = [
        "level name=audio_level post-messages=true interval=50000000",
        f"identity name=audio_delay silent=true ts-offset={delay_ns}",
        f"volume name=audio_volume volume={vol} mute={mute}",
        "queue leaky=downstream max-size-buffers=24 max-size-bytes=0 max-size-time=0",
    ]
    if spec.audio_sink:
        live.append(f"pulsesink name=audio_sink device={_q(spec.audio_sink)} sync=true{low}")
    else:
        live.append(f"pulsesink name=audio_sink sync=true{low}")
    if record:
        # tee avant level : l'enregistrement capte l'audio brut entrant, sans le
        # délai A/V ni le volume d'écoute (ceux-ci restent propres à la sortie).
        return " ".join(
            [
                " ! ".join(chain + ["tee name=rec_atee"]),
                "rec_atee. ! " + " ! ".join(live),
                "rec_atee. ! queue name=rec_aqueue max-size-buffers=0 max-size-bytes=0 "
                "max-size-time=5000000000 ! valve name=rec_avalve drop=true "
                "! vorbisenc name=rec_aenc ! rec_mux.",
            ]
        )
    return " ! ".join(chain + live)


def build_pipeline_description(spec: StreamSpec, record: bool = False) -> str:
    """Description gst-launch complète (chaîne vidéo + chaîne audio indépendante)."""
    spec = spec.sanitized()
    parts = [build_video_chain(spec, record=record)]
    audio = build_audio_chain(spec, record=record)
    if audio:
        parts.append(audio)
    if record:
        # async=false : le filesink ne doit pas bloquer le passage à PLAYING du
        # pipeline tant qu'aucun enregistrement n'a alimenté le muxer
        parts.append("matroskamux name=rec_mux ! filesink name=rec_filesink location=/dev/null sync=false async=false")
    return " ".join(parts)


def missing_elements() -> list[str]:
    return [name for name in REQUIRED_ELEMENTS if Gst.ElementFactory.find(name) is None]


def missing_record_elements() -> list[str]:
    """Éléments d'enregistrement absents (liste vide = enregistrement disponible)."""
    return [name for name in RECORD_ELEMENTS if Gst.ElementFactory.find(name) is None]


def default_record_path(directory: str | None = None) -> str:
    """Chemin d'un nouveau fichier d'enregistrement : dossier Vidéos, sinon ~/Videos, sinon ~."""
    base = directory
    if not base:
        try:
            base = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_VIDEOS) or ""
        except Exception:
            base = ""
    if not base or not os.path.isdir(base):
        base = os.path.join(os.path.expanduser("~"), "Videos")
        if not os.path.isdir(base):
            base = os.path.expanduser("~")
    return os.path.join(base, time.strftime("hdmi-cast-%Y%m%d-%H%M%S.mkv"))


def parse_video_caps(caps) -> dict:
    out = {"width": 0, "height": 0, "format": "", "fps": 0.0, "fps_text": ""}
    if caps is None or caps.is_empty():
        return out
    s = caps.get_structure(0)
    try:
        out["width"] = int(s.get_value("width")) if s.has_field("width") else 0
        out["height"] = int(s.get_value("height")) if s.has_field("height") else 0
        if s.has_field("format"):
            out["format"] = str(s.get_value("format"))
        # get_fraction renvoie (ok, num, den)
        if s.has_field("framerate"):
            ok, num, den = s.get_fraction("framerate")
            if ok and num and den:
                # contrairement à V4L2 (intervalle), GStreamer exprime framerate = num/den
                out["fps"] = num / den
                out["fps_text"] = f"{out['fps']:.2f}".rstrip("0").rstrip(".")
    except Exception:
        pass
    return out


class Engine:
    """Pilote le pipeline GStreamer courant et remonte états, stats et niveaux audio."""

    def __init__(
        self,
        on_state: Callable[[str], None] | None = None,
        on_stats: Callable[[dict], None] | None = None,
        on_level: Callable[[list, list], None] | None = None,
        on_error: Callable[[str, str], None] | None = None,
        on_paintable: Callable[[object], None] | None = None,
        on_record_done: Callable[[str], None] | None = None,
    ):
        self.on_state = on_state or (lambda s: None)
        self.on_stats = on_stats or (lambda d: None)
        self.on_level = on_level or (lambda r, p: None)
        self.on_error = on_error or (lambda scope, msg: None)
        self.on_paintable = on_paintable or (lambda p: None)
        self.on_record_done = on_record_done or (lambda path: None)

        self.pipeline = None
        self.sink = None
        self.paintable = None
        self.audio_level = None
        self.audio_volume = None
        self.audio_delay = None
        self.audio_sink = None
        self.rec_vvalve = None
        self.rec_avalve = None
        self.rec_filesink = None
        self.rec_reset: list = []
        self.recording = False
        self.record_path: Optional[str] = None
        self.record_started_at = 0.0

        self.spec: StreamSpec | None = None
        self.state = "idle"
        self.frames = 0
        self.fps = 0.0
        self.caps = {"width": 0, "height": 0, "format": "", "fps": 0.0, "fps_text": ""}
        self.last_frame_at = 0.0
        self.started_at = 0.0
        self.audio_present = False
        self.audio_error_shown = False

        self._bus = None
        self._tick_id = 0
        self._probe_id = 0
        self._last_frames = 0
        self._last_tick = 0.0
        self._stopping = False

    # ------------------------------------------------------------------ accesseurs
    @property
    def running(self) -> bool:
        return self.pipeline is not None

    @property
    def frame_age(self) -> float:
        """Secondes écoulées depuis la dernière image reçue (ou depuis le démarrage)."""
        ref = self.last_frame_at if self.last_frame_at else self.started_at
        return max(0.0, time.monotonic() - ref) if ref else 0.0

    # ------------------------------------------------------------------ cycle de vie
    def start(self, spec: StreamSpec) -> bool:
        self.stop()
        # gtk4paintablesink exige GTK initialisé (le moteur peut être piloté hors interface)
        try:
            import gi

            gi.require_version("Gtk", "4.0")
            from gi.repository import Gtk

            if not Gtk.is_initialized():
                Gtk.init()
        except Exception:
            pass
        spec = spec.sanitized()
        self.spec = spec
        # branche d'enregistrement construite d'emblée si les éléments existent :
        # inerte (valve fermée) jusqu'à start_recording(), elle ne coûte rien
        desc = build_pipeline_description(spec, record=self.can_record())
        try:
            pipeline = Gst.parse_launch(desc)
        except Exception as exc:
            self._emit_error("video", f"Pipeline invalide : {exc}")
            return False

        self.pipeline = pipeline
        self._stopping = False
        self.frames = 0
        self._last_frames = 0
        self.fps = 0.0
        self.caps = {"width": 0, "height": 0, "format": "", "fps": 0.0, "fps_text": ""}
        self.started_at = time.monotonic()
        self.last_frame_at = 0.0
        self._last_tick = self.started_at
        self.audio_error_shown = False

        self.sink = pipeline.get_by_name("video_sink")
        self.audio_level = pipeline.get_by_name("audio_level")
        self.audio_volume = pipeline.get_by_name("audio_volume")
        self.audio_delay = pipeline.get_by_name("audio_delay")
        self.audio_sink = pipeline.get_by_name("audio_sink")
        # branche d'enregistrement (présente seulement si le pipeline la contient)
        self.rec_vvalve = pipeline.get_by_name("rec_vvalve")
        self.rec_avalve = pipeline.get_by_name("rec_avalve")
        self.rec_filesink = pipeline.get_by_name("rec_filesink")
        self.rec_reset = [
            e for e in (
                pipeline.get_by_name("rec_vconv"), pipeline.get_by_name("rec_venc"),
                pipeline.get_by_name("rec_aenc"), pipeline.get_by_name("rec_mux"),
                pipeline.get_by_name("rec_filesink"),
            ) if e is not None
        ]
        self.recording = False
        self.record_path = None
        self.record_started_at = 0.0
        self.audio_present = self.audio_volume is not None
        self.paintable = self.sink.get_property("paintable") if self.sink is not None else None
        self.on_paintable(self.paintable)

        probe_pad = self.sink.get_static_pad("sink") if self.sink is not None else None
        if probe_pad is not None:
            self._probe_id = probe_pad.add_probe(Gst.PadProbeType.BUFFER, self._on_buffer_probe)

        self._bus = pipeline.get_bus()
        self._bus.add_signal_watch()
        self._bus.connect("message", self._on_bus_message)

        self._set_state("connecting")
        ret = pipeline.set_state(Gst.State.PLAYING)
        if ret == Gst.StateChangeReturn.FAILURE:
            self._emit_error("video", "Impossible de démarrer le pipeline GStreamer")
            self.stop()
            return False
        self._tick_id = GLib.timeout_add(250, self._tick)
        return True

    def stop(self) -> None:
        # finaliser l'enregistrement avant d'arrêter le pipeline : l'EOS doit être
        # traité pendant que le pipeline tourne pour que Matroska écrive son index
        self.stop_recording()
        self._stopping = True
        if self._tick_id:
            try:
                GLib.source_remove(self._tick_id)
            except Exception:
                pass
            self._tick_id = 0
        pipeline = self.pipeline
        if pipeline is not None:
            try:
                pad = self.sink.get_static_pad("sink") if self.sink is not None else None
                if pad is not None and self._probe_id:
                    pad.remove_probe(self._probe_id)
            except Exception:
                pass
            self._probe_id = 0
            if self._bus is not None:
                try:
                    self._bus.remove_signal_watch()
                except Exception:
                    pass
                self._bus = None
            try:
                pipeline.set_state(Gst.State.NULL)
                pipeline.get_state(0)
            except Exception:
                pass
        self.pipeline = None
        self.sink = None
        self.audio_level = None
        self.audio_volume = None
        self.audio_delay = None
        self.audio_sink = None
        self.rec_vvalve = None
        self.rec_avalve = None
        self.rec_filesink = None
        self.rec_reset = []
        self.recording = False
        self.record_path = None
        self.audio_present = False
        self.paintable = None
        self.started_at = 0.0
        self.last_frame_at = 0.0
        self.state = "idle"
        self._stopping = False
        self.on_paintable(None)

    # ------------------------------------------------------------------ enregistrement
    _REC_LINKS = (("rec_vtee", "rec_vqueue"), ("rec_atee", "rec_aqueue"))

    @staticmethod
    def can_record() -> bool:
        return not missing_record_elements()

    def _link_record_branches(self) -> None:
        """Relie chaque queue d'enregistrement à un pad frais du tee correspondant."""
        if self.pipeline is None:
            return
        for tee_name, queue_name in self._REC_LINKS:
            tee = self.pipeline.get_by_name(tee_name)
            queue = self.pipeline.get_by_name(queue_name)
            if tee is None or queue is None:
                continue
            qpad = queue.get_static_pad("sink")
            if qpad is None or qpad.get_peer() is not None:
                continue  # déjà relié (premier enregistrement après parse_launch)
            try:
                template = tee.get_pad_template("src_%u")
                pad = tee.request_pad(template, None, None)
                if pad is not None:
                    pad.link(qpad)
                    # re-soumettre les caps courants du tee au nouveau pad : les
                    # autres événements collants (stream-start, segment) sont
                    # renvoyés automatiquement à la liaison, mais pas les caps —
                    # sans eux, le muxer ignore la piste et refuse les tampons.
                    sinkpad = tee.get_static_pad("sink")
                    if sinkpad is not None:
                        caps = sinkpad.get_current_caps()
                        if caps is not None:
                            pad.push_event(Gst.Event.new_caps(caps))
                    # le tee est déjà en lecture : un pad fraîchement demandé doit
                    # être activé explicitement, sinon aucun tampon ne l'emprunte
                    pad.set_active(True)
            except Exception:
                pass

    def _unlink_record_branches(self) -> None:
        """Détache les branches du tee et libère leurs pads (renégociation propre)."""
        if self.pipeline is None:
            return
        for tee_name, queue_name in self._REC_LINKS:
            try:
                tee = self.pipeline.get_by_name(tee_name)
                queue = self.pipeline.get_by_name(queue_name)
                if tee is None or queue is None:
                    continue
                qpad = queue.get_static_pad("sink")
                peer = qpad.get_peer() if qpad is not None else None
                if peer is not None:
                    peer.unlink(qpad)
                    tee.release_request_pad(peer)
            except Exception:
                pass

    @property
    def record_elapsed(self) -> float:
        """Durée de l'enregistrement en cours (secondes)."""
        if not self.recording:
            return 0.0
        return time.monotonic() - self.record_started_at

    def start_recording(self, path: str) -> bool:
        """Ouvre la valve d'enregistrement : le fichier se remplit sans interrompre le flux."""
        if self.pipeline is None or self.recording:
            return False
        if self.rec_vvalve is None or self.rec_filesink is None:
            return False
        os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
        # relier la branche au tee (pad frais après un enregistrement précédent)
        self._link_record_branches()
        # recycler la branche (état EOS après un enregistrement précédent)
        for e in self.rec_reset:
            try:
                e.set_state(Gst.State.NULL)
            except Exception:
                pass
        try:
            self.rec_filesink.set_property("location", path)
        except Exception:
            return False
        for e in self.rec_reset:
            try:
                e.sync_state_with_parent()
            except Exception:
                pass
        try:
            self.rec_vvalve.set_property("drop", False)   # vidéo d'abord (index MKV)
            if self.rec_avalve is not None:
                self.rec_avalve.set_property("drop", False)
        except Exception:
            return False
        self.recording = True
        self.record_path = path
        self.record_started_at = time.monotonic()
        return True

    def stop_recording(self) -> Optional[str]:
        """Ferme la valve et propage un EOS pour finaliser le fichier Matroska."""
        if not self.recording:
            return None
        self.recording = False
        path = self.record_path
        self.record_path = None
        valves = [v for v in (self.rec_vvalve, self.rec_avalve) if v is not None]
        for v in valves:
            try:
                v.set_property("drop", True)
            except Exception:
                pass
        for v in valves:
            try:
                # EOS injecté côté aval de la valve : il traverse la branche et
                # déclenche l'écriture de la fin de fichier (cues, durée…)
                v.get_static_pad("src").push_event(Gst.Event.new_eos())
            except Exception:
                pass
        # recycler la branche pour le prochain enregistrement : mise à NULL puis
        # détachement du tee, et re-liaison immédiate d'un pad frais (branché
        # mais inerte : valves fermées). Le temps que les événements collants
        # (caps, segment) s'accumulent sur les pads, le prochain démarrage n'a
        # plus qu'à recycler les états et ouvrir les valves.
        for e in self.rec_reset:
            try:
                e.set_state(Gst.State.NULL)
            except Exception:
                pass
        self._unlink_record_branches()
        self._link_record_branches()
        if path:
            try:
                self.on_record_done(path)
            except Exception:
                pass
        return path

    # ------------------------------------------------------------------ réglages à chaud
    def set_volume(self, volume: float) -> None:
        if self.audio_volume is not None:
            try:
                self.audio_volume.set_property("volume", max(0.0, min(MAX_VOLUME, float(volume))))
            except Exception:
                pass

    def set_monitor(self, enabled: bool) -> None:
        if self.audio_volume is not None:
            try:
                self.audio_volume.set_property("mute", not bool(enabled))
            except Exception:
                pass

    def set_delay(self, delay_ms: int) -> None:
        if self.audio_delay is not None:
            try:
                self.audio_delay.set_property("ts-offset", int(delay_ms) * 1_000_000)
            except Exception:
                pass

    # ------------------------------------------------------------------ interne
    def _set_state(self, state: str) -> None:
        if state == self.state:
            return
        self.state = state
        try:
            self.on_state(state)
        except Exception:
            pass

    def _emit_error(self, scope: str, message: str) -> None:
        if self._stopping:
            return
        try:
            self.on_error(scope, message)
        except Exception:
            pass

    def _on_buffer_probe(self, pad, info) -> Gst.PadProbeReturn:
        self.frames += 1
        self.last_frame_at = time.monotonic()
        return Gst.PadProbeReturn.OK

    def _scope_for(self, element_name: str) -> str:
        n = (element_name or "").lower()
        if (
            n in ("audio_level", "audio_delay", "audio_volume", "audio_sink")
            or "pulse" in n
            or n.startswith("audio")
        ):
            return "audio"
        return "video"

    def _on_bus_message(self, bus, message) -> None:
        if self._stopping:
            return
        mtype = message.type
        if mtype == Gst.MessageType.ERROR:
            try:
                err, debug = message.parse_error()
                text = err.message if err else "Erreur inconnue"
            except Exception:
                text, debug = "Erreur inconnue", ""
            src = message.src
            name = src.get_name() if src is not None else ""
            scope = self._scope_for(name)
            if scope == "audio":
                self.audio_error_shown = True
            self._emit_error(scope, str(text))
        elif mtype == Gst.MessageType.EOS:
            self._emit_error("video", "Le flux vidéo s'est terminé (EOS)")
        elif mtype == Gst.MessageType.ELEMENT:
            try:
                s = message.get_structure()
                if s is not None and s.get_name() == "level":
                    rms = s.get_value("rms")
                    peak = s.get_value("peak")
                    if rms is not None and peak is not None:
                        self.on_level([float(x) for x in rms], [float(x) for x in peak])
            except Exception:
                pass
        elif mtype == Gst.MessageType.WARNING:
            pass

    def _tick(self):
        pipeline = self.pipeline
        if pipeline is None:
            self._tick_id = 0
            return False
        now = time.monotonic()

        # Cadence réelle
        dt = now - self._last_tick
        if dt >= 0.5:
            new_frames = self.frames - self._last_frames
            if new_frames > 0:
                inst = new_frames / dt
                self.fps = inst if self.fps <= 0 else (self.fps * 0.6 + inst * 0.4)
            else:
                self.fps *= 0.5
                if self.fps < 0.05:
                    self.fps = 0.0
            self._last_tick = now
            self._last_frames = self.frames

        # État réel du pipeline
        try:
            _ret, cur, _pending = pipeline.get_state(0)
        except Exception:
            cur = Gst.State.NULL
        if cur == Gst.State.PLAYING and self.state == "connecting":
            self._set_state("playing")

        # Caps vidéo effectives (résolution réellement décodée)
        try:
            pad = self.sink.get_static_pad("sink") if self.sink is not None else None
            caps = pad.get_current_caps() if pad is not None else None
            parsed = parse_video_caps(caps)
            if parsed.get("width") and parsed.get("height"):
                # le framerate des caps est la cible ; on garde la cadence mesurée à part
                self.caps = parsed
        except Exception:
            pass

        try:
            self.on_stats(
                {
                    "state": self.state,
                    "pipeline": cur.value_nick,
                    "frames": self.frames,
                    "fps": self.fps,
                    "width": self.caps.get("width", 0),
                    "height": self.caps.get("height", 0),
                    "format": self.caps.get("format", ""),
                    "caps_fps": self.caps.get("fps", 0.0),
                    "frame_age": self.frame_age,
                    "audio_present": self.audio_present,
                }
            )
        except Exception:
            pass
        return True


__all__ = [
    "DEMO_SOURCE",
    "Engine",
    "Gst",
    "REQUIRED_ELEMENTS",
    "StreamSpec",
    "build_audio_chain",
    "build_pipeline_description",
    "build_video_chain",
    "missing_elements",
    "MAX_VOLUME",
    "missing_record_elements",
    "default_record_path",
    "parse_video_caps",
    "video_caps",
]
