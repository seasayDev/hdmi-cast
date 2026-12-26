"""Petits widgets complémentaires : VU-mètre audio et boîtes de dialogue."""
from __future__ import annotations

import math

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Graphene", "1.0")

from gi.repository import Gdk, Graphene, Gtk  # noqa: E402

DB_MIN = -60.0
DB_MAX = 0.0


def db_to_fraction(db: float, db_min: float = DB_MIN) -> float:
    if db <= db_min:
        return 0.0
    if db >= DB_MAX:
        return 1.0
    return (db - db_min) / (DB_MAX - db_min)


class LevelMeter(Gtk.Widget):
    """VU-mètre stéréo (deux barres horizontales alimentées par le bus GStreamer)."""

    def __init__(self, channels: int = 2):
        super().__init__()
        self._channels = channels
        self._rms: list[float] = [DB_MIN] * channels
        self._peak: list[float] = [DB_MIN] * channels
        self._hold: list[float] = [DB_MIN] * channels
        self._hold_frames: list[int] = [0] * channels
        self.set_hexpand(True)
        self.set_size_request(160, channels * 16 + 4)

    def set_channels(self, n: int) -> None:
        n = max(1, min(8, int(n)))
        if n != self._channels:
            self._channels = n
            self._rms = [DB_MIN] * n
            self._peak = [DB_MIN] * n
            self._hold = [DB_MIN] * n
            self._hold_frames = [0] * n
            self.set_size_request(160, n * 16 + 4)
            self.queue_draw()

    def reset(self) -> None:
        n = self._channels
        self._rms = [DB_MIN] * n
        self._peak = [DB_MIN] * n
        self._hold = [DB_MIN] * n
        self._hold_frames = [0] * n
        self.queue_draw()

    def set_level(self, rms: list[float], peak: list[float]) -> None:
        if not rms:
            return
        n = len(rms)
        if n != self._channels:
            self.set_channels(n)
        for i in range(n):
            # GStreamer (level) publie rms/peak déjà en décibels (dBFS) depuis 1.22+
            try:
                r = float(rms[i])
            except Exception:
                r = DB_MIN
            try:
                p = float(peak[i])
            except Exception:
                p = DB_MIN
            if r != r:  # NaN
                r = DB_MIN
            if p != p:
                p = DB_MIN
            self._rms[i] = max(DB_MIN, min(DB_MAX, r))
            self._peak[i] = max(DB_MIN, min(DB_MAX, p))
            if self._peak[i] >= self._hold[i] or self._hold_frames[i] <= 0:
                self._hold[i] = self._peak[i]
                self._hold_frames[i] = 18
            else:
                self._hold_frames[i] -= 1
                self._hold[i] = max(self._rms[i], self._hold[i] - 0.8)
        self.queue_draw()

    @property
    def levels_db(self) -> tuple[list[float], list[float]]:
        return list(self._rms), list(self._peak)

    def do_snapshot(self, snapshot: Gtk.Snapshot) -> None:
        w, h = self.get_width(), self.get_height()
        if w <= 0 or h <= 0:
            return
        cr = snapshot.append_cairo(Graphene.Rect().init(0, 0, w, h))
        n = self._channels
        bar_h = 10.0
        gap = 6.0
        total = n * bar_h + (n - 1) * gap
        y0 = (h - total) / 2.0
        # fond
        cr.set_source_rgba(0.043, 0.051, 0.067, 1.0)
        self._round_rect(cr, 0, 0, w, h, 6)
        cr.fill()
        for i in range(n):
            y = y0 + i * (bar_h + gap)
            x0, x1 = 1.0, w - 1.0
            bw = x1 - x0
            cr.set_source_rgba(0.13, 0.16, 0.21, 1.0)
            self._round_rect(cr, x0, y, bw, bar_h, 3)
            cr.fill()
            # barre RMS avec dégradé vert → jaune → rouge
            frac = db_to_fraction(self._rms[i])
            fw = bw * frac
            if fw > 0.5:
                cr.save()
                self._round_rect(cr, x0, y, max(fw, 2.0), bar_h, 3)
                cr.clip()
                grad = __import__("cairo").LinearGradient(x0, 0, x1, 0)
                grad.add_color_stop_rgb(0.0, 0.16, 0.80, 0.45)
                grad.add_color_stop_rgb(0.55, 0.55, 0.85, 0.30)
                grad.add_color_stop_rgb(0.80, 1.0, 0.80, 0.25)
                grad.add_color_stop_rgb(1.0, 1.0, 0.32, 0.28)
                cr.set_source(grad)
                cr.rectangle(x0, y, fw, bar_h)
                cr.fill()
                cr.restore()
            # tenue de crête
            hold = db_to_fraction(self._hold[i])
            hx = x0 + bw * hold
            if hold > 0.002:
                cr.set_source_rgba(1.0, 0.93, 0.75, 0.95)
                cr.rectangle(max(x0, hx - 1.5), y, 2.0, bar_h)
                cr.fill()
            # graduations -48 -24 -12 -6 -3
            cr.set_source_rgba(0, 0, 0, 0.35)
            for db in (-48, -24, -12, -6, -3):
                gx = x0 + bw * db_to_fraction(db)
                cr.rectangle(gx, y, 1.0, bar_h)
                cr.fill()

    @staticmethod
    def _round_rect(cr, x, y, w, h, r) -> None:
        r = min(r, w / 2.0, h / 2.0)
        cr.new_sub_path()
        cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
        cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
        cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
        cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
        cr.close_path()


__all__ = ["LevelMeter", "db_to_fraction", "DB_MIN", "DB_MAX"]
