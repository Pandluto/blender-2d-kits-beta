"""blender2dkits.shape - vector shapes: CSS radial gradients and SVG paths (fill + stroke), animatable.

    from blender2dkits import core, shape
    shape.radial_gradient_layer('glow', (0, 0, 1920, 1080), [(0, '#ffffff', 1), (1, '#000000', 0)],
                                shape='circle', size='farthest-corner', center='30% 40%', z=2)
    L = shape.path_layer('arrow', 'M100 100 C200 0 300 200 400 100 l50 50', stroke='#ffcc00', stroke_width=8,
                         linecap='round', linejoin='round', z=3)
    shape.key_trim(L, 0, 0, 1); shape.key_trim(L, 0, 1, 30, curve='ease-out')      # draw-on
    S = shape.path_layer('ring', 'M160 100 A60 60 0 1 1 40 100 A60 60 0 1 1 160 100 Z', stroke='#fff', stroke_width=6,
                         trim=(0, 0.25))
    shape.key_trim_offset(S, 0, 1, curve='linear'); shape.key_trim_offset(S, 1, 31)  # spinner: a quarter goes once around

Two layer kinds, both ordinary `core` layers (emission material with a keyframable `Opacity` node, `effects=`, masks, groups,
`readback.describe`: kind `radial` / `path` and the call parameters as `source`):

* ``radial_gradient_layer``: CSS ``radial-gradient()`` evaluated per pixel in the shader (no baked image). Shape, size keyword
  or radii, centre, stops (CSS fix-up, premultiplied sRGB interpolation), ``repeating``.
* ``path_layer``: SVG path data (M L H V C S Q T A Z, absolute + relative). The path is flattened to polylines in Python
  and baked ONCE into float images (a fill signed distance, a stroke distance, the arc length of the nearest stroke point,
  the overshoot past open ends and the data of the corner joins). The shader turns them into anti-aliased fill and
  stroke coverage, so stroke width, trim (start, end and an AE-style offset that wraps around), colours stay keyable
  without re-baking. See ``docs/reference/composition/shape.md``.
  Paints can also be SVG gradients (``linear`` / ``radial``) and a ``clip_path`` can be given.
* ``svg_layer``: SVG files (shapes, gradients, ``<use>`` / ``<symbol>``, ``<clipPath>``) as path layers in a group.

Animated values are custom properties ``k2d_shape_*`` on the layer object, driven into the material by Single Property
drivers (no Python expressions, runs headless), keyed with hard cuts by default; ``curve`` = CSS easing of the segment
that STARTS at the key (like ``anim`` / ``fx``).
"""
from __future__ import annotations

import hashlib
import json
import math
import numbers
import os
import re
import tempfile
import warnings
from pathlib import Path

import bpy

from . import core

S = core.S
__all__ = ['radial_gradient_layer', 'path_layer', 'svg_layer', 'key_trim', 'key_trim_offset', 'key_stroke_width',
           'key_color', 'key_radial',
           'key_stop', 'parse_path', 'path_length', 'set_cache_dir', 'cache_dir', 'ensure_radial_group', 'linear', 'radial',
           'ensure_paint_group', 'ensure_clip_group', 'key_dash_offset']

PREFIX = 'k2d_shape_'
BAKE_VERSION = 3
FLATNESS = 0.01          # px, max distance of the flattened polyline from the true curve
_SQ2 = math.sqrt(2.0)


# ================================================================== keyed custom properties (shared)

def _prop_path(name):
    return f'["{name}"]'


def _drive(socket, obj, name, index=None):
    """Drive a float socket's default_value from the custom property `name` of `obj` (Single Property variable)."""
    fc = socket.driver_add('default_value')
    for m in list(fc.modifiers):
        fc.modifiers.remove(m)
    d = fc.driver
    d.type = 'SUM'
    v = d.variables.new()
    v.name = 'v'
    v.type = 'SINGLE_PROP'
    v.targets[0].id_type = 'OBJECT'
    v.targets[0].id = obj
    v.targets[0].data_path = _prop_path(name) + ('' if index is None else f'[{index}]')


def _set_prop(obj, name, value):
    if isinstance(value, (list, tuple)):
        obj[name] = [float(v) for v in value]
    else:
        obj[name] = float(value)


def _fcurves_of(obj, path):
    ad = obj.animation_data
    if not (ad and ad.action):
        return []
    return [fc for fc in core._fcurves(ad.action) if fc.data_path == path]


def _key_frames(obj, name):
    return sorted({float(kp.co[0]) for fc in _fcurves_of(obj, _prop_path(name)) for kp in fc.keyframe_points})


def _key_prop(obj, name, value, frame, curve=None):
    """Key custom property `name` (a number or a list = array property) at `frame`. Hard cut unless `curve` (CSS easing of the
    segment STARTING at this key, `anim.parse_curve`). Same storage as `fx.Handle.key` (`k2d_anim_curves`)."""
    from . import anim
    c = anim.parse_curve(curve) if curve is not None else None
    path = _prop_path(name)
    _set_prop(obj, name, value)
    obj.keyframe_insert(data_path=path, index=-1, frame=frame)
    for fc in _fcurves_of(obj, path):
        for kp in fc.keyframe_points:
            if abs(kp.co[0] - frame) < 1e-4:
                kp.interpolation = 'CONSTANT'
    rec = dict(anim._stored(obj, path))
    if c is not None:
        rec[anim._fkey(frame)] = c
    else:
        rec.setdefault(anim._fkey(frame), 'step')
    for f in _key_frames(obj, name):
        rec.setdefault(anim._fkey(f), 'step')
    data = json.loads(obj.get(anim._STORE, '{}'))
    data[path] = {k: (v if isinstance(v, str) else list(v)) for k, v in rec.items()}
    obj[anim._STORE] = json.dumps(data)
    anim._rebuild(obj, path)


def _current(obj, name, frame=None):
    """Value of property `name` (evaluated from its keys at `frame` when keyed)."""
    fcs = _fcurves_of(obj, _prop_path(name))
    v = obj[name]
    if fcs and frame is not None:
        if hasattr(v, '__len__'):
            out = list(v)
            for fc in fcs:
                out[fc.array_index] = fc.evaluate(frame)
            return out
        return fcs[0].evaluate(frame)
    return list(v) if hasattr(v, '__len__') else float(v)


def _obj_of(layer):
    o = core._obj(layer)
    if o is None or 'k2d_kind' not in o:
        raise ValueError('not a shape layer')
    return o


class _B(core.Graph):
    """Math-node helpers on top of `core.Graph` (sockets or numbers everywhere)."""

    def add(self, a, b): return self.op('ADD', a, b)
    def sub(self, a, b): return self.op('SUBTRACT', a, b)
    def mul(self, a, b): return self.op('MULTIPLY', a, b)
    def div(self, a, b): return self.op('DIVIDE', a, b)
    def mx(self, a, b): return self.op('MAXIMUM', a, b)
    def mn(self, a, b): return self.op('MINIMUM', a, b)
    def ab(self, a): return self.op('ABSOLUTE', a)
    def sqrt(self, a): return self.op('SQRT', a)
    def gt(self, a, b): return self.op('GREATER_THAN', a, b)
    def lt(self, a, b): return self.op('LESS_THAN', a, b)

    def sat(self, a):
        return self.clamp01(a)

    def sel(self, c, a, b):
        """c ? a : b for a 0/1 socket c."""
        return self.add(b, self.mul(self.sub(a, b), c))

    def hyp(self, a, b):
        return self.sqrt(self.add(self.mul(a, a), self.mul(b, b)))

    def dot(self, ax, ay, bx, by):
        return self.add(self.mul(ax, bx), self.mul(ay, by))


def _new_group(name, inputs, outputs):
    t = bpy.data.node_groups.new(name, 'ShaderNodeTree')
    for nm, default in inputs:
        s = t.interface.new_socket(name=nm, in_out='INPUT', socket_type='NodeSocketFloat')
        s.min_value, s.max_value = -1e9, 1e9
        s.default_value = default
    for nm in outputs:
        t.interface.new_socket(name=nm, in_out='OUTPUT', socket_type='NodeSocketFloat')
    gi, go = t.nodes.new('NodeGroupInput'), t.nodes.new('NodeGroupOutput')
    return t, _B(t), gi.outputs, go


def _local_px(b, w, h):
    """(x, y) float sockets: the shaded pixel's position in px from the plane's top-left corner (y down), from the object-space
    position, so the layer's own transforms, pivots and groups carry the shape along."""
    loc = b.node('ShaderNodeTexCoord').outputs['Object']
    sep = b.node('ShaderNodeSeparateXYZ')
    b.tree.links.new(loc, sep.inputs[0])
    return (b.add(b.mul(sep.outputs[0], 1 / S), b.mul(w, 0.5)),
            b.add(b.mul(sep.outputs[1], -1 / S), b.mul(h, 0.5)))


def _split_color(b, sock):
    n = b.node('ShaderNodeSeparateColor')
    b.tree.links.new(sock, n.inputs[0])
    return n.outputs[0], n.outputs[1], n.outputs[2]


def _combine_xyz(b, x, y):
    n = b.node('ShaderNodeCombineXYZ')
    core.put(b.tree, n.inputs[0], x)
    core.put(b.tree, n.inputs[1], y)
    return n.outputs[0]


def _group_node(m, group, name, label):
    n = m.node('ShaderNodeGroup', label)
    n.node_tree = group
    n.name = name
    return n


# ================================================================== stops (CSS fix-up)

def _norm_stops(stops):
    """[(pos, colour[, alpha]), ...] -> [(pos, (r, g, b, a))] with the CSS Images 3 colour-stop fix-up: first / last
    default to 0 / 1, a position below an earlier one is raised to the largest so far, missing positions are spread evenly
    between the neighbours that have one. `pos` may be a fraction, a '40%' string or None. Positions outside 0..1 are allowed."""
    rows = []
    for s in stops:
        s = tuple(s)
        if len(s) == 2:
            s = (s[0], s[1], 1.0)
        pos, col, alpha = s
        if isinstance(pos, str):
            pos = pos.strip()
            if not pos.endswith('%'):
                raise ValueError(f'stop position {pos!r}: use a fraction or a percentage string like "40%"')
            pos = float(pos[:-1]) / 100.0
        rows.append([None if pos is None else float(pos), core.rgba(col, alpha)])
    if not rows:
        raise ValueError('stops must not be empty')
    if len(rows) == 1:
        rows.append([None, rows[0][1]])
    if rows[0][0] is None:
        rows[0][0] = 0.0
    if rows[-1][0] is None:
        rows[-1][0] = 1.0
    top = rows[0][0]
    for r in rows:
        if r[0] is not None:
            top = max(top, r[0])
            r[0] = top
    i = 0
    while i < len(rows):
        if rows[i][0] is None:
            j = i
            while rows[j][0] is None:
                j += 1
            a, bnd = rows[i - 1][0], rows[j][0]
            for k in range(i, j):
                rows[k][0] = a + (bnd - a) * (k - i + 1) / (j - i + 1)
            i = j
        i += 1
    return [(r[0], r[1]) for r in rows]


# ================================================================== radial gradient

_SIZES = ('explicit', 'closest-side', 'farthest-side', 'closest-corner', 'farthest-corner')


def _parse_len(tok, ref):
    tok = tok.strip()
    if tok.endswith('%'):
        return float(tok[:-1]) / 100.0 * ref
    if tok.endswith('px'):
        tok = tok[:-2]
    return float(tok)


def _parse_center(center, w, h):
    """CSS <position> (subset): None, (x, y) px from the rect's top-left, or a string of keywords / percentages / px,
    e.g. '50% 50%', 'left top', 'center', '20px 70%', 'right'. -> (x, y) px."""
    if center is None:
        return (w / 2.0, h / 2.0)
    if not isinstance(center, str):
        return (float(center[0]), float(center[1]))
    toks = center.replace(',', ' ').split()
    kx = {'left': 0.0, 'center': 0.5, 'right': 1.0}
    ky = {'top': 0.0, 'center': 0.5, 'bottom': 1.0}
    if not 1 <= len(toks) <= 2:
        raise ValueError(f'center {center!r}: one or two values')
    if len(toks) == 1:
        toks = toks + ['center']
    a, b_ = toks
    if a in ky and a != 'center' or b_ in kx and b_ != 'center':    # 'top left' order
        a, b_ = b_, a
    x = kx[a] * w if a in kx else _parse_len(a, w)
    y = ky[b_] * h if b_ in ky else _parse_len(b_, h)
    return (x, y)


def _radii(shape, size, w, h):
    """-> (mode index, rx, ry) for the group: mode 0 = explicit radii, 1..4 = the CSS keywords (resolved in the shader from
    the centre)."""
    if isinstance(size, str) and size in _SIZES[1:]:
        return _SIZES.index(size), 1.0, 1.0
    if isinstance(size, str):
        parts = size.replace(',', ' ').split()
        if len(parts) == 1 and shape == 'circle':
            r = _parse_len(parts[0], 1.0)
            return 0, r, r
        if len(parts) == 2 and shape == 'ellipse':
            return 0, _parse_len(parts[0], w), _parse_len(parts[1], h)
        raise ValueError(f'size {size!r}: a keyword, a radius (circle) or two radii (ellipse)')
    if isinstance(size, (int, float)):
        if shape != 'circle':
            raise ValueError('an ellipse needs two radii (rx, ry)')
        return 0, float(size), float(size)
    rx, ry = float(size[0]), float(size[1])
    if shape == 'circle':
        raise ValueError('a circle takes one radius')
    return 0, rx, ry


def ensure_radial_group(n_stops):
    """`blender2dkits.shape_radial.<n>`: CSS radial gradient with n stops, evaluated per pixel. Inputs: W, H (px, plane size), CX,
    CY (centre, px from the top-left), Shape (0 ellipse, 1 circle), Size (0 explicit radii RX, RY; 1..4 closest-side,
    farthest-side, closest-corner, farthest-corner, resolved from the centre), Repeat (0 / 1), and per stop P<i> (position along
    the gradient ray, 1 = ending shape), R<i> G<i> B<i> A<i> (straight sRGB code values). Outputs R G B Alpha (straight).
    Interpolation is in premultiplied sRGB (CSS Images 3 section 3.5.1), a hard stop is a step."""
    name = f'blender2dkits.shape_radial.{n_stops}'
    if name in bpy.data.node_groups:
        return bpy.data.node_groups[name]
    ins = [('W', 100.0), ('H', 100.0), ('CX', 50.0), ('CY', 50.0), ('Shape', 0.0), ('Size', 4.0), ('RX', 50.0), ('RY', 50.0),
           ('Repeat', 0.0)]
    for i in range(n_stops):
        ins += [(f'P{i}', i / max(n_stops - 1, 1)), (f'R{i}', 0.0), (f'G{i}', 0.0), (f'B{i}', 0.0), (f'A{i}', 1.0)]
    t, b, i_, go = _new_group(name, ins, ['R', 'G', 'B', 'Alpha'])
    px, py = _local_px(b, i_['W'], i_['H'])
    dx, dy = b.sub(px, i_['CX']), b.sub(py, i_['CY'])
    hl, hr = b.ab(i_['CX']), b.ab(b.sub(i_['W'], i_['CX']))
    vt, vb = b.ab(i_['CY']), b.ab(b.sub(i_['H'], i_['CY']))
    hmin, hmax, vmin, vmax = b.mn(hl, hr), b.mx(hl, hr), b.mn(vt, vb), b.mx(vt, vb)
    # circle radii per keyword
    c_cs, c_fs = b.mn(hmin, vmin), b.mx(hmax, vmax)
    c_cc, c_fc = b.hyp(hmin, vmin), b.hyp(hmax, vmax)

    def pick(vals):
        out = 0.0
        for k, v in enumerate(vals):
            mk = b.lt(b.ab(b.sub(i_['Size'], float(k))), 0.5)
            out = b.add(out, b.mul(v, mk))
        return out
    rc = pick([i_['RX'], c_cs, c_fs, c_cc, c_fc])
    rx_e = pick([i_['RX'], hmin, hmax, b.mul(hmin, _SQ2), b.mul(hmax, _SQ2)])
    ry_e = pick([i_['RY'], vmin, vmax, b.mul(vmin, _SQ2), b.mul(vmax, _SQ2)])
    rx = b.mx(b.sel(i_['Shape'], rc, rx_e), 1e-3)
    ry = b.mx(b.sel(i_['Shape'], rc, ry_e), 1e-3)
    tt = b.hyp(b.div(dx, rx), b.div(dy, ry))
    p0, pn = i_['P0'], i_[f'P{n_stops - 1}']
    period = b.mx(b.sub(pn, p0), 1e-6)
    tr = b.add(p0, b.op('FLOORED_MODULO', b.sub(tt, p0), period))
    tt = b.sel(i_['Repeat'], tr, tt)
    # premultiplied stop values
    pm = []
    for i in range(n_stops):
        a = i_[f'A{i}']
        pm.append([b.mul(i_[f'R{i}'], a), b.mul(i_[f'G{i}'], a), b.mul(i_[f'B{i}'], a), a])
    w = []
    for i in range(n_stops - 1):
        dp = b.mx(b.sub(i_[f'P{i + 1}'], i_[f'P{i}']), 1e-6)
        w.append(b.sat(b.div(b.sub(tt, i_[f'P{i}']), dp)))
    chan = []
    for c in range(4):
        v = pm[0][c]
        for i in range(n_stops - 1):
            v = b.add(v, b.mul(b.sub(pm[i + 1][c], pm[i][c]), w[i]))
        chan.append(v)
    alpha = b.sat(chan[3])
    inv = b.div(1.0, b.mx(alpha, 1e-6))
    for k in range(3):
        t.links.new(b.sat(b.mul(chan[k], inv)), go.inputs[k])
    t.links.new(alpha, go.inputs[3])
    b.arrange()
    return t


def radial_gradient_layer(name, rect, stops, shape='ellipse', size='farthest-corner', center=None, repeating=False,
                          z=1, opacity=1.0, blend='normal', effects=None, collection=None, blur=None, soft=None,
                          pixelate=None):
    """CSS ``radial-gradient()`` on a plane `rect=(x, y, w, h)` px (the gradient box is the rect).

    stops     [(position, colour, alpha), ...] like `core.gradient_layer`; `position` a fraction of the gradient ray (1 = the
              ending shape), a '40%' string or None (CSS fix-up: first 0, last 1, others evenly spread, a position below an
              earlier one is raised to it); may be < 0 or > 1. Colours are sRGB code values, interpolated premultiplied (CSS).
    shape     'ellipse' (default) | 'circle'.
    size      'closest-side' | 'farthest-side' | 'closest-corner' | 'farthest-corner' (default), or explicit radii in px (or
              '%' of the rect for an ellipse): a number / '60px' for a circle, ``(rx, ry)`` for an ellipse. Keywords follow the
              CSS Images 3 rules (ellipse: the aspect ratio of closest-/farthest-side) and stay live if the centre is keyed.
    center    (x, y) px from the rect's top-left, or a CSS position string ('50% 50%', 'left top', '20px 70%'); default centre.
    repeating ``repeating-radial-gradient``: the pattern from the first to the last stop repeats outwards.

    Key with `key_radial` (centre, radii) and `key_stop` (a stop's colour / alpha / position); the first key holds backwards
    like every keyed property. The ending-shape radii are in px of the unscaled layer. Other parameters: see `core.color_layer`."""
    x, y, w, h = rect
    if shape not in ('ellipse', 'circle'):
        raise ValueError("shape must be 'ellipse' or 'circle'")
    st = _norm_stops(stops)
    mode, rx, ry = _radii(shape, size, w, h)
    cx, cy = _parse_center(center, w, h)
    n = len(st)
    m = core.LayerMaterial(name)
    node = _group_node(m, ensure_radial_group(n), 'Radial', 'CSS radial gradient')
    ins = node.inputs
    ins['W'].default_value, ins['H'].default_value = w, h
    ins['Shape'].default_value = 1.0 if shape == 'circle' else 0.0
    ins['Size'].default_value = float(mode)
    ins['Repeat'].default_value = 1.0 if repeating else 0.0
    plane = core._plane(name, x, y, w, h, z)
    # keyed values live on the object (single source of truth), driven into the group
    plane[PREFIX + 'center'] = [float(cx), float(cy)]
    plane[PREFIX + 'radius'] = [float(rx), float(ry)]
    for i, (p, c) in enumerate(st):
        plane[f'{PREFIX}stop_{i}'] = [float(v) for v in c]
        plane[f'{PREFIX}stop_{i}_pos'] = float(p)
    for k, (nm, pn) in enumerate((('CX', 'center'), ('CY', 'center'))):
        _drive(ins[nm], plane, PREFIX + pn, k)
    for k, nm in enumerate(('RX', 'RY')):
        _drive(ins[nm], plane, PREFIX + 'radius', k)
    for i in range(n):
        _drive(ins[f'P{i}'], plane, f'{PREFIX}stop_{i}_pos')
        for k, ch in enumerate('RGBA'):
            _drive(ins[f'{ch}{i}'], plane, f'{PREFIX}stop_{i}', k)
    m.color = m.join_color(node.outputs['R'], node.outputs['G'], node.outputs['B'])
    m.alpha = node.outputs['Alpha']
    core._effects(m, effects)
    layer = core._finish_layer(plane, m, z, opacity, blend, collection, blur, soft, pixelate, 'radial')
    plane['k2d_source'] = json.dumps({
        'rect': [x, y, w, h], 'shape': shape, 'size': size if isinstance(size, str) else list(np_list(size)),
        'center': center if isinstance(center, str) or center is None else list(center), 'repeating': bool(repeating),
        'stops': [[p, list(c)] for p, c in st]})
    return layer


def np_list(v):
    return [v] if isinstance(v, (int, float)) else [float(a) for a in v]


def _is_num(v):
    return isinstance(v, numbers.Real) and not isinstance(v, bool)


def key_radial(layer, *args, frame=None, center=None, radius=None, curve=None):
    """Key a radial gradient layer at `frame`: `center` = (x, y) px from the rect's top-left, `radius` = a number (circle) or
    (rx, ry) px. Only the given values are keyed. Keying a radius turns the size explicit (the first key holds backwards,
    like every keyed property); keywords stay live while only the centre is keyed. Hard cut by default, `curve` = CSS easing of
    the segment starting at this key.

    Call forms (all equal, told apart by the type of the first positional argument; a call that fits none raises):
    `key_radial(L, center, radius, frame[, curve])` (convention; None skips a value), `key_radial(L, center=.., radius=..,
    frame=..)`, and the legacy `key_radial(L, frame, center, radius[, curve])` / `key_radial(L, frame, center=..)`."""
    if args:
        if _is_num(args[0]):                      # legacy: frame first
            names = ('frame', 'center', 'radius', 'curve')
            vals = args
        elif len(args) >= 3 and (args[0] is None or isinstance(args[0], (tuple, list))) and _is_num(args[2]):
            names = ('center', 'radius', 'frame', 'curve')         # convention: values, then frame
            vals = args
        else:
            raise TypeError('key_radial: use key_radial(layer, center, radius, frame) (None skips a value), '
                            'key_radial(layer, center=.., radius=.., frame=..) or the legacy key_radial(layer, frame, center, radius)')
        if len(vals) > len(names):
            raise TypeError('key_radial: too many positional arguments')
        given = dict(zip(names, vals))
        cur = dict(frame=frame, center=center, radius=radius, curve=curve)
        for n in given:
            if (n == 'curve' and curve is not None) or (n != 'curve' and cur[n] is not None):
                raise TypeError(f'key_radial: {n} given twice')
        frame, center, radius, curve = (given.get(n, cur[n]) for n in ('frame', 'center', 'radius', 'curve'))
    core._need_frame('key_radial', frame)
    o = _obj_of(layer)
    if o['k2d_kind'] != 'radial':
        raise ValueError('not a radial gradient layer')
    if center is not None:
        _key_prop(o, PREFIX + 'center', [float(center[0]), float(center[1])], frame, curve)
    if radius is not None:
        rx, ry = (float(radius), float(radius)) if isinstance(radius, (int, float)) else (float(radius[0]), float(radius[1]))
        node = o.data.materials[0].node_tree.nodes['Radial']
        node.inputs['Size'].default_value = 0.0
        _key_prop(o, PREFIX + 'radius', [rx, ry], frame, curve)
    return layer


def key_stop(layer, index, *args, frame=None, color=None, alpha=None, position=None, curve=None):
    """Key stop `index` of a radial gradient layer: `color` (any `core.rgba` colour; its own alpha is used unless `alpha` is
    given), `alpha`, `position` (fraction of the gradient ray). Only the given values are keyed.

    Call forms (equal): `key_stop(L, i, color, frame[, curve])` (convention: the colour, then the frame),
    `key_stop(L, i, alpha=.., position=.., frame=..)` (values by keyword), and the legacy `key_stop(L, i, frame, color, alpha,
    position, curve)`. Told apart by type (a colour is never a plain number, a frame always is); anything else raises."""
    if args:
        if _is_num(args[0]):
            names = ('frame', 'color', 'alpha', 'position', 'curve')
        elif len(args) >= 2 and _is_num(args[1]):
            names = ('color', 'frame', 'curve')
        else:
            raise TypeError('key_stop: use key_stop(layer, index, color, frame), key_stop(layer, index, <values by keyword>, '
                            'frame=..) or the legacy key_stop(layer, index, frame, color, ...)')
        if len(args) > len(names):
            raise TypeError('key_stop: too many positional arguments')
        given = dict(zip(names, args))
        cur = dict(frame=frame, color=color, alpha=alpha, position=position, curve=curve)
        for n in given:
            if cur[n] is not None:
                raise TypeError(f'key_stop: {n} given twice')
        frame, color, alpha, position, curve = (given.get(n, cur[n]) for n in ('frame', 'color', 'alpha', 'position', 'curve'))
    core._need_frame('key_stop', frame)
    o = _obj_of(layer)
    name = f'{PREFIX}stop_{index}'
    if name not in o:
        raise ValueError(f'the gradient has no stop {index}')
    if color is not None or alpha is not None:
        if color is not None:
            c = core.rgba(color, 1.0 if alpha is None else alpha)
            if alpha is not None:
                c = tuple(c[:3]) + (float(alpha),)
        else:
            c = tuple(_current(o, name, frame)[:3]) + (float(alpha),)
        _key_prop(o, name, list(c), frame, curve)
    if position is not None:
        _key_prop(o, name + '_pos', float(position), frame, curve)
    return layer


# ================================================================== SVG path data

_NUM = re.compile(r'[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?')


def parse_path(d):
    """SVG path data -> absolute segments: ``('M', x, y)``, ``('L', x, y)``, ``('C', x1, y1, x2, y2, x, y)``,
    ``('Q', x1, y1, x, y)``, ``('A', rx, ry, rot_deg, large, sweep, x, y, x0, y0)`` (x0, y0 = start), ``('Z',)``. All commands
    M L H V C S Q T A Z in absolute and relative form; implicit repeats, compact numbers and arc flags without separators."""
    s = d if isinstance(d, str) else ''
    n = len(s)
    pos = 0
    segs = []

    def skip():
        nonlocal pos
        while pos < n and s[pos] in ' \t\r\n,':
            pos += 1

    def num():
        nonlocal pos
        skip()
        m = _NUM.match(s, pos)
        if not m:
            raise ValueError(f'path data: number expected at {pos}: {s[pos:pos + 12]!r}')
        pos = m.end()
        return float(m.group())

    def flag():
        nonlocal pos
        skip()
        if pos < n and s[pos] in '01':
            pos += 1
            return int(s[pos - 1])
        raise ValueError(f'path data: arc flag (0 or 1) expected at {pos}')

    cx = cy = sx = sy = 0.0
    last = None             # previous command letter (upper), for S / T reflection
    lc = (0.0, 0.0)         # previous control point
    cmd = None
    started = False
    while True:
        skip()
        if pos >= n:
            break
        ch = s[pos]
        if ch.isalpha():
            cmd = ch
            pos += 1
            if cmd in 'Zz':
                if started:
                    segs.append(('Z',))
                    cx, cy = sx, sy
                last = 'Z'
                continue
        elif cmd is None or cmd in 'Zz':
            raise ValueError(f'path data: command expected at {pos}')
        rel = cmd.islower()
        c = cmd.upper()
        if c not in 'MLHVCSQTA':
            raise ValueError(f'path data: unknown command {cmd!r}')
        if not started and c != 'M':
            raise ValueError('path data must start with M')
        ox, oy = (cx, cy) if rel else (0.0, 0.0)
        if c == 'M':
            x, y = num() + ox, num() + oy
            segs.append(('M', x, y))
            cx, cy, sx, sy = x, y, x, y
            started = True
            cmd = 'l' if rel else 'L'
            last = 'M'
            continue
        if c == 'L':
            x, y = num() + ox, num() + oy
            segs.append(('L', x, y))
            cx, cy = x, y
        elif c == 'H':
            x = num() + ox
            segs.append(('L', x, cy))
            cx = x
        elif c == 'V':
            y = num() + oy
            segs.append(('L', cx, y))
            cy = y
        elif c == 'C':
            x1, y1, x2, y2, x, y = (num() + ox, num() + oy, num() + ox, num() + oy, num() + ox, num() + oy)
            segs.append(('C', x1, y1, x2, y2, x, y))
            lc, cx, cy = (x2, y2), x, y
        elif c == 'S':
            rx_, ry_ = (2 * cx - lc[0], 2 * cy - lc[1]) if last in ('C', 'S') else (cx, cy)
            x2, y2, x, y = num() + ox, num() + oy, num() + ox, num() + oy
            segs.append(('C', rx_, ry_, x2, y2, x, y))
            lc, cx, cy = (x2, y2), x, y
        elif c == 'Q':
            x1, y1, x, y = num() + ox, num() + oy, num() + ox, num() + oy
            segs.append(('Q', x1, y1, x, y))
            lc, cx, cy = (x1, y1), x, y
        elif c == 'T':
            x1, y1 = (2 * cx - lc[0], 2 * cy - lc[1]) if last in ('Q', 'T') else (cx, cy)
            x, y = num() + ox, num() + oy
            segs.append(('Q', x1, y1, x, y))
            lc, cx, cy = (x1, y1), x, y
        else:   # A
            rx_, ry_, rot = num(), num(), num()
            large, sweep = flag(), flag()
            x, y = num() + ox, num() + oy
            segs.append(('A', rx_, ry_, rot, large, sweep, x, y, cx, cy))
            cx, cy = x, y
        last = c
    if not segs:
        raise ValueError('empty path data')
    return segs


def _arc_center(x0, y0, rx, ry, rot, large, sweep, x, y):
    """SVG implementation notes F.6.5: -> (cx, cy, rx, ry, phi, theta1, dtheta) or None for a degenerate arc (a line)."""
    rx, ry = abs(rx), abs(ry)
    if (x0 == x and y0 == y) or rx == 0 or ry == 0:
        return None
    phi = math.radians(rot % 360.0)
    cp, sp = math.cos(phi), math.sin(phi)
    dx, dy = (x0 - x) / 2.0, (y0 - y) / 2.0
    x1p, y1p = cp * dx + sp * dy, -sp * dx + cp * dy
    lam = x1p * x1p / (rx * rx) + y1p * y1p / (ry * ry)
    if lam > 1:
        sq = math.sqrt(lam)
        rx, ry = rx * sq, ry * sq
    num_ = rx * rx * ry * ry - rx * rx * y1p * y1p - ry * ry * x1p * x1p
    den = rx * rx * y1p * y1p + ry * ry * x1p * x1p
    coef = math.sqrt(max(0.0, num_ / den)) * (-1.0 if large == sweep else 1.0)
    cxp, cyp = coef * rx * y1p / ry, -coef * ry * x1p / rx
    cx = cp * cxp - sp * cyp + (x0 + x) / 2.0
    cy = sp * cxp + cp * cyp + (y0 + y) / 2.0

    def ang(ux, uy, vx, vy):
        return math.atan2(ux * vy - uy * vx, ux * vx + uy * vy)
    t1 = ang(1, 0, (x1p - cxp) / rx, (y1p - cyp) / ry)
    dt = ang((x1p - cxp) / rx, (y1p - cyp) / ry, (-x1p - cxp) / rx, (-y1p - cyp) / ry)
    if not sweep and dt > 0:
        dt -= 2 * math.pi
    elif sweep and dt < 0:
        dt += 2 * math.pi
    return cx, cy, rx, ry, phi, t1, dt


def _arc_cubics(seg):
    """('A', ...) -> list of ('C', ...) (pieces of at most 90 degrees) or one ('L', x, y) for a degenerate arc."""
    _, rx, ry, rot, large, sweep, x, y, x0, y0 = seg
    ac = _arc_center(x0, y0, rx, ry, rot, large, sweep, x, y)
    if ac is None:
        return [('L', x, y)]
    cx, cy, rx, ry, phi, t1, dt = ac
    cp, sp = math.cos(phi), math.sin(phi)
    n = max(1, int(math.ceil(abs(dt) / (math.pi / 2) - 1e-9)))
    step = dt / n
    k = 4.0 / 3.0 * math.tan(step / 4.0)

    def pt(t, dx=0.0, dy=0.0):
        ex, ey = rx * math.cos(t), ry * math.sin(t)
        return (cx + cp * ex - sp * ey, cy + sp * ex + cp * ey)

    def der(t):
        ex, ey = -rx * math.sin(t), ry * math.cos(t)
        return (cp * ex - sp * ey, sp * ex + cp * ey)
    out = []
    for i in range(n):
        a, b = t1 + i * step, t1 + (i + 1) * step
        p0, p3 = pt(a), pt(b) if i < n - 1 else (x, y)
        d0, d3 = der(a), der(b)
        out.append(('C', p0[0] + k * d0[0], p0[1] + k * d0[1], p3[0] - k * d3[0], p3[1] - k * d3[1], p3[0], p3[1]))
    return out


def _flatten(segs, tol=FLATNESS):
    """Segments -> subpaths: ``{'P': [(x, y)...], 'corner': [bool...], 'closed': bool}``. `corner` marks the real path vertices
    (command ends) where joins apply; points inside a flattened curve are smooth."""
    subs = []
    cur = None
    start = (0.0, 0.0)
    pt = (0.0, 0.0)
    fresh = False

    def begin(p):
        nonlocal cur
        cur = {'P': [p], 'corner': [True], 'closed': False}
        subs.append(cur)

    for sg in segs:
        k = sg[0]
        if k == 'M':
            pt = start = (sg[1], sg[2])
            cur = None
            fresh = True
            continue
        if k == 'Z':
            if cur is not None:
                cur['closed'] = True
            pt = start
            cur = None
            fresh = True
            continue
        if cur is None:
            begin(pt if not fresh else pt)
            fresh = False
        if k == 'L':
            cur['P'].append((sg[1], sg[2]))
            cur['corner'].append(True)
            pt = (sg[1], sg[2])
        elif k == 'Q':
            (x0, y0), (x1, y1), (x2, y2) = pt, (sg[1], sg[2]), (sg[3], sg[4])
            mm = math.hypot(x0 - 2 * x1 + x2, y0 - 2 * y1 + y2)
            n = max(2, int(math.ceil(math.sqrt(0.25 * mm / tol))))
            for i in range(1, n + 1):
                t = i / n
                a, b, c = (1 - t) ** 2, 2 * (1 - t) * t, t * t
                cur['P'].append((a * x0 + b * x1 + c * x2, a * y0 + b * y1 + c * y2))
                cur['corner'].append(i == n)
            pt = (x2, y2)
        elif k == 'C':
            (x0, y0), (x1, y1), (x2, y2), (x3, y3) = pt, (sg[1], sg[2]), (sg[3], sg[4]), (sg[5], sg[6])
            mm = max(math.hypot(x0 - 2 * x1 + x2, y0 - 2 * y1 + y2), math.hypot(x1 - 2 * x2 + x3, y1 - 2 * y2 + y3))
            n = max(2, int(math.ceil(math.sqrt(0.75 * mm / tol))))
            for i in range(1, n + 1):
                t = i / n
                a, b, c, e = (1 - t) ** 3, 3 * (1 - t) ** 2 * t, 3 * (1 - t) * t * t, t ** 3
                cur['P'].append((a * x0 + b * x1 + c * x2 + e * x3, a * y0 + b * y1 + c * y2 + e * y3))
                cur['corner'].append(i == n)
            pt = (x3, y3)
        elif k == 'A':
            x0, y0 = pt
            ac = _arc_center(sg[8], sg[9], sg[1], sg[2], sg[3], sg[4], sg[5], sg[6], sg[7])
            if ac is None:
                if (sg[6], sg[7]) != (x0, y0):
                    cur['P'].append((sg[6], sg[7]))
                    cur['corner'].append(True)
            else:
                cx, cy, rx, ry, phi, t1, dt = ac
                cp, sp = math.cos(phi), math.sin(phi)
                rmax = max(rx, ry)
                dth = 2.0 * math.acos(max(-1.0, min(1.0, 1.0 - tol / max(rmax, tol))))
                n = max(4, int(math.ceil(abs(dt) / max(dth, 1e-3))))
                for i in range(1, n + 1):
                    th = t1 + dt * i / n
                    ex, ey = rx * math.cos(th), ry * math.sin(th)
                    p = (cx + cp * ex - sp * ey, cy + sp * ex + cp * ey) if i < n else (sg[6], sg[7])
                    cur['P'].append(p)
                    cur['corner'].append(i == n)
            pt = (sg[6], sg[7])
    return subs


def path_length(d, tol=FLATNESS):
    """Length in px of SVG path data `d` (sum of the flattened segments; a closed subpath includes its closing segment)."""
    tot = 0.0
    for sp in _flatten(parse_path(d), tol):
        P = sp['P']
        for a, b in zip(P, P[1:]):
            tot += math.hypot(b[0] - a[0], b[1] - a[1])
        if sp['closed'] and len(P) > 1:
            tot += math.hypot(P[0][0] - P[-1][0], P[0][1] - P[-1][1])
    return tot


# ================================================================== bake

_cache_dir = None


def set_cache_dir(path):
    """Folder of the baked-shape cache (``.npz`` per shape). Default: ``$BLENDER2DKITS_SHAPE_CACHE`` or
    ``<system temp>/blender2dkits_shape`` (the folder `text.py` uses for its rasters is ``<temp>/blender2dkits_text``)."""
    global _cache_dir
    _cache_dir = Path(path) if path else None


def cache_dir():
    d = _cache_dir or Path(os.environ.get('BLENDER2DKITS_SHAPE_CACHE') or Path(tempfile.gettempdir()) / 'blender2dkits_shape')
    d.mkdir(parents=True, exist_ok=True)
    return d


def _clean_subpaths(subs, cap):
    """Drop repeated points, close-up duplicates; returns [{'P': ndarray(N,2) float64, 'corner': bool[N], 'closed': bool}].
    A zero-length subpath becomes a tiny horizontal segment when the cap draws something (round / square)."""
    import numpy as np
    out = []
    for sp in subs:
        P, C = [], []
        for p, c in zip(sp['P'], sp['corner']):
            if P and abs(p[0] - P[-1][0]) < 1e-9 and abs(p[1] - P[-1][1]) < 1e-9:
                C[-1] = C[-1] or c
                continue
            P.append(p)
            C.append(c)
        closed = sp['closed']
        if closed and len(P) > 1 and abs(P[0][0] - P[-1][0]) < 1e-9 and abs(P[0][1] - P[-1][1]) < 1e-9:
            P.pop()
            C.pop()
        if len(P) == 1:
            if cap == 'butt':
                continue
            P.append((P[0][0] + 1e-3, P[0][1]))
            C = [False, False]
            closed = False
        if len(P) < 2:
            continue
        out.append({'P': np.asarray(P, np.float64), 'corner': np.asarray(C, bool), 'closed': closed})
    return out


def _edges(sp, with_close):
    P = sp['P']
    n = len(P)
    last = n if (sp['closed'] or with_close) else n - 1
    return [(P[k], P[(k + 1) % n]) for k in range(last)]


def _winding_pts(pts, E1, E2):
    """Winding number at points pts (M,2) of the closed edge set (E1 -> E2), ray towards +x, half-open rule."""
    import numpy as np
    out = np.zeros(len(pts), np.int32)
    for i0 in range(0, len(pts), 256):
        p = pts[i0:i0 + 256]
        y1, y2 = E1[None, :, 1], E2[None, :, 1]
        py = p[:, 1:2]
        cross = (y1 > py) != (y2 > py)
        with np.errstate(divide='ignore', invalid='ignore'):
            xi = E1[None, :, 0] + (py - y1) * (E2[None, :, 0] - E1[None, :, 0]) / (y2 - y1)
        hit = cross & (p[:, 0:1] < xi)
        out[i0:i0 + 256] = (hit * np.where(y2 > y1, 1, -1)).sum(1)
    return out


def _inside_rule(w, rule):
    import numpy as np
    return (w != 0) if rule == 'nonzero' else ((np.abs(w) % 2) == 1)


def _boundary_edges(subs, rule):
    """Edges (E1, E2 arrays) of the fill boundary. For 'nonzero', edges that do not separate inside from outside (inner
    edges of a self-intersecting star, a same-direction loop inside another) are removed: every edge is split where other
    edges cross it and each piece is kept only if the fill state differs on its two sides."""
    import numpy as np
    E = [e for sp in subs for e in _edges(sp, True)]
    E1 = np.array([e[0] for e in E], np.float64)
    E2 = np.array([e[1] for e in E], np.float64)
    if rule == 'evenodd' or len(E) < 3:
        return E1, E2
    if len(E) > 6000:
        warnings.warn('shape: very large path, the interior edges of overlapping parts are not removed from the fill '
                      'distance (faint seams are possible)')
        return E1, E2
    N = len(E)
    R = E2 - E1
    splits = [[] for _ in range(N)]
    for i0 in range(0, N, 128):
        i1 = min(N, i0 + 128)
        A, Ra = E1[i0:i1, None, :], R[i0:i1, None, :]
        B, Rb = E1[None, :, :], R[None, :, :]
        den = Ra[..., 0] * Rb[..., 1] - Ra[..., 1] * Rb[..., 0]
        dd = B - A
        with np.errstate(divide='ignore', invalid='ignore'):
            t = (dd[..., 0] * Rb[..., 1] - dd[..., 1] * Rb[..., 0]) / den
            u = (dd[..., 0] * Ra[..., 1] - dd[..., 1] * Ra[..., 0]) / den
        ok = (np.abs(den) > 1e-12) & (t > 1e-9) & (t < 1 - 1e-9) & (u > 1e-9) & (u < 1 - 1e-9)
        ii, jj = np.nonzero(ok)
        for a, bb in zip(ii, jj):
            splits[i0 + a].append(float(t[a, bb]))
    P1, P2 = [], []
    for k in range(N):
        ts = [0.0] + sorted(splits[k]) + [1.0]
        for a, b in zip(ts, ts[1:]):
            if b - a > 1e-9:
                P1.append(E1[k] + R[k] * a)
                P2.append(E1[k] + R[k] * b)
    P1, P2 = np.array(P1), np.array(P2)
    mid = (P1 + P2) / 2
    tv = P2 - P1
    ln = np.maximum(np.hypot(tv[:, 0], tv[:, 1]), 1e-12)
    nrm = np.stack([-tv[:, 1], tv[:, 0]], 1) / ln[:, None]
    eps = np.minimum(0.005, 0.25 * ln)[:, None]
    wl = _winding_pts(mid + nrm * eps, E1, E2)
    wr = _winding_pts(mid - nrm * eps, E1, E2)
    keep = _inside_rule(wl, rule) != _inside_rule(wr, rule)
    return P1[keep], P2[keep]


def _winding_grid(subs, x0, y0, W, H, rule):
    import numpy as np
    cnt = np.zeros((H, W + 1), np.int32)
    for sp in subs:
        for (ax, ay), (bx, by) in _edges(sp, True):
            if ay == by:
                continue
            lo, hi = min(ay, by), max(ay, by)
            j0 = max(0, int(math.ceil(lo - y0 - 0.5)))
            j1 = min(H - 1, int(math.ceil(hi - y0 - 0.5)) - 1)
            if j1 < j0:
                continue
            rows = np.arange(j0, j1 + 1)
            yc = y0 + rows + 0.5
            xi = ax + (yc - ay) * (bx - ax) / (by - ay)
            k = np.clip(np.ceil(xi - x0 - 0.5), 0, W).astype(np.int64)
            np.add.at(cnt, (rows, k), 1 if by > ay else -1)
    tot = cnt.sum(1, keepdims=True)
    return (tot - np.cumsum(cnt, 1))[:, :W]


def _unsigned_dist(E1, E2, x0, y0, W, H, margin):
    import numpy as np
    D = np.full((H, W), margin, np.float32)
    for (ax, ay), (bx, by) in zip(E1, E2):
        wx0 = max(0, int(math.floor(min(ax, bx) - margin - x0)))
        wx1 = min(W, int(math.ceil(max(ax, bx) + margin - x0)))
        wy0 = max(0, int(math.floor(min(ay, by) - margin - y0)))
        wy1 = min(H, int(math.ceil(max(ay, by) + margin - y0)))
        if wx1 <= wx0 or wy1 <= wy0:
            continue
        X = (x0 + np.arange(wx0, wx1, dtype=np.float32) + 0.5)[None, :]
        Y = (y0 + np.arange(wy0, wy1, dtype=np.float32) + 0.5)[:, None]
        ex, ey = bx - ax, by - ay
        den = max(ex * ex + ey * ey, 1e-12)
        t = np.clip(((X - ax) * ex + (Y - ay) * ey) / den, 0, 1)
        d = np.hypot(X - (ax + t * ex), Y - (ay + t * ey))
        sub = D[wy0:wy1, wx0:wx1]
        np.minimum(sub, d, out=sub)
    return D


def _stroke_bake(subs, x0, y0, W, H, margin, dash_out=None):
    """Stroke data per pixel centre: distance to the nearest stroke point (clamped at `margin`), its arc length `s` (px along
    the concatenated subpaths), `E` (signed overshoot past an open end: > 0 past the end, < 0 before the start, 0 elsewhere)
    and the corner-join record (offset from the nearest vertex, directions in / out) for pixels whose nearest point is a
    real vertex. Returns D, S, E, J (or None), total length.
    `dash_out` (a dict): also fills ``dash_out['D']`` (H, W, 4) for stroke-dasharray: the arc length from the start of the
    nearest point's own subpath (SVG restarts the dash pattern on every subpath), that subpath's length, its closed flag, and
    a vertex flag (1 = the nearest point is a corner vertex inside the subpath, 2 = the start / end vertex of a closed one)."""
    import numpy as np
    D = np.full((H, W), margin, np.float32)
    Sg = np.zeros((H, W), np.float32)
    Ea = np.zeros((H, W), np.float32)
    jf = np.zeros((H, W), bool)
    jq = np.zeros((H, W, 2), np.float32)
    ja = np.zeros((H, W, 2), np.float32)
    s0 = 0.0
    any_join = False
    if dash_out is not None:
        Sl = np.zeros((H, W), np.float32)
        Ls = np.zeros((H, W), np.float32)
        Cl = np.zeros((H, W), np.float32)
        Vf = np.zeros((H, W), np.float32)
    for sp in subs:
        P, closed, corner = sp['P'], sp['closed'], sp['corner']
        n = len(P)
        ne = n if closed else n - 1
        sub_len = float(sum(np.hypot(*(P[(k + 1) % n] - P[k])) for k in range(ne)))
        sl0 = 0.0
        dirs = []
        for k in range(ne):
            v = P[(k + 1) % n] - P[k]
            dirs.append(v / max(np.hypot(*v), 1e-12))
        for k in range(ne):
            a, b = P[k], P[(k + 1) % n]
            e = b - a
            ln = float(np.hypot(*e))
            sk = k
            ek = (k + 1) % n
            start_kind = 'cap' if (not closed and k == 0) else ('join' if corner[sk] else 'smooth')
            end_kind = 'cap' if (not closed and k == ne - 1) else ('join' if corner[ek] else 'smooth')
            if start_kind == 'join':
                al = (math.atan2(dirs[k - 1][1], dirs[k - 1][0]), math.atan2(dirs[k][1], dirs[k][0]))
            if end_kind == 'join':
                kn = (k + 1) % ne if closed else k + 1
                ae = (math.atan2(dirs[k][1], dirs[k][0]), math.atan2(dirs[kn][1], dirs[kn][0]))
            wx0 = max(0, int(math.floor(min(a[0], b[0]) - margin - x0)))
            wx1 = min(W, int(math.ceil(max(a[0], b[0]) + margin - x0)))
            wy0 = max(0, int(math.floor(min(a[1], b[1]) - margin - y0)))
            wy1 = min(H, int(math.ceil(max(a[1], b[1]) + margin - y0)))
            if wx1 > wx0 and wy1 > wy0:
                X = (x0 + np.arange(wx0, wx1, dtype=np.float32) + 0.5)[None, :]
                Y = (y0 + np.arange(wy0, wy1, dtype=np.float32) + 0.5)[:, None]
                tu = ((X - a[0]) * e[0] + (Y - a[1]) * e[1]) / (ln * ln)
                t = np.clip(tu, 0, 1)
                d = np.hypot(X - (a[0] + t * e[0]), Y - (a[1] + t * e[1])).astype(np.float32)
                sl = (slice(wy0, wy1), slice(wx0, wx1))
                upd = d < D[sl]
                if upd.any():
                    D[sl][upd] = d[upd]
                    Sg[sl][upd] = (s0 + t * ln)[upd] if np.ndim(t) else s0
                    ev = np.zeros(d.shape, np.float32)
                    jv = np.zeros(d.shape, bool)
                    qx = np.zeros(d.shape, np.float32)
                    qy = np.zeros(d.shape, np.float32)
                    a1 = np.zeros(d.shape, np.float32)
                    a2 = np.zeros(d.shape, np.float32)
                    ms = tu <= 0
                    me = tu >= 1
                    if start_kind == 'join':
                        jv |= ms
                        qx = np.where(ms, X - a[0], qx)
                        qy = np.where(ms, Y - a[1], qy)
                        a1 = np.where(ms, al[0], a1)
                        a2 = np.where(ms, al[1], a2)
                    if end_kind == 'join':
                        jv |= me
                        qx = np.where(me, X - b[0], qx)
                        qy = np.where(me, Y - b[1], qy)
                        a1 = np.where(me, ae[0], a1)
                        a2 = np.where(me, ae[1], a2)
                    if start_kind == 'cap' or end_kind == 'cap':
                        # signed distance past the nearest open end, stored for pixels within 1.5 px inside it as
                        # sign * (distance + 2): the sign says which end, 0 = no data
                        cs_ = -tu * ln if start_kind == 'cap' else np.full(tu.shape, -1e9, np.float32)
                        ce_ = (tu - 1) * ln if end_kind == 'cap' else np.full(tu.shape, -1e9, np.float32)
                        e_ = np.maximum(cs_, ce_)
                        ev = np.where(e_ >= -1.5, np.where(ce_ >= cs_, 1.0, -1.0) * (e_ + 2.0), 0.0).astype(np.float32)
                    Ea[sl][upd] = ev[upd]
                    if dash_out is not None:
                        Sl[sl][upd] = (sl0 + t * ln)[upd]
                        Ls[sl][upd] = sub_len
                        Cl[sl][upd] = 1.0 if closed else 0.0
                        vf = np.zeros(d.shape, np.float32)
                        if start_kind == 'join':
                            vf = np.where(ms, 1.0, vf)
                        if end_kind == 'join':
                            vf = np.where(me, 1.0, vf)
                        if closed and k == 0:
                            vf = np.where(ms, 2.0, vf)
                        if closed and k == ne - 1:
                            vf = np.where(me, 2.0, vf)
                        Vf[sl][upd] = vf[upd]
                    jf[sl][upd] = jv[upd]
                    jq[sl][..., 0][upd] = qx[upd]
                    jq[sl][..., 1][upd] = qy[upd]
                    ja[sl][..., 0][upd] = a1[upd]
                    ja[sl][..., 1][upd] = a2[upd]
                    any_join |= bool(jv[upd].any())
            s0 += ln
            sl0 += ln
    if dash_out is not None:
        Alt = _corner_alt(subs, x0, y0, W, H, margin, D, Sl)
        dash_out['D'] = np.concatenate([np.stack([Sl, Ls, Cl, Vf], -1), Alt], -1)
    J = None
    if any_join:
        J = np.zeros((H, W, 4), np.float32)
        J[..., 0], J[..., 1] = jq[..., 0], jq[..., 1]
        J[..., 2] = np.where(jf, ja[..., 0] + 10.0, 0.0)
        J[..., 3] = ja[..., 1]
    return D, Sg, Ea, J, s0


def _corner_alt(subs, x0, y0, W, H, margin, D, Sl):
    """(H, W, 4): for pixels on the inner side of a corner (inside both adjacent segments' strips), the projection on the
    segment that is NOT the nearest one: its subpath-local arc length, its distance, its arc length along the concatenated
    subpaths; distance 1e6 = none. A dash that stops near a corner still covers those pixels through the other segment."""
    import numpy as np
    out = np.zeros((H, W, 4), np.float32)
    out[..., 1] = 1e6
    s0 = 0.0
    for sp in subs:
        P, closed, corner = sp['P'], sp['closed'], sp['corner']
        n = len(P)
        ne = n if closed else n - 1
        lens = [float(np.hypot(*(P[(k + 1) % n] - P[k]))) for k in range(ne)]
        starts = [0.0]
        for ln_ in lens[:-1]:
            starts.append(starts[-1] + ln_)
        verts = [v for v in range(n) if (closed or 0 < v < n - 1) and (corner[v] or (closed and v == 0))]
        for v in verts:
            k_in, k_out = (v - 1) % ne, v % ne
            V = P[v]
            wx0, wx1 = max(0, int(math.floor(V[0] - margin - x0))), min(W, int(math.ceil(V[0] + margin - x0)))
            wy0, wy1 = max(0, int(math.floor(V[1] - margin - y0))), min(H, int(math.ceil(V[1] + margin - y0)))
            if wx1 <= wx0 or wy1 <= wy0:
                continue
            X = (x0 + np.arange(wx0, wx1, dtype=np.float64) + 0.5)[None, :]
            Y = (y0 + np.arange(wy0, wy1, dtype=np.float64) + 0.5)[:, None]
            res = []
            for k in (k_in, k_out):
                a, b = P[k], P[(k + 1) % n]
                e = b - a
                ln_ = lens[k]
                tu = ((X - a[0]) * e[0] + (Y - a[1]) * e[1]) / (ln_ * ln_)
                dist = np.abs((X - a[0]) * e[1] - (Y - a[1]) * e[0]) / ln_
                res.append((tu, dist, starts[k] + tu * ln_))
            (t1, d1, s1), (t2, d2, s2) = res
            both = (t1 >= 0) & (t1 <= 1) & (t2 >= 0) & (t2 <= 1) & (d1 <= margin) & (d2 <= margin)
            sl = (slice(wy0, wy1), slice(wx0, wx1))
            Dm = D[sl].astype(np.float64)
            near = (np.abs(d1 - Dm) < 1e-3) | (np.abs(d2 - Dm) < 1e-3)       # the nearest point is on one of the two
            Sm = Sl[sl].astype(np.float64)
            is_in = np.abs(Sm - s1) <= np.abs(Sm - s2)                       # ... which one: by its arc length (ties too)
            alt_d = np.where(is_in, d2, d1)
            alt_s = np.where(is_in, s2, s1)
            cur = out[sl]
            upd = both & near & (alt_d < cur[..., 1])
            cur[..., 0][upd] = alt_s[upd]
            cur[..., 1][upd] = alt_d[upd]
            cur[..., 2][upd] = (s0 + alt_s)[upd]
        s0 += sum(lens)
    return out


def _store_image(name, arr_top_first):
    import numpy as np
    a = np.ascontiguousarray(arr_top_first, np.float32)
    h, w = a.shape[:2]
    img = bpy.data.images.get(name)
    if img is not None and tuple(img.size) == (w, h):
        return img
    if img is not None:
        bpy.data.images.remove(img)
    img = bpy.data.images.new(name, w, h, alpha=True, float_buffer=True, is_data=True)
    img.colorspace_settings.name = 'Non-Color'
    img.alpha_mode = 'CHANNEL_PACKED'
    img.pixels.foreach_set(np.ascontiguousarray(a[::-1]).ravel())
    img.update()
    try:
        img.pack()
    except RuntimeError:
        pass
    return img


def _bake(subs, fill_rule, rect, margin, want_fill, want_stroke, want_dash=False):
    """-> (A (H,W,4): fill signed distance, stroke distance, s, E; J (H,W,4) or None; total length, key), cached on disk.
    `want_dash`: a 5th item, the dash image D (see `_stroke_bake`); the cache key of a path without dashes is unchanged."""
    import numpy as np
    x0, y0, W, H = rect
    want_dash = bool(want_dash and want_stroke)
    key = hashlib.sha1(json.dumps([BAKE_VERSION, [[sp['P'].round(5).tolist(), sp['corner'].tolist(), sp['closed']] for sp in subs],
                                   fill_rule, list(rect), margin, want_fill, want_stroke] + (['dash3'] if want_dash else []))
                       .encode()).hexdigest()[:16]
    f = cache_dir() / f'shape_{key}.npz'
    if f.exists():
        try:
            z = np.load(f)
            out = (z['A'], (z['J'] if 'J' in z.files else None), float(z['L']), key)
            return out + (z['D'],) if want_dash else out
        except Exception:
            pass
    A = np.zeros((H, W, 4), np.float32)
    A[..., 0] = margin
    A[..., 1] = margin
    J, total = None, 0.0
    dash_out = {} if want_dash else None
    if want_stroke:
        D, Sg, Ea, J, total = _stroke_bake(subs, x0, y0, W, H, margin, dash_out)
        A[..., 1], A[..., 2], A[..., 3] = D, Sg, Ea
    else:
        for sp in subs:
            for e in _edges(sp, False):
                total += float(np.hypot(*(e[1] - e[0])))
    if want_fill:
        E1, E2 = _boundary_edges(subs, fill_rule)
        fd = _unsigned_dist(E1, E2, x0, y0, W, H, margin)
        w = _winding_grid(subs, x0, y0, W, H, fill_rule)
        A[..., 0] = np.where(_inside_rule(w, fill_rule), -fd, fd)
    extra = {'D': dash_out['D']} if want_dash else {}
    if J is not None:
        np.savez_compressed(f, A=A, J=J, L=np.float64(total), **extra)
    else:
        np.savez_compressed(f, A=A, L=np.float64(total), **extra)
    return (A, J, total, key, dash_out['D']) if want_dash else (A, J, total, key)


# ================================================================== path shader

def _cdf(b, u, a, bb):
    """Fraction of a 1 px square whose projection on the edge normal is <= u (u: signed distance from the pixel centre, in
    px); a = max(|nx|, |ny|), bb = min(|nx|, |ny|). The trapezoid of `core._strip`: exact coverage of a straight edge."""
    two_ab = b.mul(b.mul(a, bb), 2.0)
    s = b.mul(b.add(a, bb), 0.5)
    p = b.mul(b.sub(a, bb), 0.5)
    p2 = b.mul(p, 2.0)

    def clampb(x, lo, hi):
        return b.mn(b.mx(x, lo), hi)
    t1 = clampb(b.add(u, s), 0.0, bb)
    t3 = clampb(b.sub(u, p), 0.0, bb)
    mid = clampb(b.add(u, p), 0.0, p2)
    up = b.div(b.sub(b.mul(t1, t1), b.mul(t3, t3)), two_ab)
    return b.add(up, b.div(b.add(mid, t3), a))


def _ab(b, gx, gy):
    """(a, b) of the unit normal from a gradient (gx, gy): a = max(|n|) >= 0.7071, b = min(|n|) >= 1e-4."""
    ln = b.mx(b.hyp(gx, gy), 1e-9)
    nx, ny = b.ab(b.div(gx, ln)), b.ab(b.div(gy, ln))
    return b.mx(b.mx(nx, ny), 0.7071), b.mx(b.mn(nx, ny), 1e-4)


def _has_input(group, name):
    return any(getattr(it, 'in_out', None) == 'INPUT' and it.name == name for it in group.interface.items_tree)


def ensure_path_group(img_a, img_j, img_d=None, n_dash=0, img_d2=None, closed_any=True):
    """`blender2dkits.shape_path.<image>[.j][.d<n>]`: fill + stroke coverage of a baked path. Inputs: W, H (px, image size), Width,
    Trim Start, Trim End (0..1 of the total length), Total Length (px), Fill R G B A, Stroke R G B A, Has Fill, Has Stroke,
    Join (0 round, 1 miter, 2 bevel), Cap (0 butt, 1 round, 2 square), Miter Limit. Outputs R G B Alpha (straight colour).
    With the dash images `img_d` / `img_d2` and `n_dash` (even) dash lengths: also Dash Offset, Dash Scale (px per dash unit)
    and Dash 1 .. Dash n (SVG stroke-dasharray / stroke-dashoffset, measured along each subpath). The nodes for closed subpaths
    (`closed_any`) and for the inner side of corners (`img_d2`) are only built when the path has them.
    Last inputs: Trim Offset (turns, AE Trim Paths Offset / 360): shifts [Trim Start, Trim End] along the path, wrapping past
    the end back to the start; Offset Mode (0/1 switch, not keyed): 1 = the AE trim (clamped start / end, wrap-around) on every
    frame, 0 = only where Trim Offset != 0, so a layer that never uses an offset renders as before, value for value;
    Closed Loop (build time, 1 = the path is one closed subpath: the AE trim is measured around the loop). A group of that
    name saved without these (older blender2dkits) is left alone for the layers that use it; a new one named `<name>.o` is
    built."""
    name = (f'blender2dkits.shape_path.{img_a.name}' + ('.j' if img_j is not None else '')
            + (f'.d{n_dash}' + ('c' if closed_any else '') + ('a' if img_d2 is not None else '') if img_d is not None else ''))
    g = bpy.data.node_groups.get(name)
    if g is not None and not _has_input(g, 'Offset Mode'):
        name += '.o'
        g = bpy.data.node_groups.get(name)
    if g is not None:
        return g
    ins = [('W', 100.0), ('H', 100.0), ('Width', 2.0), ('Trim Start', 0.0), ('Trim End', 1.0), ('Total Length', 100.0),
           ('Fill R', 0.0), ('Fill G', 0.0), ('Fill B', 0.0), ('Fill A', 1.0),
           ('Stroke R', 0.0), ('Stroke G', 0.0), ('Stroke B', 0.0), ('Stroke A', 1.0),
           ('Has Fill', 0.0), ('Has Stroke', 0.0), ('Join', 1.0), ('Cap', 0.0), ('Miter Limit', 4.0)]
    if img_d is not None:
        ins += [('Dash Offset', 0.0), ('Dash Scale', 1.0)] + [(f'Dash {k + 1}', 1.0) for k in range(n_dash)]
    ins += [('Trim Offset', 0.0), ('Offset Mode', 0.0), ('Closed Loop', 0.0)]   # last: older input indices stay the same
    t, b, i, go = _new_group(name, ins, ['R', 'G', 'B', 'Alpha'])
    uv = b.node('ShaderNodeTexCoord').outputs['UV']
    sep = b.node('ShaderNodeSeparateXYZ')
    t.links.new(uv, sep.inputs[0])
    u, v = sep.outputs[0], sep.outputs[1]
    du, dv = b.div(1.0, i['W']), b.div(1.0, i['H'])

    def tex(image, interp, uu, vv):
        n = b.node('ShaderNodeTexImage')
        n.image, n.interpolation, n.extension = image, interp, 'EXTEND'
        t.links.new(_combine_xyz(b, uu, vv), n.inputs[0])
        r, g, bl = _split_color(b, n.outputs['Color'])
        return r, g, bl, n.outputs['Alpha']
    c_r, c_g, _c_b, _c_a = tex(img_a, 'Linear', u, v)
    xp_r, xp_g, _, _ = tex(img_a, 'Linear', b.add(u, du), v)
    xm_r, xm_g, _, _ = tex(img_a, 'Linear', b.sub(u, du), v)
    yp_r, yp_g, _, _ = tex(img_a, 'Linear', u, b.sub(v, dv))
    ym_r, ym_g, _, _ = tex(img_a, 'Linear', u, b.add(v, dv))
    _, _, s_px, e_ov = tex(img_a, 'Closest', u, v)
    if img_j is not None:
        q_x, q_y, al1, al2 = tex(img_j, 'Closest', u, v)
    else:
        q_x = q_y = al1 = al2 = 0.0
    hw = b.mul(i['Width'], 0.5)
    # ---- fill: exact straight-edge coverage from the signed distance and its gradient direction
    af, bf = _ab(b, b.sub(xp_r, xm_r), b.sub(yp_r, ym_r))     # central difference of the signed distance
    cov_fill = b.mul(b.sat(_cdf(b, b.mul(c_r, -1.0), af, bf)), i['Has Fill'])
    # ---- stroke
    D = c_g
    # direction across the stroke: central difference of D^2 (= 2 D grad D, so it also points the right way on and next to the
    # centre line, where D itself has a kink)
    ag, bg = _ab(b, b.sub(b.mul(xp_g, xp_g), b.mul(xm_g, xm_g)), b.sub(b.mul(yp_g, yp_g), b.mul(ym_g, ym_g)))
    L = i['Total Length']
    a_cut = b.mul(i['Trim Start'], L)
    b_cut = b.mul(i['Trim End'], L)
    has_s = b.gt(i['Trim Start'], 1e-6)
    has_e = b.lt(i['Trim End'], 1.0 - 1e-6)
    d_s = b.sub(b.sub(a_cut, s_px), b.mul(b.sub(1.0, has_s), 1e7))
    d_e = b.sub(b.sub(s_px, b_cut), b.mul(b.sub(1.0, has_e), 1e7))
    wrap_cut, use_off, vis_off = _trim_offset_cut(b, i, L)
    e_raw = b.ab(e_ov)
    cap_flag = b.gt(e_raw, 0.25)
    e_sgn = b.sub(e_raw, 2.0)                 # signed distance past the open end (negative = still inside)
    e_abs = b.mul(b.mx(e_sgn, 0.0), cap_flag)
    d_r = b.sub(e_sgn, b.mul(b.sub(1.0, cap_flag), 1e7))
    cutd = b.mx(d_s, d_e)                     # signed distance past a trim cut (negative = still drawn)
    cutd = b.sel(use_off, wrap_cut(s_px), cutd)   # AE trim with offset (switched off: the line above, exactly)
    if img_d is not None:
        alt_s, alt_d, alt_sc, _ = tex(img_d2, 'Closest', u, v) if img_d2 is not None else (None, None, None, None)
        cd_eff, dash_join, cd_alt = _dash_cut(b, i, tex(img_d, 'Closest', u, v), n_dash, alt_s, closed_any)
        cutd = b.mx(cutd, cd_eff)             # dashes and trim intersect (1-D intervals on the same s)
    delta = b.mx(cutd, d_r)                   # ... or past an open end
    trim_zone = b.gt(cutd, -0.5)
    zone = b.gt(delta, -0.5)
    a_rnd, b_rnd = b.sel(trim_zone, 1.0, ag), b.sel(trim_zone, 1e-4, bg)   # round: radial gradient is exact at real ends

    def band(dist, aa, bb):
        return b.sat(b.sub(_cdf(b, b.sub(hw, dist), aa, bb), _cdf(b, b.sub(b.mul(hw, -1.0), dist), aa, bb)))
    perp = b.sqrt(b.mx(b.sub(b.mul(D, D), b.mul(e_abs, e_abs)), 0.0))
    dd = b.mx(cutd, 0.0)
    if img_d is not None:
        # past an open end, a dash that stops short of the end is that much further away along the path: the distances
        # add (e + dd), they do not combine in quadrature (only dash groups, so undashed layers render as before)
        cov_round = band(b.hyp(perp, b.add(e_abs, dd)), a_rnd, b_rnd)
        delta = b.add(delta, b.mn(dd, e_abs))
    else:
        cov_round = band(b.hyp(D, dd), a_rnd, b_rnd)
    # a cut is perpendicular to the path, so its footprint trapezoid has the same (a, b) as the stroke edges' direction
    cov_butt = b.mul(band(perp, ag, bg), b.sat(_cdf(b, b.mul(delta, -1.0), ag, bg)))
    cov_sq = b.mul(band(perp, ag, bg), b.sat(_cdf(b, b.sub(hw, delta), ag, bg)))
    m_r = b.mul(b.gt(i['Cap'], 0.5), b.lt(i['Cap'], 1.5))
    m_s = b.gt(i['Cap'], 1.5)
    cov_cap = b.add(b.add(b.mul(cov_butt, b.sub(b.sub(1.0, m_r), m_s)), b.mul(cov_round, m_r)), b.mul(cov_sq, m_s))
    # ---- corner joins (miter / bevel): the wedge outside the vertex, from the baked offset and the two directions
    jflag = b.gt(al1, 5.0)
    a1 = b.sub(al1, 10.0)
    d1x, d1y = b.op('COSINE', a1), b.op('SINE', a1)
    d2x, d2y = b.op('COSINE', al2), b.op('SINE', al2)
    cr = b.sub(b.mul(d1x, d2y), b.mul(d1y, d2x))
    sg = b.op('SIGN', cr)
    n1x, n1y = b.mul(sg, d1y), b.mul(sg, b.mul(d1x, -1.0))
    n2x, n2y = b.mul(sg, d2y), b.mul(sg, b.mul(d2x, -1.0))
    in_wedge = b.mul(b.mul(jflag, b.gt(b.dot(q_x, q_y, d1x, d1y), -0.02)), b.lt(b.dot(q_x, q_y, d2x, d2y), 0.02))
    bx_, by_ = b.add(n1x, n2x), b.add(n1y, n2y)
    cosh = b.mul(b.hyp(bx_, by_), 0.5)                      # cos(turn / 2)
    mx_, my_ = b.div(bx_, b.mx(b.hyp(bx_, by_), 1e-6)), b.div(by_, b.mx(b.hyp(bx_, by_), 1e-6))
    m1 = b.sub(hw, b.dot(q_x, q_y, n1x, n1y))                # distance inside the two strips of the segments
    m2 = b.sub(hw, b.dot(q_x, q_y, n2x, n2y))
    cov_bevel = b.sat(b.add(b.mn(b.sub(b.mul(hw, cosh), b.dot(q_x, q_y, mx_, my_)), b.mn(m1, m2)), 0.5))
    cov_miter = b.sat(b.add(b.mn(m1, m2), 0.5))
    use_miter = b.mul(b.lt(i['Join'], 1.5), b.lt(b.div(1.0, b.mx(cosh, 1e-6)), i['Miter Limit']))
    cov_join = b.mul(b.sel(use_miter, cov_miter, cov_bevel), b.sat(b.sub(0.5, cutd)))
    straight = b.lt(b.ab(cr), 1e-3)
    use_join = b.mul(b.mul(in_wedge, b.gt(i['Join'], 0.5)), b.sub(1.0, straight))
    if img_d is not None:
        use_join = b.mul(use_join, dash_join)
    cov_stroke = b.sel(use_join, cov_join, cov_cap)
    if img_d2 is not None:
        # inner side of a corner: the stroke of the other segment there, with its own dash / trim state
        d_sa = b.sub(b.sub(a_cut, alt_sc), b.mul(b.sub(1.0, has_s), 1e7))
        d_ea = b.sub(b.sub(alt_sc, b_cut), b.mul(b.sub(1.0, has_e), 1e7))
        cut_a = b.mx(b.sel(use_off, wrap_cut(alt_sc), b.mx(d_sa, d_ea)), cd_alt)
        ca_round = band(b.hyp(alt_d, b.mx(cut_a, 0.0)), ag, bg)
        ca_butt = b.mul(band(alt_d, ag, bg), b.sat(_cdf(b, b.mul(cut_a, -1.0), ag, bg)))
        ca_sq = b.mul(band(alt_d, ag, bg), b.sat(_cdf(b, b.sub(hw, cut_a), ag, bg)))
        cov_a = b.add(b.add(b.mul(ca_butt, b.sub(b.sub(1.0, m_r), m_s)), b.mul(ca_round, m_r)), b.mul(ca_sq, m_s))
        cov_stroke = b.mx(cov_stroke, b.mul(cov_a, b.lt(alt_d, 1e5)))
    vis = b.sel(use_off, vis_off, b.gt(i['Trim End'], i['Trim Start']))
    cov_stroke = b.mul(b.mul(cov_stroke, vis), i['Has Stroke'])
    # ---- paint: fill, then stroke over it (premultiplied source-over)
    fa = b.mul(cov_fill, i['Fill A'])
    sa = b.mul(cov_stroke, i['Stroke A'])
    rest = b.mul(fa, b.sub(1.0, sa))
    alpha = b.add(sa, rest)
    inv = b.div(1.0, b.mx(alpha, 1e-6))
    for k, ch in enumerate('RGB'):
        pm = b.add(b.mul(sa, i[f'Stroke {ch}']), b.mul(rest, i[f'Fill {ch}']))
        t.links.new(b.sat(b.mul(pm, inv)), go.inputs[k])
    t.links.new(b.sat(alpha), go.inputs[3])
    b.arrange()
    return t


def _trim_offset_cut(b, i, L):
    """AE Trim Paths offset. Returns (cut(s) -> signed distance past the trimmed interval (px along the path, negative =
    drawn), use_off (0/1: Offset Mode on or Trim Offset != 0), vis (0/1: something is drawn)).

    Start / end are clamped to 0..1 and swapped when start > end (as AE and Lottie do), shifted by the offset (turns) and
    taken modulo 1: a = (start + offset) mod 1,
    b = a + (end - start). b <= 1: one interval [a, b] (no cut at a = 0 / b = 1: the path ends take their caps). b > 1: two
    intervals [a, 1] and [0, b - 1]; the distance is the smaller of the two, and the path end / start between them are not
    cuts, so an open path draws two pieces, each with its caps, and a closed one runs through its start point.
    Closed Loop = 1 (the path is one closed subpath): the distance is measured around the loop, (s - a L) mod L, so the
    start point is an ordinary point: no gap, no cap, and a cut that lands on it is anti-aliased on both sides.
    end - start >= 1: the whole path, no cut anywhere. Used only when Offset Mode is on or the offset is not 0, so a layer
    that never uses an offset renders exactly as before."""
    big = 1e7
    off = i['Trim Offset']
    use_off = b.mx(b.gt(b.ab(off), 0.0), b.gt(i['Offset Mode'], 0.5))
    ts0, te0 = b.sat(i['Trim Start']), b.sat(i['Trim End'])
    ts, te = b.mn(ts0, te0), b.mx(ts0, te0)  # start past end: swapped, as AE / Lottie do
    span = b.sub(te, ts)
    a0 = b.op('FLOORED_MODULO', b.add(ts, off), 1.0)
    a0 = b.mul(a0, b.lt(a0, 1.0))            # float rounding of a tiny negative start: 1.0 is 0
    b0 = b.add(a0, span)
    full = b.gt(span, 1.0 - 1e-6)
    wrap = b.gt(b0, 1.0 + 1e-6)
    A = b.mul(a0, L)
    B = b.mul(b0, L)
    B2 = b.mul(b.sub(b0, 1.0), L)
    SP = b.mul(span, L)
    off_a = b.mul(b.lt(a0, 1e-6), big)       # no cut at the path start / end
    off_b = b.mul(b.gt(b0, 1.0 - 1e-6), big)
    loop = b.gt(i['Closed Loop'], 0.5)

    def cut(s):
        one = b.mx(b.sub(b.sub(A, s), off_a), b.sub(b.sub(s, B), off_b))
        two = b.mn(b.sub(A, s), b.sub(s, B2))
        u = b.op('FLOORED_MODULO', b.sub(s, A), L)                 # around a closed loop
        cyc = b.sel(b.gt(u, SP), b.mn(b.sub(u, SP), b.sub(L, u)), b.mul(b.mn(u, b.sub(SP, u)), -1.0))
        return b.sel(full, -big, b.sel(loop, cyc, b.sel(wrap, two, one)))
    return cut, use_off, b.gt(span, 0.0)


def _dash_cut(b, i, dtex, n_dash, alt_s=None, closed_any=True):
    """Signed distance (px along the path, negative = inside a dash) of the shaded pixel's nearest point from the dashes of its
    subpath, as the trim cut uses it, and a 0/1 factor that allows a miter / bevel join.

    The pattern runs from the subpath start: u = (s + offset) mod period. The nearest dash is in this period or the first of
    the next / the last of the previous one; each is cut to [0, subpath length] (a dash past an open end does not exist).
    On a closed subpath the distance also runs around the loop (the first dash seen from the end, the last seen from the start),
    and a dash that covers both s = 0 and s = length is one dash over the start point (joined there).
    At a corner vertex (dash image flag 1) the dash is either continuous through the vertex (the whole corner is drawn, join
    included) or it ends there: a butt cap draws nothing past the vertex, round / square caps keep the distance (the cap
    around the vertex). Flag 2 = the start / end vertex of a closed subpath: continuous only when the dash covers both sides.
    Returns (distance, join factor, distance at `alt_s` or None)."""
    s_l, s_len, closed, vflag = dtex
    sc = i['Dash Scale']
    vals = [b.mul(i[f'Dash {k + 1}'], sc) for k in range(n_dash)]
    per = vals[0]
    for vv in vals[1:]:
        per = b.add(per, vv)
    invalid = b.lt(per, 1e-6)                # all zero (or keyed to zero): a solid stroke, as SVG does
    per_s = b.mx(per, 1e-6)
    off = b.mul(i['Dash Offset'], sc)
    ivals = []
    acc = 0.0
    for j in range(n_dash // 2):
        a_j = acc
        b_j = b.add(a_j, vals[2 * j])
        acc = b.add(b_j, vals[2 * j + 1])
        ivals.append((a_j, b_j))
    ext = ivals + [(b.add(ivals[0][0], per_s), b.add(ivals[0][1], per_s)),
                   (b.sub(ivals[-1][0], per_s), b.sub(ivals[-1][1], per_s))]
    big = 1e7

    def phase(x):
        return b.op('FLOORED_MODULO', b.add(x, off), per_s)

    def c_open(x):
        """signed distance from arc length x to the dashes cut to [0, length] (+big when none is near)."""
        uu = phase(x)
        shift = b.sub(x, uu)
        best = None
        for a_, b_ in ext:
            A, B = b.add(a_, shift), b.add(b_, shift)
            d = b.mx(b.sub(b.mx(A, 0.0), x), b.sub(x, b.mn(B, s_len)))
            empty = b.mx(b.gt(A, s_len), b.lt(B, 0.0))
            # a dash of positive length that only touches an end (starts at the length / ends at 0) draws nothing there
            touch = b.mul(b.gt(b.sub(B, A), 1e-6), b.mx(b.gt(A, b.sub(s_len, 1e-3)), b.lt(B, 1e-3)))
            empty = b.mx(empty, touch)
            d = b.sel(empty, big, d)
            best = d if best is None else b.mn(best, d)
        return best

    def raw(x):
        """(signed distance to the uncut pattern, distance back to the start / on to the end of the dash containing x)."""
        uu = phase(x)
        sd = back = fwd = None
        for a_, b_ in ext:
            d = b.mx(b.sub(a_, uu), b.sub(uu, b_))
            inside = b.lt(d, 1e-9)
            bk = b.add(b.sub(uu, a_), b.mul(b.sub(1.0, inside), big))
            fw = b.add(b.sub(b_, uu), b.mul(b.sub(1.0, inside), big))
            sd = d if sd is None else b.mn(sd, d)
            back = bk if back is None else b.mn(back, bk)
            fwd = fw if fwd is None else b.mn(fwd, fw)
        return sd, back, fwd
    if closed_any:
        sd0, _bk0, fw0 = raw(0.0)
        sdl, bkl, _fwl = raw(s_len)
        cont_close = b.mul(b.mul(b.lt(sd0, -1e-3), b.lt(sdl, -1e-3)), b.gt(closed, 0.5))
        not_closed = b.mul(b.lt(closed, 0.5), big)
        seam_off = b.mul(b.sub(1.0, cont_close), big)
    else:
        cont_close = 0.0

    def cd_at(x):
        cd = c_open(x)
        if not closed_any:
            return cd
        cd = b.mn(cd, b.add(c_open(b.sub(x, s_len)), not_closed))          # around the loop: the first dash seen from the end
        cd = b.mn(cd, b.add(c_open(b.add(x, s_len)), not_closed))          # ... and the last dash seen from the start
        # one dash over the start point: [-back(L), fwd(0)] near s = 0, [L - back(L), L + fwd(0)] near s = L
        seam = b.mn(b.mx(b.sub(b.mul(bkl, -1.0), x), b.sub(x, fw0)),
                    b.mx(b.sub(b.sub(s_len, bkl), x), b.sub(x, b.add(s_len, fw0))))
        return b.mn(cd, b.add(seam, seam_off))
    cd = cd_at(s_l)
    cd_alt = None if alt_s is None else b.sel(invalid, -big, cd_at(alt_s))
    at_close = b.gt(vflag, 1.5)
    is_vert = b.gt(vflag, 0.5)
    cont = b.sel(at_close, cont_close, b.lt(cd, -1e-3))
    is_butt = b.lt(i['Cap'], 0.5)
    cd_v = b.sel(cont, -big, b.sel(is_butt, big, cd))
    # keep the precise value on the "else" side of every select (c * (a - b) + b is exact for c = 0)
    cd_eff = b.sel(invalid, -big, b.sel(is_vert, cd_v, cd))
    join_ok = b.sel(invalid, 1.0, cont)
    return cd_eff, join_ok, cd_alt


def _norm_dash(dasharray, what='dasharray'):
    """SVG stroke-dasharray -> list of floats with an even count (an odd list is repeated), or None for no dashing
    ('none', empty, all zero). Accepts a list / tuple of numbers or a string ('5 3', '5,3'). Negative values raise."""
    if dasharray is None:
        return None
    if isinstance(dasharray, str):
        t = dasharray.strip()
        if t in ('', 'none'):
            return None
        vals = [float(v) for v in re.split(r'[\s,]+', t) if v]
    elif isinstance(dasharray, numbers.Number):
        vals = [float(dasharray)]
    else:
        vals = [float(v) for v in dasharray]
    if any(not math.isfinite(v) for v in vals):
        raise ValueError(f'{what} values must be finite (got {dasharray!r})')
    if any(v < 0 for v in vals):
        raise ValueError(f'{what} values must not be negative (got {dasharray!r})')
    if not vals or sum(vals) <= 0:
        return None
    if len(vals) % 2:
        vals = vals * 2
    if len(vals) > 64:
        raise ValueError(f'{what} has {len(vals)} values (after repeating an odd list); at most 64 are supported')
    return vals


def _check(name, val, allowed):
    if val not in allowed:
        raise ValueError(f'{name} must be one of {allowed} (got {val!r})')


# ================================================================== gradient paints (SVG linearGradient / radialGradient)

_IDENT = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
_SPREADS = ('pad', 'reflect', 'repeat')
_UNITS = ('userSpaceOnUse', 'objectBoundingBox')


def _mat_inv(m):
    a, b, c, d, e, f = m
    det = a * d - b * c
    if abs(det) < 1e-12:
        return None
    return (d / det, -b / det, -c / det, a / det, (c * f - d * e) / det, (b * e - a * f) / det)


def _as_matrix(transform):
    """None | (a, b, c, d, e, f) | SVG transform string -> 6-tuple (x' = a x + c y + e, y' = b x + d y + f)."""
    if transform is None:
        return _IDENT
    if isinstance(transform, str):
        def _w(msg):
            raise ValueError(msg)
        return _parse_transform(transform, _w)
    m = tuple(float(v) for v in transform)
    if len(m) != 6:
        raise ValueError('transform: a 6-number matrix (a, b, c, d, e, f) or an SVG transform string')
    return m


def _svg_stops(stops):
    """Stops [(offset, colour[, alpha]), ...] -> [(offset, (r, g, b, a))]: missing offsets filled in like CSS, then (SVG rule)
    each offset clamped to 0..1 and raised to the largest offset before it."""
    rows = _norm_stops(stops)
    return [(min(max(p, 0.0), 1.0), tuple(float(v) for v in c)) for p, c in rows]


def _paint_dict(kind, geo, stops, spread, units, transform):
    _check('spread', spread, _SPREADS)
    _check('units', units, _UNITS)
    st = _svg_stops(stops)
    tr = transform if (transform is None or isinstance(transform, str)) else [float(v) for v in _as_matrix(transform)]
    if isinstance(tr, str):
        _as_matrix(tr)          # validate now
    return dict(type=kind, **{k: float(v) for k, v in geo.items()}, stops=[[p, list(c)] for p, c in st], spread=spread,
                units=units, transform=tr)


def linear(p1, p2=None, stops=None, spread='pad', units='userSpaceOnUse', transform=None):
    """SVG ``<linearGradient>`` paint for `path_layer(fill=..., stroke=...)` (a plain dict, JSON-able; a dict of the same shape
    works too). Colour at a point = the stops sampled at t = its projection on p1 -> p2 (0 at p1, 1 at p2), computed in gradient
    space (so a skewing `transform` skews the bands, as in SVG).

    p1, p2     Separate points or packed flat or nested in p1 (pass stops by keyword): in frame px (`units='userSpaceOnUse'`, default) or fractions of the path's bounding box
               (`units='objectBoundingBox'`, SVG's default for files: (0, 0) top-left, (1, 1) bottom-right of the fill bounds).
    stops      [(offset, colour[, alpha]), ...]: offset a fraction or '40%' (None = spread like CSS); clamped to 0..1 and made
               non-decreasing (SVG). Interpolated in straight (not premultiplied) sRGB, like Chromium's SVG gradients.
    spread     'pad' | 'reflect' | 'repeat' (SVG spreadMethod).
    transform  gradientTransform: (a, b, c, d, e, f) or an SVG transform string; applied after the bounding-box mapping.
    p1 == p2 paints the last stop's colour (SVG rule)."""
    p1, p2 = core._two_points(p1, p2)
    return _paint_dict('linear', dict(x1=p1[0], y1=p1[1], x2=p2[0], y2=p2[1]), stops, spread, units, transform)


def radial(center, r, stops, focal=None, focal_radius=0.0, spread='pad', units='userSpaceOnUse', transform=None):
    """SVG ``<radialGradient>`` paint for `path_layer(fill=..., stroke=...)`: SVG 2 / canvas two-point gradient from the focal
    circle (`focal`, `focal_radius`; t = 0) to the end circle (`center`, `r`; t = 1). `focal` defaults to the centre.
    Units, stops, spread, transform as `linear`. r = 0 paints the last stop's colour (SVG rule). A focal circle that is not
    inside the end circle gives the cone shape of canvas `createRadialGradient` (transparent where no circle covers the point)."""
    fx, fy = (center if focal is None else focal)
    if float(r) < 0 or float(focal_radius) < 0:
        raise ValueError('radial: r and focal_radius must be >= 0')
    return _paint_dict('radial', dict(cx=center[0], cy=center[1], r=r, fx=fx, fy=fy, fr=focal_radius), stops, spread, units,
                       transform)


def _resolve_paint(p, bbox):
    """fill / stroke value of `path_layer` -> None (no paint) | ('solid', rgba) | ('grad', spec). `bbox` = (x, y, w, h) of the
    path in frame px (for objectBoundingBox units). spec: kind, geometry in gradient space, `matrix` (gradient space -> frame
    px), spread index, stops."""
    if p is None:
        return None
    if not isinstance(p, dict):
        return ('solid', core.rgba(p))
    kind = p.get('type')
    _check('gradient type', kind, ('linear', 'radial'))
    spread = p.get('spread', 'pad')
    units = p.get('units', 'userSpaceOnUse')
    _check('spread', spread, _SPREADS)
    _check('units', units, _UNITS)
    st = _svg_stops([tuple(s) for s in p['stops']])
    if all(c == st[0][1] for _, c in st):
        return ('solid', st[0][1])
    last = ('solid', st[-1][1])
    B = _IDENT
    if units == 'objectBoundingBox':
        if bbox is None or bbox[2] <= 0 or bbox[3] <= 0:
            return None                         # SVG: an objectBoundingBox paint on a zero-width / -height shape draws nothing
        B = (float(bbox[2]), 0.0, 0.0, float(bbox[3]), float(bbox[0]), float(bbox[1]))
    M = _mat_mul(B, _as_matrix(p.get('transform')))
    if _mat_inv(M) is None:
        return None
    spec = dict(kind=kind, matrix=M, spread=_SPREADS.index(spread), stops=st)
    if kind == 'linear':
        x1, y1, x2, y2 = (float(p[k]) for k in ('x1', 'y1', 'x2', 'y2'))
        if abs(x2 - x1) < 1e-12 and abs(y2 - y1) < 1e-12:
            return last
        spec.update(x1=x1, y1=y1, x2=x2, y2=y2)
    else:
        cx, cy, r = float(p['cx']), float(p['cy']), float(p['r'])
        fx, fy = float(p.get('fx', cx)), float(p.get('fy', cy))
        fr = float(p.get('fr', 0.0))
        if r < 0 or fr < 0:
            return None
        if r == 0:
            return last
        spec.update(cx=cx, cy=cy, r=r, fx=fx, fy=fy, fr=fr)
    return ('grad', spec)


def ensure_paint_group(n_stops):
    """`blender2dkits.shape_paint.<n>`: SVG gradient paint with n stops, evaluated per pixel. Inputs: W, H (plane px), MA..MF
    (affine map plane px -> gradient space), Kind (0 linear, 1 radial), Spread (0 pad, 1 reflect, 2 repeat); linear: LX, LY, L0
    (t = LX gx + LY gy + L0); radial (two-point, focal circle -> end circle): FX, FY, CDX, CDY (centre - focal), FR, DR
    (r - fr), QA (CDX^2 + CDY^2 - DR^2), Lin (1 when QA = 0); per stop P<i>, R<i> G<i> B<i> A<i> (straight sRGB code values,
    interpolated straight, as Chromium's SVG gradients). Outputs R G B Alpha (straight)."""
    name = f'blender2dkits.shape_paint.{n_stops}'
    if name in bpy.data.node_groups:
        return bpy.data.node_groups[name]
    ins = [('W', 100.0), ('H', 100.0), ('MA', 1.0), ('MB', 0.0), ('MC', 0.0), ('MD', 1.0), ('ME', 0.0), ('MF', 0.0),
           ('Kind', 0.0), ('Spread', 0.0), ('LX', 1.0), ('LY', 0.0), ('L0', 0.0),
           ('FX', 0.0), ('FY', 0.0), ('CDX', 0.0), ('CDY', 0.0), ('FR', 0.0), ('DR', 1.0), ('QA', -1.0), ('Lin', 0.0)]
    for i in range(n_stops):
        ins += [(f'P{i}', i / max(n_stops - 1, 1)), (f'R{i}', 0.0), (f'G{i}', 0.0), (f'B{i}', 0.0), (f'A{i}', 1.0)]
    t, b, i_, go = _new_group(name, ins, ['R', 'G', 'B', 'Alpha'])
    px, py = _local_px(b, i_['W'], i_['H'])
    gx = b.add(b.add(b.mul(i_['MA'], px), b.mul(i_['MC'], py)), i_['ME'])
    gy = b.add(b.add(b.mul(i_['MB'], px), b.mul(i_['MD'], py)), i_['MF'])
    t_lin = b.add(b.add(b.mul(gx, i_['LX']), b.mul(gy, i_['LY'])), i_['L0'])
    # radial: largest t with |p - c(t)| = r(t), r(t) = FR + t DR >= 0  (a t^2 - 2 bq t + cq = 0)
    pdx, pdy = b.sub(gx, i_['FX']), b.sub(gy, i_['FY'])
    bq = b.add(b.dot(pdx, pdy, i_['CDX'], i_['CDY']), b.mul(i_['FR'], i_['DR']))
    cq = b.sub(b.dot(pdx, pdy, pdx, pdy), b.mul(i_['FR'], i_['FR']))
    disc = b.sub(b.mul(bq, bq), b.mul(i_['QA'], cq))
    s = b.sqrt(b.mx(disc, 0.0))
    t1 = b.div(b.add(bq, s), i_['QA'])
    t2 = b.div(b.sub(bq, s), i_['QA'])
    tmax, tmin = b.mx(t1, t2), b.mn(t1, t2)

    def r_ok(tt):
        return b.gt(b.add(i_['FR'], b.mul(tt, i_['DR'])), -1e-6)
    tq = b.sel(r_ok(tmax), tmax, tmin)
    ok_q = b.mul(b.gt(disc, -1e-6), r_ok(tq))
    tl = b.div(cq, b.mul(bq, 2.0))
    ok_l = b.mul(r_ok(tl), b.gt(b.ab(bq), 1e-12))
    t_rad = b.sel(i_['Lin'], tl, tq)
    ok = b.sel(i_['Kind'], b.sel(i_['Lin'], ok_l, ok_q), 1.0)
    tt = b.sel(i_['Kind'], t_rad, t_lin)
    t_rep = b.op('FLOORED_MODULO', tt, 1.0)
    t_ref = b.sub(1.0, b.ab(b.sub(b.op('FLOORED_MODULO', tt, 2.0), 1.0)))
    m_ref = b.mul(b.gt(i_['Spread'], 0.5), b.lt(i_['Spread'], 1.5))
    m_rep = b.gt(i_['Spread'], 1.5)
    tt = b.sel(m_rep, t_rep, b.sel(m_ref, t_ref, tt))
    w = []
    for k in range(n_stops - 1):
        dp = b.mx(b.sub(i_[f'P{k + 1}'], i_[f'P{k}']), 1e-6)
        w.append(b.sat(b.div(b.sub(tt, i_[f'P{k}']), dp)))
    for c, ch in enumerate('RGBA'):
        v = i_[f'{ch}0']
        for k in range(n_stops - 1):
            v = b.add(v, b.mul(b.sub(i_[f'{ch}{k + 1}'], i_[f'{ch}{k}']), w[k]))
        v = b.sat(v)
        if ch == 'A':
            v = b.mul(v, ok)
        t.links.new(v, go.inputs[c])
    b.arrange()
    return t


def _wire_paint(m, path_node, which, spec, rect):
    """Gradient paint group feeding the path group's `<which> R/G/B/A` inputs ('Fill' | 'Stroke')."""
    bx0, by0, W, H = rect
    st = spec['stops']
    g = _group_node(m, ensure_paint_group(len(st)), f'{which} Paint', f'SVG {which.lower()} gradient')
    ins = g.inputs
    Q = _mat_mul(_mat_inv(spec['matrix']), (1.0, 0.0, 0.0, 1.0, float(bx0), float(by0)))
    vals = dict(W=W, H=H, MA=Q[0], MB=Q[1], MC=Q[2], MD=Q[3], ME=Q[4], MF=Q[5], Spread=spec['spread'])
    if spec['kind'] == 'linear':
        ex, ey = spec['x2'] - spec['x1'], spec['y2'] - spec['y1']
        den = ex * ex + ey * ey
        vals.update(Kind=0.0, LX=ex / den, LY=ey / den, L0=-(spec['x1'] * ex + spec['y1'] * ey) / den)
    else:
        cdx, cdy, dr = spec['cx'] - spec['fx'], spec['cy'] - spec['fy'], spec['r'] - spec['fr']
        qa = cdx * cdx + cdy * cdy - dr * dr
        lin = abs(qa) < 1e-9 * max(spec['r'] ** 2, 1e-12)
        vals.update(Kind=1.0, FX=spec['fx'], FY=spec['fy'], CDX=cdx, CDY=cdy, FR=spec['fr'], DR=dr,
                    QA=-1.0 if lin else qa, Lin=1.0 if lin else 0.0)
    for k, v in enumerate(st):
        p, c = v
        vals[f'P{k}'] = p
        for j, ch in enumerate('RGBA'):
            vals[f'{ch}{k}'] = c[j]
    for k, v in vals.items():
        ins[k].default_value = float(v)
    for j, ch in enumerate('RGBA'):
        m.tree.links.new(g.outputs['Alpha' if ch == 'A' else ch], path_node.inputs[f'{which} {ch}'])
    return g


# ================================================================== clip paths

class _ClipHidden(ValueError):
    """The clip path leaves nothing of the shape visible."""


def _norm_clip_path(clip_path):
    """`clip_path` of `path_layer` -> None or [region, ...] (intersected); region = [(d, rule), ...] (union).
    Accepts: path data str | {'d': str, 'rule': 'nonzero'|'evenodd'} | {'union': [str | {'d', 'rule'}, ...]} | a list of these."""
    if clip_path is None:
        return None
    items = clip_path if isinstance(clip_path, (list, tuple)) else [clip_path]

    def one(v):
        if isinstance(v, str):
            return (v, 'nonzero')
        if isinstance(v, dict) and 'd' in v:
            rule = v.get('rule', v.get('clip_rule', 'nonzero'))
            _check('clip rule', rule, ('nonzero', 'evenodd'))
            return (v['d'], rule)
        raise ValueError('clip_path item: path data, {"d": ..., "rule": ...} or {"union": [...]}')
    regs = []
    for it in items:
        if isinstance(it, dict) and 'union' in it:
            regs.append([one(v) for v in it['union']])
        else:
            regs.append([one(it)])
    return regs


def _clip_subs(d):
    return _clean_subpaths(_flatten(parse_path(d)), 'butt')


def _regions_bounds(regions):
    """(x0, y0, x1, y1) bounds of the intersection of the regions' bounds, or None when it is empty."""
    import numpy as np
    box = [-1e18, -1e18, 1e18, 1e18]
    for reg in regions:
        pts = [sp['P'] for d, _ in reg for sp in _clip_subs(d)]
        if not pts:
            return None
        a = np.concatenate(pts)
        box = [max(box[0], a[:, 0].min()), max(box[1], a[:, 1].min()), min(box[2], a[:, 0].max()), min(box[3], a[:, 1].max())]
        if box[2] <= box[0] or box[3] <= box[1]:
            return None
    return box


def _fill_sd(subs, rule, rect, margin):
    import numpy as np
    x0, y0, W, H = rect
    E1, E2 = _boundary_edges(subs, rule)
    fd = _unsigned_dist(E1, E2, x0, y0, W, H, margin)
    w = _winding_grid(subs, x0, y0, W, H, rule)
    return np.where(_inside_rule(w, rule), -fd, fd).astype(np.float32)


def _clip_bake(regions, rect, margin=4):
    """Signed distance (px, < 0 inside) of the clip area (union inside a region, regions intersected) on the pixel centres of
    `rect`; (H, W, 4) float32 with the distance in R. Cached like the path bake."""
    import numpy as np
    x0, y0, W, H = rect
    key = hashlib.sha1(json.dumps([BAKE_VERSION, 'clip', regions, list(rect), margin]).encode()).hexdigest()[:16]
    f = cache_dir() / f'clip_{key}.npz'
    if f.exists():
        try:
            return np.load(f)['C'], key
        except Exception:
            pass
    out = None
    for reg in regions:
        sd = np.full((H, W), float(margin), np.float32)
        for d, rule in reg:
            subs = _clip_subs(d)
            if subs:
                sd = np.minimum(sd, _fill_sd(subs, rule, rect, margin))
        out = sd if out is None else np.maximum(out, sd)
    C = np.zeros((H, W, 4), np.float32)
    C[..., 0] = out
    np.savez_compressed(f, C=C)
    return C, key


def ensure_clip_group(img):
    """`blender2dkits.shape_clip.<image>`: coverage (0..1) of a baked clip area (signed distance in R), exact straight-edge
    pixel coverage like the path fill. Inputs W, H (px, image size); output Coverage."""
    name = f'blender2dkits.shape_clip.{img.name}'
    if name in bpy.data.node_groups:
        return bpy.data.node_groups[name]
    t, b, i, go = _new_group(name, [('W', 100.0), ('H', 100.0)], ['Coverage'])
    uv = b.node('ShaderNodeTexCoord').outputs['UV']
    sep = b.node('ShaderNodeSeparateXYZ')
    t.links.new(uv, sep.inputs[0])
    u, v = sep.outputs[0], sep.outputs[1]
    du, dv = b.div(1.0, i['W']), b.div(1.0, i['H'])

    def tex(uu, vv):
        n = b.node('ShaderNodeTexImage')
        n.image, n.interpolation, n.extension = img, 'Linear', 'EXTEND'
        t.links.new(_combine_xyz(b, uu, vv), n.inputs[0])
        return _split_color(b, n.outputs['Color'])[0]
    c = tex(u, v)
    a, bb = _ab(b, b.sub(tex(b.add(u, du), v), tex(b.sub(u, du), v)), b.sub(tex(u, b.sub(v, dv)), tex(u, b.add(v, dv))))
    t.links.new(b.sat(_cdf(b, b.mul(c, -1.0), a, bb)), go.inputs[0])
    b.arrange()
    return t


def path_layer(name, d, fill=None, stroke=None, stroke_width=2.0, fill_rule='nonzero', linecap='butt', linejoin='miter',
               miterlimit=4.0, trim=(0.0, 1.0), z=1, opacity=1.0, blend='normal', effects=None, max_stroke_width=None,
               clip=None, collection=None, blur=None, soft=None, pixelate=None, flatness=FLATNESS, clip_path=None,
               dasharray=None, dashoffset=0.0, path_length=None, trim_offset=0.0):
    """SVG path with fill and stroke on its own plane (the baked bounds + margin).

    d            SVG path data (M L H V C S Q T A Z, absolute and relative), frame px, y down; or segments from `parse_path`.
    fill, stroke a colour (`core.rgba`: '#rrggbb', (r, g, b[, a]) ...), a gradient (`shape.linear(...)` / `shape.radial(...)`,
                 or the same dict) or None (= none). Fill is painted first, the stroke over it. A gradient paint is fixed at
                 build time (`key_color` refuses it).
    stroke_width px (keyable up to `max_stroke_width`; default `max(4 * stroke_width, 16)`).
    fill_rule    'nonzero' | 'evenodd' (build time).  linecap 'butt' | 'round' | 'square'.  linejoin 'miter' | 'round' | 'bevel'.
    miterlimit   SVG default 4 (build time, with linecap / linejoin: change them by building a new layer).
    trim         (start, end) fractions of the total path length that are stroked (concatenated subpaths); key with `key_trim`.
    trim_offset  turns (1 = 360 deg, AE Trim Paths Offset / 360): moves the stroked part along the path, wrapping past the end
                 back to the start (closed path: no seam; open path: two pieces, each with its caps). Key with
                 `key_trim_offset`. A layer that never gets an offset (0 here, no `key_trim_offset`) renders exactly as before.
    clip         (x, y, w, h) px: bake only this region (default: the path bounds + margin; a shape larger than 8192 px
                 per side needs it). Content outside is not drawn.
    clip_path    SVG-style clip area (frame px): path data, {'d': .., 'rule': 'nonzero'|'evenodd'}, {'union': [those]}, or a list
                 of these (intersected). Anti-aliased like the fill; the plane shrinks to the clip bounds. Raises ValueError
                 when nothing of the shape is left.
    dasharray    SVG stroke-dasharray: dash and gap lengths (px, or path_length units), a list or a string '8 4'; an odd list
                 is repeated; None / 'none' / all zero = solid. Measured along each subpath from its start (the pattern
                 restarts on every subpath, as SVG does); every dash gets the linecap. Build time (the count of values).
    dashoffset   SVG stroke-dashoffset (same units): the pattern starts this far into itself; keyable with `key_dash_offset`.
    path_length  SVG pathLength: dasharray / dashoffset are in units where the whole path is this long (e.g. 1).
    Other parameters as `core.color_layer`. The baked images are packed in the .blend and cached on disk (`cache_dir()`)."""
    import numpy as np
    _check('fill_rule', fill_rule, ('nonzero', 'evenodd'))
    _check('linecap', linecap, ('butt', 'round', 'square'))
    _check('linejoin', linejoin, ('miter', 'round', 'bevel'))
    segs = parse_path(d) if isinstance(d, str) else list(d)
    subs = _clean_subpaths(_flatten(segs, flatness), linecap)
    if not subs:
        raise ValueError('path has no drawable geometry')
    allp = np.concatenate([sp['P'] for sp in subs])
    pbox = (float(allp[:, 0].min()), float(allp[:, 1].min()), float(np.ptp(allp[:, 0])), float(np.ptp(allp[:, 1])))
    f_res, s_res = _resolve_paint(fill, pbox), _resolve_paint(stroke, pbox)
    fc = f_res[1] if f_res and f_res[0] == 'solid' else None
    sc_ = s_res[1] if s_res and s_res[0] == 'solid' else None
    f_grad = f_res[1] if f_res and f_res[0] == 'grad' else None
    s_grad = s_res[1] if s_res and s_res[0] == 'grad' else None
    want_fill, want_stroke = f_res is not None, s_res is not None
    regions = _norm_clip_path(clip_path)
    sw = float(stroke_width)
    msw = float(max_stroke_width) if max_stroke_width is not None else max(4.0 * sw, 16.0)
    if want_stroke and msw < sw:
        raise ValueError('max_stroke_width must be >= stroke_width')
    ext = 1.0
    if linejoin == 'miter':
        ext = max(ext, float(miterlimit))
    if linecap == 'square':
        ext = max(ext, _SQ2)
    margin = int(math.ceil((msw / 2.0 * ext) if want_stroke else 0.0)) + 3
    bx0, by0 = int(math.floor(allp[:, 0].min())) - margin, int(math.floor(allp[:, 1].min())) - margin
    bx1, by1 = int(math.ceil(allp[:, 0].max())) + margin, int(math.ceil(allp[:, 1].max())) + margin
    if clip is not None:
        cx, cy, cw, ch = (int(round(v)) for v in clip)
        bx0, by0, bx1, by1 = max(bx0, cx), max(by0, cy), min(bx1, cx + cw), min(by1, cy + ch)
        if bx1 <= bx0 or by1 <= by0:
            raise ValueError('clip does not overlap the path')
    if regions is not None:
        cb = _regions_bounds(regions)
        if cb is not None:
            bx0, by0 = max(bx0, int(math.floor(cb[0])) - 2), max(by0, int(math.floor(cb[1])) - 2)
            bx1, by1 = min(bx1, int(math.ceil(cb[2])) + 2), min(by1, int(math.ceil(cb[3])) + 2)
        if cb is None or bx1 <= bx0 or by1 <= by0:
            raise _ClipHidden('clip_path leaves nothing of the path visible')
    W, H = bx1 - bx0, by1 - by0
    if W > 8192 or H > 8192:
        raise ValueError(f'path bake area {W} x {H} px is too large: pass clip=(x, y, w, h) (e.g. the frame)')
    dash = _norm_dash(dasharray) if want_stroke else None
    if path_length is not None and not (float(path_length) > 0 and math.isfinite(float(path_length))):
        raise ValueError(f'path_length must be a positive number (got {path_length!r})')
    if dash is not None:
        A, J, total, key, Dd = _bake(subs, fill_rule, (bx0, by0, W, H), margin, want_fill, want_stroke, want_dash=True)
    else:
        A, J, total, key = _bake(subs, fill_rule, (bx0, by0, W, H), margin, want_fill, want_stroke)
    if linejoin == 'round':
        J = None
    img_a = _store_image(f'k2d_shape_{key}_A', A)
    img_j = _store_image(f'k2d_shape_{key}_J', J) if J is not None else None
    img_d = _store_image(f'k2d_shape_{key}_D', Dd[..., :4]) if dash is not None else None
    img_d2 = (_store_image(f'k2d_shape_{key}_D2', Dd[..., 4:])
              if dash is not None and bool((Dd[..., 5] < 1e5).any()) else None)
    for im in (img_d, img_d2):
        if im is not None:
            im.use_half_precision = False      # the GPU gets half floats by default: arc lengths would snap to 1/8 px at 240 px
    m = core.LayerMaterial(name)
    node = _group_node(m, ensure_path_group(img_a, img_j, img_d, len(dash) if dash else 0, img_d2,
                                             any(sp['closed'] for sp in subs)), 'Path', 'SVG path')
    ins = node.inputs
    ins['W'].default_value, ins['H'].default_value = W, H
    ins['Total Length'].default_value = max(total, 1e-6)
    ins['Has Fill'].default_value = 1.0 if want_fill else 0.0
    ins['Has Stroke'].default_value = 1.0 if want_stroke else 0.0
    ins['Join'].default_value = {'round': 0.0, 'miter': 1.0, 'bevel': 2.0}[linejoin]
    ins['Cap'].default_value = {'butt': 0.0, 'round': 1.0, 'square': 2.0}[linecap]
    ins['Miter Limit'].default_value = float(miterlimit)
    ins['Closed Loop'].default_value = 1.0 if (len(subs) == 1 and subs[0]['closed']) else 0.0
    ins['Offset Mode'].default_value = 1.0 if float(trim_offset) != 0.0 else 0.0
    plane = core._plane(name, bx0, by0, W, H, z)
    trim = (float(trim[0]), float(trim[1]))
    plane[PREFIX + 'stroke_width'] = sw
    plane[PREFIX + 'max_stroke_width'] = msw
    plane[PREFIX + 'trim'] = list(trim)
    plane[PREFIX + 'trim_offset'] = float(trim_offset)
    plane[PREFIX + 'fill'] = [float(v) for v in (fc or (0, 0, 0, 1))]
    plane[PREFIX + 'stroke'] = [float(v) for v in (sc_ or (0, 0, 0, 1))]
    _drive(ins['Width'], plane, PREFIX + 'stroke_width')
    _drive(ins['Trim Start'], plane, PREFIX + 'trim', 0)
    _drive(ins['Trim End'], plane, PREFIX + 'trim', 1)
    _drive(ins['Trim Offset'], plane, PREFIX + 'trim_offset')
    if dash is not None:
        ins['Dash Scale'].default_value = (total / float(path_length)) if path_length is not None else 1.0
        plane[PREFIX + 'dasharray'] = [float(v) for v in dash]
        plane[PREFIX + 'dash_offset'] = float(dashoffset)
        _drive(ins['Dash Offset'], plane, PREFIX + 'dash_offset')
        for k in range(len(dash)):
            _drive(ins[f'Dash {k + 1}'], plane, PREFIX + 'dasharray', k)
    for k, chn in enumerate('RGBA'):
        if f_grad is None:
            _drive(ins[f'Fill {chn}'], plane, PREFIX + 'fill', k)
        if s_grad is None:
            _drive(ins[f'Stroke {chn}'], plane, PREFIX + 'stroke', k)
    if f_grad is not None:
        _wire_paint(m, node, 'Fill', f_grad, (bx0, by0, W, H))
    if s_grad is not None:
        _wire_paint(m, node, 'Stroke', s_grad, (bx0, by0, W, H))
    m.color = m.join_color(node.outputs['R'], node.outputs['G'], node.outputs['B'])
    m.alpha = node.outputs['Alpha']
    if regions is not None:
        C, ckey = _clip_bake(regions, (bx0, by0, W, H))
        cnode = _group_node(m, ensure_clip_group(_store_image(f'k2d_shape_{ckey}_C', C)), 'Clip', 'SVG clip-path')
        cnode.inputs['W'].default_value, cnode.inputs['H'].default_value = W, H
        m.alpha = m.op('MULTIPLY', node.outputs['Alpha'], cnode.outputs['Coverage'])
    core._effects(m, effects)
    layer = core._finish_layer(plane, m, z, opacity, blend, collection, blur, soft, pixelate, 'path')
    src = {'d': d if isinstance(d, str) else [list(s) for s in segs], 'fill': _src_paint(fill), 'stroke': _src_paint(stroke),
           'stroke_width': sw, 'fill_rule': fill_rule, 'linecap': linecap, 'linejoin': linejoin, 'miterlimit': float(miterlimit),
           'bake': {'rect': [bx0, by0, W, H], 'margin': margin, 'length': round(total, 4), 'max_stroke_width': msw}}
    if regions is not None:
        src['clip_path'] = [{'union': [{'d': dd, 'rule': rr} for dd, rr in reg]} for reg in regions]
    if dash is not None:
        src['dasharray'] = [float(v) for v in dash]
        src['dashoffset'] = float(dashoffset)
        if path_length is not None:
            src['path_length'] = float(path_length)
    plane['k2d_source'] = json.dumps(src)
    return layer


def _src_paint(p):
    if p is None or isinstance(p, str):
        return p
    if isinstance(p, dict):
        return json.loads(json.dumps(p))
    return [float(v) for v in p]


def key_trim(layer, start, end, frame, curve=None):
    """Key the stroke trim of a path layer: the stroke is drawn between `start` and `end` (fractions 0..1 of the total path
    length). Draw-on = key_trim(L, 0, 0, f0), key_trim(L, 0, 1, f1, ...). Hard cut by default; `curve` = CSS easing of the
    segment starting at this key (`anim.parse_curve`). A trimmed end gets the layer's `linecap`."""
    core._need_frame('key_trim', frame)
    o = _obj_of(layer)
    _key_prop(o, PREFIX + 'trim', [float(start), float(end)], frame, curve)
    return layer


def key_trim_offset(layer, offset, frame, curve=None):
    """Key the trim offset of a path layer, in turns (1 = once around = AE Offset 360 deg; negative runs backwards; any
    size, it wraps). The trimmed part [start, end] moves along the path and wraps past the end back to the start. Spinner:
    trim=(0, 0.25), key_trim_offset(L, 0, f0, curve='linear'), key_trim_offset(L, 1, f1). Hard cut by default; `curve` =
    CSS easing of the segment starting at this key. Switches the layer to the AE trim on every frame (Offset Mode = 1), so a
    key at 0 renders like a key at 1, not like the plain trim."""
    core._need_frame('key_trim_offset', frame)
    o = _obj_of(layer)
    node = o.data.materials[0].node_tree.nodes.get('Path') if o.data.materials else None
    if PREFIX + 'trim_offset' not in o or node is None or 'Offset Mode' not in node.inputs:
        raise ValueError('this path layer was built by an older blender2dkits without a trim offset; build it again')
    node.inputs['Offset Mode'].default_value = 1.0
    _key_prop(o, PREFIX + 'trim_offset', float(offset), frame, curve)
    return layer


def key_dash_offset(layer, offset, frame, curve=None):
    """Key the stroke-dashoffset of a dashed path layer (same units as its `dasharray`: px, or `path_length` units). Marching
    ants: key 0 at f0 and the pattern length at f1 with curve='linear'. Line draw: dasharray=[L, L] (L = the path length,
    or path_length=1 with [1, 1]) and offset L -> 0. The layer must have been built with a dasharray."""
    core._need_frame('key_dash_offset', frame)
    o = _obj_of(layer)
    if PREFIX + 'dash_offset' not in o:
        raise ValueError('the layer was built without a dasharray; build it with dasharray=[...] to key the dash offset')
    _key_prop(o, PREFIX + 'dash_offset', float(offset), frame, curve)
    return layer


def key_stroke_width(layer, width, frame, curve=None):
    """Key the stroke width (px) of a path layer; it must not exceed the layer's `max_stroke_width` (the bake margin)."""
    core._need_frame('key_stroke_width', frame)
    o = _obj_of(layer)
    mx = o.get(PREFIX + 'max_stroke_width')
    if mx is not None and width > mx + 1e-9:
        raise ValueError(f'stroke width {width} exceeds the baked max_stroke_width {mx}; build the layer with a larger '
                         'max_stroke_width')
    _key_prop(o, PREFIX + 'stroke_width', float(width), frame, curve)
    return layer


def key_color(layer, which, color, frame, curve=None, alpha=None):
    """Key the fill or stroke colour of a path layer (`which` = 'fill' | 'stroke'; any `core.rgba` colour, its alpha unless
    `alpha=` is given). The layer must have been built with that paint (a layer made without a stroke does not draw one)."""
    _check('which', which, ('fill', 'stroke'))
    core._need_frame('key_color', frame)
    o = _obj_of(layer)
    node = o.data.materials[0].node_tree.nodes['Path']
    if node.inputs['Has Fill' if which == 'fill' else 'Has Stroke'].default_value < 0.5:
        raise ValueError(f'the layer was built without a {which}')
    if node.inputs['Fill R' if which == 'fill' else 'Stroke R'].is_linked:
        raise ValueError(f'the {which} is a gradient (fixed at build time); build a new layer to change it')
    c = core.rgba(color, 1.0 if alpha is None else alpha)
    if alpha is not None:
        c = tuple(c[:3]) + (float(alpha),)
    _key_prop(o, PREFIX + which, list(c), frame, curve)
    return layer


# ================================================================== SVG files

_NAMED = {'black': '#000000', 'white': '#ffffff', 'red': '#ff0000', 'lime': '#00ff00', 'green': '#008000', 'blue': '#0000ff',
          'yellow': '#ffff00', 'cyan': '#00ffff', 'aqua': '#00ffff', 'magenta': '#ff00ff', 'fuchsia': '#ff00ff',
          'gray': '#808080', 'grey': '#808080', 'silver': '#c0c0c0', 'maroon': '#800000', 'olive': '#808000',
          'purple': '#800080', 'teal': '#008080', 'navy': '#000080', 'orange': '#ffa500', 'pink': '#ffc0cb',
          'brown': '#a52a2a', 'gold': '#ffd700', 'transparent': (0, 0, 0, 0)}


def _paint(val, default, warn, what, current=None):
    """SVG colour value -> colour or None (none); `current` = the `color` property (for currentColor). Paint-server
    references (url(...)) are resolved by `svg_layer`; here they warn and give None."""
    if val is None:
        return default
    v = val.strip().lower()
    if v.endswith('!important'):
        v = v[:-10].strip()
    if v in ('none', ''):
        return None
    if v == 'currentcolor':
        if current and current.strip().lower() != 'currentcolor':
            return _paint(current, '#000000', warn, what)
        return '#000000'
    if v.startswith('url('):
        warn(f'{what}: paint server {val!r} is not supported (use radial_gradient_layer); skipped')
        return None
    if v.startswith('#'):
        h = v[1:]
        if len(h) in (3, 4):
            h = ''.join(c * 2 for c in h)
        if len(h) == 8:
            return (int(h[0:2], 16) / 255, int(h[2:4], 16) / 255, int(h[4:6], 16) / 255, int(h[6:8], 16) / 255)
        return '#' + h
    m = re.fullmatch(r'rgba?\(([^)]*)\)', v)
    if m:
        parts = [p.strip() for p in re.split(r'[,\s/]+', m.group(1).strip()) if p.strip()]
        vals = [float(p[:-1]) / 100 * 255 if p.endswith('%') else float(p) for p in parts[:3]]
        a = float(parts[3][:-1]) / 100 if len(parts) > 3 and parts[3].endswith('%') else (float(parts[3]) if len(parts) > 3 else 1.0)
        return (vals[0] / 255, vals[1] / 255, vals[2] / 255, a)
    if v in _NAMED:
        return _NAMED[v]
    try:
        return core.rgba(v)             # the other CSS named colours, hsl(), ...
    except ValueError:
        pass
    warn(f'{what}: colour {val!r} not understood; skipped')
    return None


def _mat_mul(m, n):
    a, b, c, d, e, f = m
    a2, b2, c2, d2, e2, f2 = n
    return (a * a2 + c * b2, b * a2 + d * b2, a * c2 + c * d2, b * c2 + d * d2, a * e2 + c * f2 + e, b * e2 + d * f2 + f)


def _parse_transform(s, warn):
    m = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    for name, args in re.findall(r'(\w+)\s*\(([^)]*)\)', s or ''):
        v = [float(x) for x in _NUM.findall(args)]
        if name == 'matrix' and len(v) == 6:
            t = tuple(v)
        elif name == 'translate':
            t = (1, 0, 0, 1, v[0], v[1] if len(v) > 1 else 0.0)
        elif name == 'scale':
            t = (v[0], 0, 0, v[1] if len(v) > 1 else v[0], 0, 0)
        elif name == 'rotate':
            r = math.radians(v[0])
            cs, sn = math.cos(r), math.sin(r)
            t = (cs, sn, -sn, cs, 0, 0)
            if len(v) == 3:
                t = _mat_mul(_mat_mul((1, 0, 0, 1, v[1], v[2]), t), (1, 0, 0, 1, -v[1], -v[2]))
        elif name == 'skewX':
            t = (1, 0, math.tan(math.radians(v[0])), 1, 0, 0)
        elif name == 'skewY':
            t = (1, math.tan(math.radians(v[0])), 0, 1, 0, 0)
        else:
            warn(f'transform {name}({args}) not understood; ignored')
            continue
        m = _mat_mul(m, t)
    return m


def _xf_segs(segs, m):
    """Apply the affine matrix to absolute segments (arcs become cubics)."""
    a, b, c, d, e, f = m

    def P(x, y):
        return (a * x + c * y + e, b * x + d * y + f)
    out = []
    for sg in segs:
        if sg[0] == 'A':
            sub = _arc_cubics(sg)
        else:
            sub = [sg]
        for q in sub:
            k = q[0]
            if k in ('M', 'L'):
                out.append((k,) + P(q[1], q[2]))
            elif k == 'C':
                out.append(('C',) + P(q[1], q[2]) + P(q[3], q[4]) + P(q[5], q[6]))
            elif k == 'Q':
                out.append(('Q',) + P(q[1], q[2]) + P(q[3], q[4]))
            else:
                out.append(q)
    return out


def _segs_to_d(segs):
    def f(v):
        return f'{v:.5g}' if abs(v) < 1e5 else f'{v:.8g}'
    parts = []
    for sg in segs:
        if sg[0] == 'Z':
            parts.append('Z')
        else:
            parts.append(sg[0] + ' '.join(f(v) for v in sg[1:]))
    return ' '.join(parts)


def _shape_segs(el, tag, warn):
    g = el.get

    def fl(k, dflt=0.0):
        v = g(k)
        return dflt if v is None else float(_NUM.match(v.strip()).group())
    if tag == 'path':
        return parse_path(g('d', ''))
    if tag == 'rect':
        x, y, w, h = fl('x'), fl('y'), fl('width'), fl('height')
        rx, ry = g('rx'), g('ry')
        rx = fl('rx') if rx is not None else (fl('ry') if ry is not None else 0.0)
        ry = fl('ry') if ry is not None else rx
        rx, ry = min(rx, w / 2), min(ry, h / 2)
        if w <= 0 or h <= 0:
            return None
        if rx <= 0 or ry <= 0:
            return [('M', x, y), ('L', x + w, y), ('L', x + w, y + h), ('L', x, y + h), ('Z',)]
        return [('M', x + rx, y), ('L', x + w - rx, y), ('A', rx, ry, 0, 0, 1, x + w, y + ry, x + w - rx, y),
                ('L', x + w, y + h - ry), ('A', rx, ry, 0, 0, 1, x + w - rx, y + h, x + w, y + h - ry),
                ('L', x + rx, y + h), ('A', rx, ry, 0, 0, 1, x, y + h - ry, x + rx, y + h),
                ('L', x, y + ry), ('A', rx, ry, 0, 0, 1, x + rx, y, x, y + ry), ('Z',)]
    if tag in ('circle', 'ellipse'):
        cx, cy = fl('cx'), fl('cy')
        rx, ry = (fl('r'), fl('r')) if tag == 'circle' else (fl('rx'), fl('ry'))
        if rx <= 0 or ry <= 0:
            return None
        return [('M', cx + rx, cy), ('A', rx, ry, 0, 0, 1, cx, cy + ry, cx + rx, cy),
                ('A', rx, ry, 0, 0, 1, cx - rx, cy, cx, cy + ry), ('A', rx, ry, 0, 0, 1, cx, cy - ry, cx - rx, cy),
                ('A', rx, ry, 0, 0, 1, cx + rx, cy, cx, cy - ry), ('Z',)]
    if tag == 'line':
        return [('M', fl('x1'), fl('y1')), ('L', fl('x2'), fl('y2'))]
    if tag in ('polyline', 'polygon'):
        v = [float(x) for x in _NUM.findall(g('points', ''))]
        if len(v) < 4:
            return None
        pts = list(zip(v[0::2], v[1::2]))
        out = [('M',) + pts[0]] + [('L',) + p for p in pts[1:]]
        return out + ([('Z',)] if tag == 'polygon' else [])
    return None


_STYLE_KEYS = ('fill', 'stroke', 'stroke-width', 'opacity', 'fill-opacity', 'stroke-opacity', 'fill-rule', 'stroke-linecap',
               'stroke-linejoin', 'stroke-miterlimit', 'stroke-dasharray', 'clip-path', 'mask', 'filter', 'visibility',
               'display', 'clip-rule', 'color', 'overflow', 'stop-color', 'stop-opacity', 'stroke-dashoffset')
_INHERITED = ('fill', 'stroke', 'stroke-width', 'fill-opacity', 'stroke-opacity', 'fill-rule', 'stroke-linecap', 'stroke-linejoin',
              'stroke-miterlimit', 'stroke-dasharray', 'visibility', 'clip-rule', 'color', 'stroke-dashoffset')
_SVG_SHAPES = ('path', 'rect', 'circle', 'ellipse', 'line', 'polyline', 'polygon')
_NOT_RENDERED = ('defs', 'title', 'desc', 'metadata', 'style', 'linearGradient', 'radialGradient', 'clipPath', 'mask', 'pattern',
                 'symbol', 'marker', 'script', 'filter', 'stop')
_URL = re.compile(r'url\(\s*[\'"]?#([^\'")\s]+)[\'"]?\s*\)\s*(.*)$', re.S)


def _vb_matrix(vb, w, h, par):
    """viewBox (x, y, w, h) into a viewport w x h with preserveAspectRatio `par` -> matrix."""
    vx, vy, vw, vh = vb
    toks = (par or '').split()
    if toks and toks[0] == 'defer':
        toks = toks[1:]
    align = toks[0] if toks else 'xMidYMid'
    if align == 'none':
        sx, sy = w / vw, h / vh
        return (sx, 0.0, 0.0, sy, -vx * sx, -vy * sy)
    s = max(w / vw, h / vh) if (len(toks) > 1 and toks[1] == 'slice') else min(w / vw, h / vh)
    ax = {'xMin': 0.0, 'xMid': 0.5, 'xMax': 1.0}.get(align[:4], 0.5)
    ay = {'YMin': 0.0, 'YMid': 0.5, 'YMax': 1.0}.get(align[4:], 0.5)
    return (s, 0.0, 0.0, s, -vx * s + (w - vw * s) * ax, -vy * s + (h - vh * s) * ay)


def svg_layer(name, svg, rect=None, z=1, group=True, opacity=1.0, blend='normal', effects=None, z_step=0.01,
              max_stroke_width=None, clip=None, collection=None, blur=None, soft=None, pixelate=None, warn=None):
    """Read an SVG (file path or text) into one `path_layer` per drawn element: path, rect (with rx / ry), circle, ellipse, line,
    polyline, polygon, in nested `g` / `a` with `transform` (matrix, translate, scale, rotate, skewX / Y), `viewBox`, and the
    properties fill, stroke, stroke-width, opacity, fill-opacity, stroke-opacity, fill-rule, stroke-linecap, stroke-linejoin,
    stroke-miterlimit, stroke-dasharray, stroke-dashoffset (with the element's pathLength), color / currentColor, visibility,
    display (as attributes, `style=` or inherited).

    Also: ``<linearGradient>`` / ``<radialGradient>`` paints (``fill="url(#id) [fallback]"``, stroke too) with gradientUnits,
    gradientTransform, spreadMethod pad / reflect / repeat, stop-color / stop-opacity, fx / fy / fr and ``href`` inheritance
    between gradients; ``<use href="#id">`` with x / y / transform (of shapes, groups, ``<symbol>`` with viewBox and
    preserveAspectRatio, nested ``<svg>``; symbol / svg viewports clip their content unless ``overflow="visible"``);
    ``<clipPath>`` (``clip-path="url(#id)"``) with clipPathUnits userSpaceOnUse / objectBoundingBox, its transform, clip-rule,
    ``<use>`` children and a clip-path on the clipPath itself (intersected); group / use ``opacity`` (a nested `core.group`;
    with ``group=False`` it multiplies each element and warns).

    Not supported (skipped with a `UserWarning`, never silently): patterns, masks, filters, text, images, markers,
    CSS classes / stylesheets, clip-path basic shapes, a clip-path on a clipPath child. A transform with
    non-uniform scale or skew scales the stroke width (and dash lengths) by sqrt|det| only. A clip on a group is applied to
    each element.

    rect=(x, y, w, h) maps the viewBox (or the width / height) into that frame rectangle (aspect kept, centred); default 1 user
    unit = 1 px at (0, 0). Returns a `core.Group` of the layers (`group=True`; the elements stack by document order), or the list of
    Layers. `opacity`, `blend`, `effects`, `blur`... apply to the group (or to every layer with `group=False`)."""
    import xml.etree.ElementTree as ET
    msgs = []

    def w_(m):
        msgs.append(m)
        if warn:
            warn(f'shape.svg_layer({name}): {m}')
        else:
            warnings.warn(f'shape.svg_layer({name}): {m}', stacklevel=3)
    text = svg
    if '<' not in svg:
        text = Path(svg).read_text(encoding='utf8')
    root = ET.fromstring(text)

    def tag(e):
        return e.tag.split('}')[-1] if isinstance(e.tag, str) else ''
    if tag(root) != 'svg':
        raise ValueError('not an SVG document')
    ids = {}
    parent = {}
    for e in root.iter():
        i = e.get('id')
        if i is not None and i.strip() not in ids:
            ids[i.strip()] = e
        for c in e:
            parent[c] = e

    def num(v, dflt):
        if v is None:
            return dflt
        m = _NUM.match(str(v).strip())
        return float(m.group()) if m else dflt

    def length(v, ref, dflt=0.0):
        if v is None:
            return dflt
        v = v.strip()
        m = _NUM.match(v)
        if not m:
            return dflt
        x = float(m.group())
        return x / 100.0 * ref if v.endswith('%') else x

    vb = [float(v) for v in _NUM.findall(root.get('viewBox', ''))]
    vp0 = (vb[2], vb[3]) if len(vb) == 4 else (num(root.get('width'), 100.0), num(root.get('height'), 100.0))
    base = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    if rect is not None:
        if len(vb) == 4:
            vx, vy, vw, vh = vb
        else:
            vx = vy = 0.0
            vw = float(_NUM.match(root.get('width', '100')).group())
            vh = float(_NUM.match(root.get('height', '100')).group())
        x, y, w, h = rect
        sc = min(w / vw, h / vh)
        base = (sc, 0.0, 0.0, sc, x + (w - vw * sc) / 2 - vx * sc, y + (h - vh * sc) / 2 - vy * sc)
    elif len(vb) == 4:
        base = (1.0, 0.0, 0.0, 1.0, -vb[0], -vb[1])

    def tr(e):
        return _parse_transform(e.get('transform'), w_)

    def href(e):
        v = e.get('href') or e.get('{http://www.w3.org/1999/xlink}href')
        if v and v.strip().startswith('#'):
            return ids.get(v.strip()[1:]), v
        return None, v

    def own(e):
        o = {}
        for k in _STYLE_KEYS:
            v = e.get(k)
            if v is not None:
                o[k] = v.strip()
        if e.get('style'):
            for decl in e.get('style').split(';'):
                if ':' in decl:
                    k, v = decl.split(':', 1)
                    v = v.strip()
                    if v.endswith('!important'):
                        v = v[:-10].strip()
                    if k.strip() in _STYLE_KEYS:
                        o[k.strip()] = v
        return o

    def style(e, inh):
        st = dict(inh)
        o = own(e)
        for k, v in o.items():
            if k in _INHERITED and v != 'inherit':
                st[k] = v
        return st, o

    def chain_style(e):
        anc = []
        p = parent.get(e)
        while p is not None:
            anc.append(p)
            p = parent.get(p)
        st = {}
        for a in reversed(anc):
            st, _ = style(a, st)
        return style(e, st)

    def viewport(v, use_el, vp):
        """symbol / nested svg -> (matrix into its content incl. x / y, (x, y, w, h) viewport, viewport size for %)."""
        wv = (use_el.get('width') if use_el is not None else None) or v.get('width') or '100%'
        hv = (use_el.get('height') if use_el is not None else None) or v.get('height') or '100%'
        W, H = length(wv, vp[0]), length(hv, vp[1])
        x, y = length(v.get('x'), vp[0]), length(v.get('y'), vp[1])
        m = (1.0, 0.0, 0.0, 1.0, x, y)
        vbv = [float(a) for a in _NUM.findall(v.get('viewBox', ''))]
        nvp = (W, H)
        if len(vbv) == 4 and vbv[2] > 0 and vbv[3] > 0 and W > 0 and H > 0:
            m = _mat_mul(m, _vb_matrix(vbv, W, H, v.get('preserveAspectRatio', 'xMidYMid meet')))
            nvp = (vbv[2], vbv[3])
        return m, (x, y, W, H), nvp

    # ---- bounding boxes (element user space), for objectBoundingBox units
    def geom_pts(e, m, depth=0):
        t = tag(e)
        if depth > 32 or own(e).get('display') == 'none':
            return []
        if t in ('g', 'a', 'svg'):
            if t == 'svg':
                vm, _vp, _n = viewport(e, None, vp0)
                m = _mat_mul(m, vm)
            return [p for c in e for p in geom_pts(c, _mat_mul(m, tr(c)), depth + 1)]
        if t == 'use':
            ref, _ = href(e)
            if ref is None:
                return []
            m2 = _mat_mul(m, (1.0, 0.0, 0.0, 1.0, length(e.get('x'), vp0[0]), length(e.get('y'), vp0[1])))
            if tag(ref) in ('symbol', 'svg'):
                vm, _vp, _n = viewport(ref, e, vp0)
                m3 = _mat_mul(m2, vm)
                return [p for c in ref for p in geom_pts(c, _mat_mul(m3, tr(c)), depth + 1)]
            return geom_pts(ref, _mat_mul(m2, tr(ref)), depth + 1)
        if t not in _SVG_SHAPES:
            return []
        segs = _shape_segs(e, t, w_)
        if not segs:
            return []
        return [p for sp in _flatten(_xf_segs(segs, m)) for p in sp['P']]
    bb_cache = {}

    def bbox_local(e):
        if e not in bb_cache:
            pts = geom_pts(e, _IDENT)
            if not pts:
                bb_cache[e] = None
            else:
                xs, ys = [p[0] for p in pts], [p[1] for p in pts]
                bb_cache[e] = (min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))
        return bb_cache[e]

    # ---- clip paths
    def clip_regions(val, e, exf, depth=0):
        """-> [region, ...] (intersected; region = [(d frame px, rule), ...] union, [] = clips everything) or None (no clip)."""
        m = _URL.match(val.strip())
        if not m:
            w_(f'clip-path {val!r}: only url(#id) references are supported; drawn without it')
            return None
        cp = ids.get(m.group(1))
        if cp is None or tag(cp) != 'clipPath':
            w_(f'clip-path {val!r}: no <clipPath> with that id; drawn without it')
            return None
        M = _mat_mul(exf, tr(cp))
        if (cp.get('clipPathUnits') or '').strip() == 'objectBoundingBox':
            bb = bbox_local(e)
            if bb is None or bb[2] <= 0 or bb[3] <= 0:
                return [[]]
            M = _mat_mul(M, (bb[2], 0.0, 0.0, bb[3], bb[0], bb[1]))
        cst, co = chain_style(cp)
        items = []
        for c in cp:
            ct = tag(c)
            if ct in ('title', 'desc', 'metadata', ''):
                continue
            sst, so = style(c, cst)
            ref, cm = c, _mat_mul(M, tr(c))
            if ct == 'use':
                ref, hv = href(c)
                if ref is None or tag(ref) not in _SVG_SHAPES:
                    w_(f'<use> {hv!r} inside <clipPath>: only shapes can be referenced; ignored')
                    continue
                cm = _mat_mul(_mat_mul(cm, (1.0, 0.0, 0.0, 1.0, length(c.get('x'), vp0[0]), length(c.get('y'), vp0[1]))),
                              tr(ref))
                sst, so2 = style(ref, sst)
                if so2.get('display') == 'none':
                    continue
            elif ct not in _SVG_SHAPES:
                w_(f'<{ct}> inside <clipPath> is not supported; ignored')
                continue
            if so.get('display') == 'none' or sst.get('visibility') in ('hidden', 'collapse'):
                continue
            if so.get('clip-path') not in (None, 'none'):
                w_('clip-path on an element inside <clipPath> is not supported; ignored')
            segs = _shape_segs(ref, tag(ref), w_)
            if not segs:
                continue
            rule = sst.get('clip-rule', 'nonzero')
            items.append((_segs_to_d(_xf_segs(segs, cm)), rule if rule in ('nonzero', 'evenodd') else 'nonzero'))
        regs = [items]
        if co.get('clip-path') not in (None, 'none') and depth < 8:
            sub = clip_regions(co['clip-path'], e, exf, depth + 1)
            if sub is not None:
                regs += sub
        return regs

    # ---- paints
    def gradient(g, e, exf, mult, vp, what):
        chain = [g]
        cur = g
        while True:
            nxt, _ = href(cur)
            if nxt is None or nxt in chain or tag(nxt) not in ('linearGradient', 'radialGradient'):
                break
            chain.append(nxt)
            cur = nxt
        kind = tag(g)

        def attr(k, same_kind=False):
            for gg in chain:
                if same_kind and tag(gg) != kind:
                    continue
                v = gg.get(k)
                if v is not None:
                    return v.strip()
            return None
        src = next((gg for gg in chain if any(tag(c) == 'stop' for c in gg)), None)
        if src is None:
            return None                         # no stops: paint none
        stops, last = [], 0.0
        for s_ in src:
            if tag(s_) != 'stop':
                continue
            ov = (s_.get('offset') or '0').strip()
            off = num(ov, 0.0) / (100.0 if ov.endswith('%') else 1.0)
            off = max(min(max(off, 0.0), 1.0), last)
            last = off
            so = own(s_)
            col = _paint(so.get('stop-color', 'black'), '#000000', w_, f'{what} stop-color', current=so.get('color'))
            c = core.rgba(col if col is not None else (0, 0, 0, 0))
            sop = min(max(num(so.get('stop-opacity'), 1.0), 0.0), 1.0)
            stops.append((off, (c[0], c[1], c[2], c[3] * sop * mult)))
        if len(stops) == 1:
            return stops[0][1]
        units = attr('gradientUnits') or 'objectBoundingBox'
        gt = _parse_transform(attr('gradientTransform'), w_)
        spread = attr('spreadMethod') or 'pad'
        if spread not in _SPREADS:
            spread = 'pad'
        if units == 'userSpaceOnUse':
            B = _IDENT
            refs = {'x': vp[0], 'y': vp[1], 'r': math.sqrt((vp[0] ** 2 + vp[1] ** 2) / 2.0)}

            def L(v, dflt, axis):
                return length(v if v is not None else dflt, refs[axis])
        else:
            bb = bbox_local(e)
            if bb is None or bb[2] <= 0 or bb[3] <= 0:
                return None
            B = (bb[2], 0.0, 0.0, bb[3], bb[0], bb[1])

            def L(v, dflt, axis):
                return length(v if v is not None else dflt, 1.0)
        M = _mat_mul(_mat_mul(exf, B), gt)
        if kind == 'linearGradient':
            return linear((L(attr('x1', True), '0%', 'x'), L(attr('y1', True), '0%', 'y')),
                          (L(attr('x2', True), '100%', 'x'), L(attr('y2', True), '0%', 'y')), stops, spread=spread, transform=M)
        cx, cy = L(attr('cx', True), '50%', 'x'), L(attr('cy', True), '50%', 'y')
        r = L(attr('r', True), '50%', 'r')
        fxv, fyv = attr('fx', True), attr('fy', True)
        fx = cx if fxv is None else L(fxv, '0', 'x')
        fy = cy if fyv is None else L(fyv, '0', 'y')
        fr = L(attr('fr', True), '0%', 'r')
        if r < 0 or fr < 0:
            return None
        return radial((cx, cy), r, stops, focal=(fx, fy), focal_radius=fr, spread=spread, transform=M)

    def paint(val, default, what, st, e, exf, mult, vp):
        if val is None:
            val = default
        if val is None:
            return None
        v = val.strip()
        m = _URL.match(v)
        if m:
            g = ids.get(m.group(1))
            fb = m.group(2).strip()
            if g is not None and tag(g) in ('linearGradient', 'radialGradient'):
                return gradient(g, e, exf, mult, vp, what)
            if g is not None and tag(g) == 'pattern':
                w_(f'{what}: pattern {val!r} is not supported; ' + ('using the fallback colour' if fb else 'not drawn'))
            else:
                w_(f'{what}: paint server {val!r} not found; ' + ('using the fallback colour' if fb else 'not drawn'))
            v = fb or 'none'
        c = _paint(v, None, w_, what, current=st.get('color'))
        if c is None:
            return None
        c = core.rgba(c)
        return c[:3] + (c[3] * mult,)

    # ---- drawing
    layers = []
    sub_n = [0]

    def wrap(members, op, label):
        if op >= 1.0 - 1e-9 or not members or not group:
            return members
        sub_n[0] += 1
        return [core.group(f'{name}.{label}{sub_n[0]:03d}', members, opacity=op, collection=collection)]

    def opac(o):
        return min(max(num(o.get('opacity'), 1.0), 0.0), 1.0)

    def dash_args(st, e, t, k, vp):
        """stroke-dasharray / stroke-dashoffset / pathLength of a shape -> path_layer keywords ({} = solid).
        Lengths are user units (scaled by sqrt|det| into px), % of the normalised viewport diagonal; with a
        pathLength they stay in pathLength units and path_layer scales them by the real length."""
        diag = math.hypot(vp[0], vp[1]) / _SQ2
        toks = [x for x in re.split(r'[\s,]+', st['stroke-dasharray'].strip()) if x]
        vals = [length(x, diag) if _NUM.match(x) else float('nan') for x in toks]
        if any(not math.isfinite(v) or v < 0 for v in vals):
            w_(f'<{t}> stroke-dasharray {st["stroke-dasharray"]!r} is invalid (negative or not a length); drawn solid')
            return {}
        off = length(st.get('stroke-dashoffset'), diag, 0.0)
        if not vals or sum(vals) <= 0:
            return {}
        pl = e.get('pathLength')
        plv = num(pl, None) if pl is not None else None
        if plv is not None and plv <= 0:
            w_(f'<{t}> pathLength {pl!r} is not positive; ignored')
            plv = None
        if plv is not None:
            return {'dasharray': vals, 'dashoffset': off, 'path_length': plv}
        return {'dasharray': [v * k for v in vals], 'dashoffset': off * k}

    def kids(e, xf, st, cl, vp, depth, gop):
        out = []
        for c in e:
            out += draw(c, xf, st, cl, vp, depth, gop)
        return out

    def draw_vp(v, use_el, xf, inh, clips, vp, depth, gop):
        st, o = style(v, inh)
        if o.get('display') == 'none':
            return []
        m, (x, y, W, H), nvp = viewport(v, use_el, vp)
        if W <= 0 or H <= 0:
            return []
        cl = clips
        if o.get('overflow', 'hidden') not in ('visible', 'auto'):
            box = [('M', x, y), ('L', x + W, y), ('L', x + W, y + H), ('L', x, y + H), ('Z',)]
            cl = clips + [[(_segs_to_d(_xf_segs(box, xf)), 'nonzero')]]
        op = opac(o)
        mem = kids(v, _mat_mul(xf, m), st, cl, nvp, depth + 1, gop if group else gop * op)
        return wrap(mem, op, 'svg' if tag(v) == 'svg' else 'symbol')

    def draw(e, xf, inh, clips, vp, depth, gop):
        t = tag(e)
        if t in _NOT_RENDERED or t == '':
            if t in ('mask', 'pattern', 'style', 'marker', 'filter'):
                w_(f'<{t}> is not supported; elements that use it are drawn without it')
            return []
        if depth > 32:
            w_('<use> nesting deeper than 32 (circular reference?); skipped')
            return []
        if t == 'svg':
            return draw_vp(e, None, xf, inh, clips, vp, depth, gop)
        st, o = style(e, inh)
        if o.get('display') == 'none':
            return []
        exf = _mat_mul(xf, tr(e))
        op = opac(o)
        cl = clips
        if o.get('clip-path') not in (None, 'none'):
            r = clip_regions(o['clip-path'], e, exf)
            if r is not None:
                cl = clips + r
        for k in ('mask', 'filter'):
            if o.get(k) not in (None, 'none'):
                w_(f'<{t}> {k} is not supported; ignored')
        sub_gop = gop if group else gop * op
        if t in ('g', 'a'):
            mem = kids(e, exf, st, cl, vp, depth, sub_gop)
            if op < 1.0 - 1e-9 and not group and len(mem) > 1:
                w_(f'<{t}> opacity {op:g} with group=False is applied to each element (overlaps differ from a browser)')
            return wrap(mem, op, 'g')
        if t == 'use':
            ref, hv = href(e)
            if ref is None:
                w_(f'<use> {hv!r}: target not found; skipped')
                return []
            uxf = _mat_mul(exf, (1.0, 0.0, 0.0, 1.0, length(e.get('x'), vp[0]), length(e.get('y'), vp[1])))
            if tag(ref) in ('symbol', 'svg'):
                mem = draw_vp(ref, e, uxf, st, cl, vp, depth + 1, sub_gop)
            else:
                mem = draw(ref, uxf, st, cl, vp, depth + 1, sub_gop)
            return wrap(mem, op, 'use')
        if t not in _SVG_SHAPES:
            w_(f'<{t}> is not supported; skipped')
            return []
        segs = _shape_segs(e, t, w_)
        if segs is None or st.get('visibility') in ('hidden', 'collapse'):
            return []
        fo = min(max(num(st.get('fill-opacity'), 1.0), 0.0), 1.0)
        so = min(max(num(st.get('stroke-opacity'), 1.0), 0.0), 1.0)
        fill = paint(st.get('fill'), '#000000', f'<{t}> fill', st, e, exf, fo, vp)
        stroke = paint(st.get('stroke'), None, f'<{t}> stroke', st, e, exf, so, vp)
        if fill is None and stroke is None:
            return []
        a, b_, c_, d_, _e, _f = exf
        det = a * d_ - b_ * c_
        sx, sy = math.hypot(a, b_), math.hypot(c_, d_)
        if abs(sx - sy) > 1e-3 * max(sx, sy) or abs(a * c_ + b_ * d_) > 1e-3 * sx * sy:
            w_(f'<{t}> has a non-uniform scale or skew: the stroke width is scaled by sqrt|det| only')
        wd = num(st.get('stroke-width'), 1.0) * math.sqrt(abs(det))
        if stroke is not None and wd <= 0:
            stroke = None
            if fill is None:
                return []
        d = _segs_to_d(_xf_segs(segs, exf))
        dash_kw = {}
        if stroke is not None and st.get('stroke-dasharray') not in (None, 'none', ''):
            dash_kw = dash_args(st, e, t, math.sqrt(abs(det)), vp)
        lop = op if group else op * gop
        cp = [{'union': [{'d': dd, 'rule': rr} for dd, rr in reg]} for reg in cl] or None
        try:
            lay = path_layer(f'{name}.{len(layers):03d}.{t}', d, fill=fill, stroke=stroke, stroke_width=wd,
                             fill_rule=st.get('fill-rule', 'nonzero'), linecap=st.get('stroke-linecap', 'butt'),
                             linejoin=st.get('stroke-linejoin', 'miter'),
                             miterlimit=num(st.get('stroke-miterlimit'), 4.0),
                             z=z + len(layers) * z_step, opacity=lop * (1.0 if group else opacity),
                             blend='normal' if group else blend, effects=None if group else effects,
                             max_stroke_width=max_stroke_width, clip=clip, collection=collection,
                             blur=None if group else blur, soft=None if group else soft,
                             pixelate=None if group else pixelate, clip_path=cp, **dash_kw)
        except _ClipHidden:
            return []
        layers.append(lay)
        return [lay]

    st0, o0 = style(root, {})
    members = kids(root, base, st0, [], vp0, 0, 1.0)
    if not layers:
        raise ValueError('svg_layer: nothing drawable found' + (' (' + '; '.join(msgs) + ')' if msgs else ''))
    if not group:
        return layers
    return core.group(name, members, z=z, opacity=opacity, blend=blend, blur=blur, soft=soft, collection=collection,
                      pixelate=pixelate, effects=effects)
