"""blender2dkits.shared_motion - one shared motion that many layers follow, velocity-continuous through its keys and across cuts.

Why
---
Keys with one CSS curve per segment (`anim.key_*`, `anim.parallax`) only join positions. An ``ease-out`` segment ends at zero
speed, so a chain of them stops and restarts the layer at every key. PV drift is usually one motion shared by many layers at
different speeds: a far layer slow, a near one fast, a counter layer the other way. Layers enter a shot already moving and keep
the direction through a cut. `Motion` is that motion as data, and `drive` / `key` hang layers, cameras and properties on it.

    m = shared_motion.track([(0, (0, 0)), (6, (-120, 80)), (96, (-210, 140))])      # position keys, frame px (y down)
    m = shared_motion.by_speed([(0, (-40, 30)), (3, (-1, .7)), (96, (-1, .7))])     # speed keys, px per frame
    shared_motion.drive([(bg, .3), (shards, 1.0), (streaks, -.6)], m)                # every layer = gain x the same motion
    shared_motion.key(camera, 'location', m, axes=[(0, 0, .004), (2, 1, -.004)])   # a 3D camera follows the same motion

A motion value is the screen displacement (frame px, y down) of a layer with gain 1; an optional third component is a zoom
(rest 1). Gains may be negative (counter-moving layer). Layers of different shots can hang on the same motion: the speed
carries across the cut, and a different gain per shot changes the speed while the direction continues.

Curves
------
Between keys the motion is a cubic Hermite segment, written to Blender as a Bezier key pair whose handles sit at 1/3 and 2/3 of
the segment, so Blender evaluates exactly the same cubic. The speed at a key is the same on both sides (C1) unless a key pins
different speeds on purpose (``v_in`` / ``v_out``, e.g. a hit on a cut).

Speeds at interior keys (`track(..., smooth=)`):

- ``'steady'`` (default): where the motion keeps its direction the key takes the speed of the slower of its two segments, where
  it turns the key speed is 0. A segment never dips below the slower of its two end speeds: no stop-and-go inside a segment.
  A slow drift segment stays at constant speed; a fast segment next to slow ones carries the push (speeds up, then settles).
- ``'monotone'``: Steffen (1990) monotone cubic. Smoother acceleration through many keys (camera paths), but a short fast
  segment next to a long slow one makes the slow one dip and recover.

Ends (``enter`` / ``exit``): ``'auto'`` (default) makes the end segment's speed change linearly (a hit that decays into the next
segment, or a natural settle), ``'keep'`` continues at the end segment's average speed, ``'rest'`` starts / ends at speed 0, or
give a speed (number or tuple, px per frame). Before the first and after the last key the motion continues in a straight line
at the end speed (``extrapolate='linear'``, Blender's linear extrapolation) or holds (``'constant'``).

Everything except `drive`, `key` and `info` is plain Python + NumPy (no bpy). Details: `docs/reference/motion/shared_motion.md`.
"""
from __future__ import annotations

import json
import math

import numpy as np

__all__ = ['Motion', 'track', 'by_speed', 'tangents', 'drive', 'key', 'info']

_PROP = 'k2d_motion'          # JSON of the Motion on a driven empty / object
_GAIN_PROP = 'k2d_motion_gain'


# ---------------------------------------------------------------- pure math

def _vec(v, d=None):
    a = np.atleast_1d(np.asarray(v, dtype=float)).ravel()
    if d is not None and a.size == 1 and d > 1:
        a = np.repeat(a, d)
    if d is not None and a.size != d:
        raise ValueError(f'expected {d} component(s), got {a.size}')
    if not np.all(np.isfinite(a)):
        raise ValueError('values must be finite')
    return a


def _split_key(k):
    """(frame, value[, {options}]) -> frame, value, options."""
    if isinstance(k, dict):
        k = dict(k)
        return float(k.pop('frame')), k.pop('value'), k
    k = tuple(k)
    if len(k) == 3 and isinstance(k[2], dict):
        return float(k[0]), k[1], dict(k[2])
    if len(k) == 2:
        return float(k[0]), k[1], {}
    raise ValueError(f'a key is (frame, value) or (frame, value, {{options}}), got {k!r}')


def _check_opts(opts):
    bad = set(opts) - {'v', 'v_in', 'v_out'}
    if bad:
        raise ValueError(f'unknown key option(s) {sorted(bad)}; use v, v_in, v_out')
    if 'v' in opts and ('v_in' in opts or 'v_out' in opts):
        raise ValueError('give v, or v_in / v_out, not both')


def _secants(fr, val):
    h = np.diff(fr)
    return h, np.diff(val, axis=0) / h[:, None]


def _interior(rule, a, b, ha, hb):
    if rule == 'steady':
        return np.where(a * b > 0, np.sign(a) * np.minimum(np.abs(a), np.abs(b)), 0.0)
    if rule == 'monotone':                               # Steffen 1990, eq. 11
        p = (a * hb + b * ha) / (ha + hb)
        return (np.sign(a) + np.sign(b)) * np.minimum(np.minimum(np.abs(a), np.abs(b)), 0.5 * np.abs(p))
    raise ValueError("smooth must be 'steady' or 'monotone'")


def _auto_end(s, other):
    """End speed that makes the end segment's speed linear (mean s, other end `other`), never against the motion."""
    m = 2.0 * s - other
    m = np.where(s * m < 0, 0.0, m)
    return np.where(s == 0, 0.0, np.minimum(np.abs(m), 3.0 * np.abs(s)) * np.sign(m))


def _pin(spec, d, s_prev, s_next):
    if isinstance(spec, str):
        if spec == 'next':
            if s_next is None:
                raise ValueError("v='next' needs a following key")
            return s_next.copy()
        if spec == 'prev':
            if s_prev is None:
                raise ValueError("v='prev' needs a previous key")
            return s_prev.copy()
        raise ValueError("a speed is a number, a tuple, 'next' or 'prev'")
    return _vec(spec, d)


def _end(spec, s, other, d):
    if isinstance(spec, str):
        if spec == 'auto':
            return _auto_end(s, other)
        if spec == 'keep':
            return s.copy()
        if spec == 'rest':
            return np.zeros(d)
        raise ValueError("enter / exit is 'auto', 'keep', 'rest' or a speed")
    return _vec(spec, d)


def tangents(frames, values, smooth='steady', enter='auto', exit='auto', options=None):
    """Speeds (value units per frame) at the keys: ``(v_in, v_out)``, two ``(n, d)`` arrays. See the module doc for the rules.

    ``options[i]`` may pin key i: ``{'v': speed}`` both sides, or ``{'v_in': ..., 'v_out': ...}`` (a deliberate jump);
    a speed is a number, a tuple, ``'next'`` (the average speed of the following segment) or ``'prev'``."""
    fr = np.asarray(frames, dtype=float)
    val = np.asarray(values, dtype=float)
    if val.ndim == 1:
        val = val[:, None]
    n, d = val.shape
    if n < 2:
        raise ValueError('a motion needs at least two keys')
    if smooth not in ('steady', 'monotone'):
        raise ValueError("smooth must be 'steady' or 'monotone'")
    if len(fr) != n or np.any(np.diff(fr) <= 0):
        raise ValueError('one frame per key, increasing')
    h, s = _secants(fr, val)
    opts = list(options) if options is not None else [{}] * n
    vin = np.zeros((n, d))
    vout = np.zeros((n, d))
    for i in range(1, n - 1):
        vin[i] = vout[i] = _interior(smooth, s[i - 1], s[i], h[i - 1], h[i])
    pinned_in = [False] * n
    pinned_out = [False] * n
    for i, o in enumerate(opts):
        _check_opts(o)
        sp = s[i - 1] if i > 0 else None
        sn = s[i] if i < n - 1 else None
        if 'v' in o:
            vin[i] = vout[i] = _pin(o['v'], d, sp, sn)
            pinned_in[i] = pinned_out[i] = True
        if 'v_in' in o:
            vin[i] = _pin(o['v_in'], d, sp, sn)
            pinned_in[i] = True
        if 'v_out' in o:
            vout[i] = _pin(o['v_out'], d, sp, sn)
            pinned_out[i] = True
    # End keys: one pinned side also sets the other (nothing arrives before the first key, nothing leaves after the last).
    if pinned_in[0] != pinned_out[0]:
        vin[0] = vout[0] = vin[0] if pinned_in[0] else vout[0]
    if pinned_in[-1] != pinned_out[-1]:
        vin[-1] = vout[-1] = vin[-1] if pinned_in[-1] else vout[-1]
    first_free = not (pinned_in[0] or pinned_out[0])
    last_free = not (pinned_in[-1] or pinned_out[-1])
    if n == 2 and first_free and last_free:
        if enter == 'auto' and exit == 'auto':          # one segment, nothing to lean on: constant speed
            vin[:] = vout[:] = s[0]
        elif enter == 'auto':
            vin[1] = vout[1] = _end(exit, s[0], s[0], d)
            vin[0] = vout[0] = _end('auto', s[0], vin[1], d)
        else:
            vin[0] = vout[0] = _end(enter, s[0], s[0], d)
            vin[1] = vout[1] = _end(exit, s[0], vout[0], d)
        return vin, vout
    if last_free:
        vin[-1] = vout[-1] = _end(exit, s[-1], vout[n - 2], d)
    if first_free:
        vin[0] = vout[0] = _end(enter, s[0], vin[1], d)
    return vin, vout


class Motion:
    """A piecewise-cubic motion through keys. ``frames`` (n,), ``values`` (n, d), ``v_in`` / ``v_out`` (n, d): speed arriving at
    and leaving each key, in value units per frame. Build one with `track` or `by_speed`."""

    def __init__(self, frames, values, v_in, v_out, extrapolate='linear'):
        self.frames = np.asarray(frames, dtype=float).copy()
        vals = np.asarray(values, dtype=float)
        self.values = (vals[:, None] if vals.ndim == 1 else vals).copy()
        self.v_in = np.asarray(v_in, dtype=float).reshape(self.values.shape).copy()
        self.v_out = np.asarray(v_out, dtype=float).reshape(self.values.shape).copy()
        if extrapolate not in ('linear', 'constant'):
            raise ValueError("extrapolate must be 'linear' or 'constant'")
        self.extrapolate = extrapolate
        if self.frames.ndim != 1 or len(self.frames) != len(self.values):
            raise ValueError('one frame per value expected')
        if len(self.frames) < 2 or np.any(np.diff(self.frames) <= 0):
            raise ValueError('a motion needs at least two keys with increasing frames')
        for a in (self.values, self.v_in, self.v_out):
            if not np.all(np.isfinite(a)):
                raise ValueError('motion values and speeds must be finite')

    @property
    def dims(self):
        return self.values.shape[1]

    @property
    def span(self):
        return float(self.frames[0]), float(self.frames[-1])

    def __repr__(self):
        return (f'Motion({len(self.frames)} keys, frames {self.frames[0]:g}..{self.frames[-1]:g}, {self.dims}D, '
                f'extrapolate={self.extrapolate!r})')

    def _eval(self, f, deriv):
        f = np.asarray(f, dtype=float)
        flat = np.atleast_1d(f).ravel()
        fr, p, m0s, m1s = self.frames, self.values, self.v_out, self.v_in
        out = np.empty((flat.size, self.dims))
        i = np.clip(np.searchsorted(fr, flat, side='right') - 1, 0, len(fr) - 2)
        h = (fr[i + 1] - fr[i])[:, None]
        u = ((flat - fr[i]) / h[:, 0])[:, None]
        p0, p1, m0, m1 = p[i], p[i + 1], m0s[i], m1s[i + 1]
        if deriv == 0:
            h00, h10, h01, h11 = 2 * u**3 - 3 * u**2 + 1, u**3 - 2 * u**2 + u, -2 * u**3 + 3 * u**2, u**3 - u**2
            out[:] = h00 * p0 + h10 * h * m0 + h01 * p1 + h11 * h * m1
        else:
            d00, d10, d01, d11 = 6 * u**2 - 6 * u, 3 * u**2 - 4 * u + 1, -6 * u**2 + 6 * u, 3 * u**2 - 2 * u
            out[:] = (d00 * p0 + d01 * p1) / h + d10 * m0 + d11 * m1
        lo, hi = flat < fr[0], flat > fr[-1]
        lin = self.extrapolate == 'linear'
        if lo.any():
            if deriv == 0:
                out[lo] = p[0] + (self.v_in[0] if lin else 0.0) * (flat[lo] - fr[0])[:, None]
            else:
                out[lo] = self.v_in[0] if lin else 0.0
        if hi.any():
            if deriv == 0:
                out[hi] = p[-1] + (self.v_out[-1] if lin else 0.0) * (flat[hi] - fr[-1])[:, None]
            else:
                out[hi] = self.v_out[-1] if lin else 0.0
        return out[0] if f.ndim == 0 else out.reshape(f.shape + (self.dims,))

    def at(self, frame):
        """Value at ``frame`` (a number or an array of frames): shape (d,) or frames.shape + (d,)."""
        return self._eval(frame, 0)

    def velocity(self, frame):
        """Speed in value units per frame at ``frame`` (at a key with a pinned jump: the speed leaving it)."""
        return self._eval(frame, 1)

    def speed(self, frame):
        """Length of the velocity of the first two components (px per frame on screen); for a 1-D motion, |velocity|."""
        v = np.asarray(self.velocity(frame))
        return np.linalg.norm(v[..., :min(2, self.dims)], axis=-1)

    def scaled(self, gain):
        """The same motion times ``gain`` (a number or one per component): what a layer with that gain does."""
        g = _vec(gain, self.dims)
        return Motion(self.frames, self.values * g, self.v_in * g, self.v_out * g, self.extrapolate)

    def shifted(self, frames):
        """The same motion ``frames`` later (negative: earlier)."""
        return Motion(self.frames + float(frames), self.values, self.v_in, self.v_out, self.extrapolate)

    def segments(self):
        """One dict per segment: ``f0, f1, p0, p1, v0, v1`` (v0 leaving the first key, v1 arriving at the second)."""
        return [dict(f0=float(self.frames[i]), f1=float(self.frames[i + 1]), p0=self.values[i].tolist(),
                     p1=self.values[i + 1].tolist(), v0=self.v_out[i].tolist(), v1=self.v_in[i + 1].tolist())
                for i in range(len(self.frames) - 1)]

    def describe(self, samples=64):
        """Per segment, the screen speed (px per frame) leaving / arriving and its min / max inside the segment, so a dip
        (min well below both ends) or a push (max above both ends) is visible without rendering."""
        rows = []
        for i in range(len(self.frames) - 1):
            f0, f1 = self.frames[i], self.frames[i + 1]
            sp = self.speed(np.linspace(f0, f1, samples))
            v0 = float(np.linalg.norm(self.v_out[i][:min(2, self.dims)]))
            v1 = float(np.linalg.norm(self.v_in[i + 1][:min(2, self.dims)]))
            rows.append(dict(f0=float(f0), f1=float(f1), speed_start=round(v0, 4), speed_end=round(v1, 4),
                             speed_min=round(float(sp.min()), 4), speed_max=round(float(sp.max()), 4)))
        return rows

    def to_json(self):
        return json.dumps(dict(frames=self.frames.tolist(), values=self.values.tolist(), v_in=self.v_in.tolist(),
                               v_out=self.v_out.tolist(), extrapolate=self.extrapolate))

    @classmethod
    def from_json(cls, text):
        d = json.loads(text)
        return cls(d['frames'], d['values'], d['v_in'], d['v_out'], d.get('extrapolate', 'linear'))


def track(keys, *, smooth='steady', enter='auto', exit='auto', extrapolate='linear'):
    """A motion through position keys ``[(frame, value), ...]`` (value: number or tuple; frame px for `drive`).

    A key may carry options as a third item: ``(frame, value, {'v': speed})`` pins the speed there (a number, a tuple,
    ``'next'`` = the average speed of the following segment, ``'prev'``), ``{'v_in': ..., 'v_out': ...}`` pins a deliberate
    jump. ``smooth``, ``enter``, ``exit``: see the module doc."""
    parsed = [_split_key(k) for k in keys]
    parsed.sort(key=lambda k: k[0])
    if len(parsed) < 2:
        raise ValueError('track needs at least two keys')
    d = max(_vec(v).size for _, v, _ in parsed)
    fr = [f for f, _, _ in parsed]
    val = np.array([_vec(v, d) for _, v, _ in parsed])
    vin, vout = tangents(fr, val, smooth, enter, exit, [o for _, _, o in parsed])
    return Motion(fr, val, vin, vout, extrapolate)


def by_speed(keys, origin=0.0, *, extrapolate='linear'):
    """A motion from speed keys ``[(frame, speed), ...]`` (px per frame; number or tuple). The speed changes linearly between
    keys, so the position is exact and the speed continuous. ``origin`` is the value at the first key's frame.
    ``(frame, speed, {'v_out': speed2})`` jumps to ``speed2`` at that frame on purpose (a hit, a cut that changes the pace)."""
    parsed = [_split_key(k) for k in keys]
    parsed.sort(key=lambda k: k[0])
    if len(parsed) < 2:
        raise ValueError('by_speed needs at least two keys')
    d = max(_vec(v).size for _, v, _ in parsed)
    d = max(d, _vec(origin).size)
    fr = np.array([f for f, _, _ in parsed])
    if np.any(np.diff(fr) <= 0):
        raise ValueError('key frames must increase')
    vin = np.zeros((len(fr), d))
    vout = np.zeros((len(fr), d))
    for i, (_, v, o) in enumerate(parsed):
        bad = set(o) - {'v_out'}
        if bad:
            raise ValueError(f'by_speed key options: v_out only (got {sorted(bad)})')
        vin[i] = _vec(v, d)
        vout[i] = _vec(o['v_out'], d) if 'v_out' in o else vin[i]
    val = np.zeros((len(fr), d))
    val[0] = _vec(origin, d)
    for i in range(len(fr) - 1):
        val[i + 1] = val[i] + (fr[i + 1] - fr[i]) * (vout[i] + vin[i + 1]) / 2.0
    return Motion(fr, val, vin, vout, extrapolate)


# ---------------------------------------------------------------- Blender

def _bezier_keys(fc, frames, values, v_in, v_out, extrapolate):
    """Replace the keys of F-curve ``fc`` by exact cubic Hermite segments: Bezier keys, handles at 1/3 and 2/3."""
    fc.keyframe_points.clear()
    fc.keyframe_points.add(len(frames))
    for kp, f, v in zip(fc.keyframe_points, frames, values):
        kp.co = (f, v)
        kp.interpolation = 'BEZIER'
        kp.handle_left_type = 'FREE'
        kp.handle_right_type = 'FREE'
    n = len(frames)

    def set_handles():
        for i, kp in enumerate(fc.keyframe_points):
            f, v = frames[i], values[i]
            hl = (frames[i] - frames[i - 1]) / 3.0 if i > 0 else (frames[1] - frames[0]) / 3.0
            hr = (frames[i + 1] - frames[i]) / 3.0 if i < n - 1 else (frames[-1] - frames[-2]) / 3.0
            kp.handle_left = (f - hl, v - v_in[i] * hl)
            kp.handle_right = (f + hr, v + v_out[i] * hr)

    set_handles()
    fc.extrapolation = 'LINEAR' if extrapolate == 'linear' else 'CONSTANT'
    fc.update()
    set_handles()      # update() can recalculate FREE handles only when their type changed; set them again to be safe.


def _fcurve(idb, path, index):
    from . import anim
    ad = idb.animation_data_create()
    if ad.action is None:
        import bpy
        ad.action = bpy.data.actions.new(f'{idb.name}Action')
    for fc in anim._fcurves(ad.action):
        if fc.data_path == path and fc.array_index == index:
            return fc
    # Insert a throwaway key to let Blender create the slot / channel bag / F-curve, then replace its keys.
    scalar = isinstance(idb.path_resolve(path), (int, float))
    idb.keyframe_insert(data_path=path, index=-1 if scalar else index, frame=0)
    for fc in anim._fcurves(ad.action):
        if fc.data_path == path and fc.array_index == index:
            return fc
    raise RuntimeError(f'could not create the F-curve {path}[{index}] on {idb.name}')


def _write(idb, path, index, motion, axis, gain, offset, scale=1.0):
    """Key ``idb.path[index] = offset + scale * gain * motion[axis]`` with exact handles."""
    k = scale * gain
    vals = offset + k * motion.values[:, axis]
    fc = _fcurve(idb, path, index)
    _bezier_keys(fc, motion.frames.tolist(), vals.tolist(), (k * motion.v_in[:, axis]).tolist(),
                 (k * motion.v_out[:, axis]).tolist(), motion.extrapolate)
    return fc


def drive(layers, motion, center=None):
    """Hang layers / groups on one motion: ``layers=[(layer_or_group, gain), ...]``, gain a number or (gx, gy[, gz]).

    A rest-pose frame point p of a layer lands at ``p' = center + s * (p - center) + g * M(t)`` with ``s = 1 + (Z(t) - 1) * gz``
    when the motion has a zoom component (else s = 1). M is the motion (frame px, y down), g its gain per axis; g = 0 stays
    put, g < 0 moves the other way. Uses the same outer empty as `anim.parallax` (``<name>.parallax``); calling `drive` or
    `parallax` again on a target replaces it. The layer's own keys (`anim.key_*`, opacity, ...) are untouched and ride on top.
    Keys are Bezier with exact handles (`docs/reference/motion/shared_motion.md`), so `keyframe_check` and the Graph Editor see the real curve.
    Returns the list of driven empties."""
    import bpy
    from . import anim, core
    if not isinstance(motion, Motion):
        raise TypeError('drive needs a Motion (shared_motion.track / shared_motion.by_speed)')
    if motion.dims not in (1, 2, 3):
        raise ValueError('drive takes a 1-D (x), 2-D (x, y) or 3-D (x, y, zoom) motion')
    if center is None:
        r = bpy.context.scene.render
        center = (r.resolution_x / 2.0, r.resolution_y / 2.0)
    cx, cy = float(center[0]), float(center[1])
    S = core.S
    out = []
    for target, gain in layers:
        o = anim._resolve(target)
        g = _vec(gain, 3) if np.size(gain) != 2 else np.append(_vec(gain, 2), 1.0)
        if motion.dims == 3:
            z = np.concatenate((motion.values[:, 2], motion.at(np.linspace(*motion.span, 257))[:, 2]))
            if np.any(1.0 + (z - 1.0) * g[2] <= 0):
                raise ValueError(f'{o.name}: scale <= 0 somewhere (zoom gain {g[2]:g})')
        emp = anim._parallax_empty(o, (cx, cy))
        if emp.animation_data:
            emp.animation_data_clear()
        emp.location = anim._rest_loc(emp)        # components the motion does not key stay at rest
        emp.scale = (1.0, 1.0, 1.0)
        for p in (anim._STORE, 'k2d_parallax_factor', 'k2d_parallax_keys'):
            if p in emp:
                del emp[p]
        _write(emp, 'location', 0, motion, 0, g[0], cx * S, S)
        if motion.dims >= 2:
            _write(emp, 'location', 1, motion, 1, g[1], -cy * S, -S)
        if motion.dims == 3:
            for idx in (0, 1):
                _write(emp, 'scale', idx, motion, 2, g[2], 1.0 - g[2])
        emp[_PROP] = motion.to_json()
        emp[_GAIN_PROP] = [float(x) for x in g]
        out.append(emp)
    return out


def key(target, data_path, motion, *, axes=None, gain=1.0, rest=None):
    """Key any property from a motion: ``target.data_path[i] = rest[i] + sum(gain_k * motion[axis_k])`` for each
    ``(i, axis_k, gain_k)`` in ``axes`` (default: component i follows motion axis i times ``gain``). Use it to move a 3D camera,
    a light, a numpy-effect parameter or a 2D layer property with the same motion as `drive`, so speeds match across shots
    rendered separately. ``rest`` defaults to the property's current value. Bezier keys with exact handles. Returns target."""
    from . import anim
    if not isinstance(motion, Motion):
        raise TypeError('key needs a Motion (shared_motion.track / shared_motion.by_speed)')
    t = anim._resolve(target)
    cur = getattr(t, data_path)
    is_array = not isinstance(cur, (int, float))
    n = len(cur) if is_array else 1
    base = _vec(rest if rest is not None else (list(cur) if is_array else cur), n)
    if axes is None:
        g = _vec(gain, min(n, motion.dims)) if np.size(gain) > 1 else np.repeat(float(gain), min(n, motion.dims))
        axes = [(i, i, float(g[i])) for i in range(min(n, motion.dims))]
    by_index = {}
    for i, axis, g in axes:
        if not 0 <= int(axis) < motion.dims:
            raise ValueError(f'motion axis {axis} out of range (motion has {motion.dims})')
        if not 0 <= int(i) < n:
            raise ValueError(f'{data_path} has {n} component(s); index {i} out of range')
        by_index.setdefault(int(i), []).append((int(axis), float(g)))
    idb = t.id_data
    path = data_path if t is idb else t.path_from_id(data_path)
    for i, terms in by_index.items():
        vals = base[i] + sum(g * motion.values[:, a] for a, g in terms)
        vin = sum(g * motion.v_in[:, a] for a, g in terms)
        vout = sum(g * motion.v_out[:, a] for a, g in terms)
        fc = _fcurve(idb, path, i if is_array else 0)
        _bezier_keys(fc, motion.frames.tolist(), np.atleast_1d(vals).tolist(), np.atleast_1d(vin).tolist(),
                     np.atleast_1d(vout).tolist(), motion.extrapolate)
    try:
        idb[_PROP] = motion.to_json()
    except TypeError:
        pass
    return t


def info(layer):
    """Read back a driven layer: ``{'motion': Motion, 'gain': (gx, gy, gz), 'center': (x, y)}``, or None."""
    import bpy
    from . import anim, core
    o = anim._resolve(layer)
    name = o.get(core.PARALLAX_PROP)
    if not name or name not in bpy.data.objects:
        return None
    emp = bpy.data.objects[name]
    if _PROP not in emp:
        return None
    return {'motion': Motion.from_json(emp[_PROP]), 'gain': tuple(emp[_GAIN_PROP]),
            'center': tuple(emp['k2d_parallax_center'])}
