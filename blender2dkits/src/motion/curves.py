"""Editable motion presets, After Effects temporal handles, curve previews and plain-Python curve evaluation.

`value(curve, t)` and `remap(frame, f0, f1, curve)` give the value of any named curve with no Blender running, for numpy
effects and scripts. `ramp(...)` builds a piecewise speed ramp (fast in, slow show, fast out). `optical_zoom` interpolates a
focal length through 1/lens. Curve names and what to use them for: `docs/reference/motion/curves.md`."""
import math
import re
from pathlib import Path

__all__ = ['PRESETS', 'ae_ease', 'describe', 'speed_profile', 'preview_png', 'value', 'remap', 'ramp', 'Ramp', 'optical_zoom']

# easings.net CSS control points, in / out / in-out order.
_FAMILIES = {
    'sine': ((.12, 0, .39, 0), (.61, 1, .88, 1), (.37, 0, .63, 1)),
    'quad': ((.11, 0, .5, 0), (.5, 1, .89, 1), (.45, 0, .55, 1)),
    'cubic': ((.32, 0, .67, 0), (.33, 1, .68, 1), (.65, 0, .35, 1)),
    'quart': ((.5, 0, .75, 0), (.25, 1, .5, 1), (.76, 0, .24, 1)),
    'quint': ((.64, 0, .78, 0), (.22, 1, .36, 1), (.83, 0, .17, 1)),
    'expo': ((.7, 0, .84, 0), (.16, 1, .3, 1), (.87, 0, .13, 1)),
    'circ': ((.55, 0, 1, .45), (0, .55, .45, 1), (.85, 0, .15, 1)),
    'back': ((.36, 0, .66, -.56), (.34, 1.56, .64, 1), (.68, -.6, .32, 1.6)),
}
PRESETS = {f'ease-{direction}-{family}': points for family, variants in _FAMILIES.items()
           for direction, points in zip(('in', 'out', 'in-out'), variants)}
_ALIASES = {name.replace('-', ''): name for name in PRESETS}
PRESETS.update({
    'pop': (.2, 1.48, .38, 1), 'settle': (.22, 1.16, .45, 1),
    'snappy': (.16, .88, .25, 1), 'gentle': (.32, .12, .62, 1),
    'anticipate': (.48, -.36, .78, .5), 'whip': (.78, 0, .94, .35),
    'drift': (.38, .28, .62, .72), 'glide': (.18, .54, .42, 1),
    'lift': (.28, .04, .32, 1), 'brake': (.1, .8, .18, 1),
    'easy-ease': (.3333, 0, .6667, 1), 'easy-ease-in': (0, 0, .6667, 1),
    'easy-ease-out': (.3333, 0, 1, 1),
    # Film-camera S curves: slow start, speed peak at t = .34-.41, long soft landing. Measured peaks: docs/reference/motion/curves.md.
    'cinema': (.58, 0, .14, 1), 'cinema-push': (.5, 0, .14, 1), 'cinema-long': (.62, 0, .18, 1),
})

_NATIVE = {f'{family}-{direction}': (family.upper(), 'EASE_' + direction.upper().replace('-', '_'))
           for family in (*_FAMILIES, 'elastic', 'bounce') for direction in ('in', 'out', 'in-out')}
_DEFAULTS = {'BACK': {'back': 1.70158}, 'ELASTIC': {'amplitude': .8, 'period': 4.1}}


def _native_spec(curve):
    """Canonical store form is a name or (name, options), both JSON-safe."""
    if isinstance(curve, dict):
        name = curve.get('name')
        options = {k: v for k, v in curve.items() if k != 'name'}
    elif isinstance(curve, (list, tuple)) and len(curve) == 2 and isinstance(curve[1], dict):
        name, options = curve
    elif isinstance(curve, str) and curve in _NATIVE:
        return curve
    else:
        return None
    if not isinstance(name, str) or name not in _NATIVE:
        raise ValueError(f'unknown native easing {name!r}')
    mode = _NATIVE[name][0]
    if mode == 'BACK' and 'amplitude' in options:
        options = dict(options)
        if 'back' in options:
            raise ValueError('supply back or amplitude, not both')
        options['back'] = options.pop('amplitude')
    allowed = _DEFAULTS.get(mode, {})
    if options.keys() - allowed.keys():
        raise ValueError(f'{name} accepts {list(allowed)}')
    options = {k: float(v) for k, v in options.items()}
    if any(not math.isfinite(v) for v in options.values()):
        raise ValueError('native easing parameters must be finite')
    return (name, options) if options else name


_CSS_PRESETS = {
    'linear': 'linear',
    'ease': (0.25, 0.1, 0.25, 1.0),
    'ease-in': (0.42, 0.0, 1.0, 1.0),
    'ease-out': (0.0, 0.0, 0.58, 1.0),
    'ease-in-out': (0.42, 0.0, 0.58, 1.0),
    'step': 'step',
}


def _parse_curve(curve):
    """Resolve a curve to a mode, Bezier controls, or a native easing specification."""
    if isinstance(curve, str):
        c = curve.strip().lower()
        c = _ALIASES.get(c, c)
        if c == 'smooth':           # speed-continuous through keys (anim._rebuild); one segment alone = constant speed
            return 'smooth'
        if c in _NATIVE:
            return c
        if c in _CSS_PRESETS:
            return _CSS_PRESETS[c]
        if c in PRESETS:
            return PRESETS[c]
        m = re.fullmatch(r'cubic-bezier\(([^)]*)\)', c)
        if m:
            curve = [float(v) for v in m.group(1).split(',')]
        else:
            raise ValueError(f'unknown curve {curve!r}; use {sorted(_CSS_PRESETS.keys() | PRESETS.keys() | _NATIVE.keys())}, (x1,y1,x2,y2) or cubic-bezier(...)')
    native = _native_spec(curve)
    if native is not None:
        return native
    c = tuple(float(v) for v in curve)
    if len(c) != 4:
        raise ValueError('a cubic-bezier curve needs 4 numbers')
    if not (0.0 <= c[0] <= 1.0 and 0.0 <= c[2] <= 1.0):
        raise ValueError('cubic-bezier x1 and x2 must be within 0..1')
    return 'linear' if c == (0.0, 0.0, 1.0, 1.0) else c


def _bisect_bezier(x, calc_x, lo, hi, steps, tolerance=None):
    """Curves use the final bracket midpoint. Remotion stops on x error or after its tenth sample."""
    for _ in range(steps):
        t = lo + (hi - lo) / 2
        error = calc_x(t) - x
        if tolerance is not None and abs(error) <= tolerance:
            return t
        if error < 0:
            lo = t
        else:
            hi = t
    return (lo + hi) / 2 if tolerance is None else t


def _sine_in(t, cos):
    return 1 - cos((t * math.pi) / 2)


def _circle_in(t, sqrt):
    return 1 - sqrt(1 - t * t)


def _bezier_value(c, t):
    """CSS timing function value at progress t (0..1): solves x(s) = t by bisection, returns y(s). 'step' returns 0
    until t reaches 1 (step-end)."""
    if c in ('linear', 'smooth'):
        return t
    if c == 'step':
        return 1.0 if t >= 1.0 else 0.0
    if _native_spec(c) is not None:
        raise ValueError('use curves.speed_profile or preview_png for native easing')
    x1, y1, x2, y2 = c
    if t <= 0:
        return 0.0
    if t >= 1:
        return 1.0

    def b(s, a, d):
        return 3 * (1 - s) ** 2 * s * a + 3 * (1 - s) * s * s * d + s ** 3
    return b(_bisect_bezier(t, lambda s: b(s, x1, x2), 0., 1., 80), y1, y2)


def _apply_native(key, spec):
    name, options = (spec, {}) if isinstance(spec, str) else spec
    mode, direction = _NATIVE[name]
    key.interpolation = mode
    key.easing = direction
    for prop, value in (_DEFAULTS.get(mode, {}) | options).items():
        setattr(key, prop, value)


def _read_native(key):
    name = key.interpolation.lower() + '-' + key.easing.removeprefix('EASE_').lower().replace('_', '-')
    if name not in _NATIVE:
        return None
    options = {prop: getattr(key, prop) for prop, default in _DEFAULTS.get(key.interpolation, {}).items()
               if not math.isclose(getattr(key, prop), default, abs_tol=1e-6)}
    return {'name': name, **options} if options else name


def ae_ease(out_influence=33.33, in_influence=33.33, out_speed=0.0, in_speed=0.0,
            value_delta=None, duration_frames=None, fps=None):
    """AE temporal influence (%) and signed speed (value units/sec) for a scalar segment."""
    a, b = out_influence / 100, in_influence / 100
    if not (0 <= a <= 1 and 0 <= b <= 1):
        raise ValueError('influence must be within 0..100 percent')
    if not (math.isfinite(out_speed) and math.isfinite(in_speed)):
        raise ValueError('speeds must be finite')
    scale = 0
    if out_speed or in_speed:
        if not value_delta or not duration_frames or duration_frames <= 0 or not fps or fps <= 0:
            raise ValueError('nonzero speeds need a nonzero value_delta and positive duration_frames and fps')
        if not all(math.isfinite(v) for v in (duration_frames, fps, value_delta)):
            raise ValueError('duration_frames, fps and value_delta must be finite')
        scale = duration_frames / fps / value_delta
    return a, a * out_speed * scale, round(1 - b, 15), 1 - b * in_speed * scale


def _elastic_in(t, amplitude, period):
    """Normalized rise over the preview's unit change and 30-frame duration."""
    import numpy as np
    frames_from_peak = (t - 1) * 30
    amplitude = max(0., amplitude)  # Keyframe.amplitude RNA lower bound
    if amplitude < 1:
        phase = period / 4
        # Blender blends back to full strength over the quarter-wave nearest the peak.
        distance = np.minimum(1., np.abs(frames_from_peak / phase))
        strength = 1 + (amplitude - 1) * distance
    else:
        phase = period * math.asin(1 / amplitude) / math.tau
        strength = amplitude
    angle = (frames_from_peak - phase) * (math.tau / period)
    return -strength * np.exp2(10 * (t - 1)) * np.sin(angle)


def _native_in(mode, t, options, in_out):
    """Rising half used by Blender's BLI easing equations (blenlib/intern/easing.cc)."""
    import numpy as np
    if mode == 'QUAD':
        return t * t
    powers = {'CUBIC': 3, 'QUART': 4, 'QUINT': 5}
    if mode in powers:
        return t ** powers[mode]
    if mode == 'SINE':
        return _sine_in(t, np.cos)
    if mode == 'CIRC':
        return _circle_in(t, np.sqrt)
    if mode == 'EXPO':
        return np.expm1(t * (10 * math.log(2))) / 1023
    if mode == 'BACK':
        back = options['back'] * (1.525 if in_out else 1)
        return t * t * ((back + 1) * t - back)
    if mode == 'BOUNCE':
        # Reflect the four parabolic arcs of ease-out about the midpoint.
        u = (1 - t) * 2.75
        bounce = np.select([u < 1, u < 2, u < 2.5],
                           [u*u, (u - 1.5)**2 + .75, (u - 2.25)**2 + .9375],
                           default=(u - 2.625)**2 + .984375)
        return 1 - bounce
    if mode == 'ELASTIC':
        period = options['period'] or 30 * (.45 if in_out else .3)
        return _elastic_in(t, options['amplitude'], period)
    raise ValueError(f'unknown native mode {mode!r}')


def _native_samples(spec, times):
    import numpy as np
    name, options = (spec, {}) if isinstance(spec, str) else spec
    mode, direction = _NATIVE[name]
    options = _DEFAULTS.get(mode, {}) | options
    if direction == 'EASE_IN_OUT':
        if mode == 'SINE':
            return (1 - np.cos(math.pi * times)) / 2
        folded = 2 * np.minimum(times, 1 - times)
        half = .5 * _native_in(mode, folded, options, True)
        values = np.where(times < .5, half, 1 - half)
    elif direction == 'EASE_OUT':
        values = 1 - _native_in(mode, 1 - times, options, False)
    else:
        values = _native_in(mode, times, options, False)
    # Elastic has exact keyed endpoints even when its damped sine has a residual.
    values[0], values[-1] = 0., 1.
    return values


def _samples(curve, n):
    """Sample a unit change over 30 frames, including both endpoints."""
    import numpy as np
    if n < 2:
        raise ValueError('at least two samples required')
    c = _parse_curve(curve)
    times = np.linspace(0, 1, n)
    native = _native_spec(c)
    if native is not None:
        return _native_samples(native, times)
    return np.array([_bezier_value(c, t) for t in times])


def speed_profile(curve, n=101):
    """Return n signed slopes at evenly spaced times, estimated by finite differences."""
    import numpy as np
    return (np.gradient(_samples(curve, n)) * (n - 1)).tolist()


def describe(curve):
    """Describe the direction of travel, approximate peak speed and AE handle equivalents."""
    import numpy as np
    c = _parse_curve(curve)
    values = _samples(c, 201)
    slopes = np.gradient(values) * 200
    peak = int(np.argmax(np.abs(slopes)))
    timing = ('Constant speed.' if np.ptp(slopes) < 1e-7 else
              f'Peak speed is about {abs(slopes[peak]):.2f}x average at {peak / 2:g}% of the segment.')
    if c == 'step':
        return 'Holds until the final key, then jumps. AE equivalent: Hold.'
    if min(values) < -1e-5:
        timing += ' Pulls back before advancing.'
    if max(values) > 1.00001:
        timing += ' Crosses the target and returns.'
    if _native_spec(c) is not None:
        return timing + ' Native easing has no single pair of AE temporal handles.'
    x1, y1, x2, y2 = (1/3, 1/3, 2/3, 2/3) if c in ('linear', 'smooth') else c
    def slope(x, y, next_x, next_y):
        if x:
            return y / x
        if y:
            return math.copysign(math.inf, y)
        if next_x:
            return next_y / next_x
        return math.copysign(math.inf, next_y) if next_y else 1
    start = slope(x1, y1, x2, y2)
    end = slope(1-x2, 1-y2, 1-x1, 1-y1)
    return (f'{timing} AE outgoing/incoming influence {100*x1:g}% / {100*(1-x2):g}%, '
            f'signed speed {start:.3g}x / {end:.3g}x the mean velocity.')


def preview_png(curves_list, path):
    """Draw labelled value and signed speed plots for a unit change over 30 frames."""
    import numpy as np
    from .primitives import _draw_text, write_png
    curves = list(curves_list)
    if not curves:
        raise ValueError('supply at least one curve')
    values = np.array([_samples(c, 241) for c in curves])
    speeds = np.gradient(values, axis=1) * 240
    colors = [(29, 97, 166), (188, 63, 44), (20, 127, 92), (127, 73, 165), (154, 103, 10)]
    canvas = np.full((220 + 14 * len(curves), 640, 3), 250, np.uint8)
    ink = (40, 47, 55)
    for left, title, data in ((48, 'Value', values), (366, 'Speed (x mean)', speeds)):
        _draw_text(canvas, left, 8, title, ink)
        low, high = min(0., data.min()), max(1., data.max())
        def row(v):
            return np.rint(178 - 140 * (v-low)/(high-low)).astype(int)
        for level in sorted({low, 0., high}):
            y = row(level)
            canvas[y, left:left+241] = (182, 188, 194)
            _draw_text(canvas, left-44, y-3, f'{level:.2g}', ink, 1)
        for i, series in enumerate(data):
            ys = row(series)
            for x, (a, b) in enumerate(zip(ys, ys[1:])):
                canvas[min(a,b):max(a,b)+1, left+x] = colors[i % len(colors)]
        _draw_text(canvas, left, 187, '0%          segment time           100%', ink, 1)
    for i, curve in enumerate(curves):
        color = colors[i % len(colors)]
        _draw_text(canvas, 48, 213+14*i, str(curve), color, 1)
    return Path(write_png(path, canvas))


# ------------------------------------------------------------------ plain-Python evaluation (no bpy)

def _is_array(t):
    return isinstance(t, (list, tuple)) or getattr(t, 'ndim', 0) > 0


def _bezier_array(c, t):
    """Vectorised `_bezier_value` for an array of progress values already clipped to 0..1."""
    import numpy as np
    x1, y1, x2, y2 = c
    lo, hi = np.zeros_like(t), np.ones_like(t)
    for _ in range(60):
        mid = (lo + hi) / 2
        x = 3 * (1 - mid) ** 2 * mid * x1 + 3 * (1 - mid) * mid * mid * x2 + mid ** 3
        below = x < t
        lo, hi = np.where(below, mid, lo), np.where(below, hi, mid)
    s = (lo + hi) / 2
    return 3 * (1 - s) ** 2 * s * y1 + 3 * (1 - s) * s * s * y2 + s ** 3


def value(curve, t):
    """Fraction of the change completed at progress ``t`` (0..1) for any curve that ``curve=`` accepts: a preset name
    (``'ease-out-expo'``, ``'cinema'``, ``'pop'``), a Blender native name (``'back-out'``, ``'elastic-out'``,
    ``'bounce-out'``), a CSS name, a 4-tuple, ``'cubic-bezier(...)'`` or ``('elastic-out', {...})``.

    Plain Python: no bpy (NumPy is used for arrays and native curves). ``t`` is clipped to 0..1 and may be a number or an
    array; the result has the same shape. The value matches what Blender's F-curve returns for the same curve on a
    two-key segment (tests/curves). Native elastic and bounce are evaluated for a unit change over 30 frames, as
    `preview_png` draws them."""
    c = _parse_curve(curve)
    native = _native_spec(c)
    if not _is_array(t):
        t = float(t)
        if not math.isfinite(t):
            raise ValueError('t must be finite')
        t = min(1.0, max(0.0, t))
        if native is None:
            return float(_bezier_value(c, t))
        if t <= 0.0 or t >= 1.0:
            return t
        import numpy as np
        return float(_native_samples(native, np.array([0., t, 1.]))[1])
    import numpy as np
    arr = np.clip(np.asarray(t, dtype=float), 0.0, 1.0)
    if native is None:
        if c in ('linear', 'smooth'):
            return arr
        if c == 'step':
            return np.where(arr >= 1.0, 1.0, 0.0)
        return np.where(arr <= 0, 0.0, np.where(arr >= 1, 1.0, _bezier_array(c, arr)))
    flat = np.concatenate(([0.], arr.ravel(), [1.]))
    out = _native_samples(native, flat)[1:-1].reshape(arr.shape)
    return np.where(arr <= 0, 0.0, np.where(arr >= 1, 1.0, out))


def remap(frame, f0, f1, curve='ease-out-cubic', v0=0.0, v1=1.0, clamp=True):
    """Value of `curve` at ``frame``, running from ``v0`` at ``f0`` to ``v1`` at ``f1``. For numpy effects:
    ``reveal = curves.remap(f, 10, 28, 'ease-out-expo')``. ``frame`` may be a number or an array.

    ``clamp=True`` holds ``v0`` before ``f0`` and ``v1`` after ``f1``. ``clamp=False`` carries on outside the interval in a
    straight line at the speed the curve has at that end (a curve that lands softly then holds still)."""
    if not f1 > f0:
        raise ValueError('f1 must be greater than f0')
    if _is_array(frame):
        import numpy as np
        u = (np.asarray(frame, dtype=float) - f0) / (f1 - f0)
    else:
        u = (float(frame) - f0) / (f1 - f0)
    p = value(curve, u)
    if not clamp:
        eps = 1e-4
        start = value(curve, eps) / eps
        end = (1.0 - value(curve, 1.0 - eps)) / eps
        if _is_array(u):
            import numpy as np
            p = np.where(u < 0, u * start, np.where(u > 1, 1.0 + (u - 1.0) * end, p))
        elif u < 0:
            p = u * start
        elif u > 1:
            p = 1.0 + (u - 1.0) * end
    return v0 + (v1 - v0) * p


class Ramp:
    """Piecewise progress curve made by `ramp`. Call it with a time 0..1 (number or array) to get progress 0..1.

    ``knots`` is ``[(t, progress), ...]`` including both ends; ``curves`` holds one curve per segment."""

    def __init__(self, segments):
        parsed = []
        for seg in segments:
            if len(seg) == 2:
                dur, dp, c = seg[0], seg[1], 'linear'
            elif len(seg) == 3:
                dur, dp, c = seg
            else:
                raise ValueError('a ramp segment is (duration, progress) or (duration, progress, curve)')
            dur, dp = float(dur), float(dp)
            if not (math.isfinite(dur) and dur > 0 and math.isfinite(dp)):
                raise ValueError('segment duration must be positive and progress finite')
            _parse_curve(c)
            parsed.append((dur, dp, c))
        if not parsed:
            raise ValueError('supply at least one segment')
        total_t = sum(p[0] for p in parsed)
        total_p = sum(p[1] for p in parsed)
        if abs(total_p) < 1e-12:
            raise ValueError('segment progress shares must not sum to zero')
        t = p = 0.0
        self.knots = [(0.0, 0.0)]
        for dur, dp, _ in parsed:
            t += dur / total_t
            p += dp / total_p
            self.knots.append((t, p))
        self.knots[-1] = (1.0, 1.0)
        self.curves = [list(c) if isinstance(c, tuple) else c for _, _, c in parsed]

    def __call__(self, t):
        if not _is_array(t):
            t = min(1.0, max(0.0, float(t)))
            for (t0, p0), (t1, p1), c in zip(self.knots, self.knots[1:], self.curves):
                if t <= t1:
                    return p0 + (p1 - p0) * value(c, (t - t0) / (t1 - t0))
            return 1.0
        import numpy as np
        arr = np.clip(np.asarray(t, dtype=float), 0.0, 1.0)
        out = np.ones_like(arr)
        done = np.zeros(arr.shape, bool)
        for (t0, p0), (t1, p1), c in zip(self.knots, self.knots[1:], self.curves):
            m = ~done & (arr <= t1)
            if m.any():
                out[m] = p0 + (p1 - p0) * value(c, (arr[m] - t0) / (t1 - t0))
            done |= m
        return out

    def keys(self, f0, f1, v0=0.0, v1=1.0):
        """Keyframes that reproduce the ramp in Blender: ``(keys, curves)``, used as ``anim.ease(target, prop, *ramp.keys(...))``.
        Key frames fall on the knots and may be fractional; round them yourself if the timing allows."""
        if not f1 > f0:
            raise ValueError('f1 must be greater than f0')
        keys = [(f0 + t * (f1 - f0), v0 + (v1 - v0) * p) for t, p in self.knots]
        return keys, list(self.curves)

    def speed(self, n=101):
        """Signed progress speed at n evenly spaced times (1 = the speed of a straight line)."""
        import numpy as np
        y = self(np.linspace(0.0, 1.0, n))
        return (np.gradient(y) * (n - 1)).tolist()


def ramp(segments):
    """Describe a speed ramp as ``[(duration, progress, curve), ...]`` and get a `Ramp` (a function time -> progress).

    ``duration`` and ``progress`` are shares: each list is normalised to sum to 1, so ``(2, 6, ...)`` and ``(1, 3, ...)``
    mean the same. ``curve`` is any name `value` accepts (default ``'linear'``) and shapes that segment between its
    two knots. Fast in, slow show, fast out::

        r = curves.ramp([(1, 6, 'ease-out-expo'), (3, 1, 'linear'), (1, 3, 'ease-in-cubic')])
        r(0.5)                                          # progress halfway through the move
        anim.ease(obj, 'empty_display_size', *r.keys(1, 120, 0, 500))   # the same ramp as keyframes
    """
    return Ramp(segments)


def optical_zoom(keys, curve='cinema', step=1.0):
    """Focal-length keys whose ``1/lens`` runs through `curve`, not ``lens`` itself (the field of view then changes more evenly).

    ``keys=[(frame, lens_mm), ...]`` in increasing frame order; ``curve`` is one curve, or a list with one per segment.
    Returns ``[(frame, lens_mm), ...]`` sampled every ``step`` frames (both ends of every segment included); key them with
    linear interpolation. Interpolating ``lens`` directly front-loads the push: going 24 -> 50 mm on a 36 mm sensor, the first
    quarter of a linear-time move covers 37% of the field-of-view change, against 22% when 1/lens is interpolated."""
    keys = [(float(f), float(l)) for f, l in keys]
    n = len(keys) - 1
    if n < 1 or any(b[0] <= a[0] for a, b in zip(keys, keys[1:])) or any(not (l > 0 and math.isfinite(l)) for _, l in keys):
        raise ValueError('supply two or more (frame, lens) keys with increasing frames and positive lenses')
    if not step > 0:
        raise ValueError('step must be positive')
    per = list(curve) if isinstance(curve, list) and not all(isinstance(v, (int, float)) for v in curve) else [curve] * n
    if len(per) != n:
        raise ValueError('one curve per segment expected')
    out = []
    for (f0, l0), (f1, l1), c in zip(keys, keys[1:], per):
        frames = [f0 + i * step for i in range(int((f1 - f0) / step + 1e-9))] + [f1]
        for f in frames:
            if out and out[-1][0] == f:
                continue
            inv = 1 / l0 + (1 / l1 - 1 / l0) * value(c, (f - f0) / (f1 - f0))
            out.append((f, 1 / inv))
    return out
