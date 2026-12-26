"""Modèle de cadrage (indépendant de GTK) : recadrage, ajustement, zoom, position, rotation.

Conventions
-----------
- Les coordonnées « source » sont celles de l'image vidéo native (largeur x hauteur).
- Les coordonnées « canevas » sont celles de la zone de sortie (aperçu ou écran HDMI).
- Le recadrage (crop) est exprimé en pixels source sur les 4 côtés, comme dans OBS.
- ``offset_x`` / ``offset_y`` sont exprimés en pourcentage de la taille du canevas.
- ``rotation`` vaut 0, 90, 180 ou 270 degrés (sens horaire).
- ``zoom`` est un multiplicateur appliqué après l'ajustement de base.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Iterable

FIT_MODES = ("cover", "contain", "stretch")
FIT_LABELS = {
    "cover": "Remplir (recadre pour occuper l'écran)",
    "contain": "Ajuster (tout afficher, bandes noires)",
    "stretch": "Étirer (remplit en déformant)",
}
ROTATIONS = (0, 90, 180, 270)
MIN_CROP_PX = 16
MIN_ZOOM = 0.25
MAX_ZOOM = 8.0
MAX_OFFSET = 200.0


def _clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


@dataclass(frozen=True)
class Affine:
    """Matrice affine 2D : x' = a*x + c*y + e ; y' = b*x + d*y + f."""

    a: float
    b: float
    c: float
    d: float
    e: float
    f: float

    def apply(self, x: float, y: float) -> tuple[float, float]:
        return (self.a * x + self.c * y + self.e, self.b * x + self.d * y + self.f)

    def invert(self) -> "Affine":
        det = self.a * self.d - self.b * self.c
        if abs(det) < 1e-12:
            return Affine(1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
        ia = self.d / det
        ib = -self.b / det
        ic = -self.c / det
        id_ = self.a / det
        ie = -(ia * self.e + ic * self.f)
        if_ = -(ib * self.e + id_ * self.f)
        return Affine(ia, ib, ic, id_, ie, if_)


@dataclass(frozen=True)
class Layout:
    """Résultat du calcul de cadrage pour une image source et un canevas donnés."""

    sw: int
    sh: int
    cw: float
    ch: float
    crop_x: int
    crop_y: int
    crop_w: int
    crop_h: int
    rotated_w: float
    rotated_h: float
    scale_x: float
    scale_y: float
    matrix: Affine
    crop_canvas: tuple[float, float, float, float]  # x, y, largeur, hauteur (canevas)
    canvas_aspect: float
    source_aspect: float

    def source_to_canvas(self, x: float, y: float) -> tuple[float, float]:
        return self.matrix.apply(x, y)

    def canvas_to_source(self, x: float, y: float) -> tuple[float, float]:
        return self.matrix.invert().apply(x, y)

    @property
    def crop_window(self) -> tuple[int, int, int, int]:
        return (self.crop_x, self.crop_y, self.crop_w, self.crop_h)


@dataclass(frozen=True)
class Framing:
    fit: str = "cover"
    zoom: float = 1.0
    offset_x: float = 0.0  # % de la largeur du canevas
    offset_y: float = 0.0  # % de la hauteur du canevas
    crop_l: int = 0
    crop_t: int = 0
    crop_r: int = 0
    crop_b: int = 0
    rotation: int = 0
    flip_h: bool = False
    flip_v: bool = False
    guides: bool = True

    # ------------------------------------------------------------------ normalisation
    def clamp(self, sw: int, sh: int) -> "Framing":
        """Retourne un cadrage valide pour une image source de size (sw, sh)."""
        sw = max(1, int(sw))
        sh = max(1, int(sh))
        min_w = min(MIN_CROP_PX, sw)
        min_h = min(MIN_CROP_PX, sh)

        cl = int(_clamp(int(round(self.crop_l)), 0, max(0, sw - min_w)))
        cr = int(_clamp(int(round(self.crop_r)), 0, max(0, sw - min_w)))
        if sw - cl - cr < min_w:
            cr = max(0, sw - cl - min_w)
            if sw - cl - cr < min_w:
                cl = max(0, sw - cr - min_w)

        ct = int(_clamp(int(round(self.crop_t)), 0, max(0, sh - min_h)))
        cb = int(_clamp(int(round(self.crop_b)), 0, max(0, sh - min_h)))
        if sh - ct - cb < min_h:
            cb = max(0, sh - ct - min_h)
            if sh - ct - cb < min_h:
                ct = max(0, sh - cb - min_h)

        import math

        def _finite(value, default: float, lo: float, hi: float) -> float:
            try:
                v = float(value)
            except (TypeError, ValueError):
                return default
            if not math.isfinite(v):
                return default
            return float(_clamp(v, lo, hi))

        rot = int(self.rotation) % 360
        if rot not in ROTATIONS:
            rot = min(ROTATIONS, key=lambda r: abs(r - rot))
        fit = self.fit if self.fit in FIT_MODES else "cover"
        return replace(
            self,
            fit=fit,
            zoom=_finite(self.zoom, 1.0, MIN_ZOOM, MAX_ZOOM),
            offset_x=_finite(self.offset_x, 0.0, -MAX_OFFSET, MAX_OFFSET),
            offset_y=_finite(self.offset_y, 0.0, -MAX_OFFSET, MAX_OFFSET),
            crop_l=cl,
            crop_t=ct,
            crop_r=cr,
            crop_b=cb,
            rotation=rot,
        )

    # ------------------------------------------------------------------ calcul
    def crop_window(self, sw: int, sh: int) -> tuple[int, int, int, int]:
        f = self.clamp(sw, sh)
        return (f.crop_l, f.crop_t, sw - f.crop_l - f.crop_r, sh - f.crop_t - f.crop_b)

    def layout(self, sw: int, sh: int, cw: float, ch: float) -> Layout:
        sw, sh = max(1, int(sw)), max(1, int(sh))
        cw, ch = max(1.0, float(cw)), max(1.0, float(ch))
        f = self.clamp(sw, sh)

        cx, cy, w, h = f.crop_l, f.crop_t, sw - f.crop_l - f.crop_r, sh - f.crop_t - f.crop_b
        rot = f.rotation
        swap = rot in (90, 270)
        rw, rh = (h, w) if swap else (w, h)

        if f.fit == "stretch":
            sx = (cw / rw) * f.zoom
            sy = (ch / rh) * f.zoom
        else:
            base = max(cw / rw, ch / rh) if f.fit == "cover" else min(cw / rw, ch / rh)
            sx = sy = base * f.zoom

        fx = -1.0 if f.flip_h else 1.0
        fy = -1.0 if f.flip_v else 1.0

        # Centre du contenu (recadrage) dans le canevas
        dx = cw / 2.0 + f.offset_x / 100.0 * cw
        dy = ch / 2.0 + f.offset_y / 100.0 * ch

        # Matrice = T(dx,dy) . S . R(theta) . F . T(-centre)
        # R(theta) horaire en repère écran (y vers le bas) :
        #   x' =  cos*x - sin*y
        #   y' =  sin*x + cos*y
        import math

        th = math.radians(rot)
        cos_t, sin_t = math.cos(th), math.sin(th)
        # éviter les -0.0 et les erreurs d'arrondi sur les angles droits
        if rot == 0:
            cos_t, sin_t = 1.0, 0.0
        elif rot == 90:
            cos_t, sin_t = 0.0, 1.0
        elif rot == 180:
            cos_t, sin_t = -1.0, 0.0
        elif rot == 270:
            cos_t, sin_t = 0.0, -1.0

        # F puis R : x1 = fx*u, y1 = fy*v ; x2 = cos*x1 - sin*y1 ; y2 = sin*x1 + cos*y1
        a = sx * cos_t * fx
        b = sy * sin_t * fx
        c = -sx * sin_t * fy
        d = sy * cos_t * fy

        # Puis T(-centre) puis T(dx,dy)
        ox, oy = cx + w / 2.0, cy + h / 2.0
        e = dx - (a * ox + c * oy)
        ff = dy - (b * ox + d * oy)
        matrix = Affine(a, b, c, d, e, ff)

        # Boîte englobante de la fenêtre recadrée dans le canevas
        corners = [
            matrix.apply(cx, cy),
            matrix.apply(cx + w, cy),
            matrix.apply(cx + w, cy + h),
            matrix.apply(cx, cy + h),
        ]
        xs = [p[0] for p in corners]
        ys = [p[1] for p in corners]
        crop_canvas = (min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))

        return Layout(
            sw=sw,
            sh=sh,
            cw=cw,
            ch=ch,
            crop_x=cx,
            crop_y=cy,
            crop_w=w,
            crop_h=h,
            rotated_w=float(rw),
            rotated_h=float(rh),
            scale_x=float(sx),
            scale_y=float(sy),
            matrix=matrix,
            crop_canvas=crop_canvas,
            canvas_aspect=cw / ch,
            source_aspect=sw / sh,
        )

    # ------------------------------------------------------------------ actions
    def moved_by_canvas(self, dx: float, dy: float, cw: float, ch: float) -> "Framing":
        """Déplace l'image de (dx, dy) pixels canevas (glisser-déposer)."""
        return replace(
            self,
            offset_x=_clamp(self.offset_x + dx / max(1.0, cw) * 100.0, -MAX_OFFSET, MAX_OFFSET),
            offset_y=_clamp(self.offset_y + dy / max(1.0, ch) * 100.0, -MAX_OFFSET, MAX_OFFSET),
        )

    def zoomed_by(self, factor: float) -> "Framing":
        return replace(self, zoom=_clamp(self.zoom * factor, MIN_ZOOM, MAX_ZOOM))

    def rotated_by(self, delta: int) -> "Framing":
        return replace(self, rotation=(self.rotation + int(delta)) % 360)

    def reset_view(self) -> "Framing":
        return replace(self, zoom=1.0, offset_x=0.0, offset_y=0.0)

    def reset_crop(self) -> "Framing":
        return replace(self, crop_l=0, crop_t=0, crop_r=0, crop_b=0)

    def reset_all(self) -> "Framing":
        return replace(
            self,
            zoom=1.0,
            offset_x=0.0,
            offset_y=0.0,
            crop_l=0,
            crop_t=0,
            crop_r=0,
            crop_b=0,
            rotation=0,
            flip_h=False,
            flip_v=False,
        )

    def center_crop(self, sw: int, sh: int, aspect: float, reset_view: bool = True) -> "Framing":
        """Recadre au centre l'image source sur un rapport largeur/hauteur donné."""
        sw, sh = max(1, int(sw)), max(1, int(sh))
        aspect = max(0.05, float(aspect))
        if sw / sh > aspect:
            target_w = max(1, min(sw, int(round(sh * aspect))))
            target_h = sh
        else:
            target_w = sw
            target_h = max(1, min(sh, int(round(sw / aspect))))
        l = (sw - target_w) // 2
        r = sw - target_w - l
        t = (sh - target_h) // 2
        b = sh - target_h - t
        out = replace(self, crop_l=l, crop_r=r, crop_t=t, crop_b=b)
        if reset_view:
            out = replace(out, zoom=1.0, offset_x=0.0, offset_y=0.0)
        return out.clamp(sw, sh)

    # ------------------------------------------------------------------ sérialisation
    def to_dict(self) -> dict:
        return {
            "fit": self.fit,
            "zoom": self.zoom,
            "offset_x": self.offset_x,
            "offset_y": self.offset_y,
            "crop_l": self.crop_l,
            "crop_t": self.crop_t,
            "crop_r": self.crop_r,
            "crop_b": self.crop_b,
            "rotation": self.rotation,
            "flip_h": self.flip_h,
            "flip_v": self.flip_v,
            "guides": self.guides,
        }

    @classmethod
    def from_dict(cls, data: dict | None) -> "Framing":
        if not isinstance(data, dict):
            return cls()
        base = cls()
        values = {"fit": base.fit, "zoom": base.zoom, "offset_x": base.offset_x,
                  "offset_y": base.offset_y, "crop_l": base.crop_l, "crop_t": base.crop_t,
                  "crop_r": base.crop_r, "crop_b": base.crop_b, "rotation": base.rotation,
                  "flip_h": base.flip_h, "flip_v": base.flip_v, "guides": base.guides}
        for key in values:
            if key in data:
                try:
                    values[key] = data[key]
                except Exception:
                    pass
        try:
            return cls(**values)
        except Exception:
            return cls()


class FramingState:
    """Cadrage partagé entre l'aperçu et l'écran de diffusion, avec observateurs."""

    def __init__(self, framing: Framing | None = None):
        self._framing = framing or Framing()
        self._listeners: list = []

    @property
    def value(self) -> Framing:
        return self._framing

    def subscribe(self, callback) -> None:
        if callback not in self._listeners:
            self._listeners.append(callback)

    def unsubscribe(self, callback) -> None:
        if callback in self._listeners:
            self._listeners.remove(callback)

    def set(self, framing: Framing) -> None:
        if framing == self._framing:
            return
        self._framing = framing
        for cb in list(self._listeners):
            cb(self._framing)

    def update(self, **changes) -> None:
        self.set(replace(self._framing, **changes))

    def mutate(self, fn) -> None:
        self.set(fn(self._framing))


ASPECT_PRESETS: tuple[tuple[str, float | None], ...] = (
    ("Image entière", None),
    ("16:9", 16 / 9),
    ("4:3", 4 / 3),
    ("21:9", 21 / 9),
    ("1:1", 1.0),
    ("9:16", 9 / 16),
)

__all__ = [
    "Affine",
    "ASPECT_PRESETS",
    "FIT_LABELS",
    "FIT_MODES",
    "Framing",
    "FramingState",
    "Layout",
    "MAX_OFFSET",
    "MAX_ZOOM",
    "MIN_CROP_PX",
    "MIN_ZOOM",
    "ROTATIONS",
]
