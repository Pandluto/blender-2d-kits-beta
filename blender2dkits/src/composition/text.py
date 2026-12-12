"""blender2dkits.text - editable text layers for 2D motion graphics (Blender 5.3, headless-safe).

Two engines, one API:

* ``engine='raster'``: an image plane. The glyphs are rasterised outside Blender (SVG -> PNG with sharp/librsvg run
  through Node, the same stack a browser-based renderer uses) and shown as a texture. Pixel-for-pixel stable, matches the browser.
* ``engine='native'``: a Blender text object (FONT curve), optionally on a path (Text on Curve). Fully live in the UI.

Text layers are core layers (``blender2dkits.core``): they use core's ``LayerMaterial`` (emission of CSS code values, a
keyframable "Opacity" node), are registered with ``core.register_layer`` (``k2d_z`` = stack order, ``k2d_blend``,
``k2d_blur`` / ``k2d_soft``) and are blended, blurred and decoded by ``core.finalize`` / ``core.render``. The ``k2d_z``
property is shared with core on purpose (it is the one stacking property of every layer); all text *source*
parameters live under ``k2d_text_*`` (``k2d_text_text``, ``k2d_text_font``, ...), plus ``k2d_kind = 'text'``.
Edit the properties (UI or script), then call ``refresh_text(obj)`` / ``refresh_all(scene)``: the raster is
regenerated and the texture swapped; a native object just gets its curve data updated. z, blend, blur and keyframes
survive a refresh. Nothing here needs a UI context.

Units: ``size_px``, ``x``, ``y``, ``tracking``, ``line_height`` are output pixels (origin top-left, y down).
``(x, y)`` is the baseline anchor of the first line (left / centre / right according to ``align``) by default, or a
point of the ink box with ``anchor='ink-center'`` etc. (see ``parse_anchor``). ``body={frame: text}`` switches the string
per frame and ``reveal={frame: n}`` / ``type_on`` types it in, both inside one layer (raster engine: one atlas texture,
keyed selector); see docs/reference/composition/text.md.

Colour contract (CONTRACT.md): the materials emit CSS sRGB *code values* (image texture is read as Non-Color, native
colour is written unconverted). ``core.render`` / ``core.finalize`` decode once at the end. A scene that is rendered
without ``finalize`` (a text-only test scene) should use view transform 'Raw' to show the code values unchanged.

External tools (raster engine only): Node (``BLENDER2DKITS_NODE`` env, PATH, C:/Program Files/nodejs/node.exe, or Homebrew's
/opt/homebrew/bin/node and /usr/local/bin/node) and the sharp module (discovery order: ``SHARP_MODULE`` env (explicit
override), ``BLENDER2DKITS_SHARP`` env, ``<BLENDER2DKITS_HOME>/node_modules/sharp``, a ``node_modules/sharp`` next to the repo
(in the folder that contains ``blender2dkits/``), the global npm root; a clear error lists what was searched when none loads).
``BLENDER2DKITS_HOME`` (env, default ``~/.blender2dkits``) is the per-machine folder for sharp. blender2dkits ships no fonts: it borrows the system font folders (Windows, macOS, Linux) and any
folder the user adds with ``BLENDER2DKITS_FONT_DIRS`` (';'-separated), e.g. the fonts of another installed program.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

import bpy

from . import core, fx

S = 0.01            # Blender units per pixel
LAYER_DZ = 0.01     # z step per layer index
NATIVE_EM = 4.0 / 3.0   # Blender FONT size 1.0 = 0.75 em: native size = size_px * S * NATIVE_EM
CACHE_VERSION = 4
ATLAS_MAX = 8192        # px, one side of the body atlas texture (see docs/reference/composition/text.md)
INK_PASSES = 5          # ink anchoring: render-measure-correct iterations (converges in 2-3)
INK_TOL = 0.02          # px
PREFIX = "k2d_text_"    # text source parameters; core owns k2d_z / k2d_blend / k2d_blur / k2d_soft / k2d_origin
OLD_PREFIX = "k2d_"     # names used before the integration (migrated on refresh)

_HERE = Path(__file__).resolve().parents[2]
_LAB = _HERE.parent
BLENDER2DKITS_HOME = Path(os.environ.get("BLENDER2DKITS_HOME") or Path.home() / ".blender2dkits")   # per-machine deps (sharp)
# blender2dkits ships no fonts: borrow the system folders; users add others (another program's fonts) via BLENDER2DKITS_FONT_DIRS
SYSTEM_FONT_DIRS = ([os.path.join(os.environ.get("WINDIR", "C:/Windows"), "Fonts").replace("\\", "/"),
                     os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft/Windows/Fonts").replace("\\", "/")]
                    if os.name == "nt" else
                    [str(Path.home() / "Library/Fonts"), "/Library/Fonts", "/System/Library/Fonts",
                     "/System/Library/Fonts/Supplemental", str(Path.home() / ".fonts"), "/usr/share/fonts"])
FONT_DIRS = list(SYSTEM_FONT_DIRS)

# short names -> file names inside FONT_DIRS
FONT_ALIASES = {
    "Barlow": "Barlow-Bold.ttf", "Barlow Bold": "Barlow-Bold.ttf", "Barlow SemiBold": "Barlow-SemiBold.ttf", "Barlow Black": "Barlow-Black.ttf",
    "DINish": "DINish-Bold.ttf", "DINish Black": "DINish-Black.ttf",
    "IBM Plex Mono": "IBMPlexMono-Regular.ttf", "IBM Plex Mono SemiBold": "IBMPlexMono-SemiBold.ttf",
    "Segoe UI": "segoeui.ttf", "Segoe UI Bold": "segoeuib.ttf",
    "Times New Roman": "times.ttf", "Times New Roman Bold": "timesbd.ttf",
    "Microsoft YaHei": "msyh.ttc", "YaHei": "msyh.ttc", "Microsoft YaHei Bold": "msyhbd.ttc",
    # Chinese display faces that are not YaHei and not song / kai / fangsong styles (nothing is shipped: these are file names looked
    # up in FONT_DIRS / BLENDER2DKITS_FONT_DIRS, install the font or point the env var at a folder that has it).
    "Noto Sans SC": "NotoSansSC-VF.ttf",
    "OPlus Sans": "OPlusSans3-Bold.ttf", "OPlus Sans Bold": "OPlusSans3-Bold.ttf", "OPlus Sans Medium": "OPlusSans3-Medium.ttf",
    "OPlus Sans Regular": "OPlusSans3-Regular.ttf",
    "DINish Expanded": "DINishExpanded-Bold.ttf", "DINish Expanded Black": "DINishExpanded-Black.ttf",
    "DINish Expanded Regular": "DINishExpanded-Regular.ttf",
    "Inter": "Inter-Variable.ttf", "Inter Bold": "Inter-Bold.otf",
}

RASTER_DIR: str | None = None   # set with set_raster_dir()


def set_raster_dir(path):
    """Folder for the generated PNGs (default: next to the .blend, see raster_dir())."""
    global RASTER_DIR
    RASTER_DIR = str(path) if path else None


def raster_dir() -> Path:
    """RASTER_DIR if set; else ``<blend folder>/<blend name>_text`` when the file is saved; else a temp folder."""
    if RASTER_DIR:
        d = Path(RASTER_DIR)
    elif bpy.data.filepath:
        bp = Path(bpy.data.filepath)
        d = bp.parent / (bp.stem + "_text")
    else:
        d = Path(tempfile.gettempdir()) / "blender2dkits_text"
    d.mkdir(parents=True, exist_ok=True)
    return d


# ---------------------------------------------------------------------------------------------------------- fonts
def _font_dirs():
    extra = [p for p in os.environ.get("BLENDER2DKITS_FONT_DIRS", "").split(";") if p]
    return extra + FONT_DIRS


def font_dirs():
    """Return the current font search directories, with user-configured directories first."""
    return list(_font_dirs())


def _read_font_meta(path):
    """(family, weight, italic) from the name/OS2 tables of a .ttf/.otf/.ttc (first face)."""
    with open(path, "rb") as f:
        head = f.read(16)
        base = struct.unpack(">I", head[12:16])[0] if head[:4] == b"ttcf" else 0
        f.seek(base)
        d = f.read(12)
        n = struct.unpack(">H", d[4:6])[0]
        dirdata = f.read(16 * n)
        tabs = {}
        for i in range(n):
            tabs[dirdata[16 * i:16 * i + 4]] = struct.unpack(">II", dirdata[16 * i + 8:16 * i + 16])

        def table(tag):
            if tag not in tabs:
                return b""
            f.seek(tabs[tag][0])
            return f.read(tabs[tag][1])

        nm, os2 = table(b"name"), table(b"OS/2")
    names = {}
    if nm:
        count, so = struct.unpack(">HH", nm[2:6])
        for i in range(count):
            pid, eid, lid, nid, ln, no = struct.unpack(">HHHHHH", nm[6 + 12 * i:18 + 12 * i])
            raw = nm[so + no:so + no + ln]
            if pid == 3 and lid == 0x409:
                names.setdefault(nid, raw.decode("utf-16-be", "ignore"))
            elif pid == 1 and nid not in names:
                names[nid] = raw.decode("latin-1", "ignore")
    weight, italic = 400, False
    if os2:
        weight = struct.unpack(">H", os2[4:6])[0]
        italic = bool(struct.unpack(">H", os2[62:64])[0] & 1)
    return names.get(16) or names.get(1) or Path(path).stem, weight or 400, italic


def resolve_font(font, family=None, weight=None):
    """Font spec -> dict(path, family, weight, italic). ``font`` = alias, file name, or absolute path."""
    cand = []
    f = str(font)
    if os.path.isabs(f):
        cand.append(f)
    for d in _font_dirs():
        for name in (FONT_ALIASES.get(f), f, f + ".ttf", f + ".otf", f + ".ttc"):
            if name:
                cand.append(os.path.join(d, name))
    for c in cand:
        if os.path.isfile(c):
            fam, w, it = _read_font_meta(c)
            return {"path": c.replace("\\", "/"), "family": family or fam, "weight": int(weight or w), "italic": it}
    raise FileNotFoundError(f"blender2dkits.text: font {font!r} not found (looked in {_font_dirs()})")


def advances(path, text, size_px, tracking=0.0):
    """Per-character pen advance in px (no kerning), from the actual font file, plus tracking."""
    import blf
    fid = blf.load(path)     # returns the existing id when already loaded; ids do not survive a file reset
    blf.size(fid, 2000)
    out, prev = [], 0.0
    for i in range(1, len(text) + 1):
        w = blf.dimensions(fid, text[:i])[0]
        out.append((w - prev) * size_px / 2000.0 + tracking)
        prev = w
    return out


# ---------------------------------------------------------------------------------------------------- parameters
def _hex(color):
    """Any colour `core.rgba` accepts ('#rgb', '#rgba', '#rrggbb', '#rrggbbaa', CSS names, 'rgb()' / 'rgba()', 'hsl()' /
    'hsla()', 'transparent', 'color(xyz-d65 ...)') or an (r,g,b[,a]) tuple (floats 0..1 or ints 0..255) -> '#rrggbbaa'
    (8-bit, rounded)."""
    if isinstance(color, str):
        s = color.lstrip("#")
        if len(s) == 3:
            s = "".join(c * 2 for c in s)
        if len(s) == 6:
            s += "ff"
        if len(s) != 8 or not re.fullmatch(r"[0-9a-fA-F]{8}", s):
            try:
                color = core.rgba(color)          # CSS names, rgb() / hsl(), '#rgba', color(xyz-d65 ...)
            except (ValueError, TypeError, IndexError):
                raise ValueError(f"bad colour {color!r}") from None
        else:
            return "#" + s.lower()
    c = list(color) + [1.0] * (4 - len(color))
    if max(c) > 1.0:
        c = [v / 255.0 for v in c]
    return "#" + "".join(f"{int(round(max(0, min(1, v)) * 255)):02x}" for v in c[:4])


def _rgba(hexstr):
    s = hexstr.lstrip("#")
    return tuple(int(s[i:i + 2], 16) / 255.0 for i in (0, 2, 4, 6))


def arc_curve(cx, cy, r, a0, a1):
    """Cubic-Bezier points (list of (x, y) px) for a circular arc, angles in degrees (screen: 0 = +x, 90 = down).

    Text runs from a0 to a1; use it as ``curve`` after subtracting the text anchor (or anchor at (cx, cy)).
    """
    n = max(1, int(math.ceil(abs(a1 - a0) / 90.0)))
    step = math.radians(a1 - a0) / n
    k = 4.0 / 3.0 * math.tan(step / 4.0)
    pts = []
    for i in range(n):
        t0 = math.radians(a0) + i * step
        t1 = t0 + step
        p0 = (cx + r * math.cos(t0), cy + r * math.sin(t0))
        p3 = (cx + r * math.cos(t1), cy + r * math.sin(t1))
        p1 = (p0[0] - k * r * math.sin(t0), p0[1] + k * r * math.cos(t0))
        p2 = (p3[0] + k * r * math.sin(t1), p3[1] - k * r * math.cos(t1))
        if i == 0:
            pts.append(p0)
        pts += [p1, p2, p3]
    return pts


def _check_curve(curve):
    pts = [(float(a), float(b)) for a, b in curve]
    if len(pts) < 4 or (len(pts) - 1) % 3:
        raise ValueError("curve needs 3n+1 points (cubic Bezier segments: p0,c1,c2,p1,c1,c2,p2...)")
    return pts


_PROPS = {  # property suffix (after k2d_text_) -> type; z is core's k2d_z, not part of this namespace
    "text": str, "font": str, "family": str, "weight": int, "size_px": float, "x": float, "y": float,
    "color": str, "tracking": float, "line_height": float, "align": str, "curve": str, "engine": str,
    "anchor": str, "body": str, "reveal": str, "stroke": str,
}


def _migrate(obj):
    """Rename the pre-integration properties (k2d_text -> k2d_text_text, k2d_x -> k2d_text_x, ...)."""
    if obj.get("k2d_kind") != "text":
        return
    for k in list(_PROPS) + ["applied", "applied_xy"]:
        old, new = OLD_PREFIX + k, PREFIX + k
        if old in obj and new not in obj:
            obj[new] = obj[old]
            del obj[old]


def _read_params(obj):
    g = lambda k, d=None: obj.get(PREFIX + k, d)
    curve = g("curve", "")
    return {
        "text": str(g("text", "")), "font": str(g("font", "Barlow")), "family": str(g("family", "")) or None,
        "weight": int(g("weight", 0)) or None, "size_px": float(g("size_px", 32)), "x": float(g("x", 0)),
        "y": float(g("y", 0)), "z": float(obj.get("k2d_z", 0)), "color": _hex(g("color", "#ffffff")),
        "tracking": float(g("tracking", 0)), "line_height": float(g("line_height", 0)) or None,
        "align": str(g("align", "left")), "curve": _check_curve(json.loads(curve)) if curve else None,
        "engine": str(g("engine", "raster")),
        "anchor": str(g("anchor", "baseline-left")) or "baseline-left",
        "body": _table(g("body", ""), str), "reveal": _table(g("reveal", ""), int),
        "stroke": _norm_stroke(g("stroke", "")),
    }


def _write_params(obj, p):
    obj["k2d_kind"] = "text"
    for k, v in p.items():
        if k == "z":
            continue
        if k == "curve":
            v = json.dumps([[round(a, 4), round(b, 4)] for a, b in v]) if v else ""
        elif k in ("body", "reveal"):
            v = json.dumps({str(f): x for f, x in sorted(v.items())}, ensure_ascii=False) if v else ""
        elif k == "stroke":
            if not v and PREFIX + "stroke" not in obj:
                continue                    # layers without a stroke keep the property set they always had
            v = json.dumps(v) if v else ""
        elif v is None:
            v = "" if k == "family" else 0
        obj[PREFIX + k] = v
    ui = obj.id_properties_ui(PREFIX + "align")
    ui.update(description="left | center | right")
    ui = obj.id_properties_ui(PREFIX + "engine")
    ui.update(description="raster | native")
    ui = obj.id_properties_ui(PREFIX + "line_height")
    ui.update(description="px, 0 = 1.2 x size_px")
    ui = obj.id_properties_ui(PREFIX + "anchor")
    ui.update(description="baseline-left | ink-center | ink-left | ink-right | ink-top-left | ... (see docs/reference/composition/text.md)")
    ui = obj.id_properties_ui(PREFIX + "body")
    ui.update(description='JSON {"frame": "text"}: the shown string from that frame on (empty = constant text)')
    ui = obj.id_properties_ui(PREFIX + "reveal")
    ui.update(description='JSON {"frame": n_chars}: type-on, the first n characters are shown from that frame on')
    ui = obj.id_properties_ui(PREFIX + "curve")
    ui.update(description="JSON [[x,y],...] cubic Bezier points, px relative to (x, y); empty = straight text")
    if PREFIX + "stroke" in obj:
        ui = obj.id_properties_ui(PREFIX + "stroke")
        ui.update(description='JSON {"width": px, "color": "#rrggbbaa", "order": "normal" | "stroke"}; empty = no stroke')


def _line_height(p):
    return p["line_height"] or 1.2 * p["size_px"]


def _table(raw, typ):
    """Frame table from a JSON string / dict / None -> {int frame: typ(value)} sorted by frame."""
    if not raw:
        return {}
    d = json.loads(raw) if isinstance(raw, str) else raw
    return {int(k): typ(v) for k, v in sorted(d.items(), key=lambda kv: int(kv[0]))}


_V = {"top": "t", "bottom": "b", "middle": "m"}
_H = {"left": "l", "center": "c", "right": "r"}


def parse_anchor(anchor):
    """Anchor name -> ``(mode, h, v)``: mode 'baseline' | 'ink', h in l/c/r, v in t/m/b (None for baseline).

    'baseline-left' (also 'baseline'): (x, y) is the baseline origin of the first line, ``align`` decides left/centre/right
    (the default and the pre-2026-12 behaviour). 'ink-center' / 'ink-left' / 'ink-right': (x, y) is the centre of the ink
    box's edge/centre horizontally and its vertical centre. 'ink-top-left', 'ink-top-center', 'ink-top-right',
    'ink-bottom-left', ... 'ink-middle-left' (= 'ink-left') pick the corner / edge point of the ink box.
    """
    a = str(anchor).strip().lower().replace("_", "-")
    if a in ("baseline", "baseline-left"):
        return "baseline", None, None
    parts = a.split("-")
    if parts[0] != "ink" or len(parts) not in (2, 3):
        raise ValueError(f"anchor {anchor!r}: use 'baseline-left' or 'ink-[top|middle|bottom-]left|center|right'")
    v, h = ("m", parts[1]) if len(parts) == 2 else (_V.get(parts[1]), parts[2])
    if v is None or h not in _H:
        raise ValueError(f"anchor {anchor!r}: use 'baseline-left' or 'ink-[top|middle|bottom-]left|center|right'")
    return "ink", _H[h], v


def _norm_stroke(stroke, paint_order="normal"):
    """Text stroke -> None or {"width": px, "color": "#rrggbbaa", "order": "normal" | "stroke"}.

    Accepts None / "" (no stroke), ``(width, color)``, ``(width, color, order)``, the stored JSON string or its dict.
    ``order`` is CSS ``paint-order``: 'normal' (stroke painted over the fill, like ``-webkit-text-stroke``: half the width
    eats into the glyph) or 'stroke' (``paint-order: stroke``: stroke under the fill, only the outer half shows)."""
    if not stroke:
        return None
    if isinstance(stroke, str):
        stroke = json.loads(stroke)
    if isinstance(stroke, dict):
        w, c, order = stroke["width"], stroke["color"], stroke.get("order", paint_order)
    else:
        if len(stroke) not in (2, 3):
            raise ValueError("stroke: (width_px, color) or (width_px, color, 'normal' | 'stroke')")
        w, c = stroke[0], stroke[1]
        order = stroke[2] if len(stroke) == 3 else paint_order
    order = {"normal": "normal", "fill": "normal", "fill stroke": "normal", "stroke": "stroke",
             "stroke fill": "stroke"}.get(str(order).strip().lower())
    if order is None:
        raise ValueError("stroke order / paint_order: 'normal' (stroke over fill) or 'stroke' (stroke under fill)")
    w = float(w)
    if not w > 0:
        raise ValueError("stroke width must be > 0 px")
    return {"width": w, "color": _hex(c), "order": order}


def _validate(p):
    parse_anchor(p["anchor"])
    if p.get("stroke") and p["engine"] == "native":
        raise ValueError("stroke needs engine='raster' (it is painted by the SVG rasteriser)")
    if p["body"] and p["reveal"]:
        raise ValueError("body and reveal cannot be combined (reveal counts characters of one string)")
    if p["reveal"] and p["curve"]:
        raise ValueError("reveal is not supported for text on a curve")
    if p["engine"] == "native" and (p["body"] or p["reveal"]):
        raise ValueError("body / reveal need engine='raster' (Blender cannot animate a text object's body string)")


# ----------------------------------------------------------------------------------------------- raster engine
def _esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _bezier_polyline(pts, per=96):
    out = []
    for i in range(0, len(pts) - 1, 3):
        p0, p1, p2, p3 = pts[i:i + 4]
        for j in range(per + (1 if i + 3 == len(pts) - 1 else 0)):
            t = j / per
            u = 1 - t
            out.append((u ** 3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t ** 3 * p3[0],
                        u ** 3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t ** 3 * p3[1]))
    return out


def _char_layout(p, font, text, sx, sy):
    """Type-on layout: per line the baseline y and the pen x of every character (anchor-relative px).

    Positions come from the font's advance widths (no kerning) plus tracking, so the glyph boxes ``[x, x + adv)`` are
    exact by construction; ``align`` shifts the line about ``sx``."""
    size, lh, lines = p["size_px"], _line_height(p), []
    for i, ln in enumerate(text.split("\n")):
        adv = advances(font["path"], ln, size, p["tracking"]) if ln else []
        total = sum(adv)
        x = {"left": sx, "center": sx - total / 2, "right": sx - total}[p["align"]]
        xs = []
        for a in adv:
            xs.append(x)
            x += a
        lines.append({"y": sy + i * lh, "xs": xs, "adv": adv, "chars": ln})
    return lines


def _build_svg(p, text, font, sx, sy, kx=0, ky=0):
    """SVG for one string. The text origin is (sx, sy) px relative to the integer anchor; the canvas origin is the
    integer (kx, ky) further along (ink anchoring moves it with the text). Returns svg, ox, oy (canvas origin,
    anchor-relative px; pixel i of the render is anchor x = ox + i), w, h."""
    size, lines = p["size_px"], text.split("\n")
    fam = _esc(font["family"])
    style = f'font-family="{fam}" font-weight="{font["weight"]}" font-size="{size:g}"' + \
            (' font-style="italic"' if font["italic"] else "")
    rgba = _rgba(p["color"])
    fill = f'fill="#{p["color"][1:7]}" fill-opacity="{rgba[3]:g}"'
    st = p.get("stroke")
    if st:          # CSS -webkit-text-stroke (+ paint-order), drawn by librsvg: miter joins, limit 4 (SVG / CSS default)
        fill += (f' stroke="#{st["color"][1:7]}" stroke-opacity="{_rgba(st["color"])[3]:g}" stroke-width="{st["width"]:g}"'
                 + (' paint-order="stroke"' if st["order"] == "stroke" else ""))
    body = []
    ink_mode = parse_anchor(p["anchor"])[0] == "ink"
    extra = 2.0 if ink_mode else 0.0        # slack for the shifted ink layout
    if st:
        extra += 2.0 * st["width"] + 1.0    # a miter join reaches at most limit / 2 = 2 stroke widths out
    if p["curve"]:
        poly = _bezier_polyline(p["curve"])
        cum = [0.0]
        for a, b in zip(poly, poly[1:]):
            cum.append(cum[-1] + math.hypot(b[0] - a[0], b[1] - a[1]))
        total = cum[-1]
        text = text.replace("\n", " ")
        adv = advances(font["path"], text, size, p["tracking"])
        width = sum(adv)
        s0 = {"left": 0.0, "center": (total - width) / 2, "right": total - width}[p["align"]]
        pos, k = s0, 0
        for ch, a in zip(text, adv):
            mid = pos + (a - p["tracking"]) / 2 + 0
            pos += a
            if ch.isspace():
                continue
            while k < len(cum) - 2 and cum[k + 1] < mid:
                k += 1
            seg = cum[k + 1] - cum[k] or 1.0
            t = max(0.0, min(1.0, (mid - cum[k]) / seg)) if mid <= total else (mid - cum[k]) / seg
            (ax, ay), (bx, by) = poly[k], poly[k + 1]
            px_, py_ = ax + (bx - ax) * t + sx, ay + (by - ay) * t + sy
            ang = math.degrees(math.atan2(by - ay, bx - ax))
            body.append(f'<text transform="translate({px_:.4f},{py_:.4f}) rotate({ang:.4f})" x="0" y="0" '
                        f'text-anchor="middle" {style} {fill}>{_esc(ch)}</text>')
        xs = [q[0] for q in poly]
        ys = [q[1] for q in poly]
        pad = size * 1.6 + 4 + extra
        x0, x1, y0, y1 = min(xs) - pad, max(xs) + pad, min(ys) - pad, max(ys) + pad
    else:
        lh = _line_height(p)
        maxw = 0.0
        if p["reveal"]:
            for ln in _char_layout(p, font, text, sx, sy):
                maxw = max(maxw, sum(ln["adv"]))
                for ch, x in zip(ln["chars"], ln["xs"]):
                    if not ch.isspace():
                        body.append(f'<text x="{x:.4f}" y="{ln["y"]:.4f}" {style} {fill}>{_esc(ch)}</text>')
        else:
            anchor = {"left": "start", "center": "middle", "right": "end"}[p["align"]]
            for i, ln in enumerate(lines):
                maxw = max(maxw, sum(advances(font["path"], ln, size, p["tracking"])) if ln else 0.0)
                body.append(f'<text x="{sx:.4f}" y="{sy + i * lh:.4f}" text-anchor="{anchor}" xml:space="preserve" '
                            f'letter-spacing="{p["tracking"]:g}" {style} {fill}>{_esc(ln)}</text>')
        pad = size * 0.6 + 4 + extra
        half = maxw + pad
        x0 = {"left": -pad, "center": -half, "right": -half}[p["align"]]
        x1 = {"left": half, "center": half, "right": pad}[p["align"]]
        y0, y1 = -size * 1.4 - pad, (len(lines) - 1) * lh + size * 0.7 + pad
    cx, cy = math.floor(x0) + kx, math.floor(y0) + ky
    w, h = math.ceil(x1) - math.floor(x0), math.ceil(y1) - math.floor(y0)
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="{cx} {cy} {w} {h}">'
           f'{"".join(body)}</svg>')
    return svg, cx, cy, w, h


_NODE_JS = r"""
const fs=require('fs');
const job=JSON.parse(fs.readFileSync(process.argv[2],'utf8'));
const sharp=require(job.sharp);
(async()=>{
  const res=[], crops=[];
  for(const it of job.items){
    const {data,info}=await sharp(Buffer.from(it.svg)).ensureAlpha().raw().toBuffer({resolveWithObject:true});
    const W=info.width,H=info.height;
    const cm=new Uint8Array(W), rm=new Uint8Array(H);
    for(let y=0;y<H;y++)for(let x=0;x<W;x++){
      const a=data[(y*W+x)*4+3];
      if(a>cm[x])cm[x]=a;
      if(a>rm[y])rm[y]=a;
    }
    let c0=0,c1=W-1,r0=0,r1=H-1;
    while(c0<W&&cm[c0]===0)c0++;
    if(c0>=W){res.push({empty:true,ink:null});crops.push(null);continue;}
    while(cm[c1]===0)c1--;
    while(rm[r0]===0)r0++;
    while(rm[r1]===0)r1--;
    const w=c1-c0+1,h=r1-r0+1;
    // ink box with sub-pixel edges: a boundary pixel of coverage a is a of a pixel wide
    const ink=[c0+1-cm[c0]/255, r0+1-rm[r0]/255, c1+cm[c1]/255, r1+rm[r1]/255];
    res.push({empty:false,left:c0,top:r0,width:w,height:h,ink});
    if(it.keep){
      const buf=Buffer.alloc(w*h*4);
      for(let y=0;y<h;y++)data.copy(buf,y*w*4,((r0+y)*W+c0)*4,((r0+y)*W+c1+1)*4);
      crops.push(buf);
    }else crops.push(null);
  }
  const atl=[];
  for(const a of job.atlases){
    let L=1e9,T=1e9,R=-1e9,B=-1e9;
    for(const id of a.ids){
      const r=res[id]; if(r.empty)continue; const it=job.items[id];
      L=Math.min(L,it.ox+r.left);T=Math.min(T,it.oy+r.top);
      R=Math.max(R,it.ox+r.left+r.width);B=Math.max(B,it.oy+r.top+r.height);
    }
    if(R<L){L=0;T=0;R=1;B=1;}
    L-=a.pad;T-=a.pad;R+=a.pad;B+=a.pad;
    const cw=R-L,ch=B-T,n=a.ids.length;
    const cols=Math.max(1,Math.min(n,Math.floor(job.atlasMax/cw))),rows=Math.ceil(n/cols);
    if(cols*cw>job.atlasMax||rows*ch>job.atlasMax)
      throw new Error('atlas too large: '+n+' strings of '+cw+'x'+ch+' px do not fit '+job.atlasMax+' px');
    const AW=cols*cw,AH=rows*ch,buf=Buffer.alloc(AW*AH*4);
    a.ids.forEach((id,k)=>{
      const r=res[id]; if(r.empty)return; const it=job.items[id];
      const dx=(k%cols)*cw+(it.ox+r.left-L), dy=Math.floor(k/cols)*ch+(it.oy+r.top-T);
      for(let y=0;y<r.height;y++)crops[id].copy(buf,((dy+y)*AW+dx)*4,y*r.width*4,(y+1)*r.width*4);
    });
    await sharp(buf,{raw:{width:AW,height:AH,channels:4}}).png({compressionLevel:6}).toFile(a.out);
    atl.push({left:L,top:T,cw,ch,cols,rows,n});
  }
  fs.writeFileSync(job.result,JSON.stringify({items:res,atlases:atl}));
})().catch(e=>{console.error(e);process.exit(1);});
"""


def _find_node():
    for c in (os.environ.get("BLENDER2DKITS_NODE"), shutil.which("node"), "C:/Program Files/nodejs/node.exe",
              "/opt/homebrew/bin/node", "/usr/local/bin/node"):
        if c and os.path.isfile(c):
            return c
    raise FileNotFoundError("blender2dkits.text: node not found (set BLENDER2DKITS_NODE)")


def _fontconfig(extra_dirs):
    d = raster_dir()
    dirs = []
    for x in list(extra_dirs) + _font_dirs():
        x = str(x).replace("\\", "/")
        if x not in dirs:
            dirs.append(x)
    conf = ('<?xml version="1.0"?><!DOCTYPE fontconfig SYSTEM "fonts.dtd"><fontconfig>' +
            "".join(f"<dir>{x}</dir>" for x in dirs) +
            f'<cachedir>{(d / "_fc").as_posix()}</cachedir></fontconfig>')
    path = d / "_fonts.conf"
    if not path.exists() or path.read_text(encoding="utf8") != conf:
        path.write_text(conf, encoding="utf8")
    return path


_NPM_ROOT = []     # one-element cache of the `npm root -g` answer ("" when unavailable)


def _npm_root_g():
    if not _NPM_ROOT:
        _NPM_ROOT.append("")
        npm = shutil.which("npm")
        if npm:
            try:
                r = subprocess.run([npm, "root", "-g"], capture_output=True, text=True, timeout=20)
                if r.returncode == 0 and r.stdout.strip():
                    _NPM_ROOT[0] = r.stdout.strip().splitlines()[-1]
            except (OSError, subprocess.SubprocessError):
                pass
    return _NPM_ROOT[0]


def _global_npm_roots():
    """Global npm ``node_modules`` folders: the usual spots first, then ``npm root -g`` (only if npm is on PATH)."""
    out = []
    if os.environ.get("APPDATA"):
        out.append(Path(os.environ["APPDATA"]) / "npm" / "node_modules")
    if os.name != "nt":
        out += [Path("/opt/homebrew/lib/node_modules"), Path("/usr/local/lib/node_modules"), Path("/usr/lib/node_modules"),
                Path.home() / ".npm-global" / "lib" / "node_modules"]
    if not any((c / "sharp").is_dir() for c in out):
        p = _npm_root_g()
        if p and Path(p) not in out:
            out.append(Path(p))
    return out


def _sharp_candidates():
    """[(label, path)] in discovery order. The two env vars are explicit: if set, they are the only candidate."""
    for var in ("SHARP_MODULE", "BLENDER2DKITS_SHARP"):
        if os.environ.get(var):
            return [(var, os.environ[var])]
    c = [("BLENDER2DKITS_HOME/node_modules", BLENDER2DKITS_HOME / "node_modules" / "sharp"),
         ("node_modules next to the repo", _LAB / "node_modules" / "sharp")]
    c += [("global npm root", g / "sharp") for g in _global_npm_roots()]
    return c


def _sharp_module():
    """Path (or module name) node should require for sharp; RuntimeError telling what to set if it is missing."""
    cands = _sharp_candidates()
    for _label, c in cands:
        if os.path.exists(str(c)):
            return str(c).replace("\\", "/")
    if len(cands) == 1:
        raise RuntimeError(
            f"blender2dkits.text: the sharp module was not found at {str(cands[0][1])!r} (from {cands[0][0]}). The raster "
            "text engine needs the Node module 'sharp' (SVG -> PNG). Point BLENDER2DKITS_SHARP (or SHARP_MODULE) at the "
            "folder of an installed sharp, e.g. BLENDER2DKITS_SHARP=C:/tools/node_modules/sharp (it is passed to "
            "require()), or use engine='native'.")
    raise RuntimeError(
        "blender2dkits.text: the Node module 'sharp' (SVG -> PNG, needed by the raster text engine) was not found. "
        "Searched: " + "; ".join(f"{a}: {b}" for a, b in cands) + ". Install it with `npm install sharp` in "
        f"{BLENDER2DKITS_HOME} (see docs/install.md), or set BLENDER2DKITS_SHARP to an installed sharp folder, "
        "or use engine='native'.")


def any_font(preferred=None):
    """``preferred`` if it resolves, else the path of some plain-looking font file found in the font folders, else None.
    For tests and demos that need *a* font, not a specific one."""
    if preferred:
        try:
            resolve_font(preferred)
            return preferred
        except FileNotFoundError:
            pass
    bad = ("italic", "oblique", "symbol", "dingbat", "emoji", "wing", "webding", "marlett", "bold", "light", "black", "mono")
    good = ("arial.ttf", "segoeui.ttf", "dejavusans.ttf", "helvetica.ttc", "arialuni.ttf", "verdana.ttf")
    found = []
    for d in _font_dirs():
        try:
            names = sorted(os.listdir(d))
        except OSError:
            continue
        for n in names:
            if n.lower().endswith((".ttf", ".otf", ".ttc")):
                found.append((0 if n.lower() in good else 1 if not any(b in n.lower() for b in bad) else 2, os.path.join(d, n)))
    return min(found)[1].replace("\\", "/") if found else None


def missing_requirements(fonts=(), raster=True):
    """What this machine lacks for the raster text engine: a list of short strings, empty when everything is there.

    ``fonts``: font specs (alias, file name or path) that must resolve; ``raster``: also check Node and sharp. Tests and
    scripts use it to skip cleanly instead of crashing (see docs/install.md)."""
    miss = []
    for f in fonts:
        try:
            resolve_font(f)
        except FileNotFoundError:
            miss.append(f"font {f!r}")
    if raster:
        try:
            _find_node()
        except FileNotFoundError:
            miss.append("node")
        try:
            _sharp_module()
        except RuntimeError:
            miss.append("node module sharp")
    return miss


def _run_node(items, atlases, font_dirs):
    """items: [{svg, ox, oy, keep}], atlases: [{out, ids, pad}] -> {items: [crop box + ink box], atlases: [...]}.
    One Node process for the whole batch."""
    d = raster_dir()
    js = d / "_render.cjs"
    if not js.exists() or js.read_text(encoding="utf8") != _NODE_JS:
        js.write_text(_NODE_JS, encoding="utf8")
    job, res = d / "_job.json", d / "_result.json"
    if res.exists():
        res.unlink()
    job.write_text(json.dumps({"sharp": _sharp_module(), "items": items, "atlases": atlases,
                               "atlasMax": ATLAS_MAX, "result": res.as_posix()}), encoding="utf8")
    env = dict(os.environ, FONTCONFIG_FILE=str(_fontconfig(font_dirs)))
    if sys.platform == "darwin":
        # pango on macOS defaults to CoreText, which ignores FONTCONFIG_FILE and picks system fonts; use fontconfig
        # so both machines resolve fonts from the same files (measured: same ink width as Windows).
        env.setdefault("PANGOCAIRO_BACKEND", "fc")
    r = subprocess.run([_find_node(), str(js), str(job)], env=env, capture_output=True, text=True, timeout=600)
    if r.returncode and ("Cannot find module" in r.stderr or "MODULE_NOT_FOUND" in r.stderr
                         or "Could not load the" in r.stderr):
        raise RuntimeError(f"blender2dkits.text: node could not load the sharp module {_sharp_module()!r}. Set the "
                           "BLENDER2DKITS_SHARP environment variable to the folder of a working sharp install "
                           "(node_modules/sharp), or use engine='native'. Node said: " + r.stderr[-400:])
    if r.returncode or not res.exists():
        raise RuntimeError("blender2dkits.text raster failed: " + (r.stderr or r.stdout)[-800:])
    return json.loads(res.read_text(encoding="utf8"))


def _frac(v):
    f = v - math.floor(v)
    return 0.0 if f < 1e-6 or f > 1 - 1e-6 else f


def _texts_cells(p):
    """Distinct strings (index 0 = the base ``text``, shown before the first body key) and {frame: string index}."""
    texts, idx, cell = [p["text"]], {p["text"]: 0}, {}
    for f, t in p["body"].items():
        if t not in idx:
            idx[t] = len(texts)
            texts.append(t)
        cell[f] = idx[t]
    return texts, cell


def _raster_key(p, font, fx, fy):
    spec = {"v": CACHE_VERSION, "text": p["text"], "font": [font["path"], font["family"], font["weight"]],
            "size": p["size_px"], "color": p["color"], "tr": p["tracking"], "lh": _line_height(p),
            "al": p["align"], "curve": p["curve"], "f": [round(fx, 4), round(fy, 4)],
            "anchor": parse_anchor(p["anchor"]),
            "body": sorted(p["body"].items()), "reveal": sorted(p["reveal"].items())}
    if p.get("stroke"):
        spec["stroke"] = p["stroke"]        # only when set: hashes (cached PNG names) of other layers stay the same
    return hashlib.sha1(json.dumps(spec, sort_keys=True).encode("utf8")).hexdigest()[:10]


def _safe(name):
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", name) or "text"


def _plan_raster(obj, p):
    """Everything needed to (re)build the raster, or the cached meta when the current one is up to date."""
    font = resolve_font(p["font"], p["family"], p["weight"])
    fx, fy = _frac(p["x"]), _frac(p["y"])      # p x/y are synced with the object anchor (see _sync_anchor)
    key = _raster_key(p, font, fx, fy)
    png = raster_dir() / f"{_safe(obj.name.split('.k2d')[0])}_{key}.png"
    texts, cell = _texts_cells(p)
    plan = {"obj": obj, "p": p, "font": font, "fx": fx, "fy": fy, "key": key, "png": png, "texts": texts,
            "cell": cell}
    if png.exists() and png.with_suffix(".json").exists():
        plan["meta"] = json.loads(png.with_suffix(".json").read_text(encoding="utf8"))
    return plan


def _render_plans(plans):
    """Render every string of the given plans (ink anchoring: measure, correct, repeat), build one atlas PNG per
    plan, and store the meta (atlas box, grid, per-string shift and ink box) next to it."""
    sts = []
    for pl in plans:
        mode, hh, vv = parse_anchor(pl["p"]["anchor"])
        for i, t in enumerate(pl["texts"]):
            sts.append({"pl": pl, "i": i, "t": t, "s": (pl["fx"], pl["fy"]), "ink": mode == "ink", "h": hh, "v": vv,
                        "done": mode != "ink", "best": None})
    fonts = {os.path.dirname(pl["font"]["path"]) for pl in plans}

    def item(st, keep):
        sx, sy = st["s"]
        kx, ky = (int(round(sx)), int(round(sy))) if st["ink"] else (0, 0)
        svg, ox, oy, _w, _h = _build_svg(st["pl"]["p"], st["t"], st["pl"]["font"], sx, sy, kx, ky)
        return {"svg": svg, "ox": ox, "oy": oy, "keep": keep}

    for _ in range(INK_PASSES):
        act = [st for st in sts if not st["done"]]
        if not act:
            break
        its = [item(st, False) for st in act]
        for st, it, r in zip(act, its, _run_node(its, [], fonts)["items"]):
            if r["ink"] is None:
                st["done"] = True
                continue
            l, t, rt, b = r["ink"][0] + it["ox"], r["ink"][1] + it["oy"], r["ink"][2] + it["ox"], r["ink"][3] + it["oy"]
            ref = ({"l": l, "c": (l + rt) / 2, "r": rt}[st["h"]], {"t": t, "m": (t + b) / 2, "b": b}[st["v"]])
            d = (st["pl"]["fx"] - ref[0], st["pl"]["fy"] - ref[1])
            e = max(abs(d[0]), abs(d[1]))
            if st["best"] is None or e < st["best"][0]:
                st["best"] = (e, st["s"])
            if e < INK_TOL:
                st["done"] = True
            else:
                st["s"] = (st["s"][0] + d[0], st["s"][1] + d[1])
    for st in sts:
        if st["ink"] and st["best"] is not None:
            st["s"] = st["best"][1]
    items, atl, order = [], [], {}
    for pl in plans:
        ids = []
        for st in (s for s in sts if s["pl"] is pl):
            ids.append(len(items))
            items.append(item(st, True))
        order[id(pl)] = ids
        atl.append({"out": pl["png"].as_posix(), "ids": ids, "pad": 1 if len(pl["texts"]) > 1 else 0})
    res = _run_node(items, atl, fonts)
    for pl, a in zip(plans, res["atlases"]):
        stl = [s for s in sts if s["pl"] is pl]
        ink = []
        for st, i in zip(stl, order[id(pl)]):
            r, it = res["items"][i], items[i]
            ink.append(None if r["ink"] is None else [r["ink"][0] + it["ox"], r["ink"][1] + it["oy"],
                                                      r["ink"][2] + it["ox"], r["ink"][3] + it["oy"]])
        pl["meta"] = {"left": a["left"], "top": a["top"], "w": a["cw"] * a["cols"], "h": a["ch"] * a["rows"],
                      "cw": a["cw"], "ch": a["ch"], "cols": a["cols"], "rows": a["rows"], "n": a["n"],
                      "shifts": [list(st["s"]) for st in stl], "ink": ink}
        pl["png"].with_suffix(".json").write_text(json.dumps(pl["meta"]), encoding="utf8")


def ink_box(alpha):
    """Sub-pixel ink box ``(left, top, right, bottom)`` of a coverage image (2D array, 0..1 or 0..255).

    The same definition the raster engine anchors with: the outermost row / column that has any coverage counts with
    the coverage of its strongest pixel (a boundary pixel of coverage a is ``a`` of a pixel wide), so the box edges
    move smoothly with sub-pixel shifts. Returns None for an empty image. Pixel (i, j) covers [i, i+1) x [j, j+1)."""
    import numpy as np
    a = np.asarray(alpha, dtype=np.float64)
    if a.max() > 1.0:
        a = a / 255.0
    cm, rm = a.max(axis=0), a.max(axis=1)
    cs, rs = np.nonzero(cm > 0)[0], np.nonzero(rm > 0)[0]
    if not len(cs):
        return None
    c0, c1, r0, r1 = cs[0], cs[-1], rs[0], rs[-1]
    return (c0 + 1 - cm[c0], r0 + 1 - rm[r0], c1 + cm[c1], r1 + rm[r1])


def _write_png_rgb(path, arr):
    import zlib
    h, w = arr.shape[:2]
    raw = b"".join(b"\x00" + arr[y].tobytes() for y in range(h))

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xffffffff)
    Path(path).write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) +
                           chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


def _glyph_boxes(p, font, meta):
    """[(index, char, x0, x1, y0, y1)] in anchor-relative px for the base string; index counts characters of the
    text including newlines, 1-based. y0..y1 is the row band the glyph owns (see docs/reference/composition/text.md)."""
    sx, sy = meta["shifts"][0]
    size, lh = p["size_px"], _line_height(p)
    out, base = [], 0
    layout = _char_layout(p, font, p["text"], sx, sy)
    for L, ln in enumerate(layout):
        cy = ln["y"] - 0.3 * size
        y0 = -1e9 if L == 0 else cy - lh / 2
        y1 = 1e9 if L == len(layout) - 1 else cy + lh / 2
        for k, (ch, x, a) in enumerate(zip(ln["chars"], ln["xs"], ln["adv"])):
            out.append((base + k + 1, ch, x, x + a, y0, y1))
        base += len(ln["chars"]) + 1
    return out


def _write_index_png(plan, path):
    """Per-pixel character index (16 bit in R, G) over the atlas box: which glyph box owns each pixel."""
    import numpy as np
    p, meta = plan["p"], plan["meta"]
    sx, sy = meta["shifts"][0]
    size = p["size_px"]
    w, h = meta["cw"], meta["ch"]
    xc = meta["left"] + np.arange(w) + 0.5
    yc = meta["top"] + np.arange(h) + 0.5
    layout = _char_layout(p, plan["font"], p["text"], sx, sy)
    cys = np.array([ln["y"] - 0.3 * size for ln in layout])
    owner = np.abs(yc[:, None] - cys[None, :]).argmin(axis=1)
    idx = np.zeros((h, w), np.uint32)
    base = 0
    for L, ln in enumerate(layout):
        n = len(ln["chars"])
        if n:
            k = np.clip(np.searchsorted(np.array(ln["xs"]), xc, side="right") - 1, 0, n - 1)
            row = (base + k + 1).astype(np.uint32)
        else:
            row = np.full(w, base, np.uint32)
        idx[owner == L] = row[None, :]
        base += n + 1
    if base > 65535:
        raise ValueError("reveal: more than 65535 characters")
    rgb = np.zeros((h, w, 3), np.uint8)
    rgb[..., 0], rgb[..., 1] = idx >> 8, idx & 255
    _write_png_rgb(path, rgb)


def _finish_raster(plan):
    obj, meta = plan["obj"], plan["meta"]
    img = _swap_image(obj, plan["png"])
    # mesh: texel (0,0) sits on an integer pixel; the object origin carries the fractional anchor
    x0 = meta["left"] - plan["fx"]
    y0 = meta["top"] - plan["fy"]
    x1, y1 = x0 + meta["cw"], y0 + meta["ch"]
    me = obj.data
    if len(me.vertices) != 4:
        me.clear_geometry()
        me.from_pydata([(0, 0, 0)] * 4, [], [(0, 1, 2, 3)])   # TL, BL, BR, TR (counter-clockwise)
        me.uv_layers.new(name="UV")
        me.uv_layers[0].data.foreach_set("uv", [0, 1, 0, 0, 1, 0, 1, 1])
    me.vertices.foreach_set("co", [x0 * S, -y0 * S, 0, x0 * S, -y1 * S, 0, x1 * S, -y1 * S, 0, x1 * S, -y0 * S, 0])
    me.update()
    _apply_nodes(obj, plan)
    obj[PREFIX + "applied"] = plan["key"]
    return img


def _apply_nodes(obj, plan):
    """Atlas grid + keyed cell selector (body) and the reveal gate (type-on) of the layer's material."""
    p, meta = plan["p"], plan["meta"]
    mat = obj.data.materials[0]
    _ensure_nodes(mat)
    N = mat.node_tree.nodes
    cols, rows = meta["cols"], meta["rows"]
    N["Atlas Map"].inputs["Scale"].default_value = (1.0 / cols, 1.0 / rows, 1.0)
    cx = {f: (i % cols) / cols for f, i in plan["cell"].items()}
    cy = {f: (rows - 1 - i // cols) / rows for f, i in plan["cell"].items()}
    _set_keys(obj, N["Cell X"].outputs[0], "cellx", cx, 0.0)
    _set_keys(obj, N["Cell Y"].outputs[0], "celly", cy, (rows - 1) / rows)
    reveal = p["reveal"]
    _set_keys(obj, N["Reveal n"].outputs[0], "reveal", {f: float(n) for f, n in reveal.items()}, 0.0)
    rimg = None
    if reveal:
        ipng = plan["png"].with_name(plan["png"].stem + "_idx.png")
        if not ipng.exists():
            _write_index_png(plan, ipng)
        rimg = core.load_image(ipng)
    N["Reveal Index"].image = rimg
    src = N["Reveal Gate"].outputs[0] if reveal else _tex_node(mat).outputs["Alpha"]
    mat.node_tree.links.new(src, N["Opacity"].inputs[0])


def _set_keys(obj, sock, name, table, default):
    """Replace the constant keys of a Value socket: ``table`` {frame: value}; before the first key it holds ``default``."""
    for f in json.loads(obj.get(PREFIX + "keyed_" + name, "[]")):
        try:
            sock.keyframe_delete("default_value", frame=f)
        except RuntimeError:
            pass
    sock.default_value = default
    frames = []
    if table:
        first = min(table)
        core.key(sock, "default_value", default, first - 1)
        frames.append(first - 1)
        prev = None
        for f in sorted(table):
            if table[f] != prev:
                core.key(sock, "default_value", table[f], f)
                frames.append(f)
                prev = table[f]
    obj[PREFIX + "keyed_" + name] = json.dumps(frames)


def _tex_node(mat):
    return next((n for n in mat.node_tree.nodes if n.bl_idname == "ShaderNodeTexImage" and n.name == "Texture"), None) \
        if mat else None


def _ensure_nodes(mat):
    """Add (once) the atlas Mapping + keyed cell selector in front of the texture and the reveal gate beside it.
    Files made before these existed are upgraded in place."""
    nt = mat.node_tree
    N = nt.nodes
    if "Atlas Map" in N:
        return
    tex = N["Texture"]
    uv = tex.inputs[0].links[0].from_socket
    x0, y0 = tex.location.x, tex.location.y

    def make(kind, name, dx, dy):
        n = N.new(kind)
        n.name = n.label = name
        n.location = (x0 + dx, y0 + dy)
        return n

    def math(op, name, a, b, dx, dy):
        n = make("ShaderNodeMath", name, dx, dy)
        n.operation = op
        core.put(nt, n.inputs[0], a)
        core.put(nt, n.inputs[1], b)
        return n.outputs[0]

    mp = make("ShaderNodeMapping", "Atlas Map", -250, 0)
    mp.vector_type = "POINT"
    cell = make("ShaderNodeCombineXYZ", "Atlas Cell", -450, -200)
    nt.links.new(make("ShaderNodeValue", "Cell X", -650, -150).outputs[0], cell.inputs[0])
    nt.links.new(make("ShaderNodeValue", "Cell Y", -650, -250).outputs[0], cell.inputs[1])
    nt.links.new(cell.outputs[0], mp.inputs["Location"])
    nt.links.new(uv, mp.inputs["Vector"])
    nt.links.new(mp.outputs[0], tex.inputs[0])
    ri = make("ShaderNodeTexImage", "Reveal Index", 0, -450)
    ri.interpolation, ri.extension = "Closest", "CLIP"
    nt.links.new(uv, ri.inputs[0])
    sep = make("ShaderNodeSeparateColor", "Reveal Sep", 300, -450)
    nt.links.new(ri.outputs["Color"], sep.inputs[0])
    hi = math("MULTIPLY", "Reveal hi", sep.outputs[0], 65280.0, 500, -400)
    lo = math("MULTIPLY", "Reveal lo", sep.outputs[1], 255.0, 500, -550)
    idx = math("ADD", "Reveal idx", hi, lo, 700, -450)
    rv = make("ShaderNodeValue", "Reveal n", 500, -700)
    lim = math("ADD", "Reveal n+.5", rv.outputs[0], 0.5, 700, -700)
    gate = math("LESS_THAN", "Reveal gate", idx, lim, 900, -500)
    math("MULTIPLY", "Reveal Gate", tex.outputs["Alpha"], gate, 1100, -300)


def _raster_material(name):
    """core.LayerMaterial: Non-Color PNG texture (Closest, CLIP) -> colour + alpha, then core's Opacity/emission."""
    m = core.LayerMaterial(name)
    n = m.node("ShaderNodeTexImage", "Text raster")
    n.name = "Texture"
    n.interpolation = "Closest"
    n.extension = "CLIP"
    core.put(m.tree, n.inputs[0], m.uv())
    m.color, m.alpha = n.outputs["Color"], n.outputs["Alpha"]
    mat = m.finish(1.0)
    _ensure_nodes(mat)
    return mat


def _native_material(name, rgba):
    m = core.LayerMaterial(name)
    c = core.rgba(rgba[:3])                  # code values, unconverted (core's colour handling)
    m.color, m.alpha = (c[0], c[1], c[2], 1.0), rgba[3]
    return m.finish(1.0)


def _swap_image(obj, png):
    mat = obj.data.materials[0] if obj.data.materials else None
    if mat is None:
        mat = _raster_material("k2d.text." + obj.name)
        obj.data.materials.append(mat)
    tex = _tex_node(mat)
    path = str(png)
    if bpy.data.filepath:
        try:
            path = bpy.path.relpath(path)
        except ValueError:
            pass
    old = tex.image
    img = core.load_image(png)               # Non-Color, channel-packed alpha: the same loader as image layers
    if old is img:
        return img
    tex.image = img
    if old is not None and old.users == 0:
        bpy.data.images.remove(old)
    if not img.name.startswith("k2d.text."):
        img.name = "k2d.text." + obj.name
    if img.filepath != path:
        img.filepath = path
    return img


# ----------------------------------------------------------------------------------------------- native engine
def _apply_native(obj, p):
    font = resolve_font(p["font"], p["family"], p["weight"])
    cu = obj.data
    cu.font = bpy.data.fonts.load(font["path"], check_existing=True)
    cu.body = p["text"]
    cu.size = p["size_px"] * S * NATIVE_EM
    cu.align_x = p["align"].upper()
    cu.align_y = "TOP_BASELINE"
    cu.space_line = _line_height(p) / (p["size_px"] * NATIVE_EM)
    # Blender adds (space_character - 1) * 0.5 * size to every pen advance (measured), so px tracking is exact.
    cu.space_character = 1.0 + p["tracking"] / (0.5 * p["size_px"] * NATIVE_EM)
    cu.follow_curve = _native_path(obj, p["curve"])
    rgba = _rgba(p["color"])
    mat = cu.materials[0] if cu.materials else None
    if mat is None:
        cu.materials.append(_native_material("k2d.text." + obj.name, rgba))
    else:
        col_in, alpha_in = fx.source_sockets(mat)         # the material's source inputs (behind an fx segment, if any)
        col_in.default_value = (rgba[0], rgba[1], rgba[2], 1.0)
        alpha_in.default_value = rgba[3]
    _native_ink(obj, p)


def _native_ink(obj, p):
    """Ink anchoring for a native text object: measure the evaluated glyph outlines and shift them with the
    TextCurve offset so the requested ink point sits on the object origin."""
    mode, hh, vv = parse_anchor(p["anchor"])
    cu = obj.data
    cu.offset_x = cu.offset_y = 0.0
    if mode != "ink":
        return
    dg = bpy.context.evaluated_depsgraph_get()
    dg.update()
    ev = obj.evaluated_get(dg)
    me = ev.to_mesh()
    try:
        xs = [v.co.x for v in me.vertices]
        ys = [v.co.y for v in me.vertices]
    finally:
        ev.to_mesh_clear()
    if not xs:
        return
    rx = {"l": min(xs), "c": (min(xs) + max(xs)) / 2, "r": max(xs)}[hh]
    ry = {"t": max(ys), "m": (min(ys) + max(ys)) / 2, "b": min(ys)}[vv]
    cu.offset_x, cu.offset_y = -rx, -ry


def _native_path(obj, curve):
    name = obj.name + ".path"
    old = bpy.data.objects.get(name)
    if not curve:
        if old is not None:
            data = old.data
            bpy.data.objects.remove(old)
            bpy.data.curves.remove(data)
        return None
    if old is None:
        cd = bpy.data.curves.new(name, "CURVE")
        cd.dimensions = "2D"
        cd.resolution_u = 64
        old = bpy.data.objects.new(name, cd)
        for c in obj.users_collection:
            c.objects.link(old)
        old.hide_render = True
        old.hide_viewport = True
    cd = old.data
    cd.splines.clear()
    sp = cd.splines.new("BEZIER")
    n = (len(curve) - 1) // 3 + 1
    sp.bezier_points.add(n - 1)
    P = lambda q: (q[0] * S, -q[1] * S, 0.0)
    for i in range(n):
        bp = sp.bezier_points[i]
        bp.handle_left_type = bp.handle_right_type = "FREE"
        bp.co = P(curve[3 * i])
        bp.handle_left = P(curve[3 * i - 1]) if i else P(curve[0])
        bp.handle_right = P(curve[3 * i + 1]) if i < n - 1 else P(curve[-1])
    return old


# ----------------------------------------------------------------------------------------------------- objects
def _anchor_px(obj):
    return obj.location.x / S, -obj.location.y / S


def _set_anchor(obj, x, y, z):
    obj.location = (x * S, -y * S, z * LAYER_DZ)


def _new_object(name, engine):
    if engine == "native":
        data = bpy.data.curves.new(name, "FONT")
    else:
        data = bpy.data.meshes.new(name)
    return bpy.data.objects.new(name, data)


def text_layer(name, text, font="Barlow", size_px=32, x=0, y=0, color="#ffffff", tracking=0, line_height=None,
               align="left", curve=None, engine="raster", z=0, family=None, weight=None, collection=None,
               opacity=1.0, blend="normal", blur=None, soft=None, anchor="baseline-left", body=None, reveal=None, effects=None,
               stroke=None, paint_order="normal"):
    """Create a text layer (a core layer) and return its object.

    name         object name (also the base of the PNG file name).
    text         string; '\\n' starts a new line.
    font         alias ("Barlow", "Barlow Bold", "IBM Plex Mono", "OPlus Sans", "Noto Sans SC", ...; see FONT_ALIASES), file name in the font
                 folders, or path. PROJECT RULE for display / title type: do not use YaHei ("Microsoft YaHei" is kept only as a fallback
                 alias), SimHei / Heiti, DengXian, any Huawen (STxxx) face, or any Song / Kai / FangSong style (SimSun, NSimSun, Songti,
                 KaiTi, FangSong, Noto Serif SC, Source Han Serif); pick a modern face instead, e.g. "OPlus Sans" or "Noto Sans SC".
    size_px      font size (em) in output pixels.
    x, y         baseline anchor in output pixels (origin top-left, y down); the object location is the anchor.
    color        '#rrggbb' / '#rrggbbaa' / (r,g,b[,a]) floats 0..1 or ints 0..255; CSS sRGB code values.
    tracking     extra advance after every glyph, px (CSS letter-spacing).
    line_height  baseline-to-baseline distance, px (default 1.2 * size_px).
    align        'left' | 'center' | 'right' about the anchor (about the path start/length for curved text).
    curve        None, or cubic-Bezier points [(x,y) x (3n+1)] in px relative to (x, y): text follows the path
                 (see arc_curve()). Straight-line text starts at the first point; line breaks become spaces.
    engine       'raster' (image plane, browser-identical glyphs) or 'native' (Blender text object).
    z            core stacking order (0 <= z < 899, may be fractional); object z = z * 0.01. Stored in core's k2d_z.
    family, weight  override the family name / CSS weight read from the font file (raster engine only).
    opacity      0..1, on the material's keyframable "Opacity" node (core.key_opacity works on the object).
    blend        any of `core.BLENDS` (the 16 CSS blend modes, e.g. 'multiply', 'soft-light'; 'soft_light' also accepted).
    blur, soft   per-layer blur, as in the core layer functions: sigma px or (sx, sy); (sigma px, mix).
    effects      list of `blender2dkits.fx` effects (see docs/reference/effects_2d/fx.md); the stack survives refresh and engine switches.
    anchor       what (x, y) is: 'baseline-left' (default: baseline origin, ``align`` decides) or an ink anchor
                 'ink-center', 'ink-left', 'ink-right', 'ink-top-left', 'ink-bottom-center', ... (see parse_anchor):
                 the ink box (the glyph pixels) is placed with that point on (x, y), sub-pixel exact.
    body         {frame: "text"}: the string shown from that frame on (constant keys); ``text`` is shown before the
                 first key. One layer, one object, raster engine only.
    reveal       {frame: n_chars}: type-on, only the first n characters (newline counts) are shown from that frame
                 on, glyph positions fixed (see type_on()). Straight raster text only, not together with body.
    stroke       None or (width_px, color): an outline stroke centred on the glyph outline (CSS ``-webkit-text-stroke``),
                 painted by the raster engine. ``paint_order='normal'`` paints it over the fill (CSS default),
                 'stroke' under the fill (CSS ``paint-order: stroke``: only the outer half shows). Raster only.
    """
    obj = _create_layer(name, text, font, size_px, x, y, color, tracking, line_height, align, curve, engine, z, family,
                        weight, collection, blend, blur, soft, anchor, body, reveal, stroke, paint_order)
    refresh_text(obj)
    obj.active_material.node_tree.nodes["Opacity"].inputs[1].default_value = float(opacity)
    if effects:
        fx.set(obj, effects)
    return obj


def _create_layer(name, text, font, size_px, x, y, color, tracking, line_height, align, curve, engine, z, family, weight,
                  collection, blend, blur, soft, anchor, body, reveal, stroke, paint_order):
    """text_layer without the refresh: the object with its properties, ready for one batched ``_refresh``."""
    p = {"text": str(text), "font": str(font), "family": family, "weight": weight, "size_px": float(size_px),
         "x": float(x), "y": float(y), "z": float(z), "color": _hex(color), "tracking": float(tracking),
         "line_height": float(line_height) if line_height else None, "align": align,
         "curve": _check_curve(curve) if curve else None, "engine": engine, "anchor": anchor,
         "body": _table(body, str), "reveal": _table(reveal, int), "stroke": _norm_stroke(stroke, paint_order)}
    _validate(p)
    if engine not in ("raster", "native") or align not in ("left", "center", "right"):
        raise ValueError("engine: raster|native, align: left|center|right")
    resolve_font(font, family, weight)
    coll = collection or bpy.context.scene.collection
    obj = _new_object(name, engine)
    _set_anchor(obj, p["x"], p["y"], p["z"])
    core.register_layer(obj, p["z"], blend, coll, blur, soft)
    obj["k2d_origin"] = (0.0, 0.0)          # key_position(x, y) = the baseline anchor, like x / y here
    _write_params(obj, p)
    obj[PREFIX + "applied_xy"] = [p["x"], p["y"]]
    return obj


def _location_animated(obj):
    ad = obj.animation_data
    return bool(ad and ad.action and any(fc.data_path == "location" for fc in core._fcurves(ad.action)))


def _sync_anchor(obj, p):
    """Props x/y edited -> move the object; object moved -> update the props. A keyframed location is never read
    back (it would write the animated position into the source anchor) and not moved: the props stay the authored
    anchor that the raster is baked for. Edit the animation (core.key_position) instead."""
    if _location_animated(obj):
        return
    applied = list(obj.get(PREFIX + "applied_xy", [p["x"], p["y"]]))
    if abs(applied[0] - p["x"]) > 1e-6 or abs(applied[1] - p["y"]) > 1e-6:
        _set_anchor(obj, p["x"], p["y"], p["z"])
    else:
        ax, ay = _anchor_px(obj)
        p["x"], p["y"] = ax, ay
        obj[PREFIX + "x"], obj[PREFIX + "y"] = ax, ay
        obj.location.z = p["z"] * LAYER_DZ
    obj[PREFIX + "applied_xy"] = [p["x"], p["y"]]


def _share_animation(src, dst):
    """Give `dst` the action (and slot) of `src`, so keys survive replacing an object / material."""
    ad = src.animation_data
    if not (ad and ad.action):
        return
    d = dst.animation_data_create()
    d.action = ad.action
    slot = getattr(ad, "action_slot", None)
    if slot is not None:
        d.action_slot = slot


def _convert(obj, engine, p):
    """Engine switched in the properties: make a new object of the other kind, same name/place/props/keys."""
    name = obj.name
    colls = list(obj.users_collection)
    new = bpy.data.objects.new(name + ".k2dtmp", bpy.data.curves.new(name, "FONT") if engine == "native"
                               else bpy.data.meshes.new(name))
    for c in colls:
        c.objects.link(new)
    new.location, new.rotation_euler, new.scale = obj.location, obj.rotation_euler, obj.scale
    new.parent = obj.parent                                    # pivot (anim.rig) or group empty, with the same
    new.matrix_parent_inverse = obj.matrix_parent_inverse.copy()   # rest offset, so nothing jumps
    for k in list(obj.keys()):
        new[k] = obj[k]
    new[PREFIX + "applied"] = ""
    _share_animation(obj, new)
    old_data = obj.data
    mats = list(old_data.materials)
    if engine == "native":
        new.data.materials.append(_native_material("k2d.text." + name + ".new", _rgba(p["color"])))
    else:
        new.data.materials.append(_raster_material("k2d.text." + name + ".new"))
    if mats and "Opacity" in mats[0].node_tree.nodes:     # layer opacity (value and keys) carries over
        on, nn = mats[0].node_tree.nodes["Opacity"], new.data.materials[0].node_tree.nodes["Opacity"]
        nn.inputs[1].default_value = on.inputs[1].default_value
        _share_animation(mats[0].node_tree, new.data.materials[0].node_tree)
    bpy.data.objects.remove(obj)
    (bpy.data.curves if isinstance(old_data, bpy.types.TextCurve) else bpy.data.meshes).remove(old_data)
    for m in mats:
        bpy.data.materials.remove(m)
    new.name = name
    new.data.materials[0].name = "k2d.text." + name
    fx.ensure_material(new)                                   # the effect stack (props + keys came with the object)
    return new


def is_text_layer(obj):
    return obj is not None and obj.get("k2d_kind") == "text"


def refresh_text(obj):
    """Rebuild one text layer from its ``k2d_*`` properties. Returns the object (a new one if the engine changed)."""
    return _refresh([obj])[0]


def refresh_all(scene=None):
    """Refresh every text layer of the scene (one Node call for all changed raster layers).

    Returns the list of objects whose content was rebuilt (unchanged raster layers are skipped).
    """
    scene = scene or bpy.context.scene
    objs = [o for o in scene.objects if is_text_layer(o)]
    return _refresh(objs, only_changed=True)


def _refresh(objs, only_changed=False):
    plans, out, changed = [], [], []
    for obj in objs:
        _migrate(obj)
        p = _read_params(obj)
        _validate(p)
        want_native = p["engine"] == "native"
        if want_native != isinstance(obj.data, bpy.types.TextCurve):
            obj = _convert(obj, p["engine"], p)
        _sync_anchor(obj, p)
        out.append(obj)
        if want_native:
            _apply_native(obj, p)
            changed.append(obj)
            continue
        plan = _plan_raster(obj, p)
        if only_changed and obj.get(PREFIX + "applied") == plan["key"] and obj.data.materials                 and _tex_node(obj.data.materials[0]) is not None and _tex_node(obj.data.materials[0]).image is not None:
            continue
        plans.append(plan)
    todo = [pl for pl in plans if "meta" not in pl]
    if todo:
        _render_plans(todo)
    for pl in plans:
        _finish_raster(pl)
        changed.append(pl["obj"])
    return out if not only_changed else changed


# ------------------------------------------------------------------------------------- body / reveal / type-on
def _layer_obj(layer):
    return getattr(layer, "obj", layer)


def set_body(layer, table):
    """Replace the layer's per-frame string table ``{frame: "text"}`` (None / {} clears it) and refresh.
    Returns the (possibly new) object."""
    obj = _layer_obj(layer)
    obj[PREFIX + "body"] = json.dumps({str(f): t for f, t in _table(table, str).items()}, ensure_ascii=False)         if table else ""
    return refresh_text(obj)


def set_reveal(layer, table):
    """Replace the layer's type-on table ``{frame: n_chars}`` (None / {} clears it) and refresh."""
    obj = _layer_obj(layer)
    obj[PREFIX + "reveal"] = json.dumps({str(f): n for f, n in _table(table, int).items()}) if table else ""
    return refresh_text(obj)


def type_on(layer, start, chars_per_frame, last=None):
    """Type the layer's ``text`` in (one layer, glyph positions fixed): ``n(f) = min(N, floor((f - start + 1) *
    chars_per_frame))`` characters are shown from frame ``f >= start`` on (0 before ``start``; a float rate like 0.5 is
    one character every other frame). Keys stop when all N are shown or at frame ``last``. Returns the ``{frame: n}``
    table that was stored (see ``set_reveal``)."""
    obj = _layer_obj(layer)
    n_all = len(str(obj[PREFIX + "text"]))
    table, f = {}, int(start)
    while True:
        n = min(n_all, int(math.floor((f - start + 1) * chars_per_frame + 1e-9)))
        table[f] = n
        if n >= n_all or (last is not None and f >= last):
            break
        f += 1
    set_reveal(obj, table)
    return table


def glyph_boxes(layer):
    """Character boxes of a raster text layer in output px: ``[(index, char, x0, x1, y0, y1)]`` with ``index`` =
    1-based position in the text (newline counts, has no box). A reveal of n shows the ink inside the boxes with
    index <= n: ``x0 <= x < x1`` and ``y0 <= y < y1`` (y bands are the lines' vertical territories, open at the
    first/last line). Same geometry the reveal gate uses; the string is the layer's base ``text``."""
    obj = _layer_obj(layer)
    p = _read_params(obj)
    plan = _plan_raster(obj, p)
    if "meta" not in plan:
        raise RuntimeError("glyph_boxes: refresh the layer first")
    ix, iy = p["x"] - plan["fx"], p["y"] - plan["fy"]
    return [(i, ch, x0 + ix, x1 + ix, y0 + iy, y1 + iy) for i, ch, x0, x1, y0, y1 in
            _glyph_boxes(p, plan["font"], plan["meta"])]


def ink_bounds(layer):
    """Sub-pixel ink box ``(left, top, right, bottom)`` in output px of the layer's base text, as measured when it was
    rasterised (raster engine; for a body layer: the base ``text`` string, see ``body_ink_bounds`` for all)."""
    return body_ink_bounds(layer)[0]


def body_ink_bounds(layer):
    """Ink box of every distinct string of the layer (index 0 = base text, then body strings by first appearance)."""
    obj = _layer_obj(layer)
    p = _read_params(obj)
    plan = _plan_raster(obj, p)
    if "meta" not in plan:
        raise RuntimeError("ink_bounds: refresh the layer first (raster engine only)")
    ix, iy = p["x"] - plan["fx"], p["y"] - plan["fy"]
    return [None if b is None else (b[0] + ix, b[1] + iy, b[2] + ix, b[3] + iy) for b in plan["meta"]["ink"]]


# ------------------------------------------------------------------------------------------ kerned glyph layout
class _FontTables:
    """The few font tables the glyph layout needs, read straight from the file (first face of a .ttc): cmap (code
    point -> glyph), hmtx advances, unitsPerEm, and pair kerning (GPOS 'kern' feature lookups, type 2 / extension 9,
    else the old 'kern' table format 0) - what HarfBuzz (inside Pango / librsvg) applies to straight text."""

    _cache = {}

    @classmethod
    def get(cls, path):
        key = (path, os.path.getmtime(path))
        if key not in cls._cache:
            cls._cache[key] = cls(path)
        return cls._cache[key]

    def __init__(self, path):
        with open(path, "rb") as f:
            d = f.read()
        self.d = d
        base = struct.unpack(">I", d[12:16])[0] if d[:4] == b"ttcf" else 0
        n = self._u16(base + 4)
        self.tab = {}
        for i in range(n):
            r = base + 12 + 16 * i
            self.tab[d[r:r + 4]] = struct.unpack(">II", d[r + 8:r + 16])
        self.upem = self._u16(self.tab[b"head"][0] + 18)
        nh = self._u16(self.tab[b"hhea"][0] + 34)
        o = self.tab[b"hmtx"][0]
        self.adv = [self._u16(o + 4 * i) for i in range(nh)]
        self._cmap_init()
        self.lookups = self._gpos_kern() if b"GPOS" in self.tab else []
        self.kern0 = {} if self.lookups else self._kern_table()

    # -- readers
    def _u16(self, o):
        return struct.unpack(">H", self.d[o:o + 2])[0]

    def _i16(self, o):
        return struct.unpack(">h", self.d[o:o + 2])[0]

    def _u32(self, o):
        return struct.unpack(">I", self.d[o:o + 4])[0]

    def advance(self, g):
        return self.adv[g] if g < len(self.adv) else self.adv[-1]

    # -- cmap
    def _cmap_init(self):
        o = self.tab[b"cmap"][0]
        subs = {}
        for i in range(self._u16(o + 2)):
            r = o + 4 + 8 * i
            pid, eid, off = self._u16(r), self._u16(r + 2), self._u32(r + 4)
            subs[(pid, eid)] = o + off
        self._c4 = self._c12 = None
        for k in ((3, 10), (0, 6), (0, 4)):
            if k in subs and self._u16(subs[k]) == 12:
                self._c12 = subs[k]
                break
        for k in ((3, 1), (0, 3), (0, 1), (0, 0), (3, 0)):
            if k in subs and self._u16(subs[k]) == 4:
                self._c4 = subs[k]
                break
        self._gid = {}

    def gid(self, ch):
        """Glyph id of a character (0 = not in the font: Pango would fall back to another font)."""
        cp = ord(ch)
        if cp in self._gid:
            return self._gid[cp]
        g = 0
        if self._c12 is not None:
            t = self._c12
            for i in range(self._u32(t + 12)):
                r = t + 16 + 12 * i
                s, e = self._u32(r), self._u32(r + 4)
                if s <= cp <= e:
                    g = self._u32(r + 8) + cp - s
                    break
        elif self._c4 is not None and cp < 0x10000:
            t = self._c4
            seg = self._u16(t + 6) // 2
            ends, starts = t + 14, t + 16 + 2 * seg
            deltas, ranges = starts + 2 * seg, starts + 4 * seg
            for i in range(seg):
                if cp <= self._u16(ends + 2 * i):
                    s = self._u16(starts + 2 * i)
                    if cp >= s:
                        ro = self._u16(ranges + 2 * i)
                        if ro == 0:
                            g = (cp + self._u16(deltas + 2 * i)) & 0xFFFF
                        else:
                            gi = self._u16(ranges + 2 * i + ro + 2 * (cp - s))
                            g = (gi + self._u16(deltas + 2 * i)) & 0xFFFF if gi else 0
                    break
        self._gid[cp] = g
        return g

    # -- coverage / class definitions
    def _coverage(self, o, g):
        fmt = self._u16(o)
        if fmt == 1:
            lo, hi = 0, self._u16(o + 2) - 1
            while lo <= hi:
                m = (lo + hi) // 2
                v = self._u16(o + 4 + 2 * m)
                if v == g:
                    return m
                lo, hi = (m + 1, hi) if v < g else (lo, m - 1)
        elif fmt == 2:
            for i in range(self._u16(o + 2)):
                r = o + 4 + 6 * i
                s, e = self._u16(r), self._u16(r + 2)
                if s <= g <= e:
                    return self._u16(r + 4) + g - s
        return -1

    def _classdef(self, o, g):
        fmt = self._u16(o)
        if fmt == 1:
            s, n = self._u16(o + 2), self._u16(o + 4)
            return self._u16(o + 6 + 2 * (g - s)) if s <= g < s + n else 0
        if fmt == 2:
            for i in range(self._u16(o + 2)):
                r = o + 4 + 6 * i
                if self._u16(r) <= g <= self._u16(r + 2):
                    return self._u16(r + 4)
        return 0

    def _value(self, o, fmt):
        """ValueRecord at o -> (x_placement, x_advance) font units; device tables are ignored."""
        xp = xa = 0
        k = 0
        for bit in range(8):
            if fmt & (1 << bit):
                if bit == 0:
                    xp = self._i16(o + 2 * k)
                elif bit == 2:
                    xa = self._i16(o + 2 * k)
                k += 1
        return xp, xa

    # -- GPOS 'kern'
    def _gpos_kern(self):
        g = self.tab[b"GPOS"][0]
        sl, fl, ll = g + self._u16(g + 4), g + self._u16(g + 6), g + self._u16(g + 8)
        feats = set()
        for i in range(self._u16(sl)):                    # every script's default and named LangSys
            so = sl + self._u16(sl + 2 + 6 * i + 4)
            langs = [self._u16(so)] + [self._u16(so + 4 + 6 * j + 4) for j in range(self._u16(so + 2))]
            for lo in langs:
                if lo:
                    lo += so
                    feats.update(self._u16(lo + 6 + 2 * j) for j in range(self._u16(lo + 4)))
                    if self._u16(lo + 2) != 0xFFFF:
                        feats.add(self._u16(lo + 2))      # required feature
        lookups = set()
        for fi in feats:
            r = fl + 2 + 6 * fi
            if self.d[r:r + 4] == b"kern":
                fo = fl + self._u16(r + 4)
                lookups.update(self._u16(fo + 4 + 2 * j) for j in range(self._u16(fo + 2)))
        out = []
        for li in sorted(lookups):                        # HarfBuzz applies lookups in LookupList order
            lo = ll + self._u16(ll + 2 + 2 * li)
            typ = self._u16(lo)
            subs = []
            for j in range(self._u16(lo + 4)):
                so = lo + self._u16(lo + 6 + 2 * j)
                if typ == 9:
                    if self._u16(so + 2) != 2:
                        continue
                    so += self._u32(so + 4)
                elif typ != 2:
                    continue
                subs.append(so)
            if subs:
                out.append(subs)
        return out

    def _pair(self, so, g1, g2):
        """One PairPos subtable -> None (not applicable) or (v1, v2, consumes_second)."""
        fmt, cov = self._u16(so), self._coverage(so + self._u16(so + 2), g1)
        if cov < 0:
            return None
        vf1, vf2 = self._u16(so + 4), self._u16(so + 6)
        s1, s2 = 2 * bin(vf1 & 0xFF).count("1"), 2 * bin(vf2 & 0xFF).count("1")
        if fmt == 1:
            ps = so + self._u16(so + 10 + 2 * cov)
            rec = 2 + s1 + s2
            lo, hi = 0, self._u16(ps) - 1
            while lo <= hi:
                m = (lo + hi) // 2
                r = ps + 2 + rec * m
                v = self._u16(r)
                if v == g2:
                    return self._value(r + 2, vf1), self._value(r + 2 + s1, vf2), vf2 != 0
                lo, hi = (m + 1, hi) if v < g2 else (lo, m - 1)
            return None
        if fmt == 2:
            c1 = self._classdef(so + self._u16(so + 8), g1)
            c2 = self._classdef(so + self._u16(so + 10), g2)
            n1, n2 = self._u16(so + 12), self._u16(so + 14)
            if c1 >= n1 or c2 >= n2:
                return None
            r = so + 16 + (c1 * n2 + c2) * (s1 + s2)
            return self._value(r, vf1), self._value(r + s1, vf2), vf2 != 0
        return None

    def _kern_table(self):
        if b"kern" not in self.tab:
            return {}
        o = self.tab[b"kern"][0]
        if self._u16(o) != 0:
            return {}                                     # Apple 'kern' version 1: not read
        out, r = {}, o + 4
        for _ in range(self._u16(o + 2)):
            length, cov = self._u16(r + 2), self._u16(r + 4)
            if cov >> 8 == 0 and cov & 1 and not cov & 4:     # format 0, horizontal, not cross-stream
                for i in range(self._u16(r + 6)):
                    q = r + 14 + 6 * i
                    pair = (self._u16(q), self._u16(q + 2))
                    out[pair] = out.get(pair, 0) + self._i16(q + 4)
            r += length
        return out

    def layout(self, gids):
        """Glyph ids -> (advances, x placements) in font units after pair kerning."""
        adv = [self.advance(g) for g in gids]
        xoff = [0] * len(gids)
        for subs in self.lookups:
            i = 0
            while i < len(gids) - 1:
                step = 1
                for so in subs:
                    r = self._pair(so, gids[i], gids[i + 1])
                    if r is not None:
                        (p1, a1), (p2, a2), both = r
                        adv[i] += a1
                        xoff[i] += p1
                        adv[i + 1] += a2
                        xoff[i + 1] += p2
                        step = 2 if both else 1
                        break
                i += step
        if self.kern0:
            for i in range(len(gids) - 1):
                adv[i] += self.kern0.get((gids[i], gids[i + 1]), 0)
        return adv, xoff


def pen_positions(font, line, size_px, tracking=0.0):
    """Kerned pen positions of one line of text: ``(xs, width)`` in px. ``xs[k]`` is where character k is drawn,
    relative to the line start; ``width`` is the line's advance (what ``align`` centres / right-aligns).

    Follows what Pango/HarfBuzz do for a straight raster text layer: advances from the font's hmtx, pair kerning from the
    GPOS 'kern' lookups (else the 'kern' table), letter-spacing (``tracking``) between characters, not before the first
    nor after the last. Ligatures and other glyph substitutions are not modelled (see docs/reference/composition/text.md)."""
    path = font["path"] if isinstance(font, dict) else resolve_font(font)["path"]
    ft = _FontTables.get(path)
    if not line:
        return [], 0.0
    adv, xoff = ft.layout([ft.gid(ch) for ch in line])
    sc = float(size_px) / ft.upem
    xs, pen = [], 0.0
    for a, o in zip(adv, xoff):
        xs.append(pen + o * sc)
        pen += a * sc + float(tracking)
    return xs, pen - float(tracking)


# ------------------------------------------------------------------------------------------------- glyph layers
GLYPH_BUILDER = "text.glyph_layers"


class Glyphs(core.Group):
    """Handle returned by ``glyph_layers``: a core ``Group`` (``.obj`` = the group empty, so core / anim / fx calls that
    take a group take it) whose members are the glyph layers in reading order. ``len()``, indexing and iteration give
    the glyph objects; ``.info`` is ``[{"index", "char", "line", "rank"}]`` in the same order."""

    def __init__(self, obj, members, info):
        super().__init__(obj, members)
        self.info = info

    @property
    def glyphs(self):
        return self.members

    def __len__(self):
        return len(self._names)

    def __iter__(self):
        return iter(self.members)

    def __getitem__(self, k):
        return self.members[k]


def _pieces(text, split):
    """[(index, string, line, char_offset_in_line)]: the visible pieces of ``text``; index = 1-based position of the
    piece's first character in the whole text (a newline counts, like glyph_boxes / reveal)."""
    out, base = [], 0
    for L, ln in enumerate(text.split("\n")):
        if split == "line":
            if ln.strip():
                k = len(ln) - len(ln.lstrip())
                out.append((base + k + 1, ln.strip(), L, k))
        elif split == "word":
            for m in re.finditer(r"\S+", ln):
                out.append((base + m.start() + 1, m.group(0), L, m.start()))
        else:
            for k, ch in enumerate(ln):
                if not ch.isspace():
                    out.append((base + k + 1, ch, L, k))
        base += len(ln) + 1
    return out


def _text_origin(name, p, font):
    """Baseline origin (output px) of the first line of the whole text as ``text_layer`` would place it: (x, y) for
    the baseline anchor; for ink anchors the whole string is rendered and measured like a text layer (cached)."""
    if parse_anchor(p["anchor"])[0] != "ink":
        return p["x"], p["y"]
    fx, fy = _frac(p["x"]), _frac(p["y"])
    key = _raster_key(p, font, fx, fy)
    png = raster_dir() / f"{_safe(name)}_line_{key}.png"
    plan = {"obj": None, "p": p, "font": font, "fx": fx, "fy": fy, "key": key, "png": png, "texts": [p["text"]],
            "cell": {}}
    if png.exists() and png.with_suffix(".json").exists():
        plan["meta"] = json.loads(png.with_suffix(".json").read_text(encoding="utf8"))
    else:
        _render_plans([plan])
    sx, sy = plan["meta"]["shifts"][0]
    return math.floor(p["x"]) + sx, math.floor(p["y"]) + sy


def glyph_layers(name, text, font="Barlow", size_px=32, x=0, y=0, color="#ffffff", tracking=0, line_height=None,
                 align="left", z=0, family=None, weight=None, collection=None, opacity=1.0, blend="normal", blur=None,
                 soft=None, anchor="baseline-left", effects=None, stroke=None, paint_order="normal", split="char"):
    """Per-character text: one raster text layer per visible glyph (or per word / line), grouped. Returns ``Glyphs``.

    Same parameters and meaning as ``text_layer`` (raster engine, straight text; no ``curve`` / ``body`` / ``reveal``).
    Every piece is an ordinary raster text layer holding one character (``split='char'``), one word (``'word'``, runs of
    non-space characters) or one line (``'line'``), placed at the pen position the character has in the whole text
    (kerning and ``tracking`` included, see ``pen_positions``), so the pieces together look like the ``text_layer`` of
    the same text. Each piece has ``k2d_kind = 'text'`` (refresh / readback as a text layer) and a ``k2d_source`` JSON
    ``{"builder": "text.glyph_layers", "group", "index", "char", "split", "line", "rank"}`` (index: 1-based position in
    ``text``, newline counts; char: the piece's string; rank: 0-based reading order). Names: ``<name>.g<index>``.

    ``opacity``, ``blend``, ``blur`` / ``soft`` and ``effects`` go on the group (the whole text, like one text layer);
    animate the pieces with core / anim calls or ``key_glyphs``. Members get z = ``z + rank * 0.001`` inside the group.
    """
    if split not in ("char", "word", "line"):
        raise ValueError("split: 'char' | 'word' | 'line'")
    if align not in ("left", "center", "right"):
        raise ValueError("align: left|center|right")
    p = {"text": str(text), "font": str(font), "family": family, "weight": weight, "size_px": float(size_px),
         "x": float(x), "y": float(y), "z": float(z), "color": _hex(color), "tracking": float(tracking),
         "line_height": float(line_height) if line_height else None, "align": align, "curve": None,
         "engine": "raster", "anchor": anchor, "body": {}, "reveal": {}, "stroke": _norm_stroke(stroke, paint_order)}
    _validate(p)
    fnt = resolve_font(font, family, weight)
    pieces = _pieces(p["text"], split)
    if not pieces:
        raise ValueError("glyph_layers: the text has no visible characters")
    ox, oy = _text_origin(name, p, fnt)
    lh = _line_height(p)
    lay = []
    for ln in p["text"].split("\n"):
        xs, wid = pen_positions(fnt, ln, p["size_px"], p["tracking"])
        lay.append((xs, {"left": ox, "center": ox - wid / 2, "right": ox - wid}[align]))
    wd = len(str(len(p["text"])))
    coll = collection or bpy.context.scene.collection
    objs, info = [], []
    for rank, (idx, s, L, k) in enumerate(pieces):
        xs, x0 = lay[L]
        o = _create_layer(f"{name}.g{idx:0{wd}d}", s, font, size_px, x0 + xs[k], oy + L * lh, color,
                          tracking if len(s) > 1 else 0.0, line_height, "left", None, "raster", p["z"] + rank * 0.001,
                          family, weight, coll, "normal", None, None, "baseline-left", None, None, p["stroke"],
                          paint_order)
        meta = {"builder": GLYPH_BUILDER, "group": name, "index": idx, "char": s, "split": split, "line": L,
                "rank": rank}
        o["k2d_source"] = json.dumps(meta, ensure_ascii=False)
        objs.append(o)
        info.append({"index": idx, "char": s, "line": L, "rank": rank})
    _refresh(objs)                                      # one Node call for every piece
    g = core.group(name, objs, z=p["z"], opacity=opacity, blend=blend, blur=blur, soft=soft, collection=coll)
    g.obj["k2d_source"] = json.dumps({"builder": GLYPH_BUILDER, "text": p["text"], "split": split, "font": str(font),
                                      "size_px": p["size_px"], "x": p["x"], "y": p["y"], "anchor": str(anchor),
                                      "align": align, "count": len(objs)}, ensure_ascii=False)
    if effects:
        fx.set(g.obj, effects)
    return Glyphs(g.obj, objs, info)


def glyph_info(obj):
    """The ``k2d_source`` dict of a glyph layer (index, char, split, line, rank, group), or None for other objects."""
    raw = _layer_obj(obj).get("k2d_source")
    if not raw:
        return None
    d = json.loads(raw)
    return d if d.get("builder") == GLYPH_BUILDER and "index" in d else None


def _order_steps(n, order, seed):
    """Stagger step of each of n pieces (reading order) for ``key_glyphs``."""
    if callable(order):
        return [order(k, n) for k in range(n)]
    if isinstance(order, (list, tuple)):
        if sorted(order) != list(range(n)):
            raise ValueError("order list must be a permutation of range(len(glyphs))")
        step = [0] * n
        for s, k in enumerate(order):
            step[k] = s
        return step
    if order == "forward":
        return list(range(n))
    if order == "reverse":
        return list(range(n - 1, -1, -1))
    if order in ("center", "edges"):
        d = [abs(k - (n - 1) / 2.0) for k in range(n)]
        levels = sorted(set(d))
        if order == "edges":
            levels = levels[::-1]
        return [levels.index(v) for v in d]
    if order == "random":
        import random
        perm = list(range(n))
        random.Random(seed).shuffle(perm)
        return _order_steps(n, perm, seed)
    raise ValueError("order: 'forward' | 'reverse' | 'center' | 'edges' | 'random' | permutation list | callable")


def key_glyphs(glyphs, fn, start, every=1, order="forward", seed=0):
    """Stagger: call ``fn(glyph_obj, frame, k)`` once per piece, piece k (reading order) at
    ``frame = start + floor(step_k * every)``; ``step_k`` comes from ``order``:

    'forward' (0, 1, 2 ...), 'reverse', 'center' (middle first, equal distances together), 'edges' (outside in),
    'random' (shuffled with ``seed``), a permutation list (the k-th entry is the piece that goes k-th), or a callable
    ``order(k, n) -> step``. ``every`` may be fractional (0.5 = two pieces per frame). ``fn`` keys whatever it likes
    with the usual key functions (``core.key_opacity``, ``core.key_offset``, ``anim.key_scale`` ...), relative to
    ``frame``. Returns ``[(glyph_obj, frame)]`` in reading order."""
    objs = list(glyphs)
    steps = _order_steps(len(objs), order, seed)
    out = []
    for k, (o, s) in enumerate(zip(objs, steps)):
        f = int(start) + int(math.floor(s * float(every) + 1e-9))
        fn(o, f, k)
        out.append((o, f))
    return out
