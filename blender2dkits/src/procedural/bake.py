"""blender2dkits.bake - the bake stage: algorithms written as numpy functions, run per frame, cached, shown in place.

    from blender2dkits import core, fx, bake

    @fx.register('posterize', 'bake', [fx.Param('levels', 4, '', (2, 64), 'levels per channel', type='int', keyable=False)],
                 'Posterize the colour channels.')
    def _posterize(frame_rgba, p, ctx):                  # frame_rgba: float32 (H, W, 4), STRAIGHT sRGB code values 0..1
        out = frame_rgba.copy()
        out[..., :3] = np.floor(out[..., :3] * (p['levels'] - 1) + 0.5) / (p['levels'] - 1)
        return out                                       # (H, W, 4) floats 0..1 (or uint8 0..255), same size

    L = core.image_layer("hero", path, rect, effects=[fx.saturate(1.2), fx.posterize(5), fx.blur(2)])
    core.render(scene, range(1, 31), "out")              # bakes what is needed, then renders
    bake.bake_layer("noise", noise_fn, {"amount": 0.3}, range(1, 31), (0, 0, 1920, 1080), blend="overlay")

Construction (details and numbers in docs/reference/procedural/bake.md)
--------------------------------------------------
A bake effect needs the picture the layer has at that point of its stack as a numpy array. `ensure(scene, frames)` gets it
by rendering: for every layer / group with a bake effect, for every frame, the scene is rendered ONCE with a special
compositor (`core._finalize(tap=...)`): only the layer's own view layer(s) are enabled and the output is that layer's
premultiplied pass after the effects BEFORE the bake effect (shader effects in its material, comp effects in the
compositor, earlier bake effects as their baked sequence), saved as a 32-bit float OpenEXR and read back. The straight
(un-premultiplied) full frame goes to the builder together with the parameters at that frame (keys evaluated) and a
`BakeContext`. The returned frame is written as an 8-bit RGBA PNG into a content-addressed store; the frames of one effect
are then linked as a numbered image sequence, and `core.finalize` puts that sequence into the compositor in place of the
layer's pass (premultiplied again), so the effects after the bake effect, then blur / matte / opacity / blend, continue
from it. `core.render` calls `ensure` for the frames it is asked to render (a frame list works; only those frames are
baked), `core.save` for the whole frame range.

Cache: a frame is rebuilt only when its key changes: hash(effect id, the builder's source text, `version`, the parameters at
that frame, the source pixels the effect received, the frame size, the frame number unless the effect says
``frame_dependent=False``). A cache hit skips the builder but not the one tap render per frame (the source pixels are
the key). Folder: `cache_dir()` = `set_cache_dir(...)` / ``$BLENDER2DKITS_BAKE_CACHE`` / ``<temp>/blender2dkits_bake``.
"""
from __future__ import annotations

import hashlib
import importlib
import inspect
import json
import os
import shutil
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

import bpy
import numpy as np

from . import core

CACHE_VERSION = 1
REC = 'k2d_bake_'            # object custom property k2d_bake_<effect index>: JSON record of the baked sequence

__all__ = ['BakeContext', 'ensure', 'register_prebake', 'bake_layer', 'run', 'cache_dir', 'set_cache_dir', 'clear_cache', 'last_stats',
           'baked_socket']

last_stats: dict = {}
"""Counters of the latest `ensure` / `bake_layer` call: effects, frames (taps), hits, built, tap_s, build_s, link_s."""


@dataclass
class BakeContext:
    """Passed to every builder. frame: scene frame being baked; width, height: size of the frame the builder gets and must
    return (the whole scene frame for an effect, the layer rect for `bake_layer`); layer: object name; effect: id (None for
    `bake_layer`); index: position in the layer's stack (None for `bake_layer`); frame_start, frame_end, fps: the scene's."""
    frame: int
    width: int
    height: int
    layer: str = ''
    effect: str = ''
    index: int = None
    frame_start: int = 1
    frame_end: int = 1
    fps: float = 30.0


# ---------------------------------------------------------------- cache

_cache_dir = None


def set_cache_dir(path):
    """Folder of the baked-frame cache (None = default). Set it before building layers."""
    global _cache_dir
    _cache_dir = Path(path) if path else None


def cache_dir():
    """``set_cache_dir`` or ``$BLENDER2DKITS_BAKE_CACHE`` or ``<system temp>/blender2dkits_bake`` (the same temp-folder scheme
    as the shape cache; independent of whether the .blend is saved, so a reopened file finds its frames again)."""
    d = _cache_dir or Path(os.environ.get('BLENDER2DKITS_BAKE_CACHE') or Path(tempfile.gettempdir()) / 'blender2dkits_bake')
    d.mkdir(parents=True, exist_ok=True)
    return d


def clear_cache():
    """Delete the whole cache folder (baked frames, sequences, array images)."""
    shutil.rmtree(cache_dir(), ignore_errors=True)


def _h(*chunks, size=16):
    m = hashlib.blake2b(digest_size=size)
    for c in chunks:
        if isinstance(c, np.ndarray):
            m.update(np.ascontiguousarray(c).data)          # no copy of a 33 MB frame
        else:
            m.update(c if isinstance(c, bytes) else str(c).encode())
    return m.hexdigest()


_CODE = {}


def _code_hash(fn):
    """Hash of the builder's source text (so editing the function invalidates its frames); falls back to the bytecode."""
    key = id(fn)
    if key not in _CODE:
        try:
            src = inspect.getsource(fn)
        except (OSError, TypeError):
            c = getattr(fn, '__code__', None)
            src = repr((c.co_code, c.co_consts, c.co_names)) if c is not None else repr(fn)
        # a builder made by forge.derive / forge.chain is one closure for every effect: its identity is the builders it
        # calls and the values it freezes, listed in `k2d_code_parts` (callables are hashed the same way, text is used as is)
        parts = [_code_hash(x) if callable(x) else str(x) for x in getattr(fn, 'k2d_code_parts', ())]
        _CODE[key] = (fn, _h(src, *parts, size=8))
    return _CODE[key][1]


def _key(kind, eid, version, code, params, frame, size, src_hash):
    payload = json.dumps({'v': CACHE_VERSION, 'kind': kind, 'id': eid, 'ver': version, 'code': code, 'p': params,
                          'f': frame, 'size': list(size), 'src': src_hash}, sort_keys=True, default=repr)
    return _h(payload)


def _store(key):
    return cache_dir() / 'store' / f'{key}.png'


def _to_rgba8(out, w, h, what):
    """Builder result -> uint8 (h, w, 4). float 0..1 / uint8 0..255; (H, W) grey, (H, W, 3) RGB (alpha 1), (H, W, 4)."""
    a = np.asarray(out)
    if a.ndim == 2:
        a = a[..., None]
    if a.ndim != 3 or a.shape[:2] != (h, w) or a.shape[2] not in (1, 3, 4):
        raise ValueError(f'{what}: returned an array of shape {np.asarray(out).shape}, expected ({h}, {w}), ({h}, {w}, 3) or '
                         f'({h}, {w}, 4) (the size of the frame it was given)')
    if a.dtype != np.uint8:
        if a.dtype.kind != 'f':
            raise ValueError(f'{what}: returned dtype {a.dtype} (use float 0..1 or uint8 0..255)')
        if not np.isfinite(a).all():
            raise ValueError(f'{what}: the result contains NaN / inf')
        a = np.rint(np.clip(a, 0.0, 1.0) * 255.0).astype(np.uint8)
    if a.shape[2] == 1:
        a = np.repeat(a, 3, axis=2)
    if a.shape[2] == 3:
        a = np.concatenate([a, np.full((h, w, 1), 255, np.uint8)], axis=2)
    return a


def _unpremultiply(p):
    """float32 (H, W, 4) premultiplied -> straight; colour of alpha-0 pixels is 0."""
    a = p[..., 3:4]
    out = np.zeros_like(p)
    np.divide(p[..., :3], a, out=out[..., :3], where=a > 0)
    out[..., :3] = np.clip(out[..., :3], 0.0, 1.0)
    out[..., 3:4] = a
    return out


def _link_or_copy(src, dst):
    try:
        os.link(src, dst)
    except FileExistsError:
        return
    except OSError:
        tmp = dst.with_name(f'.{dst.name}.{os.getpid()}.tmp')
        try:
            shutil.copyfile(src, tmp)
            if not dst.is_file():
                tmp.replace(dst)
        finally:
            tmp.unlink(missing_ok=True)


def _sequence(results, tag):
    """Numbered image sequence of {frame: store key}: ``seq/<digest>/<n:06d>.png`` with n = frame - first + 1, hard links to
    the store (copies where links fail). The folder name comes from the content, so a changed frame makes a new folder and
    Blender's image cache can never show a stale file. Returns (folder, first frame, last frame)."""
    fs, fe = min(results), max(results)
    d = cache_dir() / 'seq' / _h(json.dumps(sorted(results.items())), tag, size=10)
    # Concurrent workers and retries can finish the same immutable sequence.
    # Publish individual missing links without removing a directory in use by Blender.
    d.mkdir(parents=True, exist_ok=True)
    for f, key in results.items():
        dest = d / f'{f - fs + 1:06d}.png'
        if not dest.is_file():
            _link_or_copy(_store(key), dest)
    return d, fs, fe


def _frames_arg(sc, frames):
    fr = range(sc.frame_start, sc.frame_end + 1) if frames is None else frames
    out = sorted({int(f) for f in fr})
    if any(f < 0 for f in out):
        raise ValueError('bake: negative frame numbers are not supported')
    return out


def _ctx(sc, frame, w, h, layer='', effect='', index=None):
    return BakeContext(frame, w, h, layer, effect, index, sc.frame_start, sc.frame_end, sc.render.fps / (sc.render.fps_base or 1))


# ---------------------------------------------------------------- the effect (tap render -> builder -> cache)

def _bake_items(sc):
    """[(object, effect index, spec)] of every bake effect in the scene, inner groups first, then by z."""
    from . import fx
    objs = {o.name: o for o in sc.objects}

    def depth(o):
        d, g = 0, o.get('k2d_group')
        while g in objs and d < 50:
            d, g = d + 1, objs[g].get('k2d_group')
        return d
    items = []
    for o in objs.values():
        raw = o.get(fx.PROP)
        if not raw or 'k2d_z' not in o:
            continue
        for i, r in enumerate(json.loads(raw)):
            name = r['id']
            s = fx.spec(name) if name in fx._REG or name in fx._LEGACY_REFS else None
            if s is not None and s.stage == 'bake':
                items.append((o, i, s))
    items.sort(key=lambda t: (-depth(t[0]), t[0]['k2d_z'], t[0].name, t[1]))
    return items


def _params_at(o, idx, spec, frame):
    """The parameters of effect `idx` of object `o` at `frame`, as the builder gets them. Keyed values are evaluated from the
    F-curves, not read from the custom property: the property is only refreshed by `frame_set` for objects in the ACTIVE view
    layer, and a layer with a comp or bake effect lives in a view layer of its own. Floats are rounded to 7 significant
    digits (Blender stores key values as float32, so 0.7 would otherwise read 0.699999988 and never match its unkeyed twin in
    the cache); ints are whole numbers; a colour is a static 4-tuple."""
    from . import fx
    cur = fx.stack(o)[idx]['params']
    ad = o.animation_data
    curves = {fc.data_path: fc for fc in core._fcurves(ad.action)} if ad and ad.action else {}
    out = {}
    for p in spec.params:
        v = cur[p.name]
        fc = curves.get(f'["{fx._pname(idx, p.name)}"]')
        if fc is not None and p.type != 'color':
            v = fc.evaluate(frame)
        if p.type == 'int':
            v = int(round(v))
        elif p.type == 'color':
            v = tuple(float(c) for c in v)
        else:
            v = float('%.7g' % v)
        out[p.name] = v
    return out


def _read_exr(path):
    img = bpy.data.images.load(str(path), check_existing=False)
    try:
        img.colorspace_settings.name = 'Non-Color'
        img.alpha_mode = 'CHANNEL_PACKED'
        w, h = img.size
        buf = np.empty(w * h * 4, np.float32)
        img.pixels.foreach_get(buf)
        return buf.reshape(h, w, 4)[::-1].copy()
    finally:
        bpy.data.images.remove(img)


def _cache_code(sc, fn, ref=''):
    from . import plugins
    r = sc.render
    return (_code_hash(fn), plugins._cache_inputs(ref), r.fps / (r.fps_base or 1), sc.frame_start, sc.frame_end)


def _bake_effect(sc, o, idx, spec, frames, stats):
    from . import fx
    w, h = sc.render.resolution_x, sc.render.resolution_y
    code = _cache_code(sc, spec.builder, spec.id)
    tapdir = cache_dir() / 'tap' / str(os.getpid())
    tapdir.mkdir(parents=True, exist_ok=True)
    from . import _render_jobs
    core._finalize(sc, tap=(o.name, idx))
    r = sc.render
    ims = r.image_settings
    saved = (r.filepath, ims.file_format, ims.color_mode, ims.color_depth, r.use_file_extension)
    ims.file_format, ims.color_mode, ims.color_depth, r.use_file_extension = 'OPEN_EXR', 'RGBA', '32', True
    results = {}
    try:
        for f in frames:
            _render_jobs.gate(r.engine)
            sc.frame_set(f)
            params = _params_at(o, idx, spec, f)
            t0 = time.perf_counter()
            base = tapdir / f't{f}'
            r.filepath = str(base)
            core._render_output(sc)
            exr = Path(str(base) + '.exr')
            pre = _read_exr(exr)
            exr.unlink()
            stats['tap_s'] += time.perf_counter() - t0
            stats['frames'] += 1
            key = _key('fx', spec.id, spec.version, code, params, f if spec.frame_dependent else None, (w, h),
                       _h(pre))
            path = _store(key)
            if path.exists():
                stats['hits'] += 1
            else:
                t0 = time.perf_counter()
                out = spec.builder(_unpremultiply(pre), params, _ctx(sc, f, w, h, o.name, spec.id, idx))
                png = _to_rgba8(out, w, h, f'fx.{spec.id} on {o.name!r} at frame {f}')
                core.write_png(path, png)
                stats['built'] += 1
                stats['build_s'] += time.perf_counter() - t0
            results[f] = key
    finally:
        r.filepath, ims.file_format, ims.color_mode, ims.color_depth, r.use_file_extension = saved
        shutil.rmtree(tapdir, ignore_errors=True)
    t0 = time.perf_counter()
    d, fs, fe = _sequence(results, f'{o.name}:{idx}:{spec.id}')
    stats['link_s'] += time.perf_counter() - t0
    o[f'{REC}{idx}'] = json.dumps({'effect': spec.id, 'dir': str(d), 'first': fs, 'last': fe, 'n': len(results),
                                   'width': w, 'height': h})


# Only these shipped providers may be restored by an old scene without a
# managed plugin record. Never treat a scene-supplied layer kind as an import.
_LEGACY_PREBAKE = {'particles': '.particles'}
_PREBAKE = {}


def register_prebake(name, fn):
    """Run fn(scene) once per ensure for scenes containing the given k2d_kind, before tapping any effect."""
    from . import plugins
    if not isinstance(name, str) or not name.strip() or not callable(fn):
        raise ValueError('register_prebake requires a nonempty layer kind and a callable')
    installed = False

    def commit():
        nonlocal installed
        if name in _PREBAKE:
            if _PREBAKE[name] is fn:
                return
            raise ValueError(f'prebake already registered for {name!r}')
        _PREBAKE[name] = fn
        installed = True

    def rollback():
        if installed and _PREBAKE.get(name) is fn:
            del _PREBAKE[name]

    plugins.stage_registration(commit, rollback)


def _run_prebakes(scene):
    from . import plugins
    kinds = {kind for obj in scene.objects if isinstance(kind := obj.get('k2d_kind'), str)}
    for kind in sorted(kinds):
        provider = _LEGACY_PREBAKE.get(kind)
        if provider and kind not in _PREBAKE:
            try:
                module = importlib.import_module(provider, __package__)
            except ModuleNotFoundError as exc:
                if exc.name != __package__ + provider:
                    raise
                plugins._failure('DEPENDENCY_MISSING', f'Layer kind {kind!r} requires {__package__}{provider}')
            # An earlier managed activation may have imported the module and
            # then rolled back its registration. Python still caches that import.
            if kind not in _PREBAKE:
                module._register_prebake()
        if kind in _PREBAKE:
            _PREBAKE[kind](scene)


def ensure(scene=None, frames=None):
    """Bake every 'bake' effect of the scene for `frames` (iterable of ints; None = the scene's frame range) and record the
    baked sequences on the objects (``k2d_bake_<index>``), so the next `core.finalize` can show them. `core.render` and
    `core.save` call this themselves; call it directly to pre-bake, or to read `last_stats`. Frames whose key is in the cache
    are not rebuilt. Returns the stats dict (also `bake.last_stats`); an empty dict when the scene has no bake effect.
    Effects are processed in dependency order (members of a group before the group, a layer's earlier effects first)."""
    global last_stats
    sc = scene or bpy.context.scene
    from . import plugins
    plugins.ensure(sc)                  # re-import the plugins the scene records (k2d_plugins) before reading its stacks
    _run_prebakes(sc)
    items = _bake_items(sc)
    if not items:
        return {}
    frames = _frames_arg(sc, frames)
    stats = {'effects': len(items), 'frames': 0, 'hits': 0, 'built': 0, 'tap_s': 0.0, 'build_s': 0.0, 'link_s': 0.0}
    last_stats = stats
    if not frames:
        return stats
    from . import devices
    devices.setup(sc)
    keep = sc.frame_current
    try:
        for o, idx, spec in items:
            _bake_effect(sc, o, idx, spec, frames, stats)
    finally:
        sc.frame_set(keep)
    return stats


def baked_socket(g, o, i, eid):
    """Compositor builder used by `fx.apply_comp`: the baked sequence of effect `i` of object `o` as a PREMULTIPLIED RGBA
    socket (an Image node on the numbered sequence, then 'To Premultiplied'). Raises ValueError when nothing was baked."""
    raw = o.get(f'{REC}{i}')
    if raw is None:
        raise ValueError(f'bake effect {eid!r} (index {i}) of {o.name!r} has no baked frames yet: call bake.ensure(scene, frames) '
                         f'first (core.render and core.save do it)')
    rec = json.loads(raw)
    if rec['effect'] != eid:
        raise ValueError(f'{o.name!r}: the baked frames at index {i} are from {rec["effect"]!r}, the stack has {eid!r}: '
                         f'call bake.ensure(scene, frames)')
    first = Path(rec['dir']) / f'{1:06d}.png'
    if not first.is_file():
        raise ValueError(f'{o.name!r}: baked frames of {eid!r} are missing ({first.parent}): call bake.ensure(scene, frames)')
    name = f'k2d_bake:{o.name}:{i}'
    old = bpy.data.images.get(name)
    if old is not None:
        bpy.data.images.remove(old)
    img = bpy.data.images.load(str(first), check_existing=False)
    img.name = name
    img.source = 'SEQUENCE'
    img.colorspace_settings.name = 'Non-Color'
    img.alpha_mode = 'CHANNEL_PACKED'
    n = g.node('CompositorNodeImage', f'Baked {eid}')
    n.image = img
    # shown file number = clamp(scene frame - frame_start + 1, 1, frame_duration) + frame_offset; the files are numbered
    # frame - first + 1, so frame_start = first and no offset
    n.frame_start, n.frame_duration, n.frame_offset = int(rec['first']), int(rec['last'] - rec['first'] + 1), 0
    n.use_cyclic, n.use_auto_refresh = False, True
    pm = g.node('CompositorNodePremulKey', 'Baked premultiply')
    pm.inputs['Type'].default_value = 'To Premultiplied'
    core.put(g.tree, pm.inputs[0], n.outputs['Image'])
    return pm.outputs[0]


# ---------------------------------------------------------------- calling a builder without a scene

def run(effect, frame_rgba, params=None, frame=1, layer=''):
    """Run a registered bake effect (id or the `fx.Effect`) on a numpy frame, no Blender scene: the builder is called with the
    validated parameters (defaults filled in) and a `BakeContext`; returns the result as float32 straight RGBA (H, W, 4)
    0..1 after quantization to the 8-bit cache format and division by 255. For checking a port against a reference."""
    from . import fx
    eid = effect.id if isinstance(effect, fx.Effect) else effect
    s = fx.spec(eid)
    if s.stage != 'bake':
        raise ValueError(f'fx.{eid} is a {s.stage!r} effect, not a bake effect')
    p = effect.params if isinstance(effect, fx.Effect) else s.from_params(params or {}).params
    a = np.asarray(frame_rgba, np.float32)
    if a.ndim != 3 or a.shape[2] != 4:
        raise ValueError('frame_rgba must be (H, W, 4)')
    h, w = a.shape[:2]
    out = s.builder(a.copy(), dict(p), BakeContext(int(frame), w, h, layer, eid, None))
    u = _to_rgba8(out, w, h, f'fx.{eid}')
    return u.astype(np.float32) / 255.0


# ---------------------------------------------------------------- procedural layer

def bake_layer(name, fn, params=None, frames=None, rect=None, z=1, opacity=1.0, blend='normal', effects=None,
               collection=None, blur=None, soft=None, version=0, frame_dependent=True, scene=None):
    """A layer made by a numpy function of the frame number (a port with no input picture): baked now, shown as an image
    sequence plane at `rect` = (x, y, w, h) whole px (default: the whole frame), hidden on frames not baked.

    fn(None, p, ctx) -> array (h, w, 4) / (h, w, 3) / (h, w) float 0..1 or uint8 0..255 of the rect's size: the same
    ``(frame_rgba, p, ctx)`` signature as a bake effect, with `frame_rgba` None; ctx.frame is the scene frame,
    ctx.width / ctx.height the rect size. RGBA is straight alpha.
    params : {name: number | callable(frame) -> number}, passed to fn as `p` (evaluated per frame, so a callable is a
             keyframe curve); anything JSON-like works as a value.
    frames : iterable of scene frames to bake (default the scene's range); cached per frame by hash(fn source text, version,
             p, rect size, frame unless frame_dependent=False); a second call with the same inputs builds nothing.
    z, opacity, blend, effects, collection, blur, soft: as `core.image_layer`. Returns the `sequence.sequence_layer` Layer
    (kind 'bake', its parameters under ``k2d_source`` for `readback`). `last_stats` has the counters."""
    from . import sequence
    global last_stats
    sc = scene or bpy.context.scene
    if rect is None:
        rect = (0, 0, sc.render.resolution_x, sc.render.resolution_y)
    x, y, w, h = rect
    if any(abs(v - round(v)) > 1e-9 for v in (w, h)) or w < 1 or h < 1:
        raise ValueError('bake_layer: rect width and height must be whole px >= 1')
    w, h = int(round(w)), int(round(h))
    frames = _frames_arg(sc, frames)
    if not frames:
        raise ValueError('bake_layer: no frames')
    params = dict(params or {})
    code = _cache_code(sc, fn)
    fname = getattr(fn, '__name__', 'fn')
    stats = {'effects': 1, 'frames': 0, 'hits': 0, 'built': 0, 'tap_s': 0.0, 'build_s': 0.0, 'link_s': 0.0}
    last_stats = stats
    results = {}
    for f in frames:
        p = {k: (v(f) if callable(v) else v) for k, v in params.items()}
        key = _key('layer', fname, version, code, p, f if frame_dependent else None, (w, h), '')
        path = _store(key)
        stats['frames'] += 1
        if path.exists():
            stats['hits'] += 1
        else:
            t0 = time.perf_counter()
            out = fn(None, p, _ctx(sc, f, w, h, name, fname))
            core.write_png(path, _to_rgba8(out, w, h, f'bake_layer {name!r} at frame {f}'))
            stats['built'] += 1
            stats['build_s'] += time.perf_counter() - t0
        results[f] = key
    d, fs, fe = _sequence(results, f'layer:{name}')
    layer = sequence.sequence_layer(name, str(d / '%06d.png'), (x, y, w, h), z, start_frame=fs, hold='hide', opacity=opacity,
                                    blend=blend, blur=blur, soft=soft, effects=effects,
                                    frame_range=(sc.frame_start, sc.frame_end), collection=collection)
    layer.obj['k2d_kind'] = 'bake'
    layer.obj['k2d_source'] = json.dumps({'fn': fname, 'rect': [x, y, w, h], 'frames': [fs, fe, len(results)], 'version': version,
                                          'params': {k: ('callable' if callable(v) else v) for k, v in params.items()},
                                          'dir': str(d)}, default=repr)
    return layer
