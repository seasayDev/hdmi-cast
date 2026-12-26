"""Fenêtre principale de HDMI Cast : aperçu, cadrage, source, audio, diagnostic."""
from __future__ import annotations

import math
import os
import sys
import time
from typing import Optional

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gsk", "4.0")
gi.require_version("Graphene", "1.0")
gi.require_version("Pango", "1.0")

from gi.repository import Gdk, GLib, Gio, Graphene, Gsk, Gtk, Pango  # noqa: E402

from . import APP_NAME, __version__  # noqa: E402
from .audio import AudioEndpoint, default_sink, guess_capture_source, list_sinks, list_sources  # noqa: E402
from .config import load_config, save_config  # noqa: E402
from .devices import (  # noqa: E402
    VideoDevice, choose_optimal_mode, find_matching_device, quick_signature, scan_devices,
    usb_speed_label,
)
from .diagnose import audio_advice, device_advice  # noqa: E402
from .engine import (  # noqa: E402
    DEMO_SOURCE,
    MAX_VOLUME,
    Engine,
    StreamSpec,
    default_record_path,
    missing_elements,
    missing_record_elements,
)
from .inhibit import IdleInhibitor  # noqa: E402
from .i18n import resolve_language, set_language, tr, translate_tree  # noqa: E402
from .framing import (  # noqa: E402
    ASPECT_PRESETS, FIT_LABELS, FIT_MODES, MAX_OFFSET, MAX_ZOOM, MIN_CROP_PX, MIN_ZOOM,
    ROTATIONS, Framing, FramingState,
)
from .projector import ProjectorWindow  # noqa: E402
from .ui_widgets import LevelMeter  # noqa: E402
from .video_widget import FramedVideo  # noqa: E402

DEMO_SIZE = (1280, 720)
DEMO_FPS = (30, 1)
TAB_NAMES = ("source", "cadrage", "audio", "diagnostic")
TAB_TITLES = ("Source", "Cadrage", "Audio", "Diagnostic")
PILL_CLASSES = ("pill-ok", "pill-warn", "pill-err", "pill-off", "pill-rec")

AUDIO_BADGE = {"good": "✔", "warn": "⚠", "bad": "✖", "info": "ℹ"}


# --------------------------------------------------------------------------- helpers GTK
def _label(text: str = "", *classes: str, xalign: float = 0.0, wrap: bool = False,
           ellipsize: bool = False, selectable: bool = False) -> Gtk.Label:
    lbl = Gtk.Label.new(text)
    lbl.set_xalign(xalign)
    lbl.set_halign(Gtk.Align.FILL)
    if wrap:
        lbl.set_wrap(True)
        lbl.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        lbl.set_max_width_chars(40)
    if ellipsize:
        lbl.set_ellipsize(Pango.EllipsizeMode.END)
    if selectable:
        lbl.set_selectable(True)
    for c in classes:
        lbl.add_css_class(c)
    return lbl


def _box(orientation=Gtk.Orientation.VERTICAL, spacing: int = 6, *classes: str,
         hexpand: bool = False, vexpand: bool = False) -> Gtk.Box:
    b = Gtk.Box(orientation=orientation, spacing=spacing)
    for c in classes:
        b.add_css_class(c)
    if hexpand:
        b.set_hexpand(True)
    if vexpand:
        b.set_vexpand(True)
    return b


def _row(*children, spacing: int = 6, hexpand: bool = False) -> Gtk.Box:
    b = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=spacing)
    for c in children:
        if c is not None:
            b.append(c)
    if hexpand:
        b.set_hexpand(True)
    return b


def _page() -> Gtk.Box:
    b = _box(spacing=6, hexpand=True)
    b.add_css_class("sidebar-panel")
    return b


def _scroller(child: Gtk.Widget) -> Gtk.ScrolledWindow:
    sw = Gtk.ScrolledWindow()
    sw.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    sw.set_propagate_natural_width(False)
    sw.set_vexpand(True)
    sw.set_hexpand(True)
    sw.set_child(child)
    return sw


def _title(text: str) -> Gtk.Label:
    return _label(text, "section-title")


def _dropdown(labels: list[str] | None = None) -> Gtk.DropDown:
    dd = Gtk.DropDown.new_from_strings(labels or ["—"])
    dd.set_hexpand(True)
    return dd


def _set_dd(dd: Gtk.DropDown, labels: list[str], selected: int = 0) -> None:
    dd.set_model(Gtk.StringList.new(labels))
    if labels and 0 <= selected < len(labels):
        dd.set_selected(selected)
    else:
        dd.set_selected(Gtk.INVALID_LIST_POSITION)


def _dd_selected(dd: Gtk.DropDown) -> int:
    idx = dd.get_selected()
    if idx == Gtk.INVALID_LIST_POSITION:
        return -1
    return int(idx)


def _set_text(label: Gtk.Label, text: str) -> None:
    if label.get_label() != text:
        label.set_label(text)


def _fr(value: float, digits: int = 1) -> str:
    return f"{value:.{digits}f}".replace(".", ",")


def _db_label(volume: float) -> str:
    if volume <= 0.0005:
        return "−∞ dB"
    db = 20.0 * math.log10(volume)
    return f"{db:+.1f} dB".replace(".", ",")


def _pill(label: Gtk.Label, text: str, css: str) -> None:
    text = tr(text)
    for c in PILL_CLASSES:
        label.remove_css_class(c)
    label.add_css_class(css)
    label.set_label(text)


def _card(level: str = "info") -> Gtk.Box:
    b = _box(spacing=4, hexpand=True)
    b.add_css_class("card")
    b.add_css_class(f"card-{level}")
    return b


def _fill_advice(card: Gtk.Box, tips: list[tuple[str, str]]) -> None:
    child = card.get_first_child()
    while child is not None:
        nxt = child.get_next_sibling()
        card.remove(child)
        child = nxt
    if not tips:
        tips = [("info", "Aucun conseil particulier.")]
    # niveau de la carte = le plus sévère
    for lvl in ("good", "warn", "bad", "info"):
        card.remove_css_class(f"card-{lvl}")
    worst = "info"
    for lvl in ("bad", "warn", "good", "info"):
        if any(t[0] == lvl for t in tips):
            worst = lvl
            break
    card.add_css_class(f"card-{worst}")
    for lvl, text in tips:
        row = _row(spacing=6)
        icon = _label(AUDIO_BADGE.get(lvl, "•"), "advice-item", xalign=0.0)
        icon.set_valign(Gtk.Align.START)
        body = _label(tr(text), "advice-item", xalign=0.0, wrap=True)
        body.set_hexpand(True)
        row.append(icon)
        row.append(body)
        card.append(row)


def _capture_paintable(widget: Gtk.Widget) -> Gtk.WidgetPaintable:
    """Paintable persistant attaché au widget.

    Créer un Gtk.WidgetPaintable neuf à chaque capture échoue par intermittence
    (nœud GSK vide) pendant la lecture vidéo ; réutiliser le même objet est fiable.
    """
    wp = getattr(widget, "_hdmic_capture_paintable", None)
    if wp is None:
        wp = Gtk.WidgetPaintable.new(widget)
        widget._hdmic_capture_paintable = wp
    return wp


def capture_widget_png(widget: Gtk.Widget, path: str) -> bool:
    """Rend un widget (fenêtre, aperçu, vidéo) en PNG via son renderer GSK."""
    try:
        native = widget.get_native()
        if native is None:
            return False
        w, h = widget.get_width(), widget.get_height()
        if w <= 0 or h <= 0:
            return False
        snap = Gtk.Snapshot()
        rect = Graphene.Rect().init(0, 0, w, h)
        Gdk.Paintable.snapshot(_capture_paintable(widget), snap, w, h)
        node = snap.to_node()
        if node is None:
            # Le nœud du widget n'est pas encore disponible : la fenêtre n'a pas
            # encore été rendue (ou un redessin est en attente). On reconstruit
            # l'instantané directement depuis l'arbre de widgets, sans attendre
            # une frame du compositeur.
            direct = Gtk.Snapshot()
            try:
                widget.do_snapshot(widget, direct)
                inner = direct.to_node()
            except Exception:
                inner = None
            if inner is not None:
                # do_snapshot ne peint pas le fond CSS de la fenêtre : on le pose
                # derrière (couleur @bg du thème).
                backdrop = Gtk.Snapshot()
                backdrop.push_clip(rect)
                bg = Gdk.RGBA()
                bg.red, bg.green, bg.blue, bg.alpha = 15 / 255, 17 / 255, 21 / 255, 1.0
                backdrop.append_color(bg, rect)
                backdrop.append_node(inner)
                backdrop.pop()
                node = backdrop.to_node()
                if os.environ.get("HDMIC_DEBUG"):
                    print(f"[capture] instantané direct ({w}x{h}, path={path})", file=sys.stderr)
            if node is None:
                if os.environ.get("HDMIC_DEBUG"):
                    print(f"[capture] nœud GSK vide ({w}x{h}, path={path})", file=sys.stderr)
                return False
        renderer = native.get_renderer()
        texture = renderer.render_texture(node, rect)
        if texture is None:
            if os.environ.get("HDMIC_DEBUG"):
                print(f"[capture] render_texture -> None ({w}x{h}, path={path})", file=sys.stderr)
            return False
        os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
        texture.save_to_png(path)
        return True
    except Exception as exc:
        if os.environ.get("HDMIC_DEBUG"):
            import traceback
            print(f"[capture] échec {path}: {exc}", file=sys.stderr)
            traceback.print_exc()
        return False


# --------------------------------------------------------------------------- fenêtre
class MainWindow(Gtk.ApplicationWindow):
    def __init__(self, app: Gtk.Application, options, app_dir: str):
        super().__init__(application=app)
        self.app = app
        self.options = options
        self.app_dir = app_dir
        self.cfg_path = getattr(options, "config", None) or None
        self.cfg = load_config(self.cfg_path)
        # langue de l'interface : réglage « auto / fr / en » de la configuration
        set_language(resolve_language(self.cfg.get("language")))

        self._syncing = False
        self.devices: list[VideoDevice] = []
        self.device: VideoDevice | None = None
        self.sources: list[AudioEndpoint] = []
        self.sinks: list[AudioEndpoint] = []
        self.monitors: list = []
        self._combo_devices: list[VideoDevice] = []
        self._combo_formats: list = []
        self._combo_sizes: list = []
        self._combo_fps: list = []
        self._audio_source_names: list[Optional[str]] = []
        self._audio_sink_names: list[Optional[str]] = []
        self._monitor_connectors: list[str] = []

        self._user_playing = False
        self._input_peak_db: float | None = None
        self._recovering = False
        self._recover_scheduled = False
        self._recover_id = 0
        self._stall_reported = False
        self._audio_failed = False
        self._last_level_at = 0.0
        self._last_sig: tuple = ()
        self._poll_id = 0
        self._last_info_text = ""
        self._projector: ProjectorWindow | None = None
        self._qa_busy = False
        self._syncing_record = False
        self._idle_inhibitor = IdleInhibitor()

        self.framing_state = FramingState(Framing.from_dict(self.cfg.get("framing")))
        self.source_size: tuple[int, int] = DEMO_SIZE

        self.set_title(f"{APP_NAME} — Diffusion HDMI")
        self.set_default_size(int(self.cfg.get("window_width") or 1320),
                              int(self.cfg.get("window_height") or 840))
        self.set_size_request(1040, 680)
        self.add_css_class("hdmicast")

        self._build_ui()
        translate_tree(self)  # traduit les textes statiques si langue = anglais
        self.framing_state.subscribe(self._on_framing_changed)

        self.engine = Engine(
            on_state=self._on_engine_state,
            on_stats=self._on_engine_stats,
            on_level=self._on_engine_level,
            on_error=self._on_engine_error,
            on_paintable=self._on_paintable,
            on_record_done=self._on_record_done,
        )

        self._load_initial_state()
        self._install_shortcuts()

        self.connect("close-request", self._on_close_request)
        self._poll_id = GLib.timeout_add(1500, self._poll_devices)

    # ================================================================== CONSTRUCTION UI
    def _build_ui(self) -> None:
        header = Gtk.HeaderBar()
        brand = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        logo = Gtk.Label.new("◉")
        logo.add_css_class("brand-accent")
        logo.add_css_class("app-title")
        brand.append(logo)
        brand_label = Gtk.Label.new("HDMI Cast")
        brand_label.add_css_class("app-title")
        brand.append(brand_label)
        header.set_title_widget(brand)

        self.btn_help = Gtk.Button.new_from_icon_name("help-about-symbolic")
        self.btn_help.set_tooltip_text("À propos et raccourcis (F1)")
        self.btn_help.connect("clicked", self._on_about)
        header.pack_start(self.btn_help)

        self.btn_snapshot = Gtk.Button.new_from_icon_name("camera-photo-symbolic")
        self.btn_snapshot.set_tooltip_text("Capture d'écran PNG de la fenêtre (Ctrl+P)")
        self.btn_snapshot.connect("clicked", self._on_snapshot_clicked)
        header.pack_end(self.btn_snapshot)

        self.btn_projector = Gtk.Button.new_from_icon_name("video-display-symbolic")
        self.btn_projector.set_label("Écran de diffusion")
        self.btn_projector.set_tooltip_text("Ouvrir/fermer la diffusion plein écran sur l'écran choisi (F11)")
        self.btn_projector.add_css_class("suggested-action")
        self.btn_projector.connect("clicked", self._on_projector_clicked)
        header.pack_end(self.btn_projector)

        # langue de l'interface : Auto (système) / Français / English
        self.dd_language = Gtk.DropDown.new_from_strings(["Auto", "Français", "English"])
        self.dd_language.set_tooltip_text(
            "Langue de l'interface (Auto = langue du système). "
            "Le choix est enregistré avec la configuration.")
        self.dd_language.set_selected(0)
        want = str(self.cfg.get("language") or "auto").lower()
        self.dd_language.set_selected({"auto": 0, "fr": 1, "en": 2}.get(want, 0))
        self.dd_language.connect("notify::selected", self._on_language_changed)
        header.pack_end(self.dd_language)

        self.set_titlebar(header)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)

        body = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        body.set_vexpand(True)

        # ---------------- colonne gauche : aperçu + transport
        left = _box(spacing=8, hexpand=True, vexpand=True)
        left.set_margin_top(10)
        left.set_margin_bottom(8)
        left.set_margin_start(12)
        left.set_margin_end(10)

        shell = _box(spacing=0, hexpand=True, vexpand=True)
        shell.add_css_class("preview-shell")
        shell.set_overflow(Gtk.Overflow.HIDDEN)
        aspect = Gtk.AspectFrame.new(0.5, 0.5, 16 / 9, False)
        aspect.set_hexpand(True)
        aspect.set_vexpand(True)
        self.preview = FramedVideo(self.framing_state, interactive=True)
        aspect.set_child(self.preview)
        shell.append(aspect)
        left.append(shell)

        hint_row = _row(spacing=10)
        self.lbl_hint = _label("Glissez pour déplacer · molette pour zoomer · double-clic pour recentrer", "hint", ellipsize=True)
        self.lbl_hint.set_hexpand(True)
        self.lbl_summary = _label("", "hint", xalign=1.0)
        hint_row.append(self.lbl_hint)
        hint_row.append(self.lbl_summary)
        left.append(hint_row)

        transport = _row(spacing=8)
        transport.add_css_class("transport")
        self.btn_play = Gtk.Button.new_with_label("Démarrer")
        self.btn_play.add_css_class("suggested-action")
        self.btn_play.set_size_request(118, -1)
        self.btn_play.connect("clicked", self._on_play_clicked)
        transport.append(self.btn_play)

        self.lbl_pill = _label("ARRÊTÉ", "pill", "pill-off", xalign=0.5)
        self.lbl_pill.set_valign(Gtk.Align.CENTER)
        transport.append(self.lbl_pill)

        self.lbl_transport_info = _label("—", "mid-value", ellipsize=True)
        self.lbl_transport_info.set_hexpand(True)
        self.lbl_transport_info.set_margin_start(4)
        transport.append(self.lbl_transport_info)

        self.btn_tool_move = Gtk.ToggleButton.new_with_label("Déplacer")
        self.btn_tool_move.add_css_class("tool-btn")
        self.btn_tool_move.set_active(True)
        self.btn_tool_move.set_tooltip_text("Glisser l'image dans le cadre")
        self.btn_tool_crop = Gtk.ToggleButton.new_with_label("Recadrer")
        self.btn_tool_crop.add_css_class("tool-btn")
        self.btn_tool_crop.set_group(self.btn_tool_move)
        self.btn_tool_crop.set_tooltip_text("Tirer les bords pour recadrer l'image")
        self.btn_tool_move.connect("toggled", self._on_tool_toggled)
        self.btn_tool_crop.connect("toggled", self._on_tool_toggled)
        transport.append(self.btn_tool_move)
        transport.append(self.btn_tool_crop)

        self.btn_reset = Gtk.Button.new_with_label("Recentrer")
        self.btn_reset.set_tooltip_text("Réinitialiser zoom et position (Ctrl+0)")
        self.btn_reset.connect("clicked", lambda *_: self.framing_state.update(zoom=1.0, offset_x=0.0, offset_y=0.0))
        transport.append(self.btn_reset)

        self.btn_record = Gtk.ToggleButton.new_with_label("● Enregistrer")
        self.btn_record.add_css_class("record-btn")
        self.btn_record.set_tooltip_text(
            "Enregistrer le flux dans un fichier Matroska (Vidios/hdmi-cast-….mkv) "
            "sans interrompre la diffusion. Le fichier capte la source complète "
            "(cadrage non appliqué) avec le son entrant.")
        self.btn_record.connect("toggled", self._on_record_toggled)
        transport.append(self.btn_record)
        left.append(transport)

        body.append(left)

        # ---------------- colonne droite : réglages
        sidebar = _box(spacing=0)
        sidebar.add_css_class("sidebar")
        sidebar.set_size_request(420, -1)
        sidebar.set_hexpand(False)

        self.stack = Gtk.Stack()
        self.stack.set_vexpand(True)
        self.stack.set_hexpand(True)
        self.stack.set_transition_type(Gtk.StackTransitionType.NONE)
        self.stack.add_titled(_scroller(self._build_source_page()), "source", "Source")
        self.stack.add_titled(_scroller(self._build_framing_page()), "cadrage", "Cadrage")
        self.stack.add_titled(_scroller(self._build_audio_page()), "audio", "Audio")
        self.stack.add_titled(_scroller(self._build_diag_page()), "diagnostic", "Diag.")
        self.stack.connect("notify::visible-child", self._on_tab_changed)

        self.switcher = Gtk.StackSwitcher()
        self.switcher.set_stack(self.stack)
        self.switcher.set_margin_top(8)
        self.switcher.set_margin_bottom(2)
        self.switcher.set_margin_start(10)
        self.switcher.set_margin_end(10)
        sidebar.append(self.switcher)

        sep = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
        sidebar.append(sep)
        sidebar.append(self.stack)
        body.append(sidebar)

        root.append(body)

        # ---------------- barre d'état
        statusbar = _row(spacing=10)
        statusbar.add_css_class("statusbar")
        self.lbl_status = _label("Prêt.", "dim", ellipsize=True)
        self.lbl_status.set_hexpand(True)
        self.lbl_status_right = _label(f"v{__version__}", "dim", xalign=1.0)
        statusbar.append(self.lbl_status)
        statusbar.append(self.lbl_status_right)
        root.append(statusbar)

        self.set_child(root)

    # ------------------------------------------------------------------ page Source
    def _build_source_page(self) -> Gtk.Widget:
        page = _page()

        page.append(_title("SOURCE VIDÉO"))
        self.chk_demo = Gtk.CheckButton.new_with_label("Source de démonstration (mire + tonalité)")
        self.chk_demo.connect("toggled", self._on_demo_toggled)
        page.append(self.chk_demo)

        page.append(_label("Dongle de capture (HDMI → USB)", "dim"))
        self.dd_device = _dropdown(["Aucun dongle de capture détecté"])
        self.dd_device.connect("notify::selected", self._on_device_combo_changed)
        self.btn_rescan = Gtk.Button.new_from_icon_name("view-refresh-symbolic")
        self.btn_rescan.set_tooltip_text("Relancer la détection des périphériques V4L2")
        self.btn_rescan.connect("clicked", lambda *_: self.rescan_devices(manual=True))
        page.append(_row(self.dd_device, self.btn_rescan, spacing=6, hexpand=True))

        self.lbl_device_info = _label("", "hint", wrap=True)
        page.append(self.lbl_device_info)

        page.append(_label("Format de pixel", "dim"))
        self.dd_format = _dropdown()
        self.dd_format.connect("notify::selected", self._on_format_changed)
        page.append(self.dd_format)

        res_row = _row(spacing=6, hexpand=True)
        self.dd_resolution = _dropdown()
        self.dd_resolution.connect("notify::selected", self._on_resolution_changed)
        self.dd_fps = _dropdown()
        self.dd_fps.set_size_request(118, -1)
        self.dd_fps.set_hexpand(False)
        self.dd_fps.connect("notify::selected", self._on_fps_changed)
        res_row.append(self.dd_resolution)
        res_row.append(self.dd_fps)
        page.append(res_row)

        action_row = _row(spacing=6, hexpand=True)
        self.btn_optimal = Gtk.Button.new_with_label("Mode optimal")
        self.btn_optimal.add_css_class("suggested-action")
        self.btn_optimal.set_tooltip_text("Choisir le meilleur format/résolution/cadence pour ce dongle et ce lien USB")
        self.btn_optimal.connect("clicked", lambda *_: self.apply_optimal_mode())
        self.btn_apply = Gtk.Button.new_with_label("Appliquer")
        self.btn_apply.set_tooltip_text("Appliquer le mode choisi et démarrer / redémarrer le flux")
        self.btn_apply.connect("clicked", lambda *_: self._on_apply_clicked())
        action_row.append(self.btn_optimal)
        action_row.append(self.btn_apply)
        page.append(action_row)

        self.card_advice = _card("info")
        page.append(self.card_advice)
        _fill_advice(self.card_advice, device_advice(None, None, demo=True))

        page.append(_title("ÉCRAN DE DIFFUSION"))
        page.append(_label("Écran cible du plein écran", "dim"))
        self.dd_monitor = _dropdown(["Écran principal"])
        self.dd_monitor.connect("notify::selected", self._on_monitor_changed)
        page.append(_row(self.dd_monitor, spacing=6, hexpand=True))
        self.lbl_monitor_info = _label("", "hint", wrap=True)
        page.append(self.lbl_monitor_info)

        page.append(_title("LATENCE & STABILITÉ"))
        self.chk_recovery = Gtk.CheckButton.new_with_label("Reconnexion automatique en cas de coupure")
        page.append(self.chk_recovery)
        self.chk_lowlatency = Gtk.CheckButton.new_with_label("Audio faible latence (tampon 200 ms / 20 ms)")
        page.append(self.chk_lowlatency)
        page.append(_label(
            "Le flux est lu sans mise en tampon (file de 2 images max, horodatage à la source) : "
            "c'est le réglage d'OBS « Use Buffering » désactivé, adapté à un Firestick.", "hint", wrap=True))
        return page

    # ------------------------------------------------------------------ page Cadrage
    def _build_framing_page(self) -> Gtk.Widget:
        page = _page()
        page.append(_title("TRANSFORMATION"))
        page.append(_label("Ajustement dans le cadre (canevas 16:9)", "dim"))
        self.dd_fit = _dropdown([FIT_LABELS[m] for m in FIT_MODES])
        self.dd_fit.connect("notify::selected", self._on_fit_changed)
        page.append(self.dd_fit)

        self.scale_zoom = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, MIN_ZOOM, MAX_ZOOM, 0.05)
        self.scale_zoom.set_draw_value(False)
        self.scale_zoom.set_hexpand(True)
        self.scale_zoom.set_value(1.0)  # valeur initiale avant connexion du signal
        self.scale_zoom.connect("value-changed", self._on_zoom_scale)
        self.lbl_zoom_val = _label("100 %", "mid-value", xalign=1.0)
        self.lbl_zoom_val.set_size_request(64, -1)
        self.btn_zoom_out = Gtk.Button.new_with_label("−")
        self.btn_zoom_out.add_css_class("icon-btn")
        self.btn_zoom_out.connect("clicked", lambda *_: self.framing_state.mutate(lambda f: f.zoomed_by(1 / 1.12)))
        self.btn_zoom_in = Gtk.Button.new_with_label("+")
        self.btn_zoom_in.add_css_class("icon-btn")
        self.btn_zoom_in.connect("clicked", lambda *_: self.framing_state.mutate(lambda f: f.zoomed_by(1.12)))
        zrow = _row(self.btn_zoom_out, self.scale_zoom, self.btn_zoom_in, self.lbl_zoom_val, spacing=6, hexpand=True)
        page.append(_label("Zoom", "dim"))
        page.append(zrow)

        self.scale_ox = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, -MAX_OFFSET, MAX_OFFSET, 1.0)
        self.scale_ox.set_draw_value(False)
        self.scale_ox.set_hexpand(True)
        self.scale_ox.set_value(0.0)
        self.scale_ox.connect("value-changed", self._on_offset_x_scale)
        self.lbl_ox_val = _label("0 %", "dim", xalign=1.0)
        self.lbl_ox_val.set_size_request(52, -1)
        page.append(_label("Position horizontale", "dim"))
        page.append(_row(self.scale_ox, self.lbl_ox_val, spacing=6, hexpand=True))

        self.scale_oy = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, -MAX_OFFSET, MAX_OFFSET, 1.0)
        self.scale_oy.set_draw_value(False)
        self.scale_oy.set_hexpand(True)
        self.scale_oy.set_value(0.0)
        self.scale_oy.connect("value-changed", self._on_offset_y_scale)
        self.lbl_oy_val = _label("0 %", "dim", xalign=1.0)
        self.lbl_oy_val.set_size_request(52, -1)
        page.append(_label("Position verticale", "dim"))
        page.append(_row(self.scale_oy, self.lbl_oy_val, spacing=6, hexpand=True))

        rot_row = _row(spacing=6, hexpand=True)
        self.dd_rotation = _dropdown(["0° (normal)", "90° horaire", "180° (inversé)", "270° anti-horaire"])
        self.dd_rotation.connect("notify::selected", self._on_rotation_changed)
        self.btn_flip_h = Gtk.ToggleButton.new_with_label("Miroir H")
        self.btn_flip_h.connect("toggled", self._on_flip_toggled)
        self.btn_flip_v = Gtk.ToggleButton.new_with_label("Miroir V")
        self.btn_flip_v.connect("toggled", self._on_flip_toggled)
        rot_row.append(self.dd_rotation)
        rot_row.append(self.btn_flip_h)
        rot_row.append(self.btn_flip_v)
        page.append(_label("Rotation et miroirs", "dim"))
        page.append(rot_row)

        reset_row = _row(spacing=6)
        btn_center = Gtk.Button.new_with_label("Centrer (position 0,0)")
        btn_center.connect("clicked", lambda *_: self.framing_state.update(offset_x=0.0, offset_y=0.0))
        btn_reset_all = Gtk.Button.new_with_label("Tout réinitialiser")
        btn_reset_all.set_tooltip_text("Zoom, position, recadrage, rotation, miroirs (Ctrl+R)")
        btn_reset_all.connect("clicked", lambda *_: self.framing_state.set(self.framing_state.value.reset_all()))
        reset_row.append(btn_center)
        reset_row.append(btn_reset_all)
        page.append(reset_row)

        page.append(_title("RECADRAGE (CROP)"))
        self.dd_aspect = _dropdown([p[0] for p in ASPECT_PRESETS])
        self.dd_aspect.set_selected(0)
        self.btn_apply_aspect = Gtk.Button.new_with_label("Appliquer")
        self.btn_apply_aspect.set_tooltip_text("Recadrer au centre sur le rapport choisi")
        self.btn_apply_aspect.connect("clicked", self._on_apply_aspect)
        aspect_row = _row(self.dd_aspect, self.btn_apply_aspect, spacing=6, hexpand=True)
        page.append(_label("Format cible (recadrage centré)", "dim"))
        page.append(aspect_row)

        grid = Gtk.Grid()
        grid.set_column_spacing(6)
        grid.set_row_spacing(2)
        grid.set_hexpand(True)
        self.spins_crop: dict[str, Gtk.SpinButton] = {}
        for col, (key, text) in enumerate((("crop_l", "Gauche"), ("crop_t", "Haut"), ("crop_r", "Droite"), ("crop_b", "Bas"))):
            lbl = _label(text, "dim")
            spin = Gtk.SpinButton.new_with_range(0, 7680, 2)
            spin.set_digits(0)
            spin.set_numeric(True)
            spin.set_hexpand(True)
            spin.set_width_chars(4)
            spin.set_max_width_chars(4)
            spin.set_tooltip_text("Pixels source retirés de ce côté")
            spin.connect("value-changed", self._on_crop_spin_changed, key)
            grid.attach(lbl, col, 0, 1, 1)
            grid.attach(spin, col, 1, 1, 1)
            self.spins_crop[key] = spin
        page.append(grid)

        btn_crop_reset = Gtk.Button.new_with_label("Réinitialiser le recadrage")
        btn_crop_reset.connect("clicked", lambda *_: self.framing_state.set(self.framing_state.value.reset_crop()))
        page.append(btn_crop_reset)
        self.chk_guides = Gtk.CheckButton.new_with_label("Guides (tiers, zones sûres)")
        self.chk_guides.set_tooltip_text("Affiche la règle des tiers et les zones de titre (5 %) / d'action (10 %) dans l'aperçu")
        self.chk_guides.connect("toggled", self._on_guides_toggled)
        page.append(self.chk_guides)

        self.lbl_framing_info = _label("", "hint", wrap=True, selectable=False)
        page.append(self.lbl_framing_info)
        page.append(_label(
            "Astuce : l'outil « Recadrer » de la barre de transport permet de tirer directement les bords de l'image. "
            "Le cadrage est appliqué à l'affichage : l'aperçu et l'écran de diffusion sont toujours identiques, sans redémarrage du flux.",
            "hint", wrap=True))
        return page

    # ------------------------------------------------------------------ page Audio
    def _build_audio_page(self) -> Gtk.Widget:
        page = _page()
        page.append(_title("SON DE LA CAPTURE"))
        self.chk_audio = Gtk.CheckButton.new_with_label("Activer le son de la capture HDMI")
        self.chk_audio.connect("toggled", self._on_audio_toggled)
        page.append(self.chk_audio)

        page.append(_label("Source audio (PulseAudio / PipeWire)", "dim"))
        self.dd_audio_src = _dropdown(["Aucune"])
        self.dd_audio_src.connect("notify::selected", self._on_audio_source_changed)
        self.btn_audio_refresh = Gtk.Button.new_from_icon_name("view-refresh-symbolic")
        self.btn_audio_refresh.set_tooltip_text("Relire les sources et sorties audio (pactl)")
        self.btn_audio_refresh.connect("clicked", lambda *_: self.refresh_audio(manual=True))
        page.append(_row(self.dd_audio_src, self.btn_audio_refresh, spacing=6, hexpand=True))
        self.lbl_audio_src_note = _label("", "hint", wrap=True)
        page.append(self.lbl_audio_src_note)

        page.append(_label("Sortie d'écoute (casque, barre de son…)", "dim"))
        self.dd_audio_sink = _dropdown(["Sortie par défaut du système"])
        self.dd_audio_sink.connect("notify::selected", self._on_audio_sink_changed)
        page.append(self.dd_audio_sink)

        mon_row = _row(spacing=8, hexpand=True)
        lbl_mon = _label("Écouter sur la sortie (monitoring)")
        lbl_mon.set_hexpand(True)
        self.sw_monitor = Gtk.Switch()
        self.sw_monitor.set_valign(Gtk.Align.CENTER)
        self.sw_monitor.set_tooltip_text("Activé : type OBS « Monitor and Output ». Désactivé : muet « Monitor Off » (Ctrl+M)")
        self.sw_monitor.connect("notify::active", self._on_monitor_switch)
        mon_row.append(lbl_mon)
        mon_row.append(self.sw_monitor)
        page.append(mon_row)
        self.lbl_monitor_note = _label("", "hint", wrap=True)
        page.append(self.lbl_monitor_note)

        self.scale_volume = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0.0, MAX_VOLUME * 100.0, 1.0)
        self.scale_volume.set_draw_value(False)
        self.scale_volume.set_hexpand(True)
        self.scale_volume.set_tooltip_text(
            "Gain d'écoute de la sortie (comme le monitoring d'OBS). Au-delà de 100 % "
            "l'audio est amplifié numériquement : pratique pour un dongle au niveau "
            "faible, mais un signal fort peut saturer (vérifiez le VU-mètre).")
        self.scale_volume.connect("value-changed", self._on_volume_changed)
        self.lbl_volume = _label("100 % · +0,0 dB", "mid-value", xalign=1.0)
        self.lbl_volume.set_size_request(126, -1)
        page.append(_label("Volume (gain d'écoute)", "dim"))
        page.append(_row(self.scale_volume, self.lbl_volume, spacing=6, hexpand=True))
        self.btn_auto_gain = Gtk.Button.new_with_label("Optimiser le gain")
        self.btn_auto_gain.add_css_class("icon-btn")
        self.btn_auto_gain.set_halign(Gtk.Align.START)
        self.btn_auto_gain.set_tooltip_text(
            "Mesure la crête du signal entrant pendant 2 s, puis règle le gain pour "
            "approcher −3 dBFS : le maximum de puissance sans saturation. Le dongle "
            "doit être en lecture et émettre du son.")
        self.btn_auto_gain.connect("clicked", self._on_auto_gain_clicked)
        page.append(self.btn_auto_gain)
        self.lbl_input_headroom = _label("—", "hint", wrap=True)
        page.append(self.lbl_input_headroom)

        self.spin_delay = Gtk.SpinButton.new_with_range(-2000, 2000, 10)
        self.spin_delay.set_digits(0)
        self.spin_delay.set_numeric(True)
        self.spin_delay.set_width_chars(7)
        self.spin_delay.connect("value-changed", self._on_delay_changed)
        btn_delay0 = Gtk.Button.new_with_label("0")
        btn_delay0.set_tooltip_text("Remettre le délai à zéro")
        btn_delay0.connect("clicked", lambda *_: self.spin_delay.set_value(0))
        page.append(_label("Délai audio / vidéo", "dim"))
        page.append(_row(self.spin_delay, _label("ms"), btn_delay0, spacing=6))
        page.append(_label("Positif : retarde l'audio (identity ts-offset) pour le recaler sur l'image.", "hint", wrap=True))

        page.append(_title("NIVEAU (VU-MÈTRE)"))
        card = _card("info")
        self.meter = LevelMeter(2)
        card.append(self.meter)
        self.lbl_level_db = _label("−∞ dBFS", "dim")
        card.append(self.lbl_level_db)
        page.append(card)

        page.append(_title("CONSEILS AUDIO"))
        self.card_audio_advice = _card("info")
        page.append(self.card_audio_advice)
        _fill_advice(self.card_audio_advice, [("info", "Activez le son puis choisissez la source.")])
        return page

    # ------------------------------------------------------------------ page Diagnostic
    def _build_diag_page(self) -> Gtk.Widget:
        page = _page()
        top = _row(spacing=6, hexpand=True)
        title = _title("DIAGNOSTIC EN DIRECT")
        title.set_hexpand(True)
        btn_refresh = Gtk.Button.new_from_icon_name("view-refresh-symbolic")
        btn_refresh.set_tooltip_text("Rafraîchir le diagnostic")
        btn_refresh.connect("clicked", lambda *_: self.refresh_diagnostic())
        top.append(title)
        top.append(btn_refresh)
        page.append(top)
        self.diag_box = _box(spacing=8, hexpand=True)
        page.append(self.diag_box)
        return page

    # ================================================================== ÉTAT INITIAL
    def _load_initial_state(self) -> None:
        opts = self.options
        # Onglet initial
        tab = getattr(opts, "tab", None)
        if tab is None:
            tab = int(self.cfg.get("tab") or 0)
        if isinstance(tab, str):
            tab = TAB_NAMES.index(tab) if tab in TAB_NAMES else 0
        self.stack.set_visible_child_name(TAB_NAMES[tab % len(TAB_NAMES)])

        # Démarrer en mode démo ?
        demo = bool(self.cfg.get("demo", True))
        if getattr(opts, "demo", False):
            demo = True
        if getattr(opts, "device", None):
            demo = False
        self.chk_demo.set_active(demo)
        self.chk_recovery.set_active(bool(self.cfg.get("auto_recovery", True)))
        self.chk_lowlatency.set_active(bool(self.cfg.get("low_latency", True)))
        self.chk_recovery.connect("toggled", self._on_recovery_toggled)
        self.chk_lowlatency.connect("toggled", self._on_lowlatency_toggled)

        # Audio
        self._syncing = True
        try:
            self.chk_audio.set_active(bool(self.cfg.get("audio_enabled", True)))
            self.sw_monitor.set_active(bool(self.cfg.get("audio_monitor", True)))
            self.scale_volume.set_value(float(self.cfg.get("volume", 1.0)) * 100.0)
            self.spin_delay.set_value(int(self.cfg.get("audio_delay_ms") or 0))
        finally:
            self._syncing = False
        self._refresh_volume_label()
        self._refresh_audio_labels()

        # Écrans
        self.refresh_monitors()

        # Audio (pactl)
        self.refresh_audio(initial=True)

        # Périphériques
        self.rescan_devices(initial=True)
        if getattr(opts, "device", None):
            self._select_device_by_user_arg(opts.device)
        self._apply_demo_sensitivity()
        self._sync_framing_widgets(self.framing_state.value)
        self._refresh_advice()
        self._refresh_audio_advice()
        self._refresh_transport()
        self.refresh_diagnostic()
        self._set_status("Prêt. Choisissez une source puis « Démarrer », ou « Écran de diffusion » pour le plein écran.")

    # ================================================================== CADRAGE
    def _clamp_state(self) -> None:
        sw, sh = self.source_size
        cur = self.framing_state.value
        clamped = cur.clamp(sw, sh)
        if clamped != cur:
            self.framing_state.set(clamped)

    def _sync_framing_widgets(self, f: Framing) -> None:
        sw, sh = self.source_size
        f = f.clamp(sw, sh)
        self._syncing = True
        try:
            try:
                self.dd_fit.set_selected(FIT_MODES.index(f.fit) if f.fit in FIT_MODES else 0)
            except Exception:
                pass
            self.scale_zoom.set_value(f.zoom)
            self.lbl_zoom_val.set_label(f"{round(f.zoom * 100):d} %")
            self.scale_ox.set_value(f.offset_x)
            self.scale_oy.set_value(f.offset_y)
            self.lbl_ox_val.set_label(f"{f.offset_x:+.0f} %".replace("+0", "0"))
            self.lbl_oy_val.set_label(f"{f.offset_y:+.0f} %".replace("+0", "0"))
            self.dd_rotation.set_selected(ROTATIONS.index(f.rotation) if f.rotation in ROTATIONS else 0)
            self.btn_flip_h.set_active(f.flip_h)
            self.btn_flip_v.set_active(f.flip_v)
            self.chk_guides.set_active(f.guides)
            self._set_crop_spin("crop_l", f.crop_l, sw - f.crop_r - MIN_CROP_PX)
            self._set_crop_spin("crop_t", f.crop_t, sh - f.crop_b - MIN_CROP_PX)
            self._set_crop_spin("crop_r", f.crop_r, sw - f.crop_l - MIN_CROP_PX)
            self._set_crop_spin("crop_b", f.crop_b, sh - f.crop_t - MIN_CROP_PX)
        finally:
            self._syncing = False
        self._refresh_framing_info(f)

    def _set_crop_spin(self, key: str, value: int, max_value: float) -> None:
        spin = self.spins_crop[key]
        hi = max(0.0, float(int(max_value)))
        spin.set_range(0, hi)
        spin.set_value(float(value))

    def _refresh_framing_info(self, f: Framing | None = None) -> None:
        sw, sh = self.source_size
        f = (f or self.framing_state.value).clamp(sw, sh)
        lay = f.layout(sw, sh, 16.0, 9.0)
        rot = tr(" · {}°").format(f.rotation) if f.rotation else ""
        mir = (tr(" · miroir H") if f.flip_h else "") + (tr(" · miroir V") if f.flip_v else "")
        self.lbl_framing_info.set_label(
            tr("Source {sw}×{sh} · fenêtre recadrée {cw}×{ch} à ({cx}, {cy}) · zoom {zoom} % · décalage {ox:+.0f} / {oy:+.0f} %{rot}{mir}").format(
                sw=sw, sh=sh, cw=lay.crop_w, ch=lay.crop_h, cx=lay.crop_x, cy=lay.crop_y,
                zoom=round(f.zoom * 100), ox=f.offset_x, oy=f.offset_y, rot=rot, mir=mir)
        )
        self.lbl_summary.set_label(
            tr("{}×{} · zoom {} % · {}°").format(lay.crop_w, lay.crop_h, round(f.zoom * 100), f.rotation)
        )
        if f.rotation in (90, 270):
            self.lbl_hint.set_label(tr("Rotation 90/270 : le canevas reste 16:9, l'image est tournée dans le cadre."))
        elif self.btn_tool_crop.get_active():
            self.lbl_hint.set_label(tr("Recadrage : l'image entière est affichée, tirez un bord orange pour retirer de la matière."))
        else:
            self.lbl_hint.set_label(tr("Glissez pour déplacer · molette pour zoomer · double-clic pour recentrer"))

    def _on_framing_changed(self, f: Framing) -> None:
        self._sync_framing_widgets(f)

    def _on_fit_changed(self, dd, _pspec) -> None:
        if self._syncing:
            return
        idx = _dd_selected(dd)
        if 0 <= idx < len(FIT_MODES):
            self.framing_state.update(fit=FIT_MODES[idx])

    def _on_zoom_scale(self, scale) -> None:
        if self._syncing:
            return
        self.framing_state.update(zoom=float(scale.get_value()))

    def _on_offset_x_scale(self, scale) -> None:
        if self._syncing:
            return
        self.framing_state.update(offset_x=float(scale.get_value()))

    def _on_offset_y_scale(self, scale) -> None:
        if self._syncing:
            return
        self.framing_state.update(offset_y=float(scale.get_value()))

    def _on_rotation_changed(self, dd, _pspec) -> None:
        if self._syncing:
            return
        idx = _dd_selected(dd)
        if 0 <= idx < len(ROTATIONS):
            self.framing_state.update(rotation=ROTATIONS[idx])

    def _on_flip_toggled(self, _btn) -> None:
        if self._syncing:
            return
        self.framing_state.update(flip_h=self.btn_flip_h.get_active(), flip_v=self.btn_flip_v.get_active())

    def _on_guides_toggled(self, chk) -> None:
        if self._syncing:
            return
        self.framing_state.update(guides=chk.get_active())

    def _on_crop_spin_changed(self, spin, key: str) -> None:
        if self._syncing:
            return
        self.framing_state.update(**{key: int(spin.get_value())})

    def _on_apply_aspect(self, *_args) -> None:
        idx = _dd_selected(self.dd_aspect)
        if idx < 0 or idx >= len(ASPECT_PRESETS):
            return
        name, aspect = ASPECT_PRESETS[idx]
        sw, sh = self.source_size
        cur = self.framing_state.value
        if aspect is None:
            self.framing_state.set(cur.reset_crop())
        else:
            self.framing_state.set(cur.center_crop(sw, sh, aspect))
        self._set_status(f"Recadrage « {name} » appliqué ({self.framing_state.value.crop_l}/{self.framing_state.value.crop_t}/"
                         f"{self.framing_state.value.crop_r}/{self.framing_state.value.crop_b} px).")

    def _on_tool_toggled(self, btn) -> None:
        if not btn.get_active():
            return
        crop = btn is self.btn_tool_crop
        self.preview.set_tool("crop" if crop else "move")
        self._refresh_framing_info()

    # ================================================================== SOURCE VIDÉO
    def _apply_demo_sensitivity(self) -> None:
        demo = self.chk_demo.get_active()
        for w in (self.dd_device, self.btn_rescan, self.dd_format, self.dd_resolution, self.dd_fps, self.btn_optimal):
            w.set_sensitive(not demo)
        if self.device is None and not demo:
            self.dd_device.set_sensitive(False)
        self.btn_apply.set_sensitive(True)

    def _on_demo_toggled(self, chk) -> None:
        if self._syncing:
            return
        demo = chk.get_active()
        self._apply_demo_sensitivity()
        if demo:
            self.source_size = DEMO_SIZE
            self._sync_framing_widgets(self.framing_state.value)
        else:
            self._update_source_size_from_mode()
        self._refresh_advice()
        self._refresh_audio_advice()
        self._remember_audio_source()
        self._refresh_audio_labels()
        self._refresh_transport(force=True)
        if self.engine.running or self._user_playing:
            self._set_status("Source modifiée : cliquez sur « Appliquer » pour redémarrer le flux.")
        else:
            self._set_status("Source de démonstration activée." if demo else "Source de capture USB sélectionnée.")

    def _source_signature(self) -> tuple:
        return quick_signature()

    def rescan_devices(self, manual: bool = False, initial: bool = False) -> None:
        self._last_sig = self._source_signature()
        devs = scan_devices()
        self._set_devices(devs)
        if manual:
            self._set_status(f"{len(devs)} périphérique(s) de capture détecté(s)." if devs
                             else "Aucun dongle de capture détecté (branchez le dongle HDMI → USB puis actualisez).")
        self._refresh_diagnostic_if_visible()

    def _set_status(self, text: str) -> None:
        _set_text(self.lbl_status, tr(text))

    def _auto_pick_audio_source(self) -> None:
        """Sélectionne la source audio USB du dongle si aucune préférence n'est enregistrée."""
        if not self._audio_source_names or len(self._audio_source_names) <= 1:
            return
        want = (self.cfg.get("audio_source") or "").strip()
        if want and want in self._audio_source_names:
            return
        guess = guess_capture_source(self.device, self.sources) if self.device is not None else None
        if guess is None:
            return
        idx = self._audio_source_names.index(guess.name)
        self._syncing = True
        try:
            self.dd_audio_src.set_selected(idx)
        finally:
            self._syncing = False
        self.cfg["audio_source"] = guess.name
        self._refresh_audio_labels()
        self._refresh_audio_advice()

    def _set_devices(self, devs: list[VideoDevice]) -> None:
        self.devices = list(devs)
        self._combo_devices = list(devs)
        labels = [f"{d.display_name} · {d.usb_label} · {d.speed_label}" for d in devs]
        if not labels:
            labels = ["Aucun dongle de capture détecté"]
        self._syncing = True
        try:
            prev_key = self.device.key if self.device is not None else (self.cfg.get("device_key") or "")
            _set_dd(self.dd_device, labels, 0)
            idx = 0
            for i, d in enumerate(devs):
                if prev_key and d.key == prev_key:
                    idx = i
                    break
            if devs:
                self.dd_device.set_selected(idx)
                self.dd_device.set_sensitive(not self.chk_demo.get_active())
            else:
                self.dd_device.set_sensitive(False)
        finally:
            self._syncing = False
        if devs:
            self._select_device(devs[idx], prefer_cfg=(devs[idx].key == (self.cfg.get("device_key") or "")),
                                refresh_combos=True)
        else:
            self.device = None
            self._combo_formats = []
            self._combo_sizes = []
            self._combo_fps = []
            self._syncing = True
            try:
                _set_dd(self.dd_format, ["—"], 0)
                _set_dd(self.dd_resolution, ["—"], 0)
                _set_dd(self.dd_fps, ["—"], 0)
            finally:
                self._syncing = False
            self.lbl_device_info.set_label(tr("Aucun dongle détecté. Branchez le dongle de capture (HDMI → USB)."))
            self._refresh_advice()
            self._update_source_size_from_mode()
        self._refresh_diagnostic_if_visible()

    def _select_device_by_user_arg(self, arg: str) -> None:
        dev = find_matching_device(self.devices, arg, arg)
        if dev is None and self.devices:
            dev = self.devices[0]
        if dev is not None:
            idx = self.devices.index(dev)
            self._syncing = True
            try:
                self.dd_device.set_selected(idx)
            finally:
                self._syncing = False
            self._select_device(dev, prefer_cfg=False, refresh_combos=True)

    def _on_device_combo_changed(self, dd, _pspec) -> None:
        if self._syncing:
            return
        idx = _dd_selected(dd)
        if idx < 0 or idx >= len(self._combo_devices):
            return
        dev = self._combo_devices[idx]
        self._select_device(dev, prefer_cfg=(dev.key == (self.cfg.get("device_key") or "")), refresh_combos=True)
        self.cfg["device_key"] = dev.key
        self._refresh_diagnostic_if_visible()

    def _select_device(self, dev: VideoDevice, prefer_cfg: bool, refresh_combos: bool = True) -> None:
        self.device = dev
        self.cfg["device_key"] = dev.key
        self.lbl_device_info.set_label(
            tr("{} · {} · pilote {}\n").format(dev.path, dev.name or dev.display_name, dev.driver or '?') +
            tr("USB {} — {}").format(dev.usb_label, dev.speed_label) +
            (tr(" — n° série {}").format(dev.usb_serial) if dev.usb_serial else "")
        )
        prefer_mode = None
        if prefer_cfg and isinstance(self.cfg.get("mode"), dict):
            prefer_mode = dict(self.cfg["mode"])
        if refresh_combos:
            self._populate_formats(prefer_mode)
        self._refresh_advice()
        self._update_source_size_from_mode()
        self._auto_pick_audio_source()
        self._refresh_audio_advice()
        self._refresh_transport(force=True)

    def _populate_formats(self, prefer_mode: dict | None = None) -> None:
        dev = self.device
        self._combo_formats = []
        self._combo_sizes = []
        self._combo_fps = []
        if dev is None:
            return
        fmts = dev.supported_formats()
        self._combo_formats = fmts
        self._syncing = True
        try:
            if not fmts:
                _set_dd(self.dd_format, ["Aucun format pris en charge"], 0)
                _set_dd(self.dd_resolution, ["—"], 0)
                _set_dd(self.dd_fps, ["—"], 0)
            else:
                labels = [f"{f.label} ({f.fourcc})" for f in fmts]
                optimal = choose_optimal_mode(dev)
                idx = 0
                if prefer_mode and prefer_mode.get("fourcc"):
                    for i, f in enumerate(fmts):
                        if f.fourcc.upper() == str(prefer_mode["fourcc"]).upper():
                            idx = i
                            break
                elif optimal is not None and optimal.fourcc:
                    for i, f in enumerate(fmts):
                        if f.fourcc.upper() == optimal.fourcc.upper():
                            idx = i
                            break
                _set_dd(self.dd_format, labels, idx)
        finally:
            self._syncing = False
        if fmts:
            self._populate_resolutions(prefer_mode)
        self._refresh_advice()

    def _populate_resolutions(self, prefer_mode: dict | None = None) -> None:
        fmt = self._current_format()
        self._combo_sizes = []
        self._combo_fps = []
        if fmt is None:
            return
        sizes = [s for s in fmt.sizes if s.fps]
        if not sizes and fmt.sizes:
            sizes = list(fmt.sizes)
        self._combo_sizes = sizes
        self._syncing = True
        try:
            if not sizes:
                _set_dd(self.dd_resolution, ["Aucune résolution"], 0)
                _set_dd(self.dd_fps, ["—"], 0)
            else:
                optimal = choose_optimal_mode(self.device) if self.device else None
                idx = 0
                if prefer_mode:
                    for i, s in enumerate(sizes):
                        if s.width == int(prefer_mode.get("width") or 0) and s.height == int(prefer_mode.get("height") or 0):
                            idx = i
                            break
                if optimal is not None and (not prefer_mode or prefer_mode.get("width") != sizes[idx].width):
                    for i, s in enumerate(sizes):
                        if s.width == optimal.width and s.height == optimal.height:
                            idx = i
                            break
                _set_dd(self.dd_resolution, [s.label for s in sizes], idx)
        finally:
            self._syncing = False
        if sizes:
            self._populate_fps(prefer_mode)

    def _populate_fps(self, prefer_mode: dict | None = None) -> None:
        size = self._current_size()
        self._combo_fps = []
        if size is None:
            return
        fps_list = list(size.fps)
        self._combo_fps = fps_list
        self._syncing = True
        try:
            if not fps_list:
                _set_dd(self.dd_fps, ["—"], 0)
            else:
                idx = 0
                want = None
                if prefer_mode and prefer_mode.get("fps_num") and prefer_mode.get("fps_den"):
                    want = float(prefer_mode["fps_num"]) / float(prefer_mode["fps_den"])
                if want is None:
                    for i, f in enumerate(fps_list):
                        if abs(f.value - 30.0) < 0.05:
                            idx = i
                            break
                    else:
                        idx = min(range(len(fps_list)), key=lambda i: abs(fps_list[i].value - 30.0))
                else:
                    idx = min(range(len(fps_list)), key=lambda i: abs(fps_list[i].value - want))
                _set_dd(self.dd_fps, [f.label for f in fps_list], idx)
        finally:
            self._syncing = False

    def _current_format(self):
        idx = _dd_selected(self.dd_format)
        if 0 <= idx < len(self._combo_formats):
            return self._combo_formats[idx]
        return None

    def _current_size(self):
        idx = _dd_selected(self.dd_resolution)
        if 0 <= idx < len(self._combo_sizes):
            return self._combo_sizes[idx]
        return None

    def _current_fps(self):
        idx = _dd_selected(self.dd_fps)
        if 0 <= idx < len(self._combo_fps):
            return self._combo_fps[idx]
        return None

    def current_mode(self) -> dict | None:
        fmt = self._current_format()
        size = self._current_size()
        fps = self._current_fps()
        if fmt is None or size is None or fps is None:
            return None
        return {
            "fourcc": fmt.fourcc,
            "width": int(size.width),
            "height": int(size.height),
            "fps_num": int(fps.den),   # GStreamer : framerate = num/den
            "fps_den": int(fps.num),
        }

    def _on_format_changed(self, dd, _pspec) -> None:
        if self._syncing:
            return
        self._populate_resolutions(None)
        self._after_mode_widgets_changed()

    def _on_resolution_changed(self, dd, _pspec) -> None:
        if self._syncing:
            return
        self._populate_fps(None)
        self._after_mode_widgets_changed()

    def _on_fps_changed(self, dd, _pspec) -> None:
        if self._syncing:
            return
        self._after_mode_widgets_changed()

    def _after_mode_widgets_changed(self) -> None:
        self._refresh_advice()
        self._update_source_size_from_mode()
        self._refresh_transport(force=True)
        if self._user_playing and not self._recovering:
            self._set_status("Mode modifié : cliquez sur « Appliquer » pour redémarrer le flux.")

    def apply_optimal_mode(self) -> None:
        if self.chk_demo.get_active() or self.device is None:
            self._set_status("Le mode optimal s'applique à un dongle de capture réel.")
            return
        choice = choose_optimal_mode(self.device)
        if choice is None:
            self._set_status("Ce périphérique n'annonce aucun mode exploitable.")
            return
        mode = {
            "fourcc": choice.fourcc, "width": int(choice.width), "height": int(choice.height),
            "fps_num": int(choice.gst_num), "fps_den": int(choice.gst_den),
        }
        self._populate_formats(prefer_mode=mode)
        self._update_source_size_from_mode()
        self._refresh_advice()
        self._refresh_transport(force=True)
        self._set_status(f"Mode optimal : {choice.label}. Cliquez sur « Appliquer » pour démarrer.")
        self._refresh_diagnostic_if_visible()

    def _update_source_size_from_mode(self) -> None:
        if self.chk_demo.get_active() or self.device is None or self.current_mode() is None:
            sw, sh = (DEMO_SIZE if self.chk_demo.get_active() else self.source_size)
        else:
            mode = self.current_mode()
            sw, sh = int(mode["width"]), int(mode["height"])
        if (sw, sh) != self.source_size:
            self.source_size = (sw, sh)
            self._clamp_state()
            self._sync_framing_widgets(self.framing_state.value)

    def _refresh_advice(self) -> None:
        demo = self.chk_demo.get_active()
        if not demo and self.device is None:
            _fill_advice(self.card_advice, device_advice(None, None, demo=False))
            return
        mode = self.current_mode() if not demo else None
        tips = device_advice(None if demo else self.device, mode, demo=demo)
        if not demo and self.device is not None and not self.device.supported_formats():
            tips.insert(0, ("bad", "Ce périphérique n'expose aucun format décodable par HDMI Cast (formats annoncés : "
                                 + ", ".join(f.fourcc for f in self.device.formats) + ")."))
            tips.append(("info", "Les formats H.264/H.265 bruts ne sont pas décodés ici : choisissez un dongle UVC MJPEG/YUYV ou un mode MJPEG."))
        _fill_advice(self.card_advice, tips)

    # ================================================================== ÉCRANS
    def refresh_monitors(self) -> None:
        display = Gdk.Display.get_default()
        self.monitors = []
        if display is not None:
            model = display.get_monitors()
            for i in range(model.get_n_items()):
                m = model.get_item(i)
                if m is not None:
                    self.monitors.append(m)
        labels: list[str] = []
        connectors: list[str] = []
        for m in self.monitors:
            conn = ""
            try:
                conn = m.get_connector() or ""
            except Exception:
                conn = ""
            g = m.get_geometry()
            labels.append(f"{conn or 'Écran'} — {g.width}×{g.height}")
            connectors.append(conn)
        if not labels:
            labels = ["Écran principal"]
            connectors = [""]
        self._monitor_connectors = connectors
        want = self.cfg.get("monitor") or ""
        idx = 0
        if want in connectors:
            idx = connectors.index(want)
        elif len(self.monitors) > 1:
            # préférer un écran externe (HDMI/DP) à l'écran interne
            for i, conn in enumerate(connectors):
                if conn and not conn.upper().startswith(("EDP", "LVDS", "DSI", "EMBEDDED")):
                    idx = i
                    break
        self._syncing = True
        try:
            _set_dd(self.dd_monitor, labels, idx)
        finally:
            self._syncing = False
        self._refresh_monitor_info()

    def _refresh_monitor_info(self) -> None:
        if len(self.monitors) > 1:
            g = self.monitors[self._selected_monitor_index()].get_geometry() if self._selected_monitor_index() < len(self.monitors) else None
            conn = self._monitor_connectors[self._selected_monitor_index()] if self._monitor_connectors else "?"
            self.lbl_monitor_info.set_label(
                tr("La diffusion s'ouvrira en plein écran sur « {} »").format(conn) + (tr(" ({}×{})").format(g.width, g.height) if g else "") +
                tr(". L'autre écran garde l'aperçu et les réglages."))
        else:
            self.lbl_monitor_info.set_label(
                tr("Un seul écran détecté : la diffusion l'occupe entièrement (Échap pour revenir). "
                   "Branchez l'écran HDMI pour l'y envoyer en plein écran pendant que vous réglez sur cet écran."))

    def _selected_monitor_index(self) -> int:
        idx = _dd_selected(self.dd_monitor)
        if 0 <= idx < len(self.monitors):
            return idx
        return 0

    def _selected_monitor(self):
        idx = self._selected_monitor_index()
        return self.monitors[idx] if idx < len(self.monitors) else None

    def _on_monitor_changed(self, dd, _pspec) -> None:
        if self._syncing:
            return
        idx = _dd_selected(dd)
        if 0 <= idx < len(self._monitor_connectors):
            self.cfg["monitor"] = self._monitor_connectors[idx]
        self._refresh_monitor_info()

    # ================================================================== AUDIO
    def refresh_audio(self, manual: bool = False, initial: bool = False) -> None:
        self.sources = list_sources(include_monitors=False)
        self.sinks = list_sinks()

        # --- sources
        self._audio_source_names = [None] + [s.name for s in self.sources]
        src_labels = ["Aucune (sans son)"] + [
            s.description + (" · USB" if (s.bus or "").lower() == "usb" else "") for s in self.sources
        ]
        want_src = self.cfg.get("audio_source") or ""
        guess = guess_capture_source(self.device, self.sources) if self.device is not None else None
        idx = 0
        if want_src and want_src in self._audio_source_names:
            idx = self._audio_source_names.index(want_src)
        elif guess is not None and guess.name in self._audio_source_names:
            idx = self._audio_source_names.index(guess.name)
        self._syncing = True
        try:
            _set_dd(self.dd_audio_src, src_labels, idx)
        finally:
            self._syncing = False

        # --- sorties
        self._audio_sink_names = [None] + [s.name for s in self.sinks]
        sink_labels = ["Sortie par défaut du système"] + [s.description for s in self.sinks]
        want_sink = self.cfg.get("audio_sink") or ""
        sidx = 0
        if want_sink and want_sink in self._audio_sink_names:
            sidx = self._audio_sink_names.index(want_sink)
        else:
            dflt = default_sink(self.sinks)
            if dflt is not None and dflt.name in self._audio_sink_names:
                sidx = self._audio_sink_names.index(dflt.name)
        self._syncing = True
        try:
            _set_dd(self.dd_audio_sink, sink_labels, sidx)
        finally:
            self._syncing = False

        self._remember_audio_source()
        self._refresh_audio_labels()
        self._refresh_audio_advice()
        if manual:
            self._set_status(f"Audio : {len(self.sources)} source(s), {len(self.sinks)} sortie(s) détectée(s).")
        self._refresh_diagnostic_if_visible()

    def _remember_audio_source(self) -> None:
        # mémorise le choix courant comme préférence utilisateur
        if self._syncing:
            return
        name = self.selected_audio_source()
        if name is not None:
            self.cfg["audio_source"] = name

    def selected_audio_source(self) -> str | None:
        idx = _dd_selected(self.dd_audio_src)
        if 0 <= idx < len(self._audio_source_names):
            return self._audio_source_names[idx]
        return None

    def selected_audio_sink(self) -> str | None:
        idx = _dd_selected(self.dd_audio_sink)
        if 0 <= idx < len(self._audio_sink_names):
            return self._audio_sink_names[idx]
        return None

    def _audio_source_desc(self) -> str:
        name = self.selected_audio_source()
        if not name:
            return ""
        for s in self.sources:
            if s.name == name:
                return s.description
        return name

    def _audio_sink_desc(self) -> str:
        name = self.selected_audio_sink()
        if not name:
            return "Sortie par défaut du système"
        for s in self.sinks:
            if s.name == name:
                return s.description
        return name

    def _on_audio_source_changed(self, dd, _pspec) -> None:
        if self._syncing:
            return
        name = self.selected_audio_source()
        self.cfg["audio_source"] = name or ""
        self._refresh_audio_labels()
        self._refresh_audio_advice()
        self._refresh_diagnostic_if_visible()

    def _on_audio_sink_changed(self, dd, _pspec) -> None:
        if self._syncing:
            return
        name = self.selected_audio_sink()
        self.cfg["audio_sink"] = name or ""
        self._refresh_audio_labels()
        self._refresh_audio_advice()
        self._refresh_diagnostic_if_visible()

    def _on_audio_toggled(self, chk) -> None:
        if self._syncing:
            return
        self.cfg["audio_enabled"] = chk.get_active()
        self._refresh_audio_labels()
        self._refresh_audio_advice()
        if self._user_playing and not self._recovering:
            self._set_status("Son modifié : cliquez sur « Appliquer » pour redémarrer le flux avec/sans audio.")

    def _on_monitor_switch(self, switch, _pspec) -> None:
        if self._syncing:
            return
        active = switch.get_active()
        self.cfg["audio_monitor"] = active
        try:
            self.engine.set_monitor(active)
        except Exception:
            pass
        self._refresh_audio_labels()
        self._refresh_audio_advice()

    def _on_volume_changed(self, scale) -> None:
        if self._syncing:
            return
        vol = float(scale.get_value()) / 100.0
        self.cfg["volume"] = round(vol, 3)
        self._refresh_volume_label()
        try:
            self.engine.set_volume(vol)
        except Exception:
            pass

    def _refresh_volume_label(self) -> None:
        vol = float(self.scale_volume.get_value()) / 100.0
        text = f"{round(vol * 100)} % · {_db_label(vol)}"
        if vol > 1.0:
            text += " ⚠"  # amplification numérique : risque de saturation
            self.lbl_volume.add_css_class("warn-text")
        else:
            self.lbl_volume.remove_css_class("warn-text")
        self.lbl_volume.set_label(text)

    def _on_auto_gain_clicked(self, *_args) -> None:
        """Mesure la crête d'entrée pendant 2 s puis applique le gain optimal."""
        if not self._user_playing or not self.engine.running:
            self._set_status("Lancez d'abord le flux pour mesurer le niveau audio.")
            return
        self._auto_gain_measuring = True
        self._input_peak_db = None
        self.btn_auto_gain.set_sensitive(False)
        self.btn_auto_gain.set_label("Mesure en cours…")
        self._set_status("Mesure du niveau audio entrant (2 s)…")

        def apply_gain():
            self._auto_gain_measuring = False
            self.btn_auto_gain.set_sensitive(True)
            self.btn_auto_gain.set_label("Optimiser le gain")
            peak = self._input_peak_db
            if peak is None or peak <= -98.0:
                self._set_status("Aucun signal audio mesuré : mettez le dongle à jouer du son et réessayez.")
                return
            # gain pour amener la crête à −3 dBFS, borné au minimum 0,25 (−12 dB)
            target_db = -3.0
            gain = 10.0 ** ((target_db - peak) / 20.0)
            gain = max(0.25, min(MAX_VOLUME, gain))
            self._syncing = True
            try:
                self.scale_volume.set_value(round(gain * 100.0))
            finally:
                self._syncing = False
            vol = gain
            self.cfg["volume"] = round(vol, 3)
            self._refresh_volume_label()
            try:
                self.engine.set_volume(vol)
            except Exception:
                pass
            headroom = peak
            self.lbl_input_headroom.set_label(
                tr("Crête d'entrée mesurée : {} dBFS · marge : +{:.0f} dB · gain appliqué : {} %").format(
                    _fr(peak), abs(headroom + 3.0), round(gain * 100)))
            self._set_status(
                tr("Gain optimisé : {} % (crête {} dBFS → −3 dBFS). ").format(round(gain * 100), _fr(peak))
                + (tr("Gain maximal atteint (600 %) : le signal reste faible, montez le volume de la source HDMI.")
                   if gain >= MAX_VOLUME and peak < -18 else ""))

        GLib.timeout_add(2000, apply_gain)

    def _on_delay_changed(self, spin) -> None:
        if self._syncing:
            return
        ms = int(spin.get_value())
        self.cfg["audio_delay_ms"] = ms
        try:
            self.engine.set_delay(ms)
        except Exception:
            pass
        self._refresh_audio_advice()

    def _refresh_audio_labels(self) -> None:
        enabled = self.chk_audio.get_active()
        demo = self.chk_demo.get_active()
        on = self.sw_monitor.get_active()
        if demo:
            note = tr("Démo : la source est une tonalité de test 330 Hz (le choix de source est ignoré).")
        elif not enabled:
            note = tr("Son désactivé : aucune branche audio n'est créée dans le pipeline.")
        elif not self.sources:
            note = tr("Aucune source audio détectée (pactl indisponible ou PipeWire/PulseAudio arrêté).")
        else:
            name = self.selected_audio_source()
            if name is None:
                note = tr("Aucune source choisie : le flux sera muet. Sélectionnez la source USB du dongle si elle apparaît.")
            elif (self._audio_source_desc() + " " + name).lower().find("usb") >= 0 or any(
                s.name == name and (s.bus or "").lower() == "usb" for s in self.sources
            ):
                note = tr("Source USB détectée automatiquement : c'est l'audio HDMI véhiculé par le dongle de capture.")
            else:
                note = tr("Source choisie manuellement (l'audio du dongle apparaît généralement en USB après branchement).")
        self.lbl_audio_src_note.set_label(note)
        self.lbl_monitor_note.set_label(
            tr("Monitoring actif : le son est envoyé vers la sortie d'écoute (comme OBS « Monitor and Output »).")
            if on else
            tr("Muet : l'audio est analysé par le VU-mètre mais rien n'est envoyé à la sortie (comme OBS « Monitor Off »).")
        )
        self.dd_audio_src.set_sensitive(enabled and not demo and bool(self.sources))
        self.btn_audio_refresh.set_sensitive(True)
        self.dd_audio_sink.set_sensitive(enabled)
        self.sw_monitor.set_sensitive(enabled)
        self.scale_volume.set_sensitive(enabled)
        self.spin_delay.set_sensitive(enabled)

    def _refresh_audio_advice(self) -> None:
        tips = audio_advice(
            enabled=self.chk_audio.get_active(),
            demo=self.chk_demo.get_active(),
            source_name=("__demo__" if self.chk_demo.get_active() else (self.selected_audio_source() or "")),
            source_desc=("Tonalité de test 330 Hz" if self.chk_demo.get_active() else self._audio_source_desc()),
            sink_desc=self._audio_sink_desc(),
            monitor_on=self.sw_monitor.get_active(),
            delay_ms=int(self.spin_delay.get_value()),
        )
        _fill_advice(self.card_audio_advice, tips)

    def _on_recovery_toggled(self, chk) -> None:
        self.cfg["auto_recovery"] = chk.get_active()

    def _on_lowlatency_toggled(self, chk) -> None:
        self.cfg["low_latency"] = chk.get_active()
        if self._user_playing:
            self._set_status("Réglage de latence audio modifié : il sera pris en compte au prochain démarrage du flux.")

    # ================================================================== MOTEUR / LECTURE
    def _build_spec(self) -> StreamSpec | None:
        demo = self.chk_demo.get_active()
        audio_enabled = self.chk_audio.get_active()
        if demo:
            width, height = DEMO_SIZE
            fps_num, fps_den = DEMO_FPS
            fourcc = None
            dev_path = None
            audio_source = DEMO_SOURCE if audio_enabled else None
        else:
            if self.device is None:
                self._set_status("Aucun dongle de capture sélectionné : branchez-le ou activez la source de démonstration.")
                return None
            mode = self.current_mode()
            if mode is None:
                self._set_status("Aucun format/résolution/cadence sélectionné pour ce dongle.")
                return None
            width, height = int(mode["width"]), int(mode["height"])
            fps_num, fps_den = int(mode["fps_num"]), int(mode["fps_den"])
            fourcc = mode["fourcc"]
            dev_path = self.device.path
            audio_source = self.selected_audio_source() if audio_enabled else None
        return StreamSpec(
            demo=demo,
            device_path=dev_path,
            fourcc=fourcc,
            width=width,
            height=height,
            fps_num=fps_num,
            fps_den=fps_den,
            audio_source=audio_source,
            audio_sink=self.selected_audio_sink(),
            audio_monitor=bool(self.sw_monitor.get_active()),
            volume=float(self.scale_volume.get_value()) / 100.0,
            audio_delay_ms=int(self.spin_delay.get_value()),
            low_latency=bool(self.chk_lowlatency.get_active()),
        )

    def start_stream(self) -> bool:
        spec = self._build_spec()
        if spec is None:
            return False
        self._cancel_recovery()
        self._user_playing = True
        self._recovering = False
        self._recover_scheduled = False
        self._stall_reported = False
        self._audio_failed = False
        self._last_level_at = 0.0
        self.meter.reset()
        self._set_source_size_soft(spec.width, spec.height)
        ok = self.engine.start(spec)
        if not ok:
            self._user_playing = False
            self._set_status("Échec du démarrage du pipeline GStreamer (voir Diagnostic).")
        else:
            # lecture en cours : empêcher la mise en veille / le verrouillage
            self._idle_inhibitor.activate("Lecture du flux HDMI en direct")
            kind = tr("Démonstration") if spec.demo else f"{spec.fourcc} {spec.width}×{spec.height} @ {spec.fps_num}/{spec.fps_den}"
            self._set_status(f"Flux démarré ({kind}" + (" + audio" if spec.has_audio else "") + ").")
            if spec.has_audio and spec.audio_source is None:
                self._set_status("Flux vidéo démarré, mais aucune source audio n'est sélectionnée (muet).")
        self._refresh_transport(force=True)
        return ok

    def _set_source_size_soft(self, sw: int, sh: int) -> None:
        if sw > 0 and sh > 0 and (sw, sh) != self.source_size:
            self.source_size = (sw, sh)
            self._clamp_state()
            self._sync_framing_widgets(self.framing_state.value)

    def stop_stream(self, status: str | None = None) -> None:
        self._user_playing = False
        self._recovering = False
        self._cancel_recovery()
        self._idle_inhibitor.deactivate()
        self.engine.stop()
        self.meter.reset()
        self.lbl_level_db.set_label("−∞ dBFS")
        if status:
            self._set_status(status)
        self._refresh_transport(force=True)

    def _cancel_recovery(self) -> None:
        self._recover_scheduled = False
        if self._recover_id:
            try:
                GLib.source_remove(self._recover_id)
            except Exception:
                pass
            self._recover_id = 0

    def _on_play_clicked(self, *_args) -> None:
        if self._user_playing or self.engine.running:
            self.stop_stream("Diffusion arrêtée.")
        else:
            self.start_stream()

    # ------------------------------------------------------------------ enregistrement
    def _on_language_changed(self, dd, _pspec) -> None:
        """Bascule instantanément l'interface français ⇄ anglais."""
        if getattr(self, "_syncing", False):
            return
        idx = dd.get_selected()
        setting = ("auto", "fr", "en")[idx if 0 <= idx <= 2 else 0]
        if setting == str(self.cfg.get("language") or "auto"):
            return
        self.cfg["language"] = setting
        set_language(resolve_language(setting))
        # textes statiques de la fenêtre (et de l'écran de diffusion)
        translate_tree(self)
        if self._projector is not None:
            self._translate_projector()
        # textes dynamiques : tout ce qui se rafraîchit périodiquement
        self._refresh_transport(force=True)
        self._refresh_framing_info()
        self._refresh_audio_labels()
        self._refresh_advice()
        self._refresh_audio_advice()
        self._refresh_monitor_info()
        if self.device is not None:
            # ré-afficher la fiche du dongle dans la nouvelle langue
            self._select_device(self.device, prefer_cfg=True, refresh_combos=False)
        self.refresh_diagnostic()
        self._set_status("Langue changée. Language switched.")

    def _translate_projector(self) -> None:
        if self._projector is None:
            return
        translate_tree(self._projector)

    def _on_record_toggled(self, btn) -> None:
        if self._syncing_record:
            return
        if btn.get_active():
            path = default_record_path()
            if self.engine.start_recording(path):
                self._set_status(f"Enregistrement en cours → {path}")
            else:
                self._syncing_record = True
                try:
                    btn.set_active(False)
                finally:
                    self._syncing_record = False
                self._set_status("Impossible de démarrer l'enregistrement (flux actif et éléments GStreamer requis).")
        else:
            path = self.engine.stop_recording()
            if path:
                size = os.path.getsize(path) if os.path.exists(path) else 0
                self._set_status(f"Enregistrement terminé : {path} ({size / 1_000_000:.1f} Mo).")

    def _on_record_done(self, path: str) -> None:
        """Appelé quand le moteur finalise le fichier (bouton, arrêt du flux, reconnexion)."""
        self._syncing_record = True
        try:
            self.btn_record.set_active(False)
        finally:
            self._syncing_record = False
        self.btn_record.remove_css_class("recording")
        try:
            size = os.path.getsize(path) if os.path.exists(path) else 0
            if size:
                self._set_status(f"Enregistrement enregistré : {path} ({size / 1_000_000:.1f} Mo).")
        except Exception:
            pass

    def _refresh_record_button(self) -> None:
        running = (self._user_playing or self.engine.running) and not self._recovering
        self.btn_record.set_sensitive(running and self.engine.can_record() and self.engine.rec_vvalve is not None)
        if not self.engine.can_record():
            self.btn_record.set_tooltip_text(
                "Enregistrement indisponible : installez gstreamer1-plugins-good "
                "(matroskamux, vorbisenc) et rechargez l'application.")
        if self.engine.recording:
            self.btn_record.set_label(tr("■ Arrêter l'enregistrement ({})").format(self._rec_time_text()))
            self.btn_record.add_css_class("recording")
        else:
            self.btn_record.set_label(tr("● Enregistrer"))
            self.btn_record.remove_css_class("recording")

    def _rec_time_text(self) -> str:
        secs = int(self.engine.record_elapsed)
        return f"{secs // 60:02d}:{secs % 60:02d}"

    def _on_apply_clicked(self, *_args) -> None:
        self.save_config_now()
        if self._user_playing or self.engine.running:
            self.stop_stream()
        self.start_stream()
        if self._projector is not None and not self.engine.running:
            pass

    def _on_engine_state(self, state: str) -> None:
        self._refresh_transport()
        self._refresh_diagnostic_if_visible()

    def _on_paintable(self, paintable) -> None:
        self.preview.set_paintable(paintable)
        if self._projector is not None:
            self._projector.set_paintable(paintable)

    def _on_engine_level(self, rms: list[float], peak: list[float]) -> None:
        if not self._user_playing:
            return
        self._last_level_at = time.monotonic()
        self.meter.set_level(rms, peak)
        # suivi de la crête d'entrée (dBFS) pour « Optimiser le gain »
        try:
            p = float(max(peak)) if peak else -99.0
            if p == p:
                self._input_peak_db = max(self._input_peak_db or -99.0, max(-99.0, min(0.0, p)))
        except Exception:
            pass
        try:
            # valeurs déjà en dBFS (élément GStreamer « level »)
            r = float(max(rms)) if rms else -99.0
            p = float(max(peak)) if peak else -99.0
            if r != r:
                r = -99.0
            if p != p:
                p = -99.0
            r = max(-99.0, min(0.0, r))
            p = max(-99.0, min(0.0, p))
            self.lbl_level_db.set_label(tr("RMS {} dBFS · crête {} dBFS").format(_fr(r), _fr(p)))
        except Exception:
            pass

    def _on_engine_stats(self, stats: dict) -> None:
        if not self._user_playing:
            return
        state = stats.get("state", "")
        # Taille réelle de la source
        w, h = int(stats.get("width") or 0), int(stats.get("height") or 0)
        if w > 0 and h > 0:
            self._set_source_size_soft(w, h)
        # Rendu des informations de transport
        self._refresh_transport(stats=stats)
        # VU-mètre au repos sans message de niveau
        if state == "playing" and self._last_level_at and (time.monotonic() - self._last_level_at) > 1.2:
            self.meter.reset()
            self.lbl_level_db.set_label(tr("−∞ dBFS (aucun signal)"))
            self._last_level_at = 0.0
        # Chien de garde : plus aucune image
        if state == "playing" and stats.get("frame_age", 0.0) > 4.0 and not self._stall_reported:
            self._stall_reported = True
            if self._last_level_at == 0.0:
                self.meter.reset()
            if self.chk_demo.get_active():
                self._set_status("La mire de démonstration ne produit plus d'images.")
            else:
                self._begin_recovery("plus aucune image reçue depuis 4 s")
        elif state == "playing" and stats.get("frames", 0) > 0:
            self._stall_reported = False

    def _on_engine_error(self, scope: str, message: str) -> None:
        if not self._user_playing:
            return
        if scope == "audio":
            if self._audio_failed:
                return
            self._audio_failed = True
            self._set_status(f"Audio indisponible : {message} — la vidéo continue.")
            self._refresh_transport()
            return
        if self.chk_demo.get_active():
            self._set_status(f"Erreur du pipeline de démonstration : {message}")
            return
        self._begin_recovery(message)

    # ------------------------------------------------------------------ reconnexion automatique
    def _begin_recovery(self, reason: str) -> None:
        if not self._user_playing or self._recovering:
            return
        if not self.chk_recovery.get_active():
            self._set_status(f"Flux interrompu : {reason}. Reconnexion automatique désactivée.")
            self._user_playing = False
            GLib.idle_add(lambda: (self.stop_stream(f"Flux interrompu : {reason}."), False)[1])
            return
        self._recovering = True
        self._recover_scheduled = False
        self._set_status(f"Flux interrompu ({reason}) — reconnexion automatique en cours…")
        GLib.idle_add(self._stop_for_recovery)

    def _stop_for_recovery(self) -> bool:
        if not self._user_playing or not self._recovering:
            return False
        self.engine.stop()
        self.meter.reset()
        self.lbl_level_db.set_label("−∞ dBFS")
        self._refresh_transport(force=True)
        self._schedule_recover_attempt(400)
        return False

    def _schedule_recover_attempt(self, ms: int) -> None:
        if self._recover_id:
            try:
                GLib.source_remove(self._recover_id)
            except Exception:
                pass
        self._recover_id = GLib.timeout_add(ms, self._recover_attempt)

    def _recover_attempt(self) -> bool:
        self._recover_id = 0
        if not self._user_playing or not self._recovering:
            return False
        sig = self._source_signature()
        devs = self.devices
        if sig != self._last_sig or not self.devices:
            self._last_sig = sig
            devs = scan_devices()
            if devs:
                self._set_devices_quiet(devs)
        key = self.cfg.get("device_key") or ""
        dev = find_matching_device(devs, key, None)
        if dev is None and len(devs) == 1 and not key:
            dev = devs[0]
        if dev is not None:
            self._recovering = False
            self.device = dev
            self._update_source_size_from_mode()
            self._set_status(f"Dongle retrouvé sur {dev.path} — redémarrage du flux.")
            spec_ok = self.start_stream()
            if spec_ok:
                return False
            self._recovering = True
        self._recover_id = GLib.timeout_add(1000, self._recover_attempt)
        return False

    def _set_devices_quiet(self, devs: list[VideoDevice]) -> None:
        """Met à jour la liste des périphériques sans perturber la sélection en cours."""
        self.devices = list(devs)
        self._combo_devices = list(devs)
        labels = [f"{d.display_name} · {d.usb_label} · {d.speed_label}" for d in devs] or ["Aucun dongle de capture détecté"]
        key = self.device.key if self.device is not None else (self.cfg.get("device_key") or "")
        idx = 0
        for i, d in enumerate(devs):
            if key and d.key == key:
                idx = i
                break
        self._syncing = True
        try:
            _set_dd(self.dd_device, labels, idx)
            self.dd_device.set_sensitive(bool(devs) and not self.chk_demo.get_active())
        finally:
            self._syncing = False
        self._refresh_diagnostic_if_visible()

    def _poll_devices(self) -> bool:
        sig = self._source_signature()
        if sig != self._last_sig:
            self._last_sig = sig
            devs = scan_devices()
            if self._recovering:
                # la tentative de reconnexion s'en charge
                pass
            elif self._user_playing and not self.chk_demo.get_active():
                # débranchement pendant la lecture : laisser le chien de garde/erreur réagir
                self._set_devices_quiet(devs)
            else:
                self._set_devices(devs)
                self._refresh_advice()
                self._update_source_size_from_mode()
                self._refresh_transport(force=True)
                self._refresh_diagnostic_if_visible()
        return True

    # ------------------------------------------------------------------ état affiché
    def _refresh_transport(self, force: bool = False, stats: dict | None = None) -> None:
        base_state = self.engine.state
        if self._recovering:
            pill_text, pill_css = tr("RECONNEXION…"), "pill-warn"
            btn_text, btn_css = tr("Annuler"), "stop"
            info = tr("Recherche du dongle de capture…")
        elif self._user_playing or self.engine.running:
            if base_state == "playing":
                pill_text, pill_css = tr("● EN DIRECT"), "pill-ok"
                info = self._format_live_info(stats)
            else:
                pill_text, pill_css = tr("CONNEXION…"), "pill-warn"
                info = tr("Initialisation du flux…")
            btn_text, btn_css = tr("Arrêter"), "stop"
        else:
            pill_text, pill_css = tr("ARRÊTÉ"), "pill-off"
            btn_text, btn_css = tr("Démarrer"), "suggested-action"
            info = self._format_idle_info()

        _pill(self.lbl_pill, pill_text, pill_css)
        self.btn_play.set_label(btn_text)
        if btn_css == "stop":
            self.btn_play.remove_css_class("suggested-action")
            self.btn_play.add_css_class("stop")
        else:
            self.btn_play.remove_css_class("stop")
            self.btn_play.add_css_class("suggested-action")
        self._refresh_record_button()

        # pendant la connexion, on garde l'info du mode ; en direct, les stats
        if info and info != self._last_info_text:
            self._last_info_text = info
            self.lbl_transport_info.set_label(info)
        if self._projector is not None:
            self._projector.set_status(f"{pill_text} · {info}")

    def _format_idle_info(self) -> str:
        if self.chk_demo.get_active():
            return tr("Mire de démonstration · 1280×720 · 30 i/s")
        mode = self.current_mode()
        if mode is None:
            if self.device is None:
                return tr("Aucun dongle détecté")
            return tr("Aucun mode sélectionné")
        return tr("{} · {}×{} · {}/{} i/s").format(mode['fourcc'], mode['width'], mode['height'], mode['fps_num'], mode['fps_den'])

    def _format_live_info(self, stats: dict | None) -> str:
        info = self._live_info_base(stats)
        if self.engine.recording:
            info += f" · ● REC {self._rec_time_text()}"
        return info

    def _live_info_base(self, stats: dict | None) -> str:
        if self.chk_demo.get_active():
            w, h = DEMO_SIZE
            return tr("Démo · {}×{} · 30 i/s cible").format(w, h)
        mode = self.current_mode() or {}
        w = int(mode.get("width") or 0)
        h = int(mode.get("height") or 0)
        if stats:
            if stats.get("width"):
                w, h = int(stats["width"]), int(stats["height"])
            fps = float(stats.get("fps") or 0.0)
            target = float(mode.get("fps_num") or 0) / float(mode.get("fps_den") or 1) if mode else 0.0
            fourcc = mode.get("fourcc", "")
            suffix = tr(" + son") if stats.get("audio_present") and self.chk_audio.get_active() else ""
            return tr("{} {}×{} · {:.1f}/{} i/s{}").format(fourcc, w, h, fps, round(target), suffix).replace(".", ",")
        return self._format_idle_info()

    # ================================================================== DIAGNOSTIC (UI)
    def _on_tab_changed(self, *_args) -> None:
        name = self.stack.get_visible_child_name() or "source"
        if name in TAB_NAMES:
            self.cfg["tab"] = TAB_NAMES.index(name)
        if name == "diagnostic":
            self.refresh_diagnostic()

    @staticmethod
    def _gst_version() -> str:
        try:
            from .engine import Gst
            return ".".join(str(x) for x in Gst.version())
        except Exception:
            return "?"

    def _refresh_diagnostic_if_visible(self) -> None:
        if self.stack.get_visible_child_name() == "diagnostic" and not self._qa_busy:
            self.refresh_diagnostic()

    def _diag_card(self, title: str, lines: list[tuple[str, str]]) -> Gtk.Box:
        card = _card("info")
        card.set_margin_bottom(2)
        card.append(_label(title, "mid-value"))
        if not lines:
            lines = [("—", "")]
        for key, value in lines:
            row = _row(spacing=6, hexpand=True)
            k = _label(key, "dim")
            k.set_size_request(96, -1)
            k.set_valign(Gtk.Align.START)
            v = _label(value, wrap=True, selectable=True)
            v.set_hexpand(True)
            row.append(k)
            row.append(v)
            card.append(row)
        return card

    def refresh_diagnostic(self) -> None:
        if not hasattr(self, "diag_box"):
            return
        child = self.diag_box.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self.diag_box.remove(child)
            child = nxt

        eng = self.engine
        st = getattr(eng, "state", "idle")
        frames = getattr(eng, "frames", 0)
        fps = getattr(eng, "fps", 0.0)
        caps = getattr(eng, "caps", {}) or {}
        state_txt = tr({"idle": "arrêté", "connecting": "connexion…", "playing": "en lecture"}.get(st, st))
        if self._recovering:
            state_txt = tr("reconnexion automatique…")
        self.diag_box.append(self._diag_card(tr("FLUX GSTREAMER"), [
            (tr("État"), state_txt),
            (tr("Images"), tr("{} · {} i/s mesurés").format(frames, _fr(fps))),
            (tr("Résolution"), tr("{}×{} · format décodé {}").format(caps.get('width') or '—', caps.get('height') or '—', caps.get('format') or '—')),
            (tr("Audio"), (tr("présent") if eng.audio_present else tr("aucun")) + tr(" · échec={}",).format(self._audio_failed)),
            (tr("Latence"), tr("file 2 images · tampons audio 200 ms") if self.chk_lowlatency.get_active() else tr("file 2 images · tampons audio par défaut")),
        ]))

        if self.chk_demo.get_active():
            self.diag_box.append(self._diag_card(tr("SOURCE"), [
                (tr("Mode"), tr("démonstration (mire SMPTE 1280×720 @ 30 i/s + tonalité 330 Hz)")),
            ]))
        elif self.device is None:
            self.diag_box.append(self._diag_card(tr("PÉRIPHÉRIQUE V4L2"), [(tr("État"), tr("aucun dongle de capture détecté"))]))
        else:
            d = self.device
            fmts = ", ".join(f"{f.fourcc}({len(f.sizes)})" for f in d.supported_formats()) or tr("aucun")
            mode = self.current_mode()
            mode_txt = tr("{} {}×{} @ {}/{}").format(mode['fourcc'], mode['width'], mode['height'], mode['fps_num'], mode['fps_den']) if mode else "—"
            lines = [
                (tr("Chemin"), d.path),
                (tr("Nom"), d.display_name),
                (tr("Pilote"), tr("{} · carte {} · bus {}").format(d.driver or '?', d.card or '?', d.bus_info or '?')),
                (tr("USB"), tr("{} · {}").format(d.usb_label, d.speed_label) + (tr(" · série {}").format(d.usb_serial) if d.usb_serial else "")),
                (tr("Identité"), d.key),
                (tr("Formats"), fmts),
                (tr("Mode"), mode_txt),
            ]
            if d.error:
                lines.append((tr("Erreur"), d.error))
            self.diag_box.append(self._diag_card(tr("PÉRIPHÉRIQUE V4L2"), lines))

        self.diag_box.append(self._diag_card(tr("AUDIO (PIPEWIRE / PULSEAUDIO)"), [
            (tr("Source"), (self._audio_source_desc() or '—') + (f" ({self.selected_audio_source()})" if self.selected_audio_source() else "")),
            (tr("Sortie"), f"{self._audio_sink_desc()}"),
            (tr("Écoute"), tr("active") if self.sw_monitor.get_active() else tr("muette (Monitor Off)")),
            (tr("Volume"), self.lbl_volume.get_label()),
            (tr("Délai A/V"), f"{int(self.spin_delay.get_value()):+d} ms"),
            (tr("Détecté"), tr("{} source(s), {} sortie(s)").format(len(self.sources), len(self.sinks))),
        ]))

        miss = missing_elements()
        self.diag_box.append(self._diag_card(tr("GSTREAMER"), [
            (tr("Version"), self._gst_version()),
            (tr("Éléments"), tr("tous présents ✔") if not miss else tr("manquants : ") + ", ".join(miss)),
            (tr("Sortie vidéo"), tr("gtk4paintablesink (GdkPaintable partagé aperçu / plein écran)")),
        ]))

        ents = []
        for s in self.sources:
            ents.append((tr("source"), s.description + (" [USB]" if (s.bus or "").lower() == "usb" else "")))
        for s in self.sinks:
            ents.append((tr("sortie"), s.description))
        self.diag_box.append(self._diag_card(tr("ENTRÉES / SORTIES AUDIO"), ents if ents else [("—", tr("pactl indisponible ou aucun périphérique"))]))

        mons = []
        for i, m in enumerate(self.monitors):
            g = m.get_geometry()
            conn = self._monitor_connectors[i] if i < len(self._monitor_connectors) else ""
            mons.append((tr("écran {}").format(i + 1), tr("{} · {}×{} à ({},{})").format(conn or '?', g.width, g.height, g.x, g.y)))
        self.diag_box.append(self._diag_card(tr("ÉCRANS"), mons or [("—", tr("aucun écran détecté"))]))

    # ================================================================== PROJECTEUR
    def _on_projector_clicked(self, *_args) -> None:
        self.toggle_projector()

    def toggle_projector(self) -> None:
        if self._projector is not None:
            self._projector.close()
            return
        self.open_projector()

    def open_projector(self) -> None:
        if self._projector is not None:
            return
        if not self._user_playing and not self.engine.running:
            if not self.start_stream():
                return
        monitor = self._selected_monitor()
        proj = ProjectorWindow(self.app, self.framing_state, on_closed=self._on_projector_closed)
        self._projector = proj
        proj.set_paintable(self.engine.paintable)
        proj.set_status(f"{self.lbl_pill.get_label()} · {self._last_info_text}")
        if monitor is not None:
            proj.open_on(monitor)
        else:
            # pas d'écran ciblé : plein écran sur l'écran courant, avec la même
            # barre auto-masquée que open_on (sinon la barre resterait affichée)
            proj.open_on(None)
        self.btn_projector.set_label("Fermer l'écran")
        self._set_status("Diffusion plein écran ouverte — Échap ou F11 pour revenir à la fenêtre.")

    def _on_projector_closed(self) -> None:
        self._projector = None
        self.btn_projector.set_label("Écran de diffusion")
        if self._user_playing or self.engine.running:
            self._set_status("Diffusion plein écran fermée — le flux continue dans l'aperçu.")

    # ================================================================== CONFIGURATION
    def collect_config(self) -> dict:
        cfg = dict(self.cfg)
        cfg["demo"] = bool(self.chk_demo.get_active())
        cfg["device_key"] = self.device.key if self.device is not None else ""
        mode = self.current_mode()
        if mode is not None:
            cfg["mode"] = mode
        cfg["framing"] = self.framing_state.value.to_dict()
        cfg["audio_enabled"] = bool(self.chk_audio.get_active())
        cfg["audio_source"] = self.selected_audio_source() or ""
        cfg["audio_sink"] = self.selected_audio_sink() or ""
        cfg["audio_monitor"] = bool(self.sw_monitor.get_active())
        cfg["volume"] = round(float(self.scale_volume.get_value()) / 100.0, 3)
        cfg["audio_delay_ms"] = int(self.spin_delay.get_value())
        cfg["language"] = self.cfg.get("language", "auto")
        cfg["auto_recovery"] = bool(self.chk_recovery.get_active())
        cfg["low_latency"] = bool(self.chk_lowlatency.get_active())
        cfg["monitor"] = self.cfg.get("monitor", "")
        cfg["tab"] = TAB_NAMES.index(self.stack.get_visible_child_name()) if self.stack.get_visible_child_name() in TAB_NAMES else 0
        if not self.is_maximized() and not self.is_fullscreen():
            w, h = self.get_width(), self.get_height()
            if w > 200 and h > 200:
                cfg["window_width"], cfg["window_height"] = w, h
        return cfg

    def save_config_now(self) -> bool:
        self.cfg = self.collect_config()
        ok = save_config(self.cfg, self.cfg_path)
        if ok:
            self._set_status(f"Configuration enregistrée ({self.cfg_path or os.path.expanduser('~/.config/hdmicast/config.json')}).")
        else:
            self._set_status("Impossible d'enregistrer la configuration.")
        return ok

    # ================================================================== CAPTURES
    def snapshot_to(self, path: str, widget: Gtk.Widget | None = None) -> bool:
        ok = capture_widget_png(widget or self, path)
        if ok:
            self._set_status(f"Capture enregistrée : {path}")
        else:
            self._set_status(f"Échec de la capture PNG : {path}")
        return ok

    def snapshot_async(self, path: str, widget: Gtk.Widget | None = None, tries: int = 14,
                       quiet: bool = False, on_done=None) -> None:
        """Capture PNG robuste : réessaie tant que la fenêtre a un rendu en attente.

        Gtk.WidgetPaintable ne produit aucun nœud tant qu'une invalidation de
        disposition est en cours (changement d'onglet, redimensionnement) ; quelques
        tentatives espacées de 140 ms suffisent.
        """
        left = [int(tries)]

        def attempt():
            if capture_widget_png(widget or self, path):
                if not quiet:
                    self._set_status(f"Capture enregistrée : {path}")
                if on_done is not None:
                    on_done(True)
                return False
            if left[0] > 0:
                # Gtk.WidgetPaintable fige le dernier nœud rendu du widget : si rien
                # n'a été redessiné depuis sa création (onglet inchangé, fenêtre
                # jugée à jour), il est vide. On force un nouveau rendu avant de
                # réessayer.
                (widget or self).queue_draw()
                left[0] -= 1
                return True
            if not quiet:
                self._set_status(f"Échec de la capture PNG : {path}")
            if on_done is not None:
                on_done(False)
            return False

        GLib.timeout_add(140, attempt)

    def _on_snapshot_clicked(self, *_args) -> None:
        self.take_snapshot_default()

    def take_snapshot_default(self) -> None:
        base = os.path.join(os.path.expanduser("~"), "Images")
        if not os.path.isdir(base):
            base = os.path.expanduser("~")
        path = os.path.join(base, time.strftime("hdmi-cast-%Y%m%d-%H%M%S.png"))
        self.snapshot_async(path)

    # ================================================================== RACCOURCIS
    def _install_shortcuts(self) -> None:
        keys = Gtk.EventControllerKey.new()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._on_key_pressed)
        self.add_controller(keys)

    def _on_key_pressed(self, controller, keyval, keycode, state) -> bool:
        ctrl = bool(state & Gdk.ModifierType.CONTROL_MASK)
        shift = bool(state & Gdk.ModifierType.SHIFT_MASK)
        name = Gdk.keyval_name(keyval) or ""
        if keyval == Gdk.KEY_F1:
            self._on_about()
            return True
        if keyval == Gdk.KEY_F11:
            self.toggle_projector()
            return True
        if keyval == Gdk.KEY_Escape:
            if self._projector is not None:
                self._projector.close()
                return True
            return False
        if keyval == Gdk.KEY_F5:
            self._on_play_clicked()
            return True
        if ctrl:
            low = name.lower()
            if low == "p":
                self.take_snapshot_default()
                return True
            if low == "s":
                self.save_config_now()
                return True
            if low == "m":
                self.sw_monitor.set_active(not self.sw_monitor.get_active())
                self._set_status("Écoute audio " + ("activée." if self.sw_monitor.get_active() else "désactivée (muet)."))
                return True
            if low == "g":
                self.chk_guides.set_active(not self.chk_guides.get_active())
                return True
            if low == "r":
                self.framing_state.set(self.framing_state.value.reset_all())
                self._set_status("Cadrage réinitialisé.")
                return True
            if low in ("0", "kp_0", "kp_insert"):
                self.framing_state.update(zoom=1.0, offset_x=0.0, offset_y=0.0)
                return True
            if low in ("plus", "equal", "kp_add"):
                self.framing_state.mutate(lambda f: f.zoomed_by(1.12))
                return True
            if low in ("minus", "kp_subtract"):
                self.framing_state.mutate(lambda f: f.zoomed_by(1 / 1.12))
                return True
            if low == "o" and shift:
                return False
            return False
        if keyval in (Gdk.KEY_plus, Gdk.KEY_KP_Add) and self.scale_zoom.has_focus():
            return False
        return False

    # ================================================================== À PROPOS
    def _on_about(self, *_args) -> None:
        dlg = Gtk.AboutDialog(transient_for=self, modal=True)
        dlg.set_program_name("HDMI Cast")
        dlg.set_version(__version__)
        dlg.set_logo_icon_name("video-display-symbolic")
        dlg.set_comments(
            tr("Diffusion d'une clé HDMI (Firestick) branchée sur un dongle de capture USB, "
               "avec cadrage, gestion du son et plein écran sur l'écran HDMI.")
            + "\n\n"
            + tr("Raccourcis clavier :\n"
                 "F5 : démarrer / arrêter le flux\n"
                 "F11 : ouvrir / fermer l'écran de diffusion (Échap pour quitter le plein écran)\n"
                 "Ctrl+P : capture d'écran PNG\n"
                 "Ctrl+M : couper / rétablir l'écoute audio\n"
                 "Ctrl+G : afficher / masquer les guides\n"
                 "Ctrl+0 : recentrer (zoom 100 %) · Ctrl+Plus / Ctrl+Moins : zoom\n"
                 "Ctrl+R : réinitialiser tout le cadrage\n"
                 "Ctrl+S : enregistrer la configuration")
        )
        dlg.connect("response", lambda d, _r: d.close())
        dlg.present()

    # ================================================================== FERMETURE
    def _on_close_request(self, *_args) -> bool:
        self.cfg = self.collect_config()
        save_config(self.cfg, self.cfg_path)
        try:
            self._user_playing = False
            self._cancel_recovery()
            self._idle_inhibitor.deactivate()
            if self._projector is not None:
                self._projector.close()
            self.engine.stop()
        except Exception:
            pass
        if self._poll_id:
            try:
                GLib.source_remove(self._poll_id)
            except Exception:
                pass
            self._poll_id = 0
        return False


__all__ = ["MainWindow", "capture_widget_png", "DEMO_SIZE", "TAB_NAMES"]
