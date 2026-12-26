"""Widget d'affichage vidéo avec cadrage : recadrage, zoom, position, rotation, guides.

Le même widget sert à l'aperçu (interactif : glisser pour déplacer, molette pour
zoomer, outil « Recadrer » pour tirer les bords) et à la fenêtre de diffusion
plein écran (non interactif, sans guides).
"""
from __future__ import annotations

import math
from dataclasses import replace
from typing import Optional

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gsk", "4.0")
gi.require_version("Graphene", "1.0")

from gi.repository import Gdk, Graphene, GObject, Gsk, Gtk  # noqa: E402

from .framing import Framing, FramingState, Layout, MIN_CROP_PX  # noqa: E402

# Gdk.RGBA(...) avec arguments est ignoré par PyGObject récent (struct boxed) :
# on renseigne les champs explicitement.
_BG = Gdk.RGBA()
_BG.red, _BG.green, _BG.blue, _BG.alpha = 0.043, 0.051, 0.063, 1.0  # #0b0d10
_ACCENT = (1.0, 0.478, 0.184)                   # #ff7a2f
_WHITE = (1.0, 1.0, 1.0)


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def _point_segment_distance(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> float:
    vx, vy = bx - ax, by - ay
    l2 = vx * vx + vy * vy
    if l2 <= 1e-9:
        return math.hypot(px - ax, py - ay)
    t = _clamp(((px - ax) * vx + (py - ay) * vy) / l2, 0.0, 1.0)
    return math.hypot(px - (ax + t * vx), py - (ay + t * vy))


def _gsk_transform(m: "Affine") -> "Gsk.Transform":
    """Transform GSK d'une matrice affine, compatible GTK 4.18 (sans matrix_2d).

    GTK 4.18 n'a pas matrix_2d ; matrix() produit un transform de catégorie
    UNKNOWN que le renderer cairo remplace par un aplat rose (#ff69b4). Or le
    cadrage n'utilise que des rotations de 90° et des échelles : on compose
    translate/scale/rotate, dont la catégorie 2D est reconnue par tous les
    renderers (GL, Vulkan, cairo).
    """
    tr = Gsk.Transform.new()
    matrix_2d = getattr(tr, "matrix_2d", None)
    if matrix_2d is not None:
        return matrix_2d(m.a, m.b, m.c, m.d, m.e, m.f)
    point = Graphene.Point()
    point.init(m.e, m.f)
    tr = tr.translate(point)
    eps = 1e-6
    if abs(m.b) < eps and abs(m.c) < eps:
        return tr.scale(m.a, m.d)
    if abs(m.a) < eps and abs(m.d) < eps:
        # rotation de 90° (horaire en repère écran) puis échelle : R(90)·S(m.b, -m.c)
        return tr.rotate(90.0).scale(m.b, -m.c)
    matrix = Graphene.Matrix()
    matrix.init_from_2d(m.a, m.b, m.c, m.d, m.e, m.f)
    return tr.matrix(matrix)


class FramedVideo(Gtk.Widget):
    """Affiche un GdkPaintable (flux GStreamer) selon un Framing donné."""

    def __init__(self, state: FramingState, interactive: bool = True):
        super().__init__()
        self._state = state
        self._interactive = interactive
        self._paintable = None
        self._sig_ids: list[int] = []
        self._tool = "move"
        self._drag: dict | None = None
        self._cursor_name = ""
        self._dragging = False

        self.set_hexpand(True)
        self.set_vexpand(True)
        self.set_focusable(False)
        self.add_css_class("framed-video")

        self._state.subscribe(self._on_framing_changed)

        if interactive:
            self._setup_controllers()

    # ------------------------------------------------------------------ API
    def set_paintable(self, paintable) -> None:
        if paintable is self._paintable:
            return
        for sig_id in self._sig_ids:
            try:
                GObject.signal_handler_disconnect(self._paintable, sig_id)
            except Exception:
                pass
        self._sig_ids = []
        self._paintable = paintable
        if paintable is not None:
            for sig in ("invalidate-contents", "invalidate-size"):
                try:
                    self._sig_ids.append(paintable.connect(sig, self._on_paintable_invalidate))
                except Exception:
                    pass
        self.queue_resize()
        self.queue_draw()

    def set_tool(self, tool: str) -> None:
        self._tool = "crop" if tool == "crop" else "move"
        self._update_cursor()
        self.queue_draw()

    def detach(self) -> None:
        self._state.unsubscribe(self._on_framing_changed)
        for sig_id in self._sig_ids:
            try:
                GObject.signal_handler_disconnect(self._paintable, sig_id)
            except Exception:
                pass
        self._sig_ids = []
        self._paintable = None

    # ------------------------------------------------------------------ signaux internes
    def _on_framing_changed(self, _framing) -> None:
        self.queue_draw()

    def _on_paintable_invalidate(self, *_args) -> None:
        # Gtk.WidgetPaintable met en cache le dernier rendu du widget : il faut
        # explicitement redemander un dessin à chaque nouvelle image.
        self.queue_draw()

    # ------------------------------------------------------------------ interactions
    def _setup_controllers(self) -> None:
        drag = Gtk.GestureDrag.new()
        drag.set_button(1)
        drag.connect("drag-begin", self._on_drag_begin)
        drag.connect("drag-update", self._on_drag_update)
        drag.connect("drag-end", self._on_drag_end)
        self.add_controller(drag)
        self._drag_gesture = drag

        scroll = Gtk.EventControllerScroll.new(Gtk.EventControllerScrollFlags.VERTICAL)
        scroll.connect("scroll", self._on_scroll)
        self.add_controller(scroll)

        click = Gtk.GestureClick.new()
        click.set_button(1)
        click.connect("released", self._on_click_released)
        self.add_controller(click)

    def _on_click_released(self, gesture, n_press, x, y) -> None:
        if n_press >= 2:
            self._state.mutate(lambda f: f.reset_view())

    def _on_scroll(self, controller, dx, dy) -> bool:
        if not self._interactive:
            return False
        if abs(dy) < 1e-6:
            return False
        factor = 1.12 ** (-dy)
        self._state.mutate(lambda f: f.zoomed_by(factor))
        return True

    def _frame_size(self) -> Optional[tuple[int, int]]:
        if self._paintable is None:
            return None
        try:
            w = int(self._paintable.get_intrinsic_width())
            h = int(self._paintable.get_intrinsic_height())
            if w > 0 and h > 0:
                return w, h
        except Exception:
            pass
        return None

    def _current_layout(self) -> Optional[tuple[Layout, int, int]]:
        size = self._frame_size()
        if size is None:
            return None
        w = self.get_width()
        h = self.get_height()
        if w <= 0 or h <= 0:
            return None
        sw, sh = size
        framing = self._state.value.clamp(sw, sh)
        return framing.layout(sw, sh, w, h), sw, sh

    def _edit_layout(self) -> Optional[tuple[Layout, tuple[float, float, float, float], Framing, int, int]]:
        """Disposition affichée en mode Recadrer : image entière (fit contain) + fenêtre de crop.

        En mode Recadrer, on montre toute l'image source pour que l'utilisateur voie ce
        qu'il retire ; la sortie (aperçu hors outil, écran de diffusion) n'affiche que la
        fenêtre conservée.
        """
        size = self._frame_size()
        if size is None:
            return None
        w = self.get_width()
        h = self.get_height()
        if w <= 0 or h <= 0:
            return None
        sw, sh = size
        f = self._state.value.clamp(sw, sh)
        f0 = replace(f, fit="contain", crop_l=0, crop_t=0, crop_r=0, crop_b=0)
        lay = f0.layout(sw, sh, w, h)
        cx, cy = f.crop_l, f.crop_t
        cw, ch = sw - f.crop_l - f.crop_r, sh - f.crop_t - f.crop_b
        pts = [lay.matrix.apply(px, py) for px, py in ((cx, cy), (cx + cw, cy), (cx + cw, cy + ch), (cx, cy + ch))]
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        bbox = (min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))
        return lay, bbox, f, sw, sh

    def _update_cursor(self) -> None:
        if not self._interactive:
            return
        if self._dragging:
            name = "grabbing" if self._tool == "move" else "crosshair"
        else:
            name = "grab" if self._tool == "move" else "crosshair"
        if name != self._cursor_name:
            self._cursor_name = name
            try:
                self.set_cursor_from_name(name)
            except Exception:
                pass

    def _on_drag_begin(self, gesture, x, y) -> None:
        if not self._interactive:
            self._drag = None
            return
        cw, ch = self.get_width(), self.get_height()
        edge = None
        if self._tool == "crop":
            edit = self._edit_layout()
            if edit is None:
                self._drag = None
                return
            layout, bbox, framing, sw, sh = edit
            edge = self._pick_crop_edge(bbox, x, y)
            if edge is None:
                self._drag = None
                self.queue_draw()
                return
        else:
            res = self._current_layout()
            if res is None:
                self._drag = None
                return
            layout, sw, sh = res
            framing = self._state.value.clamp(sw, sh)
        self._drag = {
            "x": float(x),
            "y": float(y),
            "framing": framing,
            "layout": layout,
            "sw": sw,
            "sh": sh,
            "cw": cw,
            "ch": ch,
            "kind": self._tool,
            "edge": edge,
        }
        self._dragging = True
        self._update_cursor()
        self.queue_draw()

    def _pick_crop_edge(self, bbox: tuple[float, float, float, float], x: float, y: float,
                        tolerance: float = 28.0) -> Optional[str]:
        x0, y0, cw, ch = bbox
        x1, y1 = x0 + cw, y0 + ch
        canvas_edges = {
            "l": ((x0, y0), (x0, y1)),
            "r": ((x1, y0), (x1, y1)),
            "t": ((x0, y0), (x1, y0)),
            "b": ((x0, y1), (x1, y1)),
        }
        best, best_d = None, 1e9
        for key, (a, b) in canvas_edges.items():
            d = _point_segment_distance(x, y, a[0], a[1], b[0], b[1])
            if d < best_d:
                best, best_d = key, d
        if best is not None and best_d <= tolerance:
            return best
        return None

    def _on_drag_update(self, gesture, offset_x, offset_y) -> None:
        drag = self._drag
        if drag is None:
            return
        if drag["kind"] == "move":
            new_framing = drag["framing"].moved_by_canvas(offset_x, offset_y, drag["cw"], drag["ch"])
            self._state.set(new_framing)
            return
        # Recadrage : on convertit la position du pointeur en coordonnées source
        inv = drag["layout"].matrix.invert()
        px = drag["x"] + offset_x
        py = drag["y"] + offset_y
        sx, sy = inv.apply(px, py)
        f0: Framing = drag["framing"]
        sw, sh = drag["sw"], drag["sh"]
        edge = drag["edge"]
        if edge == "l":
            new_framing = replace(f0, crop_l=int(round(_clamp(sx, 0, sw - f0.crop_r - MIN_CROP_PX))))
        elif edge == "r":
            new_framing = replace(f0, crop_r=int(round(_clamp(sw - sx, 0, sw - f0.crop_l - MIN_CROP_PX))))
        elif edge == "t":
            new_framing = replace(f0, crop_t=int(round(_clamp(sy, 0, sh - f0.crop_b - MIN_CROP_PX))))
        elif edge == "b":
            new_framing = replace(f0, crop_b=int(round(_clamp(sh - sy, 0, sh - f0.crop_t - MIN_CROP_PX))))
        else:
            return
        self._state.set(new_framing.clamp(sw, sh))

    def _on_drag_end(self, gesture, offset_x, offset_y) -> None:
        self._drag = None
        self._dragging = False
        self._update_cursor()
        self.queue_draw()

    # ------------------------------------------------------------------ dessin
    def do_snapshot(self, snapshot: Gtk.Snapshot) -> None:
        w = self.get_width()
        h = self.get_height()
        if w <= 0 or h <= 0:
            return
        bounds = Graphene.Rect().init(0, 0, w, h)
        snapshot.push_clip(bounds)
        snapshot.append_color(_BG, bounds)

        crop_mode = self._interactive and self._tool == "crop"
        crop_bbox = None
        framing = self._state.value
        if crop_mode:
            edit = self._edit_layout()
            if edit is None:
                cr = snapshot.append_cairo(bounds)
                self._draw_idle_hint(cr, w, h)
                snapshot.pop()
                return
            layout, crop_bbox, framing, sw, sh = edit
        else:
            res = self._current_layout()
            if res is None:
                cr = snapshot.append_cairo(bounds)
                self._draw_idle_hint(cr, w, h)
                snapshot.pop()
                return
            layout, sw, sh = res

        m = layout.matrix
        snapshot.save()
        try:
            snapshot.transform(_gsk_transform(m))
            try:
                Gdk.Paintable.snapshot(self._paintable, snapshot, sw, sh)
            except Exception:
                pass
        finally:
            snapshot.restore()

        if self._interactive:
            cr = snapshot.append_cairo(bounds)
            if crop_mode and crop_bbox is not None:
                self._draw_crop_overlay(cr, w, h, crop_bbox)
            elif framing.guides:
                self._draw_guides(cr, w, h)
        snapshot.pop()

    def _draw_idle_hint(self, cr, w: float, h: float) -> None:
        cr.set_source_rgba(1, 1, 1, 0.05)
        cr.set_line_width(1.0)
        step = 40.0
        x = step
        while x < w:
            cr.move_to(x, 0)
            cr.line_to(x, h)
            x += step
        y = step
        while y < h:
            cr.move_to(0, y)
            cr.line_to(w, y)
            y += step
        cr.stroke()

    def _draw_guides(self, cr, w: float, h: float) -> None:
        # Règle des tiers
        cr.set_source_rgba(1, 1, 1, 0.26)
        cr.set_line_width(1.0)
        for i in (1, 2):
            x = w * i / 3.0
            y = h * i / 3.0
            cr.move_to(x, 0)
            cr.line_to(x, h)
            cr.move_to(0, y)
            cr.line_to(w, y)
        cr.stroke()
        # Zones de sécurité (5 % titre, 10 % action)
        cr.set_line_width(1.0)
        cr.set_dash([5.0, 5.0])
        cr.set_source_rgba(1, 0.72, 0.25, 0.75)
        self._rounded_rect(cr, w * 0.05, h * 0.05, w * 0.90, h * 0.90, 2)
        cr.stroke()
        cr.set_dash([3.0, 5.0])
        cr.set_source_rgba(0.45, 0.85, 1.0, 0.55)
        self._rounded_rect(cr, w * 0.10, h * 0.10, w * 0.80, h * 0.80, 2)
        cr.stroke()
        cr.set_dash([])
        # Repère central
        cr.set_source_rgba(1, 1, 1, 0.65)
        cr.set_line_width(1.2)
        cr.move_to(w / 2 - 12, h / 2)
        cr.line_to(w / 2 + 12, h / 2)
        cr.move_to(w / 2, h / 2 - 12)
        cr.line_to(w / 2, h / 2 + 12)
        cr.stroke()

    @staticmethod
    def _rounded_rect(cr, x, y, w, h, r) -> None:
        r = min(r, w / 2, h / 2)
        cr.new_sub_path()
        cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
        cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
        cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
        cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
        cr.close_path()

    def _draw_crop_overlay(self, cr, w: float, h: float, bbox: tuple[float, float, float, float]) -> None:
        x0, y0, cw, ch = bbox
        x1, y1 = x0 + cw, y0 + ch
        # Zones hors recadrage assombries (dans les limites du canevas)
        cr.set_source_rgba(0, 0, 0, 0.58)
        top_h = _clamp(y0, 0, h)
        bot_y = _clamp(y1, 0, h)
        cr.rectangle(0, 0, w, top_h)
        cr.rectangle(0, bot_y, w, max(0.0, h - bot_y))
        left_x = _clamp(x0, 0, w)
        right_x = _clamp(x1, 0, w)
        cr.rectangle(0, top_h, left_x, max(0.0, bot_y - top_h))
        cr.rectangle(right_x, top_h, max(0.0, w - right_x), max(0.0, bot_y - top_h))
        cr.fill()

        # Règle des tiers dans la zone conservée
        cr.save()
        cr.rectangle(x0, y0, cw, ch)
        cr.clip()
        cr.set_source_rgba(1, 1, 1, 0.30)
        cr.set_line_width(1.0)
        for i in (1, 2):
            cr.move_to(x0 + cw * i / 3.0, y0)
            cr.line_to(x0 + cw * i / 3.0, y1)
            cr.move_to(x0, y0 + ch * i / 3.0)
            cr.line_to(x1, y0 + ch * i / 3.0)
        cr.stroke()
        cr.restore()

        # Contour et poignées
        cr.set_source_rgba(*_ACCENT, 0.95)
        cr.set_line_width(2.0)
        cr.rectangle(x0, y0, cw, ch)
        cr.stroke()

        hs = 5.0
        cr.set_source_rgb(*_ACCENT)
        for hx, hy in ((x0, y0), (x1, y0), (x0, y1), (x1, y1),
                       ((x0 + x1) / 2, y0), ((x0 + x1) / 2, y1), (x0, (y0 + y1) / 2), (x1, (y0 + y1) / 2)):
            cr.rectangle(hx - hs, hy - hs, hs * 2, hs * 2)
            cr.fill_preserve()
            cr.set_source_rgb(0.05, 0.05, 0.06)
            cr.set_line_width(1.0)
            cr.stroke()
            cr.set_source_rgb(*_ACCENT)


__all__ = ["FramedVideo"]
