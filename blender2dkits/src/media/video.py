"""blender2dkits.video - movie files as layers.

A movie is an Image Texture with ``image.source = 'MOVIE'`` (Blender decodes it with its bundled FFmpeg). Which source
frame is shown on which scene frame is computed here in Python (`timeline`) and written as constant keyframes of
``image_user.frame_offset`` (plus a keyed ``Show`` value for hidden frames), exactly like `sequence`: deterministic, any
random access order (hold loop / pingpong / speed / offsets), and it survives save / reopen.

Colour: like the image layers, the image is read as Non-Color, so the material emits the movie's decoded sRGB code
values (what Blender's decoder produces) with no further transform; measured in `tests/video`, see `docs/reference/media/video.md`.
Source frames are numbered from 0 here (Blender counts from 1; the +1 is applied internally).
"""
from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
from pathlib import Path

import bpy

from . import core
from .sequence import SeqSource, HOLDS

FPS_MODES = ('frames', 'time')
FITS = ('stretch', 'contain', 'cover')
FIT_ALIASES = {'fill': 'stretch'}     # 'fill' is the CSS `object-fit` name (and `core.image_layer`'s)

__all__ = ['relativize', 'save', 'video_layer', 'video_source', 'video_info', 'timeline', 'FPS_MODES', 'FITS', 'FIT_ALIASES']

_EPS = 1e-6


# ---------------------------------------------------------------- movie info

_INFO_CACHE = {}


def video_info(path):
    """``{'frames', 'width', 'height', 'fps'}`` of a movie file, read through Blender's own decoder (a temporary
    MovieClip, removed again), so the frame count is the one the layer will really see. Cached per path."""
    p = str(Path(path).resolve())
    if not os.path.isfile(p):
        raise FileNotFoundError(p)
    key = (p, os.path.getmtime(p))
    if key not in _INFO_CACHE:
        mc = bpy.data.movieclips.load(p)
        try:
            info = dict(frames=int(mc.frame_duration), width=int(mc.size[0]), height=int(mc.size[1]),
                        fps=float(mc.fps))
        finally:
            bpy.data.movieclips.remove(mc)
        if info['frames'] < 1:
            raise ValueError(f'Blender could not decode any frame of {p}')
        _INFO_CACHE[key] = info
    return dict(_INFO_CACHE[key])


# ---------------------------------------------------------------- timing

def _hold_index(p, hi, hold):
    """Source index p (may exceed hi) -> index or None, per `hold` (p >= 0 assumed)."""
    if p <= hi:
        return p
    if hold == 'hide':
        return None
    if hold == 'last':
        return hi
    if hold == 'loop':
        return p % (hi + 1)
    span = hi                                     # pingpong, endpoints not repeated (0 1 2 3 2 1 0 1 ...)
    if span == 0:
        return 0
    r = p % (2 * span)
    return r if r <= span else 2 * span - r


def timeline(n_frames, frames_range, start=1, offset=0, hold='last', fps_mode='frames', speed=1.0, scene_fps=30.0,
             source_fps=None):
    """Source frame (0-based) shown on each scene frame: ``{scene_frame: index or None}`` (None = hidden).

    fps_mode='frames': one source frame per scene frame whatever the two rates are; ``index = floor((f - start) * speed)
    + offset``. fps_mode='time': by time, ``index = floor((f - start) / scene_fps * speed * source_fps + 1e-6) + offset``
    (the source frame that is on screen at that time; 24 fps in a 30 fps scene shows 0 0 1 2 3 4 4 5 ...).
    Before `start` nothing is shown; an index < 0 (negative `offset`) is hidden; beyond the last source frame `hold`
    decides ('last' keeps it, 'loop' wraps, 'hide', 'pingpong' bounces back and forth without repeating the endpoints)."""
    if hold not in HOLDS:
        raise ValueError(f'hold must be one of {HOLDS}')
    if fps_mode not in FPS_MODES:
        raise ValueError(f'fps_mode must be one of {FPS_MODES}')
    if speed <= 0:
        raise ValueError('speed must be > 0')
    if fps_mode == 'time' and not source_fps:
        raise ValueError("fps_mode='time' needs source_fps")
    k = speed if fps_mode == 'frames' else speed * float(source_fps) / float(scene_fps)
    hi = n_frames - 1
    out = {}
    for f in range(int(frames_range[0]), int(frames_range[1]) + 1):
        if f < start:
            out[f] = None
            continue
        p = int(math.floor((f - start) * k + _EPS)) + int(offset)
        out[f] = None if p < 0 else _hold_index(p, hi, hold)
    return out


# ---------------------------------------------------------------- source

def video_source(m, path, *, name='Video', start=1, offset=0, hold='last', fps_mode='frames', speed=1.0,
                 source_fps=None, frame_range=None, uv=None, interpolation='Linear', extension='CLIP', alpha=False,
                 scene=None):
    """Build the movie nodes in LayerMaterial `m` and return a `sequence.SeqSource` (`.color`, `.alpha` = file alpha
    times Show, `.luma`, `.channel(...)`); its `.info` carries the movie info and the mapping (`index` = {frame: source
    frame or None}). Parameters as `video_layer`."""
    sc = scene or bpy.context.scene
    info = video_info(path)
    sfps = float(source_fps) if source_fps else info['fps']
    rng = tuple(frame_range) if frame_range else (sc.frame_start, sc.frame_end)
    tl = timeline(info['frames'], rng, start, offset, hold, fps_mode, speed, sc.render.fps / sc.render.fps_base, sfps)
    g, tree = m, m.tree
    uv = uv if uv is not None else m.uv()
    show = g.node('ShaderNodeValue', f'{name} Show')
    show.name = f'{name} Show'
    show.outputs[0].default_value = 1.0

    img = bpy.data.images.load(str(Path(path).resolve()), check_existing=True)
    img.source = 'MOVIE'
    img.colorspace_settings.name = 'Non-Color'
    img.alpha_mode = 'CHANNEL_PACKED'      # raw straight colour + alpha, like core.image_layer (STRAIGHT measured wrong)
    n = g.node('ShaderNodeTexImage', name)
    n.name = f'{name} Tex'
    n.image = img
    n.extension, n.interpolation = extension, interpolation
    tree.links.new(uv, n.inputs[0])
    iu = n.image_user
    # frame shown = clamp(scene frame - frame_start + 1, 1, frame_duration) + frame_offset; the window covers the whole
    # scene range so the clamp never bites and the keyed offset alone chooses the frame (same as sequence.py).
    iu.frame_start, iu.frame_duration, iu.use_auto_refresh, iu.use_cyclic = rng[0], rng[1] - rng[0] + 1, True, False
    last = None
    for f, p in tl.items():
        off = (p if p is not None else 0) - (f - rng[0])
        if off != last:
            core.key(iu, 'frame_offset', off, f)
            last = off
    last = None
    for f, p in tl.items():
        s = 0.0 if p is None else 1.0
        if s != last:
            core.key(show.outputs[0], 'default_value', s, f)
            last = s
    color, a = n.outputs['Color'], (n.outputs['Alpha'] if alpha else 1.0)
    shown = g.op('MULTIPLY', a, show.outputs[0], f'{name} alpha x Show')
    bw = g.node('ShaderNodeRGBToBW', f'{name} luma')
    tree.links.new(color, bw.inputs[0])
    luma = g.op('MULTIPLY', bw.outputs[0], show.outputs[0], f'{name} luma x Show')
    out_info = dict(info, source_fps=sfps, start=start, offset=offset, hold=hold, fps_mode=fps_mode, speed=speed,
                    index=tl)
    src = SeqSource(tree, color, shown, luma, out_info)
    src._show = show.outputs[0]
    src.image_user = iu
    return src


# ---------------------------------------------------------------- layer

def _plane(name, x, y, w, h, z, uv_rect=(0.0, 0.0, 1.0, 1.0)):
    """Rect plane (1 px = 0.01 BU, top-left origin) whose UVs map `uv_rect` = (u0, v0, u1, v1) of the movie."""
    s = core.S
    mesh = bpy.data.meshes.new(name)
    hw, hh = w * s / 2, h * s / 2
    mesh.from_pydata([(-hw, -hh, 0), (hw, -hh, 0), (hw, hh, 0), (-hw, hh, 0)], [], [(0, 1, 2, 3)])
    uvl = mesh.uv_layers.new(name='UVMap')
    u0, v0, u1, v1 = uv_rect
    for loop, co in zip(uvl.data, [(u0, v0), (u1, v0), (u1, v1), (u0, v1)]):
        loop.uv = co
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    obj.location = ((x + w / 2) * s, -(y + h / 2) * s, z * core.LAYER_DZ)
    obj['k2d_origin'] = (w / 2, h / 2)
    return obj


def _fit(rect, vw, vh, fit):
    """(plane rect, uv rect) for the movie of size vw x vh inside `rect`."""
    x, y, w, h = rect
    if fit == 'stretch':
        return (x, y, w, h), (0.0, 0.0, 1.0, 1.0)
    ar_box, ar_vid = w / h, vw / vh
    if fit == 'contain':
        if ar_vid > ar_box:
            nh = w / ar_vid
            return (x, y + (h - nh) / 2, w, nh), (0.0, 0.0, 1.0, 1.0)
        nw = h * ar_vid
        return (x + (w - nw) / 2, y, nw, h), (0.0, 0.0, 1.0, 1.0)
    if ar_vid > ar_box:                           # cover: crop the sides
        k = ar_box / ar_vid
        return (x, y, w, h), ((1 - k) / 2, 0.0, (1 + k) / 2, 1.0)
    k = ar_vid / ar_box
    return (x, y, w, h), (0.0, (1 - k) / 2, 1.0, (1 + k) / 2)


def video_layer(name, path, rect=None, z=1, *, start=1, offset=0, hold='last', fps_mode='frames', speed=1.0,
                source_fps=None, opacity=1.0, blend='normal', blur=None, soft=None, effects=None, fit='stretch',
                alpha=False, frame_range=None, extension='CLIP', interpolation='Linear', collection=None):
    """A movie as an ordinary core layer (z order, opacity, blend, blur, masks, groups, `fx`, `core.matte` source / target,
    `anim` moves and `readback` all work).

    path        : movie file Blender's FFmpeg can decode (mp4 / mov / webm ...). The video's audio is not used (see `audio`).
    rect        : (x, y, w, h) px, top-left origin; None = the movie's own size at (0, 0). `fit` decides how the movie
                  sits in it: 'stretch' (default, fills the rect; 'fill', the CSS name, is the same), 'contain' (whole
                  movie, centred, aspect kept; the plane shrinks to that area), 'cover' (rect filled, aspect kept, the overflow cropped).
    start       : scene frame on which source frame 0 appears (nothing before it).
    offset      : source frames skipped (+) or delayed (-): index = mapped(frame - start) + offset.
    hold        : after the last source frame: 'last' keeps it, 'loop' wraps, 'hide' hides, 'pingpong' bounces.
    fps_mode    : 'frames' (default): one source frame per scene frame, the movie's own rate is ignored (a 24 fps
                  clip plays 1.25x faster in a 30 fps scene); 'time': by time, using the movie's fps (or `source_fps=`),
                  i.e. real-time speed.
    speed       : > 0, source frames per step (1 = normal; 0.5 shows every frame twice in 'frames' mode).
    alpha       : True: use the movie's alpha channel (straight alpha; only for codecs Blender decodes with alpha, e.g.
                  ProRes 4444); False ignores it (opaque).
    frame_range : scene frames to key, default the scene's `frame_start..frame_end` (build the scene range first).
    Other parameters as `core.image_layer`. Returns a `core.Layer` with `.video` (the `SeqSource`; `.video.info['index']`
    is the {scene frame: source frame or None} table that was keyed)."""
    info = video_info(path)
    if rect is None:
        rect = (0, 0, info['width'], info['height'])
    fit = FIT_ALIASES.get(fit, fit)
    if fit not in FITS:
        raise ValueError(f'fit must be one of {FITS} or {tuple(FIT_ALIASES)}')
    prect, uvr = _fit(rect, info['width'], info['height'], fit)
    m = core.LayerMaterial(name)
    src = video_source(m, path, name=name, start=start, offset=offset, hold=hold, fps_mode=fps_mode, speed=speed,
                       source_fps=source_fps, frame_range=frame_range, interpolation=interpolation, extension=extension,
                       alpha=alpha)
    m.color, m.alpha = src.color, src.alpha
    core._effects(m, effects)
    obj = _plane(name, *prect, z, uvr)
    obj['k2d_kind'] = 'video'
    obj['k2d_source'] = json.dumps(dict(path=str(path), rect=list(rect), fit=fit, start=start, offset=offset, hold=hold,
                                        fps_mode=fps_mode, speed=speed, source_fps=src.info['source_fps'],
                                        frames=info['frames'], alpha=bool(alpha)))
    obj.data.materials.append(m.finish(opacity))
    core.register_layer(obj, z, blend, collection, blur, soft)
    pending = getattr(m, '_fx_pending', None)
    if pending:
        from . import fx
        fx.set(obj, pending)
    layer = core.Layer(obj, m)
    layer.video = src
    return layer


# ---------------------------------------------------------------- saving

def relativize(blend_path):
    """Make the paths of all MOVIE images relative to the .blend that will be written at `blend_path`
    (`core.save` only does this for stills / sequences). Call before saving, or use `video.save`."""
    base = Path(blend_path).resolve().parent
    for im in bpy.data.images:
        if im.source == 'MOVIE' and im.filepath and not im.filepath.startswith('//'):
            ap = Path(bpy.path.abspath(im.filepath)).resolve()
            try:
                im.filepath = bpy.path.relpath(str(ap), start=str(base))
            except ValueError:                    # other drive on Windows: keep the absolute path
                pass


def save(path):
    """`relativize(path)` then `core.save(path)`; returns the saved path."""
    relativize(path)
    return core.save(path)
