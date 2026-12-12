# SPDX-License-Identifier: GPL-3.0-or-later
"""Array-only preview for a pure Python effect builder. No Blender process or registry."""
from dataclasses import dataclass
from math import isfinite
from numbers import Integral, Real

import numpy as np


@dataclass(frozen=True, slots=True)
class Context:
    frame: int
    frame_start: int
    fps: float
    width: int
    height: int

    @property
    def seconds(self):
        """Elapsed seconds relative to the explicitly supplied start frame."""
        return (self.frame - self.frame_start) / self.fps


def _rgba(value):
    a = np.asarray(value)
    if a.ndim != 3 or min(a.shape[:2]) < 1 or a.shape[2] != 4:
        raise ValueError('expected nonempty H x W x 4 straight RGBA')
    if a.dtype == np.uint8:
        return a.astype(np.float32) / 255
    if a.dtype.kind != 'f':
        raise ValueError('expected floating point or uint8 input')
    a = a.astype(np.float32, copy=True)
    if not np.isfinite(a).all():
        raise ValueError('nonfinite RGBA')
    return a


def evaluate(fn, rgba, params, *, frame, frame_start, fps, precision):
    """Call fn(rgba, params, context) on a private copy, returning float32 or clipped rgba8."""
    if any(isinstance(v, bool) or not isinstance(v, Integral) for v in (frame, frame_start)):
        raise ValueError('frames must be integers')
    if not isinstance(fps, Real) or isinstance(fps, bool) or not isfinite(fps) or fps <= 0:
        raise ValueError('fps must be positive and finite')
    if precision not in ('float32', 'rgba8'):
        raise ValueError('precision must be float32 or rgba8')
    pixels = _rgba(rgba)
    h, w = pixels.shape[:2]
    ctx = Context(int(frame), int(frame_start), float(fps), w, h)
    result = _rgba(fn(pixels, dict(params), ctx))
    if result.shape != pixels.shape:
        raise ValueError('effect changed the frame dimensions')
    if precision == 'rgba8':
        return np.rint(np.clip(result, 0, 1) * 255).astype(np.uint8)
    return result
