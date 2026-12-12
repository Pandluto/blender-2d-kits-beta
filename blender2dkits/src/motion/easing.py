"""blender2dkits.easing: Remotion's `Easing`, `interpolate`, `spring`, `measureSpring` and `interpolateColors`, ported
line by line, plus writers that bake them as one CONSTANT key per frame (what Remotion renders, exact at every frame).

Source of the port: the `remotion` npm package, version 4.0.547, files `dist/cjs/easing.js`, `bezier.js`, `interpolate.js`,
`interpolate-colors.js`, `spring/index.js`, `spring/measure-spring.js`, `spring/spring-utils.js`. The maths part (everything
above "Writers") has no Blender dependency and runs in any Python 3; `core` is imported only inside the writers.
Compared with the real package in `tests/easing/run.py`.

    from blender2dkits import easing as E
    E.interpolate(frame, [0, 30], [0, 1], easing=E.Easing.out(E.Easing.cubic), extrapolate_right='clamp')
    E.spring(frame, 30, {'damping': 12, 'stiffness': 120})
    E.key_spring(layer, 'opacity', (0, 40), fps=30, config={'damping': 200})
"""
import math
import re
import struct
from decimal import Decimal, ROUND_HALF_UP

from .curves import _bisect_bezier, _circle_in, _sine_in

__all__ = ['Easing', 'interpolate', 'spring', 'measure_spring', 'interpolate_colors', 'parse_color', 'rgba_string',
           'key', 'key_interpolate', 'key_spring', 'key_color', 'DEFAULT_SPRING', 'REMOTION_VERSION']

REMOTION_VERSION = '4.0.547'
DEFAULT_SPRING = {'damping': 10, 'mass': 1, 'stiffness': 100, 'overshootClamping': False}


# ------------------------------------------------------------------ JS number helpers
def _pow(a, b):
    """JS `a ** b` (NaN / Infinity instead of exceptions or complex numbers)."""
    try:
        r = math.pow(a, b)
    except OverflowError:
        return math.inf
    except ValueError:
        if a == 0 and b < 0:
            return math.inf
        return math.nan
    return r


def _round(x):
    """JS Math.round."""
    return math.floor(x + 0.5)


def _clamp_unit(t):
    return min(1, max(0, t))


def _f32(v):
    return struct.unpack('f', struct.pack('f', v))[0]


# ------------------------------------------------------------------ bezier.js
def _bezier(mX1, mY1, mX2, mY2):
    if not (0 <= mX1 <= 1 and 0 <= mX2 <= 1):
        raise ValueError('bezier x values must be in [0, 1] range')
    SIZE = 11
    STEP = 1.0 / (SIZE - 1.0)

    def A(a1, a2):
        return 1.0 - 3.0 * a2 + 3.0 * a1

    def B(a1, a2):
        return 3.0 * a2 - 6.0 * a1

    def C(a1):
        return 3.0 * a1

    def calc(t, a1, a2):
        return ((A(a1, a2) * t + B(a1, a2)) * t + C(a1)) * t

    def slope(t, a1, a2):
        return 3.0 * A(a1, a2) * t * t + 2.0 * B(a1, a2) * t + C(a1)

    samples = [0.0] * SIZE
    if mX1 != mY1 or mX2 != mY2:
        for i in range(SIZE):
            samples[i] = _f32(calc(i * STEP, mX1, mX2))          # Float32Array in the original

    def newton(aX, g):
        for _ in range(4):
            s = slope(g, mX1, mX2)
            if s == 0.0:
                return g
            g -= (calc(g, mX1, mX2) - aX) / s
        return g

    def t_for_x(aX):
        start = 0.0
        cur = 1
        last = SIZE - 1
        while cur != last and samples[cur] <= aX:
            start += STEP
            cur += 1
        cur -= 1
        dist = (aX - samples[cur]) / (samples[cur + 1] - samples[cur])
        guess = start + dist * STEP
        init = slope(guess, mX1, mX2)
        if init >= 0.001:
            return newton(aX, guess)
        if init == 0.0:
            return guess
        return _bisect_bezier(aX, lambda t: calc(t, mX1, mX2), start, start + STEP, 10, 0.0000001)

    def fn(x):
        cx = min(1, max(0, x))
        if mX1 == mY1 and mX2 == mY2:
            return cx
        if cx == 0:
            return 0
        if cx == 1:
            return 1
        return calc(t_for_x(cx), mY1, mY2)
    return fn


# ------------------------------------------------------------------ spring/spring-utils.js, measure-spring.js, index.js
def _resolve_config(config):
    c = dict(DEFAULT_SPRING)
    for k, v in (config or {}).items():
        if v is not None:
            c[k] = v
    return c


def _advance(state, now, c, k, m):
    """spring-utils.js `advance`. state = (current, velocity, lastTimestamp); toValue is 1."""
    toValue = 1
    current, velocity, last = state
    delta = min(now - last, 64)
    if c <= 0:
        raise ValueError('Spring damping must be greater than 0, otherwise the spring() animation will never end, '
                         'causing an infinite loop.')
    v0 = -velocity
    x0 = toValue - current
    zeta = c / (2 * math.sqrt(k * m))
    omega0 = math.sqrt(k / m)
    t = delta / 1000
    if zeta < 1:
        omega1 = omega0 * math.sqrt(1 - zeta ** 2)
        sin1 = math.sin(omega1 * t)
        cos1 = math.cos(omega1 * t)
        env = math.exp(-zeta * omega0 * t)
        frag1 = env * (sin1 * ((v0 + zeta * omega0 * x0) / omega1) + x0 * cos1)
        pos = toValue - frag1
        vel = zeta * omega0 * frag1 - env * (cos1 * (v0 + zeta * omega0 * x0) - omega1 * x0 * sin1)
    else:
        env = math.exp(-omega0 * t)
        pos = toValue - env * (x0 + (v0 + omega0 * x0) * t)
        vel = env * (v0 * (t * omega0 - 1) + t * x0 * omega0 * omega0)
    return (pos, vel, now)


_STEPPERS = {}


def _state_at_int(f, fps, c, m, k):
    """State after the integer-frame steps 0..f (Remotion's calculationCache chain)."""
    key_ = (fps, c, m, k)
    chain = _STEPPERS.setdefault(key_, [])
    while len(chain) <= f:
        i = len(chain)
        prev = chain[-1] if chain else (0, 0, 0)
        chain.append(_advance(prev, (i / fps) * 1000, c, k, m))
    return chain[f]


def _spring_calculation(frame, fps, config):
    """spring-utils.js `springCalculation`: returns (current, velocity, lastTimestamp) of the 0 -> 1 spring."""
    rc = _resolve_config(config)
    c, m, k = rc['damping'], rc['mass'], rc['stiffness']
    fc = max(0, frame)
    fl = math.floor(fc)
    state = _state_at_int(fl, fps, c, m, k)
    rest = fc % 1
    if rest > 0:
        state = _advance(state, (fc / fps) * 1000, c, k, m)
    return state


def measure_spring(fps, config=None, threshold=0.005):
    """Frames until the spring stays within `threshold` of 1 (measure-spring.js; 0.005 is the default)."""
    if threshold is None:
        threshold = 0.005
    if threshold == 0:
        return math.inf
    if threshold == 1:
        return 0
    if threshold != threshold or threshold in (math.inf, -math.inf):
        raise TypeError('Threshold is NaN or not finite')
    if threshold < 0:
        raise TypeError('Threshold is below 0')
    frame = 0

    def diff():
        return abs(_spring_calculation(frame, fps, config)[0] - 1)
    d = diff()
    while d >= threshold:
        frame += 1
        d = diff()
    finished = frame
    i = 0
    while i < 20:
        frame += 1
        d = diff()
        if d >= threshold:
            i = 0
            finished = frame + 1
        i += 1
    return finished


def spring(frame, fps, config=None, from_=0, to=1, duration_in_frames=None, duration_rest_threshold=None,
           delay=0, reverse=False):
    """Remotion `spring({frame, fps, config, from, to, durationInFrames, durationRestThreshold, delay, reverse})`.
    `config` keys: damping (10), mass (1), stiffness (100), overshootClamping (False)."""
    config = config or {}
    if duration_in_frames is not None and not (duration_in_frames > 0):
        raise ValueError('durationInFrames must be positive')
    if not fps > 0:
        raise ValueError('fps must be positive')
    thr = 0.005 if duration_rest_threshold is None else duration_rest_threshold
    need = reverse or duration_in_frames is not None
    natural = measure_spring(fps, config, thr) if need else None
    p = (duration_in_frames if duration_in_frames is not None else natural) - frame if reverse else frame
    d = p + (delay if reverse else -delay)
    dur = d if duration_in_frames is None else d / (duration_in_frames / natural)
    if duration_in_frames and d > duration_in_frames:
        return to
    cur = _spring_calculation(dur, fps, config)[0]
    inner = min(cur, 1) if config.get('overshootClamping') else cur
    if from_ == 0 and to == 1:
        return inner
    return interpolate(inner, [0, 1], [from_, to])


# ------------------------------------------------------------------ easing.js
def _mark_extend(fn, flag):
    fn.remotionShouldExtendRight = flag
    return fn


class Easing:
    """Remotion `Easing`: every member is a callable t -> y (or a factory returning one)."""

    @staticmethod
    def step0(n):
        return 1 if n > 0 else 0

    @staticmethod
    def step1(n):
        return 1 if n >= 1 else 0

    @staticmethod
    def linear(t):
        return t

    _ease = None

    @staticmethod
    def ease(t):
        if Easing._ease is None:
            Easing._ease = _bezier(0.42, 0, 1, 1)
        return Easing._ease(t)

    @staticmethod
    def quad(t):
        return t * t

    @staticmethod
    def cubic(t):
        return t * t * t

    @staticmethod
    def poly(n):
        return lambda t: _pow(t, n)

    @staticmethod
    def sin(t):
        return _sine_in(t, math.cos)

    @staticmethod
    def circle(t):
        u = _clamp_unit(t)
        return _circle_in(u, math.sqrt)

    @staticmethod
    def exp(t):
        return _pow(2, 10 * (t - 1))

    @staticmethod
    def elastic(bounciness=1):
        p = bounciness * math.pi
        return lambda t: 1 - _pow(math.cos((t * math.pi) / 2), 3) * math.cos(t * p)

    @staticmethod
    def back(s=1.70158):
        return lambda t: t * t * ((s + 1) * t - s)

    @staticmethod
    def spring(allow_tail=False, duration_rest_threshold=None, **config):
        """`Easing.spring({allowTail, durationRestThreshold, ...config})` (30 fps virtual clock, as in Remotion)."""
        FPS = 30

        def easing(t):
            if t <= 0:
                return 0
            if not allow_tail and t >= 1:
                return 1
            if allow_tail:
                return spring(t * measure_spring(FPS, config, 0.005 if duration_rest_threshold is None
                                                 else duration_rest_threshold), FPS, config)
            return spring(t * FPS, FPS, config, duration_in_frames=FPS,
                          duration_rest_threshold=duration_rest_threshold)
        return _mark_extend(easing, allow_tail)

    @staticmethod
    def bounce(t):
        u = _clamp_unit(t)
        if u < 1 / 2.75:
            return 7.5625 * u * u
        if u < 2 / 2.75:
            t2 = u - 1.5 / 2.75
            return 7.5625 * t2 * t2 + 0.75
        if u < 2.5 / 2.75:
            t2 = u - 2.25 / 2.75
            return 7.5625 * t2 * t2 + 0.9375
        t2 = u - 2.625 / 2.75
        return 7.5625 * t2 * t2 + 0.984375

    @staticmethod
    def bezier(x1, y1, x2, y2):
        return _bezier(x1, y1, x2, y2)

    @staticmethod
    def in_(easing):
        return easing

    @staticmethod
    def out(easing):
        return lambda t: 1 - easing(1 - t)

    @staticmethod
    def in_out(easing):
        def fn(t):
            if t < 0.5:
                return easing(t * 2) / 2
            return 1 - easing((1 - t) * 2) / 2
        return fn


# Remotion `Easing.bezier(...)` / `ease` / `linear` ARE cubic beziers: no per-frame table needed, use `curve=` of
# anim.ease / anim.key_* instead. The CSS-timing-function tuples (valid for `curve=`):
BEZIER_CURVES = {'linear': (0, 0, 1, 1), 'ease': (0.42, 0, 1, 1)}


# ------------------------------------------------------------------ interpolate.js (numbers)
def _to_signed_area(v):
    return math.copysign(1, v) * v * v if v != 0 else 0


def _from_signed_area(a):
    return 0 if a == 0 else math.copysign(1, a) * math.sqrt(abs(a))


def _wrap(x, lo, hi):
    r = hi - lo
    return math.fmod(math.fmod(x - lo, r) + r, r) + lo


def _interpolate_function(inp, in_rng, out_rng, easing, left, right, output):
    result = inp
    in_min, in_max = in_rng
    out_min, out_max = out_rng
    if result < in_min:
        if left == 'identity':
            return result
        if left == 'clamp':
            result = in_min
        elif left == 'wrap':
            result = _wrap(result, in_min, in_max)
    if result > in_max:
        if right == 'identity':
            return result
        if right == 'clamp':
            result = in_max
        elif right == 'wrap':
            result = _wrap(result, in_min, in_max)
    if out_min == out_max:
        return out_min
    result = (result - in_min) / (in_max - in_min)
    result = easing(result)
    if output == 'perceptual-scale':
        a0, a1 = _to_signed_area(out_min), _to_signed_area(out_max)
        result = _from_signed_area(result * (a1 - a0) + a0)
    else:
        result = result * (out_max - out_min) + out_min
    return result


def _find_range(inp, in_rng):
    i = 1
    while i < len(in_rng) - 1:
        if in_rng[i] >= inp:
            break
        i += 1
    return i - 1


def _segment_easing(easing, idx):
    if easing is None:
        return lambda n: n
    if callable(easing):
        return easing
    return easing[idx]


def _extends_right(easing):
    return getattr(easing, 'remotionShouldExtendRight', False) is True


def _interpolate_segment(inp, in_rng, out_rng, easing, left, right, output):
    r = 'extend' if (inp > in_rng[1] and right == 'clamp' and _extends_right(easing)) else right
    return _interpolate_function(inp, in_rng, out_rng, easing, left, r, output)


def interpolate(frame, input_range, output_range, easing=None, extrapolate_left='extend', extrapolate_right='extend',
                posterize=None, output='linear'):
    """Remotion `interpolate(input, inputRange, outputRange, {easing, extrapolateLeft, extrapolateRight, posterize, output})`
    for number outputs. `easing`: one callable, or a list with one callable per segment. extrapolate_*: 'extend'
    (default), 'clamp', 'identity', 'wrap'. `output='perceptual-scale'` is the signed-area mapping of 4.0.547."""
    n = len(input_range)
    if n != len(output_range):
        raise ValueError(f'inputRange ({n}) and outputRange ({len(output_range)}) must have the same length')
    if n < 1:
        raise ValueError('inputRange must have at least 1 element')
    for v in input_range:
        if not math.isfinite(v):
            raise ValueError('inputRange must contain only finite numbers')
    for i in range(1, n):
        if not input_range[i] > input_range[i - 1]:
            raise ValueError(f'inputRange must be strictly monotonically increasing but got {list(input_range)}')
    if easing is not None and not callable(easing):
        if len(easing) != n - 1:
            raise ValueError(f'easing list must have one entry per segment ({n - 1}), got {len(easing)}')
    if posterize is not None and not (math.isfinite(posterize) and posterize > 0):
        raise ValueError('posterize must be a positive finite number')
    if n == 1:
        return output_range[0]
    x = frame if posterize is None else math.floor(frame / posterize) * posterize
    lo, hi = input_range[0], input_range[-1]
    if (x < lo and extrapolate_left == 'wrap') or (x > hi and extrapolate_right == 'wrap'):
        x = _wrap(x, lo, hi)
    rng = _find_range(x, input_range)
    seg_easing = _segment_easing(easing, rng)
    result = _interpolate_segment(x, (input_range[rng], input_range[rng + 1]),
                                  (output_range[rng], output_range[rng + 1]), seg_easing,
                                  extrapolate_left, extrapolate_right, output)
    for si in range(rng):
        prev = _segment_easing(easing, si)
        if not _extends_right(prev):
            continue
        end = input_range[si + 1]
        if x <= end:
            continue
        cont = _interpolate_segment(x, (input_range[si], end), (output_range[si], output_range[si + 1]), prev,
                                    extrapolate_left, 'extend', output)
        result += cont - output_range[si + 1]
    return result


# ------------------------------------------------------------------ interpolate-colors.js
_NUM = r'[-+]?\d*\.?\d+'
_PCT = _NUM + '%'


def _call(*args):
    return r'\(\s*(' + r')\s*,\s*('.join(args) + r')\s*\)'


_MODERN = r'(?:none|[-+]?\d*\.?\d+(?:%|deg|rad|grad|turn)?)'


def _modern(name):
    return re.compile(name + r'\(\s*(' + _MODERN + r')\s+(' + _MODERN + r')\s+(' + _MODERN + r')(?:\s*\/\s*(' + _MODERN
                      + r'))?\s*\)')


_RE = {
    'rgb': re.compile('rgb' + _call(_NUM, _NUM, _NUM)),
    'rgba': re.compile('rgba' + _call(_NUM, _NUM, _NUM, _NUM)),
    'hsl': re.compile('hsl' + _call(_NUM, _PCT, _PCT)),
    'hsla': re.compile('hsla' + _call(_NUM, _PCT, _PCT, _NUM)),
    'hex3': re.compile(r'^#([0-9a-fA-F])([0-9a-fA-F])([0-9a-fA-F])$'),
    'hex4': re.compile(r'^#([0-9a-fA-F])([0-9a-fA-F])([0-9a-fA-F])([0-9a-fA-F])$'),
    'hex6': re.compile(r'^#([0-9a-fA-F]{6})$'),
    'hex8': re.compile(r'^#([0-9a-fA-F]{8})$'),
    'oklch': _modern('oklch'), 'oklab': _modern('oklab'), 'lab': _modern('lab'), 'lch': _modern('lch'),
    'hwb': _modern('hwb'),
}


def _pf(s):
    """JS Number.parseFloat (leading number, rest ignored)."""
    m = re.match(r'\s*[-+]?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?', s)
    return float(m.group(0)) if m else math.nan


def _hue2rgb(p, q, t):
    if t < 0:
        t += 1
    if t > 1:
        t -= 1
    if t < 1 / 6:
        return p + (q - p) * 6 * t
    if t < 1 / 2:
        return q
    if t < 2 / 3:
        return p + (q - p) * (2 / 3 - t) * 6
    return p


def _hsl_to_rgb(h, s, l):
    q = l * (1 + s) if l < 0.5 else l + s - l * s
    p = 2 * l - q
    return (_round(_hue2rgb(p, q, h + 1 / 3) * 255), _round(_hue2rgb(p, q, h) * 255),
            _round(_hue2rgb(p, q, h - 1 / 3) * 255))


def _parse255(s):
    v = _round(_pf(s))
    return 0 if v < 0 else 255 if v > 255 else v


def _parse360(s):
    v = _pf(s)
    return (math.fmod(math.fmod(v, 360) + 360, 360)) / 360


def _parse1(s):
    v = _pf(s)
    if v < 0:
        return 0
    if v > 1:
        return 255
    return _round(v * 255)


def _parse_pct(s):
    v = _pf(s)
    return 0 if v < 0 else 1 if v > 100 else v / 100


def _modern_component(s, scale):
    if s == 'none':
        return 0
    if s.endswith('%'):
        return (_pf(s) / 100) * scale
    return _pf(s)


def _hue_angle(s):
    if s == 'none':
        return 0
    d = _pf(s)
    if s.endswith('grad'):
        d *= 0.9
    elif s.endswith('rad'):
        d = (d * 180) / math.pi
    elif s.endswith('turn'):
        d *= 360
    nrm = math.fmod(d, 360)
    return math.fmod(nrm + 360, 360) if nrm < 0 else nrm


def _modern_alpha(s):
    if s is None or s == 'none':
        return 1
    v = _pf(s) / 100 if s.endswith('%') else _pf(s)
    return max(0, min(1, v))


def _lin2srgb(c):
    if c <= 0.0031308:
        return 12.92 * c
    return 1.055 * _pow(c, 1 / 2.4) - 0.055


def _float_rgba(r, g, b, a):
    cl = lambda v: max(0, min(1, v))
    return (_round(cl(r) * 255), _round(cl(g) * 255), _round(cl(b) * 255), _round(cl(a) * 255))


def _oklab(L, a, b):
    l_ = L + 0.3963377774 * a + 0.2158037573 * b
    m_ = L - 0.1055613458 * a - 0.0638541728 * b
    s_ = L - 0.0894841775 * a - 1.291485548 * b
    l, m, s = l_ ** 3, m_ ** 3, s_ ** 3
    return (_lin2srgb(4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s),
            _lin2srgb(-1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s),
            _lin2srgb(-0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s))


def _lab(L, a, b):
    eps, kap = 216 / 24389, 24389 / 27
    fy = (L + 16) / 116
    fx = a / 500 + fy
    fz = fy - b / 200
    fx3, fz3 = fx ** 3, fz ** 3
    xr = fx3 if fx3 > eps else (116 * fx - 16) / kap
    yr = ((L + 16) / 116) ** 3 if L > kap * eps else L / kap
    zr = fz3 if fz3 > eps else (116 * fz - 16) / kap
    X, Y, Z = xr * 0.95047, yr * 1.0, zr * 1.08883
    return (_lin2srgb(3.2404542 * X - 1.5371385 * Y - 0.4985314 * Z),
            _lin2srgb(-0.969266 * X + 1.8760108 * Y + 0.041556 * Z),
            _lin2srgb(0.0556434 * X - 0.2040259 * Y + 1.0572252 * Z))


def _hwb(h, w, bk):
    if w + bk >= 1:
        g = w / (w + bk)
        return (g, g, g)
    f = 1 - w - bk
    return (_hue2rgb(0, 1, h + 1 / 3) * f + w, _hue2rgb(0, 1, h) * f + w, _hue2rgb(0, 1, h - 1 / 3) * f + w)


def parse_color(color):
    """Remotion's `normalizeColor`: a CSS colour string -> (r, g, b, a) with r, g, b ints 0..255 and a int 0..255.
    Supports hex (#rgb #rgba #rrggbb #rrggbbaa), rgb(), rgba(), hsl(), hsla(), the 148 names + transparent,
    oklch / oklab / lab / lch / hwb. Also takes a 0..1 (r, g, b[, a]) tuple (rounded to 8 bit)."""
    if isinstance(color, (tuple, list)):
        c = [float(v) for v in color] + [1.0] * (4 - len(color))
        return tuple(_round(max(0, min(1, v)) * 255) for v in c[:4])
    m = _RE['hex6'].search(color)
    if m:
        v = int(m.group(1), 16)
        return (v >> 16 & 255, v >> 8 & 255, v & 255, 255)
    if color == 'transparent':
        return (0, 0, 0, 0)
    m = _RE['rgb'].search(color)
    if m:
        return (_parse255(m[1]), _parse255(m[2]), _parse255(m[3]), 255)
    m = _RE['rgba'].search(color)
    if m:
        return (_parse255(m[1]), _parse255(m[2]), _parse255(m[3]), _parse1(m[4]))
    m = _RE['hex3'].search(color)
    if m:
        return tuple(int(m.group(i) * 2, 16) for i in (1, 2, 3)) + (255,)
    m = _RE['hex8'].search(color)
    if m:
        v = int(m.group(1), 16)
        return (v >> 24 & 255, v >> 16 & 255, v >> 8 & 255, v & 255)
    m = _RE['hex4'].search(color)
    if m:
        return tuple(int(m.group(i) * 2, 16) for i in (1, 2, 3, 4))
    m = _RE['hsl'].search(color)
    if m:
        return _hsl_to_rgb(_parse360(m[1]), _parse_pct(m[2]), _parse_pct(m[3])) + (255,)
    m = _RE['hsla'].search(color)
    if m:
        return _hsl_to_rgb(_parse360(m[1]), _parse_pct(m[2]), _parse_pct(m[3])) + (_parse1(m[4]),)
    m = _RE['oklch'].search(color)
    if m:
        L, C, H = _modern_component(m[1], 1), _modern_component(m[2], 0.4), _hue_angle(m[3])
        hr = (H * math.pi) / 180
        return _float_rgba(*_oklab(L, C * math.cos(hr), C * math.sin(hr)), _modern_alpha(m[4]))
    m = _RE['oklab'].search(color)
    if m:
        return _float_rgba(*_oklab(_modern_component(m[1], 1), _modern_component(m[2], 0.4),
                                   _modern_component(m[3], 0.4)), _modern_alpha(m[4]))
    m = _RE['lab'].search(color)
    if m:
        return _float_rgba(*_lab(_modern_component(m[1], 100), _modern_component(m[2], 125),
                                 _modern_component(m[3], 125)), _modern_alpha(m[4]))
    m = _RE['lch'].search(color)
    if m:
        L, C, H = _modern_component(m[1], 100), _modern_component(m[2], 150), _hue_angle(m[3])
        hr = (H * math.pi) / 180
        return _float_rgba(*_lab(L, C * math.cos(hr), C * math.sin(hr)), _modern_alpha(m[4]))
    m = _RE['hwb'].search(color)
    if m:
        return _float_rgba(*_hwb(_hue_angle(m[1]) / 360, _modern_component(m[2], 1), _modern_component(m[3], 1)),
                           _modern_alpha(m[4]))
    if re.fullmatch(r'[a-z]+', color):
        from . import core                  # the 148 names live there (RGB only; Remotion's table has alpha ff)
        if color in core.NAMED_COLORS:
            v = core.NAMED_COLORS[color]
            return (v >> 16 & 255, v >> 8 & 255, v & 255, 255)
    raise ValueError(f'invalid color string {color} provided')


def _to_fixed3(x):
    return float(Decimal(x).quantize(Decimal('0.001'), rounding=ROUND_HALF_UP))      # JS Number.toFixed(3)


def interpolate_colors(frame, input_range, colors, easing=None, posterize=None):
    """Remotion `interpolateColors(input, inputRange, outputRange, {easing, posterize})`: per channel in **sRGB 8-bit RGBA**
    (not a perceptual space), always clamped at both ends. Returns `(r, g, b, a)`: r, g, b ints 0..255, a a float
    0..1 rounded to 3 decimals, exactly the numbers in Remotion's `rgba(r, g, b, a)` string (`rgba_string`)."""
    if len(input_range) != len(colors):
        raise TypeError('inputRange and outputRange must have the same length')
    parsed = [parse_color(c) for c in colors]
    out = []
    for ch in range(4):
        vals = [(p[3] / 255 if ch == 3 else p[ch]) for p in parsed]
        v = interpolate(frame, input_range, vals, easing=easing, extrapolate_left='clamp', extrapolate_right='clamp',
                        posterize=posterize)
        out.append(_to_fixed3(v) if ch == 3 else _round(v))
    return tuple(out)


def rgba_string(rgba):
    r, g, b, a = rgba
    a = int(a) if float(a).is_integer() else a
    return f'rgba({r}, {g}, {b}, {a})'


# ------------------------------------------------------------------ Writers (need Blender: core imported lazily)
def _scene_fps(fps):
    if fps is not None:
        return fps
    import bpy
    return bpy.context.scene.render.fps / bpy.context.scene.render.fps_base


def _vec(fn_per_component, a, b):
    """Apply a scalar function to numbers or to equal-length tuples component by component."""
    if isinstance(a, (tuple, list)):
        return tuple(fn_per_component(x, y) for x, y in zip(a, b))
    return fn_per_component(a, b)


def key(target, prop, frames, fn, origin=0):
    """Bake `fn(local_frame)` as one CONSTANT key per Blender frame in `frames` (an iterable of ints); local_frame is
    `frame - origin` (Remotion's `useCurrentFrame()`; origin 0 = the scene starts at Remotion frame 0, add the
    `<Sequence from>` here). `fn` returns a number, or a tuple for vector props (`'position'`, `'location'`, colours).
    `target` / `prop`: whatever `core.key_table` accepts (a node socket, `'opacity'`, `'position'`, 'blur', a mask /
    ring input name, any RNA property). Returns `target`."""
    from . import core
    table = {int(f): fn(f - origin) for f in frames}
    return core.key_table(target, prop, table, interpolation='CONSTANT')


def key_interpolate(target, prop, frame_range, input_range, output_range, easing=None, extrapolate_left='extend',
                    extrapolate_right='extend', posterize=None, output='linear', origin=0):
    """`interpolate(...)` baked on every integer Blender frame of `frame_range = (first, last)` (inclusive). Outputs may be
    numbers or equal-length tuples (`(x, y)` for `'position'`). Before `first` / after `last` the first / last key is held,
    so extend the range if the animation must run on ('extend' only acts inside the range). For plain
    `Easing.bezier / ease / linear` use `anim.ease(..., curve=...)` instead: it is exact and keeps 2 keys."""
    first, last = frame_range
    out0 = output_range[0]

    def fn(lf):
        if isinstance(out0, (tuple, list)):
            return tuple(interpolate(lf, input_range, [o[i] for o in output_range], easing, extrapolate_left,
                                     extrapolate_right, posterize, output) for i in range(len(out0)))
        return interpolate(lf, input_range, output_range, easing, extrapolate_left, extrapolate_right, posterize,
                           output)
    return key(target, prop, range(int(first), int(last) + 1), fn, origin)


def key_spring(target, prop, frame_range=None, config=None, from_=0, to=1, fps=None, duration_in_frames=None,
               duration_rest_threshold=None, delay=0, reverse=False, origin=0):
    """`spring(...)` baked on every integer frame of `frame_range` (default: `origin` .. the frame the spring settles,
    `measure_spring`, or `duration_in_frames`, plus `delay`). `fps` defaults to the scene's. `from_` / `to` may be tuples."""
    fps = _scene_fps(fps)
    if frame_range is None:
        span = duration_in_frames if duration_in_frames is not None else measure_spring(
            fps, config, 0.005 if duration_rest_threshold is None else duration_rest_threshold)
        frame_range = (origin, origin + int(math.ceil(span)) + int(math.ceil(delay)))

    def fn(lf):
        def one(a, b):
            return spring(lf, fps, config, a, b, duration_in_frames, duration_rest_threshold, delay, reverse)
        return _vec(one, from_, to)
    return key(target, prop, range(int(frame_range[0]), int(frame_range[1]) + 1), fn, origin)


def key_color(target, prop, frame_range, input_range, colors, easing=None, posterize=None, origin=0):
    """`interpolate_colors(...)` baked per frame onto a colour socket / colour property: writes
    `(r/255, g/255, b/255, a)` (sRGB code values, what the toolkit's colours are). A 3-channel property gets no alpha.
    Use a node socket (e.g. `layer.stroke.inputs['Color']`) or an RNA colour property."""
    first, last = frame_range
    n = 4
    if hasattr(prop, 'default_value'):
        try:
            n = len(prop.default_value)
        except TypeError:
            n = 4

    def fn(lf):
        r, g, b, a = interpolate_colors(lf, input_range, colors, easing, posterize)
        v = (r / 255, g / 255, b / 255, a)
        return v[:n]
    return key(target, prop, range(int(first), int(last) + 1), fn, origin)
