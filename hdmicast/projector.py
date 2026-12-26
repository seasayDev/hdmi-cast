"""Fenêtre de diffusion plein écran (le « projecteur » d'OBS) sur l'écran HDMI."""
from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")

from gi.repository import Gdk, GLib, Gtk  # noqa: E402

from .framing import FramingState  # noqa: E402
from .i18n import tr  # noqa: E402
from .video_widget import FramedVideo  # noqa: E402


class ProjectorWindow(Gtk.Window):
    """Fenêtre sans décoration, plein écran sur un Gdk.Monitor choisi.

    Elle partage le même FramingState et le même Gdk.Paintable que l'aperçu :
    le cadrage réglé dans la fenêtre principale s'y applique instantanément,
    sans redémarrer le pipeline GStreamer.
    """

    def __init__(self, app, state: FramingState, on_closed=None):
        super().__init__(application=app)
        self._state = state
        self._on_closed = on_closed
        self._bar_timeout_id = 0
        self._bar_visible = True
        self._wake_anchor: tuple[float, float] | None = None

        self.add_css_class("projector-window")
        self.set_title(tr("HDMI Cast — Diffusion"))
        self.set_decorated(False)

        overlay = Gtk.Overlay()
        self.video = FramedVideo(state, interactive=False)
        self.video.set_hexpand(True)
        self.video.set_vexpand(True)
        overlay.set_child(self.video)

        # Barre d'information superposée, masquée automatiquement
        self.bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.bar.add_css_class("projector-bar")
        self.bar.set_halign(Gtk.Align.FILL)
        self.bar.set_valign(Gtk.Align.START)
        title = Gtk.Label.new(tr("HDMI Cast · Diffusion"))
        title.add_css_class("app-title")
        self._status_label = Gtk.Label.new(tr("Prêt"))
        self._status_label.set_hexpand(True)
        self._status_label.set_xalign(0.0)
        self._status_label.set_ellipsize(3)  # Pango.EllipsizeMode.END
        hint = Gtk.Label.new(tr("Échap : quitter · F11 : revenir à la fenêtre"))
        hint.add_css_class("dim")
        btn_close = Gtk.Button.new_with_label(tr("Quitter"))
        btn_close.connect("clicked", lambda *_: self.close())
        for w in (title, self._status_label, hint, btn_close):
            self.bar.append(w)
        overlay.add_overlay(self.bar)

        self.set_child(overlay)

        motion = Gtk.EventControllerMotion.new()
        motion.connect("motion", self._on_motion)
        self.add_controller(motion)

        click = Gtk.GestureClick.new()
        click.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        click.connect("pressed", lambda *_: self._wake_bar())
        self.add_controller(click)

        keys = Gtk.EventControllerKey.new()
        keys.connect("key-pressed", self._on_key)
        self.add_controller(keys)

        self.connect("close-request", self._on_close_request)

    # ------------------------------------------------------------------ API
    def set_paintable(self, paintable) -> None:
        self.video.set_paintable(paintable)

    def set_status(self, text: str) -> None:
        self._status_label.set_label(text)

    def open_on(self, monitor) -> None:
        if monitor is not None:
            try:
                self.fullscreen_on_monitor(monitor)
            except Exception:
                self.fullscreen()
        else:
            self.fullscreen()
        self.present()
        self._show_bar()
        self._schedule_hide_bar()

    # ------------------------------------------------------------------ barre auto-masquée
    def _show_bar(self) -> None:
        if not self._bar_visible:
            self._bar_visible = True
            self.bar.set_visible(True)
            try:
                self.set_cursor_from_name("default")
            except Exception:
                pass

    def _wake_bar(self, x: float | None = None, y: float | None = None) -> None:
        """Réaffiche la barre (clic, touche, déplacement net) et relance le masquage."""
        self._show_bar()
        self._schedule_hide_bar()
        # sans coordonnées (clic, touche) : l'ancre est réinitialisée, le premier
        # mouvement suivant se contente de re-positionner le point de référence
        self._wake_anchor = (x, y) if (x is not None and y is not None) else None

    def _schedule_hide_bar(self, delay_ms: int = 3200) -> None:
        if self._bar_timeout_id:
            try:
                GLib.source_remove(self._bar_timeout_id)
            except Exception:
                pass
        self._bar_timeout_id = GLib.timeout_add(delay_ms, self._hide_bar)

    def _hide_bar(self) -> bool:
        self._bar_timeout_id = 0
        # l'ancre de la zone morte est réinitialisée : le prochain mouvement
        # re-positionne le point de référence sans réveiller la barre
        self._wake_anchor = None
        if self._bar_visible:
            self._bar_visible = False
            self.bar.set_visible(False)
            try:
                self.set_cursor_from_name("none")
            except Exception:
                pass
        return False

    def _on_motion(self, controller, x, y) -> None:
        """Réaffiche la barre seulement pour un vrai déplacement du pointeur.

        Un pointeur qui frémit sur place (paume sur le pavé tactile, souris posée
        sur une surface inégale) génère des micro-événements de mouvement en
        continu ; sans filtre, ils maintiendraient la barre affichée en
        permanence. Zone morte : 8 px autour du point de référence.
        """
        if self._wake_anchor is None:
            # premier événement après masquage ou clic : ancrer sans réveiller
            self._wake_anchor = (x, y)
            return
        ax, ay = self._wake_anchor
        if abs(x - ax) + abs(y - ay) >= 8.0:
            self._wake_bar(x, y)

    def _on_key(self, controller, keyval, keycode, state) -> bool:
        if keyval == Gdk.KEY_Escape:
            self.close()
            return True
        if keyval == Gdk.KEY_F11:
            self.close()
            return True
        # toute autre touche révèle la barre (et la recache après inactivité)
        self._wake_bar()
        if keyval in (Gdk.KEY_F5,):
            return False
        return False

    def _on_close_request(self, *_args) -> bool:
        if self._bar_timeout_id:
            try:
                GLib.source_remove(self._bar_timeout_id)
            except Exception:
                pass
            self._bar_timeout_id = 0
        try:
            self.video.set_paintable(None)
        except Exception:
            pass
        if self._on_closed is not None:
            GLib.idle_add(lambda: (self._on_closed(), False)[1])
        return False


__all__ = ["ProjectorWindow"]
