# SPDX-License-Identifier: GPL-3.0-or-later
"""blender2dkits.layout - locked modular grids, technical frames, brackets, rulers, barcodes and callouts.

    from blender2dkits import core, layout

    INK, GRID = "#e9e4d8", "#6b7280"                         # YOUR palette: a light ink for a dark picture (see DEFAULT_INK below)
    g = layout.Grid((80, 60, 1760, 960), cols=5, rows=4, gutter=(16, 16))
    layout.grid_layer("grid", g.rect, cols=5, rows=4, style="lines", color=GRID, z=1, opacity=0.5)
    layout.frame_layer("card_frame", g.cell(0, 0, colspan=2), stroke=INK, line_width=1.5, z=2)
    layout.bracket_layer("focus", g.cell(2, 1), color=INK, arm_len=20.0, z=3)
    layout.ruler_layer("scale", g.point(0, 4), g.point(5, 4), color=INK, major_step=160.0, minor_div=4, z=3)
    layout.barcode_layer("code", (80, 1030, 320, 22), color=INK, count=48, seed=7, z=3)
    c = layout.callout_layer("tag", g.point(2, 1, "center"), (1280, 340), (1440, 340), color=INK, z=4)
    layout.key_reveal(c, 0.0, 1); layout.key_reveal(c, 1.0, 15, curve="ease-out")

DEFAULT_INK / DEFAULT_GRID: when `color` is not given, every piece takes `DEFAULT_INK` ('#1F242F', a dark blue-black) and the grid
`DEFAULT_GRID` ('#999999'). Those are the INK COLOURS OF THE REION REFERENCE FILM (a light paper): on a dark or saturated picture they are
nearly invisible or clash. Always pass `color=` (and `stroke=` for frame_layer) from the picture's own palette. Each piece is a plain layer
(or group): it can sit on any layer / group's collection, take `effects=`, `blend=` and `opacity` like any other layer.

Classes / functions: `Grid`, `grid_layer`, `frame_layer`, `bracket_layer`, `ruler_layer`, `barcode_layer`,
`callout_layer`, `key_reveal`. Details: ``docs/reference/composition/layout.md``.
"""
from __future__ import annotations

import json
import math
import random

import bpy

from . import core, mask, shape

__all__ = ['Grid', 'grid_layer', 'frame_layer', 'bracket_layer', 'ruler_layer', 'barcode_layer', 'callout_layer',
           'key_reveal', 'DEFAULT_INK', 'DEFAULT_GRID']

SOURCE_PROP = 'k2d_source'
REVEAL_PROP = 'k2d_layout_reveal'
_GRID_STYLES = {'lines': 0, 'crosshairs': 1, 'dots': 2}
_ANCHORS = {
    'top-left': (0.0, 0.0), 'top-center': (0.5, 0.0), 'top-right': (1.0, 0.0),
    'center-left': (0.0, 0.5), 'center': (0.5, 0.5), 'center-right': (1.0, 0.5),
    'bottom-left': (0.0, 1.0), 'bottom-center': (0.5, 1.0), 'bottom-right': (1.0, 1.0),
}
_GROUP_VERSION = 2

DEFAULT_INK = '#1F242F'
"""Colour the decorative pieces take when `color` is None: the REION reference film's ink (dark blue-black on light paper). Pass your own
colour for any other picture; assign a new value here to change the default for the whole script."""
DEFAULT_GRID = '#999999'
"""Colour of `grid_layer` when `color` is None: the REION reference film's grid grey."""
REVEAL_FROM = ('left', 'right', 'top', 'bottom')
FRAME_STARTS = ('top-left', 'top-right', 'bottom-right', 'bottom-left')


# ---------------------------------------------------------------- helpers

def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _norm_rect(rect, what='rect'):
    try:
        x, y, w, h = (float(v) for v in rect)
    except (TypeError, ValueError):
        raise ValueError(f'{what} must be (x, y, w, h) (got {rect!r})') from None
    if not (math.isfinite(x) and math.isfinite(y) and w > 0 and h > 0):
        raise ValueError(f'{what} must have finite origin and positive size (got {rect!r})')
    return (x, y, w, h)


def _norm_point(pt, what='point'):
    try:
        x, y = (float(v) for v in pt)
    except (TypeError, ValueError):
        raise ValueError(f'{what} must be (x, y) (got {pt!r})') from None
    if not (math.isfinite(x) and math.isfinite(y)):
        raise ValueError(f'{what} must be finite (got {pt!r})')
    return (x, y)


def _norm_pair(v, what, default=None):
    if v is None:
        return default
    if _num(v):
        f = float(v)
        return (f, f)
    try:
        a, b = (float(x) for x in v)
    except (TypeError, ValueError):
        raise ValueError(f'{what} must be a number or (a, b) pair (got {v!r})') from None
    return (a, b)


def _norm_margin(m):
    if _num(m):
        f = float(m)
        return (f, f, f, f)
    try:
        vals = tuple(float(x) for x in m)
    except (TypeError, ValueError):
        raise ValueError(f'margin must be a number, (mx, my), or (left, top, right, bottom) (got {m!r})') from None
    if len(vals) == 2:
        return (vals[0], vals[1], vals[0], vals[1])
    if len(vals) == 4:
        return vals
    raise ValueError(f'margin must have 1, 2 or 4 numbers (got {m!r})')


def _parent_collection(parent):
    if isinstance(parent, bpy.types.Collection):
        return parent
    if parent is not None:
        cols = core._obj(parent).users_collection
        if cols:
            return cols[0]
    return None


def _attach_parent(layer, parent):
    if parent is None or isinstance(parent, bpy.types.Collection):
        return layer
    o = core._obj(layer)
    pobj = core._obj(parent)
    if core._is_group(pobj):
        from . import comp
        comp._attach(o, pobj)
    else:
        from . import anim
        anim.parent(o, pobj)
    return layer


def _set_source(layer, builder, **info):
    o = core._obj(layer)
    o[SOURCE_PROP] = json.dumps({'module': 'layout', 'builder': builder, **info}, sort_keys=True)


def _sock(it, name, io, kind, default=None, lo=None, hi=None):
    s = it.new_socket(name=name, in_out=io, socket_type=kind)
    if default is not None:
        s.default_value = default
    if lo is not None:
        s.min_value = lo
    if hi is not None:
        s.max_value = hi
    return s


def _lerp(g, a, b, t):
    return g.op('ADD', a, g.op('MULTIPLY', g.op('SUBTRACT', b, a), t))


def _clamp(g, x, lo, hi):
    return g.op('MINIMUM', g.op('MAXIMUM', x, lo), hi)


# ---------------------------------------------------------------- Grid

class Grid:
    """Locked rectangular modular grid in frame px (top-left origin, y down)."""

    def __init__(self, rect, cols=4, rows=4, gutter=(0.0, 0.0), margin=0.0):
        x, y, w, h = _norm_rect(rect)
        if not isinstance(cols, int) or isinstance(cols, bool) or cols < 1:
            raise ValueError(f'cols must be an int >= 1 (got {cols!r})')
        if not isinstance(rows, int) or isinstance(rows, bool) or rows < 1:
            raise ValueError(f'rows must be an int >= 1 (got {rows!r})')
        gx, gy = _norm_pair(gutter, 'gutter')
        if gx < 0 or gy < 0:
            raise ValueError(f'gutter must be >= 0 (got {gutter!r})')
        ml, mt, mr, mb = _norm_margin(margin)
        iw, ih = w - ml - mr, h - mt - mb
        if iw <= 0 or ih <= 0:
            raise ValueError(f'inner grid size after margin is non-positive ({iw}, {ih})')
        cw = (iw - gx * (cols - 1)) / cols
        ch = (ih - gy * (rows - 1)) / rows
        if cw <= 0 or ch <= 0:
            raise ValueError(f'grid cell size is non-positive ({cw}, {ch}); reduce gutter or cols/rows')
        self.rect = (x, y, w, h)
        self.inner = (x + ml, y + mt, iw, ih)
        self.cols, self.rows = cols, rows
        self.gutter = (gx, gy)
        self.margin = (ml, mt, mr, mb)
        self.cell_w, self.cell_h = cw, ch

    def col_x(self, col):
        """Left x coordinate of column `col` (0 .. cols; col == cols returns the inner right edge)."""
        if col < 0 or col > self.cols:
            raise IndexError(f'col {col!r} out of range 0..{self.cols}')
        if col == self.cols:
            return self.inner[0] + self.inner[2]
        return self.inner[0] + col * (self.cell_w + self.gutter[0])

    def row_y(self, row):
        """Top y coordinate of row `row` (0 .. rows; row == rows returns the inner bottom edge)."""
        if row < 0 or row > self.rows:
            raise IndexError(f'row {row!r} out of range 0..{self.rows}')
        if row == self.rows:
            return self.inner[1] + self.inner[3]
        return self.inner[1] + row * (self.cell_h + self.gutter[1])

    def cell(self, col, row, colspan=1, rowspan=1):
        """Return (x, y, w, h) frame px for cell(s) starting at (col, row) spanning (colspan, rowspan)."""
        if colspan <= 0 or rowspan <= 0:
            raise ValueError(f'colspan and rowspan must be > 0 (got {colspan}, {rowspan})')
        if col < 0 or col + colspan > self.cols:
            raise IndexError(f'col range [{col}, {col + colspan}) out of range 0..{self.cols}')
        if row < 0 or row + rowspan > self.rows:
            raise IndexError(f'row range [{row}, {row + rowspan}) out of range 0..{self.rows}')
        cx = self.col_x(col)
        cy = self.row_y(row)
        w = colspan * self.cell_w + max(0.0, colspan - 1.0) * self.gutter[0]
        h = rowspan * self.cell_h + max(0.0, rowspan - 1.0) * self.gutter[1]
        return (cx, cy, w, h)

    def point(self, col, row, anchor='top-left'):
        """Return (x, y) anchor coordinate on cell (col, row), or grid intersection when anchor=='top-left'."""
        if anchor not in _ANCHORS:
            raise ValueError(f'anchor must be one of {tuple(_ANCHORS)} (got {anchor!r})')
        if anchor == 'top-left' and col <= self.cols and row <= self.rows and col >= 0 and row >= 0:
            return (self.col_x(col), self.row_y(row))
        x, y, w, h = self.cell(col, row)
        fx, fy = _ANCHORS[anchor]
        return (x + fx * w, y + fy * h)

    def subgrid(self, col, row, colspan=1, rowspan=1, *, cols=2, rows=2, gutter=(0.0, 0.0), margin=0.0):
        """Return a nested `Grid` bounded by `self.cell(col, row, colspan, rowspan)`."""
        return Grid(self.cell(col, row, colspan, rowspan), cols=cols, rows=rows, gutter=gutter, margin=margin)


# ---------------------------------------------------------------- shader node groups

def _new_shader_group(name, inputs, outputs):
    old = bpy.data.node_groups.get(name)
    if old is not None:
        if old.get('k2d_version') == _GROUP_VERSION:
            return old, None, None, None
        old.name = name + '.old'                   # layers of an older .blend keep using it
    t = bpy.data.node_groups.new(name, 'ShaderNodeTree')
    t['k2d_version'] = _GROUP_VERSION
    for nm, default, lo, hi in inputs:
        _sock(t.interface, nm, 'INPUT', 'NodeSocketFloat', default, lo, hi)
    _sock(t.interface, 'Rest X', 'INPUT', 'NodeSocketFloat', 0.0, -1e6, 1e6)
    _sock(t.interface, 'Rest Y', 'INPUT', 'NodeSocketFloat', 0.0, -1e6, 1e6)
    for nm, kind in outputs:
        _sock(t.interface, nm, 'OUTPUT', kind)
    gi = t.nodes.new('NodeGroupInput')
    go = t.nodes.new('NodeGroupOutput')
    return t, core.Graph(t), gi.outputs, go


def _ensure_grid_group():
    name = 'blender2dkits.layout_grid'
    t, g, i, go = _new_shader_group(
        name,
        [('W', 100.0, 1e-4, 1e6), ('H', 100.0, 1e-4, 1e6),
         ('Cols', 4.0, 1.0, 1024.0), ('Rows', 4.0, 1.0, 1024.0),
         ('Style', 0.0, 0.0, 2.0), ('Line Width', 1.5, 0.0, 256.0),
         ('Cross Size', 10.0, 0.0, 1024.0), ('Dot Radius', 2.0, 0.0, 512.0),
         ('Border', 0.0, 0.0, 1.0), ('Fade L', 1.0, 0.0, 1.0), ('Fade R', 1.0, 0.0, 1.0),
         ('Fade T', 1.0, 0.0, 1.0), ('Fade B', 1.0, 0.0, 1.0),
         ('Reveal', 1.0, 0.0, 1.0), ('Pad', 2.0, 0.0, 512.0), ('Reveal Dir', 0.0, 0.0, 3.0)],
        [('Alpha', 'NodeSocketFloat')],
    )
    if g is None:
        return t
    px, py = core._local_px(g, i['Rest X'], i['Rest Y'])
    W, H = i['W'], i['H']
    u = g.op('ADD', g.op('SUBTRACT', px, i['Rest X']), g.op('MULTIPLY', W, 0.5))
    v = g.op('ADD', g.op('SUBTRACT', py, i['Rest Y']), g.op('MULTIPLY', H, 0.5))
    half = g.op('MULTIPLY', i['Line Width'], 0.5)
    cw = g.op('DIVIDE', W, g.op('MAXIMUM', i['Cols'], 1.0))
    ch = g.op('DIVIDE', H, g.op('MAXIMUM', i['Rows'], 1.0))
    border = g.clamp01(i['Border'])
    in_rect = g.op('MULTIPLY', core._overlap(g, u, 0.0, W), core._overlap(g, v, 0.0, H))

    # style 0: lines
    k_lo_x = g.op('SUBTRACT', 1.0, border)
    k_hi_x = g.op('MAXIMUM', g.op('SUBTRACT', i['Cols'], k_lo_x), k_lo_x)
    kx = _clamp(g, g.op('ROUND', g.op('DIVIDE', u, cw)), k_lo_x, k_hi_x)
    lx = g.op('MULTIPLY', kx, cw)
    has_v = g.op('GREATER_THAN', g.op('ADD', g.op('SUBTRACT', i['Cols'], 1.0), g.op('MULTIPLY', 2.0, border)), 0.5)
    vx = g.op('MULTIPLY', core._overlap(g, u, g.op('SUBTRACT', lx, half), g.op('ADD', lx, half)), has_v)

    k_hi_y = g.op('MAXIMUM', g.op('SUBTRACT', i['Rows'], k_lo_x), k_lo_x)
    ky = _clamp(g, g.op('ROUND', g.op('DIVIDE', v, ch)), k_lo_x, k_hi_y)
    ly = g.op('MULTIPLY', ky, ch)
    has_h = g.op('GREATER_THAN', g.op('ADD', g.op('SUBTRACT', i['Rows'], 1.0), g.op('MULTIPLY', 2.0, border)), 0.5)
    hy = g.op('MULTIPLY', core._overlap(g, v, g.op('SUBTRACT', ly, half), g.op('ADD', ly, half)), has_h)

    ext = g.op('MULTIPLY', half, border)
    clip_x = core._overlap(g, u, g.op('MULTIPLY', ext, -1.0), g.op('ADD', W, ext))
    clip_y = core._overlap(g, v, g.op('MULTIPLY', ext, -1.0), g.op('ADD', H, ext))
    lines_cov = g.op('MAXIMUM', g.op('MULTIPLY', vx, clip_y), g.op('MULTIPLY', hy, clip_x))

    # styles 1 & 2: cols x rows lattice at cell centres
    lc = _clamp(g, g.op('ROUND', g.op('SUBTRACT', g.op('DIVIDE', u, cw), 0.5)), 0.0,
                g.op('MAXIMUM', g.op('SUBTRACT', i['Cols'], 1.0), 0.0))
    lr = _clamp(g, g.op('ROUND', g.op('SUBTRACT', g.op('DIVIDE', v, ch), 0.5)), 0.0,
                g.op('MAXIMUM', g.op('SUBTRACT', i['Rows'], 1.0), 0.0))
    cx = g.op('MULTIPLY', g.op('ADD', lc, 0.5), cw)
    cy = g.op('MULTIPLY', g.op('ADD', lr, 0.5), ch)

    arm = g.op('MULTIPLY', i['Cross Size'], 0.5)
    ch_x = g.op('MULTIPLY', core._overlap(g, u, g.op('SUBTRACT', cx, arm), g.op('ADD', cx, arm)),
                core._overlap(g, v, g.op('SUBTRACT', cy, half), g.op('ADD', cy, half)))
    ch_y = g.op('MULTIPLY', core._overlap(g, v, g.op('SUBTRACT', cy, arm), g.op('ADD', cy, arm)),
                core._overlap(g, u, g.op('SUBTRACT', cx, half), g.op('ADD', cx, half)))
    cross_cov = g.op('MULTIPLY', g.op('MAXIMUM', ch_x, ch_y), in_rect)

    dd = g.op('SQRT', g.op('ADD', g.sqr(g.op('SUBTRACT', u, cx)), g.sqr(g.op('SUBTRACT', v, cy))))
    dot_cov = g.op('MULTIPLY', g.clamp01(g.op('SUBTRACT', g.op('ADD', i['Dot Radius'], 0.5), dd)), in_rect)

    b_tb = g.op('MULTIPLY',
                g.op('MAXIMUM', core._overlap(g, v, g.op('MULTIPLY', half, -1.0), half),
                     core._overlap(g, v, g.op('SUBTRACT', H, half), g.op('ADD', H, half))),
                core._overlap(g, u, g.op('MULTIPLY', half, -1.0), g.op('ADD', W, half)))
    b_lr = g.op('MULTIPLY',
                g.op('MAXIMUM', core._overlap(g, u, g.op('MULTIPLY', half, -1.0), half),
                     core._overlap(g, u, g.op('SUBTRACT', W, half), g.op('ADD', W, half))),
                core._overlap(g, v, g.op('MULTIPLY', half, -1.0), g.op('ADD', H, half)))
    border_cov = g.op('MULTIPLY', g.op('MAXIMUM', b_tb, b_lr), border)

    cross_full = g.op('MAXIMUM', cross_cov, border_cov)
    dot_full = g.op('MAXIMUM', dot_cov, border_cov)
    is_dot = g.op('GREATER_THAN', i['Style'], 1.5)
    is_cross = g.op('MULTIPLY', g.op('GREATER_THAN', i['Style'], 0.5), g.op('SUBTRACT', 1.0, is_dot))
    pat = _lerp(g, _lerp(g, lines_cov, cross_full, is_cross), dot_full, is_dot)

    tx = g.clamp01(g.op('DIVIDE', u, g.op('MAXIMUM', W, 1e-6)))
    ty = g.clamp01(g.op('DIVIDE', v, g.op('MAXIMUM', H, 1e-6)))
    fx_m = _lerp(g, i['Fade L'], i['Fade R'], tx)
    fy_m = _lerp(g, i['Fade T'], i['Fade B'], ty)

    rev = g.clamp01(i['Reveal'])
    # Reveal Dir 0 left -> right, 1 right -> left, 2 top -> bottom, 3 bottom -> top: the sweep coordinate s and its span L
    d_right = g.op('COMPARE', i['Reveal Dir'], 1.0)
    d_top = g.op('COMPARE', i['Reveal Dir'], 2.0)
    d_bot = g.op('COMPARE', i['Reveal Dir'], 3.0)
    sweep = _lerp(g, _lerp(g, _lerp(g, u, g.op('SUBTRACT', W, u), d_right), v, d_top), g.op('SUBTRACT', H, v), d_bot)
    span = _lerp(g, W, H, g.op('ADD', d_top, d_bot))
    pad_lo = g.op('SUBTRACT', g.op('MULTIPLY', i['Pad'], -1.0), 1.0)
    pad_hi = g.op('ADD', g.op('ADD', span, i['Pad']), 1.0)
    rev_edge = _lerp(g, pad_lo, pad_hi, rev)
    rev_cov = g.op('MULTIPLY', core._overlap(g, sweep, g.op('SUBTRACT', pad_lo, 1.0), rev_edge), g.op('GREATER_THAN', rev, 1e-6))

    alpha = g.clamp01(g.op('MULTIPLY', pat, g.op('MULTIPLY', g.op('MULTIPLY', fx_m, fy_m), rev_cov)))
    t.links.new(alpha, go.inputs['Alpha'])
    g.arrange()
    return t


def _ensure_frame_group():
    name = 'blender2dkits.layout_frame'
    t, g, i, go = _new_shader_group(
        name,
        [('W', 100.0, 1e-4, 1e6), ('H', 100.0, 1e-4, 1e6),
         ('Corner Radius', 0.0, 0.0, 1e5), ('Line Width', 1.5, 0.0, 512.0), ('Reveal', 1.0, 0.0, 1.0),
         ('Fill R', 0.0, 0.0, 100.0), ('Fill G', 0.0, 0.0, 100.0), ('Fill B', 0.0, 0.0, 100.0), ('Fill A', 0.0, 0.0, 1.0),
         ('Stroke R', 0.0, 0.0, 100.0), ('Stroke G', 0.0, 0.0, 100.0), ('Stroke B', 0.0, 0.0, 100.0), ('Stroke A', 1.0, 0.0, 1.0),
         ('Trim Origin', 0.0, 0.0, 1e7), ('Trim Dir', 1.0, -1.0, 1.0)],
        [('Color', 'NodeSocketColor'), ('Alpha', 'NodeSocketFloat')],
    )
    if g is None:
        return t
    px, py = core._local_px(g, i['Rest X'], i['Rest Y'])
    W, H = i['W'], i['H']
    cx = g.op('SUBTRACT', px, i['Rest X'])
    cy = g.op('SUBTRACT', py, i['Rest Y'])
    r = _clamp(g, i['Corner Radius'], 0.0, g.op('MULTIPLY', g.op('MINIMUM', W, H), 0.5))
    hx = g.op('MAXIMUM', g.op('SUBTRACT', g.op('MULTIPLY', W, 0.5), r), 0.0)
    hy = g.op('MAXIMUM', g.op('SUBTRACT', g.op('MULTIPLY', H, 0.5), r), 0.0)
    ax, ay = g.op('ABSOLUTE', cx), g.op('ABSOLUTE', cy)
    dx, dy = g.op('SUBTRACT', ax, hx), g.op('SUBTRACT', ay, hy)
    out_d = g.op('SQRT', g.op('ADD', g.sqr(g.op('MAXIMUM', dx, 0.0)), g.sqr(g.op('MAXIMUM', dy, 0.0))))
    in_d = g.op('MINIMUM', g.op('MAXIMUM', dx, dy), 0.0)
    d = g.op('SUBTRACT', g.op('ADD', out_d, in_d), r)

    fill_cov = g.op('MULTIPLY', g.clamp01(g.op('SUBTRACT', 0.5, d)), g.clamp01(i['Fill A']))
    half = g.op('MULTIPLY', i['Line Width'], 0.5)
    stroke_full = g.op('MULTIPLY', core._overlap(g, d, g.op('MULTIPLY', half, -1.0), half), g.clamp01(i['Stroke A']))

    # Clockwise arc-length coordinate s in [0, P] starting at top-left straight start (-hx, -H/2)
    sw = g.op('MULTIPLY', hx, 2.0)
    sh = g.op('MULTIPLY', hy, 2.0)
    arc = g.op('MULTIPLY', 0.5 * math.pi, r)
    perim = g.op('ADD', g.op('MULTIPLY', 2.0, g.op('ADD', sw, sh)), g.op('MULTIPLY', 4.0, arc))

    # Corner masks and arc lengths
    gt_hx = g.op('GREATER_THAN', cx, hx)
    lt_nhx = g.op('LESS_THAN', cx, g.op('MULTIPLY', hx, -1.0))
    gt_hy = g.op('GREATER_THAN', cy, hy)
    lt_nhy = g.op('LESS_THAN', cy, g.op('MULTIPLY', hy, -1.0))
    in_tr = g.op('MULTIPLY', gt_hx, lt_nhy)
    in_br = g.op('MULTIPLY', gt_hx, gt_hy)
    in_bl = g.op('MULTIPLY', lt_nhx, gt_hy)
    in_tl = g.op('MULTIPLY', lt_nhx, lt_nhy)

    s_tr = g.op('ADD', sw, g.op('MULTIPLY', r, g.op('ARCTAN2', g.op('SUBTRACT', cx, hx), g.op('MULTIPLY', g.op('ADD', cy, hy), -1.0))))
    off_br = g.op('ADD', g.op('ADD', sw, arc), sh)
    s_br = g.op('ADD', off_br, g.op('MULTIPLY', r, g.op('ARCTAN2', g.op('SUBTRACT', cy, hy), g.op('SUBTRACT', cx, hx))))
    off_bl = g.op('ADD', g.op('ADD', g.op('MULTIPLY', 2.0, sw), g.op('MULTIPLY', 2.0, arc)), sh)
    s_bl = g.op('ADD', off_bl, g.op('MULTIPLY', r, g.op('ARCTAN2', g.op('MULTIPLY', g.op('ADD', cx, hx), -1.0), g.op('SUBTRACT', cy, hy))))
    off_tl = g.op('ADD', g.op('MULTIPLY', 2.0, g.op('ADD', sw, sh)), g.op('MULTIPLY', 3.0, arc))
    s_tl = g.op('ADD', off_tl, g.op('MULTIPLY', r, g.op('ARCTAN2', g.op('MULTIPLY', g.op('ADD', cy, hy), -1.0),
                                                           g.op('MULTIPLY', g.op('ADD', cx, hx), -1.0))))

    # Straight / Voronoi regions
    hx_e, hy_e = g.op('MAXIMUM', hx, 1e-6), g.op('MAXIMUM', hy, 1e-6)
    is_horiz = g.op('GREATER_THAN', g.op('MULTIPLY', ay, hx_e), g.op('SUBTRACT', g.op('MULTIPLY', ax, hy_e), 1e-9))
    is_top = g.op('MULTIPLY', is_horiz, g.op('LESS_THAN', cy, 0.0))
    is_bot = g.op('MULTIPLY', is_horiz, g.op('SUBTRACT', 1.0, g.op('LESS_THAN', cy, 0.0)))
    is_right = g.op('MULTIPLY', g.op('SUBTRACT', 1.0, is_horiz), g.op('GREATER_THAN', cx, -1e-12))

    s_top = g.op('ADD', cx, hx)
    s_right = g.op('ADD', g.op('ADD', sw, arc), g.op('ADD', cy, hy))
    s_bot = g.op('ADD', off_br, g.op('ADD', arc, g.op('SUBTRACT', hx, cx)))
    s_left = g.op('ADD', off_bl, g.op('ADD', arc, g.op('SUBTRACT', hy, cy)))

    s_straight = _lerp(g, _lerp(g, s_left, s_right, is_right), _lerp(g, s_bot, s_top, is_top), is_horiz)
    is_corner = g.clamp01(g.op('ADD', g.op('ADD', in_tr, in_br), g.op('ADD', in_bl, in_tl)))
    s_corner = g.op('ADD', g.op('ADD', g.op('MULTIPLY', in_tr, s_tr), g.op('MULTIPLY', in_br, s_br)),
                    g.op('ADD', g.op('MULTIPLY', in_bl, s_bl), g.op('MULTIPLY', in_tl, s_tl)))
    s = _lerp(g, s_straight, s_corner, is_corner)

    trim = g.clamp01(i['Reveal'])
    # draw-on start: s counted from `Trim Origin` (px along the clockwise perimeter), clockwise (Trim Dir 1) or counter-clockwise (-1)
    s_rel = g.op('FLOORED_MODULO', g.op('MULTIPLY', g.op('SUBTRACT', s, i['Trim Origin']), i['Trim Dir']), g.op('MAXIMUM', perim, 1e-6))
    s = _lerp(g, s, s_rel, g.op('GREATER_THAN', g.op('ADD', g.op('ABSOLUTE', i['Trim Origin']),
                                                    g.op('SUBTRACT', 1.0, i['Trim Dir'])), 1e-6))
    trim_raw = g.op('MULTIPLY', g.clamp01(g.op('SUBTRACT', g.op('ADD', g.op('MULTIPLY', trim, perim), 0.5), s)),
                    g.op('GREATER_THAN', trim, 1e-6))
    trim_cov = _lerp(g, trim_raw, 1.0, g.op('GREATER_THAN', trim, 0.9999))
    stroke_cov = g.op('MULTIPLY', stroke_full, trim_cov)

    inv_s = g.op('SUBTRACT', 1.0, stroke_cov)
    out_a = g.clamp01(g.op('ADD', g.op('MULTIPLY', fill_cov, inv_s), stroke_cov))
    denom = g.op('MAXIMUM', out_a, 1e-6)
    out_rgb = []
    for fc, sc in ((i['Fill R'], i['Stroke R']), (i['Fill G'], i['Stroke G']), (i['Fill B'], i['Stroke B'])):
        num = g.op('ADD', g.op('MULTIPLY', fc, g.op('MULTIPLY', fill_cov, inv_s)), g.op('MULTIPLY', sc, stroke_cov))
        out_rgb.append(g.op('DIVIDE', num, denom))
    comb = g.node('ShaderNodeCombineColor')
    for idx, ch in enumerate(out_rgb):
        core.put(t, comb.inputs[idx], ch)
    t.links.new(comb.outputs[0], go.inputs['Color'])
    t.links.new(out_a, go.inputs['Alpha'])
    g.arrange()
    return t


def _ensure_bracket_group():
    name = 'blender2dkits.layout_bracket'
    t, g, i, go = _new_shader_group(
        name,
        [('W', 100.0, 1e-4, 1e6), ('H', 100.0, 1e-4, 1e6),
         ('Line Width', 2.0, 0.0, 512.0), ('Arm Len', 24.0, 0.0, 1e5), ('Reveal', 1.0, 0.0, 1.0)],
        [('Alpha', 'NodeSocketFloat')],
    )
    if g is None:
        return t
    px, py = core._local_px(g, i['Rest X'], i['Rest Y'])
    cx = g.op('SUBTRACT', px, i['Rest X'])
    cy = g.op('SUBTRACT', py, i['Rest Y'])
    mu = g.op('SUBTRACT', g.op('MULTIPLY', i['W'], 0.5), g.op('ABSOLUTE', cx))
    mv = g.op('SUBTRACT', g.op('MULTIPLY', i['H'], 0.5), g.op('ABSOLUTE', cy))
    half = g.op('MULTIPLY', i['Line Width'], 0.5)
    arm_h = g.op('MINIMUM', i['Arm Len'], g.op('MULTIPLY', i['W'], 0.5))
    arm_v = g.op('MINIMUM', i['Arm Len'], g.op('MULTIPLY', i['H'], 0.5))
    rev = g.clamp01(i['Reveal'])
    nhalf = g.op('MULTIPLY', half, -1.0)
    end_h = g.op('ADD', nhalf, g.op('MULTIPLY', rev, g.op('ADD', arm_h, half)))
    end_v = g.op('ADD', nhalf, g.op('MULTIPLY', rev, g.op('ADD', arm_v, half)))
    ax = g.op('MULTIPLY', core._overlap(g, mu, nhalf, end_h), core._overlap(g, mv, nhalf, half))
    ay = g.op('MULTIPLY', core._overlap(g, mv, nhalf, end_v), core._overlap(g, mu, nhalf, half))
    alpha = g.clamp01(g.op('MULTIPLY', g.op('MAXIMUM', ax, ay), g.op('GREATER_THAN', rev, 1e-6)))
    t.links.new(alpha, go.inputs['Alpha'])
    g.arrange()
    return t


def _ensure_ruler_group():
    name = 'blender2dkits.layout_ruler'
    t, g, i, go = _new_shader_group(
        name,
        [('X1', 0.0, -1e6, 1e6), ('Y1', 0.0, -1e6, 1e6),
         ('TX', 1.0, -1.0, 1.0), ('TY', 0.0, -1.0, 1.0),
         ('NX', 0.0, -1.0, 1.0), ('NY', 1.0, -1.0, 1.0),
         ('Len', 100.0, 1e-4, 1e6), ('Major Step', 100.0, 1e-3, 1e6), ('Minor Div', 5.0, 1.0, 1000.0),
         ('Major Len', 14.0, 0.0, 1e5), ('Minor Len', 7.0, 0.0, 1e5),
         ('Line Width', 1.5, 0.0, 512.0), ('Reveal', 1.0, 0.0, 1.0), ('From End', 0.0, 0.0, 1.0)],
        [('Alpha', 'NodeSocketFloat')],
    )
    if g is None:
        return t
    px, py = core._local_px(g, i['Rest X'], i['Rest Y'])
    rx, ry = g.op('SUBTRACT', px, i['X1']), g.op('SUBTRACT', py, i['Y1'])
    s = g.op('ADD', g.op('MULTIPLY', rx, i['TX']), g.op('MULTIPLY', ry, i['TY']))
    w = g.op('ADD', g.op('MULTIPLY', rx, i['NX']), g.op('MULTIPLY', ry, i['NY']))
    a, b = core._ab(g, i['TX'], i['TY'])
    half = g.op('MULTIPLY', i['Line Width'], 0.5)
    nhalf = g.op('MULTIPLY', half, -1.0)
    rev = g.clamp01(i['Reveal'])
    from_end = g.clamp01(i['From End'])
    len_rev = g.op('MULTIPLY', rev, i['Len'])
    start_s = g.op('MULTIPLY', from_end, g.op('SUBTRACT', i['Len'], len_rev))      # reveal window [start_s, end_s]
    end_s = g.op('ADD', len_rev, start_s)
    on = g.op('GREATER_THAN', rev, 1e-6)

    base_cov = g.op('MULTIPLY', g.op('MULTIPLY', core._strip(g, s, start_s, end_s, a, b),
                                     core._strip(g, w, nhalf, half, a, b)), on)

    mdiv = g.op('MAXIMUM', i['Minor Div'], 1.0)
    minor_step = g.op('MAXIMUM', g.op('DIVIDE', i['Major Step'], mdiv), 1e-4)
    k_max = g.op('FLOOR', g.op('ADD', g.op('DIVIDE', i['Len'], minor_step), 1e-6))
    k = _clamp(g, g.op('ROUND', g.op('DIVIDE', s, minor_step)), 0.0, k_max)
    s_tick = g.op('MULTIPLY', k, minor_step)
    dist_major = g.op('ABSOLUTE', g.op('SUBTRACT', k, g.op('MULTIPLY', g.op('ROUND', g.op('DIVIDE', k, mdiv)), mdiv)))
    is_major = g.op('LESS_THAN', dist_major, 0.25)
    tlen = _lerp(g, i['Minor Len'], i['Major Len'], is_major)
    tick_s = core._strip(g, s, g.op('SUBTRACT', s_tick, half), g.op('ADD', s_tick, half), a, b)
    tick_w = core._strip(g, w, 0.0, tlen, a, b)
    tick_clip = core._strip(g, s, g.op('SUBTRACT', start_s, half), g.op('ADD', end_s, half), a, b)
    tick_cov = g.op('MULTIPLY', g.op('MULTIPLY', g.op('MULTIPLY', tick_s, tick_w), tick_clip), on)

    t.links.new(g.clamp01(g.op('MAXIMUM', base_cov, tick_cov)), go.inputs['Alpha'])
    g.arrange()
    return t


def _ensure_dot_group():
    name = 'blender2dkits.layout_dot'
    t, g, i, go = _new_shader_group(
        name,
        [('CX', 0.0, -1e6, 1e6), ('CY', 0.0, -1e6, 1e6), ('Radius', 4.0, 0.0, 1e5), ('Reveal', 1.0, 0.0, 1.0), ('Appear Gain', 10.0, 1.0, 1000.0)],
        [('Alpha', 'NodeSocketFloat')],
    )
    if g is None:
        return t
    px, py = core._local_px(g, i['Rest X'], i['Rest Y'])
    d = g.op('SQRT', g.op('ADD', g.sqr(g.op('SUBTRACT', px, i['CX'])), g.sqr(g.op('SUBTRACT', py, i['CY']))))
    cov = g.clamp01(g.op('SUBTRACT', g.op('ADD', i['Radius'], 0.5), d))
    vis = g.clamp01(g.op('MULTIPLY', g.clamp01(i['Reveal']), i['Appear Gain']))
    t.links.new(g.op('MULTIPLY', cov, vis), go.inputs['Alpha'])
    g.arrange()
    return t


def _build_layout_layer(name, rect, pad, grp, inputs, color, z, opacity, blend, parent, effects, kind, reveal, source_info):
    x, y, w, h = rect
    col = _parent_collection(parent)
    c = core.rgba(color)
    m = core.LayerMaterial(name)
    n = m.node('ShaderNodeGroup', grp.name)
    n.node_tree = grp
    n.name = 'Layout'
    for k, v in inputs.items():
        n.inputs[k].default_value = float(v)
    n.inputs['Rest X'].default_value = x + w * 0.5
    n.inputs['Rest Y'].default_value = y + h * 0.5
    m.color = c
    m.alpha = n.outputs['Alpha'] if c[3] == 1.0 else m.op('MULTIPLY', n.outputs['Alpha'], c[3])
    core._effects(m, effects)
    plane = core._plane(name, x, y, w, h, z, pad=pad)
    plane[REVEAL_PROP] = float(reveal)
    shape._drive(n.inputs['Reveal'], plane, REVEAL_PROP)
    layer = core._finish_layer(plane, m, z, opacity, blend, col, None, None, None, kind)
    _set_source(layer, **source_info)
    return _attach_parent(layer, parent)


# ---------------------------------------------------------------- public layers

def grid_layer(name, rect, cols=4, rows=4, *, style='lines', color=None, line_width=1.5, cross_size=10.0,
               dot_radius=2.0, border=False, fade_x=None, fade_y=None, reveal=1.0, z=1, opacity=1.0,
               blend='normal', parent=None, effects=None, reveal_from='left'):
    """Modular grid layer (`lines`, `crosshairs`, or `dots` on a `cols x rows` lattice) with edge fade and reveal.

    color=None takes `DEFAULT_GRID` (the REION film's grey, '#999999'): pass a colour from your picture's palette. reveal_from: the side the
    `reveal` sweep starts from, 'left' (default), 'right', 'top' or 'bottom'."""
    color = DEFAULT_GRID if color is None else color
    if reveal_from not in REVEAL_FROM:
        raise ValueError(f'reveal_from must be one of {REVEAL_FROM} (got {reveal_from!r})')
    x, y, w, h = _norm_rect(rect)
    if cols < 1 or rows < 1:
        raise ValueError(f'cols and rows must be >= 1 (got {cols}, {rows})')
    if style not in _GRID_STYLES:
        raise ValueError(f'style must be one of {tuple(_GRID_STYLES)} (got {style!r})')
    fx0, fx1 = _norm_pair(fade_x, 'fade_x', (1.0, 1.0))
    fy0, fy1 = _norm_pair(fade_y, 'fade_y', (1.0, 1.0))
    pad = max(2.0, float(line_width) * 0.5 + 1.5, float(dot_radius) + 1.5)
    vals = {
        'W': w, 'H': h, 'Cols': float(cols), 'Rows': float(rows),
        'Style': float(_GRID_STYLES[style]), 'Line Width': float(line_width),
        'Cross Size': float(cross_size), 'Dot Radius': float(dot_radius),
        'Border': 1.0 if border else 0.0,
        'Fade L': fx0, 'Fade R': fx1, 'Fade T': fy0, 'Fade B': fy1,
        'Reveal': float(reveal), 'Pad': pad, 'Reveal Dir': float(REVEAL_FROM.index(reveal_from)),
    }
    return _build_layout_layer(
        name, (x, y, w, h), pad, _ensure_grid_group(), vals, color, z, opacity, blend, parent, effects,
        'layout_grid', reveal, dict(builder='grid_layer', rect=[x, y, w, h], cols=cols, rows=rows, style=style),
    )


def _frame_origin(w, h, corner_radius, start, clockwise):
    """Perimeter position (px, clockwise from the start of the top edge) of the draw-on start corner, as the frame group counts it."""
    r = max(0.0, min(corner_radius, min(w, h) * 0.5))
    sw, sh, arc = 2.0 * max(w * 0.5 - r, 0.0), 2.0 * max(h * 0.5 - r, 0.0), 0.5 * math.pi * r
    perim = 2.0 * (sw + sh) + 4.0 * arc
    cw = {'top-left': 0.0, 'top-right': sw + arc, 'bottom-right': sw + 2.0 * arc + sh, 'bottom-left': 2.0 * sw + 3.0 * arc + sh}
    ccw = {'top-left': perim - arc, 'top-right': sw, 'bottom-right': sw + arc + sh, 'bottom-left': 2.0 * sw + 2.0 * arc + sh}
    return (cw if clockwise else ccw)[start]


def frame_layer(name, rect, *, stroke='default', line_width=1.5, fill=None, corner_radius=0.0, trim=1.0,
                z=1, opacity=1.0, blend='normal', parent=None, effects=None, trim_from='top-left', clockwise=True):
    """Technical rectangle frame with optional fill, corner radius and perimeter `trim` draw-on (0..1).

    stroke='default' takes `DEFAULT_INK` (the REION film's dark blue-black): pass your own colour; stroke=None = no stroke (fill only).
    trim_from: the corner the draw-on starts at ('top-left' default, 'top-right', 'bottom-right', 'bottom-left'); clockwise=False runs it
    counter-clockwise (from 'top-left' that goes down the left edge first)."""
    if isinstance(stroke, str) and stroke == 'default':
        stroke = DEFAULT_INK
    if trim_from not in FRAME_STARTS:
        raise ValueError(f'trim_from must be one of {FRAME_STARTS} (got {trim_from!r})')
    x, y, w, h = _norm_rect(rect)
    if stroke is None and fill is None:
        raise ValueError('frame_layer requires at least one of fill or stroke')
    fc = core.rgba(fill) if fill is not None else (0.0, 0.0, 0.0, 0.0)
    sc = core.rgba(stroke) if stroke is not None else (0.0, 0.0, 0.0, 0.0)
    pad = max(2.0, (float(line_width) * 0.5 if stroke is not None else 0.0) + 1.5)
    col = _parent_collection(parent)
    grp = _ensure_frame_group()
    m = core.LayerMaterial(name)
    n = m.node('ShaderNodeGroup', grp.name)
    n.node_tree = grp
    n.name = 'Layout'
    vals = {
        'W': w, 'H': h, 'Corner Radius': float(corner_radius),
        'Line Width': float(line_width) if stroke is not None else 0.0, 'Reveal': float(trim),
        'Fill R': fc[0], 'Fill G': fc[1], 'Fill B': fc[2], 'Fill A': fc[3],
        'Stroke R': sc[0], 'Stroke G': sc[1], 'Stroke B': sc[2], 'Stroke A': sc[3],
        'Rest X': x + w * 0.5, 'Rest Y': y + h * 0.5,
        'Trim Origin': _frame_origin(w, h, float(corner_radius), trim_from, clockwise),
        'Trim Dir': 1.0 if clockwise else -1.0,
    }
    for k, v in vals.items():
        n.inputs[k].default_value = float(v)
    m.color, m.alpha = n.outputs['Color'], n.outputs['Alpha']
    core._effects(m, effects)
    plane = core._plane(name, x, y, w, h, z, pad=pad)
    plane[REVEAL_PROP] = float(trim)
    shape._drive(n.inputs['Reveal'], plane, REVEAL_PROP)
    layer = core._finish_layer(plane, m, z, opacity, blend, col, None, None, None, 'layout_frame')
    _set_source(layer, 'frame_layer', rect=[x, y, w, h], corner_radius=float(corner_radius))
    return _attach_parent(layer, parent)


def bracket_layer(name, rect, *, color=None, line_width=2.0, arm_len=24.0, trim=1.0,
                  z=1, opacity=1.0, blend='normal', parent=None, effects=None):
    """Four-corner viewfinder L-brackets framing `rect` with symmetric corner `trim` draw-on (0..1). color=None takes `DEFAULT_INK`
    (the REION film's ink): pass your own."""
    color = DEFAULT_INK if color is None else color
    x, y, w, h = _norm_rect(rect)
    pad = max(2.0, float(line_width) * 0.5 + 1.5)
    vals = {'W': w, 'H': h, 'Line Width': float(line_width), 'Arm Len': float(arm_len), 'Reveal': float(trim)}
    return _build_layout_layer(
        name, (x, y, w, h), pad, _ensure_bracket_group(), vals, color, z, opacity, blend, parent, effects,
        'layout_bracket', trim, dict(builder='bracket_layer', rect=[x, y, w, h], arm_len=float(arm_len)),
    )


def ruler_layer(name, p1, p2, *, major_step=100.0, minor_div=5, major_len=14.0, minor_len=7.0, side=1,
                color=None, line_width=1.5, reveal=1.0, z=1, opacity=1.0, blend='normal',
                parent=None, effects=None, reveal_from='start'):
    """Graduated scale ruler along p1 -> p2 with major / minor ticks and reveal progress (0..1). color=None takes `DEFAULT_INK`
    (the REION film's ink): pass your own. reveal_from: 'start' (the reveal grows from p1, default) or 'end' (from p2; the tick
    positions stay measured from p1)."""
    color = DEFAULT_INK if color is None else color
    if reveal_from not in ('start', 'end'):
        raise ValueError(f"reveal_from must be 'start' or 'end' (got {reveal_from!r})")
    x1, y1 = _norm_point(p1, 'p1')
    x2, y2 = _norm_point(p2, 'p2')
    dx, dy = x2 - x1, y2 - y1
    length = math.hypot(dx, dy)
    if length <= 1e-6:
        raise ValueError(f'ruler_layer requires distinct points p1 and p2 (got {p1!r}, {p2!r})')
    if major_step <= 0:
        raise ValueError(f'major_step must be > 0 (got {major_step!r})')
    if minor_div < 1:
        raise ValueError(f'minor_div must be >= 1 (got {minor_div!r})')
    if side not in (1, -1):
        raise ValueError(f'side must be 1 or -1 (got {side!r})')
    tx, ty = dx / length, dy / length
    nx, ny = -ty * side, tx * side
    t_ext = max(float(major_len), float(minor_len), 0.0) + float(line_width) * 0.5
    b_ext = float(line_width) * 0.5
    pts = [
        (x1 - nx * b_ext, y1 - ny * b_ext), (x2 - nx * b_ext, y2 - ny * b_ext),
        (x1 + nx * t_ext, y1 + ny * t_ext), (x2 + nx * t_ext, y2 + ny * t_ext),
    ]
    bx0, bx1 = min(p[0] for p in pts), max(p[0] for p in pts)
    by0, by1 = min(p[1] for p in pts), max(p[1] for p in pts)
    bw, bh = max(bx1 - bx0, 1.0), max(by1 - by0, 1.0)
    pad = max(2.0, float(line_width) * 0.5 + 1.5)
    vals = {
        'X1': x1, 'Y1': y1, 'TX': tx, 'TY': ty, 'NX': nx, 'NY': ny,
        'Len': length, 'Major Step': float(major_step), 'Minor Div': float(minor_div),
        'Major Len': float(major_len), 'Minor Len': float(minor_len),
        'Line Width': float(line_width), 'Reveal': float(reveal), 'From End': 1.0 if reveal_from == 'end' else 0.0,
    }
    return _build_layout_layer(
        name, (bx0, by0, bw, bh), pad, _ensure_ruler_group(), vals, color, z, opacity, blend, parent, effects,
        'layout_ruler', reveal, dict(builder='ruler_layer', p1=[x1, y1], p2=[x2, y2], major_step=float(major_step),
                                     minor_div=int(minor_div), side=side),
    )


def _barcode_rects(rect, orientation, count, seed, duty, gap, width_range=(0.25, 1.75)):
    x, y, w, h = rect
    rng = random.Random(seed)
    lo, hi = width_range
    span = w if orientation == 'horizontal' else h
    slot = span / count
    max_frac = max(0.05, 1.0 - max(0.0, min(0.95, float(gap))))
    raw = [lo + (hi - lo) * rng.random() for _ in range(count)]
    target = max(0.02, min(max_frac, float(duty)))
    mean_raw = sum(raw) / count
    fracs = [min(max_frac, max(0.04 * max_frac, r * (target / mean_raw))) for r in raw]
    rects = []
    for i, f in enumerate(fracs):
        b = f * slot
        offset = (slot - b) * 0.5
        if orientation == 'horizontal':
            rects.append((x + i * slot + offset, y, b, h))
        else:
            rects.append((x, y + i * slot + offset, w, b))
    return rects


def barcode_layer(name, rect, *, orientation='horizontal', count=48, seed=1, color=None,
                  duty=0.55, gap=0.25, reveal=1.0, z=1, opacity=1.0, blend='normal', parent=None, effects=None,
                  width_range=(0.25, 1.75), reveal_from='start'):
    """Deterministic technical barcode strip inside `rect` with horizontal or vertical wipe `reveal` (0..1).

    color=None takes `DEFAULT_INK` (the REION film's ink): pass your own. width_range=(lo, hi): the random relative bar width is drawn
    from lo..hi before the bars are scaled to the mean `duty` (default (0.25, 1.75); a narrow range such as (0.9, 1.1) gives an even
    comb, a wide one such as (0.1, 3) a few heavy bars among hairlines). reveal_from: 'start' (left / top, default) or 'end'."""
    color = DEFAULT_INK if color is None else color
    if reveal_from not in ('start', 'end'):
        raise ValueError(f"reveal_from must be 'start' or 'end' (got {reveal_from!r})")
    try:
        wr = (float(width_range[0]), float(width_range[1]))
    except (TypeError, ValueError, IndexError):
        raise ValueError(f'width_range must be (lo, hi) (got {width_range!r})') from None
    if not 0 < wr[0] <= wr[1]:
        raise ValueError(f'width_range needs 0 < lo <= hi (got {width_range!r})')
    x, y, w, h = _norm_rect(rect)
    if orientation not in ('horizontal', 'vertical'):
        raise ValueError(f"orientation must be 'horizontal' or 'vertical' (got {orientation!r})")
    if count < 1:
        raise ValueError(f'count must be >= 1 (got {count!r})')
    rects = _barcode_rects((x, y, w, h), orientation, int(count), seed, duty, gap, wr)
    rev = max(0.0, min(1.0, float(reveal)))
    end = reveal_from == 'end'
    if orientation == 'horizontal':
        win = ((x + w + 1.0 - rev * (w + 2.0), x + w + 1.0) if end else (x - 1.0, x - 1.0 + rev * (w + 2.0))) + (y - 1.0, y + h + 1.0)
    else:
        win = (x - 1.0, x + w + 1.0) + ((y + h + 1.0 - rev * (h + 2.0), y + h + 1.0) if end else (y - 1.0, y - 1.0 + rev * (h + 2.0)))
    col = _parent_collection(parent)
    layer = mask.bars_layer(name, rects, color, z=z, opacity=opacity, blend=blend, collection=col,
                            effects=effects, window=win, follow=True)
    layer.obj['k2d_layout_barcode'] = json.dumps({'rect': [x, y, w, h], 'orientation': orientation, 'from': reveal_from})
    _set_source(layer, 'barcode_layer', rect=[x, y, w, h], orientation=orientation, count=int(count), seed=seed)
    return _attach_parent(layer, parent)


def callout_layer(name, start, elbow, end, *, color=None, line_width=1.5, dot_radius=4.0, ring=True,
                  trim=1.0, z=1, opacity=1.0, blend='normal', parent=None, effects=None,
                  dot_color=None, ring_color=None, ring_radius=None, linecap='round', appear='pop'):
    """Technical callout group: polyline `start -> elbow -> end` plus anchor dot (and optional outer ring) at `start`.

    color=None takes `DEFAULT_INK` (the REION film's ink): pass your own. dot_color / ring_color: the dot and the ring (default: `color`).
    ring_radius: ring radius px (default max(2 dot_radius, dot_radius + 3)). linecap: 'round' (default), 'butt' or 'square' for the line ends.
    appear: how the dot and ring come in as `trim` grows: 'pop' (default: fully visible once trim passes 10 %) or 'fade' (opacity follows
    trim, 0 -> 1)."""
    color = DEFAULT_INK if color is None else color
    if linecap not in ('round', 'butt', 'square'):
        raise ValueError(f"linecap must be 'round', 'butt' or 'square' (got {linecap!r})")
    if appear not in ('pop', 'fade'):
        raise ValueError(f"appear must be 'pop' or 'fade' (got {appear!r})")
    dot_color = color if dot_color is None else dot_color
    ring_color = color if ring_color is None else ring_color
    gain = 10.0 if appear == 'pop' else 1.0
    sx, sy = _norm_point(start, 'start')
    nx, ny = _norm_point(end, 'end')
    pts = [(sx, sy)]
    if elbow is not None:
        ex, ey = _norm_point(elbow, 'elbow')
        if math.hypot(ex - sx, ey - sy) > 1e-4:
            pts.append((ex, ey))
    if math.hypot(nx - pts[-1][0], ny - pts[-1][1]) > 1e-4:
        pts.append((nx, ny))
    if len(pts) < 2:
        raise ValueError('callout_layer requires non-degenerate points from start to end')
    d = 'M ' + ' L '.join(f'{px:g},{py:g}' for px, py in pts)
    col = _parent_collection(parent)
    t = max(0.0, min(1.0, float(trim)))

    line = shape.path_layer(f'{name}_line', d, stroke=color, stroke_width=float(line_width),
                            linecap=linecap, linejoin='miter', trim=(0.0, t), z=z, collection=col)
    parts = [line]

    # Pre-create group container property target on the group empty once `core.group` creates it
    dot = None
    ring_l = None
    c = core.rgba(dot_color)
    if dot_radius > 0:
        dr = float(dot_radius)
        pad = dr + 2.5
        drect = (sx - pad, sy - pad, 2.0 * pad, 2.0 * pad)
        m = core.LayerMaterial(f'{name}_dot')
        dn = m.node('ShaderNodeGroup', 'Dot')
        dn.node_tree = _ensure_dot_group()
        dn.name = 'LayoutDot'
        dn.inputs['CX'].default_value, dn.inputs['CY'].default_value = sx, sy
        dn.inputs['Radius'].default_value, dn.inputs['Reveal'].default_value = dr, t
        dn.inputs['Rest X'].default_value, dn.inputs['Rest Y'].default_value = sx, sy
        dn.inputs['Appear Gain'].default_value = gain
        m.color = c
        m.alpha = dn.outputs['Alpha'] if c[3] == 1.0 else m.op('MULTIPLY', dn.outputs['Alpha'], c[3])
        dot = core._finish_layer(core._plane(f'{name}_dot', *drect, z + 0.01), m, z + 0.01, 1.0, 'normal', col,
                                 kind='layout_dot')
        parts.append(dot)
        if ring:
            rr = max(dr * 2.0, dr + 3.0) if ring_radius is None else float(ring_radius)
            rpad = rr + float(line_width) + 2.5
            rbounds = (sx - rpad, sy - rpad, 2.0 * rpad, 2.0 * rpad)
            ring_l = core.ring_layer(f'{name}_ring', sx, sy, rr, float(line_width), ring_color, bounds=rbounds,
                                     z=z + 0.02, collection=col)
            parts.append(ring_l)

    grp = core.group(name, parts, z=z, opacity=opacity, blend=blend, collection=col, effects=effects)
    grp.obj[REVEAL_PROP] = t
    grp.obj['k2d_layout_callout_line'] = line.name
    if dot is not None:
        shape._drive(dot.material.mat.node_tree.nodes['LayoutDot'].inputs['Reveal'], grp.obj, REVEAL_PROP)
    if ring_l is not None:
        rt = ring_l.material.mat.node_tree
        opa = rt.nodes['Opacity']
        src = opa.inputs[0].links[0].from_socket
        clamp_n = rt.nodes.new('ShaderNodeMath')
        clamp_n.operation, clamp_n.use_clamp, clamp_n.label = 'MULTIPLY', True, 'Callout reveal'
        clamp_n.inputs[1].default_value = gain
        shape._drive(clamp_n.inputs[0], grp.obj, REVEAL_PROP)
        # clamp01 on grp.obj[REVEAL_PROP] * 10 already bounded by use_clamp=True
        mul = rt.nodes.new('ShaderNodeMath')
        mul.operation, mul.use_clamp = 'MULTIPLY', True
        rt.links.new(src, mul.inputs[0])
        rt.links.new(clamp_n.outputs[0], mul.inputs[1])
        rt.links.new(mul.outputs[0], opa.inputs[0])
    _set_source(grp, 'callout_layer', start=[sx, sy], end=[nx, ny])
    return _attach_parent(grp, parent)


def key_reveal(layer, value, frame, curve=None):
    """Keyframe `reveal` or `trim` (0..1) on a `layout` layer (`grid`, `frame`, `bracket`, `ruler`, `barcode`, `callout`)."""
    core._need_frame('key_reveal', frame)
    v = float(value)
    o = core._obj(layer)
    meta = o.get('k2d_layout_barcode')
    if meta:
        info = json.loads(meta)
        x, y, w, h = info['rect']
        ori = info['orientation']
        from_end = info.get('from') == 'end'
        p0, span = (x - 1.0, w + 2.0) if ori == 'horizontal' else (y - 1.0, h + 2.0)
        if from_end:                                  # the window's far edge is fixed, its near edge moves
            sock_name = 'Win X0' if ori == 'horizontal' else 'Win Y0'
            end_val = p0 + span - max(0.0, min(1.0, v)) * span
        else:
            sock_name = 'Win X1' if ori == 'horizontal' else 'Win Y1'
            end_val = p0 + max(0.0, min(1.0, v)) * span
        marks = getattr(layer, 'marks', None)
        if marks is not None:
            marks.key(sock_name, end_val, frame, curve=curve)
        else:
            mat = o.data.materials[0]
            node = next(n for n in mat.node_tree.nodes
                        if n.bl_idname == 'ShaderNodeGroup' and n.node_tree
                        and n.node_tree.name.startswith('blender2dkits.mask_marks.'))
            core.key(node.inputs[sock_name], 'default_value', float(end_val), frame, curve=curve)
        return layer
    if REVEAL_PROP in o:
        shape._key_prop(o, REVEAL_PROP, v, frame, curve)
    line_name = o.get('k2d_layout_callout_line')
    if line_name:
        line_obj = bpy.data.objects.get(line_name)
        if line_obj is None:
            raise ValueError(f'key_reveal: callout line object {line_name!r} no longer exists')
        shape.key_trim(line_obj, 0.0, v, frame, curve=curve)
        return layer
    if REVEAL_PROP not in o:
        if (shape.PREFIX + 'trim') in o:
            shape.key_trim(o, 0.0, v, frame, curve=curve)
        else:
            raise ValueError(f'key_reveal: layer {o.name!r} does not have a reveal or trim property')
    return layer
