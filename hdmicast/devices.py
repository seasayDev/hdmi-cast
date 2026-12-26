"""Détection des périphériques de capture vidéo V4L2 (dongles HDMI → USB).

Aucune dépendance à v4l2-ctl : les capacités sont lues directement via les
ioctls V4L2 (comme le fait le plugin linux-v4l2 d'OBS Studio) et les
informations USB proviennent de sysfs.
"""
from __future__ import annotations

import ctypes
import errno
import fcntl
import glob
import os
import re
from dataclasses import dataclass, field
from .i18n import tr  # noqa: E402
from typing import Iterable, Optional

# --------------------------------------------------------------------------- constantes V4L2
V4L2_CAP_VIDEO_CAPTURE = 0x00000001
V4L2_CAP_VIDEO_CAPTURE_MPLANE = 0x00001000
V4L2_CAP_DEVICE_CAPS = 0x80000000
V4L2_CAP_META_CAPTURE = 0x00800000
V4L2_BUF_TYPE_VIDEO_CAPTURE = 1

_IOC_READ = 2
_IOC_WRITE = 1
_IOC_READWRITE = 3


def _ioc(direction: int, type_char: str, nr: int, size: int) -> int:
    return (direction << 30) | (size << 16) | (ord(type_char) << 8) | nr


class V4L2Capability(ctypes.Structure):
    _fields_ = [
        ("driver", ctypes.c_char * 16),
        ("card", ctypes.c_char * 32),
        ("bus_info", ctypes.c_char * 32),
        ("version", ctypes.c_uint32),
        ("capabilities", ctypes.c_uint32),
        ("device_caps", ctypes.c_uint32),
        ("reserved", ctypes.c_uint32 * 3),
    ]


class V4L2FmtDesc(ctypes.Structure):
    _fields_ = [
        ("index", ctypes.c_uint32),
        ("type", ctypes.c_uint32),
        ("flags", ctypes.c_uint32),
        ("description", ctypes.c_char * 32),
        ("pixelformat", ctypes.c_uint32),
        ("mbus_code", ctypes.c_uint32),
        ("reserved", ctypes.c_uint32 * 3),
    ]


class _FrmSizeDiscrete(ctypes.Structure):
    _fields_ = [("width", ctypes.c_uint32), ("height", ctypes.c_uint32)]


class _FrmSizeStepwise(ctypes.Structure):
    _fields_ = [
        ("min_width", ctypes.c_uint32),
        ("max_width", ctypes.c_uint32),
        ("step_width", ctypes.c_uint32),
        ("min_height", ctypes.c_uint32),
        ("max_height", ctypes.c_uint32),
        ("step_height", ctypes.c_uint32),
    ]


class _FrmSizeUnion(ctypes.Union):
    _fields_ = [("discrete", _FrmSizeDiscrete), ("stepwise", _FrmSizeStepwise)]


class V4L2FrmSizeEnum(ctypes.Structure):
    _fields_ = [
        ("index", ctypes.c_uint32),
        ("pixel_format", ctypes.c_uint32),
        ("type", ctypes.c_uint32),
        ("u", _FrmSizeUnion),
        ("reserved", ctypes.c_uint32 * 2),
    ]


class _Fract(ctypes.Structure):
    _fields_ = [("numerator", ctypes.c_uint32), ("denominator", ctypes.c_uint32)]


class _FrmIvalStepwise(ctypes.Structure):
    _fields_ = [("min", _Fract), ("max", _Fract), ("step", _Fract)]


class _FrmIvalUnion(ctypes.Union):
    _fields_ = [("discrete", _Fract), ("stepwise", _FrmIvalStepwise)]


class V4L2FrmIvalEnum(ctypes.Structure):
    _fields_ = [
        ("index", ctypes.c_uint32),
        ("pixel_format", ctypes.c_uint32),
        ("width", ctypes.c_uint32),
        ("height", ctypes.c_uint32),
        ("type", ctypes.c_uint32),
        ("u", _FrmIvalUnion),
        ("reserved", ctypes.c_uint32 * 2),
    ]


class V4L2PixFormat(ctypes.Structure):
    _fields_ = [
        ("width", ctypes.c_uint32), ("height", ctypes.c_uint32),
        ("pixelformat", ctypes.c_uint32), ("field", ctypes.c_uint32),
        ("bytesperline", ctypes.c_uint32), ("sizeimage", ctypes.c_uint32),
        ("colorspace", ctypes.c_uint32), ("priv", ctypes.c_uint32),
        ("flags", ctypes.c_uint32), ("ycbcr_enc", ctypes.c_uint32),
        ("quantization", ctypes.c_uint32),
    ]


class _FormatUnion(ctypes.Union):
    _fields_ = [("pix", V4L2PixFormat), ("raw_data", ctypes.c_uint8 * 200)]


class V4L2Format(ctypes.Structure):
    """struct v4l2_format : l'union est alignée sur 8 octets (pointeurs de
    v4l2_window), d'où le remplissage explicite après `type`."""
    _fields_ = [
        ("type", ctypes.c_uint32),
        ("_pad", ctypes.c_uint32),
        ("u", _FormatUnion),
    ]


class V4L2CaptureParm(ctypes.Structure):
    _fields_ = [
        ("capability", ctypes.c_uint32), ("capturemode", ctypes.c_uint32),
        ("timeperframe", _Fract), ("extendedmode", ctypes.c_uint32),
        ("readbuffers", ctypes.c_uint32), ("reserved", ctypes.c_uint32 * 4),
    ]


class _ParmUnion(ctypes.Union):
    _fields_ = [("capture", V4L2CaptureParm), ("raw_data", ctypes.c_uint8 * 200)]


class V4L2Streamparm(ctypes.Structure):
    _fields_ = [("type", ctypes.c_uint32), ("u", _ParmUnion)]


VIDIOC_QUERYCAP = _ioc(_IOC_READ, "V", 0, ctypes.sizeof(V4L2Capability))
VIDIOC_ENUM_FMT = _ioc(_IOC_READWRITE, "V", 2, ctypes.sizeof(V4L2FmtDesc))
VIDIOC_ENUM_FRAMESIZES = _ioc(_IOC_READWRITE, "V", 18, ctypes.sizeof(V4L2FrmSizeEnum))
VIDIOC_ENUM_FRAMEINTERVALS = _ioc(_IOC_READWRITE, "V", 19, ctypes.sizeof(V4L2FrmIvalEnum))
VIDIOC_G_FMT = _ioc(_IOC_READWRITE, "V", 4, ctypes.sizeof(V4L2Format))
VIDIOC_S_FMT = _ioc(_IOC_READWRITE, "V", 5, ctypes.sizeof(V4L2Format))
VIDIOC_S_PARM = _ioc(_IOC_READWRITE, "V", 22, ctypes.sizeof(V4L2Streamparm))
VIDIOC_G_PARM = _ioc(_IOC_READWRITE, "V", 23, ctypes.sizeof(V4L2Streamparm))

assert VIDIOC_QUERYCAP == 0x80685600, hex(VIDIOC_QUERYCAP)
assert VIDIOC_ENUM_FMT == 0xC0405602, hex(VIDIOC_ENUM_FMT)
assert VIDIOC_ENUM_FRAMESIZES == 0xC02C5612, hex(VIDIOC_ENUM_FRAMESIZES)
assert VIDIOC_ENUM_FRAMEINTERVALS == 0xC0345613, hex(VIDIOC_ENUM_FRAMEINTERVALS)
assert VIDIOC_G_FMT == 0xC0D05604, hex(VIDIOC_G_FMT)
assert VIDIOC_S_FMT == 0xC0D05605, hex(VIDIOC_S_FMT)
assert VIDIOC_S_PARM == 0xC0CC5616, hex(VIDIOC_S_PARM)
assert VIDIOC_G_PARM == 0xC0CC5617, hex(VIDIOC_G_PARM)


def fourcc_str(code: int) -> str:
    """Convertit un code FOURCC (uint32) en chaîne de 4 caractères."""
    try:
        raw = int(code).to_bytes(4, "little")
        return "".join(chr(b) if 32 <= b < 127 else "?" for b in raw).strip("\x00 ")
    except Exception:
        return "????"


# --------------------------------------------------------------------------- formats
@dataclass(frozen=True)
class FourccInfo:
    fourcc: str
    label: str
    gst_format: str | None  # None → image/jpeg (MJPG)
    compressed: bool = False
    description: str = ""

    @property
    def gst_caps(self) -> str:
        if self.compressed:
            return "image/jpeg"
        return f"video/x-raw,format={self.gst_format}"


# Formats décodables par le pipeline (v4l2src → [jpegdec] → videoconvert → NV12)
FOURCC_TABLE: dict[str, FourccInfo] = {
    "MJPG": FourccInfo("MJPG", "MJPEG", None, True, "MJPEG (compressé, décodé par jpegdec)"),
    "JPEG": FourccInfo("JPEG", "JPEG", None, True, "JPEG (compressé)"),
    "YUYV": FourccInfo("YUYV", "YUYV", "YUY2", False, "YUYV 4:2:2 (non compressé)"),
    "YUY2": FourccInfo("YUY2", "YUYV", "YUY2", False, "YUYV 4:2:2 (non compressé)"),
    "UYVY": FourccInfo("UYVY", "UYVY", "UYVY", False, "UYVY 4:2:2 (non compressé)"),
    "VYUY": FourccInfo("VYUY", "VYUY", "VYUY", False, "VYUY 4:2:2"),
    "YVYU": FourccInfo("YVYU", "YVYU", "YVYU", False, "YVYU 4:2:2"),
    "NV12": FourccInfo("NV12", "NV12", "NV12", False, "NV12 (YUV 4:2:0 semi-planar)"),
    "NV21": FourccInfo("NV21", "NV21", "NV21", False, "NV21 (YUV 4:2:0 semi-planar)"),
    "YU12": FourccInfo("YU12", "I420", "I420", False, "I420 / YU12 (YUV 4:2:0 planaire)"),
    "I420": FourccInfo("I420", "I420", "I420", False, "I420 (YUV 4:2:0 planaire)"),
    "YV12": FourccInfo("YV12", "YV12", "YV12", False, "YV12 (YUV 4:2:0 planaire)"),
    "RGB3": FourccInfo("RGB3", "RGB24", "RGB", False, "RGB 24 bits"),
    "BGR3": FourccInfo("BGR3", "BGR24", "BGR", False, "BGR 24 bits"),
    "RGB4": FourccInfo("RGB4", "RGB32", "RGB", False, "RGB 32 bits"),
    "BGR4": FourccInfo("BGR4", "BGR32", "BGR", False, "BGR 32 bits"),
    "GREY": FourccInfo("GREY", "GREY", "GRAY8", False, "Niveaux de gris 8 bits"),
}

# Priorité des formats bruts (hors MJPEG), du plus efficace au moins efficace
RAW_FORMAT_PRIORITY = ("NV12", "YUYV", "YUY2", "UYVY", "NV21", "YV12", "YU12", "I420", "YVYU", "VYUY", "RGB3", "BGR3", "GREY")


def fourcc_info(fourcc: str) -> FourccInfo | None:
    return FOURCC_TABLE.get(fourcc.upper())


# --------------------------------------------------------------------------- modèles
@dataclass(frozen=True)
class Fps:
    num: int
    den: int

    @property
    def value(self) -> float:
        return self.den / self.num if self.num else 0.0

    @property
    def fraction(self) -> str:
        return f"{self.num}/{self.den}"

    @property
    def label(self) -> str:
        v = self.value
        if abs(v - round(v)) < 0.005:
            return f"{int(round(v))} i/s"
        txt = f"{v:.2f}".replace(".", ",")
        return f"{txt} i/s"

    def to_dict(self) -> dict:
        return {"num": self.num, "den": self.den}


def fps_from_interval(num: int, den: int) -> Fps | None:
    """V4L2 exprime une cadence sous forme d'intervalle (secondes/image)."""
    return _make_fps(num, den)


def _make_fps(num: int, den: int) -> Fps | None:
    if num <= 0 or den <= 0:
        return None
    return Fps(num, den)


# petite aide pour construire Fps à partir d'une cadence entière (ex. 30 → 1/30)
def _fps_from_int(fps: int) -> Fps:
    return Fps(1, int(fps))


@dataclass
class SizeCaps:
    width: int
    height: int
    fps: list[Fps] = field(default_factory=list)

    @property
    def pixels(self) -> int:
        return self.width * self.height

    @property
    def label(self) -> str:
        return f"{self.width}×{self.height}"

    def best_fps_label(self) -> str:
        if not self.fps:
            return "—"
        best = max(self.fps, key=lambda f: f.value)
        return best.label


@dataclass
class FormatCaps:
    fourcc: str
    label: str
    description: str
    supported: bool
    compressed: bool = False
    sizes: list[SizeCaps] = field(default_factory=list)

    @property
    def info(self) -> FourccInfo | None:
        return fourcc_info(self.fourcc)

    def size(self, width: int, height: int) -> SizeCaps | None:
        for s in self.sizes:
            if s.width == width and s.height == height:
                return s
        return None

    def summary(self) -> str:
        if not self.sizes:
            return tr("aucune résolution annoncée")
        best = max(self.sizes, key=lambda s: (s.pixels, max((f.value for f in s.fps), default=0)))
        return tr("{} max · {}").format(best.label, best.best_fps_label())


@dataclass
class VideoDevice:
    path: str
    name: str
    index: int
    driver: str = ""
    card: str = ""
    bus_info: str = ""
    usb_vendor: str = ""
    usb_product: str = ""
    usb_name: str = ""
    usb_manufacturer: str = ""
    usb_serial: str = ""
    usb_path: str = ""
    usb_speed_mbps: float | None = None
    formats: list[FormatCaps] = field(default_factory=list)
    error: str = ""
    is_capture: bool = True

    # ------------------------------------------------------------------ identité / affichage
    @property
    def key(self) -> str:
        """Identité stable du périphérique (survit à un changement de /dev/videoN)."""
        if self.usb_vendor and self.usb_product:
            serial = self.usb_serial.strip()
            if serial:
                return f"usb:{self.usb_vendor}:{self.usb_product}:{serial}"
            if self.usb_path:
                return f"usb:{self.usb_vendor}:{self.usb_product}:{self.usb_path}"
            return f"usb:{self.usb_vendor}:{self.usb_product}"
        return f"v4l2:{self.name}:{self.path}"

    @property
    def display_name(self) -> str:
        nm = (self.name or self.usb_name or self.card or "Périphérique vidéo").strip()
        return nm

    @property
    def usb_label(self) -> str:
        if not (self.usb_vendor and self.usb_product):
            return "V4L2"
        return f"{self.usb_vendor}:{self.usb_product}"

    @property
    def speed_label(self) -> str:
        return usb_speed_label(self.usb_speed_mbps)

    @property
    def is_usb2(self) -> bool:
        return self.usb_speed_mbps is not None and self.usb_speed_mbps <= 480.5

    @property
    def is_usb3(self) -> bool:
        return self.usb_speed_mbps is not None and self.usb_speed_mbps >= 5000.0

    def supported_formats(self) -> list[FormatCaps]:
        return [f for f in self.formats if f.supported and f.sizes]

    def format(self, fourcc: str) -> FormatCaps | None:
        for f in self.formats:
            if f.fourcc.upper() == fourcc.upper():
                return f
        return None

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "name": self.name,
            "usb": self.usb_label,
            "speed": self.speed_label,
            "formats": {f.fourcc: [f"{s.label}@{s.best_fps_label()}" for s in f.sizes] for f in self.formats if f.supported},
        }


def usb_speed_label(speed_mbps: float | None) -> str:
    if speed_mbps is None:
        return "débit inconnu"
    s = speed_mbps
    if s <= 12.5:
        return f"USB 1.x ({s:.0f} Mb/s)"
    if s <= 480.5:
        return f"USB 2.0 ({s:.0f} Mb/s)"
    if s <= 5000.5:
        return "USB 3.0 (5 Gb/s)"
    if s <= 10000.5:
        return "USB 3.1 (10 Gb/s)"
    if s <= 20000.5:
        return "USB 3.2 (20 Gb/s)"
    return f"USB {s / 1000:.0f} Gb/s"


# --------------------------------------------------------------------------- lecture sysfs
def _read_text(path: str, default: str = "") -> str:
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            return fh.read().strip()
    except OSError:
        return default


def read_usb_info(sys_video_dir: str) -> dict:
    """Remonte l'arborescence sysfs pour trouver le périphérique USB parent."""
    info = {
        "usb_vendor": "",
        "usb_product": "",
        "usb_name": "",
        "usb_manufacturer": "",
        "usb_serial": "",
        "usb_path": "",
        "usb_speed_mbps": None,
    }
    try:
        real = os.path.realpath(sys_video_dir)
    except OSError:
        return info
    cur = real
    for _ in range(10):
        parent = os.path.dirname(cur)
        if not parent or parent == cur:
            break
        vid = _read_text(os.path.join(parent, "idVendor"))
        pid = _read_text(os.path.join(parent, "idProduct"))
        if vid and pid:
            info["usb_vendor"] = vid.lower()
            info["usb_product"] = pid.lower()
            info["usb_name"] = _read_text(os.path.join(parent, "product"))
            info["usb_manufacturer"] = _read_text(os.path.join(parent, "manufacturer"))
            info["usb_serial"] = _read_text(os.path.join(parent, "serial"))
            info["usb_path"] = os.path.basename(parent)
            speed = _read_text(os.path.join(parent, "speed"))
            try:
                info["usb_speed_mbps"] = float(speed) if speed else None
            except ValueError:
                info["usb_speed_mbps"] = None
            break
        cur = parent
    return info


# --------------------------------------------------------------------------- ioctls V4L2
def _ioctl(fd: int, request: int, buf) -> None:
    fcntl.ioctl(fd, request, buf, True)


def _query_caps(fd: int) -> tuple[str, str, str, int, int] | None:
    cap = V4L2Capability()
    try:
        _ioctl(fd, VIDIOC_QUERYCAP, cap)
    except OSError:
        return None
    driver = cap.driver.decode("utf-8", "replace").strip("\x00 ")
    card = cap.card.decode("utf-8", "replace").strip("\x00 ")
    bus = cap.bus_info.decode("utf-8", "replace").strip("\x00 ")
    caps = cap.capabilities
    if caps & V4L2_CAP_DEVICE_CAPS:
        eff = cap.device_caps
    else:
        eff = caps
    return driver, card, bus, caps, eff


def _is_capture_caps(effective_caps: int) -> bool:
    if effective_caps & V4L2_CAP_META_CAPTURE and not (
        effective_caps & (V4L2_CAP_VIDEO_CAPTURE | V4L2_CAP_VIDEO_CAPTURE_MPLANE)
    ):
        return False
    return bool(effective_caps & (V4L2_CAP_VIDEO_CAPTURE | V4L2_CAP_VIDEO_CAPTURE_MPLANE))


def _enum_fourccs(fd: int) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    index = 0
    while index < 128:
        desc = V4L2FmtDesc()
        desc.index = index
        desc.type = V4L2_BUF_TYPE_VIDEO_CAPTURE
        try:
            _ioctl(fd, VIDIOC_ENUM_FMT, desc)
        except OSError:
            break
        code = fourcc_str(desc.pixelformat)
        text = desc.description.decode("utf-8", "replace").strip("\x00 ")
        if code and code != "????":
            out.append((code, text))
        index += 1
    return out


def _enum_intervals(fd: int, fourcc: str, width: int, height: int) -> list[Fps]:
    out: list[Fps] = []
    index = 0
    pixel = int.from_bytes(fourcc.encode("ascii", "replace")[:4].ljust(4, b" "), "little")
    while index < 64:
        iv = V4L2FrmIvalEnum()
        iv.index = index
        iv.pixel_format = pixel
        iv.width = width
        iv.height = height
        try:
            _ioctl(fd, VIDIOC_ENUM_FRAMEINTERVALS, iv)
        except OSError:
            break
        if iv.type == 1:  # discret
            num, den = iv.u.discrete.numerator, iv.u.discrete.denominator
            fps = _make_fps(num, den)
            if fps and all(abs(fps.value - e.value) > 0.01 for e in out):
                out.append(fps)
        elif iv.type in (2, 3):  # pas à pas / continu
            # min = intervalle le plus court = cadence max ; max = cadence min
            minf = _make_fps(iv.u.stepwise.min.numerator, iv.u.stepwise.min.denominator)
            maxf = _make_fps(iv.u.stepwise.max.numerator, iv.u.stepwise.max.denominator)
            if minf and maxf:
                hi, lo = max(minf.value, maxf.value), min(minf.value, maxf.value)
                for cand in (60, 50, 30, 25, 24, 15, 10):
                    if lo - 0.01 <= cand <= hi + 0.01 and all(abs(cand - e.value) > 0.01 for e in out):
                        out.append(_fps_from_int(cand))
                if all(abs(hi - e.value) > 0.5 for e in out):
                    out.append(_fps_from_int(int(round(hi))))
            break
        else:
            break
        index += 1
    out.sort(key=lambda f: f.value, reverse=True)
    return out


_COMMON_SIZES = ((1920, 1080), (1280, 720), (1024, 576), (640, 480))


def _enum_sizes(fd: int, fourcc: str) -> list[SizeCaps]:
    sizes: list[SizeCaps] = []
    index = 0
    pixel = int.from_bytes(fourcc.encode("ascii", "replace")[:4].ljust(4, b" "), "little")
    while index < 96:
        fs = V4L2FrmSizeEnum()
        fs.index = index
        fs.pixel_format = pixel
        try:
            _ioctl(fd, VIDIOC_ENUM_FRAMESIZES, fs)
        except OSError:
            break
        if fs.type == 1:  # discret
            w, h = int(fs.u.discrete.width), int(fs.u.discrete.height)
            if w <= 0 or h <= 0:
                break
            sizes.append(SizeCaps(w, h, _enum_intervals(fd, fourcc, w, h)))
        elif fs.type in (2, 3):  # pas à pas / continu
            sw = fs.u.stepwise
            minw, maxw = int(sw.min_width), int(sw.max_width)
            minh, maxh = int(sw.min_height), int(sw.max_height)
            cand: list[tuple[int, int]] = [(maxw, maxh)]
            for cw, ch in _COMMON_SIZES:
                if minw <= cw <= maxw and minh <= ch <= maxh and (cw, ch) not in cand:
                    cand.append((cw, ch))
            for cw, ch in cand:
                if cw > 0 and ch > 0:
                    sizes.append(SizeCaps(cw, ch, _enum_intervals(fd, fourcc, cw, ch)))
            break
        else:
            break
        index += 1
    sizes.sort(key=lambda s: (-s.width * s.height, -s.width))
    return sizes


# Repli pour les dongles sans VIDIOC_ENUM_FRAMESIZES (ex. MACROSILICON MS2109) :
# on essaie VIDIOC_S_FMT sur des tailles courantes et on lit la taille réellement
# acceptée par VIDIOC_G_FMT (le pilote ramène à la taille supportée la plus proche),
# puis la cadence via VIDIOC_S_PARM. C'est la même stratégie que GStreamer.

_PROBE_SIZES = (
    (3840, 2160), (2560, 1440), (2048, 1536), (1920, 1200), (1920, 1080),
    (1360, 768), (1280, 1024), (1280, 960), (1280, 720), (1024, 768),
    (1024, 576), (960, 540), (800, 600), (720, 576), (720, 480),
    (640, 480), (640, 360), (480, 360), (320, 240),
)

_PROBE_FPS = (60, 50, 30, 25, 24, 15)


def _get_format(fd: int) -> Optional[V4L2Format]:
    fmt = V4L2Format()
    fmt.type = 1  # V4L2_BUF_TYPE_VIDEO_CAPTURE
    try:
        _ioctl(fd, VIDIOC_G_FMT, fmt)
    except OSError:
        return None
    return fmt


def _set_format(fd: int, pixel: int, width: int, height: int) -> Optional[V4L2Format]:
    """Applique un format vidéo (S_FMT) et renvoie le format réellement accepté."""
    fmt = V4L2Format()
    fmt.type = 1
    fmt.u.pix.width = width
    fmt.u.pix.height = height
    fmt.u.pix.pixelformat = pixel
    try:
        _ioctl(fd, VIDIOC_S_FMT, fmt)
    except OSError:
        return None
    return fmt


def _probe_fps_by_parm(fd: int, pixel: int, width: int, height: int) -> list[Fps]:
    """Cadences acceptées pour une taille donnée, via VIDIOC_S_PARM."""
    if _set_format(fd, pixel, width, height) is None:
        return []
    out: list[Fps] = []
    for cand in _PROBE_FPS:
        sp = V4L2Streamparm()
        sp.type = 1
        sp.u.capture.timeperframe.numerator = 1
        sp.u.capture.timeperframe.denominator = cand
        try:
            _ioctl(fd, VIDIOC_S_PARM, sp)
        except OSError:
            break  # S_PARM non pris en charge : valeur par défaut ci-dessous
        fps = _make_fps(sp.u.capture.timeperframe.numerator, sp.u.capture.timeperframe.denominator)
        if fps and all(abs(fps.value - e.value) > 0.01 for e in out):
            out.append(fps)
    if not out:
        # aucun moyen d'interroger la cadence : 30 i/s est le standard de ces dongles
        out = [_fps_from_int(30)]
    return out


def _probe_sizes_by_fmt(fd: int, fourcc: str) -> list[SizeCaps]:
    """Énumère les tailles d'un format sans passer par VIDIOC_ENUM_FRAMESIZES."""
    pixel = int.from_bytes(fourcc.encode("ascii", "replace")[:4].ljust(4, b" "), "little")
    original = _get_format(fd)
    found: dict[tuple[int, int], list[Fps]] = {}
    for w, h in _PROBE_SIZES:
        got = _set_format(fd, pixel, w, h)
        if got is None:
            continue
        key = (int(got.u.pix.width), int(got.u.pix.height))
        if key[0] > 0 and key[1] > 0:
            found.setdefault(key, [])
    for (w, h) in list(found):
        found[(w, h)] = _probe_fps_by_parm(fd, pixel, w, h)
    if original is not None:
        # restaurer le format actif pour ne pas perturber un éventuel flux
        _set_format(fd, original.u.pix.pixelformat, original.u.pix.width, original.u.pix.height)
    sizes = [SizeCaps(w, h, fps) for (w, h), fps in found.items()]
    sizes.sort(key=lambda s: (-s.width * s.height, -s.width))
    return sizes


def probe_formats(dev_path: str) -> list[FormatCaps]:
    """Interroge le périphérique pour lister formats, résolutions et cadences."""
    fd = None
    last_err: OSError | None = None
    for flags in (os.O_RDWR | os.O_NONBLOCK, os.O_RDONLY | os.O_NONBLOCK):
        try:
            fd = os.open(dev_path, flags)
            break
        except OSError as exc:
            last_err = exc
    if fd is None:
        raise last_err if last_err else OSError(errno.EIO, f"ouverture impossible: {dev_path}")
    try:
        formats: list[FormatCaps] = []
        for code, desc in _enum_fourccs(fd):
            info = fourcc_info(code)
            if info is not None:
                sizes = _enum_sizes(fd, code)
                if not sizes:
                    # dongle sans VIDIOC_ENUM_FRAMESIZES (ex. MS2109) : sondage
                    # direct S_FMT/G_FMT + S_PARM, comme le negotiate de GStreamer
                    sizes = _probe_sizes_by_fmt(fd, code)
                formats.append(
                    FormatCaps(
                        fourcc=code,
                        label=info.label,
                        description=info.description or desc,
                        supported=True,
                        compressed=info.compressed,
                        sizes=sizes,
                    )
                )
            else:
                formats.append(
                    FormatCaps(
                        fourcc=code,
                        label=desc or code,
                        description=f"{desc or code} (non pris en charge par HDMI Cast)",
                        supported=False,
                    )
                )
        return formats
    finally:
        try:
            os.close(fd)
        except OSError:
            pass


def probe_device(dev_path: str, sys_video_dir: str, index: int = 0, name: str = "") -> VideoDevice | None:
    """Construit un VideoDevice complet pour un nœud /dev/videoN."""
    usb = read_usb_info(sys_video_dir)
    device = VideoDevice(path=dev_path, name=name, index=index, **usb)

    fd = None
    for flags in (os.O_RDWR | os.O_NONBLOCK, os.O_RDONLY | os.O_NONBLOCK):
        try:
            fd = os.open(dev_path, flags)
            break
        except OSError:
            fd = None
    if fd is None:
        device.is_capture = False
        device.error = "périphérique non accessible"
        return device
    try:
        caps = _query_caps(fd)
    finally:
        os.close(fd)
    if caps is None:
        device.is_capture = False
        device.error = "capacités V4L2 illisibles"
        return device
    driver, card, bus, _all_caps, eff = caps
    device.driver = driver
    device.card = card
    device.bus_info = bus
    device.is_capture = _is_capture_caps(eff)
    if not device.is_capture:
        return device
    if not device.name:
        device.name = card or os.path.basename(dev_path)
    try:
        device.formats = probe_formats(dev_path)
    except OSError as exc:
        device.error = str(exc)
        device.formats = []
    return device


def _natural_key(path: str):
    m = re.search(r"(\d+)$", path)
    return (int(m.group(1)) if m else 0, path)


def scan_devices() -> list[VideoDevice]:
    """Énumère tous les périphériques de capture vidéo V4L2 présents."""
    devices: list[VideoDevice] = []
    nodes = sorted(glob.glob("/sys/class/video4linux/video*"), key=_natural_key)
    for sysdir in nodes:
        node = os.path.basename(sysdir)
        dev_path = f"/dev/{node}"
        name = _read_text(os.path.join(sysdir, "name"))
        try:
            index = int(_read_text(os.path.join(sysdir, "index"), "0") or 0)
        except ValueError:
            index = 0
        if not os.path.exists(dev_path):
            continue
        dev = probe_device(dev_path, sysdir, index=index, name=name)
        if dev is not None and dev.is_capture:
            devices.append(dev)
    return devices


# --------------------------------------------------------------------------- choix du mode optimal
@dataclass(frozen=True)
class ModeChoice:
    fourcc: str
    width: int
    height: int
    fps_num: int
    fps_den: int
    reason: str

    @property
    def fps(self) -> Fps:
        """Cadence sous forme d'intervalle V4L2 (num/den secondes par image)."""
        return Fps(self.fps_num, self.fps_den)

    @property
    def gst_num(self) -> int:
        """Numérateur de la fraction GStreamer framerate = gst_num/gst_den."""
        return int(self.fps_den)

    @property
    def gst_den(self) -> int:
        return int(self.fps_num)

    @property
    def label(self) -> str:
        info = fourcc_info(self.fourcc)
        fmt = info.label if info else self.fourcc
        return f"{self.width}×{self.height} @ {self.fps.label} · {fmt}"


def _pick_fps(options: Iterable[Fps]) -> Fps | None:
    opts = list(options)
    if not opts:
        return None
    preferred = (60.0, 50.0, 30.0, 25.0, 24.0)
    return min(opts, key=lambda f: (min(abs(f.value - p) for p in preferred), -f.value))


def format_preference(dev: VideoDevice) -> tuple[str, ...]:
    """Ordre de préférence des formats selon le lien USB."""
    if dev.is_usb3:
        # Lien rapide : privilégier le flux brut (pas de décodage = latence minimale)
        return ("NV12",) + tuple(f for f in RAW_FORMAT_PRIORITY if f != "NV12") + ("MJPG", "JPEG")
    # USB 2.0 ou débit inconnu : le MJPEG est le seul moyen fiable de faire du 1080p à 30/60 i/s
    return ("MJPG", "JPEG") + RAW_FORMAT_PRIORITY


def choose_optimal_mode(dev: VideoDevice) -> ModeChoice | None:
    """Sélectionne le meilleur mode (résolution, cadence, format) pour ce périphérique."""
    fmts = dev.supported_formats()
    if not fmts:
        return None

    all_sizes = sorted(
        {(s.width, s.height) for f in fmts for s in f.sizes if s.fps},
        key=lambda wh: -(wh[0] * wh[1]),
    )
    if not all_sizes:
        return None

    # 1) privilégier la Full HD (standard Firestick), puis 1440p, 4K, 720p, puis le reste
    priority = [(1920, 1080), (2560, 1440), (3840, 2160), (1280, 720)]
    ordered = [wh for wh in priority if wh in all_sizes] + [wh for wh in all_sizes if wh not in priority]
    # ignorer les résolutions trop petites sauf s'il n'y a rien d'autre
    decent = [wh for wh in ordered if wh[0] >= 640 and wh[1] >= 360]
    if decent:
        ordered = decent

    pref = format_preference(dev)

    for wh in ordered:
        candidates: list[tuple[FormatCaps, Fps]] = []
        for f in fmts:
            s = f.size(*wh)
            if not s or not s.fps:
                continue
            good = [x for x in s.fps if 23.5 <= x.value <= 61.0]
            if not good:
                good = [x for x in s.fps if x.value <= 61.0]
            if not good:
                continue
            fps = _pick_fps(good)
            if fps is not None:
                candidates.append((f, fps))
        if not candidates:
            continue
        candidates.sort(key=lambda c: (pref.index(c[0].fourcc) if c[0].fourcc in pref else 99, -c[1].value))
        f, fps = candidates[0]
        info = f.info
        fmt_label = info.label if info else f.label
        if dev.is_usb2:
            if f.compressed:
                why = tr("dongle USB 2.0 : MJPEG recommandé pour la Full HD (le flux brut saturerait le bus)")
            else:
                why = tr("dongle USB 2.0 : mode brut disponible à cette cadence")
        elif dev.is_usb3:
            if f.compressed:
                why = tr("lien USB 3 : aucun format brut à cette cadence, MJPEG retenu")
            else:
                why = tr("lien USB 3 : flux brut privilégié (pas de décodage, latence minimale)")
        else:
            why = tr("meilleur mode annoncé par le périphérique")
        return ModeChoice(f.fourcc, wh[0], wh[1], fps.num, fps.den, f"{fmt_label} {why}")
    return None


def quick_signature() -> tuple:
    """Empreinte légère de sysfs pour détecter un branchement/débranchement sans ioctl."""
    sig: list[tuple] = []
    for sysdir in glob.glob("/sys/class/video4linux/video*"):
        node = os.path.basename(sysdir)
        try:
            name = _read_text(os.path.join(sysdir, "name"))
        except Exception:
            name = ""
        sig.append((node, name, os.path.exists(f"/dev/{node}")))
    return tuple(sorted(sig))


def find_matching_device(devices: list[VideoDevice], key: str, path: str | None = None) -> VideoDevice | None:
    for d in devices:
        if key and d.key == key:
            return d
    if path:
        for d in devices:
            if d.path == path:
                return d
    return None


__all__ = [
    "Fps",
    "FormatCaps",
    "FourccInfo",
    "ModeChoice",
    "SizeCaps",
    "VideoDevice",
    "choose_optimal_mode",
    "find_matching_device",
    "format_preference",
    "fourcc_info",
    "quick_signature",
    "fourcc_str",
    "probe_device",
    "probe_formats",
    "_probe_sizes_by_fmt",
    "_probe_fps_by_parm",
    "read_usb_info",
    "scan_devices",
    "usb_speed_label",
]
