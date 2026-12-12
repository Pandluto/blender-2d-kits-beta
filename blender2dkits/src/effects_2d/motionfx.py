# SPDX-License-Identifier: GPL-3.0-or-later
"""blender2dkits.motionfx - motion effects on native Blender mechanisms: directional blur, radial (spin / zoom) blur, layer
motion blur and posterize time.

    from blender2dkits import core, fx, motionfx
    L = core.image_layer("hero", path, rect, effects=[fx.directional_blur(24, 90)])     # AE Directional Blur: 24 px, horizontal
    fx.add(L, fx.radial_blur(15, center=(0.5, 0.5), type="spin"))                       # AE Radial Blur, Spin 15 deg
    motionfx.motion_blur(L, shutter_angle=180)          # AE layer motion blur switch (+ comp shutter); motion_blur(sc) = whole frame
    motionfx.posterize_time(L, 12)                      # AE Posterize Time / posterizeTime(12): F-curve Stepped modifiers

Effects (comp stage, registered in `fx`, so `fx.<id>(...)`, `fx.of(L)[i].key(...)`, `readback.describe` work as for every effect):

``directional_blur(length, direction=0, side='both')``
    AE Directional Blur, Fusion Directional Blur (Linear / Centered), Resolve Directional Blur. Two passes of the compositor
    **Directional Blur** node (CompositorNodeDBlur) in opposite directions, merged into one centred box of equal samples.
``radial_blur(amount, center=(0.5, 0.5), type='spin', quality='high', side='both')``
    AE Radial Blur (Spin / Zoom), Resolve Radial Blur / Zoom Blur, Fusion Directional Blur Radial / Zoom, CC Radial Fast Blur
    (``side='one'``). The same node's Rotation / Scale about Center, two passes, merged the same way.
``motion_blur()``
    The per-layer switch that `motion_blur(layer)` adds (Eevee motion blur on this layer's own view layer only).

Functions: `motion_blur`, `clear_motion_blur`, `motion_blur_info` (Eevee motion blur: scene shutter + per view layer switch),
`posterize_time`, `clear_posterize_time`, `posterize_info` (F-curve **Stepped Interpolation** modifiers).
Measurements and formulas: ``docs/reference/effects_2d/motionfx.md``.
"""
from __future__ import annotations

import json
import math
import warnings

import bpy

from . import anim, core, fx
from .fx import _is_num as _num

__all__ = ['motion_blur', 'clear_motion_blur', 'motion_blur_info', 'posterize_time', 'clear_posterize_time', 'posterize_info',
           'DIRECTIONAL_LENGTH_SCALE', 'RADIAL_SPIN_DEG_PER_AMOUNT', 'RADIAL_ZOOM_PER_AMOUNT', 'EFFECT_IDS']

EFFECT_IDS = ('directional_blur', 'radial_blur', 'motion_blur')

DIRECTIONAL_LENGTH_SCALE = 1.0
"""Total streak length in px per px of `directional_blur.length`. 1.0 = AE's Blur Length is the whole streak, half on each side
(an assumption, not measured against an AE render; set 2.0 if AE turns out to spread the full length to each side)."""

RADIAL_SPIN_DEG_PER_AMOUNT = 1.0
"""Spin: total arc in degrees (both sides together) per unit of `radial_blur.amount` (assumption: AE Spin Amount = degrees)."""

RADIAL_ZOOM_PER_AMOUNT = 0.01
"""Zoom: the streak of a point at distance r from the centre spans r / sqrt(S) .. r * sqrt(S) with S = 1 + amount * this
(so amount 10 gives a streak about 10 % of r long). A guess: AE does not document its zoom scale."""

_PI = math.pi
_EPS_LOG = 1e-4                  # ceil(log2(x) - eps): the same exponent in Python and in a Math node at exact powers of 2


# ---------------------------------------------------------------- small helpers

_FOLD = fx._PY | {'POWER': lambda a, b: a ** b, 'LOGARITHM': math.log, 'CEIL': math.ceil, 'SQRT': math.sqrt}


def _op(g, kind, a, b=None):
    """Math node over numbers / float sockets, folded in Python when every input is a number."""
    args = (a,) if b is None else (a, b)
    if all(_num(x) for x in args):
        return float(_FOLD[kind](*args))
    return g.op(kind, a, b)


def _norm_choice(name, choices):
    def norm(v):
        if v not in choices:
            raise ValueError(f'{name} must be one of {choices} (got {v!r})')
        return v
    return norm


def _smax(ctx):
    """Largest Samples exponent whose 2^s iterations Blender does not clamp (it caps them at ceil(frame diagonal))."""
    return max(1, int(math.floor(math.log2(math.ceil(math.hypot(ctx.width, ctx.height))))))


def _exponent(g, length, ctx, drop=0):
    """Directional Blur `Samples` for one pass whose longest streak is `length` px: the node takes 2^Samples + 1 samples
    (measured, see docs/reference/effects_2d/motionfx.md), so s = ceil(log2(2 * length)) keeps them <= 0.5 px apart; clamped to 1 .. smax.
    `drop` lowers it (quality 'low': <= 2 px apart). A number, or a float socket for a keyed length."""
    smax = _smax(ctx)
    if _num(length):
        s = math.ceil(math.log2(max(2.0 * length, 2.0)) - _EPS_LOG) - drop
        return int(min(max(s, 1), smax))
    s = g.op('CEIL', g.op('SUBTRACT', g.op('LOGARITHM', g.op('MAXIMUM', g.op('MULTIPLY', length, 2.0), 2.0), 2.0), _EPS_LOG))
    if drop:
        s = g.op('SUBTRACT', s, float(drop))
    return g.op('MINIMUM', g.op('MAXIMUM', s, 1.0), float(smax))


def _count(g, s):
    """Samples per pass for exponent s: 2^s + 1 (the unshifted image is one of them)."""
    return 2 ** s + 1 if _num(s) else g.op('ADD', g.op('POWER', 2.0, s), 1.0)


def _dblur(g, img, s, amount=0.0, direction=0.0, rotation=0.0, scale=1.0, center=(0.5, 0.5), label='Directional Blur'):
    """One CompositorNodeDBlur pass (one-sided: it averages 2^s + 1 copies of `img`, each moved one more step along the
    translation / rotation / zoom; the first copy is `img` itself). `center` (cx, cy) normalised, y up; numbers or sockets."""
    n = g.node('CompositorNodeDBlur', label)
    core.put(g.tree, n.inputs['Image'], img)
    core.put(g.tree, n.inputs['Samples'], s)
    core.put(g.tree, n.inputs['Amount'], amount)
    core.put(g.tree, n.inputs['Direction'], direction)
    core.put(g.tree, n.inputs['Rotation'], rotation)
    core.put(g.tree, n.inputs['Scale'], scale)
    cx, cy = center
    if _num(cx) and _num(cy):
        n.inputs['Center'].default_value = (cx, cy)
    else:
        g.tree.links.new(g._xyz(cx, cy), n.inputs['Center'])
    return n.outputs[0]


def _symmetric(g, img, a, b, n):
    """Merge two one-sided passes A (k = 0 .. n-1 steps one way) and B (the other way) into one centred box of 2n - 1 equal
    samples: (n (A + B) - I) / (2n - 1), per premultiplied channel. Exact (no resampling): A and B both contain I once."""
    den = _op(g, 'SUBTRACT', _op(g, 'MULTIPLY', n, 2.0), 1.0)
    ca, ci = _op(g, 'DIVIDE', n, den), _op(g, 'DIVIDE', 1.0, den)
    sa, sb, si = g.split_color(a), g.split_color(b), g.split_color(img)
    out = [g.op('SUBTRACT', _op(g, 'MULTIPLY', g.op('ADD', x, y), ca), _op(g, 'MULTIPLY', z, ci)) for x, y, z in zip(sa, sb, si)]
    return g.join_color(*out)


# ---------------------------------------------------------------- directional blur

_SIDES = ('both', 'one')


def _directional_factory(length=0.0, direction=0.0, side='both', **kw):
    return dict(length=length, direction=direction, side=side, **kw)


@fx.register('directional_blur', 'comp',
             [fx.Param('length', 0.0, 'px', (0.0, None), 'blur length: the whole streak in px, half on each side '
                       '(AE Blur Length; total = length * DIRECTIONAL_LENGTH_SCALE)'),
              fx.Param('direction', 0.0, 'deg', (None, None), 'AE Direction: 0 = vertical streak, 90 = horizontal, '
                       'clockwise on screen (45 = from lower left to upper right); d and d + 180 give the same streak'),
              fx.Param('side', 'both', '', (None, None), "'both' (AE, centred on the content) or 'one' (the streak runs from "
                       "the content along the direction vector, 0 = upwards: Fusion Directional Blur Linear)",
                       keyable=False, type='data', normalize=_norm_choice('side', _SIDES))],
             'AE Directional Blur on the premultiplied pass: a box of total length `length` px along `direction` (AE '
             'convention: 0 = vertical, clockwise), centred. Built from two compositor Directional Blur (DBlur) passes in '
             'opposite directions, (n (A + B) - I) / (2n - 1), so it is exactly symmetric with no resampling. side="one": one '
             'pass of the full length. fx.directional_blur(length, direction=0, side="both"); length and direction keyable.',
             factory=_directional_factory)
def _directional_blur_fx(g, img, p, ctx):
    length = _op(g, 'MULTIPLY', p['length'], DIRECTIONAL_LENGTH_SCALE)
    if _num(length) and length <= 0:
        return img
    diag = math.hypot(ctx.width, ctx.height)
    # DBlur Direction a: its streak grows along -(cos a, sin a) in screen px (y down). AE direction t: streak along
    # u = (sin t, -cos t). So a = t + 90 deg grows the streak along +u; a + 180 deg along -u.
    a = _op(g, 'MULTIPLY', _op(g, 'ADD', p['direction'], 90.0), _PI / 180.0)
    if p['side'] == 'one':
        s = _exponent(g, length, ctx)
        return _dblur(g, img, s, amount=_op(g, 'DIVIDE', length, diag), direction=a, label='Directional blur (one side)')
    half = _op(g, 'MULTIPLY', length, 0.5)
    s = _exponent(g, half, ctx)
    amount = _op(g, 'DIVIDE', half, diag)
    pa = _dblur(g, img, s, amount=amount, direction=a, label='Directional blur +')
    pb = _dblur(g, img, s, amount=amount, direction=_op(g, 'ADD', a, _PI), label='Directional blur -')
    return _symmetric(g, img, pa, pb, _count(g, s))


# ---------------------------------------------------------------- radial blur

_TYPES = ('spin', 'zoom')
_QUALITY = ('high', 'low')


def _radial_factory(amount=0.0, center=(0.5, 0.5), type='spin', quality='high', side='both', **kw):   # noqa: A002 - AE name
    if 'center_x' in kw or 'center_y' in kw:
        cx, cy = kw.pop('center_x', center[0]), kw.pop('center_y', center[1])
    else:
        cx, cy = center
    return dict(amount=amount, center_x=cx, center_y=cy, type=type, quality=quality, side=side, **kw)


def _rmax(cx, cy, ctx):
    """Distance in px from the centre to the farthest frame corner (the longest streak); the diagonal when keyed."""
    W, H = ctx.width, ctx.height
    if not (_num(cx) and _num(cy)):
        return math.hypot(W, H)
    x, y = cx * W, cy * H
    return max(math.hypot(x - X, y - Y) for X in (0, W) for Y in (0, H))


@fx.register('radial_blur', 'comp',
             [fx.Param('amount', 0.0, '', (0.0, None), 'spin: total arc in degrees (both sides; * RADIAL_SPIN_DEG_PER_AMOUNT); '
                       'zoom: streak ~ amount % of the distance to the centre (S = 1 + amount * RADIAL_ZOOM_PER_AMOUNT)'),
              fx.Param('center_x', 0.5, '', (None, None), 'centre, fraction of the frame width from the left (AE Center x / W)'),
              fx.Param('center_y', 0.5, '', (None, None), 'centre, fraction of the frame height from the top (AE Center y / H)'),
              fx.Param('type', 'spin', '', (None, None), "'spin' (circular streaks about the centre) or 'zoom' (streaks "
                       "pointing at the centre)", keyable=False, type='data', normalize=_norm_choice('type', _TYPES)),
              fx.Param('quality', 'high', '', (None, None), "AE Antialiasing: 'high' (samples <= 0.5 px apart at the "
                       "farthest corner) or 'low' (<= 2 px apart, faster, visibly stepped far out)",
                       keyable=False, type='data', normalize=_norm_choice('quality', _QUALITY)),
              fx.Param('side', 'both', '', (None, None), "'both' (AE, centred) or 'one' (spin one way, zoom outward only: "
                       "CC Radial Fast Blur)", keyable=False, type='data', normalize=_norm_choice('side', _SIDES))],
             'AE Radial Blur on the premultiplied pass, built on the compositor Directional Blur node (Rotation / Scale about '
             'Center). Spin: every point is smeared along its circle over a total angle of `amount` degrees, centred, so the '
             'arc length grows with the radius; zoom: smeared along the line to the centre from r / sqrt(S) to r * sqrt(S), '
             'S = 1 + amount / 100. The centre itself stays sharp. Two passes (one each way) merged like directional_blur. '
             'fx.radial_blur(amount, center=(cx, cy), type="spin", quality="high", side="both"); amount, center keyable.',
             factory=_radial_factory)
def _radial_blur_fx(g, img, p, ctx):
    amount, cx, cy = p['amount'], p['center_x'], p['center_y']
    if _num(amount) and amount <= 0:
        return img
    center = (cx, _op(g, 'SUBTRACT', 1.0, cy))                 # DBlur Center: normalised, y up
    rmax = _rmax(cx, cy, ctx)
    drop = 2 if p['quality'] == 'low' else 0
    one = p['side'] == 'one'
    if p['type'] == 'spin':
        theta = _op(g, 'MULTIPLY', amount, RADIAL_SPIN_DEG_PER_AMOUNT * _PI / 180.0)       # total arc, radians
        rot = theta if one else _op(g, 'MULTIPLY', theta, 0.5)
        s = _exponent(g, _op(g, 'MULTIPLY', rot, rmax), ctx, drop)
        pa = _dblur(g, img, s, rotation=rot, center=center, label='Spin blur +')
        if one:
            return pa
        pb = _dblur(g, img, s, rotation=_op(g, 'MULTIPLY', rot, -1.0), center=center, label='Spin blur -')
        return _symmetric(g, img, pa, pb, _count(g, s))
    big = _op(g, 'ADD', 1.0, _op(g, 'MULTIPLY', amount, RADIAL_ZOOM_PER_AMOUNT))              # S
    sa = big if one else _op(g, 'SQRT', big)
    s = _exponent(g, _op(g, 'MULTIPLY', _op(g, 'SUBTRACT', sa, 1.0), rmax), ctx, drop)
    pa = _dblur(g, img, s, scale=sa, center=center, label='Zoom blur out')
    if one:
        return pa
    pb = _dblur(g, img, s, scale=_op(g, 'DIVIDE', 1.0, sa), center=center, label='Zoom blur in')
    return _symmetric(g, img, pa, pb, _count(g, s))


# ---------------------------------------------------------------- layer motion blur (Eevee, per view layer)

SCENE_PROP = 'k2d_motion_blur'        # JSON on the scene: {'mode': 'frame' | 'layers', 'prev': {...}} written by motion_blur
_PHASES = ('START', 'CENTER', 'END')
_PASS = 'k2d_pass_'


def _has_switch(o):
    try:
        return any(r.get('id') == 'motion_blur' for r in json.loads(o.get(fx.PROP, '[]') or '[]'))
    except (TypeError, ValueError):
        return False


def _layers(sc):
    return [o for o in sc.objects if 'k2d_z' in o]


def _descendants(o, objs):
    out, todo = [], [o.name]
    while todo:
        name = todo.pop()
        for m in objs:
            if m.get('k2d_group') == name:
                out.append(m)
                if core._is_group(m):
                    todo.append(m.name)
    return out


def _scene_of_tree(tree):
    from ._compat import comp_tree
    return next((s for s in bpy.data.scenes if comp_tree(s) == tree), None)


def _mode(sc):
    try:
        return json.loads(sc.get(SCENE_PROP, '{}')).get('mode')
    except (TypeError, ValueError):
        return None


def _sync_view_layers(sc):
    """Per view layer motion blur flags: all on in 'frame' mode, else only the passes holding a layer (or a group's members)
    that carries the `motion_blur` switch. Turns the scene switch on when anything is flagged."""
    objs = _layers(sc)
    flagged = set()
    for o in objs:
        if not _has_switch(o):
            continue
        for m in [o] + (_descendants(o, objs) if core._is_group(o) else []):
            flagged.update(c.name for c in m.users_collection if c.name.startswith(_PASS))
    whole = _mode(sc) == 'frame'
    for vl in sc.view_layers:
        vl.use_motion_blur = whole or vl.name in flagged
    if whole or flagged:
        sc.render.use_motion_blur = True
    return flagged


@fx.register('motion_blur', 'comp', [],
             'Layer motion blur switch (AE layer Motion Blur switch, CC Force Motion Blur, Resolve Motion Blur): Eevee motion '
             'blur on this layer\'s own view layer only (ViewLayer.use_motion_blur), with the scene shutter set by '
             'motionfx.motion_blur(). Blurs object / rig motion (and, with steps > 1, keyed material values); keyed compositor '
             'effect parameters are not blurred. The pixels are not changed here: the effect only gives the layer its own pass '
             'and sets the flags when the compositor is built. Use motionfx.motion_blur(layer, ...), not this directly.')
def _motion_blur_fx(g, img, p, ctx):
    sc = _scene_of_tree(g.tree)
    if sc is not None:
        _sync_view_layers(sc)
    return img


def _phase_position(angle, phase):
    """AE Shutter Phase (deg, shutter opens at phase / 360 frame) -> Blender motion_blur_position."""
    if phase is None:
        return 'CENTER'
    cand = {'START': 0.0, 'CENTER': -angle / 2.0, 'END': -float(angle)}
    best = min(cand, key=lambda k: abs(cand[k] - phase))
    if abs(cand[best] - phase) > 1e-6:
        warnings.warn(f'motionfx.motion_blur: shutter phase {phase} is not native; Blender has START (0), CENTER '
                      f'({-angle / 2:g}) and END ({-angle:g}); using {best}', stacklevel=3)
    return best


def _targets(target):
    if target is None or isinstance(target, bpy.types.Scene):
        return []
    items = target if isinstance(target, (list, tuple)) else [target]
    return [core._obj(t) for t in items]


def motion_blur(target=None, shutter_angle=180.0, shutter_phase=None, samples=16, steps=1, scene=None):
    """Motion blur with Eevee's own motion blur (AE layer motion blur + Composition Shutter Angle / Phase).

    target: None or a Scene = the whole frame (every layer); a layer / group (or a list) = only those (AE's per-layer switch):
    each gets the `motion_blur` switch effect, which renders it in its own view layer with ViewLayer.use_motion_blur on and turns
    it off on every other view layer. A group blurs all its members.
    shutter_angle: degrees (AE Shutter Angle; 180 = half a frame): scene.render.motion_blur_shutter = angle / 360.
    shutter_phase: AE Shutter Phase in degrees; None = centred (AE default -angle / 2). Blender only has START (phase 0),
    CENTER (-angle / 2) and END (-angle); other values use the nearest and warn.
    samples: Eevee render samples (scene.eevee.taa_render_samples) that smooth the velocity blur; 16 gives a clean ramp,
    1 a stepped one. Static pixels are unchanged by it (filter size 0: no jitter; measured).
    steps: scene.eevee.motion_blur_steps, sub-frame renders per frame (AE Samples Per Frame). 1 blurs object motion along its
    velocity; > 1 also blurs curved paths better and blurs keyed material values (masks, ring / gradient keys) as `steps`
    overlaid copies. Render time grows with steps.
    The shutter, samples and steps are scene settings, shared by all blurred layers (as AE's composition shutter). Returns
    `motion_blur_info()`."""
    sc = scene or (target if isinstance(target, bpy.types.Scene) else bpy.context.scene)
    angle = float(shutter_angle)
    if not (0.0 < angle <= 720.0):
        raise ValueError('shutter_angle must be in (0, 720] degrees (use clear_motion_blur to switch it off)')
    if int(samples) != samples or samples < 1 or int(steps) != steps or steps < 1:
        raise ValueError('samples and steps must be whole numbers >= 1')
    pos = _phase_position(angle, None if shutter_phase is None else float(shutter_phase))
    rec = json.loads(sc.get(SCENE_PROP, '{}') or '{}')
    rec.setdefault('prev', {'samples': int(sc.eevee.taa_render_samples), 'steps': int(sc.eevee.motion_blur_steps)})
    r = sc.render
    r.use_motion_blur = True
    r.motion_blur_shutter = angle / 360.0
    r.motion_blur_position = pos
    sc.eevee.taa_render_samples = int(samples)
    sc.eevee.motion_blur_steps = int(steps)
    objs = _targets(target)
    if not objs:
        rec['mode'] = 'frame'
    else:
        rec['mode'] = 'frame' if rec.get('mode') == 'frame' else 'layers'
        for o in objs:
            if not _has_switch(o):
                fx.add(o, fx.spec('motion_blur').make())
    sc[SCENE_PROP] = json.dumps(rec)
    _sync_view_layers(sc)
    return motion_blur_info(sc)


def _drop_row(o, j):
    """Remove effect j from an object's stack, keeping the later effects' properties and keys (renamed one index down)."""
    rows = fx._rows_of(o)
    gone = rows.pop(j)
    for k in [k for k in o.keys() if k.startswith(f'{fx.PROP}_{j}_')]:
        core._remove_fcurves(o, (f'["{k}"]',))
        del o[k]
    curves = json.loads(o.get('k2d_anim_curves', '{}') or '{}')
    for i in range(j + 1, len(rows) + 1):
        for k in [k for k in o.keys() if k.startswith(f'{fx.PROP}_{i}_')]:
            new = f'{fx.PROP}_{i - 1}_' + k[len(f'{fx.PROP}_{i}_'):]
            o[new] = o[k]
            ad = o.animation_data
            if ad and ad.action:
                for fc in core._fcurves(ad.action):
                    if fc.data_path == f'["{k}"]':
                        fc.data_path = f'["{new}"]'
            if f'["{k}"]' in curves:
                curves[f'["{new}"]'] = curves.pop(f'["{k}"]')
            del o[k]
    if 'k2d_anim_curves' in o:
        o['k2d_anim_curves'] = json.dumps(curves)
    if rows:
        o[fx.PROP] = json.dumps(rows)
    elif fx.PROP in o:
        del o[fx.PROP]
    fx.ensure_material(o)
    return gone


def clear_motion_blur(target=None, scene=None):
    """Switch motion blur off. target None / a Scene: everywhere (switches removed from every layer, scene motion blur off,
    every view layer flag back on, samples / steps back to what they were before `motion_blur`). A layer / group (or list):
    remove its switch; when no switch is left and the whole frame was not on, the scene switch goes off too."""
    sc = scene or (target if isinstance(target, bpy.types.Scene) else bpy.context.scene)
    objs = _targets(target)
    everything = not objs
    for o in (_layers(sc) if everything else objs):
        rows = fx._rows_of(o)
        for j in reversed([j for j, r in enumerate(rows) if r.get('id') == 'motion_blur']):
            _drop_row(o, j)
    rec = json.loads(sc.get(SCENE_PROP, '{}') or '{}')
    if everything or (rec.get('mode') != 'frame' and not any(_has_switch(o) for o in _layers(sc))):
        sc.render.use_motion_blur = False
        prev = rec.get('prev') or {}
        if 'samples' in prev:
            sc.eevee.taa_render_samples = int(prev['samples'])
        if 'steps' in prev:
            sc.eevee.motion_blur_steps = int(prev['steps'])
        for vl in sc.view_layers:
            vl.use_motion_blur = True
        if SCENE_PROP in sc:
            del sc[SCENE_PROP]
    else:
        _sync_view_layers(sc)
    return motion_blur_info(sc)


def motion_blur_info(scene=None):
    """The scene's motion blur as plain data, read from Blender's own settings (hand edits show): ``{'on', 'mode': 'frame' |
    'layers' | None, 'shutter_angle', 'position': 'START' | 'CENTER' | 'END', 'shutter_phase' (AE degrees for that position),
    'samples', 'steps', 'layers': [names carrying the switch]}``."""
    sc = scene or bpy.context.scene
    r = sc.render
    angle = round(r.motion_blur_shutter * 360.0, 4)
    phase = {'START': 0.0, 'CENTER': -angle / 2.0, 'END': -angle}.get(r.motion_blur_position)
    return {'on': bool(r.use_motion_blur), 'mode': _mode(sc) if r.use_motion_blur else None, 'shutter_angle': angle,
            'position': r.motion_blur_position, 'shutter_phase': phase, 'samples': int(sc.eevee.taa_render_samples),
            'steps': int(sc.eevee.motion_blur_steps), 'layers': sorted(o.name for o in _layers(sc) if _has_switch(o))}


# ---------------------------------------------------------------- posterize time (F-curve Stepped modifier)

POSTERIZE_NAME = 'k2d_posterize_time'     # name of the Stepped modifiers this module adds (others are left alone)
POSTERIZE_PROP = 'k2d_posterize_time'     # JSON on the object: {'fps', 'step', 'offset'}
_SKIP_PATHS = ('hide_render', 'hide_viewport')    # visibility keys (in / out points) are not posterized, as in AE


def _units(target, recurse):
    o = core._obj(target)
    out = [o]
    if recurse and core._is_group(o):
        sc = next((s for s in bpy.data.scenes if o.name in s.objects), bpy.context.scene)
        out += _descendants(o, _layers(sc))
    return out


def _curves(o, prop):
    """[(item, fcurve)] for the keyed (not driven) F-curves of a layer / group object, its pivot and its material."""
    items = anim._select(o, prop, 'posterize_time') if prop is not None else anim._keyed(anim._roles(o))
    out = []
    for it in items:
        if it['dp'] in _SKIP_PATHS:
            continue
        for fc, _owner, drv in anim._action_fcurves(it['idb']):
            if not drv and fc.data_path == it['dp'] and fc.keyframe_points:
                out.append((it, fc))
    return out


def _strip(fc):
    return anim._remove_modifiers(fc, lambda m: m.type == 'STEPPED' and m.name == POSTERIZE_NAME)


def posterize_time(target, fps, offset=None, prop=None, scene=None):
    """AE Posterize Time effect / expression ``posterizeTime(fps)``: the layer's animation updates only `fps` times a second
    while the comp keeps its own frame rate. Native: an F-curve **Stepped Interpolation** modifier (FModifierStepped) on every
    keyed F-curve of the layer, its pivot (anim rig) and its material (masks, ring / gradient / opacity keys, video and
    sequence frame keys) and on its effect parameters (`fx` keys live on the object), with
    ``frame_step = scene fps / fps`` (may be fractional: 30 / 12 = 2.5) and ``frame_offset = offset``.

    Blender then evaluates every curve at ``offset + floor((frame - offset) / step) * step``, so the value only changes on
    those frames and equals the unmodified curve there (AE: comp time floored to multiples of 1 / fps). offset: default the
    scene's first frame (AE counts from comp time 0). A group posterizes all its members too (AE: Posterize Time on a
    precomp layer). prop: only one property, named as in `anim.clear_keys` / `readback` ('position', 'rig.rotation',
    'Opacity', a raw data path); then only `target` itself. Visibility keys (show / hide) are left alone. fps None or 0 removes
    it (= `clear_posterize_time`). Calling again replaces the old modifiers; keys added later need another call.
    Returns ``[{'layer', 'path', 'data_path', 'index', 'step', 'offset'}]``."""
    if fps is None or fps == 0:
        return clear_posterize_time(target, prop)
    fps = float(fps)
    if not (fps > 0 and math.isfinite(fps)):
        raise ValueError('fps must be a positive number (None or 0 removes posterize time)')
    sc = scene or bpy.context.scene
    step = (sc.render.fps / sc.render.fps_base) / fps
    off = float(sc.frame_start if offset is None else offset)
    out = []
    for o in _units(target, prop is None):
        for it, fc in _curves(o, prop):
            _strip(fc)
            m = fc.modifiers.new('STEPPED')
            m.name = POSTERIZE_NAME
            m.frame_step = step
            m.frame_offset = off
            m.use_frame_start = m.use_frame_end = False
            fc.update()
            out.append({'layer': o.name, 'path': it['label'], 'data_path': fc.data_path, 'index': fc.array_index,
                        'step': step, 'offset': off})
        o[POSTERIZE_PROP] = json.dumps({'fps': fps, 'step': step, 'offset': off, 'prop': prop})
        anim._record_proc(o, {'fn': 'posterize_time', 'fps': fps, 'offset': off, 'prop': prop})
    return out


def clear_posterize_time(target, prop=None):
    """Remove the Stepped modifiers `posterize_time` added (a group: its members too). Returns the number removed."""
    n = 0
    for o in _units(target, prop is None):
        for _it, fc in _curves(o, prop):
            k = _strip(fc)
            if k:
                fc.update()
                n += k
        if POSTERIZE_PROP in o and prop is None:
            del o[POSTERIZE_PROP]
    return n


def posterize_info(target):
    """Stepped modifiers on the target's keyed properties, read from the modifiers themselves (hand-made ones too):
    ``[{'path', 'data_path', 'index', 'step', 'offset', 'fps', 'kit': True if added by posterize_time}]``."""
    o = core._obj(target)
    sc = next((s for s in bpy.data.scenes if o.name in s.objects), bpy.context.scene)
    sfps = sc.render.fps / sc.render.fps_base
    out = []
    for it, fc in _curves(o, None):
        for m in fc.modifiers:
            if m.type == 'STEPPED':
                out.append({'path': it['label'], 'data_path': fc.data_path, 'index': fc.array_index,
                            'step': round(m.frame_step, 6), 'offset': round(m.frame_offset, 6),
                            'fps': round(sfps / m.frame_step, 6) if m.frame_step else None, 'kit': m.name == POSTERIZE_NAME})
    return out
