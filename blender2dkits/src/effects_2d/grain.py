"""blender2dkits.grain: SVG feTurbulence as a numpy field and as a layer (see docs/reference/effects_2d/grain.md).

`turbulence()` is a numpy port of the reference C code of the SVG 1.1 / Filter Effects feTurbulence section (pure numpy, no
Blender needed). `grain_layer()` bakes it to a PNG and shows it as an ordinary core image layer.
"""
import hashlib
import json
import math
from pathlib import Path

import numpy as np

from .primitives import srgb_encode as _srgb_encode

CACHE_VERSION = 1
PREFIX = 'k2d_grain_'

_RAND_M, _RAND_A, _RAND_Q, _RAND_R = 2147483647, 16807, 127773, 2836
_BSIZE, _BM, _PERLIN_N = 0x100, 0xff, 0x1000


# ---------------------------------------------------------------- reference lattice setup (exact integer LCG)

def _setup_seed(seed):
    seed = int(seed)
    if seed <= 0:
        seed = -int(math.fmod(seed, _RAND_M - 1)) + 1          # C `%` truncates towards zero
    if seed > _RAND_M - 1:
        seed = _RAND_M - 1
    return seed


def _random(seed):
    result = _RAND_A * (seed % _RAND_Q) - _RAND_R * (seed // _RAND_Q)
    if result <= 0:
        result += _RAND_M
    return result


_TABLES = {}


def _tables(seed):
    """-> (lattice selector int64 [514], gradient float64 [4, 514, 2]) exactly as the reference `init(lSeed)` builds them."""
    seed = _setup_seed(seed)
    if seed in _TABLES:
        return _TABLES[seed]
    key = seed
    sel = [0] * (_BSIZE + _BSIZE + 2)
    grad = [[[0.0, 0.0] for _ in range(_BSIZE + _BSIZE + 2)] for _ in range(4)]
    for k in range(4):
        for i in range(_BSIZE):
            sel[i] = i
            for j in range(2):
                seed = _random(seed)
                grad[k][i][j] = float((seed % (_BSIZE + _BSIZE)) - _BSIZE) / _BSIZE
            s = math.sqrt(grad[k][i][0] ** 2 + grad[k][i][1] ** 2)
            if s:                      # C divides by zero (NaN); a zero vector is kept as zero here (1 in 262144 per entry)
                grad[k][i][0] /= s
                grad[k][i][1] /= s
    i = _BSIZE
    while True:
        i -= 1
        if not i:
            break
        k = sel[i]
        seed = _random(seed)
        j = seed % _BSIZE
        sel[i] = sel[j]
        sel[j] = k
    for i in range(_BSIZE + 2):
        sel[_BSIZE + i] = sel[i]
        for k in range(4):
            grad[k][_BSIZE + i] = list(grad[k][i])
    _TABLES[key] = (np.array(sel, np.int64), np.array(grad, np.float64))
    return _TABLES[key]


# ---------------------------------------------------------------- noise2, vectorised over a grid

def _noise2(sel, grad, ch, vx, vy, stitch):
    """Reference noise2 for channel `ch` on the grid vx[None, :] x vy[:, None] (separable: x lattice per column, y per row).
    stitch = None or (nWidth, nHeight, nWrapX, nWrapY)."""
    t = vx + _PERLIN_N
    ti = t.astype(np.int64)                         # C (int) truncation
    bx0 = ti & _BM
    bx1 = (bx0 + 1) & _BM
    rx0 = t - ti
    rx1 = rx0 - 1.0
    t = vy + _PERLIN_N
    ti = t.astype(np.int64)
    by0 = ti & _BM
    by1 = (by0 + 1) & _BM
    ry0 = t - ti
    ry1 = ry0 - 1.0
    if stitch is not None:
        nw, nh, wx, wy = stitch
        bx0 = np.where(bx0 >= wx, bx0 - nw, bx0)
        bx1 = np.where(bx1 >= wx, bx1 - nw, bx1)
        by0 = np.where(by0 >= wy, by0 - nh, by0)
        by1 = np.where(by1 >= wy, by1 - nh, by1)
        bx0 &= _BM
        bx1 &= _BM
        by0 &= _BM
        by1 &= _BM
    i = sel[bx0][None, :]
    j = sel[bx1][None, :]
    b00 = sel[i + by0[:, None]]
    b10 = sel[j + by0[:, None]]
    b01 = sel[i + by1[:, None]]
    b11 = sel[j + by1[:, None]]
    g = grad[ch]
    rx0 = rx0[None, :]
    rx1 = rx1[None, :]
    ry0 = ry0[:, None]
    ry1 = ry1[:, None]
    sx = rx0 * rx0 * (3.0 - 2.0 * rx0)
    sy = ry0 * ry0 * (3.0 - 2.0 * ry0)
    u = rx0 * g[b00, 0] + ry0 * g[b00, 1]
    v = rx1 * g[b10, 0] + ry0 * g[b10, 1]
    a = u + sx * (v - u)
    u = rx0 * g[b01, 0] + ry1 * g[b01, 1]
    v = rx1 * g[b11, 0] + ry1 * g[b11, 1]
    b = u + sx * (v - u)
    return a + sy * (b - a)


def _field(ch, sel, grad, xs, ys, fx, fy, octaves, fractal, stitch_tiles, tile):
    """Reference `turbulence()` for one channel on the pixel grid (xs, ys = user-space sample coordinates)."""
    stitch = None
    tx, ty, tw, th = tile
    if stitch_tiles:
        if fx != 0.0:
            lo, hi = math.floor(tw * fx) / tw, math.ceil(tw * fx) / tw
            fx = lo if fx / lo < hi / fx else hi
        if fy != 0.0:
            lo, hi = math.floor(th * fy) / th, math.ceil(th * fy) / th
            fy = lo if fy / lo < hi / fy else hi
        nw = int(tw * fx + 0.5)
        nh = int(th * fy + 0.5)
        stitch = [nw, nh, int(tx * fx + _PERLIN_N + nw), int(ty * fy + _PERLIN_N + nh)]
    vx = xs * fx
    vy = ys * fy
    total = np.zeros((len(ys), len(xs)), np.float64)
    ratio = 1.0
    for _ in range(octaves):
        n = _noise2(sel, grad, ch, vx, vy, tuple(stitch) if stitch else None)
        total += (n if fractal else np.abs(n)) / ratio
        vx = vx * 2
        vy = vy * 2
        ratio *= 2
        if stitch:
            stitch = [stitch[0] * 2, stitch[1] * 2, 2 * stitch[2] - _PERLIN_N, 2 * stitch[3] - _PERLIN_N]
    return total


def _round_seed(seed):
    return int(math.floor(float(seed) + 0.5))        # Filter Effects: a non-integer seed is rounded to the nearest integer


def turbulence(width, height, base_frequency, num_octaves=1, seed=0, type='turbulence', stitch_tiles=False,
               color_interpolation='linearRGB', origin=(0.0, 0.0), tile=None, sample_offset=0.0, emulate_8bit=False):
    """SVG feTurbulence as a float RGBA array [height, width, 4] (straight, not premultiplied), values 0..1 as displayed
    (i.e. already converted to sRGB code values / 255; with color_interpolation='sRGB' the noise is used as is).

    base_frequency : float or (fx, fy), per user-space px, >= 0.   num_octaves : int >= 1 (0 gives transparent black).
    seed           : int (non-integers are rounded).               type : 'turbulence' | 'fractalNoise'.
    stitch_tiles   : stitchTiles='stitch'; the tile is `tile`.     color_interpolation : 'linearRGB' (SVG default) | 'sRGB'.
    origin         : user-space position of the array's top-left pixel (the filter region's x, y).
    tile           : (x, y, w, h) tile for stitching; default (origin, width, height) = the filter region.
    sample_offset  : added to the pixel index before sampling (0 = pixel corner, 0.5 = centre); the default 0 matches
                     librsvg, see docs/reference/effects_2d/grain.md.
    emulate_8bit   : reproduce librsvg's 8-bit premultiplied intermediate (noise rounded to 8 bit, premultiplied, converted
                     to sRGB from the unpremultiplied 8-bit value): the banding of dark linearRGB noise in a rendered SVG.
                     Default False = the exact floating-point result of the spec formulas.
    Pure numpy (no Blender); 1920 x 1080 with 4 octaves takes a few seconds."""
    if type not in ('turbulence', 'fractalNoise'):
        raise ValueError("type must be 'turbulence' or 'fractalNoise'")
    if color_interpolation not in ('linearRGB', 'sRGB'):
        raise ValueError("color_interpolation must be 'linearRGB' or 'sRGB'")
    fx, fy = (base_frequency, base_frequency) if np.isscalar(base_frequency) else base_frequency
    fx, fy = float(fx), float(fy)
    if fx < 0 or fy < 0:
        raise ValueError('base_frequency must not be negative')
    width, height, num_octaves = int(width), int(height), int(num_octaves)
    out = np.zeros((height, width, 4), np.float64)
    if num_octaves < 1:
        return out
    ox, oy = origin
    if tile is None:
        tile = (ox, oy, float(width), float(height))
    sel, grad = _tables(_round_seed(seed))
    xs = np.arange(width, dtype=np.float64) + sample_offset + ox
    ys = np.arange(height, dtype=np.float64) + sample_offset + oy
    fractal = type == 'fractalNoise'
    for ch in range(4):
        s = _field(ch, sel, grad, xs, ys, fx, fy, num_octaves, fractal, stitch_tiles, tile)
        out[..., ch] = (s * 255.0 + 255.0) / 2.0 / 255.0 if fractal else s     # colour value /255, then clamp
    np.clip(out, 0.0, 1.0, out)
    if emulate_8bit:
        return _emulate_8bit(out, color_interpolation == 'linearRGB')
    if color_interpolation == 'linearRGB':
        out[..., :3] = _srgb_encode(out[..., :3])
    return out


def _emulate_8bit(out, to_srgb):
    q = np.floor(out * 255.0 + 0.5)                                 # straight 8-bit RGBA, noise space (round half up)
    a = q[..., 3:]
    p = np.round(q[..., :3] * a / 255.0)                            # premultiplied 8-bit
    with np.errstate(all='ignore'):
        u = np.where(a > 0, np.round(np.minimum(p * 255.0 / a, 255.0)), 0.0)    # unpremultiplied 8-bit
    if to_srgb:
        u = np.round(_srgb_encode(u / 255.0) * 255.0)
    return np.concatenate([u, a], axis=-1) / 255.0


# ---------------------------------------------------------------- PNG bake and the layer

_cache_dir = None


def set_cache_dir(path):
    """Folder for the baked PNGs (default: `text.raster_dir() / 'grain'`, i.e. next to the .blend as `<name>_text/grain`
    once the file is saved, else a temp folder). Set it before building layers."""
    global _cache_dir
    _cache_dir = Path(path) if path else None


def cache_dir():
    if _cache_dir is not None:
        d = _cache_dir
    else:
        from . import text
        d = text.raster_dir() / 'grain'
    d.mkdir(parents=True, exist_ok=True)
    return d


def write_png(path, rgba8):
    """uint8 [h, w, 4] -> 8-bit RGBA PNG (straight alpha)."""
    import struct
    import zlib
    a = np.ascontiguousarray(rgba8, np.uint8)
    h, w, _ = a.shape
    raw = np.concatenate([np.zeros((h, 1), np.uint8), a.reshape(h, w * 4)], axis=1).tobytes()

    def chunk(tag, data):
        c = struct.pack('>I', len(data)) + tag + data
        return c + struct.pack('>I', zlib.crc32(tag + data) & 0xffffffff)
    Path(path).write_bytes(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 6, 0, 0, 0))
                           + chunk(b'IDAT', zlib.compress(raw, 1)) + chunk(b'IEND', b''))


def _tint_rgb(tint):
    """tint -> (r, g, b) floats 0..1 (anything `core.rgba` takes: '#rrggbb', CSS names, tuples) or None."""
    if tint is None:
        return None
    from . import core
    return tuple(float(v) for v in core.rgba(tint)[:3])


def field(width, height, base_frequency, num_octaves=1, seed=0, type='turbulence', stitch_tiles=False,
          color_interpolation='linearRGB', origin=(0.0, 0.0), tile=None, emulate_8bit=False, monochrome=False, alpha=None,
          tint=None):
    """`turbulence()` as the layer shows it: uint8 [h, w, 4] straight RGBA code values. monochrome: the R channel in all
    three colour channels; alpha: a constant replaces the noise alpha; tint: (r, g, b) / colour multiplied onto the colour
    channels after `monochrome` (None = untouched)."""
    f = turbulence(width, height, base_frequency, num_octaves, seed, type, stitch_tiles, color_interpolation, origin, tile,
                   emulate_8bit=emulate_8bit)
    if monochrome:
        f[..., 1] = f[..., 0]
        f[..., 2] = f[..., 0]
    t = _tint_rgb(tint)
    if t is not None:
        f[..., :3] *= np.asarray(t)
    if alpha is not None:
        f[..., 3] = float(alpha)
    return np.round(f * 255.0).astype(np.uint8)


def _norm_animate(animate, rng):
    """animate -> None or dict(every, start, seed_step)."""
    if animate is None or animate is False:
        return None
    a = dict(every=int(animate)) if isinstance(animate, (int, float)) else dict(animate)
    bad = set(a) - {'every', 'start', 'seed_step'}
    if bad:
        raise ValueError(f'animate: unknown keys {sorted(bad)} (use every, start, seed_step)')
    out = dict(every=int(a.get('every', 1)), start=int(a['start']) if a.get('start') is not None else int(rng[0]),
               seed_step=int(a.get('seed_step', 1)))
    if out['every'] < 1:
        raise ValueError('animate: every must be >= 1')
    return out


def block_seed(animate, seed, frame, frame_start=1):
    """Seed shown on scene `frame` for an `animate` spec: block k = (frame - start) // every, seed + k * seed_step.
    Frames before `start` show block 0."""
    a = _norm_animate(animate, (frame_start, frame_start))
    k = max(0, (int(frame) - a['start']) // a['every'])
    return _round_seed(seed) + k * a['seed_step']


def grain_layer(name, rect, base_frequency, num_octaves=1, seed=0, type='turbulence', stitch_tiles=False,
                color_interpolation='linearRGB', origin=(0.0, 0.0), tile=None, emulate_8bit=False, monochrome=False,
                alpha=None, animate=None, z=1, opacity=1.0, blend='normal', effects=None, collection=None, blur=None,
                soft=None, pixelate=None, scene=None, tint=None):
    """feTurbulence noise as a core layer: baked to PNG(s) in `cache_dir()` and shown on an image plane at
    `rect=(x, y, w, h)` (whole px; baked 1:1, noise user space = layer-local px starting at `origin`, see `turbulence`).

    Typical use, an overlay at low opacity:
        grain_layer('grain', (0, 0, 1920, 1080), 0.8, num_octaves=3, seed=4, type='fractalNoise',
                    monochrome=True, alpha=1.0, z=50, opacity=0.12, blend='overlay', animate=2)
    monochrome : the R channel in all three colour channels (grey grain).   alpha : constant alpha instead of the noise alpha.
    tint       : None, or a colour ('#8fb4ff', a CSS name, (r, g, b) 0..1) multiplied onto the baked colour channels (after
                 `monochrome`): a grey grain turns into a coloured one. Pick it from the picture; note that with 'overlay' a
                 grey around 0.5 is neutral, a tint that darkens it (every channel < 1) darkens the picture a little too.
    animate    : None (static), N (new seed every N frames) or dict(every=N, start=frame, seed_step=1): block
                 k = (frame - start) // every uses seed + k * seed_step; one PNG per block, shown through a Blender image
                 sequence whose frame offset is keyed per frame (constant keys). Covers the scene's frame range at call time.
    Other parameters as `core.image_layer` (z, opacity, blend, effects, collection, blur, soft, pixelate).
    Writes k2d_kind='grain' and k2d_source (JSON of these parameters) for `readback`."""
    import bpy
    from . import core
    x, y, w, h = rect
    if any(abs(v - round(v)) > 1e-9 for v in (w, h)) or w < 1 or h < 1:
        raise ValueError('grain_layer: rect width and height must be whole px >= 1')
    w, h = int(round(w)), int(round(h))
    sc = scene or bpy.context.scene
    rng = (sc.frame_start, sc.frame_end)
    anim = _norm_animate(animate, rng)
    bf = [float(base_frequency)] * 2 if np.isscalar(base_frequency) else [float(v) for v in base_frequency]
    base = dict(width=w, height=h, base_frequency=bf, num_octaves=int(num_octaves), type=type,
                stitch_tiles=bool(stitch_tiles), color_interpolation=color_interpolation,
                origin=[float(origin[0]), float(origin[1])], tile=None if tile is None else [float(v) for v in tile],
                emulate_8bit=bool(emulate_8bit), monochrome=bool(monochrome), alpha=alpha)
    tint_rgb = _tint_rgb(tint)
    if tint_rgb is not None:                         # only in the cache key / source when given: old files keep their names
        base['tint'] = list(tint_rgb)
    seed0 = _round_seed(seed)
    step = anim['seed_step'] if anim else 0
    key = hashlib.md5(json.dumps(dict(base, v=CACHE_VERSION, seed=seed0, step=step), sort_keys=True).encode()).hexdigest()[:12]
    d = cache_dir()

    def bake(sd, path):
        if not path.exists():
            write_png(path, field(w, h, tuple(bf), int(num_octaves), sd, type, stitch_tiles, color_interpolation, origin,
                                  tile, emulate_8bit, monochrome, alpha, tint_rgb))
    source = dict(base, seed=seed0, animate=anim, rect=[x, y, w, h])
    if anim is None:
        path = d / f'grain_{key}.png'
        bake(seed0, path)
        layer = core.image_layer(name, path, (x, y, w, h), z=z, opacity=opacity, blend=blend, effects=effects,
                                 collection=collection, blur=blur, soft=soft, pixelate=pixelate)
    else:
        n_blocks = max(0, (rng[1] - anim['start']) // anim['every']) + 1
        paths = []
        for k in range(n_blocks):
            pth = d / f'grain_{key}_{k + 1:05d}.png'
            bake(seed0 + k * anim['seed_step'], pth)
            paths.append(pth)
        m = core.LayerMaterial(name)
        img = bpy.data.images.load(str(paths[0].resolve()), check_existing=False)
        img.name = name
        img.source = 'SEQUENCE'
        img.colorspace_settings.name = 'Non-Color'
        img.alpha_mode = 'CHANNEL_PACKED'
        n = m.node('ShaderNodeTexImage', name)
        n.name = f'{name} Tex'
        n.image = img
        n.extension, n.interpolation = 'CLIP', 'Linear'
        m.tree.links.new(m.uv(), n.inputs[0])
        iu = n.image_user
        # the shown number is clamp(frame - frame_start + 1, 1, duration) + frame_offset (the rule sequence.py uses)
        iu.frame_start, iu.frame_duration, iu.use_auto_refresh, iu.use_cyclic = rng[0], rng[1] - rng[0] + 1, True, False
        m.color, m.alpha = n.outputs['Color'], n.outputs['Alpha']
        core._effects(m, effects)
        for f in range(rng[0], rng[1] + 1):
            num = max(0, (f - anim['start']) // anim['every']) + 1
            core.key(iu, 'frame_offset', num - (f - rng[0] + 1), f)
        layer = core._finish_layer(core._plane(name, x, y, w, h, z), m, z, opacity, blend, collection, blur, soft,
                                   pixelate, 'grain')
        source['files'] = [p.name for p in paths]
    layer.obj['k2d_kind'] = 'grain'
    layer.obj['k2d_source'] = json.dumps(source)
    return layer
