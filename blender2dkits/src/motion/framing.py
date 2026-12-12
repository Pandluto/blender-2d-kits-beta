"""Composition-led pan and zoom for a flat artwork plane. All units are pixels."""
import math
from operator import index

__all__ = ['focus_keys', 'simplify_box_keys']


def _box(rect):
    x, y, w, h = map(float, rect)
    if not all(map(math.isfinite, (x, y, w, h))) or min(w, h) <= 0:
        raise ValueError('rect and slot must be finite (x, y, width, height) with positive size')
    return x, y, w, h


def _pose(canvas, cue):
    w, h = canvas
    x, y, rw, rh = _box(cue['rect'])
    sx, sy, sw, sh = _box(cue.get('slot', (0, 0, w, h)))
    if (sx < -math.ulp(w) or sy < -math.ulp(h)
            or sx + sw - w > math.ulp(w) or sy + sh - h > math.ulp(h)):
        raise ValueError('slot must fit inside canvas')
    zoom = min(sw / rw, sh / rh)
    # For parallax factor 1: screen = canvas_center + zoom*(art - canvas_center) - pan.
    return ((x + rw/2 - w/2) * zoom + (w - sw)/2 - sx,
            (y + rh/2 - h/2) * zoom + (h - sh)/2 - sy, zoom)


def _flight(width, a, b, frames, pullback):
    # Upper half-space: horizontal coordinates are the view centre in artwork pixels,
    # scaled by 2*pullback; height is the visible artwork width. Compute the geodesic
    # distance, then interpolate the homogeneous coordinates (pan_x, pan_y, zoom).
    z0, z1 = a[2], b[2]
    dx = a[0]/z0 - b[0]/z1
    dy = a[1]/z0 - b[1]/z1
    w0, w1 = width/z0, width/z1
    d = 2 * math.asinh(math.hypot(2*pullback*dx, 2*pullback*dy, w1-w0)
                       / (2 * math.sqrt(w0) * math.sqrt(w1)))

    def weight(t):
        # sinh(t*d)/sinh(d), including short moves and large scale ratios.
        if d == 0:
            return t
        return math.exp((t-1)*d) * math.expm1(-2*t*d) / math.expm1(-2*d)

    poses = [a]
    for i in range(1, frames):
        t = i / frames
        u = t**3 * (10 + t*(-15 + 6*t))
        left, right = weight(1-u), weight(u)
        poses.append(tuple(left*p + right*q for p, q in zip(a, b)))
    return [*poses, b]


def _split_samples(last, tolerance, error_at):
    """Retain endpoints and split intervals that exceed their error budget."""
    kept = {0, last}
    pending = [(0, last)]
    while pending:
        lo, hi = pending.pop()
        worst = tolerance
        split = None
        for i in range(lo+1, hi):
            error = error_at(lo, hi, i)
            if error > worst:
                split, worst = i, error
        if split is not None:
            # Bound the depth on long, noisy tracks with maxima adjacent to an endpoint.
            if hi-lo >= 32 and min(split-lo, hi-split) * 8 < hi-lo:
                split = (lo+hi)//2
            kept.add(split)
            pending.extend(((lo, split), (split, hi)))
    return sorted(kept)


def _thin(canvas, poses, tolerance):
    def projection_error(lo, hi, i):
        t = (i-lo) / (hi-lo)
        px, py, zoom = ((1-t)*p + t*q for p, q in zip(poses[lo], poses[hi]))
        ax, ay, az = poses[i]
        ratio = zoom/az
        ex = abs(ratio*ax - px) + abs(ratio-1)*canvas[0]/2
        ey = abs(ratio*ay - py) + abs(ratio-1)*canvas[1]/2
        return math.hypot(ex, ey)

    return _split_samples(len(poses)-1, tolerance, projection_error)


def simplify_box_keys(samples, *, tolerance_px=0.5):
    """Thin (frame, x, y, width, height) samples for one visible artwork interval.

    Returned keys use linear interpolation in frame time. The maximum Euclidean
    displacement of any rectangle corner from the sampled path is bounded in pixels.
    Pass separate intervals for cuts or periods where the artwork is hidden.
    """
    if not math.isfinite(tolerance_px) or tolerance_px < 0:
        raise ValueError('tolerance_px must be finite and nonnegative')
    keys = []
    for frame, x, y, w, h in samples:
        frame = index(frame)
        if keys and frame <= keys[-1][0]:
            raise ValueError('sample frames must strictly increase')
        keys.append((frame, *_box((x, y, w, h))))
    if not keys:
        return []

    def corner_error(lo, hi, i):
        a, b = keys[lo], keys[hi]
        f, x, y, w, h = keys[i]
        t = (f-a[0]) / (b[0]-a[0])
        dx, dy, dw, dh = (p + t*(q-p) - actual
                          for p, q, actual in zip(a[1:], b[1:], (x, y, w, h)))
        return math.hypot(max(abs(dx), abs(dx+dw)), max(abs(dy), abs(dy+dh)))

    return [keys[i] for i in _split_samples(len(keys)-1, tolerance_px, corner_error)]


def focus_keys(canvas, cues, *, pullback=1.0, tolerance_px=0.5):
    """Fit artwork rectangles into screen slots at cue frames and return linear anim.parallax keys.

    canvas=(width,height). Each cue is {'frame': int, 'rect': (x,y,w,h), 'slot': (x,y,w,h)};
    slot defaults to the full canvas. Repeat a composition at a later frame for a reading hold.
    pullback sets how wide the view opens during lateral travel. tolerance_px bounds projection
    error on the visible factor-1 plane at integer frames; zero emits every moving frame.
    Use anim.parallax's default centre. The first and last poses hold outside the cue range.
    """
    w, h = map(float, canvas)
    if not all(map(math.isfinite, (w, h, pullback, tolerance_px))) or min(w, h) <= 0:
        raise ValueError('canvas size must be positive and parameters finite')
    if pullback < 0 or tolerance_px < 0:
        raise ValueError('pullback and tolerance_px must be nonnegative')
    keys = []
    for cue in cues:
        frame = index(cue['frame'])
        pose = _pose((w, h), cue)
        if keys:
            start, *previous = keys[-1]
            if frame <= start:
                raise ValueError('cue frames must strictly increase')
            if tuple(previous) != pose:
                poses = _flight(w, previous, pose, frame-start, pullback)
                keep = _thin((w, h), poses, tolerance_px) if tolerance_px else range(len(poses))
                keys.extend((start+i, *poses[i]) for i in keep if 0 < i < frame-start)
        keys.append((frame, *pose))
    if not keys:
        raise ValueError('at least one cue required')
    return keys
