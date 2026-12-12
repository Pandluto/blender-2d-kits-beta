# SPDX-License-Identifier: GPL-3.0-or-later
"""blender2dkits.distortfx - ready-made distortion effects (comp stage) on native compositor nodes.

    from blender2dkits import core, fx, distortfx          # importing distortfx registers the effects
    L = core.image_layer("hero", path, rect, effects=[fx.wave_warp("sine", height=12, width=80)])
    fx.add(L, fx.bulge(center=(960, 540), radius=200, height=0.8))
    fx.of(L)[1].key("height", 0.0, 1, curve="ease-out"); fx.of(L)[1].key("height", 0.8, 20)

| id                    | replaces                                                      | native nodes                                   |
|-----------------------|---------------------------------------------------------------|------------------------------------------------|
| `turbulent_displace`  | AE Turbulent Displace, Fusion Displace + Fast Noise            | Noise Texture (4D) -> Displace                 |
| `corner_pin`          | AE Corner Pin / CC Power Pin, Fusion Corner Positioner         | Corner Pin                                     |
| `optics_compensation` | AE Optics Compensation (FOV model, View Center)                | Image Coordinates + Math -> Map UV             |
| `lens_distortion`     | Resolve Lens Distortion, Fusion Lens Distort                   | Lens Distortion                                |
| `wave_warp`           | AE Wave Warp                                                   | Image Coordinates + Scene Time + Math -> Map UV |
| `bulge`               | AE Bulge, CC Lens (approx.)                                    | Image Coordinates + Math -> Map UV             |
| `scan_jitter`         | Horizontal scanline band glitch (`blender2dkits.scan_jitter`)  | Image Coordinates + Noise 4D -> Displace       |
| `polar_coordinates`   | AE Polar Coordinates (Rect to Polar / Polar to Rect)           | Image Coordinates + Math (ARCTAN2) -> Map UV    |
| `mirror`              | AE Mirror                                                      | Image Coordinates + Math -> Map UV             |
| `ripple`              | AE Ripple (radial, travelling)                                 | Image Coordinates + Scene Time + Math -> Map UV |
| `spherize`            | AE Spherize (+ Photoshop-style amount, < 0 pinches)            | Image Coordinates + Math (ARCSINE) -> Map UV    |
| `magnify`             | AE Magnify (circle / square, feather, opacity)                 | Image Coordinates + Math -> Map UV, per-channel mix |

Conventions (as in the rest of the kit): positions in frame px, origin top left, y DOWN; angles in degrees; every number
is a keyable parameter except the mode switches (`displacement`, `orientation`, `reverse`, `fit`, `wave_type`, `conversion`,
`shape`). Sampling is bilinear; outside the frame reads transparent black. Formulas and measured facts: ``docs/reference/effects_2d/distortfx.md``.

Measured node facts this module relies on (Blender 5.3.0, tests/distortfx):
- Map UV samples ``input(UV * size - 0.5)`` in pixel-index space; UV = (X / W, 1 - Y / H) with X, Y the screen position of a
  pixel centre is the exact identity. UV.z multiplies the result (it is an alpha mask): 1 = keep, 0 = transparent.
- Displace moves the CONTENT along its vector (px, +y up).
- Corner Pin corners are normalised to the frame's pixel EDGES, y up: screen px (x, y) -> (x / W, 1 - y / H).
- Lens Distortion: a pixel at per-axis normalised radius rho_s (x by W/2, y by H/2) appears at
  rho_o = (1 + d) rho_s / (1 + d rho_s^2) (edge midpoints fixed); the lens centre is the centre of the node's input domain
  (a Translate or Scale before it does not move it).
- Scene Time 'Seconds' = frame / fps.
"""
from __future__ import annotations

import math

import bpy

from . import core, fx
from .fx import Param, register, _screen_xy

IDS = ('turbulent_displace', 'corner_pin', 'optics_compensation', 'lens_distortion', 'wave_warp', 'bulge', 'scan_jitter',
       'polar_coordinates', 'mirror', 'ripple', 'spherize', 'magnify')

TURB_GAIN = 4.0
"""turbulent_displace: displacement = clamp((noise - 0.5) * TURB_GAIN, -1, 1) * amount. Blender's normalised fBM noise at
complexity 1 has |noise - 0.5| <= 0.24 on 99 % of the pixels (measured), so 4 makes the largest displacements reach about
`amount`. A GUESS for AE's scale (AE's own numbers are not public); the clamp keeps every displacement within +-amount."""
GRAD_GAIN = 1.4
"""turbulent_displace 'bulge' / 'twist': displacement = clamp(gradient * GRAD_GAIN, -1, 1) * amount per axis, gradient of
the noise (0..1 value) per noise cell. Measured: |gradient| <= 0.7 on 99 % of the pixels, so 1.4 brings the largest
displacements to about `amount`. A GUESS for AE's scale."""
BULGE_GAIN = 0.5
"""bulge: centre strength a = clamp(height * BULGE_GAIN, -1.2, 0.95); the centre magnification is 1 / (1 - a)
(height 1 -> 2x). A GUESS for AE's Bulge Height scale. The clamp keeps the mapping one-to-one (no fold-over)."""

_DISPLACEMENT = {'turbulent': 0, 'bulge': 1, 'twist': 2, 'horizontal': 3, 'vertical': 4}
_ORIENTATION = {'horizontal': 0, 'vertical': 1, 'diagonal': 2}
_WAVE = {'sine': 0, 'square': 1, 'triangle': 2, 'sawtooth': 3}
_DECORR = (37.13, 17.71)          # noise-space offset of the second (y) noise of 'turbulent': decorrelates dx and dy


# ---------------------------------------------------------------- small helpers

def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


_FOLD = fx._PY | {'LESS_THAN': lambda a, b: float(a < b), 'ARCTAN2': math.atan2,
                  'TANGENT': math.tan, 'ARCTANGENT': math.atan, 'SQRT': lambda a: math.sqrt(a) if a > 0 else 0.0,
                  'ABSOLUTE': abs, 'FRACT': lambda a: a - math.floor(a), 'SIGN': lambda a: float((a > 0) - (a < 0)),
                  'ARCSINE': lambda a: math.asin(min(max(a, -1.0), 1.0))}


class _Ar:
    """Math over numbers or float sockets: numbers are folded in Python (no node), sockets get a Math node."""

    def __init__(self, g):
        self.g = g

    def __call__(self, kind, a, b=None):
        if _num(a) and (b is None or _num(b)):
            return float(_FOLD[kind](a) if b is None else _FOLD[kind](a, b))
        return self.g.op(kind, a, b)

    def add(self, a, b):
        if _num(b) and b == 0:
            return a
        if _num(a) and a == 0:
            return b
        return self('ADD', a, b)

    def sub(self, a, b):
        return a if (_num(b) and b == 0) else self('SUBTRACT', a, b)

    def mul(self, a, b):
        if _num(b) and b == 1:
            return a
        if _num(a) and a == 1:
            return b
        if (_num(a) and a == 0) or (_num(b) and b == 0):
            return 0.0
        return self('MULTIPLY', a, b)

    def div(self, a, b):
        return self.mul(a, 1.0 / b) if (_num(b) and b) else self('DIVIDE', a, b)

    def clamp(self, x, lo, hi):
        return self('MINIMUM', self('MAXIMUM', x, lo), hi)


def _static_zero(*vals):
    return all(_num(v) and v == 0 for v in vals)


def _comp_group(name, version, params, build):
    """Cached, versioned CompositorNodeTree group (Image in/out + float params, usable as strip modifier / scene effect)."""
    grp = bpy.data.node_groups.get(name)
    if grp is not None:
        if grp.get('k2d_version') == version:
            return grp
        grp.name = name + '.old'
    grp = bpy.data.node_groups.new(name, 'CompositorNodeTree')
    grp['k2d_version'] = version
    if hasattr(grp, 'is_strip_modifier'):
        grp.is_strip_modifier = True
    if hasattr(grp, 'allow_usage_in_scene_compositor_effect'):
        grp.allow_usage_in_scene_compositor_effect = True
    it = grp.interface
    img_in = it.new_socket(name='Image', in_out='INPUT', socket_type='NodeSocketColor')
    img_in.default_value = (0.0, 0.0, 0.0, 1.0)
    for nm, default, lo, hi in params:
        s = it.new_socket(name=nm, in_out='INPUT', socket_type='NodeSocketFloat')
        s.default_value = float(default)
        if lo is not None:
            s.min_value = float(lo)
        if hi is not None:
            s.max_value = float(hi)
    it.new_socket(name='Image', in_out='OUTPUT', socket_type='NodeSocketColor')
    g = core.Graph(grp)
    gi, go = g.node('NodeGroupInput'), g.node('NodeGroupOutput')
    out = build(g, gi.outputs['Image'], gi.outputs)
    core.put(grp, go.inputs['Image'], out)
    g.arrange()
    return grp


def _frame_size():
    """Current scene's render size (used only for defaults that depend on the frame: centre, corner pins)."""
    r = bpy.context.scene.render
    return int(r.resolution_x), int(r.resolution_y)


def _map_uv(g, img, sx, sy, W, H, mask=1.0, label='Warp (Map UV)', edge=0):
    """Map UV node: output pixel = input sampled (bilinear) at screen position (sx, sy) px, y down. `mask` -> UV.z
    (1 keep, 0 transparent). `edge`: 0 clip (transparent outside the frame), 1 extend, 2 repeat (`fx.edge_param`)."""
    ar = _Ar(g)
    cz = g.node('ShaderNodeCombineXYZ', 'UV (x / W, 1 - y / H, mask)')
    core.put(g.tree, cz.inputs[0], ar.mul(sx, 1.0 / W))
    core.put(g.tree, cz.inputs[1], ar.sub(1.0, ar.mul(sy, 1.0 / H)))
    core.put(g.tree, cz.inputs[2], mask)
    mu = g.node('CompositorNodeMapUV', label)
    core.put(g.tree, mu.inputs[0], img)
    g.tree.links.new(cz.outputs[0], mu.inputs['UV'])
    mu.inputs['Interpolation'].default_value = 'Bilinear'
    fx.set_edge(mu, edge)
    return mu.outputs[0]


def _enum(table, what):
    def norm(v):
        if isinstance(v, str):
            if v.lower() not in table:
                raise ValueError(f'{what} must be one of {sorted(table, key=table.get)} (got {v!r})')
            return table[v.lower()]
        return v
    return norm


def _pair(v, what):
    try:
        x, y = v
        return float(x), float(y)
    except (TypeError, ValueError):
        raise ValueError(f'{what} must be an (x, y) pair of numbers (got {v!r})') from None


# ---------------------------------------------------------------- turbulent_displace

def _turb_factory(amount=50.0, size=100.0, offset=(0.0, 0.0), complexity=1.0, evolution=0.0, displacement='turbulent',
                  edge='clip', **kw):
    ox, oy = _pair(offset, 'offset')
    d = dict(amount=amount, size=size, offset_x=ox, offset_y=oy, complexity=complexity, evolution=evolution,
             displacement=_enum(_DISPLACEMENT, 'displacement')(displacement), edge=fx.edge_mode(edge))
    d.update(kw)
    return d


SEED_W = 101.7
"""turbulent_displace: the integer `seed` moves the noise field by seed * SEED_W along the 4th (W) axis, a different, unrelated field
per seed; seed 0 is the unmoved field."""


def _noise(g, vx, vy, w, detail, label, roughness=0.5, lacunarity=2.0):
    n = fx._fbm_node(g, label)
    core.put(g.tree, n.inputs['Lacunarity'], lacunarity)
    core.put(g.tree, n.inputs['Roughness'], roughness)
    core.put(g.tree, n.inputs['Vector'], g._xyz(vx, vy))
    core.put(g.tree, n.inputs['W'], w)
    core.put(g.tree, n.inputs['Detail'], detail)
    return n.outputs['Factor']


@register('turbulent_displace', 'comp',
          [Param('amount', 50.0, 'px', (0.0, None), 'largest displacement in px (AE Amount); 0 = off'),
           Param('size', 100.0, 'px', (0.01, None), 'noise feature size in px (AE Size): one noise cell = size px'),
           Param('offset_x', 0.0, 'px', (None, None), 'shift of the noise field, px right (AE Offset (Turbulence) minus the layer centre)'),
           Param('offset_y', 0.0, 'px', (None, None), 'shift of the noise field, px down'),
           Param('complexity', 1.0, '', (1.0, 16.0), 'AE Complexity: noise octaves; Noise Texture Detail = complexity - 1'),
           Param('evolution', 0.0, 'deg', (None, None), 'AE Evolution: the 4th noise coordinate W = evolution / 360 (key it to animate)'),
           Param('displacement', 0, '', (0, 4), "0 'turbulent' (two noises -> dx, dy), 1 'bulge' (away from noise peaks), 2 'twist' "
                 "(around noise peaks), 3 'horizontal', 4 'vertical'", keyable=False, type='int'),
           fx.edge_param(),
           Param('seed', 0, '', (None, None), 'integer seed: a different noise field per value (0 = the default field)', keyable=False, type='int'),
           Param('roughness', 0.5, '', (0.0, 1.0), 'fBM roughness (gain of each octave); only matters with complexity > 1'),
           Param('lacunarity', 2.0, '', (0.5, 16.0), 'fBM lacunarity (frequency step of each octave); only matters with complexity > 1')],
          'AE Turbulent Displace: the layer is displaced by fBM noise (Noise Texture 4D, FBM, normalised) evaluated on '
          'q = (x - offset_x, y - offset_y) / size, W = evolution / 360, Detail = complexity - 1. turbulent: content moves by '
          'd = clamp((n - 0.5) * TURB_GAIN, -1, 1) * amount per axis (two decorrelated noises); bulge / twist: by -grad n / its '
          'perpendicular, clamp(. * GRAD_GAIN, -1, 1) * amount; horizontal / vertical: one axis only. Displace node, bilinear, '
          'transparent outside the frame (edge="extend" / "repeat" for the other two). seed / roughness / lacunarity shape the noise field.',
          factory=_turb_factory)
def _turbulent_displace_fx(g, img, p, ctx):
    amount, size, mode = p['amount'], p['size'], p['displacement']
    if _static_zero(amount):
        return img
    ar = _Ar(g)
    X, Y = _screen_xy(g, img, ctx.height)
    inv = ar.div(1.0, ar('MAXIMUM', size, 1e-3))
    qx = ar.mul(ar.sub(X, p['offset_x']), inv)
    qy = ar.mul(ar.sub(Y, p['offset_y']), inv)
    w = ar.add(ar.mul(p['evolution'], 1.0 / 360.0), p['seed'] * SEED_W)
    detail = ar.sub(p['complexity'], 1.0)
    rl = {'roughness': p['roughness'], 'lacunarity': p['lacunarity']}

    def signed(v, gain):                                  # clamp(v * gain, -1, 1) * amount, one clamped Math node
        t = g.clamp01(ar.add(ar.mul(v, 0.5 * gain), 0.5))
        return ar.mul(ar.sub(ar.mul(t, 2.0), 1.0), amount)

    if mode in (0, 3, 4):
        dx = dy = 0.0
        if mode in (0, 3):
            dx = signed(ar.sub(_noise(g, qx, qy, w, detail, 'Turbulence x', **rl), 0.5), TURB_GAIN)
        if mode in (0, 4):
            ny = _noise(g, ar.add(qx, _DECORR[0]), ar.add(qy, _DECORR[1]), w, detail, 'Turbulence y', **rl) if mode == 0 else \
                _noise(g, qx, qy, w, detail, 'Turbulence y', **rl)
            dy = signed(ar.sub(ny, 0.5), TURB_GAIN)
    else:
        e = 0.02                                          # finite-difference step in noise cells
        n0 = _noise(g, qx, qy, w, detail, 'Turbulence', **rl)
        gx = ar.mul(ar.sub(_noise(g, ar.add(qx, e), qy, w, detail, 'Turbulence +x', **rl), n0), 1.0 / e)
        gy = ar.mul(ar.sub(_noise(g, qx, ar.add(qy, e), w, detail, 'Turbulence +y', **rl), n0), 1.0 / e)
        if mode == 1:                                     # bulge: content flows downhill, away from the peaks (magnifies them)
            dx, dy = signed(ar.mul(gx, -1.0), GRAD_GAIN), signed(ar.mul(gy, -1.0), GRAD_GAIN)
        else:                                             # twist: along the contour lines, around the peaks
            dx, dy = signed(ar.mul(gy, -1.0), GRAD_GAIN), signed(gx, GRAD_GAIN)
    n = g.node('CompositorNodeDisplace', 'Turbulent displace')
    core.put(g.tree, n.inputs[0], img)
    core.put(g.tree, n.inputs['Displacement'], g._xyz(dx, ar.mul(dy, -1.0)))   # Displace: content moves along (dx, dy_up)
    n.inputs['Interpolation'].default_value = 'Bilinear'
    fx.set_edge(n, p['edge'])
    return n.outputs[0]


# ---------------------------------------------------------------- corner_pin

_CORNERS = (('ul', 'upper left'), ('ur', 'upper right'), ('ll', 'lower left'), ('lr', 'lower right'))


def _pin_factory(upper_left=None, upper_right=None, lower_left=None, lower_right=None, source=None, edge='clip', **kw):
    if source is None:
        W, H = _frame_size()
        source = (0.0, 0.0, float(W), float(H))
    try:
        sx, sy, sw, sh = (float(v) for v in source)
    except (TypeError, ValueError):
        raise ValueError(f'source must be a rect (x, y, w, h) in frame px (got {source!r})') from None
    rest = {'ul': (sx, sy), 'ur': (sx + sw, sy), 'll': (sx, sy + sh), 'lr': (sx + sw, sy + sh)}
    given = {'ul': upper_left, 'ur': upper_right, 'll': lower_left, 'lr': lower_right}
    d = {}
    for k, nm in _CORNERS:
        x, y = rest[k] if given[k] is None else _pair(given[k], nm.replace(' ', '_'))
        d[f'{k}_x'], d[f'{k}_y'] = x, y
    d.update(src_x=sx, src_y=sy, src_w=sw, src_h=sh, edge=fx.edge_mode(edge))
    d.update(kw)
    return d


def _homography(ar, q):
    """Heckbert's unit square -> quad map. q = [(x0, y0) at (0,0), (x1, y1) at (1,0), (x2, y2) at (1,1), (x3, y3) at (0,1)].
    Returns (a, b, c, d, e, f, gg, hh): (u, v) -> ((a u + b v + c) / w, (d u + e v + f) / w), w = gg u + hh v + 1."""
    (x0, y0), (x1, y1), (x2, y2), (x3, y3) = q
    dx1, dx2 = ar.sub(x1, x2), ar.sub(x3, x2)
    dy1, dy2 = ar.sub(y1, y2), ar.sub(y3, y2)
    dx3 = ar.add(ar.sub(x0, x1), ar.sub(x2, x3))
    dy3 = ar.add(ar.sub(y0, y1), ar.sub(y2, y3))
    den = ar.sub(ar.mul(dx1, dy2), ar.mul(dx2, dy1))
    gg = ar('DIVIDE', ar.sub(ar.mul(dx3, dy2), ar.mul(dx2, dy3)), den)
    hh = ar('DIVIDE', ar.sub(ar.mul(dx1, dy3), ar.mul(dx3, dy1)), den)
    a = ar.add(ar.sub(x1, x0), ar.mul(gg, x1))
    b = ar.add(ar.sub(x3, x0), ar.mul(hh, x3))
    d = ar.add(ar.sub(y1, y0), ar.mul(gg, y1))
    e = ar.add(ar.sub(y3, y0), ar.mul(hh, y3))
    return a, b, x0, d, e, y0, gg, hh


@register('corner_pin', 'comp',
          [Param(f'{k}_{ax}', 0.0, 'px', (None, None), f'{nm} pin, {"x (right)" if ax == "x" else "y (down)"}, frame px')
           for k, nm in _CORNERS for ax in ('x', 'y')]
          + [Param('src_x', 0.0, 'px', (None, None), 'left of the source rect whose corners are pinned (default: the frame)'),
             Param('src_y', 0.0, 'px', (None, None), 'top of the source rect'),
             Param('src_w', 1920.0, 'px', (None, None), 'width of the source rect (default: the scene frame width)',
                   default_fn=fx.scene_default('w')),
             Param('src_h', 1080.0, 'px', (None, None), 'height of the source rect (default: the scene frame height)',
                   default_fn=fx.scene_default('h')),
             fx.edge_param()],
          'AE Corner Pin: projective warp that moves the four corners of the source rect (default the whole frame; pass the '
          "layer's rect to pin a smaller layer's corners like AE) to the four pins (frame px, y down). The homography source "
          '-> pins is solved in nodes (Heckbert), applied to the frame corners and fed to the native Corner Pin node (corners '
          'normalised to the frame edges, y up). fx.corner_pin(upper_left, upper_right, lower_left, lower_right, source=(x, y, w, h)); '
          'an omitted corner stays where it is. Bilinear, transparent outside the quad (edge="extend" / "repeat" smears or tiles the frame past it).',
          factory=_pin_factory)
def _corner_pin_fx(g, img, p, ctx):
    W, H = float(ctx.width), float(ctx.height)
    ar = _Ar(g)
    sx, sy, sw, sh = p['src_x'], p['src_y'], p['src_w'], p['src_h']
    pins = [(p['ul_x'], p['ul_y']), (p['ur_x'], p['ur_y']), (p['lr_x'], p['lr_y']), (p['ll_x'], p['ll_y'])]
    if all(_num(v) for xy in pins for v in xy) and all(_num(v) for v in (sx, sy, sw, sh)):
        rest = [(sx, sy), (sx + sw, sy), (sx + sw, sy + sh), (sx, sy + sh)]
        if pins == rest:
            return img                                    # every pin on its own corner: identity
    a, b, c, d, e, f, gg, hh = _homography(ar, pins)
    iw, ih = ar.div(1.0, sw), ar.div(1.0, sh)
    n = g.node('CompositorNodeCornerPin', 'Corner pin')
    core.put(g.tree, n.inputs[0], img)
    for name, (X, Y) in (('Upper Left', (0.0, 0.0)), ('Upper Right', (W, 0.0)), ('Lower Left', (0.0, H)), ('Lower Right', (W, H))):
        u = ar.mul(ar.sub(X, sx), iw)                     # the frame corner in the source rect's unit coordinates
        v = ar.mul(ar.sub(Y, sy), ih)
        w = ar.add(ar.add(ar.mul(gg, u), ar.mul(hh, v)), 1.0)
        px = ar('DIVIDE', ar.add(ar.add(ar.mul(a, u), ar.mul(b, v)), c), w)
        py = ar('DIVIDE', ar.add(ar.add(ar.mul(d, u), ar.mul(e, v)), f), w)
        nx, ny = ar.mul(px, 1.0 / W), ar.sub(1.0, ar.mul(py, 1.0 / H))
        if _num(nx) and _num(ny):
            n.inputs[name].default_value = (nx, ny)
        else:
            core.put(g.tree, n.inputs[name], g._xyz(nx, ny))
    n.inputs['Interpolation'].default_value = 'Bilinear'
    fx.set_edge(n, p['edge'])
    return n.outputs[0]


# ---------------------------------------------------------------- optics_compensation (Map UV) and lens_distortion (Lens Distortion node)

def _optics_factory(fov=0.0, reverse=False, center=None, orientation='horizontal', chromatic=0.0, channels='rb', edge='clip', **kw):
    if center is None:
        W, H = _frame_size()
        center = (W / 2.0, H / 2.0)
    cx, cy = _pair(center, 'center')
    d = dict(fov=fov, reverse=int(bool(reverse)) if isinstance(reverse, bool) else reverse, center_x=cx, center_y=cy,
             orientation=_enum(_ORIENTATION, 'orientation')(orientation), chromatic=chromatic,
             channels=fx.channel_pair(channels), edge=fx.edge_mode(edge))
    d.update(kw)
    return d


@register('optics_compensation', 'comp',
          [Param('fov', 0.0, 'deg', (0.0, 179.0), 'AE Field Of View (FOV), degrees; 0 = off'),
           Param('reverse', 0, '', (0, 1), 'AE Reverse Lens Distortion: 0 = barrel / fisheye (centre bulges), 1 = pincushion (undistort)',
                 keyable=False, type='int'),
           Param('center_x', 960.0, 'px', (None, None), 'AE View Center x, frame px (default the frame centre)',
                 default_fn=fx.scene_default('w', 0.5)),
           Param('center_y', 540.0, 'px', (None, None), 'AE View Center y, frame px (y down; default the frame centre)',
                 default_fn=fx.scene_default('h', 0.5)),
           Param('orientation', 0, '', (0, 2), "AE FOV Orientation: 0 'horizontal' (R0 = W / 2), 1 'vertical' (H / 2), 2 'diagonal'",
                 keyable=False, type='int'),
           Param('chromatic', 0.0, 'px', (None, None), 'lens fringe: the first channel of `channels` (red) samples this many px further '
                 'out, the second (blue) further in, at radius R0 (scales with the radius); 0 = off'),
           Param('channels', 0, '', (0, 5), "which two channels fringe: 0 'rb' (default), 1 'br', 2 'rg', 3 'gr', 4 'gb', 5 'bg'; "
                 "the effect also takes the names", keyable=False, type='int'),
           fx.edge_param()],
          'AE Optics Compensation as a Map UV warp about the View Center, circular, radius normalised by R0 (the FOV '
          'orientation): rho = |p - c| / R0, t = fov / 2. reverse 0 (barrel): the pixel at rho shows the source at '
          'rho_s = tan(rho t) / tan t (transparent where rho t >= 90 deg); reverse 1: rho_s = atan(rho tan t) / t. Edge '
          'points at rho = 1 stay fixed, the centre is scaled by tan t / t (or its inverse). The rectilinear <-> equidistant '
          'model is a GUESS for AE (no public spec). chromatic: per-channel radius offset, three Map UV nodes; channels picks which two '
          'channels it splits. Pixels past the lens limit stay transparent whatever the edge (the mask), edge only changes the frame border.',
          factory=_optics_factory)
def _optics_compensation_fx(g, img, p, ctx):
    fov, rev, ch = p['fov'], p['reverse'], p['chromatic']
    if _static_zero(fov) and _static_zero(ch):
        return img
    W, H = float(ctx.width), float(ctx.height)
    R0 = {0: W / 2.0, 1: H / 2.0, 2: math.hypot(W, H) / 2.0}[p['orientation']]
    ar = _Ar(g)
    X, Y = _screen_xy(g, img, H)
    dx, dy = ar.sub(X, p['center_x']), ar.sub(Y, p['center_y'])
    rho = ar.mul(ar('SQRT', ar.add(ar.mul(dx, dx), ar.mul(dy, dy))), 1.0 / R0)
    t = ar('MAXIMUM', ar.mul(fov, math.pi / 360.0), 1e-4)   # half angle, guarded so fov 0 (keyed) is the identity
    T = ar('TANGENT', t)
    mask = 1.0
    if rev == 0:
        rt = ar.mul(rho, t)
        rs = ar.div(ar('TANGENT', rt), T)
        mask = ar('LESS_THAN', rt, math.pi / 2 - 1e-3)
    else:
        rs = ar.div(ar('ARCTANGENT', ar.mul(rho, T)), t)
    ratio = ar.div(rs, ar('MAXIMUM', rho, 1e-6))

    def warped(k, label):
        r = ratio if k == 0 else ar.mul(ratio, ar.add(1.0, ar.mul(ch, k / R0)))
        return _map_uv(g, img, ar.add(p['center_x'], ar.mul(dx, r)), ar.add(p['center_y'], ar.mul(dy, r)), W, H, mask, label, p['edge'])
    if _static_zero(ch):
        return warped(0, 'Optics compensation (Map UV)')
    first, second = ('rgb'.index(c) for c in fx.CHANNEL_PAIRS[p['channels']])
    ks = [0, 0, 0]
    ks[first], ks[second] = 1, -1                          # the first channel samples further out, the second further in
    names = ('red', 'green', 'blue')
    red, green, blue = (g.split_color(warped(k, f'Optics compensation {nm} (Map UV)')) for k, nm in zip(ks, names))
    alpha = g.op('MAXIMUM', g.op('MAXIMUM', red[3], green[3]), blue[3])
    return g.join_color(red[0], green[1], blue[2], alpha)


@register('lens_distortion', 'comp',
          [Param('distortion', 0.0, '', (-0.999, 1.0), 'Lens Distortion node Distortion: > 0 barrel (centre magnified 1 + d), < 0 pincushion'),
           Param('chromatic', 0.0, '', (0.0, 1.0), 'Lens Distortion node Dispersion: red / blue distortion = d +- chromatic (fringe)'),
           Param('fit', 0, '', (0, 1), 'Lens Distortion node Fit: 1 scales the result so no transparent corners show', keyable=False, type='int')],
          'Resolve Lens Distortion / Fusion Lens Distort on the native Lens Distortion node (Radial), frame-centred. Measured: a '
          'pixel at per-axis normalised radius rho_s (x by W/2, y by H/2, so the model is elliptical on a non-square frame) '
          'appears at rho_o = (1 + d) rho_s / (1 + d rho_s^2); edge midpoints stay fixed. For AE Optics Compensation (circular, '
          'View Center, FOV) use optics_compensation; the matching distortion for an FOV is d = tan(t) / t - 1, t = fov / 2.',
          factory=lambda distortion=0.0, chromatic=0.0, fit=False, **kw: dict(
              dict(distortion=distortion, chromatic=chromatic, fit=int(bool(fit)) if isinstance(fit, bool) else fit), **kw))
def _lens_distortion_fx(g, img, p, ctx):
    d, ch, fit = p['distortion'], p['chromatic'], p['fit']
    if _static_zero(d, ch) and not fit:
        return img
    n = g.node('CompositorNodeLensdist', 'Lens distortion')
    core.put(g.tree, n.inputs[0], img)
    n.inputs['Type'].default_value = 'Radial'
    core.put(g.tree, n.inputs['Distortion'], d)
    core.put(g.tree, n.inputs['Dispersion'], ch)
    n.inputs['Jitter'].default_value = False                 # jitter is random: keep renders deterministic
    n.inputs['Fit'].default_value = bool(fit)
    return n.outputs[0]


# ---------------------------------------------------------------- wave_warp

def _wave_factory(wave_type='sine', height=10.0, width=40.0, direction=90.0, speed=1.0, phase=0.0, edge='clip', **kw):
    d = dict(wave_type=_enum(_WAVE, 'wave_type')(wave_type), height=height, width=width, direction=direction,
             speed=speed, phase=phase, edge=fx.edge_mode(edge))
    d.update(kw)
    return d


def _wave(ar, u, kind):
    """Unit wave of the phase u (cycles): sine, square, triangle, sawtooth; all start at 0 rising (u = 0) with period 1."""
    if kind == 0:
        return ar('SINE', ar.mul(u, 2 * math.pi))
    if kind == 1:
        return ar('SIGN', ar('SINE', ar.mul(u, 2 * math.pi)))
    if kind == 2:                                             # 2 |2 fract(u - 1/4) - 1| - 1
        return ar.sub(ar.mul(ar('ABSOLUTE', ar.sub(ar.mul(ar('FRACT', ar.sub(u, 0.25)), 2.0), 1.0)), 2.0), 1.0)
    return ar.sub(ar.mul(ar('FRACT', ar.add(u, 0.5)), 2.0), 1.0)   # sawtooth: 2 fract(u + 1/2) - 1


@register('wave_warp', 'comp',
          [Param('wave_type', 0, '', (0, 3), "0 'sine', 1 'square', 2 'triangle', 3 'sawtooth'", keyable=False, type='int'),
           Param('height', 10.0, 'px', (None, None), 'AE Wave Height: amplitude in px'),
           Param('width', 40.0, 'px', (0.01, None), 'AE Wave Width: wavelength in px'),
           Param('direction', 90.0, 'deg', (None, None), 'AE Direction: travel direction, clockwise from up (90 = waves travel right, '
                 'pixels move up / down)'),
           Param('speed', 1.0, '1/s', (None, None), 'AE Wave Speed: cycles per second, driven by the scene clock (Scene Time node)'),
           Param('phase', 0.0, 'deg', (None, None), 'AE Phase: degrees added to the wave (360 = one cycle)'),
           fx.edge_param()],
          'AE Wave Warp: a transverse wave. Travel t = (sin a, -cos a), displacement n = (cos a, sin a) (screen, y down; a = '
          'direction). s = p . t, u = s / width - speed * seconds + phase / 360, seconds = frame / fps (native Scene Time node), '
          'd = height * wave(u); the pixel at p shows the source at p - d n (content moves by +d n). Map UV, bilinear.',
          factory=_wave_factory)
def _wave_warp_fx(g, img, p, ctx):
    height, width, speed = p['height'], p['width'], p['speed']
    if _static_zero(height):
        return img
    W, H = float(ctx.width), float(ctx.height)
    ar = _Ar(g)
    X, Y = _screen_xy(g, img, H)
    a = ar.mul(p['direction'], math.pi / 180.0)
    tx, ty = ar('SINE', a), ar.mul(ar('COSINE', a), -1.0)
    nx, ny = ar('COSINE', a), ar('SINE', a)
    s = ar.add(ar.mul(X, tx), ar.mul(Y, ty))
    u = ar.add(ar('DIVIDE', s, width) if not _num(width) else ar.mul(s, 1.0 / width), ar.mul(p['phase'], 1.0 / 360.0))
    if not _static_zero(speed):
        st = g.node('CompositorNodeSceneTime', 'Scene time')
        u = ar.sub(u, ar.mul(speed, st.outputs['Seconds']))
    d = ar.mul(height, _wave(ar, u, p['wave_type']))
    return _map_uv(g, img, ar.sub(X, ar.mul(d, nx)), ar.sub(Y, ar.mul(d, ny)), W, H, 1.0, 'Wave warp (Map UV)', p['edge'])


# ---------------------------------------------------------------- bulge

def _bulge_factory(center=None, radius=50.0, height=1.0, radius_y=None, edge='clip', **kw):
    if center is None:
        W, H = _frame_size()
        center = (W / 2.0, H / 2.0)
    cx, cy = _pair(center, 'center')
    if isinstance(radius, (tuple, list)):
        if radius_y is not None:
            raise ValueError('fx.bulge takes radius=r, radius=(rx, ry) or radius=r, radius_y=ry')
        radius, radius_y = _pair(radius, 'radius')
    d = dict(center_x=cx, center_y=cy, radius_x=radius, radius_y=radius if radius_y is None else radius_y, height=height,
             edge=fx.edge_mode(edge))
    d.update(kw)
    return d


@register('bulge', 'comp',
          [Param('center_x', 960.0, 'px', (None, None), 'AE Bulge Center x, frame px (default the frame centre)',
                 default_fn=fx.scene_default('w', 0.5)),
           Param('center_y', 540.0, 'px', (None, None), 'AE Bulge Center y, frame px (y down; default the frame centre)',
                 default_fn=fx.scene_default('h', 0.5)),
           Param('radius_x', 50.0, 'px', (0.01, None), 'AE Horizontal Radius, px'),
           Param('radius_y', 50.0, 'px', (0.01, None), 'AE Vertical Radius, px'),
           Param('height', 1.0, '', (-4.0, 4.0), 'AE Bulge Height: > 0 magnifies (bulge), < 0 shrinks (pinch); 0 = off'),
           fx.edge_param()],
          'AE Bulge as a Map UV warp: q^2 = ((x - cx) / rx)^2 + ((y - cy) / ry)^2, f = max(0, 1 - q^2)^2, '
          'a = clamp(height * BULGE_GAIN, -1.2, 0.95); the pixel at p shows the source at p - a f (p - c). Outside the ellipse '
          'f = 0 (unchanged), the centre is fixed and magnified 1 / (1 - a). The falloff shape and the gain are GUESSES for AE. '
          'fx.bulge(center=(x, y), radius=r or (rx, ry), height=h).',
          factory=_bulge_factory)
def _bulge_fx(g, img, p, ctx):
    h = p['height']
    if _static_zero(h):
        return img
    W, H = float(ctx.width), float(ctx.height)
    ar = _Ar(g)
    X, Y = _screen_xy(g, img, H)
    dx, dy = ar.sub(X, p['center_x']), ar.sub(Y, p['center_y'])
    ux = ar.div(dx, p['radius_x'])
    uy = ar.div(dy, p['radius_y'])
    f = ar('MAXIMUM', ar.sub(1.0, ar.add(ar.mul(ux, ux), ar.mul(uy, uy))), 0.0)
    k = ar.mul(ar.clamp(ar.mul(h, BULGE_GAIN), -1.2, 0.95), ar.mul(f, f))
    return _map_uv(g, img, ar.sub(X, ar.mul(dx, k)), ar.sub(Y, ar.mul(dy, k)), W, H, 1.0, 'Bulge (Map UV)', p['edge'])


# ---------------------------------------------------------------- scan_jitter

def ensure_scan_jitter_group(channels=0):
    """Return the versioned ``blender2dkits.scan_jitter`` compositor node group (`channels`: an `fx.CHANNEL_PAIRS` index; the default
    pair 'rb' is the group ``blender2dkits.scan_jitter``, the others ``blender2dkits.scan_jitter.<pair>``)."""
    first, second = ('rgb'.index(c) for c in fx.CHANNEL_PAIRS[channels])
    params = (
        ('Amount', 6.0, 0.0, 4096.0),
        ('Band Height', 4.0, 1.0, 1024.0),
        ('Density', 0.35, 0.0, 1.0),
        ('Chromatic', 3.0, -512.0, 512.0),
        ('Seed', 1.0, -1e6, 1e6),
        ('Evolution', 0.0, -1e6, 1e6),
        ('Mix', 1.0, 0.0, 1.0),
    )

    def build(g, img, i):
        pixels = fx._pixel_coords(g, img)
        xyz = g.node('ShaderNodeSeparateXYZ')
        g.tree.links.new(pixels, xyz.inputs[0])
        bh = g.op('MAXIMUM', i['Band Height'], 1.0)
        band = g.op('FLOOR', g.op('DIVIDE', g.op('ADD', xyz.outputs[1], 1e-3), bh))
        band_c = g.op('MULTIPLY', band, 1.73)
        seed_y = g.op('MULTIPLY', i['Seed'], 17.31)
        w = g.op('MULTIPLY', i['Evolution'], 1.0 / 360.0)

        n_gate = _noise(g, band_c, seed_y, w, 0.0, 'Jitter gate noise')
        n_disp = _noise(g, g.op('ADD', band_c, _DECORR[0]), g.op('ADD', seed_y, _DECORR[1]), w, 0.0, 'Jitter shift noise')

        dens = g.clamp01(i['Density'])
        thr = g.op('SUBTRACT', 0.78, g.op('MULTIPLY', dens, 0.56))
        active = g.op('MULTIPLY',
                      g.op('MAXIMUM', g.op('GREATER_THAN', n_gate, thr), g.op('GREATER_THAN', dens, 0.9999)),
                      g.op('GREATER_THAN', dens, 1e-6))

        signed = g.op('SUBTRACT', g.op('MULTIPLY', g.clamp01(g.op('ADD', g.op('MULTIPLY', g.op('SUBTRACT', n_disp, 0.5), 2.0), 0.5)), 2.0), 1.0)
        mix = g.clamp01(i['Mix'])
        dx = g.op('MULTIPLY', signed, g.op('MULTIPLY', g.op('MAXIMUM', i['Amount'], 0.0), g.op('MULTIPLY', active, mix)))
        cx = g.op('MULTIPLY', i['Chromatic'], g.op('MULTIPLY', active, mix))

        def disp(shift_x, label):
            n = g.node('CompositorNodeDisplace', label)
            core.put(g.tree, n.inputs[0], img)
            core.put(g.tree, n.inputs['Displacement'], g._xyz(shift_x, 0.0))
            n.inputs['Interpolation'].default_value = 'Bilinear'
            n.inputs['Extension X'].default_value = 'Extend'
            n.inputs['Extension Y'].default_value = 'Extend'
            return n.outputs[0]

        mid = disp(dx, 'Scan jitter (G/A)')
        left = disp(g.op('SUBTRACT', dx, cx), 'Scan jitter (R)')
        right = disp(g.op('ADD', dx, cx), 'Scan jitter (B)')
        sl, sm, sr = g.split_color(left), g.split_color(mid), g.split_color(right)
        out_a = g.clamp01(g.op('MAXIMUM', sm[3], g.op('MAXIMUM', sl[3], sr[3])))
        rgb = list(sm[:3])
        rgb[first], rgb[second] = sl[first], sr[second]      # the first channel follows the left copy, the second the right one
        return g.join_color(*rgb, out_a)

    name = 'blender2dkits.scan_jitter' if channels == 0 else f'blender2dkits.scan_jitter.{fx.CHANNEL_PAIRS[channels]}'
    return _comp_group(name, 1, params, build)


@register('scan_jitter', 'comp',
          [Param('amount', 6.0, 'px', (0.0, None), 'maximum horizontal band shift in px; 0 = no shift'),
           Param('band_height', 4.0, 'px', (1.0, None), 'vertical height of each scan band in px'),
           Param('density', 0.35, '', (0.0, 1.0), 'fraction of scan bands activated (0..1)'),
           Param('chromatic', 3.0, 'px', (None, None), 'horizontal R/B channel offset on active bands in px'),
           Param('seed', 1, '', (None, None), 'random seed selecting band pattern', keyable=False, type='int'),
           Param('evolution', 0.0, 'deg', (None, None), '4th noise coordinate W = evolution / 360 (key it to animate)'),
           Param('mix', 1.0, '', (0.0, 1.0), 'effect mix (0 = off, 1 = full)'),
           Param('channels', 0, '', (0, 5), "which two channels split on active bands: 0 'rb' (default), 1 'br', 2 'rg', 3 'gr', 4 'gb', "
                 "5 'bg'; the effect also takes the names", keyable=False, type='int')],
          'DEFAULT SPLITS RGB: chromatic=3 px shifts the red and blue channels on every active band (default channels="rb"), a colour fringe '
          'on top of the band shift; chromatic=0 gives the pure shift. Horizontal scan-band jitter with an optional RGB chromatic split on '
          'active bands (`blender2dkits.scan_jitter` group); channels picks which two channels split. Edges extend.',
          factory=lambda amount=6.0, band_height=4.0, density=0.35, chromatic=3.0, seed=1, evolution=0.0, mix=1.0, channels='rb': dict(
              amount=amount, band_height=band_height, density=density, chromatic=chromatic, seed=seed, evolution=evolution, mix=mix,
              channels=fx.channel_pair(channels)))
def _scan_jitter_fx(g, img, p, ctx):
    if _static_zero(p['mix']) or _static_zero(p['density']) or (_static_zero(p['amount']) and _static_zero(p['chromatic'])):
        return img
    n = g.node('CompositorNodeGroup', 'Scan jitter')
    n.node_tree = ensure_scan_jitter_group(p['channels'])
    core.put(g.tree, n.inputs['Image'], img)
    for key, sock in (('amount', 'Amount'), ('band_height', 'Band Height'), ('density', 'Density'),
                      ('chromatic', 'Chromatic'), ('seed', 'Seed'), ('evolution', 'Evolution'), ('mix', 'Mix')):
        core.put(g.tree, n.inputs[sock], p[key])
    return n.outputs['Image']


# ---------------------------------------------------------------- shared by the AE distort set below

def _center(center):
    """`center=None` -> the current scene's frame centre; else an (x, y) pair."""
    if center is None:
        W, H = _frame_size()
        center = (W / 2.0, H / 2.0)
    return _pair(center, 'center')


def _mode(table, what):
    """`_enum` that also accepts 'Rect to Polar', 'rect-to-polar' etc. (spaces / dashes -> '_')."""
    base = _enum(table, what)

    def norm(v):
        if isinstance(v, str):
            v = v.strip().lower().replace('-', '_').replace(' ', '_')
        return base(v)
    return norm


def _rect(v, what):
    try:
        x, y, w, h = (float(t) for t in v)
    except (TypeError, ValueError):
        raise ValueError(f'{what} must be a rect (x, y, w, h) in frame px (got {v!r})') from None
    return x, y, w, h


def _toward(ar, a, b, k):
    """a + (b - a) k (numbers fold; k == 1 returns b itself, so the full effect has no extra rounding)."""
    if _num(k) and k == 1:
        return b
    return ar.add(a, ar.mul(ar.sub(b, a), k))


def _centre_params(what):
    return [Param('center_x', 960.0, 'px', (None, None), f'{what} x, frame px (default the frame centre)',
                  default_fn=fx.scene_default('w', 0.5)),
            Param('center_y', 540.0, 'px', (None, None), f'{what} y, frame px (y down; default the frame centre)',
                  default_fn=fx.scene_default('h', 0.5))]


# ---------------------------------------------------------------- polar_coordinates

_POLAR = {'rect_to_polar': 0, 'polar_to_rect': 1}


def _polar_factory(interpolation=100.0, conversion='rect_to_polar', source=None, edge='clip', **kw):
    if source is None:
        W, H = _frame_size()
        source = (0.0, 0.0, float(W), float(H))
    sx, sy, sw, sh = _rect(source, 'source')
    d = dict(interpolation=interpolation, conversion=_mode(_POLAR, 'conversion')(conversion),
             src_x=sx, src_y=sy, src_w=sw, src_h=sh, edge=fx.edge_mode(edge))
    d.update(kw)
    return d


@register('polar_coordinates', 'comp',
          [Param('interpolation', 100.0, '%', (0.0, 100.0), 'AE Interpolation: 0 = the plain layer, 100 = the full conversion; in '
                 'between, the sampling position moves that share of the way (a warp, not a cross-fade). AE defaults to 0, here 100'),
           Param('conversion', 0, '', (0, 1), "AE Type of Conversion: 0 'rect_to_polar' (the rect wraps into a ring: top edge -> "
                 "centre, bottom edge -> rim, left / right edges meet at 12 o'clock), 1 'polar_to_rect' (the inverse: unwraps it)",
                 keyable=False, type='int'),
           Param('src_x', 0.0, 'px', (None, None), 'left of the rect treated as the layer (default: the frame)'),
           Param('src_y', 0.0, 'px', (None, None), 'top of that rect'),
           Param('src_w', 1920.0, 'px', (0.01, None), 'width of that rect (default: the scene frame width)',
                 default_fn=fx.scene_default('w')),
           Param('src_h', 1080.0, 'px', (0.01, None), 'height of that rect (default: the scene frame height)',
                 default_fn=fx.scene_default('h')),
           fx.edge_param()],
          'AE Polar Coordinates as a Map UV warp over the rect (x0, y0, w, h) (default the frame; pass a smaller layer\'s rect '
          'with source=). c = rect centre, (a, b) = (w / 2, h / 2): the ring is the ellipse inscribed in the rect. rect_to_polar: '
          'u = (x - cx) / a, v = (y - cy) / b, r = sqrt(u^2 + v^2), theta = atan2(u, -v) (clockwise from up); the pixel shows the '
          'source at (x0 + w fract(theta / 2 pi), y0 + h r). polar_to_rect (the exact inverse): theta = 2 pi (x - x0) / w, '
          'r = (y - y0) / h; source (cx + a r sin theta, cy - b r cos theta). interpolation k: the sampling position is '
          'p + k / 100 (s - p). Top -> centre, the 12 o\'clock seam and the inscribed ellipse are GUESSES for AE.',
          factory=_polar_factory)
def _polar_coordinates_fx(g, img, p, ctx):
    k = p['interpolation']
    if _static_zero(k):
        return img
    W, H = float(ctx.width), float(ctx.height)
    ar = _Ar(g)
    X, Y = _screen_xy(g, img, H)
    x0, y0, sw, sh = p['src_x'], p['src_y'], p['src_w'], p['src_h']
    a, b = ar.mul(sw, 0.5), ar.mul(sh, 0.5)
    cx, cy = ar.add(x0, a), ar.add(y0, b)
    if p['conversion'] == 0:                              # rect -> polar: the output is the ring, it samples the rect
        u, v = ar.div(ar.sub(X, cx), a), ar.div(ar.sub(Y, cy), b)
        r = ar('SQRT', ar.add(ar.mul(u, u), ar.mul(v, v)))
        f = ar('FRACT', ar.mul(ar('ARCTAN2', u, ar.mul(v, -1.0)), 0.5 / math.pi))
        tx, ty = ar.add(x0, ar.mul(sw, f)), ar.add(y0, ar.mul(sh, r))
    else:                                                 # polar -> rect: the output is the rect, it samples the ring
        th = ar.mul(ar.div(ar.sub(X, x0), sw), 2.0 * math.pi)
        r = ar.div(ar.sub(Y, y0), sh)
        tx = ar.add(cx, ar.mul(ar.mul(a, r), ar('SINE', th)))
        ty = ar.sub(cy, ar.mul(ar.mul(b, r), ar('COSINE', th)))
    kk = ar.mul(k, 0.01)
    return _map_uv(g, img, _toward(ar, X, tx, kk), _toward(ar, Y, ty, kk), W, H, 1.0, 'Polar coordinates (Map UV)', p['edge'])


# ---------------------------------------------------------------- mirror

def _mirror_factory(center=None, angle=0.0, edge='clip', **kw):
    cx, cy = _center(center)
    d = dict(center_x=cx, center_y=cy, angle=angle, edge=fx.edge_mode(edge))
    d.update(kw)
    return d


@register('mirror', 'comp',
          _centre_params('AE Reflection Center')
          + [Param('angle', 0.0, 'deg', (None, None), 'AE Reflection Angle, degrees clockwise: the side the normal (cos a, sin a) '
                   'points to is replaced by the mirror image of the other side; 0 = left reflected onto the right, 90 = top onto '
                   'the bottom'),
             fx.edge_param()],
          'AE Mirror as a Map UV warp: n = (cos a, sin a) (screen, y down; a = angle), d = (p - c) . n; where d > 0 the pixel '
          'shows the source at p - 2 d n (its reflection in the line through c perpendicular to n), elsewhere itself '
          '(unchanged, max diff 0). The line is continuous: no seam. fx.mirror(center=(x, y), angle=deg).',
          factory=_mirror_factory)
def _mirror_fx(g, img, p, ctx):
    W, H = float(ctx.width), float(ctx.height)
    ar = _Ar(g)
    X, Y = _screen_xy(g, img, H)
    a = ar.mul(p['angle'], math.pi / 180.0)
    nx, ny = ar('COSINE', a), ar('SINE', a)
    d = ar.add(ar.mul(ar.sub(X, p['center_x']), nx), ar.mul(ar.sub(Y, p['center_y']), ny))
    k = ar.mul(ar('MAXIMUM', d, 0.0), 2.0)
    return _map_uv(g, img, ar.sub(X, ar.mul(k, nx)), ar.sub(Y, ar.mul(k, ny)), W, H, 1.0, 'Mirror (Map UV)', p['edge'])


# ---------------------------------------------------------------- ripple

def _ripple_factory(center=None, radius=200.0, width=30.0, height=4.0, speed=1.0, phase=0.0, edge='clip', **kw):
    cx, cy = _center(center)
    d = dict(center_x=cx, center_y=cy, radius=radius, width=width, height=height, speed=speed, phase=phase,
             edge=fx.edge_mode(edge))
    d.update(kw)
    return d


@register('ripple', 'comp',
          _centre_params('AE Center of Ripple')
          + [Param('radius', 200.0, 'px', (0.01, None), 'how far the ripples reach, px; they fade out towards it (AE Radius is a '
                   'share of the layer: px ~ AE value / 100 * max(layer W, H), a guess)'),
             Param('width', 30.0, 'px', (0.01, None), 'AE Wave Width: wavelength, px'),
             Param('height', 4.0, 'px', (None, None), 'AE Wave Height, as px: the largest radial push (AE\'s own unit is not px; '
                   'tune by eye). 0 = off'),
             Param('speed', 1.0, '1/s', (None, None), 'AE Wave Speed: cycles per second, driven by the scene clock (Scene Time '
                   'node); > 0 rings travel outward'),
             Param('phase', 0.0, 'deg', (None, None), 'AE Ripple Phase: degrees added to the wave (360 = one cycle)'),
             fx.edge_param()],
          'AE Ripple as a radial Map UV warp: r = |p - c|, u = r / width - speed * seconds + phase / 360 (seconds = frame / fps, '
          'native Scene Time node), env = smoothstep(0, width, r) * max(0, 1 - (r / radius)^2)^2, d = height * sin(2 pi u) * env; '
          'the pixel at p shows the source at p - d (p - c) / r (content moves outward by d). Outside the radius nothing moves '
          '(max diff 0); the inner smoothstep keeps the centre still. The envelope is a GUESS for AE. Only the radial '
          '(symmetric) type; AE\'s Asymmetric type is not modelled.',
          factory=_ripple_factory)
def _ripple_fx(g, img, p, ctx):
    h, width, speed = p['height'], p['width'], p['speed']
    if _static_zero(h):
        return img
    W, H = float(ctx.width), float(ctx.height)
    ar = _Ar(g)
    X, Y = _screen_xy(g, img, H)
    dx, dy = ar.sub(X, p['center_x']), ar.sub(Y, p['center_y'])
    r = ar('SQRT', ar.add(ar.mul(dx, dx), ar.mul(dy, dy)))
    rw = ar.div(r, width)
    u = ar.add(rw, ar.mul(p['phase'], 1.0 / 360.0))
    if not _static_zero(speed):
        st = g.node('CompositorNodeSceneTime', 'Scene time')
        u = ar.sub(u, ar.mul(speed, st.outputs['Seconds']))
    wave = ar('SINE', ar.mul(u, 2.0 * math.pi))
    t = g.clamp01(rw)                                     # inner smoothstep over the first wavelength: the centre stays still
    s_in = ar.mul(ar.mul(t, t), ar.sub(3.0, ar.mul(t, 2.0)))
    q = ar.div(r, p['radius'])
    e = ar('MAXIMUM', ar.sub(1.0, ar.mul(q, q)), 0.0)
    d = ar.mul(ar.mul(h, wave), ar.mul(s_in, ar.mul(e, e)))
    k = ar('DIVIDE', d, ar('MAXIMUM', r, 1e-6))
    return _map_uv(g, img, ar.sub(X, ar.mul(dx, k)), ar.sub(Y, ar.mul(dy, k)), W, H, 1.0, 'Ripple (Map UV)', p['edge'])


# ---------------------------------------------------------------- spherize

def _spherize_factory(center=None, radius=100.0, amount=100.0, edge='clip', **kw):
    cx, cy = _center(center)
    d = dict(center_x=cx, center_y=cy, radius=radius, amount=amount, edge=fx.edge_mode(edge))
    d.update(kw)
    return d


@register('spherize', 'comp',
          _centre_params('AE Center of Sphere')
          + [Param('radius', 100.0, 'px', (0.01, None), 'AE Radius: sphere radius, px'),
             Param('amount', 100.0, '', (-100.0, 100.0), '> 0 wraps the disc onto a sphere (middle magnified, rim squeezed), < 0 '
                   'pinches it inward; 100 = AE Spherize (AE has no amount; Photoshop Spherize Amount), 0 = off'),
             fx.edge_param()],
          'AE Spherize as a Map UV warp: rho = |p - c| / radius; inside the disc the pixel shows the source at radius '
          'rho_s = rho + k (sphere(rho) - rho), k = amount / 100, sphere(rho) = asin(rho) * 2 / pi for k > 0 (a flat picture '
          'wrapped onto a hemisphere seen head-on: centre magnified pi / 2, rim compressed), sin(rho * pi / 2) for k < 0 (the '
          'inverse: centre shrunk 2 / pi). Outside the disc nothing moves (max diff 0); the centre and the rim stay fixed.',
          factory=_spherize_factory)
def _spherize_fx(g, img, p, ctx):
    amt = p['amount']
    if _static_zero(amt):
        return img
    W, H = float(ctx.width), float(ctx.height)
    ar = _Ar(g)
    X, Y = _screen_xy(g, img, H)
    dx, dy = ar.sub(X, p['center_x']), ar.sub(Y, p['center_y'])
    rho = ar.div(ar('SQRT', ar.add(ar.mul(dx, dx), ar.mul(dy, dy))), p['radius'])
    rc = ar('MINIMUM', rho, 1.0)
    k = ar.mul(amt, 0.01)
    delta = 0.0
    if not (_num(k) and k <= 0):                          # sphere: sample closer to the centre
        sph = ar.mul(ar('ARCSINE', rc), 2.0 / math.pi)
        delta = ar.add(delta, ar.mul(ar('MAXIMUM', k, 0.0), ar.sub(sph, rc)))
    if not (_num(k) and k >= 0):                          # pinch: sample further out
        pin = ar('SINE', ar.mul(rc, math.pi / 2.0))
        delta = ar.add(delta, ar.mul(ar('MAXIMUM', ar.mul(k, -1.0), 0.0), ar.sub(pin, rc)))
    ratio = ar('DIVIDE', ar.mul(delta, ar('LESS_THAN', rho, 1.0)), ar('MAXIMUM', rho, 1e-6))
    return _map_uv(g, img, ar.add(X, ar.mul(dx, ratio)), ar.add(Y, ar.mul(dy, ratio)), W, H, 1.0, 'Spherize (Map UV)', p['edge'])


# ---------------------------------------------------------------- magnify

_SHAPE = {'circle': 0, 'square': 1}


def _magnify_factory(shape='circle', center=None, magnification=200.0, size=100.0, feather=0.0, opacity=100.0, edge='clip', **kw):
    cx, cy = _center(center)
    d = dict(shape=_mode(_SHAPE, 'shape')(shape), center_x=cx, center_y=cy, magnification=magnification, size=size,
             feather=feather, opacity=opacity, edge=fx.edge_mode(edge))
    d.update(kw)
    return d


@register('magnify', 'comp',
          [Param('shape', 0, '', (0, 1), "AE Shape: 0 'circle', 1 'square'", keyable=False, type='int')]
          + _centre_params('AE Center')
          + [Param('magnification', 200.0, '%', (1.0, None), 'AE Magnification, %: 200 = twice as big; below 100 shrinks; 100 = off'),
             Param('size', 100.0, 'px', (0.0, None), 'AE Size: radius of the circle / half the side of the square, px; 0 = off'),
             Param('feather', 0.0, 'px', (0.0, None), 'AE Feather: width of the soft edge, px, inward from size (0 = a 1 px '
                   'antialiased edge)'),
             Param('opacity', 100.0, '%', (0.0, 100.0), 'AE Opacity of the magnified area, %; 0 = off'),
             fx.edge_param()],
          'AE Magnify: inside the shape the pixel shows the source at c + (p - c) * 100 / magnification (Map UV, bilinear); '
          'dist = |p - c| (circle) or max(|dx|, |dy|) (square), mask = clamp((size + 0.5 - dist) / (feather + 1), 0, 1) * '
          'opacity / 100, result = lerp(layer, magnified, mask) per channel (premultiplied RGBA). Outside the shape the layer is '
          'unchanged (max diff 0). Not supported: Link, Scaling (Soft / Scatter), Blending Mode, Resize Layer.',
          factory=_magnify_factory)
def _magnify_fx(g, img, p, ctx):
    m, size, op = p['magnification'], p['size'], p['opacity']
    if _static_zero(size) or _static_zero(op) or (_num(m) and m == 100.0):
        return img
    W, H = float(ctx.width), float(ctx.height)
    ar = _Ar(g)
    X, Y = _screen_xy(g, img, H)
    cx, cy = p['center_x'], p['center_y']
    dx, dy = ar.sub(X, cx), ar.sub(Y, cy)
    inv = ar.div(100.0, m) if _num(m) else ar('DIVIDE', 100.0, ar('MAXIMUM', m, 1e-3))
    mag = _map_uv(g, img, ar.add(cx, ar.mul(dx, inv)), ar.add(cy, ar.mul(dy, inv)), W, H, 1.0, 'Magnify (Map UV)', p['edge'])
    if p['shape'] == 0:
        dist = ar('SQRT', ar.add(ar.mul(dx, dx), ar.mul(dy, dy)))
    else:
        dist = ar('MAXIMUM', ar('ABSOLUTE', dx), ar('ABSOLUTE', dy))
    mask = g.clamp01(ar.div(ar.sub(ar.add(size, 0.5), dist), ar.add(p['feather'], 1.0)))
    mask = ar.mul(mask, ar.mul(op, 0.01))
    src, out = g.split_color(img), g.split_color(mag)
    return g.join_color(*(g.lerp(a_, b_, mask) for a_, b_ in zip(src, out)))
