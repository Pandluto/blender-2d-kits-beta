# SPDX-License-Identifier: GPL-3.0-or-later
"""blender2dkits.wipes - After Effects Transition effects as comp-stage `fx` effects (see docs/reference/transitions/wipes.md).

    from blender2dkits import core, fx, wipes
    L = core.image_layer("hero", path, rect, z=2, effects=[fx.linear_wipe(0, angle=90, feather=40)])
    h = fx.of(L)[0]
    h.key("completion", 0, 1, curve="ease-in-out"); h.key("completion", 100, 30)     # AE Transition Completion, percent

Every effect here computes a coverage 0..1 per pixel from the pixel position (CompositorNodeImageCoordinates) with
ShaderNodeMath / texture nodes, and multiplies all four premultiplied channels of the layer's pass by it. So it works on any
layer, on a group, on `comp.adjustment_layer` (it wipes the composite of everything below) and on a precomp group.

Shared conventions (all effects):

* ``completion`` 0..100 (percent, keyable) = AE Transition Completion. 0 = the layer untouched (no node is built for a static
  0), 100 = fully transparent. The moving edge travels a little further than the shape (by the feather) so that both ends are
  exact even with a wide feather.
* ``feather`` px (keyable): width of the linear ramp across the edge. 0 = a 1 px anti-aliased edge (``w = max(feather, 1)``,
  the same rule as `mask`). The half-alpha line is where the formula in each docstring puts it.
* Positions are frame px, origin top left, x right, y down (like all of blender2dkits). Angles in degrees, AE convention:
  0 = up (12 o'clock), clockwise positive, so 90 = to the right.
* ``box=(x, y, w, h)`` (static): the rectangle the wipe is laid out on (AE: the layer's bounds). Default = the whole frame.
  Linear / blinds / block grid / iris corners / built-in gradients start from it; ``center=None`` means its centre.
"""
from __future__ import annotations

import hashlib
import math
import os

import bpy

from . import core, fx
from .fx import _is_num as _num

__all__ = ['gradient_wipe_layer', 'WIPE_MODES', 'FEATHER_SIGMA_DIVISOR']

WIPE_MODES = ('clockwise', 'counterclockwise', 'both')
FEATHER_SIGMA_DIVISOR = 2.5
"""block_dissolve: Gaussian sigma = feather / 2.5, so the blurred block edge has the same centre slope as a linear ramp
`feather` px wide (sigma * sqrt(2 pi) = 2.507 sigma). A guess at AE's Feather; nothing was measured against AE."""

_MAPS = {}


# ---------------------------------------------------------------- folding math helper (numbers in Python, sockets as nodes)

_PYF = fx._PY | {
    'ABSOLUTE': abs, 'SQRT': lambda a: math.sqrt(max(a, 0.0)), 'ARCTAN2': math.atan2,
    'FLOOR': math.floor, 'LESS_THAN': lambda a, b: 1.0 if a < b else 0.0,
    'FLOORED_MODULO': lambda a, b: a - b * math.floor(a / b) if b else 0.0,
}


def _o(g, kind, a, b=None, clamp=False):
    """Math over numbers or float sockets; folded in Python when every input is a number."""
    if _num(a) and (b is None or _num(b)):
        v = _PYF[kind](a) if b is None else _PYF[kind](a, b)
        return min(1.0, max(0.0, v)) if clamp else float(v)
    n = g.node('ShaderNodeMath')
    n.operation = kind
    n.use_clamp = clamp
    core.put(g.tree, n.inputs[0], a)
    if b is not None:
        core.put(g.tree, n.inputs[1], b)
    return n.outputs[0]


def _fmod(g, a, b):
    """Floored modulo a - b floor(a / b) (result in [0, b) for b > 0)."""
    return _o(g, 'FLOORED_MODULO', a, b)


def _coords(g, img, ctx):
    return fx._screen_xy(g, img, ctx.height)


def _apply(g, img, cov, label='Wipe coverage'):
    """img (premultiplied RGBA) times the coverage on all four channels."""
    if _num(cov):
        if cov >= 1.0:
            return img
    sep = g.split_color(img)
    join = g.node('CompositorNodeCombineColor', label)
    for i in range(4):
        core.put(g.tree, join.inputs[i], _o(g, 'MULTIPLY', sep[i], cov))
    return join.outputs[0]


def _box(p, ctx):
    bw, bh = p['box_w'], p['box_h']
    if bw <= 0 or bh <= 0:
        return 0.0, 0.0, float(ctx.width), float(ctx.height)
    return float(p['box_x']), float(p['box_y']), float(bw), float(bh)


def _center(p, ctx):
    if p.get('center_auto', 1):
        bx, by, bw, bh = _box(p, ctx)
        return bx + bw / 2, by + bh / 2
    return p['center_x'], p['center_y']


def _c01(g, p):
    return _o(g, 'MULTIPLY', p['completion'], 0.01, clamp=True)


def _w(g, p):
    return _o(g, 'MAXIMUM', p['feather'], 1.0)


def _edge(g, c, length, w):
    """Position of the moving half-alpha line after a travel of `length` px: c (length + w) - w / 2 (from -w/2 to length + w/2)."""
    return _o(g, 'SUBTRACT', _o(g, 'MULTIPLY', c, _o(g, 'ADD', length, w)), _o(g, 'MULTIPLY', w, 0.5))


def _ramp(g, d, w):
    """clamp(d / w + 0.5): 0.5 on d = 0, a linear ramp w px wide."""
    return _o(g, 'ADD', _o(g, 'DIVIDE', d, w), 0.5, clamp=True)


def _static_end(p):
    """'skip' for a static completion <= 0, 'gone' for a static completion >= 100, else None."""
    c = p['completion']
    if _num(c):
        if c <= 0:
            return 'skip'
        if c >= 100:
            return 'gone'
    return None


def _dir(g, angle_deg):
    """Unit vector (ux, uy) of an AE angle in screen px (y down): 0 = up, 90 = right."""
    a = _o(g, 'MULTIPLY', angle_deg, math.pi / 180)
    return _o(g, 'SINE', a), _o(g, 'MULTIPLY', _o(g, 'COSINE', a), -1.0)


def _span(g, box, ux, uy):
    """(s_min, D): the smallest projection of the box onto u and the box's extent along u."""
    bx, by, bw, bh = box
    sc = _o(g, 'ADD', _o(g, 'MULTIPLY', bx + bw / 2, ux), _o(g, 'MULTIPLY', by + bh / 2, uy))
    d = _o(g, 'ADD', _o(g, 'ABSOLUTE', _o(g, 'MULTIPLY', ux, bw)), _o(g, 'ABSOLUTE', _o(g, 'MULTIPLY', uy, bh)))
    return _o(g, 'SUBTRACT', sc, _o(g, 'MULTIPLY', d, 0.5)), d


def _proj(g, x, y, ux, uy):
    return _o(g, 'ADD', _o(g, 'MULTIPLY', x, ux), _o(g, 'MULTIPLY', y, uy))


# ---------------------------------------------------------------- shared parameters and factories

def _P_completion():
    return fx.Param('completion', 0.0, '%', (0.0, 100.0), 'AE Transition Completion: 0 = untouched, 100 = fully transparent')


def _P_feather():
    return fx.Param('feather', 0.0, 'px', (0.0, None), 'width of the soft edge (linear ramp); 0 = a 1 px anti-aliased edge')


def _P_box():
    return [fx.Param('box_x', 0.0, 'px', (None, None), 'left of the box the wipe is laid out on (AE: the layer bounds)', keyable=False),
            fx.Param('box_y', 0.0, 'px', (None, None), 'top of the box', keyable=False),
            fx.Param('box_w', 0.0, 'px', (0.0, None), 'box width; 0 = the whole frame', keyable=False),
            fx.Param('box_h', 0.0, 'px', (0.0, None), 'box height; 0 = the whole frame', keyable=False)]


def _P_center(doc='centre'):
    return [fx.Param('center_x', 0.0, 'px', (None, None), f'{doc} x, frame px (used when center_auto = 0)'),
            fx.Param('center_y', 0.0, 'px', (None, None), f'{doc} y, frame px, y down (used when center_auto = 0)'),
            fx.Param('center_auto', 1, '', (0, 1), '1 = the centre of the box (center=None); 0 = center_x / center_y',
                     keyable=False, type='int')]


def _box_kw(box):
    if box is None:
        return {}
    try:
        x, y, w, h = (float(v) for v in box)
    except (TypeError, ValueError):
        raise ValueError(f'box must be (x, y, w, h) frame px (got {box!r})') from None
    if w <= 0 or h <= 0:
        raise ValueError(f'box width and height must be > 0 (got {box!r})')
    return dict(box_x=x, box_y=y, box_w=w, box_h=h)


def _center_kw(center):
    if center is None:
        return {}
    try:
        x, y = (float(v) for v in center)
    except (TypeError, ValueError):
        raise ValueError(f'center must be (x, y) frame px or None (got {center!r})') from None
    return dict(center_x=x, center_y=y, center_auto=0)


def _norm_wipe(v):
    s = str(v).lower().replace('-', '').replace('_', '').replace(' ', '')
    alias = {'clockwise': 'clockwise', 'cw': 'clockwise', 'counterclockwise': 'counterclockwise',
             'anticlockwise': 'counterclockwise', 'ccw': 'counterclockwise', 'both': 'both'}
    if s not in alias:
        raise ValueError(f'wipe must be one of {WIPE_MODES} (got {v!r})')
    return alias[s]


def _norm_gradient(v):
    if not isinstance(v, str) or not v:
        raise ValueError("gradient must be 'linear', 'radial', an image name or a PNG path")
    return v


def _gradient_name(gradient):
    """'linear' / 'radial' / an image name / a PNG path / a numpy array / a bpy Image -> the stored string."""
    if isinstance(gradient, (str, bytes, os.PathLike)):
        s = os.fspath(gradient)
        if not isinstance(s, str):
            raise ValueError('gradient must be a str')
        return s
    if hasattr(gradient, 'dtype') and hasattr(gradient, 'shape'):
        import numpy as np
        a = np.ascontiguousarray(gradient, dtype=np.float32)
        if a.ndim not in (2, 3):
            raise ValueError('a gradient array is (H, W) or (H, W, C)')
        name = 'k2d_wipemap_' + hashlib.sha1(a.tobytes() + str(a.shape).encode()).hexdigest()[:16]
        _MAPS[name] = a
        core.data_image(name, a)
        return name
    if isinstance(getattr(gradient, 'name', None), str) and hasattr(gradient, 'pixels'):
        return gradient.name
    raise ValueError("gradient must be 'linear', 'radial', an image name, a PNG path, a numpy array or a bpy Image "
                     "(for a layer use wipes.gradient_wipe_layer)")


def _resolve_image(name):
    img = bpy.data.images.get(name)
    if img is not None:
        return img
    if name in _MAPS:
        return core.data_image(name, _MAPS[name])
    if os.path.isfile(name):
        return core.load_image(name)
    raise ValueError(f'fx.gradient_wipe: gradient {name!r} is not linear / radial, an image in this .blend or a file')


# ---------------------------------------------------------------- the effects

def _register_all():
    reg = fx.register

    # ------------------------------------------------------------ linear wipe
    @reg('linear_wipe', 'comp',
         [_P_completion(),
          fx.Param('angle', 90.0, 'deg', (None, None), 'AE Wipe Angle: direction the wipe travels; 0 = upwards (bottom to top), '
                   '90 = left to right, 180 = top to bottom, 270 = right to left'),
          _P_feather()] + _P_box(),
         'AE Linear Wipe (Transition Completion, Wipe Angle, Feather). u = (sin a, -cos a) in screen px (y down), s = p . u, '
         's_min / D = start and extent of the box along u, w = max(feather, 1); half-alpha line e = s_min + c (D + w) - w / 2 '
         '(c = completion / 100); alpha *= clamp((s - e) / w + 0.5). fx.linear_wipe(completion, angle, feather, box=None).',
         factory=lambda completion=0.0, angle=90.0, feather=0.0, box=None, **kw: dict(
             completion=completion, angle=angle, feather=feather, **_box_kw(box), **kw))
    def _linear_wipe(g, img, p, ctx):
        end = _static_end(p)
        if end == 'skip':
            return img
        if end == 'gone':
            return _apply(g, img, 0.0)
        x, y = _coords(g, img, ctx)
        ux, uy = _dir(g, p['angle'])
        smin, d = _span(g, _box(p, ctx), ux, uy)
        w = _w(g, p)
        e = _o(g, 'ADD', smin, _edge(g, _c01(g, p), d, w))
        return _apply(g, img, _ramp(g, _o(g, 'SUBTRACT', _proj(g, x, y, ux, uy), e), w))

    # ------------------------------------------------------------ radial wipe
    @reg('radial_wipe', 'comp',
         [_P_completion(),
          fx.Param('start_angle', 0.0, 'deg', (None, None), 'AE Start Angle: 0 = 12 o\'clock, clockwise positive'),
          *_P_center('AE Wipe Center'),
          fx.Param('wipe', 'clockwise', '', (None, None), "AE Wipe: 'clockwise', 'counterclockwise' or 'both'",
                   keyable=False, type='data', normalize=_norm_wipe),
          _P_feather()] + _P_box(),
         'AE Radial Wipe / clock wipe (Transition Completion, Start Angle, Wipe Center, Wipe, Feather). The erased wedge has its '
         'middle line at m = start + k c 180 deg (k = 1 clockwise, -1 counterclockwise, 0 both) and the half angle c 180 deg, so it '
         'grows from the start angle to the full turn. Per pixel: r = distance to the centre, alpha_rel = |angle to m| (radians), '
         'arc distance into the wedge = alpha_rel r; half-alpha line where alpha_rel r = c (pi r + w) - w / 2 (w = max(feather, 1) '
         'px of arc), alpha *= clamp((alpha_rel r - that) / w + 0.5). fx.radial_wipe(completion, start_angle, center=None, '
         "wipe='clockwise', feather=0, box=None).",
         factory=lambda completion=0.0, start_angle=0.0, center=None, wipe='clockwise', feather=0.0, box=None, **kw: dict(
             completion=completion, start_angle=start_angle, wipe=wipe, feather=feather, **_center_kw(center), **_box_kw(box), **kw))
    def _radial_wipe(g, img, p, ctx):
        end = _static_end(p)
        if end == 'skip':
            return img
        if end == 'gone':
            return _apply(g, img, 0.0)
        x, y = _coords(g, img, ctx)
        cx, cy = _center(p, ctx)
        c = _c01(g, p)
        k = {'clockwise': 1.0, 'counterclockwise': -1.0, 'both': 0.0}[p['wipe']]
        start = _o(g, 'MULTIPLY', p['start_angle'], math.pi / 180)
        mid = _o(g, 'ADD', start, _o(g, 'MULTIPLY', c, k * math.pi)) if k else start
        vx = _o(g, 'SUBTRACT', x, cx)                       # vector to the pixel, y UP
        vy = _o(g, 'SUBTRACT', cy, y)
        cm, sm = _o(g, 'COSINE', mid), _o(g, 'SINE', mid)
        rx = _o(g, 'SUBTRACT', _o(g, 'MULTIPLY', vx, cm), _o(g, 'MULTIPLY', vy, sm))     # rotated so that m points up
        ry = _o(g, 'ADD', _o(g, 'MULTIPLY', vy, cm), _o(g, 'MULTIPLY', vx, sm))
        rel = _o(g, 'ABSOLUTE', _o(g, 'ARCTAN2', rx, ry))  # 0 on the middle line, pi opposite
        r = _o(g, 'SQRT', _o(g, 'ADD', _o(g, 'MULTIPLY', vx, vx), _o(g, 'MULTIPLY', vy, vy)))
        w = _w(g, p)
        e = _edge(g, c, _o(g, 'MULTIPLY', r, math.pi), w)
        return _apply(g, img, _ramp(g, _o(g, 'SUBTRACT', _o(g, 'MULTIPLY', rel, r), e), w))

    # ------------------------------------------------------------ venetian blinds
    @reg('venetian_blinds', 'comp',
         [_P_completion(),
          fx.Param('direction', 0.0, 'deg', (None, None), 'AE Direction: direction each stripe is wiped in (Linear Wipe angle '
                   'convention): 0 = horizontal stripes erased upwards, 90 = vertical stripes erased left to right'),
          fx.Param('width', 10.0, 'px', (0.5, None), 'AE Width: stripe period'),
          _P_feather()] + _P_box(),
         'AE Venetian Blinds (Transition Completion, Direction, Width, Feather). u = (sin a, -cos a), s = p . u - s_min (stripes '
         'start at the box side the wipe starts from), period = width. Each stripe is a small linear wipe: the erased part of a '
         'stripe is centred at c width / 2 with half width h = c (width / 2 + w) - w / 2 (w = max(feather, 1)); '
         'q = ((s - c width / 2 + width / 2) mod width) - width / 2, alpha *= clamp((|q| - h) / w + 0.5). The fixed edge of each '
         'stripe drifts by at most w / 2 so that 0 % and 100 % are exact.',
         factory=lambda completion=0.0, direction=0.0, width=10.0, feather=0.0, box=None, **kw: dict(
             completion=completion, direction=direction, width=width, feather=feather, **_box_kw(box), **kw))
    def _venetian_blinds(g, img, p, ctx):
        end = _static_end(p)
        if end == 'skip':
            return img
        if end == 'gone':
            return _apply(g, img, 0.0)
        x, y = _coords(g, img, ctx)
        ux, uy = _dir(g, p['direction'])
        smin, _ = _span(g, _box(p, ctx), ux, uy)
        c, w, per = _c01(g, p), _w(g, p), p['width']
        half = _o(g, 'MULTIPLY', per, 0.5)
        s = _o(g, 'SUBTRACT', _proj(g, x, y, ux, uy), smin)
        q = _o(g, 'SUBTRACT', _fmod(g, _o(g, 'ADD', _o(g, 'SUBTRACT', s, _o(g, 'MULTIPLY', c, half)), half), per), half)
        h = _o(g, 'SUBTRACT', _o(g, 'MULTIPLY', c, _o(g, 'ADD', half, w)), _o(g, 'MULTIPLY', w, 0.5))
        return _apply(g, img, _ramp(g, _o(g, 'SUBTRACT', _o(g, 'ABSOLUTE', q), h), w))

    # ------------------------------------------------------------ iris wipe
    @reg('iris_wipe', 'comp',
         [_P_completion(),
          *_P_center('AE Iris Center'),
          _P_feather(),
          fx.Param('points', 0, '', (0, 64), 'AE Iris Points: 0 = a circle, 3 or more = a regular polygon (one vertex at 12 o\'clock '
                   'before rotation)', keyable=False, type='int'),
          fx.Param('rotation', 0.0, 'deg', (None, None), 'AE Rotation of the polygon, clockwise'),
          fx.Param('invert', 0, '', (0, 1), '0 = a hole opens from the centre (the layer vanishes inside, Resolve Iris); '
                   '1 = the layer stays visible inside a closing iris (AE Iris Wipe with a shrinking Outer Radius)',
                   keyable=False, type='int')] + _P_box(),
         'AE Iris Wipe / CC Radial ScaleWipe driven by completion. rho = distance to the centre (circle) or the polygon gauge '
         'r cos(t) / cos(pi / N) (t = angle to the nearest edge normal); R = the largest rho of the four box corners, '
         'w = max(feather, 1). invert 0: hole radius e = c (R + w) - w / 2, alpha *= clamp((rho - e) / w + 0.5). invert 1: '
         'visible radius e = (1 - c) (R + w) - w / 2, alpha *= clamp((e - rho) / w + 0.5). 100 % always reaches the farthest '
         'corner. fx.iris_wipe(completion, center=None, feather=0, points=0, rotation=0, invert=False, box=None).',
         factory=lambda completion=0.0, center=None, feather=0.0, points=0, rotation=0.0, invert=False, box=None, **kw: dict(
             completion=completion, feather=feather, points=points, rotation=rotation, invert=int(bool(invert)),
             **_center_kw(center), **_box_kw(box), **kw))
    def _iris_wipe(g, img, p, ctx):
        end = _static_end(p)
        if end == 'skip':
            return img
        if end == 'gone':
            return _apply(g, img, 0.0)
        n = int(p['points'])
        if 0 < n < 3:
            raise ValueError('fx.iris_wipe: points must be 0 (circle) or >= 3')
        x, y = _coords(g, img, ctx)
        cx, cy = _center(p, ctx)
        rot = _o(g, 'MULTIPLY', p['rotation'], math.pi / 180)

        def rho(px_, py_):
            vx = _o(g, 'SUBTRACT', px_, cx)
            vy = _o(g, 'SUBTRACT', cy, py_)
            r = _o(g, 'SQRT', _o(g, 'ADD', _o(g, 'MULTIPLY', vx, vx), _o(g, 'MULTIPLY', vy, vy)))
            if n == 0:
                return r
            seg = 2 * math.pi / n
            th = _o(g, 'SUBTRACT', _o(g, 'ARCTAN2', vx, vy), rot)          # clockwise from 12 o'clock
            t = _o(g, 'SUBTRACT', _fmod(g, th, seg), seg / 2)               # angle to the edge normal, -seg/2 .. seg/2
            return _o(g, 'MULTIPLY', r, _o(g, 'MULTIPLY', _o(g, 'COSINE', t), 1.0 / math.cos(math.pi / n)))
        bx, by, bw, bh = _box(p, ctx)
        far = None
        for qx, qy in ((bx, by), (bx + bw, by), (bx, by + bh), (bx + bw, by + bh)):
            v = rho(qx, qy)
            far = v if far is None else _o(g, 'MAXIMUM', far, v)
        c, w = _c01(g, p), _w(g, p)
        d = rho(x, y)
        if p['invert']:
            e = _edge(g, _o(g, 'SUBTRACT', 1.0, c), far, w)
            return _apply(g, img, _ramp(g, _o(g, 'SUBTRACT', e, d), w))
        e = _edge(g, c, far, w)
        return _apply(g, img, _ramp(g, _o(g, 'SUBTRACT', d, e), w))

    # ------------------------------------------------------------ block dissolve
    @reg('block_dissolve', 'comp',
         [_P_completion(),
          fx.Param('block_width', 10.0, 'px', (0.5, None), 'AE Block Width'),
          fx.Param('block_height', 10.0, 'px', (0.5, None), 'AE Block Height'),
          _P_feather(),
          fx.Param('soft_edges', 1, '', (0, 1), 'AE Soft Edges: 1 = the feather blurs the block edges, 0 = hard blocks '
                   '(feather ignored)', keyable=False, type='int'),
          fx.Param('seed', 0, '', (None, None), 'random order of the blocks (any whole number)', keyable=False, type='int')] + _P_box(),
         'AE Block Dissolve (Transition Completion, Block Width / Height, Feather, Soft Edges). Block (i, j) = floor((p - box '
         'corner) / block size); r = White Noise Texture (3D) at (i, j, seed), one value in 0..1 per block; the block is gone '
         'when r < c (1 + 1e-6): a fixed random order, monotone in c, deterministic per seed. With soft_edges and feather > 0 '
         'the 0/1 block mask is blurred (Gaussian, sigma = feather / 2.5, normalised at the frame border) before it multiplies '
         'the layer. The random order differs from AE (another hash).',
         factory=lambda completion=0.0, block_width=10.0, block_height=None, feather=0.0, soft_edges=True, seed=0, box=None,
         **kw: dict(completion=completion, block_width=block_width,
                    block_height=block_width if block_height is None else block_height, feather=feather,
                    soft_edges=int(bool(soft_edges)), seed=seed, **_box_kw(box), **kw))
    def _block_dissolve(g, img, p, ctx):
        end = _static_end(p)
        if end == 'skip':
            return img
        if end == 'gone':
            return _apply(g, img, 0.0)
        x, y = _coords(g, img, ctx)
        bx, by, _, _ = _box(p, ctx)
        i = _o(g, 'FLOOR', _o(g, 'DIVIDE', _o(g, 'SUBTRACT', x, bx), p['block_width']))
        j = _o(g, 'FLOOR', _o(g, 'DIVIDE', _o(g, 'SUBTRACT', y, by), p['block_height']))
        vec = g.node('ShaderNodeCombineXYZ', 'Block index')
        core.put(g.tree, vec.inputs[0], i)
        core.put(g.tree, vec.inputs[1], j)
        vec.inputs[2].default_value = float(p['seed'])
        wn = g.node('ShaderNodeTexWhiteNoise', 'Block order')
        wn.noise_dimensions = '3D'
        g.tree.links.new(vec.outputs[0], wn.inputs['Vector'])
        c = _o(g, 'MULTIPLY', _c01(g, p), 1.0 + 1e-6)
        vis = _o(g, 'SUBTRACT', 1.0, _o(g, 'LESS_THAN', wn.outputs['Value'], c))
        f = p['feather']
        if p['soft_edges'] and not (_num(f) and f <= 0):
            from . import blur
            one = _o(g, 'ADD', _o(g, 'MULTIPLY', vis, 0.0), 1.0)           # 1 in the frame's domain: the border normaliser
            m = g.join_color(vis, one, one, one)
            sigma = _o(g, 'DIVIDE', f, FEATHER_SIGMA_DIVISOR)
            m = blur.gaussian(g.tree, m, sigma) if _num(sigma) else blur.gaussian_calibrated(g.tree, m, sigma)
            sp = g.split_color(m)
            vis = _o(g, 'DIVIDE', sp[0], _o(g, 'MAXIMUM', sp[1], 1e-6), clamp=True)
        return _apply(g, img, vis)

    # ------------------------------------------------------------ gradient wipe
    @reg('gradient_wipe', 'comp',
         [_P_completion(),
          fx.Param('softness', 0.0, '%', (0.0, 100.0), 'AE Transition Softness, percent of the luminance range'),
          fx.Param('gradient', 'linear', '', (None, None), "AE Gradient Layer: 'linear' (built-in ramp along angle), 'radial' "
                   "(0 at the centre, 1 at the farthest box corner), the name of an image in the .blend, or a PNG path; "
                   "fx.gradient_wipe also takes a numpy array (H, W[, C])", keyable=False, type='data', normalize=_norm_gradient),
          fx.Param('angle', 90.0, 'deg', (None, None), "direction of the built-in 'linear' gradient (dark -> light), Linear Wipe "
                   "convention: 90 = dark on the left"),
          *_P_center('centre of the radial gradient'),
          fx.Param('invert', 0, '', (0, 1), 'AE Invert Gradient: 1 = L -> 1 - L (light parts go first)', keyable=False, type='int')]
         + _P_box(),
         'AE Gradient Wipe (Transition Completion, Transition Softness, Gradient Layer, Invert Gradient). L = luminance of the '
         'gradient (.2126 R + .7152 G + .0722 B of its code values times its alpha; an image of another size is stretched to the '
         'frame, bilinear), s = softness / 100 (at least 1e-4); alpha *= clamp((L - c (1 + s) + s) / s): pixels darker than c '
         'vanish first, s = 0 is a hard threshold. For a layer as the gradient use wipes.gradient_wipe_layer.',
         factory=lambda completion=0.0, softness=0.0, gradient='linear', angle=90.0, center=None, invert=False, box=None, **kw: dict(
             completion=completion, softness=softness, gradient=_gradient_name(gradient), angle=angle,
             invert=int(bool(invert)), **_center_kw(center), **_box_kw(box), **kw))
    def _gradient_wipe(g, img, p, ctx):
        end = _static_end(p)
        if end == 'skip':
            return img
        if end == 'gone':
            return _apply(g, img, 0.0)
        kind = p['gradient']
        if kind == 'linear':
            x, y = _coords(g, img, ctx)
            ux, uy = _dir(g, p['angle'])
            smin, d = _span(g, _box(p, ctx), ux, uy)
            lum = _o(g, 'DIVIDE', _o(g, 'SUBTRACT', _proj(g, x, y, ux, uy), smin), _o(g, 'MAXIMUM', d, 1e-6), clamp=True)
        elif kind == 'radial':
            x, y = _coords(g, img, ctx)
            cx, cy = _center(p, ctx)
            bx, by, bw, bh = _box(p, ctx)

            def dist(px_, py_):
                dx, dy = _o(g, 'SUBTRACT', px_, cx), _o(g, 'SUBTRACT', py_, cy)
                return _o(g, 'SQRT', _o(g, 'ADD', _o(g, 'MULTIPLY', dx, dx), _o(g, 'MULTIPLY', dy, dy)))
            far = None
            for qx, qy in ((bx, by), (bx + bw, by), (bx, by + bh), (bx + bw, by + bh)):
                v = dist(qx, qy)
                far = v if far is None else _o(g, 'MAXIMUM', far, v)
            lum = _o(g, 'DIVIDE', dist(x, y), _o(g, 'MAXIMUM', far, 1e-6), clamp=True)
        else:
            im = _resolve_image(kind)
            n = g.node('CompositorNodeImage', f'Gradient: {im.name}')
            n.image = im
            col = n.outputs[0]
            if tuple(im.size) != (ctx.width, ctx.height):
                sc = g.node('CompositorNodeScale', 'Gradient to frame size')
                sc.inputs['Type'].default_value = 'Absolute'
                sc.inputs['X'].default_value, sc.inputs['Y'].default_value = float(ctx.width), float(ctx.height)
                sc.inputs['Interpolation'].default_value = 'Bilinear'
                for nm in ('Extension X', 'Extension Y'):          # no transparent fringe at the border
                    if nm in sc.inputs:
                        sc.inputs[nm].default_value = 'Extend'
                core.put(g.tree, sc.inputs[0], col)
                col = sc.outputs[0]
            r, gg, b, a = g.split_color(col)
            lum = _o(g, 'ADD', _o(g, 'MULTIPLY', r, .2126), _o(g, 'ADD', _o(g, 'MULTIPLY', gg, .7152), _o(g, 'MULTIPLY', b, .0722)))
            lum = _o(g, 'MULTIPLY', lum, a)
            # the image node sits at the compositor origin in its own domain: resample onto the layer's frame (see fx._realize)
            zero = _o(g, 'MULTIPLY', g.split_color(img)[3], 0.0)
            lum = _o(g, 'ADD', zero, lum)
        if p['invert']:
            lum = _o(g, 'SUBTRACT', 1.0, lum)
        return _apply(g, img, _soft_threshold(g, lum, _c01(g, p), p['softness']))

    # ------------------------------------------------------------ gradient wipe from a layer (shader stage, on the gradient layer)
    @reg('gradient_wipe_matte', 'shader',
         [_P_completion(),
          fx.Param('softness', 0.0, '%', (0.0, 100.0), 'AE Transition Softness, percent'),
          fx.Param('invert', 0, '', (0, 1), 'AE Invert Gradient', keyable=False, type='int')],
         'Turns a gradient layer into the luma matte of an AE Gradient Wipe: grey v = clamp((L - c (1 + s) + s) / s) with '
         'L = .2126 R + .7152 G + .0722 B of the straight colour (1 - L with invert); alpha unchanged. Used by '
         'wipes.gradient_wipe_layer together with core.matte(target, gradient_layer, "luma").')
    def _gradient_wipe_matte(m, px, p):
        r, g_, b, a = px
        lum = m('MULTIPLY_ADD', r, .2126, m('MULTIPLY_ADD', g_, .7152, m('MULTIPLY', b, .0722)))
        if not (isinstance(p['invert'], (int, float)) and p['invert'] == 0):
            lum = m('MULTIPLY_ADD', p['invert'], m('MULTIPLY_ADD', lum, -2.0, 1.0), lum)   # a socket in the material: L + i (1 - 2 L)
        c = m('MULTIPLY', p['completion'], 0.01, clamp=True)
        s = m('MAXIMUM', m('MULTIPLY', p['softness'], 0.01), 1e-4)
        v = m('DIVIDE', m('ADD', m('SUBTRACT', lum, m('MULTIPLY', c, m('ADD', s, 1.0))), s), s, clamp=True)
        return (v, v, v, a)


def _soft_threshold(g, lum, c, softness):
    """clamp((L - c (1 + s) + s) / s), s = max(softness / 100, 1e-4)."""
    s = _o(g, 'MAXIMUM', _o(g, 'MULTIPLY', softness, 0.01), 1e-4)
    t = _o(g, 'ADD', _o(g, 'SUBTRACT', lum, _o(g, 'MULTIPLY', c, _o(g, 'ADD', s, 1.0))), s)
    return _o(g, 'DIVIDE', t, s, clamp=True)


IDS = ('linear_wipe', 'radial_wipe', 'venetian_blinds', 'iris_wipe', 'block_dissolve', 'gradient_wipe', 'gradient_wipe_matte')

if not all(i in fx.registry() for i in IDS):
    _register_all()


# ---------------------------------------------------------------- helper for a layer as the gradient

def gradient_wipe_layer(target, gradient_layer, completion=0.0, softness=0.0, invert=False):
    """AE Gradient Wipe with another layer (or group) as the Gradient Layer.

    Appends `fx.gradient_wipe_matte(completion, softness, invert)` to `gradient_layer`'s stack and makes it the luma track
    matte of `target` (`core.matte(target, gradient_layer, 'luma')`, the gradient layer itself is not drawn). The gradient
    layer's luminance as rendered (its own transform, effects, opacity) decides the order. Returns the `fx.Handle` of the
    matte effect: key the wipe with ``h.key('completion', value, frame, curve=None)``. A target has one track matte only."""
    fx.add(gradient_layer, fx.gradient_wipe_matte(completion, softness, int(bool(invert))))
    core.matte(target, gradient_layer, 'luma')
    return fx.of(gradient_layer)[-1]
