"""blender2dkits.check: the public self-check module. Verify a render instead of eyeballing it.

Works inside Blender's Python and in plain Python (numpy only; PNGs are read with `core.pixels` when bpy is there,
with a built-in zlib reader otherwise, and written by a built-in writer: no PIL). See docs/reference/inspection/check.md.

    from blender2dkits import check
    r = check.Report('minimal', json='out/report.json')
    r.pixel('out/F0010.png', 960, 540, '#36c5f0')                       # PASS/FAIL line, tolerance 1 code value
    r.region('out/F0010.png', (780, 400, 360, 280), want='#36c5f0', stat='all')
    r.bbox('out/F0010.png', '#36c5f0', want=(760, 390, 1160, 690))      # where is the card? (px, y down)
    r.exit()                                                            # non-zero exit status on any FAIL

Conventions (same as core): pixel space, origin top left, x right, y down; pixel (i, j) covers the continuous square
[i, i+1) x [j, j+1), so a layer `rect=(760, 390, 400, 300)` has its left edge at exactly x = 760.0. Colours are 8-bit code
values 0..255 (RGB, or RGBA when a 4-value colour is given). Every result is a `dict` subclass of plain JSON data with
attribute access (`res.ok`, `bb.x0`) and a one-line `str()`.
"""
from __future__ import annotations

import os
import re
import shutil
import struct
import subprocess
import tempfile
import zlib
from pathlib import Path

import numpy as np

if __package__:
    from .keyframe_check import motion_kinks
    from .primitives import _bitmap_font, _draw_text, _text_w, _SIG, write_png
    from .primitives import srgb_decode as _srgb_decode, srgb_encode as _srgb_encode
    from .report import Rec, Report, Result, _fmt, _plain, _rec, _result
else:  # Legacy workflows put the checkout directly on sys.path and import check.
    from keyframe_check import motion_kinks
    from primitives import _bitmap_font, _draw_text, _text_w, _SIG, write_png
    from primitives import srgb_decode as _srgb_decode, srgb_encode as _srgb_encode
    from report import Rec, Report, Result, _fmt, _plain, _rec, _result

_GLYPHS, _BOX = _bitmap_font()

__all__ = ['Rec', 'Result', 'Report', 'read', 'write_png', 'pixel', 'pixels_at', 'region', 'close', 'bbox', 'centroid',
           'edge', 'diff', 'heatmap', 'compare_sheet', 'contact_sheet', 'resize_nearest', 'draw_bitmap_text',
           'video', 'track', 'curve', 'curve_error',
           'find_ffmpeg', 'parse_color', 'similarity', 'highlight_budget', 'velocity_continuity', 'motion_kinks',
           'threshold', 'transition_step_limit', 'steady_layer_flicker', 'parallax_direction_and_bounds',
           'DEFAULT_BANNED_FONTS', 'check_font_compliance', 'compare_track_sync']


# ---------------------------------------------------------------------------------------------- PNG in / out
_CACHE: dict = {}
_CORE = [False, None]          # [probed, core.pixels or None]


def _core_pixels():
    if not _CORE[0]:
        _CORE[0] = True
        try:
            from . import core
            _CORE[1] = core.pixels
        except Exception:
            _CORE[1] = None
    return _CORE[1]


def _read_png_pure(path, alpha):
    data = Path(path).read_bytes()
    if data[:8] != _SIG:
        raise ValueError(f'{path}: not a PNG file')
    pos, idat, plte, trns, hdr = 8, [], None, None, None
    while pos < len(data):
        n = struct.unpack('>I', data[pos:pos + 4])[0]
        typ, body = data[pos + 4:pos + 8], data[pos + 8:pos + 8 + n]
        pos += 12 + n
        if typ == b'IHDR':
            hdr = struct.unpack('>IIBBBBB', body)
        elif typ == b'PLTE':
            plte = np.frombuffer(body, np.uint8).reshape(-1, 3)
        elif typ == b'tRNS':
            trns = np.frombuffer(body, np.uint8)
        elif typ == b'IDAT':
            idat.append(body)
        elif typ == b'IEND':
            break
    w, h, depth, ctype, _, _, inter = hdr
    if inter:
        raise NotImplementedError(f'{path}: interlaced PNG (re-save it without interlacing)')
    chans = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[ctype]
    bits_pp = chans * depth
    bpp = max(1, bits_pp // 8)
    stride = (w * bits_pp + 7) // 8
    raw = zlib.decompress(b''.join(idat))
    img = np.empty((h, stride), np.uint8)
    prev_a = np.zeros(stride, np.int64)
    off = 0
    for y in range(h):
        f = raw[off]
        line = np.frombuffer(raw, np.uint8, stride, off + 1).astype(np.int64)
        off += stride + 1
        if f == 0:
            cur = line
        elif f == 1:
            cur = np.cumsum(line.reshape(-1, bpp), axis=0).reshape(-1) & 255
        elif f == 2:
            cur = (line + prev_a) & 255
        else:
            l, cb, p = line.tolist(), bytearray(stride), prev_a.tolist()
            if f == 3:
                for i in range(stride):
                    a = cb[i - bpp] if i >= bpp else 0
                    cb[i] = (l[i] + ((a + p[i]) >> 1)) & 255
            elif f == 4:
                for i in range(stride):
                    if i >= bpp:
                        a, b, c = cb[i - bpp], p[i], p[i - bpp]
                    else:
                        a, b, c = 0, p[i], 0
                    pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                    pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                    cb[i] = (l[i] + pr) & 255
            else:
                raise ValueError(f'{path}: bad PNG filter {f}')
            cur = np.frombuffer(bytes(cb), np.uint8).astype(np.int64)
        img[y] = cur
        prev_a = cur
    if depth == 8:
        s = img.reshape(h, w, chans).astype(np.float64)
    elif depth == 16:
        s = np.rint(img.reshape(h, w * chans, 2).astype(np.uint32).__mul__(np.array([256, 1], np.uint32)).sum(2)
                    .reshape(h, w, chans) * 255.0 / 65535.0)
    else:
        bits = np.unpackbits(img, axis=1).reshape(h, -1, depth)
        vals = (bits * (1 << np.arange(depth - 1, -1, -1))).sum(2)[:, :w * chans].reshape(h, w, chans)
        s = vals.astype(np.float64) if ctype == 3 else np.rint(vals * 255.0 / ((1 << depth) - 1))
    if ctype == 3:
        idx = s[:, :, 0].astype(int)
        rgb = plte[idx].astype(np.float64)
        a = np.full((h, w), 255.0)
        if trns is not None:
            t = np.full(len(plte), 255.0)
            t[:len(trns)] = trns
            a = t[idx]
    elif ctype in (0, 4):
        rgb = np.repeat(s[:, :, :1], 3, axis=2)
        a = s[:, :, 1] if ctype == 4 else np.full((h, w), 255.0)
    else:
        rgb = s[:, :, :3]
        a = s[:, :, 3] if ctype == 6 else np.full((h, w), 255.0)
    return np.concatenate([rgb, a[:, :, None]], axis=2) if alpha else rgb


def read(png, alpha=False, backend='auto'):
    """-> float64 array (H, W, 3) (or (H, W, 4) with `alpha=True`, straight alpha), 8-bit code values, top row first.
    `png` may be a path or an array (returned as float64, 2-D gray expanded). backend: 'auto' (core.pixels when
    bpy is importable, else the built-in reader), 'pure', 'bpy'. Results are cached by (path, mtime) and read-only."""
    if isinstance(png, np.ndarray):
        a = png.astype(np.float64)
        if a.ndim == 2:
            a = np.repeat(a[:, :, None], 3, axis=2)
        if alpha and a.shape[2] == 3:
            a = np.concatenate([a, np.full(a.shape[:2] + (1,), 255.0)], axis=2)
        return a if alpha else a[:, :, :3]
    p = Path(png).resolve()
    st = p.stat()
    use = backend
    if backend == 'auto':
        use = 'bpy' if _core_pixels() else 'pure'
    key = (str(p), st.st_mtime_ns, st.st_size, bool(alpha), use)
    a = _CACHE.get(key)
    if a is None:
        if use == 'bpy':
            fn = _core_pixels()
            if fn is None:
                raise RuntimeError("backend='bpy' needs Blender's Python")
            a = fn(str(p), alpha=alpha)
        else:
            a = _read_png_pure(p, alpha)
        a.setflags(write=False)
        if len(_CACHE) >= 24:
            _CACHE.pop(next(iter(_CACHE)))
        _CACHE[key] = a
    return a


# ---------------------------------------------------------------------------------------------- colours, selection
_NAMED = {'black': (0, 0, 0), 'white': (255, 255, 255), 'red': (255, 0, 0), 'green': (0, 255, 0), 'blue': (0, 0, 255)}


def parse_color(c):
    """'#rgb' / '#rgba' / '#rrggbb' / '#rrggbbaa', a few names, a number (gray), or 3-4 numbers -> tuple of floats."""
    if isinstance(c, str):
        s = c.strip().lower()
        if s in _NAMED:
            return tuple(float(v) for v in _NAMED[s])
        m = re.fullmatch(r'#([0-9a-f]{3,4}|[0-9a-f]{6}|[0-9a-f]{8})', s)
        if not m:
            raise ValueError(f'bad colour {c!r}: use #rrggbb, (r, g, b) or a number')
        h = m.group(1)
        if len(h) in (3, 4):
            h = ''.join(ch * 2 for ch in h)
        return tuple(float(int(h[i:i + 2], 16)) for i in range(0, len(h), 2))
    if isinstance(c, (int, float, np.number)):
        return (float(c),) * 3
    t = tuple(float(v) for v in c)
    if len(t) not in (3, 4):
        raise ValueError(f'a colour needs 3 or 4 numbers, got {c!r}')
    return t


def _crop(arr, rect):
    """-> (sub-array view, x_offset, y_offset). rect = (x, y, w, h) in whole px; checked against the image."""
    H, W = arr.shape[:2]
    if rect is None:
        return arr, 0, 0
    x, y, w, h = (int(round(v)) for v in rect)
    if w <= 0 or h <= 0 or x < 0 or y < 0 or x + w > W or y + h > H:
        raise ValueError(f'rect {tuple(rect)} (x, y, w, h) is outside the {W}x{H} image or empty')
    return arr[y:y + h, x:x + w], x, y


def _border_mode(arr):
    """Most common colour of the outer ring of arr (a guess at the background)."""
    ring = np.concatenate([arr[0], arr[-1], arr[:, 0], arr[:, -1]], axis=0).astype(np.int64)
    key = ring[:, 0] * 65536 + ring[:, 1] * 256 + ring[:, 2]
    k = np.bincount(key).argmax()
    return np.array([k >> 16, (k >> 8) & 255, k & 255], np.float64)


def _select(arr, target, tol, coverage, bg):
    """-> (weights HxW float 0..1, mask HxW bool). target: colour | predicate(arr)->bool mask | bool mask array."""
    if callable(target):
        m = np.asarray(target(arr), bool)
        return m.astype(np.float64), m
    if isinstance(target, np.ndarray) and target.dtype == bool and target.ndim == 2:
        return target.astype(np.float64), target
    col = np.array(parse_color(target)[:3])
    if not coverage:
        m = np.abs(arr[:, :, :3] - col).max(axis=2) <= tol
        return m.astype(np.float64), m
    b = _border_mode(arr[:, :, :3]) if bg is None else np.array(parse_color(bg)[:3])
    d = col - b
    dd = float(d @ d)
    if dd == 0:
        raise ValueError('coverage mode needs a target colour different from the background (pass bg=...)')
    raw = ((arr[:, :, :3] - b) @ d) / dd
    w = np.clip(raw, 0.0, 1.0)
    eps = max(0.02, 1.5 / np.sqrt(dd))
    w[w < eps] = 0.0
    # only pixels on the background -> target colour line count: a different object's colour is not coverage
    off = np.abs(arr[:, :, :3] - (b + raw[:, :, None] * d)).max(axis=2)
    w[off > max(float(tol), 2.0)] = 0.0
    return w, w > 0


def _pname(png, name, what):
    stem = Path(png).stem if isinstance(png, (str, Path)) else ''
    return name or ((stem + ' ' if stem else '') + what)


# ---------------------------------------------------------------------------------------------- pixel / region
def pixel(png, x, y, want, tol=1, name=None):
    """Result: the code value at pixel (x, y) equals `want` within `tol` per channel (scalar or one per channel)."""
    w = parse_color(want)
    a = read(png, alpha=len(w) == 4)
    H, W = a.shape[:2]
    if not (0 <= x < W and 0 <= y < H):
        raise IndexError(f'pixel ({x}, {y}) is outside the {W}x{H} image')
    got = a[int(y), int(x)]
    dev = np.abs(got - np.array(w))
    t = np.broadcast_to(np.array(tol, float), dev.shape)
    return _result('pixel', _pname(png, name, f'pixel ({x},{y})'), bool((dev <= t).all()), got.astype(int), tuple(int(v) for v in w),
                   f'max dev {dev.max():g}, tol {_fmt(tol)}', x=int(x), y=int(y), max_dev=float(dev.max()))


def pixels_at(png, points, tol=1, name=None):
    """List of Results for `[(x, y, want), ...]`: the 3-5 spot checks in one call."""
    return [pixel(png, x, y, want, tol, name=name and f'{name} ({x},{y})') for x, y, want in points]


def region(png, rect, want=None, stat='mean', tol=1, name=None):
    """Compare the rectangle `rect=(x, y, w, h)` to the colour `want`.
    stat 'mean': the mean colour is within tol.  'all': every pixel is within tol (got = pixels outside tol).
    'max_dev': the largest per-pixel deviation from `want` (from the region's own mean when want is None: a flatness
    test) is <= tol.  With want=None and stat='mean' it just returns the statistics (mean, min, max, std; no `ok`)."""
    w = parse_color(want) if want is not None else None
    a = read(png, alpha=w is not None and len(w) == 4)
    sub, ox, oy = _crop(a, rect)
    nm = _pname(png, name, f'region {tuple(int(v) for v in rect)}')
    flat = sub.reshape(-1, sub.shape[2])
    mean = flat.mean(axis=0)
    if w is None and stat == 'mean':
        return _rec(f'{nm}: mean {_fmt(mean)} min {_fmt(flat.min(0))} max {_fmt(flat.max(0))}', kind='region', name=nm,
                    mean=mean, min=flat.min(0), max=flat.max(0), std=flat.std(0), pixels=len(flat))
    if stat == 'mean':
        dev = np.abs(mean - np.array(w))
        return _result('region', nm, bool((dev <= tol).all()), mean, w, f'mean, max dev {dev.max():.3g}, tol {tol:g}',
                       stat=stat, max_dev=float(dev.max()))
    ref = np.array(w) if w is not None else mean
    dev = np.abs(sub - ref).max(axis=2)
    if stat == 'all':
        bad = dev > tol
        n = int(bad.sum())
        first = None
        if n:
            yy, xx = np.argwhere(bad)[0]
            first = (int(xx) + ox, int(yy) + oy)
        return _result('region', nm, n == 0, n, 0, f'pixels outside tol {tol:g} of {_fmt(ref)}' + (f', first at {first}' if first else ''),
                       stat=stat, first_bad=first, pixels=int(dev.size))
    if stat == 'max_dev':
        m = float(dev.max())
        yy, xx = np.unravel_index(dev.argmax(), dev.shape)
        return _result('region', nm, m <= tol, m, f'<= {tol:g}', f'worst at ({int(xx) + ox},{int(yy) + oy})', stat=stat,
                       worst=(int(xx) + ox, int(yy) + oy))
    raise ValueError("stat must be 'mean', 'all' or 'max_dev'")


def close(name, got, want, tol=0.5):
    """Generic Result: number(s) `got` equals `want` within `tol` (e.g. a measured px position vs a formula)."""
    g, w = np.atleast_1d(np.array(got, float)), np.atleast_1d(np.array(want, float))
    dev = np.abs(g - w)
    return _result('close', name, bool((dev <= tol).all()), got, want, f'max dev {dev.max():.4g}, tol {tol:g}')


# ---------------------------------------------------------------------------------------------- geometry probes
def _geom_check(rec, nm, got, want, px_tol):
    """Attach ok/want to a geometry record when `want` was given."""
    if want is None:
        return rec
    w = np.array(want, float)
    g = np.array([np.nan if v is None else v for v in got], float)
    dev = np.abs(g - w)
    ok = bool(np.all(dev <= px_tol))
    r = _result(rec['kind'], nm, ok, [None if v is None else round(float(v), 3) for v in got],
                [float(v) for v in want], f'max dev {np.nanmax(dev) if not np.isnan(dev).all() else float("nan"):.3g} px, tol {px_tol:g} px')
    r.update({k: v for k, v in rec.items() if k not in r})
    return r


def bbox(png, target, tol=2, rect=None, coverage=False, bg=None, want=None, px_tol=0.5, name=None):
    """Bounding box of the pixels matching `target` (a colour within `tol`, or a predicate `f(arr HxWx3) -> bool mask`,
    or a bool mask). Returns Rec(found, x0, y0, x1, y1, w, h, cx, cy, count) in full-image continuous px (x1, y1 are
    exclusive edges: `rect=(x0, y0, w, h)` for a layer). Whole-pixel edges by default. `coverage=True` (colour target
    on a flat background, `bg` or the most common border colour) estimates sub-pixel edges from the anti-aliased
    boundary pixels (only pixels on the bg -> target colour line count, so other objects are ignored); right for
    axis-aligned shapes. `want=(x0, y0, x1, y1)` makes it a Result (edges within px_tol)."""
    a = read(png)
    sub, ox, oy = _crop(a, rect)
    wts, m = _select(sub, target, tol, coverage, bg)
    nm = _pname(png, name, 'bbox')
    if not m.any():
        rec = _rec(f'{nm}: no matching pixels', kind='bbox', name=nm, found=False, x0=None, y0=None, x1=None, y1=None,
                   w=None, h=None, cx=None, cy=None, count=0)
        if want is not None:
            return _geom_check(rec, nm, [None] * 4, want, px_tol)
        return rec
    cols, rows = np.flatnonzero(m.any(0)), np.flatnonzero(m.any(1))
    if coverage:
        px, py = np.minimum(wts.max(0), 1.0), np.minimum(wts.max(1), 1.0)
        x0, x1 = cols[0] + (1 - px[cols[0]]), cols[-1] + px[cols[-1]]
        y0, y1 = rows[0] + (1 - py[rows[0]]), rows[-1] + py[rows[-1]]
    else:
        x0, x1, y0, y1 = cols[0], cols[-1] + 1, rows[0], rows[-1] + 1
    x0, x1, y0, y1 = (float(v) for v in (x0 + ox, x1 + ox, y0 + oy, y1 + oy))
    rec = _rec(f'{nm}: x {x0:g}..{x1:g}, y {y0:g}..{y1:g} (w {x1 - x0:g}, h {y1 - y0:g}), {int(m.sum())} px', kind='bbox',
               name=nm, found=True, x0=x0, y0=y0, x1=x1, y1=y1, w=x1 - x0, h=y1 - y0, cx=(x0 + x1) / 2, cy=(y0 + y1) / 2,
               count=int(m.sum()))
    return _geom_check(rec, nm, [x0, y0, x1, y1], want, px_tol)


def centroid(png, target, tol=2, rect=None, coverage=False, bg=None, want=None, px_tol=0.5, name=None):
    """Centre of mass (cx, cy), continuous px (a pixel's centre is i + 0.5), of the pixels matching `target`; with
    `coverage=True` each pixel is weighted by its anti-aliasing coverage (sub-pixel accurate). `want=(cx, cy)` -> Result."""
    a = read(png)
    sub, ox, oy = _crop(a, rect)
    wts, m = _select(sub, target, tol, coverage, bg)
    nm = _pname(png, name, 'centroid')
    s = wts.sum()
    if s <= 0:
        rec = _rec(f'{nm}: no matching pixels', kind='centroid', name=nm, found=False, cx=None, cy=None, count=0)
        return _geom_check(rec, nm, [None] * 2, want, px_tol) if want is not None else rec
    yy, xx = np.mgrid[0:wts.shape[0], 0:wts.shape[1]]
    cx, cy = float((wts * (xx + 0.5)).sum() / s + ox), float((wts * (yy + 0.5)).sum() / s + oy)
    rec = _rec(f'{nm}: ({cx:.3f}, {cy:.3f}), area {s:.1f} px', kind='centroid', name=nm, found=True, cx=cx, cy=cy,
               area=float(s), count=int(m.sum()))
    return _geom_check(rec, nm, [cx, cy], want, px_tol)


def _find_edges(line, min_step, noise):
    """Sub-pixel edges along a (N, 3) pixel line: [(pos, from_colour, to_colour, step)]. A run of adjacent pixels that
    differ by more than `noise` is one transition; its position is where the area-sampled step sits (the sum of the
    'still the old colour' fractions), exact for anti-aliased and for blurred edges (the 50 % point of a symmetric blur)."""
    out = []
    d = np.abs(np.diff(line, axis=0)).max(axis=1)
    act = np.flatnonzero(d > noise)
    if act.size == 0:
        return out
    runs = np.split(act, np.flatnonzero(np.diff(act) > 1) + 1)

    def place(lo, hi):
        A, B = line[lo], line[hi]
        dl = B - A
        dd = float(dl @ dl)
        c = np.clip(((line[lo:hi + 1] - A) @ dl) / dd, 0, 1)
        return lo + float((1 - c).sum()), A, B, float(np.abs(dl).max())

    for r in runs:
        lo, hi = int(r[0]), int(r[-1]) + 1
        if np.abs(line[hi] - line[lo]).max() >= min_step:
            out.append(place(lo, hi))
        else:
            dev = np.abs(line[lo:hi + 1] - line[lo]).max(axis=1)
            pk = lo + int(dev.argmax())
            if dev.max() >= min_step and lo < pk < hi:      # a thin bar: two edges around the peak
                out.append(place(lo, pk))
                out.append(place(pk, hi))
    return out


def edge(png, row=None, col=None, span=None, min_step=24, noise=2, which='first', want=None, px_tol=0.5, name=None):
    """Sub-pixel position of a colour step along one pixel row (`row=y`, scans x) or column (`col=x`, scans y).
    `span=(a, b)` limits the scan to a..b along the line; `min_step` = smallest total change (code values) that counts;
    `noise` = adjacent differences below this are flat; `which` = 'first' | 'last' | 'strongest' | index into the edges.
    Returns Rec(found, pos, axis, line, edges=[{pos, from, to, step}]); `pos` is continuous full-image px (an edge between
    pixel 759 and 760 is 760.0). Needs one settled pixel on each side of an edge (thin 1 px lines: use `bbox`).
    `want=pos` -> Result."""
    if (row is None) == (col is None):
        raise ValueError('give exactly one of row= or col=')
    a = read(png)
    H, W = a.shape[:2]
    if row is not None:
        axis, idx, full = 'x', int(row), a[int(row)]
        if not 0 <= idx < H:
            raise IndexError(f'row {row} outside the {W}x{H} image')
    else:
        axis, idx, full = 'y', int(col), a[:, int(col)]
        if not 0 <= idx < W:
            raise IndexError(f'col {col} outside the {W}x{H} image')
    s0, s1 = (0, len(full)) if span is None else (int(span[0]), int(span[1]))
    es = _find_edges(full[s0:s1], min_step, noise)
    edges = [dict(pos=p + s0, **{'from': A.astype(int), 'to': B.astype(int), 'step': st}) for p, A, B, st in es]
    nm = _pname(png, name, f'edge {"row" if row is not None else "col"} {idx}')
    if not edges:
        rec = _rec(f'{nm}: no edge (min_step {min_step})', kind='edge', name=nm, found=False, pos=None, axis=axis, line=idx, edges=[])
        return _geom_check(rec, nm, [None], [want], px_tol) if want is not None else rec
    if which == 'first':
        e = edges[0]
    elif which == 'last':
        e = edges[-1]
    elif which == 'strongest':
        e = max(edges, key=lambda v: v['step'])
    else:
        e = edges[int(which)]
    rec = _rec(f'{nm}: {axis} = {e["pos"]:.3f} ({len(edges)} edge{"s" if len(edges) != 1 else ""}; {_fmt(e["from"])} -> {_fmt(e["to"])})',
               kind='edge', name=nm, found=True, pos=e['pos'], axis=axis, line=idx, edges=edges)
    return _geom_check(rec, nm, [e['pos']], [want] if want is not None else None, px_tol)


def _rect_outline(img, rect, color, t=2):
    x, y, w, h = (int(v) for v in rect)
    H, W = img.shape[:2]
    c = np.array(color[:3], np.float64)
    for (a, b, cw, ch) in ((x, y, w, t), (x, y + h - t, w, t), (x, y, t, h), (x + w - t, y, t, h)):
        img[max(b, 0):max(min(b + ch, H), 0), max(a, 0):max(min(a + cw, W), 0)] = c
    return img


# ---------------------------------------------------------------------------------------------- diff
_HEAT = np.array([[0, 0, 0], [20, 20, 140], [190, 20, 120], [255, 170, 0], [255, 255, 255]], np.float64)


def _size_check(a, b):
    if a.shape != b.shape:
        raise ValueError(f'size mismatch: {a.shape[1]}x{a.shape[0]} vs {b.shape[1]}x{b.shape[0]}')


def heatmap(a, b, out_png=None, scale=64.0, rect=None):
    """Diff heat-map: per-pixel max-channel |a - b| mapped black (0) -> blue -> magenta -> orange -> white (>= `scale`
    code values; sqrt ramp so a 1-level difference is visible). Returns the (H, W, 3) array; writes it if `out_png`."""
    A, B = read(a), read(b)
    _size_check(A, B)
    d = np.abs(A - B).max(axis=2)
    t = np.sqrt(np.clip(d / float(scale), 0, 1))
    xs = np.linspace(0, 1, len(_HEAT))
    img = np.stack([np.interp(t, xs, _HEAT[:, k]) for k in range(3)], axis=2)
    if out_png:
        write_png(out_png, img)
    return img


def diff(a, b, tol=0, rect=None, heatmap_png=None, scale=64.0, max_mae=None, max_pct=None, name=None):
    """Compare two images (paths or arrays, same size). Rec with `mae` (RGB mean abs error, 0..255, same as core.mae),
    `rmse`, `max` (largest single-channel difference), `pct_over` (% of pixels with any channel difference > tol),
    `channels` (MAE per R, G, B), `bias` (mean b - a per channel: positive = b brighter), `worst` (x, y) and, with
    `heatmap_png=path`, a heat map file (see `heatmap`). With `max_mae` / `max_pct` it is a Result (ok if both hold)."""
    A, B = read(a), read(b)
    _size_check(A, B)
    sa, _, _ = _crop(A, rect)
    sb, ox, oy = _crop(B, rect)
    d = sb - sa
    ad = np.abs(d)
    mx = ad.max(axis=2)
    mae = float(ad.mean())
    n_over = int((mx > tol).sum())
    pct = 100.0 * n_over / mx.size
    yy, xx = np.unravel_index(mx.argmax(), mx.shape)
    stats = dict(mae=mae, rmse=float(np.sqrt((d ** 2).mean())), max=float(mx.max()), pct_over=pct, n_over=n_over, tol=tol,
                 channels=dict(zip('rgb', ad.mean(axis=(0, 1)))), bias=dict(zip('rgb', d.mean(axis=(0, 1)))),
                 worst=(int(xx) + ox, int(yy) + oy), size=[B.shape[1], B.shape[0]])
    if heatmap_png:
        h = heatmap(a, b, None, scale)
        write_png(heatmap_png, h)
        stats['heatmap'] = str(heatmap_png)
    la = a if isinstance(a, (str, Path)) else None
    nm = name or (f'diff {Path(la).stem}' if la else 'diff')
    txt = f'MAE {mae:.3f}, max {stats["max"]:g}, {pct:.2f}% px over tol {tol:g}, worst at {stats["worst"]}'
    if max_mae is None and max_pct is None:
        return _rec(f'{nm}: {txt}', kind='diff', name=nm, **stats)
    ok = (max_mae is None or mae <= max_mae) and (max_pct is None or pct <= max_pct)
    want = ', '.join(s for s in (f'MAE <= {max_mae:g}' if max_mae is not None else '', f'over-tol <= {max_pct:g}%' if max_pct is not None else '') if s)
    return _result('diff', nm, ok, f'MAE {mae:.3f}, {pct:.2f}% over', want, txt, **stats)


# ---------------------------------------------------------------------------------------------- perceptual similarity
SIM_WEIGHTS = {'structure': 0.4, 'edges': 0.3, 'color': 0.3}   # exponents of the weighted geometric mean (sum 1)
SIM_DE_SCALE = 25.0     # colour term = max(0, 1 - mean dE76 / SIM_DE_SCALE): dE 1 (just noticeable) -> 0.96
_SSIM_C1, _SSIM_C2 = (0.01 * 255) ** 2, (0.03 * 255) ** 2       # Wang et al. 2004, L = 255
_GMS_C = 170.0          # Xue et al. 2014 (GMSD), Prewitt / 3 on 0..255 luma


def _luma(arr):
    return arr[..., 0] * 0.299 + arr[..., 1] * 0.587 + arr[..., 2] * 0.114


def _gauss(img, sigma=1.5):
    """Separable Gaussian (radius 4 sigma rounded, edge-replicated), numpy only."""
    r = max(1, int(round(4 * sigma)))
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2)
    k /= k.sum()
    p = np.pad(img, ((r, r), (0, 0)), mode='edge')
    out = sum(w * p[i:i + img.shape[0]] for i, w in enumerate(k))
    p = np.pad(out, ((0, 0), (r, r)), mode='edge')
    return sum(w * p[:, i:i + img.shape[1]] for i, w in enumerate(k))


def _ssim_map(x, y):
    mx, my = _gauss(x), _gauss(y)
    sxx = _gauss(x * x) - mx * mx
    syy = _gauss(y * y) - my * my
    sxy = _gauss(x * y) - mx * my
    return ((2 * mx * my + _SSIM_C1) * (2 * sxy + _SSIM_C2)) / ((mx * mx + my * my + _SSIM_C1) * (sxx + syy + _SSIM_C2))


def _grad_mag(x):
    p = np.pad(x, 1, mode='edge')
    gx = (p[:-2, 2:] + p[1:-1, 2:] + p[2:, 2:] - p[:-2, :-2] - p[1:-1, :-2] - p[2:, :-2]) / 3.0
    gy = (p[2:, :-2] + p[2:, 1:-1] + p[2:, 2:] - p[:-2, :-2] - p[:-2, 1:-1] - p[:-2, 2:]) / 3.0
    return np.sqrt(gx * gx + gy * gy)


def _lab(arr):
    """sRGB code values (..., 3) -> CIE L*a*b* (D65)."""
    c = arr[..., :3] / 255.0
    lin = _srgb_decode(c)
    m = np.array([[0.4124564, 0.3575761, 0.1804375], [0.2126729, 0.7151522, 0.0721750], [0.0193339, 0.1191920, 0.9503041]])
    xyz = lin @ m.T / np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > (6 / 29) ** 3, np.cbrt(xyz), xyz / (3 * (6 / 29) ** 2) + 4 / 29)
    return np.stack([116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])], axis=-1)


def _best_shift(A, B, n):
    """Integer (dx, dy) in [-n, n]^2 that minimises the luma MAE of B shifted onto A (overlap only)."""
    la, lb = _luma(A), _luma(B)
    H, W = la.shape
    best = (np.inf, 0, 0)
    for dy in range(-n, n + 1):
        for dx in range(-n, n + 1):
            a = la[max(0, dy):H + min(0, dy), max(0, dx):W + min(0, dx)]
            b = lb[max(0, -dy):H + min(0, -dy), max(0, -dx):W + min(0, -dx)]
            e = float(np.abs(a - b).mean())
            if e < best[0] - 1e-9:
                best = (e, dx, dy)
    return best[1], best[2]


def _sim_score(s, g, de):
    """Weighted geometric mean (SIM_WEIGHTS) of mean SSIM, mean GMS and the dE colour term, as a percentage."""
    parts = {'structure': float(np.clip(s, 0, 1)), 'edges': float(np.clip(g, 0, 1)),
             'color': float(max(0.0, 1.0 - de / SIM_DE_SCALE))}
    return 100.0 * float(np.prod([max(parts[k], 1e-9) ** w for k, w in SIM_WEIGHTS.items()])), parts


def similarity(a, b, rect=None, align=0, min_score=None, map_png=None, name=None, tiles=8, scale='auto'):
    """Perceptual similarity of image `b` (our render) to `a` (the reference), as a percentage, for "does it look like the
    source" checks where pixel-exact MAE is the wrong yardstick (a look-alike at 95-99 % is the goal, docs/reference/inspection/check.md).

    Three parts on the RGB code values (alpha ignored), each 0..1:
      structure  mean SSIM of the luma (Gaussian window sigma 1.5; Wang et al. 2004)
      edges      mean gradient-magnitude similarity (Prewitt; Xue et al. 2014, GMSD); `gmsd` = its deviation
      color      1 - mean CIE76 dE / SIM_DE_SCALE (clipped at 0); `de_mean`, `de_p95` reported
    Each set of parts is folded into 100 * structure^0.4 * edges^0.3 * color^0.3 (SIM_WEIGHTS), once for the whole frame
    (`global`) and once per tile of a `tiles` x `tiles` grid (`worst_tile`, its `worst_rect`);
    score = (global + worst_tile) / 2, so a missing or wrong element in one place pulls the score down even when the rest
    of the frame is right. `scale='auto'` first area-averages both images so the short side is about 256 px (Wang's
    viewing-distance rule: film grain and sub-pixel edge differences count as much as the eye sees them at full-frame
    viewing); pass 1 to compare at full resolution, or any integer factor.
    A screening number, NOT a verdict: always look at the pair too (compare_sheet / map_png). `align=n` first searches the
    integer shift within +-n px (full resolution) that best lines b up with a (reported as `shift`; the parts are then
    measured on the overlap). `map_png` writes the per-pixel dissimilarity (1 - SSIM, heat ramp) at the measured scale.
    With `min_score` it is a Result (ok if score >= min_score)."""
    A, B = read(a), read(b)
    _size_check(A, B)
    A, _, _ = _crop(A[..., :3], rect)
    B, ox, oy = _crop(B[..., :3], rect)
    dx = dy = 0
    if align:
        dx, dy = _best_shift(A, B, int(align))
        H, W = A.shape[:2]
        A = A[max(0, dy):H + min(0, dy), max(0, dx):W + min(0, dx)]
        B = B[max(0, -dy):H + min(0, -dy), max(0, -dx):W + min(0, -dx)]
    f = max(1, int(round(min(A.shape[:2]) / 256.0))) if scale == 'auto' else max(1, int(scale))
    if f > 1:
        w, h = max(1, A.shape[1] // f), max(1, A.shape[0] // f)
        A, B = _resize(A, w, h), _resize(B, w, h)
    la, lb = _luma(A), _luma(B)
    smap = _ssim_map(la, lb)
    ga, gb = _grad_mag(la), _grad_mag(lb)
    gms = (2 * ga * gb + _GMS_C) / (ga * ga + gb * gb + _GMS_C)
    de = np.sqrt(((_lab(A) - _lab(B)) ** 2).sum(axis=-1))
    glob, parts = _sim_score(smap.mean(), gms.mean(), de.mean())
    n = max(1, int(tiles))
    H, W = smap.shape
    ys, xs = np.linspace(0, H, n + 1).astype(int), np.linspace(0, W, n + 1).astype(int)
    worst, wrect = glob, None
    for i in range(n):
        for j in range(n):
            if ys[i + 1] <= ys[i] or xs[j + 1] <= xs[j]:
                continue
            sl = (slice(ys[i], ys[i + 1]), slice(xs[j], xs[j + 1]))
            t, _ = _sim_score(smap[sl].mean(), gms[sl].mean(), de[sl].mean())
            if wrect is None or t < worst:
                worst, wrect = t, (xs[j], ys[i], xs[j + 1] - xs[j], ys[i + 1] - ys[i])
    score = (glob + worst) / 2.0
    if score < 1e-4:
        score = 0.0
    full = lambda x, y: (int(x * f) + ox + max(0, -dx), int(y * f) + oy + max(0, -dy))    # back to input pixels
    yy, xx = np.unravel_index(np.argmin(smap), smap.shape)
    stats = dict(score=round(score, 2), **{'global': round(glob, 2)}, worst_tile=round(worst, 2),
                 worst_rect=[*full(wrect[0], wrect[1]), int(wrect[2] * f), int(wrect[3] * f)],
                 **{k: round(v, 4) for k, v in parts.items()}, gmsd=round(float(gms.std()), 4),
                 de_mean=round(float(de.mean()), 3), de_p95=round(float(np.percentile(de, 95)), 3), shift=[dx, dy],
                 scale=f, worst=full(xx, yy), size=[int(B.shape[1]), int(B.shape[0])])
    if map_png:
        t = np.sqrt(np.clip((1 - smap) * 255 / 64.0, 0, 1))
        xs_ = np.linspace(0, 1, len(_HEAT))
        write_png(map_png, np.stack([np.interp(t, xs_, _HEAT[:, k]) for k in range(3)], axis=2))
        stats['map'] = str(map_png)
    lb_ = b if isinstance(b, (str, Path)) else None
    nm = name or (f'similarity {Path(lb_).stem}' if lb_ else 'similarity')
    txt = (f"{score:.1f}% (frame {glob:.1f}, worst tile {worst:.1f} at {stats['worst_rect']}; structure "
           f"{parts['structure']:.3f}, edges {parts['edges']:.3f}, color {parts['color']:.3f}, dE mean {stats['de_mean']:.2f}"
           + (f', shift {dx},{dy}' if align else '') + (f', scale 1/{f}' if f > 1 else '') + ')')
    if min_score is None:
        return _rec(f'{nm}: {txt}', kind='similarity', name=nm, **stats)
    return _result('similarity', nm, score >= min_score, f'{score:.1f}%', f'>= {min_score:g}%', txt, **stats)


# ---------------------------------------------------------------------------------------------- sheets
def _resize(arr, w, h):
    """Resize (H, W, C) to w x h: area average when shrinking, nearest when enlarging."""
    H, W = arr.shape[:2]
    if (W, H) == (w, h):
        return arr.astype(np.float64)

    def area(n_in, n_out):
        e = np.linspace(0, n_in, n_out + 1)
        lo, hi = e[:-1, None], e[1:, None]
        idx = np.arange(n_in)[None, :]
        ov = np.clip(np.minimum(hi, idx + 1) - np.maximum(lo, idx), 0, None)
        return ov / (hi - lo)

    out = arr.astype(np.float64)
    if w < W or h < H:
        if h != H:
            out = np.tensordot(area(H, h), out, axes=(1, 0))
        if w != W:
            out = np.tensordot(out, area(W, w), axes=(1, 1)).transpose(0, 2, 1)
        if out.shape[0] != h or out.shape[1] != w:
            out = _resize_nn(out, w, h)
        return out
    return _resize_nn(out, w, h)


def _resize_nn(arr, w, h):
    H, W = arr.shape[:2]
    yi = np.minimum(((np.arange(h) + 0.5) * H / h).astype(int), H - 1)
    xi = np.minimum(((np.arange(w) + 0.5) * W / w).astype(int), W - 1)
    return arr[yi][:, xi].astype(np.float64)


def resize_nearest(arr, width, height):
    """Return a float64 thumbnail using nearest-neighbour sampling at pixel centres."""
    return _resize_nn(arr, width, height)


def draw_bitmap_text(image, x, y, text, color, scale=2):
    """Draw a clipped 5x7 label in place using RGB code values and a top-left origin."""
    _draw_text(image, x, y, text, color, scale)


def _stem(p, i):
    return Path(p).stem if isinstance(p, (str, Path)) else str(i)


def _frame_label(p, i):
    s = _stem(p, i)
    m = re.search(r'(\d+)$', s)
    return s if m else s


_BG, _HDR, _L_COL, _R_COL, _MARK = (28, 28, 28), (16, 16, 16), (140, 200, 255), (255, 213, 138), (255, 0, 255)


def compare_sheet(pairs, out_png, labels=None, cols=1, tile_w=640, zoom=None, frames=None,
                  names=('ORIGINAL', 'RECREATION'), show_mae=True, gap=8, text_scale=2):
    """Side-by-side review sheet. `pairs=[(reference, recreation), ...]` (paths or arrays). In every pair the ORIGINAL /
    reference is on the LEFT and the RECREATION on the RIGHT. Each tile has a header with its name, the label
    (`labels[i]`, or `'F%04d' % frames[i]`, or the file name) and, on the right, the MAE between the two. `cols` = pairs
    per sheet row; `tile_w` = px width of each image (aspect kept; the recreation is resized to the original's tile).
    `zoom=(x, y, w, h)` (or one rect per pair) in source px adds a second row of nearest-neighbour enlarged crops and
    outlines the crop (magenta) on the tiles. Text is a built-in 5x7 bitmap font (A-Z 0-9 and . , : ; - _ / = + ( ) % # *).
    Returns Rec(path, size, tile_w, pairs=[{label, left, right, zoom_left, zoom_right, mae}]) with the tile rects
    [x, y, w, h] in sheet px."""
    pairs = list(pairs)
    if not pairs:
        raise ValueError('compare_sheet needs at least one pair')
    s = int(text_scale)
    hh = 7 * s + 6
    imgs = [(read(l), read(r)) for l, r in pairs]
    zooms = [None] * len(pairs) if zoom is None else (list(zoom) if isinstance(zoom[0], (list, tuple)) else [tuple(zoom)] * len(pairs))
    cells = []
    for i, ((lp, rp), (A, B)) in enumerate(zip(pairs, imgs)):
        th = max(1, int(round(tile_w * A.shape[0] / A.shape[1])))
        L, R = _resize(A, tile_w, th), _resize(B, tile_w, th)
        mae = float(np.abs(A - B).mean()) if A.shape == B.shape else None
        z = zooms[i]
        zl = zr = None
        if z is not None:
            zx, zy, zw, zh = (int(v) for v in z)
            f = max(1, tile_w // zw)
            sc = tile_w / A.shape[1]
            for im in (L, R):
                _rect_outline(im, (zx * sc, zy * sc, max(zw * sc, 3), max(zh * sc, 3)), _MARK, 2)
            Bz = B if B.shape == A.shape else _resize(B, A.shape[1], A.shape[0])

            def crop(src):
                c = np.kron(src[zy:zy + zh, zx:zx + zw], np.ones((f, f, 1)))
                out = np.zeros((zh * f, tile_w, 3)) + np.array(_BG)
                out[:, :min(tile_w, c.shape[1])] = c[:, :tile_w]
                return out
            zl, zr = crop(A), crop(Bz)
        lab = labels[i] if labels else (f'F{int(frames[i]):04d}' if frames else _frame_label(lp, i))
        cells.append((L, R, zl, zr, lab, mae))
    cw = 2 * tile_w + gap
    cell_h = [hh + c[0].shape[0] + (gap + hh + c[2].shape[0] if c[2] is not None else 0) for c in cells]
    n_rows = (len(cells) + cols - 1) // cols
    row_h = [max(cell_h[r * cols:(r + 1) * cols]) for r in range(n_rows)]
    W = cols * cw + (cols + 1) * gap
    Hs = sum(row_h) + (n_rows + 1) * gap
    sheet = np.zeros((Hs, W, 3)) + np.array(_BG)
    layout, y = [], gap
    for r in range(n_rows):
        for k, c in enumerate(cells[r * cols:(r + 1) * cols]):
            L, R, zl, zr, lab, mae = c
            x = gap + k * (cw + gap)
            ent = {'label': lab, 'mae': mae}
            for side, im, xx, nm, colr in (('left', L, x, names[0], _L_COL), ('right', R, x + tile_w + gap, names[1], _R_COL)):
                sheet[y:y + hh, xx:xx + tile_w] = _HDR
                head = f'{nm}  {lab}' + (f'  MAE {mae:.2f}' if side == 'right' and show_mae and mae is not None else '')
                se = s
                while se > 1 and _text_w(head, se) > tile_w - 8:
                    se -= 1
                _draw_text(sheet, xx + 4, y + 3 + (s - se) * 3, head, colr, se)
                sheet[y + hh:y + hh + im.shape[0], xx:xx + tile_w] = im
                ent[side] = [xx, y + hh, tile_w, im.shape[0]]
            if zl is not None:
                y2 = y + hh + L.shape[0] + gap
                for side, im, xx, nm, colr in (('zoom_left', zl, x, names[0], _L_COL), ('zoom_right', zr, x + tile_w + gap, names[1], _R_COL)):
                    sheet[y2:y2 + hh, xx:xx + tile_w] = _HDR
                    _draw_text(sheet, xx + 4, y2 + 3, f'{nm} ZOOM', colr, s)
                    sheet[y2 + hh:y2 + hh + im.shape[0], xx:xx + tile_w] = im
                    ent[side] = [xx, y2 + hh, tile_w, im.shape[0]]
            layout.append(ent)
        y += row_h[r] + gap
    write_png(out_png, sheet)
    return _rec(f'compare sheet {Path(out_png).name}: {len(pairs)} pair(s), original LEFT / recreation RIGHT, {W}x{Hs}',
                kind='compare_sheet', path=str(out_png), size=[W, Hs], tile_w=tile_w, pairs=layout)


def contact_sheet(pngs, out_png, cols=4, labels=None, tile_w=320, frames=None, gap=6, text_scale=2):
    """Grid of many frames for a quick look. Labels default to the file stems (or `frames` as F####)."""
    pngs = list(pngs)
    if not pngs:
        raise ValueError('contact_sheet needs at least one image')
    s = int(text_scale)
    hh = 7 * s + 6
    ims = [read(p) for p in pngs]
    th = max(1, int(round(tile_w * ims[0].shape[0] / ims[0].shape[1])))
    n_rows = (len(pngs) + cols - 1) // cols
    W, Hs = cols * tile_w + (cols + 1) * gap, n_rows * (th + hh) + (n_rows + 1) * gap
    sheet = np.zeros((Hs, W, 3)) + np.array(_BG)
    tiles = []
    for i, (p, im) in enumerate(zip(pngs, ims)):
        r, c = divmod(i, cols)
        x, y = gap + c * (tile_w + gap), gap + r * (th + hh + gap)
        lab = labels[i] if labels else (f'F{int(frames[i]):04d}' if frames else _frame_label(p, i))
        sheet[y:y + hh, x:x + tile_w] = _HDR
        _draw_text(sheet, x + 4, y + 3, lab, _L_COL, s)
        sheet[y + hh:y + hh + th, x:x + tile_w] = _resize(im, tile_w, th)
        tiles.append({'label': lab, 'rect': [x, y + hh, tile_w, th]})
    write_png(out_png, sheet)
    return _rec(f'contact sheet {Path(out_png).name}: {len(pngs)} frame(s), {cols} per row, {W}x{Hs}', kind='contact_sheet',
                path=str(out_png), size=[W, Hs], tile_w=tile_w, tiles=tiles)


# ---------------------------------------------------------------------------------------------- video
def find_ffmpeg():
    """Path of ffmpeg (env FFMPEG_EXE, PATH) or None."""
    e = os.environ.get('FFMPEG_EXE')
    if e and Path(e).is_file():
        return e
    return shutil.which('ffmpeg')


def video(pngs, out_mp4, fps=30, max_mb=2.0, crf=20, name=None):
    """Encode PNG frames (paths, same size) to an H.264 mp4 of at most `max_mb` MB, re-encoding smaller (bitrate, then
    scale 0.75, 0.5) until it fits. Result: ok when the file exists and fits; when ffmpeg is not found it is a
    SKIP (`skipped=True`, ok=True) with a message, never an error."""
    nm = name or f'video {Path(out_mp4).name}'
    exe = find_ffmpeg()
    if not exe:
        return _result('video', nm, True, None, None, 'ffmpeg not found (set FFMPEG_EXE or add it to PATH): no mp4 made', skipped=True)
    pngs = list(pngs)
    first = read(pngs[0])
    H, W = first.shape[:2]
    W2, H2 = W // 2 * 2, H // 2 * 2
    dur = max(len(pngs) / float(fps), 1e-3)
    vb = int(max_mb * 1024 * 1024 * 8 * 0.88 / dur)
    out = Path(out_mp4)
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = [exe, '-y', '-loglevel', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{W2}x{H2}', '-r', str(fps), '-i', '-',
           '-an', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-crf', str(crf), '-maxrate', str(vb), '-bufsize', str(2 * vb),
           '-movflags', '+faststart', str(out)]
    pr = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        for p in pngs:
            f = read(p)
            if f.shape[:2] != (H, W):
                raise ValueError(f'frame {p} is {f.shape[1]}x{f.shape[0]}, expected {W}x{H}')
            pr.stdin.write(np.clip(np.rint(f[:H2, :W2]), 0, 255).astype(np.uint8).tobytes())
        pr.stdin.close()
        err = pr.stderr.read().decode(errors='replace')
        pr.wait()
    except BrokenPipeError:
        err = pr.stderr.read().decode(errors='replace')
        pr.wait()
    if pr.returncode != 0 or not out.is_file():
        return _result('video', nm, False, None, None, f'ffmpeg failed: {err.strip()[:200]}')
    limit = max_mb * 1024 * 1024
    for scale, k in ((1.0, 0.8), (0.75, 0.7), (0.5, 0.6)):
        if out.stat().st_size <= limit:
            break
        tmp = Path(tempfile.mkdtemp()) / 'src.mp4'
        shutil.move(str(out), str(tmp))
        vb = int(vb * k)
        vf = f'scale=trunc(iw*{scale}/2)*2:trunc(ih*{scale}/2)*2'
        subprocess.run([exe, '-y', '-loglevel', 'error', '-i', str(tmp), '-vf', vf, '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-b:v', str(vb),
                        '-maxrate', str(vb), '-bufsize', str(2 * vb), '-movflags', '+faststart', str(out)], check=True)
        shutil.rmtree(tmp.parent, ignore_errors=True)
    mb = out.stat().st_size / 1024 / 1024
    return _result('video', nm, mb <= max_mb, f'{mb:.2f} MB', f'<= {max_mb:g} MB', f'{len(pngs)} frames at {fps} fps', path=str(out),
                   mb=mb, frames=len(pngs), fps=fps)


# ---------------------------------------------------------------------------------------------- motion
def _frame_no(p, i):
    m = re.search(r'(\d+)$', Path(p).stem) if isinstance(p, (str, Path)) else None
    return int(m.group(1)) if m else i


def track(pngs, target, tol=2, rect=None, coverage=False, bg=None, frames=None):
    """Per-frame position of the pixels matching `target` over a frame sequence: a list of Rec(frame, found, x0, y0, x1, y1,
    cx, cy (bbox centre), mx, my (centroid), count). `frames` = frame numbers (default: the trailing digits of each
    file name, else the index). `coverage=True` gives sub-pixel edges (see `bbox`). Pair with `curve_error`."""
    pngs = list(pngs)
    out = []
    for i, p in enumerate(pngs):
        fr = int(frames[i]) if frames is not None else _frame_no(p, i)
        b = bbox(p, target, tol, rect, coverage, bg)
        c = centroid(p, target, tol, rect, coverage, bg)
        d = dict(frame=fr, found=b['found'], x0=b['x0'], y0=b['y0'], x1=b['x1'], y1=b['y1'], cx=b['cx'], cy=b['cy'],
                 mx=c['cx'], my=c['cy'], count=b['count'])
        d['summary'] = (f'F{fr}: x {d["x0"]:g}..{d["x1"]:g} y {d["y0"]:g}..{d["y1"]:g}' if b['found'] else f'F{fr}: not found')
        out.append(Rec(_plain(d)))
    return out


_PRESETS = {'linear': 'linear', 'step': 'step', 'ease': (0.25, 0.1, 0.25, 1.0), 'ease-in': (0.42, 0.0, 1.0, 1.0),
            'ease-out': (0.0, 0.0, 0.58, 1.0), 'ease-in-out': (0.42, 0.0, 0.58, 1.0)}


class _Named:
    """A curve that `blender2dkits.curves.value` evaluates (preset names, native names, option forms): `spec` as given, `fn` = value."""
    __slots__ = ('spec', 'fn')

    def __init__(self, spec, fn):
        self.spec, self.fn = spec, fn

    def __repr__(self):
        return f'_Named({self.spec!r})'


def _curves_module():
    """`blender2dkits.curves` (pure Python), or None when check.py is used as a loose file outside the package."""
    try:
        from . import curves
    except ImportError:
        return None
    return curves


def _named_curve(spec, key):
    """Resolve a curve name or option form that the local CSS table does not know, through `blender2dkits.curves`.
    With `curves.value` (any preset, native name, alias, option form) it is evaluated there; without it the preset table
    `curves.PRESETS` (cubic-bezier points) is used with the local bezier maths. `key` = lower-cased name or None."""
    cv = _curves_module()
    if cv is not None and hasattr(cv, 'value'):
        try:
            cv.value(spec, 0.5)
        except ValueError as e:
            raise ValueError(f'unknown curve {spec!r} ({e})') from None
        return _Named(spec, cv.value)
    presets = getattr(cv, 'PRESETS', None) if cv is not None else None
    if presets and key is not None:
        key = {n.replace('-', ''): n for n in presets}.get(key, key)
        if key in presets:
            return _bezier_spec(presets[key])
        if key in getattr(cv, '_NATIVE', ()):
            raise ValueError(f'curve {spec!r} is a Blender native easing: it needs blender2dkits.curves.value (not in this version)')
    known = sorted(set(_PRESETS) | set(presets or ()))
    raise ValueError(f'unknown curve {spec!r}; use one of {known}, (x1, y1, x2, y2) or cubic-bezier(...)')


def _bezier_spec(c):
    t = tuple(float(v) for v in c)
    if len(t) != 4:
        raise ValueError('a cubic-bezier curve needs 4 numbers')
    return 'linear' if t == (0.0, 0.0, 1.0, 1.0) else t


def _parse_curve(c):
    """A curve (CSS name, any `blender2dkits.curves` preset or native name, (x1, y1, x2, y2), 'cubic-bezier(...)',
    ('elastic-out', {options})) -> 'linear' | 'step' | (x1, y1, x2, y2) | _Named. The CSS names and 4-numbers resolve
    exactly as before; anything else goes through `curves` (see `_named_curve`)."""
    if isinstance(c, str):
        k = c.strip().lower()
        if k in _PRESETS:
            return _PRESETS[k]
        m = re.fullmatch(r'cubic-bezier\(([^)]*)\)', k)
        if not m:
            return _named_curve(c, k)
        c = [float(v) for v in m.group(1).split(',')]
    elif isinstance(c, dict) or (isinstance(c, (list, tuple)) and len(c) == 2 and isinstance(c[1], dict)):
        return _named_curve(c, None)
    return _bezier_spec(c)


def _ease(c, t):
    """CSS timing function at progress t (same maths as anim.cubic_bezier_value; step = step-end); a `_Named` curve is
    evaluated by `curves.value`."""
    if isinstance(c, _Named):
        return float(c.fn(c.spec, min(1.0, max(0.0, t))))
    if c == 'linear':
        return t
    if c == 'step':
        return 1.0 if t >= 1 else 0.0
    if t <= 0:
        return 0.0
    if t >= 1:
        return 1.0
    x1, y1, x2, y2 = c

    def b(s, p, q):
        return 3 * (1 - s) ** 2 * s * p + 3 * (1 - s) * s * s * q + s ** 3
    lo, hi = 0.0, 1.0
    for _ in range(60):
        mid = (lo + hi) / 2
        if b(mid, x1, x2) < t:
            lo = mid
        else:
            hi = mid
    return b((lo + hi) / 2, y1, y2)


def curve(keys, easing='linear'):
    """The value curve `anim.ease(target, path, keys, curve)` makes, as a function `f(frame) -> value`: `keys=[(frame, value),
    ...]`, `easing` one curve or one per segment (a list). A curve is anything `curves` accepts: a CSS name, a preset such as
    'ease-out-expo' / 'cinema' / 'pop', `(x1, y1, x2, y2)`, 'cubic-bezier(...)', and (with `curves.value`, the newer
    blender2dkits) the Blender native names ('back-out', 'elastic-out', ...). Holds the first / last
    value outside the keys. Values may be numbers only (call it once per axis)."""
    ks = sorted((float(f), float(v)) for f, v in keys)
    n = len(ks) - 1
    if n < 1:
        raise ValueError('curve needs at least two keys')
    cs = [_parse_curve(c) for c in (easing if isinstance(easing, list) else [easing] * n)]
    if len(cs) != n:
        raise ValueError('one easing per segment expected')

    def f(frame):
        fr = float(frame)
        if fr <= ks[0][0]:
            return ks[0][1]
        for i in range(n):
            f0, v0 = ks[i]
            f1, v1 = ks[i + 1]
            if fr <= f1:
                return v0 + (v1 - v0) * _ease(cs[i], (fr - f0) / (f1 - f0))
        return ks[-1][1]
    return f


def curve_error(trk, key, expected, tol=0.5, name=None):
    """Compare a measured track (from `track`) with an expected curve. `key` = 'x0' | 'y0' | 'x1' | 'y1' | 'cx' | 'cy' |
    'mx' | 'my'; `expected` = `f(frame)` (e.g. from `curve`) or a list of values. Result: max |measured - expected| in px
    <= tol (a frame where the object was not found fails). Fields: max_err, worst_frame, frames, measured, expected, errors."""
    fr = [t['frame'] for t in trk]
    exp = [float(expected(f)) if callable(expected) else float(expected[i]) for i, f in enumerate(fr)]
    meas = [t[key] for t in trk]
    err = [float('inf') if m is None else abs(m - e) for m, e in zip(meas, exp)]
    mx = max(err)
    wi = int(np.argmax(err))
    nm = name or f'track {key}'
    return _result('curve', nm, mx <= tol, f'max err {mx:.3f} px (F{fr[wi]})', f'<= {tol:g} px', f'{len(fr)} frames',
                   max_err=mx, worst_frame=fr[wi], frames=fr, measured=meas, expected=exp, errors=err)


# ---------------------------------------------------------------------------------------------- sequence QA
DEFAULT_BANNED_FONTS = ('msyh', 'yahei', 'simhei', 'simsun', 'nsimsun', 'simkai', 'kaiti', 'simfang', 'fangsong',
                        'songti', 'deng', 'dengxian', 'stsong', 'stkaiti', 'stfangso',
                        'stzhongsong', 'stxihei', 'stxingkai', 'stxinwei', 'stliti', 'sthupo', 'stcaiyun',
                        'huawen', 'notoserif', 'noto serif', 'sourcehanserif', 'source han serif',
                        '微软雅黑', '等线', '华文', '黑体', '宋体', '楷体', '仿宋')


def _sample_mask(mask, shape):
    if isinstance(mask, np.ndarray) and mask.ndim == 2:
        selected = mask.astype(bool)
    else:
        selected = read(mask).any(axis=2)
    if selected.shape != shape or not selected.any():
        raise ValueError('mask must select pixels in the full-size image')
    return selected


def highlight_budget(img, *, max_y240_pct=0.5, max_y220_pct=None, max_peak245_pct=None, bg_mask=None,
                     core_roi=None, max_core_white_px=None, core_white_thresh=255, decoded_img=None, name=None):
    """Check percentages (0..100) independently over each full frame and its selected background."""
    limits = dict(y240_pct=max_y240_pct, y220_pct=max_y220_pct, peak245_pct=max_peak245_pct)
    if max_core_white_px is not None and core_roi is None:
        raise ValueError('core white budget requires core_roi')
    got, failures = {}, []
    source = read(img)
    for label, frame in [('source', source), ('decoded', decoded_img)]:
        if frame is None:
            continue
        rgb = source if label == 'source' else read(frame)
        if rgb.shape != source.shape or not rgb.size or not np.isfinite(rgb).all():
            raise ValueError('expected matching nonempty finite RGB frames')
        regions = {'full': rgb}
        if bg_mask is not None:
            regions['background'] = rgb[_sample_mask(bg_mask, rgb.shape[:2])]
        got[label] = {}
        for area, pixels in regions.items():
            # Integer weights preserve the strict boundary for neutral code values.
            y = pixels @ [2126, 7152, 722]
            metrics = dict(y240_pct=100 * np.mean(y > 2400000), y220_pct=100 * np.mean(y > 2200000),
                           peak245_pct=100 * np.mean(pixels.max(axis=-1) >= 245))
            got[label][area] = metrics
            failures.extend(f'{label}.{area}.{key}' for key, cap in limits.items()
                            if cap is not None and not metrics[key] <= cap)
        if core_roi is not None:
            count = np.count_nonzero(_crop(rgb, core_roi)[0].min(axis=2) >= core_white_thresh)
            got[label]['core_white_px'] = count
            if max_core_white_px is not None and count > max_core_white_px:
                failures.append(f'{label}.core_white_px')
    return _result('highlight_budget', name or 'highlight budget', not failures, got,
                   dict(limits, core_white_px=max_core_white_px), ', '.join(failures))


def threshold(name, value, *, min_value=None, max_value=None, unit=''):
    """Explicit numeric gate: assert `value` is finite and within `[min_value, max_value]` (either bound optional)."""
    if min_value is None and max_value is None:
        raise ValueError('threshold requires min_value and/or max_value')
    v = float(value)
    ok = bool(np.isfinite(v))
    if ok and min_value is not None:
        ok = v >= float(min_value)
    if ok and max_value is not None:
        ok = v <= float(max_value)
    sfx = f' {unit}' if unit else ''
    parts = []
    if min_value is not None:
        parts.append(f'>= {_fmt(min_value)}{sfx}')
    if max_value is not None:
        parts.append(f'<= {_fmt(max_value)}{sfx}')
    want = ' and '.join(parts)
    got_str = f'{_fmt(v)}{sfx}' if np.isfinite(v) else str(v)
    return _result('threshold', str(name), ok, got_str, want, value=v if np.isfinite(v) else None,
                   min_value=min_value, max_value=max_value, unit=unit)


def velocity_continuity(positions, *, v_cruise, join_index=None, min_cruise_ratio=0.90, max_reaccel_tol=0.05,
                        name=None):
    """Check signed speed floor and reacceleration in px/frame². join_index is the first cruise position.

    ``positions`` must be measured from the real result (a rendered track, `readback`), never a hand-written formula:
    to check keyed layers in a scene use `keyframe_check.audit_scene` (also run by `core.render` before rendering)."""
    p = np.asarray(positions, float)
    if p.ndim != 1 or len(p) < 2 or not np.isfinite(p).all() or not np.isfinite(v_cruise):
        raise ValueError('expected finite positions and cruise speed')
    if join_index is not None and not 0 <= join_index < len(p):
        raise ValueError('join_index outside positions')
    v = np.diff(p)
    a = np.diff(v)
    sign = np.sign(v_cruise)
    ok = True
    if sign:
        ok = (np.all(v * sign > 0) and np.all(v * sign >= min_cruise_ratio * abs(v_cruise))
              and np.all(a * sign <= max_reaccel_tol))
        if join_index is not None:
            ok = ok and np.all(np.abs(v[join_index:] - v_cruise) <= max_reaccel_tol)
    return _result('velocity_continuity', name or 'velocity continuity', ok, dict(velocity=v, acceleration=a),
                   dict(cruise=v_cruise, floor_ratio=min_cruise_ratio, tolerance=max_reaccel_tol))


def _frame_delta(a, b):
    if a.shape != b.shape:
        raise ValueError('frame size mismatch')
    return np.abs(a - b)


def transition_step_limit(frames, *, roi=None, mask=None, max_step_mad=20.0, name=None):
    """Mean absolute RGB difference per adjacent pair over the intersection of ROI and mask."""
    previous, steps, selection = None, [], None
    for frame in frames:
        rgb = read(frame)
        if previous is None and mask is not None:
            selection = _crop(_sample_mask(mask, rgb.shape[:2]), roi)[0]
            if not selection.any():
                raise ValueError('empty mask inside roi')
        if previous is not None and rgb.shape != shape:
            raise ValueError('frame size mismatch')
        shape = rgb.shape
        sample = _crop(rgb, roi)[0]
        if selection is not None:
            sample = sample[selection]
        if previous is not None:
            steps.append(_frame_delta(previous, sample).mean())
        previous = sample
    if not steps:
        raise ValueError('need at least two frames')
    return _result('transition_step_limit', name or 'transition step', np.all(np.array(steps) <= max_step_mad),
                   steps, max_step_mad)


def steady_layer_flicker(frames, *, mask, max_median_drift=1.5, ref_index=0, name=None):
    """Median of per-pixel mean absolute RGB errors relative to the selected reference."""
    ref = read(frames[ref_index])
    selection = _sample_mask(mask, ref.shape[:2])
    drifts = []
    for frame in frames:
        delta = _frame_delta(read(frame), ref)[selection]
        drifts.append(np.median(delta.mean(axis=1)))
    return _result('steady_layer_flicker', name or 'steady layer flicker',
                   np.all(np.array(drifts) <= max_median_drift), drifts, max_median_drift)


def parallax_direction_and_bounds(layer_deltas, *, expected_sign, layer_bboxes=None, canvas_size=None,
                                  tol=1e-6, name=None):
    """Per-layer horizontal step(s) in px. Test the initial and cumulative translated bounds."""
    if expected_sign not in (-1, 1) or (layer_bboxes is None) != (canvas_size is None):
        raise ValueError('expected sign ±1 and paired bboxes/canvas')
    if isinstance(layer_deltas, dict):
        layers = layer_deltas
    elif layer_bboxes is None:
        layers = {'layer': layer_deltas}
    elif len(layer_bboxes) == 1:
        layers = {next(iter(layer_bboxes)): layer_deltas}
    else:
        # An unnamed sequence follows the order of the supplied boxes, one travel per layer.
        if np.isscalar(layer_deltas) or len(layer_deltas) != len(layer_bboxes):
            raise ValueError('supply one travel per layer bbox')
        layers = dict(zip(layer_bboxes, layer_deltas))
    if not layers or (layer_bboxes is not None and layers.keys() != layer_bboxes.keys()):
        raise ValueError('supply matching layer names')
    got, bad = {}, []
    for layer, steps in layers.items():
        d = np.atleast_1d(np.asarray(steps, float))
        if d.ndim != 1 or not d.size or not np.isfinite(d).all():
            raise ValueError('expected finite horizontal steps')
        travel = np.r_[0, np.cumsum(d)]
        ok = np.all(d * expected_sign >= -tol)
        got[layer] = dict(min_travel=travel.min(), max_travel=travel.max())
        if layer_bboxes is not None:
            x0, y0, x1, y1 = layer_bboxes[layer]
            w, h = canvas_size
            ok = ok and (x0 < x1 and -tol <= y0 < y1 <= h + tol and
                         x0 + travel.min() >= -tol and x1 + travel.max() <= w + tol)
        if not ok:
            bad.append(str(layer))
    return _result('parallax_direction_and_bounds', name or 'parallax direction and bounds', not bad, got,
                   dict(sign=expected_sign, canvas=canvas_size), ', '.join(bad))


def check_font_compliance(font_paths, *, banned_families=DEFAULT_BANNED_FONTS, name=None):
    """Case-insensitive keyword search over each complete font path."""
    if isinstance(font_paths, (str, os.PathLike)):
        font_paths = [font_paths]
    keywords = tuple(k.casefold() for k in banned_families)
    hits = [str(p) for p in font_paths if any(k in str(p).casefold() for k in keywords)]
    return _result('check_font_compliance', name or 'font compliance', not hits, hits, [])


def compare_track_sync(top_frames, bottom_frames, *, live_sync_indices, wait_indices, post_cut_ref,
                       max_sync_mae=6.0, min_wait_mae_vs_post=15.0, name=None):
    """Compare aligned track crops. post_cut_ref is an image or a zero-based upper-track index."""
    if len(top_frames) != len(bottom_frames):
        raise ValueError('track lengths differ')
    ref = read(top_frames[post_cut_ref] if isinstance(post_cut_ref, (int, np.integer)) else post_cut_ref)
    sync = [_frame_delta(read(top_frames[i]), read(bottom_frames[i])).mean() for i in live_sync_indices]
    wait = [_frame_delta(read(top_frames[i]), ref).mean() for i in wait_indices]
    if not sync or not wait:
        raise ValueError('need samples from both live and wait segments')
    ok = np.all(np.array(sync) <= max_sync_mae) and np.all(np.array(wait) >= min_wait_mae_vs_post)
    return _result('compare_track_sync', name or 'compare track sync', ok, dict(live_mae=sync, wait_mae=wait),
                   dict(max_sync_mae=max_sync_mae, min_wait_mae_vs_post=min_wait_mae_vs_post))


# ---------------------------------------------------------------------------------------------- report
def _method(fn):
    def m(self, *a, **k):
        return self.add(fn(*a, **k))
    m.__name__, m.__doc__ = fn.__name__, f'Run `check.{fn.__name__}` and record its result.\n\n' + (fn.__doc__ or '')
    return m


for _f in (pixel, pixels_at, region, close, bbox, centroid, edge, diff, similarity, compare_sheet, contact_sheet, video,
           curve_error, highlight_budget, velocity_continuity, motion_kinks, threshold, transition_step_limit,
           steady_layer_flicker, parallax_direction_and_bounds, check_font_compliance, compare_track_sync):
    setattr(Report, _f.__name__, _method(_f))
