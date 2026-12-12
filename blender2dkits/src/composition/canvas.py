# SPDX-License-Identifier: GPL-3.0-or-later
"""blender2dkits.canvas - small NumPy canvas helpers: lines, circles and discs, a 5x7 monospace bitmap font, named RGB blend
modes, and painting onto a transparent layer.

All of it works on plain NumPy arrays (float32 HxWx3 in [0, 1], the text also on uint8), with no Blender and no fonts, so the
same code runs in plain Python and in Blender. Turn a finished canvas into a layer with
``core.image_layer(name, array=rgba, rect=...)`` (docs/reference/composition/compose.md, section 3).

    from blender2dkits import canvas, core

    def hud(c):                                              # c: float32 HxWx3 in [0, 1]
        canvas.draw_line_aa(c, (6, 100), (634, 100), (13, 52, 86), width=3)
        canvas.draw_text_mono(c, 8, 8, 'FRAME 012', (13, 52, 86), scale=2)
        return c

    rgba = canvas.paint_to_layer(hud, 150, 640, 'layer')     # uint8 straight-alpha RGBA, only what hud drew
    core.image_layer('hud', rect=(640, 672, 640, 150), array=rgba)

Drawing: ``draw_line_aa`` (hard-edged segment, odd pixel widths), ``draw_circle_outline``, ``draw_filled_disc`` (1 px soft
edge). Text: ``draw_text_mono`` with ``FONT_5X7`` (``SUPPORTED_CHARS``: A-Z, 0-9, space and ``. , : - _ + = * / # % @ " ( ) > <``;
lower case is drawn as upper case), ``unsupported_chars``, ``build_ascii_atlas`` (16-level density glyphs for ASCII-art
looks). Layers: ``paint_to_layer(paint, h, w, output)`` runs a source-over paint function on black and on white and returns
the painted elements alone (``'layer'`` RGBA or ``'mask'`` alpha); ``check_output`` validates ``'frame' | 'layer' | 'mask'``;
``blend_rgb(base, src, mode)`` blends with ``BLEND_MODES``.

``paint_to_layer`` recovers the layer without touching any drawing code: for source-over drawing,
``black = colour * alpha`` and ``white = colour * alpha + (1 - alpha)``, so ``alpha = 1 - mean(white - black)`` and
``colour = black / alpha``. Because that only holds for plain source-over, layer output always paints with the ``normal``
blend mode (blend the finished layer with ``core.image_layer(blend=...)``).
"""
import math

import numpy as np

__all__ = ['color_f32', 'clamp_alpha', 'stroke_polyline', 'draw_line_aa', 'draw_circle_outline', 'draw_filled_disc',
           'FONT_5X7', 'SUPPORTED_CHARS', 'unsupported_chars', 'draw_text_mono', 'build_ascii_atlas',
           'OUTPUTS', 'BLEND_MODES', 'check_output', 'blend_rgb', 'paint_to_layer']


# ---------------------------------------------------------------- drawing (hard-edged strokes, soft discs)

def color_f32(color) -> np.ndarray:
    """Return a three-channel float32 colour, scaling RGB values above 1 by 1/255."""
    c = np.asarray(color, dtype=np.float32)
    if c.shape != (3,):
        raise ValueError('expected RGB 3-tuple')
    return c / 255.0 if c.max() > 1.0 else c


def clamp_alpha(alpha) -> float:
    """Clamp a scalar opacity to [0, 1]."""
    return max(0.0, min(1.0, float(alpha)))


def _blend_mask(canvas, bx0, by0, mask, col, alpha):
    """Write ``col`` where ``mask`` (a bool patch whose top-left is (bx0, by0)) is set: overwrite at alpha 1, else mix once."""
    sub = canvas[by0:by0 + mask.shape[0], bx0:bx0 + mask.shape[1]]
    if alpha >= 0.999:
        sub[mask] = col
    else:
        sub[mask] = sub[mask] * (1.0 - alpha) + col * alpha


def _segment_samples(x0, y0, x1, y1):
    dist = math.hypot(x1 - x0, y1 - y0)
    steps = max(2, int(math.ceil(dist * 1.5)) + 1)
    return (np.rint(np.linspace(x0, x1, steps)).astype(np.int32),
            np.rint(np.linspace(y0, y1, steps)).astype(np.int32))


def stroke_polyline(canvas, pts_x, pts_y, color, width, alpha):
    """Stroke the polyline (pts_x[i], pts_y[i]) as ONE mask, so overlapping samples and joints never blend twice."""
    H, W = canvas.shape[:2]
    xs_l, ys_l = [], []
    for i in range(len(pts_x) - 1):
        sx, sy = _segment_samples(float(pts_x[i]), float(pts_y[i]), float(pts_x[i + 1]), float(pts_y[i + 1]))
        xs_l.append(sx)
        ys_l.append(sy)
    if not xs_l:
        return
    xs, ys = np.concatenate(xs_l), np.concatenate(ys_l)
    r = max(0, (int(width) - 1) // 2)
    bx0, bx1 = max(0, int(xs.min()) - r), min(W - 1, int(xs.max()) + r)
    by0, by1 = max(0, int(ys.min()) - r), min(H - 1, int(ys.max()) + r)
    if bx0 > bx1 or by0 > by1:
        return
    mask = np.zeros((by1 - by0 + 1, bx1 - bx0 + 1), dtype=bool)
    for dy in range(-r, r + 1):
        for dx in range(-r, r + 1):
            xx, yy = xs + dx, ys + dy
            ok = (xx >= 0) & (xx < W) & (yy >= 0) & (yy < H)
            if np.any(ok):
                mask[yy[ok] - by0, xx[ok] - bx0] = True
    _blend_mask(canvas, bx0, by0, mask, color_f32(color), clamp_alpha(alpha))


def draw_line_aa(canvas: np.ndarray, p0, p1, color, *, width: int = 1, alpha: float = 1.0):
    """Draw a crisp, hard-edged segment on a float32 [0,1] HxWx3 canvas (vectorized dense sampling, nearest pixel).

    Despite the historical name the line is NOT anti-aliased; draw on a larger canvas and ``downsample_box`` it for soft
    edges. ``width`` counts odd pixel diameters: 1-2 -> 1 px, 3-4 -> 3 px, 5-6 -> 5 px. ``alpha`` mixes the stroke with
    the canvas (0 = nothing, 1 = overwrite); a wide stroke is blended once, not once per overlapping sample.
    """
    stroke_polyline(canvas, (p0[0], p1[0]), (p0[1], p1[1]), color, width, alpha)


def draw_circle_outline(canvas: np.ndarray, cx: float, cy: float, radius: float, color, *, width: int = 1,
                        steps: int = 128, alpha: float = 1.0):
    if radius <= 0.5:
        return
    ang = np.linspace(0.0, 2.0 * math.pi, steps + 1, dtype=np.float32)
    stroke_polyline(canvas, cx + radius * np.cos(ang), cy + radius * np.sin(ang), color, width, alpha)


def draw_filled_disc(canvas: np.ndarray, cx: float, cy: float, radius: float, color, *, alpha: float = 1.0):
    """Draw a solid disc with a 1 px soft edge onto a float32 [0,1] canvas; ``alpha`` scales the whole disc."""
    if radius <= 0.5:
        return
    H, W = canvas.shape[:2]
    x0 = max(0, int(math.floor(cx - radius - 2)))
    y0 = max(0, int(math.floor(cy - radius - 2)))
    x1 = min(W, int(math.ceil(cx + radius + 2)))
    y1 = min(H, int(math.ceil(cy + radius + 2)))
    if x0 >= x1 or y0 >= y1:
        return
    yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float32)
    dist = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2)
    cov = np.clip(radius + 0.5 - dist, 0.0, 1.0)[..., None]
    a = clamp_alpha(alpha)
    if a < 0.999:
        cov = cov * a
    col = color_f32(color)
    patch = canvas[y0:y1, x0:x1]
    canvas[y0:y1, x0:x1] = patch * (1.0 - cov) + col * cov


# ---------------------------------------------------------------- 5x7 monospace bitmap font

# Compact 5x7 uppercase + digits + common technical punctuation bitmaps
_RAW_GLYPHS = {
    ' ': ["00000", "00000", "00000", "00000", "00000", "00000", "00000"],
    '.': ["00000", "00000", "00000", "00000", "00000", "01100", "01100"],
    ',': ["00000", "00000", "00000", "00000", "00110", "00100", "01000"],
    ':': ["00000", "00100", "00100", "00000", "00100", "00100", "00000"],
    '-': ["00000", "00000", "00000", "11111", "00000", "00000", "00000"],
    '_': ["00000", "00000", "00000", "00000", "00000", "00000", "11111"],
    '+': ["00000", "00100", "00100", "11111", "00100", "00100", "00000"],
    '=': ["00000", "00000", "11111", "00000", "11111", "00000", "00000"],
    '*': ["00000", "10101", "01110", "11111", "01110", "10101", "00000"],
    '/': ["00001", "00010", "00010", "00100", "01000", "01000", "10000"],
    '#': ["01010", "01010", "11111", "01010", "11111", "01010", "01010"],
    '%': ["11001", "11010", "00010", "00100", "01000", "01011", "10011"],
    '@': ["01110", "10001", "10111", "10101", "10111", "10000", "01110"],
    '"': ["01010", "01010", "00000", "00000", "00000", "00000", "00000"],
    '(': ["00010", "00100", "01000", "01000", "01000", "00100", "00010"],
    ')': ["01000", "00100", "00010", "00010", "00010", "00100", "01000"],
    '>': ["10000", "01000", "00100", "00010", "00100", "01000", "10000"],
    '<': ["00001", "00010", "00100", "01000", "00100", "00010", "00001"],
    '0': ["01110", "10001", "10011", "10101", "11001", "10001", "01110"],
    '1': ["00100", "01100", "00100", "00100", "00100", "00100", "01110"],
    '2': ["01110", "10001", "00001", "00110", "01000", "10000", "11111"],
    '3': ["11110", "00001", "00001", "01110", "00001", "00001", "11110"],
    '4': ["00010", "00110", "01010", "10010", "11111", "00010", "00010"],
    '5': ["11111", "10000", "11110", "00001", "00001", "10001", "01110"],
    '6': ["00110", "01000", "10000", "11110", "10001", "10001", "01110"],
    '7': ["11111", "00001", "00010", "00100", "01000", "01000", "01000"],
    '8': ["01110", "10001", "10001", "01110", "10001", "10001", "01110"],
    '9': ["01110", "10001", "10001", "01111", "00001", "00010", "01100"],
    'A': ["01110", "10001", "10001", "11111", "10001", "10001", "10001"],
    'B': ["11110", "10001", "10001", "11110", "10001", "10001", "11110"],
    'C': ["01110", "10001", "10000", "10000", "10000", "10001", "01110"],
    'D': ["11100", "10010", "10001", "10001", "10001", "10010", "11100"],
    'E': ["11111", "10000", "10000", "11110", "10000", "10000", "11111"],
    'F': ["11111", "10000", "10000", "11110", "10000", "10000", "10000"],
    'G': ["01110", "10001", "10000", "10111", "10001", "10001", "01110"],
    'H': ["10001", "10001", "10001", "11111", "10001", "10001", "10001"],
    'I': ["01110", "00100", "00100", "00100", "00100", "00100", "01110"],
    'J': ["00111", "00010", "00010", "00010", "10010", "10010", "01100"],
    'K': ["10001", "10010", "10100", "11000", "10100", "10010", "10001"],
    'L': ["10000", "10000", "10000", "10000", "10000", "10000", "11111"],
    'M': ["10001", "11011", "10101", "10101", "10001", "10001", "10001"],
    'N': ["10001", "11001", "10101", "10011", "10001", "10001", "10001"],
    'O': ["01110", "10001", "10001", "10001", "10001", "10001", "01110"],
    'P': ["11110", "10001", "10001", "11110", "10000", "10000", "10000"],
    'Q': ["01110", "10001", "10001", "10001", "10101", "10010", "01101"],
    'R': ["11110", "10001", "10001", "11110", "10100", "10010", "10001"],
    'S': ["01111", "10000", "10000", "01110", "00001", "00001", "11110"],
    'T': ["11111", "00100", "00100", "00100", "00100", "00100", "00100"],
    'U': ["10001", "10001", "10001", "10001", "10001", "10001", "01110"],
    'V': ["10001", "10001", "10001", "10001", "10001", "01010", "00100"],
    'W': ["10001", "10001", "10001", "10101", "10101", "11011", "10001"],
    'X': ["10001", "10001", "01010", "00100", "01010", "10001", "10001"],
    'Y': ["10001", "10001", "01010", "00100", "00100", "00100", "00100"],
    'Z': ["11111", "00001", "00010", "00100", "01000", "10000", "11111"],
}

FONT_5X7 = {
    ch: np.array([[1.0 if bit == '1' else 0.0 for bit in row] for row in rows], dtype=np.float32)
    for ch, rows in _RAW_GLYPHS.items()
}


def build_ascii_atlas(chars=" .:-=+*#%@MWB08@"):
    """Return float32 (N, 9, 6) padded glyph atlas built solely with NumPy."""
    out = np.zeros((len(chars), 9, 6), dtype=np.float32)
    for i, ch in enumerate(chars):
        bmp = FONT_5X7.get(ch.upper(), FONT_5X7[' '])
        out[i, 1:8, 0:5] = bmp
    return out


SUPPORTED_CHARS = ''.join(sorted(FONT_5X7))


def unsupported_chars(text, *, upper=True):
    """Sorted string of the characters in ``text`` that ``draw_text_mono`` has no glyph for (newlines are ignored)."""
    seen = set()
    for ch in str(text):
        if ch in '\r\n':
            continue
        if FONT_5X7.get(ch.upper() if upper else ch) is None:
            seen.add(ch)
    return ''.join(sorted(seen))


def draw_text_mono(canvas, x, y, text, color, *, scale=1, line_gap=2, alpha=1.0, on_missing='skip', upper=True):
    """Draw multi-line monospace bitmap text directly onto float32 [0,1] or uint8 HxWx3 canvas.

    The glyphs overwrite the canvas pixels (``alpha=1``, the default) or blend with it: ``alpha`` 0..1 mixes ``color``
    over what is there (0.4 = a 40 % tint). The cell is ``6*scale`` px wide and ``(7+line_gap)*scale`` px tall per line.
    ``on_missing``: ``'skip'`` (default; characters without a glyph are left out, see ``SUPPORTED_CHARS``), ``'warn'`` or
    ``'raise'``. ``upper``: draw lower case as upper case (the font has only capitals).
    """
    if on_missing not in ('skip', 'warn', 'raise'):
        raise ValueError(f"on_missing must be 'skip', 'warn' or 'raise' (got {on_missing!r})")
    bad = unsupported_chars(text, upper=upper) if on_missing != 'skip' else ''
    if bad:
        msg = (f'draw_text_mono: no glyph for {bad!r}; supported characters are {SUPPORTED_CHARS!r} '
               f'(lower case is drawn as upper case)')
        if on_missing == 'raise':
            raise ValueError(msg)
        import warnings
        warnings.warn(msg, RuntimeWarning, stacklevel=2)
    a = max(0.0, min(1.0, float(alpha)))
    h, w = canvas.shape[:2]
    is_u8 = canvas.dtype == np.uint8
    col = np.asarray(color, dtype=np.float32)
    if is_u8 and col.max() <= 1.0:
        col = col * 255.0
    elif not is_u8 and col.max() > 1.0:
        col = col / 255.0

    step_x = 6 * scale
    step_y = (7 + line_gap) * scale
    for line_idx, line in enumerate(str(text).splitlines()):
        cy = int(y) + line_idx * step_y
        for ch_idx, ch in enumerate(line):
            cx = int(x) + ch_idx * step_x
            bmp = FONT_5X7.get(ch.upper() if upper else ch)
            if bmp is None or not bmp.any():
                continue
            if scale > 1:
                glyph = np.repeat(np.repeat(bmp, scale, axis=0), scale, axis=1)
            else:
                glyph = bmp
            gh, gw = glyph.shape
            x0, y0 = max(0, cx), max(0, cy)
            x1, y1 = min(w, cx + gw), min(h, cy + gh)
            if x0 >= x1 or y0 >= y1:
                continue
            mask = glyph[y0 - cy:y1 - cy, x0 - cx:x1 - cx] > 0.5
            patch = canvas[y0:y1, x0:x1]
            if a >= 0.999:
                patch[mask] = col.astype(canvas.dtype) if is_u8 else col
            else:
                mixed = patch[mask].astype(np.float32) * (1.0 - a) + col * a
                patch[mask] = np.rint(mixed).astype(np.uint8) if is_u8 else mixed


# ---------------------------------------------------------------- blend modes and layer output

OUTPUTS = ('frame', 'layer', 'mask')
BLEND_MODES = ('normal', 'screen', 'multiply', 'overlay', 'add', 'soft_light')


def check_output(output) -> str:
    out = str(output).strip().lower()
    if out not in OUTPUTS:
        raise ValueError(f'unknown output {output!r}; expected one of {OUTPUTS}')
    return out


def blend_rgb(base: np.ndarray, src: np.ndarray, mode: str) -> np.ndarray:
    """Blend float32 [0, 1] RGB ``src`` over ``base`` with a named blend mode (``BLEND_MODES``)."""
    m = str(mode).strip().lower()
    if m == 'normal':
        return src
    if m == 'screen':
        return 1.0 - (1.0 - base) * (1.0 - src)
    if m == 'multiply':
        return base * src
    if m == 'overlay':
        return np.where(base < 0.5, 2.0 * base * src, 1.0 - 2.0 * (1.0 - base) * (1.0 - src))
    if m == 'add':
        return np.clip(base + src, 0.0, 1.0)
    if m == 'soft_light':
        d = np.where(base <= 0.25, ((16.0 * base - 12.0) * base + 4.0) * base, np.sqrt(np.maximum(base, 0.0)))
        return np.clip(np.where(src <= 0.5, base - (1.0 - 2.0 * src) * base * (1.0 - base),
                                base + (2.0 * src - 1.0) * (d - base)), 0.0, 1.0)
    raise ValueError(f'unknown blend_mode {mode!r}; expected one of {BLEND_MODES}')


def paint_to_layer(paint, height: int, width: int, output: str, *, as_u8: bool = True):
    """Run ``paint(canvas) -> canvas`` (float32 HxWx3 in [0, 1], source-over drawing only) on black and on white and return
    the painted elements alone: ``output='layer'`` -> straight-alpha RGBA (uint8, or float32 in [0, 1] when ``as_u8`` is
    False), ``output='mask'`` -> float32 HxW alpha."""
    blk = np.asarray(paint(np.zeros((height, width, 3), dtype=np.float32)), dtype=np.float32)
    wht = np.asarray(paint(np.ones((height, width, 3), dtype=np.float32)), dtype=np.float32)
    alpha = np.clip(1.0 - (wht - blk).mean(axis=2), 0.0, 1.0)
    # Rounding noise: treat a vanishing alpha as exactly transparent so empty areas stay clean.
    alpha = np.where(alpha < 1e-4, 0.0, alpha).astype(np.float32)
    if output == 'mask':
        return alpha
    rgb = np.where(alpha[..., None] > 0.0, blk / np.maximum(alpha[..., None], 1e-4), 0.0)
    rgba = np.concatenate([np.clip(rgb, 0.0, 1.0), alpha[..., None]], axis=2).astype(np.float32)
    if as_u8:
        return np.clip(np.rint(rgba * 255.0), 0, 255).astype(np.uint8)
    return rgba
