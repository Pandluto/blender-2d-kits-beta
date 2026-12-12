"""blender2dkits.comp - composition structure: adjustment layers, clipping to the layer below, precomps with their own timeline.

    from blender2dkits import comp, core, fx
    sc = core.new_scene('demo', 1, 60)
    core.color_layer('bg', (0, 0, 1920, 1080), '#203040', z=0)
    core.image_layer('hero', 'hero.png', (600, 200, 720, 680), z=2)
    comp.adjustment_layer('grade', z=5, effects=[fx.saturate(0.3)], opacity=0.5)     # AE adjustment layer
    core.color_layer('tint', (600, 200, 400, 400), '#ff3366', z=3)
    comp.clip_to_below('tint')                                                     # AE / Photoshop clipping mask

    def title(s):                                                                  # a nested composition (Remotion <Sequence>)
        core.color_layer('card', (0, 0, 400, 120), '#ffffff', z=1)
        L = core.color_layer('bar', (0, 0, 40, 120), '#36c5f0', z=2)
        core.key_position(L, 0, 0, 1, curve='ease-out'); core.key_position(L, 360, 0, 30)
    comp.precomp('title', title, (100, 800, 400, 120), frames=30, start=10, speed=0.5, loop=True, z=10)

Adjustment layer: the layers below it (same parent, lower z) are collected into a `core.group` that carries the effects, so it is an
ordinary group to `finalize` (no new compositor path). Opacity other than 1 mixes the adjusted picture with the unadjusted one (AE
adjustment-layer opacity) through two effects registered here (`adjustment_in`, `adjustment_mix`), so a reopened .blend that uses it
needs ``import blender2dkits.comp`` before `finalize` / `readback` (like any registered effect).

Clip to below: `core.matte(layer, next layer down, 'alpha', show_source=True)`; a chain of clipped layers clips to the bottom one.

Precomp: `build(scene)` fills a private scene (its own size and frame range). mode='native' (default) moves its layers into the
parent as a `core.group`, retimes every action they own with NLA strips (start / offset = strip position and action range,
speed = strip scale, loop = repeat, pingpong = reversed strips), hides it outside its slot with keyed group opacity and clips it
to its frame with a track matte: nothing is baked, all of it can be opened and tweaked in Blender. mode='render' renders the
private scene to RGBA PNGs (cached by a hash of `readback.describe` plus the files it loads) and shows them with
`sequence.sequence_layer`; needed for content whose frame comes from the scene frame (numbered sequences, video, glsl, gltf).
Both follow `precomp_timeline`. See docs/reference/composition/comp.md.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import shutil
import tempfile
from pathlib import Path

import bpy
from mathutils import Matrix

from . import core, fx, sequence
from .primitives import srgb_decode as _srgb_decode, srgb_encode as _srgb_enc

__all__ = ['Adjustment', 'Precomp', 'MODES', 'adjustment_layer', 'update_adjustment', 'key_adjustment_opacity', 'layer_below', 'clip_to_below',
           'attach', 'precomp', 'precomp_timeline', 'series', 'set_cache_dir', 'cache_dir', 'BAKE_VERSION']

BAKE_VERSION = 1
SOURCE_PROP = 'k2d_source'
ADJ_PROP = core.ADJUSTMENT_PROP       # on an adjustment group's empty: JSON {"parent": name or null}
CLIP_PROP = 'k2d_clip'            # on a clipped layer: name of its clipping base
_EPS = 1e-6


# ================================================================== helpers

def _scene():
    return bpy.context.scene


def _o(target):
    """Layer / Group handle, object, or object name -> the object."""
    if isinstance(target, str):
        o = bpy.data.objects.get(target)
        if o is None:
            raise ValueError(f'no object named {target!r}')
        return o
    return core._obj(target)


def _layers(sc):
    return [o for o in sc.objects if 'k2d_z' in o]


def _parent_name(o, by_name):
    g = o.get('k2d_group')
    return g if g in by_name else None


def _siblings(o, sc=None):
    """Layers / groups with the same parent as `o` (top level or the same group), `o` included, in stacking order."""
    sc = sc or _scene()
    objs = _layers(sc)
    by_name = {x.name: x for x in objs}
    p = _parent_name(o, by_name)
    return sorted((x for x in objs if _parent_name(x, by_name) == p), key=lambda x: (x['k2d_z'], x.name))


def _attach(o, parent):
    """Make layer / group `o` a member of group empty `parent` (what `core.group` does for its members)."""
    top = core._top(o)
    top.parent = parent
    top.matrix_parent_inverse = Matrix.Identity(4)
    o['k2d_group'] = parent.name


def attach(group, parent):
    """Place a top-level Kit layer or group inside another group, preserving local coordinates."""
    child, owner = _o(group), _o(parent)
    if owner.get('k2d_kind') != 'group' or 'k2d_z' not in child:
        raise ValueError('expected a Kit layer and a parent group')
    if child.get('k2d_group'):
        raise ValueError('layer already belongs to a group')
    if child.name not in _scene().objects or owner.name not in _scene().objects:
        raise ValueError('both objects must belong to the active scene')
    node = owner
    while node is not None:
        if node == child:
            raise ValueError('cannot create a group cycle')
        node = node.parent
    _attach(child, owner)
    if isinstance(parent, core.Group) and child.name not in parent._names:
        parent._names.append(child.name)
    return group


def _detach(o):
    """Take `o` out of its group (it becomes top level until it is attached elsewhere)."""
    if 'k2d_group' in o:
        del o['k2d_group']
    top = core._top(o)
    top.parent = None
    top.matrix_parent_inverse = Matrix.Identity(4)


# ================================================================== adjustment layer

def _adjust_in(g, img, p, ctx):
    ctx._k2d_adjust_in = img                      # the unadjusted picture, for adjustment_mix later in the same stack
    return img


def _adjust_mix(g, img, p, ctx):
    base = getattr(ctx, '_k2d_adjust_in', None)
    amount = p['amount']
    if base is None or (isinstance(amount, (int, float)) and amount >= 1.0):
        return img
    a, b = g.split_color(base), g.split_color(img)
    # premultiplied lerp on all four channels: base + (adjusted - base) * amount
    out = []
    for i in range(4):
        n = g.node('ShaderNodeMath', 'Adjustment mix')
        n.operation = 'MULTIPLY_ADD'
        core.put(g.tree, n.inputs[0], g.op('SUBTRACT', b[i], a[i]))
        core.put(g.tree, n.inputs[1], amount)
        core.put(g.tree, n.inputs[2], a[i])
        out.append(n.outputs[0])
    return g.join_color(*out)


if 'adjustment_in' not in fx.registry():
    fx.register('adjustment_in', 'comp', [],
                'Marker used by comp.adjustment_layer: remembers the unadjusted picture for adjustment_mix.')(_adjust_in)
    fx.register('adjustment_mix', 'comp',
                [fx.Param('amount', 1.0, '', (0.0, 1.0), 'adjustment opacity: 0 = unadjusted, 1 = fully adjusted')],
                'Used by comp.adjustment_layer: mixes the adjusted picture with the one adjustment_in remembered '
                '(premultiplied lerp), i.e. AE adjustment-layer opacity.')(_adjust_mix)


class Adjustment(core.Group):
    """Handle returned by `adjustment_layer`: a `core.Group` (`.obj`, `.name`, `.members`) whose effects act on its members."""


def _stack_for(effects, blur, opacity):
    effs = list(effects or [])
    if blur is not None:
        b = (blur, blur) if isinstance(blur, (int, float)) else tuple(blur)
        effs.append(fx.blur(float(b[0]), float(b[1])))
    for e in effs:
        if not isinstance(e, fx.Effect):
            raise ValueError(f'adjustment_layer effects must be fx effects (e.g. fx.saturate(0.5)), got {e!r}')
    if not 0.0 <= float(opacity) <= 1.0:
        raise ValueError('opacity must be within 0..1')
    if float(opacity) != 1.0:
        effs = [fx.adjustment_in()] + effs + [fx.adjustment_mix(float(opacity))]
    return effs


def adjustment_layer(name, z, effects=None, blur=None, opacity=1.0, *, parent=None, soft=None, pixelate=None):
    """AE adjustment layer / CSS ``backdrop-filter`` over everything below: the layers and groups of the same parent with a
    LOWER z than `z` are collected into a group `name` (at `z`) that carries the effects.

    effects : `fx` effects run on the composite of everything below, in order (all in the compositor).
    blur    : sigma px or (sx, sy), appended to `effects` as `fx.blur` (so `opacity` mixes it too).
    opacity : 0..1; mixes the adjusted composite with the unadjusted one (AE semantics; not a fade of the layers below).
              Keyable with `key_adjustment_opacity` (when created with opacity != 1).
    parent  : None = top level; a group (handle or empty) = only that group's members below `z` are collected, and the new
              group becomes a member of it.
    soft, pixelate : the group's legacy shorthands, applied after the stack (and after the opacity mix).
    Layers added later below `z` are not in it: call `update_adjustment`. Equal z does not count as below.
    Returns an `Adjustment` (a `core.Group`)."""
    sc = _scene()
    objs = _layers(sc)
    by_name = {o.name: o for o in objs}
    pobj = _o(parent) if parent is not None else None
    if pobj is not None and not core._is_group(pobj):
        raise ValueError(f'parent {pobj.name!r} is not a group')
    pname = pobj.name if pobj is not None else None
    below = sorted((o for o in objs if _parent_name(o, by_name) == pname and o['k2d_z'] < z),
                   key=lambda o: (o['k2d_z'], o.name))
    if not below:
        raise ValueError(f'adjustment_layer {name!r}: nothing below z={z}' + (f' in group {pname!r}' if pname else ''))
    effs = _stack_for(effects, blur, opacity)
    if pobj is not None:
        for o in below:
            _detach(o)
    g = core.group(name, below, z=z, soft=soft, pixelate=pixelate, effects=effs or None)
    if pobj is not None:
        _attach(g.obj, pobj)
    g.obj[ADJ_PROP] = json.dumps({'parent': pname})
    g.obj[SOURCE_PROP] = json.dumps({'role': 'adjustment', 'parent': pname})
    return Adjustment(g.obj, below)


def update_adjustment(adj):
    """Pull every layer / group added since into the adjustment group: those of its parent with a z below its own. Returns the
    names added (back to front)."""
    o = _o(adj)
    if ADJ_PROP not in o:
        raise ValueError(f'{o.name!r} is not an adjustment layer')
    pname = json.loads(o[ADJ_PROP]).get('parent')
    sc = _scene()
    objs = _layers(sc)
    by_name = {x.name: x for x in objs}
    new = sorted((x for x in objs if x is not o and _parent_name(x, by_name) == pname and x['k2d_z'] < o['k2d_z']),
                 key=lambda x: (x['k2d_z'], x.name))
    for x in new:
        _detach(x)
        _attach(x, o)
    if isinstance(adj, core.Group):
        adj._names += [x.name for x in new]
    return [x.name for x in new]


def key_adjustment_opacity(adj, value, frame, curve=None):
    """Keyframe the adjustment opacity (0..1; hard cut unless `curve=`). The layer must have been made with opacity != 1
    (that installs the mix); `core.key_opacity` on it would fade the layers below instead."""
    o = _o(adj)
    hs = [h for h in fx.of(o) if h.id == 'adjustment_mix']
    if not hs:
        raise ValueError(f'{o.name!r} has no adjustment opacity: create it with opacity < 1 (e.g. 0.999) to key it')
    hs[-1].key('amount', float(value), frame, curve=curve)
    return hs[-1]


# ================================================================== clip to below

def layer_below(target):
    """The layer / group directly under `target` in the same parent (stacking order z, then name), or None."""
    o = _o(target)
    sib = _siblings(o)
    i = sib.index(o)
    return sib[i - 1] if i > 0 else None


def clip_to_below(layer, mode='alpha'):
    """AE / Photoshop clipping mask: `layer` shows only where the layer directly below it (same parent) is opaque; that base
    stays visible. A shortcut for ``core.matte(layer, below, mode, show_source=True)``. When the layer below is itself
    clipped, `layer` clips to that layer's base (a clipping chain shares one base). mode: as `core.matte` ('alpha' default,
    'luma', 'alpha_inverted', 'luma_inverted'). Returns the base object."""
    o = _o(layer)
    if 'k2d_z' not in o:
        raise ValueError(f'{o.name!r} is not a blender2dkits layer or group')
    base = layer_below(o)
    if base is None:
        raise ValueError(f'clip_to_below: nothing below {o.name!r}')
    objs = {x.name: x for x in _layers(_scene())}
    seen = set()
    while base.get(CLIP_PROP) in objs and base.get('k2d_matte') == base.get(CLIP_PROP) and base.name not in seen:
        seen.add(base.name)
        base = objs[base[CLIP_PROP]]
    core.matte(o, base, mode=mode, show_source=True)
    o[CLIP_PROP] = base.name
    return base


# ================================================================== precomp

_cache_dir = None


def set_cache_dir(path):
    """Folder of the precomp frame cache. Default: ``$BLENDER2DKITS_PRECOMP_CACHE`` or ``<temp>/blender2dkits_precomp``."""
    global _cache_dir
    _cache_dir = Path(path) if path else None


def cache_dir():
    d = _cache_dir or Path(os.environ.get('BLENDER2DKITS_PRECOMP_CACHE') or Path(tempfile.gettempdir()) / 'blender2dkits_precomp')
    d.mkdir(parents=True, exist_ok=True)
    return d


def _norm_range(frames, sc):
    if frames is None:
        return int(sc.frame_start), int(sc.frame_end)
    if isinstance(frames, (int, float)) and not isinstance(frames, bool):
        n = int(frames)
        if n < 1:
            raise ValueError('frames: a count must be >= 1')
        return 1, n
    a, b = (int(v) for v in frames)
    if b < a:
        raise ValueError(f'frames: last < first ({a}, {b})')
    return a, b


def precomp_timeline(sub_range, frames_range, start=1, offset=0, speed=1.0, hold='last', duration=None):
    """Sub-scene frame shown on each parent frame: ``{parent_frame: sub_frame or None}`` (None = hidden). Pure Python.

    sub_range=(first, last) of the nested composition. local step ``v = floor((f - start) * speed + 1e-6)``; sub frame
    ``p = first + v + offset`` with `sequence.timeline`'s rules: before `start` or p < first hidden; after `last`, `hold`
    ('last', 'loop', 'hide', 'pingpong'). `duration` (parent frames): hidden from ``start + duration`` on."""
    if not speed > 0:
        raise ValueError('speed must be > 0')
    if hold not in sequence.HOLDS:
        raise ValueError(f'hold must be one of {sequence.HOLDS}')
    if duration is not None and duration < 0:
        raise ValueError('duration must be >= 0')
    lo, hi = int(sub_range[0]), int(sub_range[1])
    f0, f1 = int(frames_range[0]), int(frames_range[1])
    vmax = max(0, int(math.floor((f1 - start) * speed + _EPS)))
    tl = sequence.timeline(range(lo, hi + 1), (0, vmax), start_frame=0, offset=int(offset), hold=hold)
    out = {}
    for f in range(f0, f1 + 1):
        if f < start or (duration is not None and f >= start + duration):
            out[f] = None
        else:
            out[f] = tl[int(math.floor((f - start) * speed + _EPS))]
    return out


_ID_COLLECTIONS = ('objects', 'meshes', 'materials', 'images', 'cameras', 'actions', 'collections', 'curves', 'textures',
                   'fonts', 'lights', 'worlds')
_KEEP_IMAGES = ('Render Result', 'Viewer Node')


def _snapshot():
    return {c: set(getattr(bpy.data, c).keys()) for c in _ID_COLLECTIONS if hasattr(bpy.data, c)}


def _clean_new(before, extra_groups=()):
    """Remove every datablock of the listed kinds made since `before` (node groups: only `extra_groups`; the shared
    `blender2dkits.*` groups stay, the parent may use them)."""
    for c in _ID_COLLECTIONS:
        if c not in before:
            continue
        coll = getattr(bpy.data, c)
        for name in [n for n in coll.keys() if n not in before[c]]:
            if c == 'images' and name in _KEEP_IMAGES:
                continue
            try:
                coll.remove(coll[name])
            except Exception:                       # noqa: BLE001  (already gone with its owner)
                pass
    for name in extra_groups:
        ng = bpy.data.node_groups.get(name)
        if ng is not None:
            bpy.data.node_groups.remove(ng)


def _unpass(sc):
    """Undo `finalize`'s pass collections of `sc` (what `finalize` itself does first): the private scene's `finalize`
    clears every ``k2d_pass_*`` collection of the file, which must not drag the parent's layers along."""
    for c in [c for c in sc.collection.children if c.name.startswith('k2d_pass_')]:
        for o in list(c.objects):
            c.objects.unlink(o)
            if not o.users_collection:
                sc.collection.objects.link(o)
        bpy.data.collections.remove(c)


def _setup_scene(sub, parent, first, last, w, h):
    """The settings `core.new_scene` gives a scene, on a scene created in this file (no reset)."""
    r, pr = sub.render, parent.render
    r.engine = pr.engine
    r.resolution_x, r.resolution_y, r.resolution_percentage = w, h, 100
    r.pixel_aspect_x = r.pixel_aspect_y = 1
    r.fps, r.fps_base = pr.fps, pr.fps_base
    sub.frame_start, sub.frame_end = first, last
    r.film_transparent = True
    r.filter_size = 0
    r.use_motion_blur = False
    r.dither_intensity = 0
    sub.eevee.taa_render_samples = 1
    sub.display_settings.display_device = 'sRGB'
    sub.view_settings.view_transform = 'Standard'
    sub.view_settings.look = 'None'
    sub.view_settings.exposure = 0.0
    sub.view_settings.gamma = 1.0
    sub.sequencer_colorspace_settings.name = 'sRGB'
    im = r.image_settings
    im.file_format, im.color_mode, im.color_depth, im.compression = 'PNG', 'RGBA', '8', 15
    r.use_file_extension = True
    cd = bpy.data.cameras.new('k2d_precomp_cam')
    cd.type, cd.sensor_fit = 'ORTHO', 'HORIZONTAL'
    cd.ortho_scale = w * core.S
    cd.clip_start, cd.clip_end = 0.001, 100.0
    cam = bpy.data.objects.new('k2d_precomp_cam', cd)
    cam.location = (w * core.S / 2, -h * core.S / 2, 10.0)
    sub.collection.objects.link(cam)
    sub.camera = cam
    tree = bpy.data.node_groups.new(sub.name, 'CompositorNodeTree')
    from ._compat import comp_tree
    comp_tree(sub, tree)
    tree.interface.new_socket(name='Image', in_out='OUTPUT', socket_type='NodeSocketColor')
    sub.view_layers[0].update()        # a scene made by bpy.data.scenes.new has no layer collection until this (finalize needs it)
    return tree.name


def _no_reset(*args, **kw):
    raise RuntimeError('comp.precomp: build(scene) must not call core.new_scene (it resets the whole Blender file); '
                       'add layers to the scene it is given')


def _files_key(before):
    """(path, size, mtime) of every file-backed image the build loaded: a changed source file changes the cache key."""
    out = []
    for name in sorted(n for n in bpy.data.images.keys() if n not in before.get('images', ())):
        im = bpy.data.images[name]
        if im.source not in ('FILE', 'SEQUENCE') or not im.filepath:
            continue
        p = Path(bpy.path.abspath(im.filepath))
        try:
            st = p.stat()
            out.append([str(p.resolve()), st.st_size, int(st.st_mtime_ns)])
        except OSError:
            out.append([str(p), None, None])
    return out


def _srgb_dec(v):
    import numpy as np
    return _srgb_decode(np.clip(v, 0.0, 1.0))


def _fix_alpha(src, dst):
    """Rendered 16-bit RGBA PNG -> 8-bit straight-alpha PNG of CSS code values.

    `finalize`'s last node decodes sRGB -> linear on the PREMULTIPLIED composite, and the PNG writer un-premultiplies before it
    encodes, so a pixel with code colour c and alpha a is stored as s = enc(dec(c * a) / a) (exact only where a is 0 or 1).
    Inverse: c = enc(a * dec(s)) / a. Measured in tests/comp (half-transparent layers inside a precomp)."""
    import numpy as np
    img = bpy.data.images.load(str(Path(src).resolve()), check_existing=False)
    try:
        img.colorspace_settings.name = 'Non-Color'
        img.alpha_mode = 'CHANNEL_PACKED'
        w, h = img.size
        a = np.empty(w * h * 4, dtype=np.float32)
        img.pixels.foreach_get(a)
    finally:
        bpy.data.images.remove(img)
    a = a.reshape(h, w, 4)[::-1].astype(np.float64)
    al = a[..., 3:4]
    with np.errstate(divide='ignore', invalid='ignore'):
        c = np.where(al > 0, _srgb_enc(al * _srgb_dec(a[..., :3])) / np.maximum(al, 1e-12), 0.0)
    core.write_png(dst, np.concatenate([np.clip(c, 0, 1), al], axis=2))


def _link(src, dst):
    try:
        os.link(src, dst)
    except OSError:
        shutil.copyfile(src, dst)


class Precomp(core.Group):
    """Handle returned by `precomp(mode='native')`: a `core.Group` (`.obj`, `.name`, `.members`) plus `.rows` (`readback.describe`
    of the content as built, in the precomp's own time) and `.frame` (the hidden rect layer that clips it, or None)."""


MODES = ('native', 'render')
_NLA_EPS = 1e-3          # action-time nudge so constant keys never fall on a float boundary (see _apply_plan)


def _strip_plan(lo, hi, start, offset, speed, hold, f_end):
    """NLA strips that play precomp frames lo..hi like `precomp_timeline`: ``[(frame_start, a_start, a_end, reverse, repeat)]``
    in parent frames / action frames, before the epsilon nudge. A forward strip over [a, hi + 1] shows a..hi; a reversed strip
    over [lo + 1, q + 1] shows q..lo + 1 (pingpong's way back, endpoints not repeated)."""
    n, span = hi - lo + 1, hi - lo
    if offset >= 0:
        f, a = float(start), lo + int(offset)
    else:
        f, a = start + (-offset) / speed, lo
    plan = []
    if hold in ('last', 'hide'):
        a = min(a, hi)
        plan.append((f, a, hi + 1, False, 1.0))
    elif hold == 'loop':
        a = lo + (a - lo) % n
        if a > lo:
            plan.append((f, a, hi + 1, False, 1.0))
            f += (hi + 1 - a) / speed
        rep = max(1.0, float(math.ceil((f_end + 1 - f) * speed / n)) + 1.0)
        plan.append((f, lo, hi + 1, False, rep))
    else:                                            # pingpong
        if span == 0:
            return [(f, lo, hi + 1, False, 1.0)]
        r = (a - lo) % (2 * span)
        fwd, q = (True, lo + r) if r <= span else (False, hi - (r - span))
        while True:
            if fwd:
                plan.append((f, q, hi + 1, False, 1.0))
                f += (hi + 1 - q) / speed
                fwd, q = False, hi - 1
            else:
                if q > lo:                           # span 1 has no way back: lo hi lo hi
                    plan.append((f, lo + 1, q + 1, True, 1.0))
                    f += (q - lo) / speed
                fwd, q = True, lo
            if f > f_end + 1:
                break
    return plan


def _strip_specs(tr):
    return [dict(name=s.name, action=s.action, slot=getattr(s, 'action_slot', None), fs=s.frame_start, a0=s.action_frame_start,
                 a1=s.action_frame_end, scale=s.scale, repeat=s.repeat, reverse=s.use_reverse, ext=s.extrapolation,
                 blend=s.blend_type) for s in tr.strips]


def _new_strip(tr, name, action, slot, fs, a0, a1, scale, repeat, reverse, ext, blend='REPLACE'):
    st = tr.strips.new(name, int(math.ceil(fs - 1e-9)), action)
    if slot is not None and hasattr(st, 'action_slot'):
        st.action_slot = slot
    st.frame_start = fs
    st.use_sync_length = False
    st.action_frame_start, st.action_frame_end = a0, a1
    st.scale = scale
    st.repeat = repeat
    st.use_reverse = reverse
    st.extrapolation = ext
    st.blend_type = blend
    return st


def _apply_plan(ad, action, slot, plan, speed, track_name):
    """Push `action` into a new NLA track as the strips of `plan`. Every strip but a repeating one starts eps late and ends eps
    early in action time: Blender gives a frame on a strip boundary to the EARLIER strip, and constant keys must never be read
    at a float-rounded integer (both measured, tests/comp)."""
    tr = ad.nla_tracks.new()
    tr.name = track_name
    e = _NLA_EPS
    for i, (fs, a0, a1, rev, rep) in enumerate(plan):
        b0, b1 = (a0 + e, a1 + e) if rep > 1 else (a0 + e, a1 - e)      # a repeating strip keeps its exact period
        ext = 'HOLD' if i == 0 else ('HOLD_FORWARD' if i == len(plan) - 1 else 'NOTHING')
        _new_strip(tr, f'{track_name} {i}', action, slot, fs, b0, b1, 1.0 / speed, rep, rev, ext)
    return tr


def _retime(idb, plan, speed, linear, track_name):
    """Move the animation of datablock `idb` (its active action, and NLA strips made by an inner precomp) onto the precomp's
    timeline. Returns True when something was moved."""
    ad = getattr(idb, 'animation_data', None)
    if ad is None:
        return False
    moved = False
    for tr in ad.nla_tracks:                          # an inner precomp's strips: map their frames linearly
        specs = _strip_specs(tr)
        if not specs:
            continue
        if linear is None:
            raise NotImplementedError(f'{idb.name!r}: a precomp with hold loop / pingpong cannot contain another precomp in '
                                      "mode='native' (the inner timing would have to repeat); use mode='render' for one of them")
        f0, a = linear
        for st in list(tr.strips):
            tr.strips.remove(st)
        for sp in specs:
            _new_strip(tr, sp['name'], sp['action'], sp['slot'], f0 + (sp['fs'] - a) / speed, sp['a0'], sp['a1'],
                       sp['scale'] / speed, sp['repeat'], sp['reverse'], sp['ext'], sp['blend'])
        moved = True
    if ad.action is not None:
        action, slot = ad.action, getattr(ad, 'action_slot', None)
        ad.action = None
        _apply_plan(ad, action, slot, plan, speed, track_name)
        moved = True
    return moved


def _frame_based_images(objs):
    """Names of numbered-sequence / movie images in the objects' materials: their frame comes from the SCENE frame plus a keyed
    offset, which NLA time remapping cannot shift."""
    out = set()
    for o in objs:
        for slot in getattr(o, 'material_slots', ()):
            m = slot.material
            if m is None or m.node_tree is None:
                continue
            for n in m.node_tree.nodes:
                im = getattr(n, 'image', None)
                if im is not None and im.source in ('SEQUENCE', 'MOVIE'):
                    out.add(im.name)
    return sorted(out)


def _build_in(sub, build):
    orig_new_scene = core.new_scene
    core.new_scene = _no_reset
    try:
        with bpy.context.temp_override(scene=sub, view_layer=sub.view_layers[0]):
            build(sub)
    finally:
        core.new_scene = orig_new_scene


def precomp(name, build, rect=None, frames=None, offset=0, speed=1.0, loop=False, *, start=None, duration=None, hold=None,
            size=None, z=1, opacity=1.0, blend='normal', effects=None, blur=None, soft=None, pixelate=None, collection=None,
            mode='native', clip=True, cache=True):
    """A nested composition with its own timeline, shown as one unit (AE precomp with time stretch / Remotion ``<Sequence>``).

    build    : ``build(scene)`` adds layers to the scene it is given (a private scene: pixel coords of the precomp's own frame,
               frames `frames`); it must not call `core.new_scene`.
    rect     : (x, y, w, h) px where the precomp is drawn in the parent (default the whole frame).
    frames   : the precomp's own frame range: an int N = 1..N, or (first, last); default the parent's range.
    size     : (w, h) px of the precomp's frame (default the rect's size; another size is scaled to the rect).
    start    : parent frame on which the precomp's first frame shows (Remotion ``from``; default the parent's first frame).
    duration : parent frames it stays visible (Remotion ``durationInFrames``); None = to the end.
    offset   : precomp frames skipped (+) or delayed (-), like `sequence_layer`.
    speed    : > 0, precomp frames per parent frame (2 = double speed, 0.5 = each frame twice), see `precomp_timeline`.
    loop     : True = hold 'loop'. hold: 'last' (default), 'loop', 'hide', 'pingpong' after the precomp's last frame.
    mode     : 'native' (default): the layers are moved into the parent as a `core.group`, their keys retimed with NLA strips
               (start and offset = strip position and action range, speed = strip scale, loop = repeat, pingpong = reversed
               strips), shown / hidden by keyed group opacity, clipped to the frame by a track matte (`clip=False`: not
               clipped). Nothing is rendered; everything stays editable in Blender (NLA editor, group, layers). Not for
               content whose frame comes from the scene frame (numbered image sequences, video, glsl / gltf layers): use 'render'.
               'render': the private scene is rendered to RGBA PNGs (cached by a hash of its `readback.describe` and the
               files it loads; `cache=False` re-renders) and shown by `sequence.sequence_layer`; works for any content.
    z, opacity, blend, effects, blur, soft, pixelate, collection: as every core layer / group.
    Returns a `Precomp` group handle ('native'; ``k2d_source`` role 'precomp') or the `core.Layer` of the sequence ('render',
    kind 'precomp', with ``layer.bake``); both carry ``.rows`` = `readback.describe` of the content as built."""
    if mode not in MODES:
        raise ValueError(f'mode must be one of {MODES}')
    sc = _scene()
    W, H = sc.render.resolution_x, sc.render.resolution_y
    rect = tuple(float(v) for v in (rect or (0, 0, W, H)))
    sw, sh = (int(round(v)) for v in (size or rect[2:]))
    if sw < 1 or sh < 1:
        raise ValueError('precomp size must be at least 1 px')
    if hold is None:
        hold = 'loop' if loop else 'last'
    elif loop and hold != 'loop':
        raise ValueError(f'loop=True conflicts with hold={hold!r}')
    sub_range = _norm_range(frames, sc)
    start = int(sc.frame_start if start is None else start)
    fr = (int(sc.frame_start), int(sc.frame_end))
    tl = precomp_timeline(sub_range, fr, start, offset, speed, hold, duration)
    if not any(p is not None for p in tl.values()):
        raise ValueError(f'precomp {name!r} shows no frame within the scene range {fr} (start {start}, duration {duration})')
    src = {'mode': mode, 'frames': list(sub_range), 'size': [sw, sh], 'rect': list(rect), 'start': start, 'duration': duration,
           'offset': int(offset), 'speed': float(speed), 'hold': hold, 'build': getattr(build, '__qualname__', repr(build))}
    if mode == 'native':
        return _precomp_native(name, build, rect, sw, sh, sub_range, start, offset, speed, hold, tl, fr, src, z, opacity, blend,
                               effects, blur, soft, pixelate, collection, clip)
    return _precomp_render(name, build, rect, sw, sh, sub_range, tl, fr, src, z, opacity, blend, effects, blur, soft, pixelate,
                           collection, cache)


def _precomp_native(name, build, rect, sw, sh, sub_range, start, offset, speed, hold, tl, fr, src, z, opacity, blend, effects,
                    blur, soft, pixelate, collection, clip):
    from . import readback
    sc = _scene()
    before = _snapshot()
    ng_before = set(bpy.data.node_groups.keys())
    sub = bpy.data.scenes.new(f'k2d_precomp_{name}')
    r = sub.render
    r.resolution_x, r.resolution_y, r.resolution_percentage = sw, sh, 100
    r.fps, r.fps_base = sc.render.fps, sc.render.fps_base
    sub.frame_start, sub.frame_end = sub_range
    sub.view_layers[0].update()
    try:
        _build_in(sub, build)
        rows = readback.describe(sub)
        objs = list(sub.objects)
        layers = [o for o in objs if 'k2d_z' in o]
        names = {o.name for o in layers}
        top = sorted((o for o in layers if o.get('k2d_group') not in names), key=lambda o: (o['k2d_z'], o.name))
        if not top:
            raise ValueError(f'precomp {name!r}: build added no layers')
        bad = _frame_based_images(objs)
        if bad:
            raise NotImplementedError(f'precomp {name!r}: {bad} take their frame from the scene frame, which NLA retiming cannot '
                                      "shift; use mode='render' for this precomp")
    except BaseException:
        bpy.data.scenes.remove(sub)
        _clean_new(before)
        raise
    dest = core.resolve_collection(collection)
    for o in objs:
        for c in list(o.users_collection):
            c.objects.unlink(o)
        dest.objects.link(o)
    bpy.data.scenes.remove(sub)
    for cname in [n for n in bpy.data.collections.keys() if n not in before.get('collections', ())]:
        c = bpy.data.collections[cname]
        if not c.objects and not c.children:
            bpy.data.collections.remove(c)

    # retime every animated datablock the content made
    lo, hi = sub_range
    plan = _strip_plan(lo, hi, start, offset, speed, hold, fr[1])
    linear = (plan[0][0], plan[0][1]) if len(plan) == 1 and not plan[0][3] and plan[0][4] == 1.0 else None
    ids = []
    for o in objs:
        ids.append(o)
        if getattr(o, 'data', None) is not None:
            ids.append(o.data)
        for slot in getattr(o, 'material_slots', ()):
            if slot.material is not None and slot.material.node_tree is not None:
                ids.append(slot.material.node_tree)
    ids += [bpy.data.node_groups[n] for n in bpy.data.node_groups.keys() if n not in ng_before]
    if hold == 'last' and any(getattr(getattr(i, 'animation_data', None), 'nla_tracks', None) for i in ids):
        past = [f for f, p in tl.items() if p is not None and lo + offset + math.floor((f - start) * speed + _EPS) > hi]
        if past:
            raise NotImplementedError(f"precomp {name!r} (hold='last') contains another precomp, which would keep playing after "
                                      f"frame {hi}; use hold='hide', a duration, or mode='render'")
    seen, retimed = set(), 0
    for idb in ids:
        if idb.as_pointer() in seen:
            continue
        seen.add(idb.as_pointer())
        retimed += bool(_retime(idb, plan, speed, linear, f'precomp {name}'))

    frame = None
    members = list(top)
    if clip:
        frame = core.color_layer(f'{name}.frame', (0, 0, sw, sh), '#ffffff', z=top[0]['k2d_z'], collection=collection)
        members.append(frame.obj)
    g = core.group(name, members, z=z, blend=blend, blur=blur, soft=soft, pixelate=pixelate, effects=effects,
                   collection=collection)
    if clip:
        core.matte(g, frame, 'alpha')
    g.obj.location = (rect[0] * core.S, -rect[1] * core.S, 0.0)
    g.obj.scale = (rect[2] / sw, rect[3] / sh, 1.0)
    # shown / hidden: keyed group opacity (the members' own show / hide keys keep working inside)
    if any(p is None for p in tl.values()):
        last = None
        for f, p in tl.items():
            v = float(opacity) if p is not None else 0.0
            if v != last:
                core.key_opacity(g, v, f)
                last = v
    else:
        g.obj[core.OPACITY_PROP] = float(opacity)
    src.update(role='precomp', layers=[o.name for o in top], strips=len(plan), retimed=retimed,
               frame=frame.name if frame else None)
    g.obj[SOURCE_PROP] = json.dumps(src)
    h = Precomp(g.obj, members)
    h.rows, h.frame = rows, frame
    return h


def _precomp_render(name, build, rect, sw, sh, sub_range, tl, fr, src, z, opacity, blend, effects, blur, soft, pixelate,
                    collection, cache):
    from . import readback, devices
    sc = _scene()
    needed = sorted({p for p in tl.values() if p is not None})
    shown = [f for f, p in tl.items() if p is not None]
    _unpass(sc)
    before = _snapshot()
    sub = bpy.data.scenes.new(f'k2d_precomp_{name}')
    groups = [_setup_scene(sub, sc, sub_range[0], sub_range[1], sw, sh)]
    try:
        _build_in(sub, build)
        rows = readback.describe(sub)
        key = hashlib.sha1(json.dumps([BAKE_VERSION, rows, _files_key(before), sw, sh, sub_range, sub.render.engine, devices._cache_settings(sub.render.engine),
                                       sc.render.fps, sc.render.fps_base], sort_keys=True, default=str).encode()).hexdigest()[:20]
        folder = cache_dir() / f'pc_{key}'
        missing = [p for p in needed if not cache or not (folder / f'S{p:04d}.png').is_file()]
        if missing:
            folder.mkdir(parents=True, exist_ok=True)
            sub.render.image_settings.color_depth = '16'
            with bpy.context.temp_override(scene=sub, view_layer=sub.view_layers[0]):
                raw = core._render(sub, missing, folder, 'R', scheduled=False)
            for p, rp in zip(missing, raw):
                _fix_alpha(rp, folder / f'S{p:04d}.png')
                os.remove(rp)
            still = [p for p in missing if not (folder / f'S{p:04d}.png').is_file()]
            if still:
                raise RuntimeError(f'precomp {name!r}: the render wrote no file for frames {still}')
    finally:
        bpy.data.scenes.remove(sub)
        _clean_new(before, groups)

    # one file per shown parent frame (hard links into the cache): the sequence layer then just plays them 1:1
    pkey = hashlib.sha1(json.dumps([key, sorted((f, p) for f, p in tl.items() if p is not None)]).encode()).hexdigest()[:20]
    place = cache_dir() / f'place_{pkey}'
    if missing and place.exists():
        shutil.rmtree(place, ignore_errors=True)    # links may point at replaced files
    place.mkdir(parents=True, exist_ok=True)
    for f in shown:
        dst = place / f'P{f:05d}.png'
        if not dst.is_file():
            _link(folder / f'S{tl[f]:04d}.png', dst)
    layer = sequence.sequence_layer(name, str(place / 'P%05d.png'), rect, z, start_frame=shown[0], hold='hide',
                                    numbers=(shown[0], shown[-1]), opacity=opacity, blend=blend, blur=blur, soft=soft,
                                    effects=effects, frame_range=fr, collection=collection)
    if pixelate:
        core.set_pixelate(layer, pixelate)
    src.update(layers=[r['name'] for r in rows], hash=key, cache=str(folder))
    layer.obj['k2d_kind'] = 'precomp'
    layer.obj[SOURCE_PROP] = json.dumps(src)
    layer.bake = {'folder': str(folder), 'rendered': len(missing), 'cached': len(needed) - len(missing), 'frames': len(needed),
                  'hash': key}
    layer.rows = rows
    return layer


# ================================================================== series

def _sequence_length(item):
    pos, _ = sequence.parse_frames(item['sequence'], item.get('numbers'))
    return max(pos) - min(pos) + 1 - int(item.get('offset', 0))


def series(items, start=None):
    """Remotion ``<Series>``: place precomps / image sequences back to back. Each item is a dict:

    precomp item  : ``{'name', 'build', 'rect', 'frames', ...}`` - any `precomp` keyword (speed, loop, z, effects, ...);
    sequence item : ``{'name', 'sequence': frames, 'rect', ...}`` - any `sequence.sequence_layer` keyword (numbers, hold, z, ...);
    both          : ``'duration'`` parent frames (Remotion ``durationInFrames``; default: the item played once, i.e.
                    ceil((last - first + 1 - offset) / speed) for a precomp, the file-number span - offset for a sequence);
                    ``'gap'`` parent frames between the previous item's end and this start (Remotion ``<Series.Sequence offset>``;
                    negative overlaps).
    start: parent frame of the first item (default the scene's first frame). Each item is hidden outside its slot.
    Returns ``[(layer, first_frame, duration), ...]``."""
    sc = _scene()
    cur = int(sc.frame_start if start is None else start)
    out = []
    for item in items:
        it = dict(item)
        gap = int(it.pop('gap', 0))
        dur = it.pop('duration', None)
        s = cur + gap
        if 'build' in it:
            if dur is None:
                lo, hi = _norm_range(it.get('frames'), sc)
                dur = int(math.ceil((hi - lo + 1 - int(it.get('offset', 0))) / float(it.get('speed', 1.0)) - _EPS))
            name, build = it.pop('name'), it.pop('build')
            layer = precomp(name, build, it.pop('rect', None), start=s, duration=int(dur), **it)
        elif 'sequence' in it:
            if dur is None:
                dur = _sequence_length(it)
            name, frames, rect = it.pop('name'), it.pop('sequence'), it.pop('rect')
            it.setdefault('hold', 'hide')
            layer = sequence.sequence_layer(name, frames, rect, start_frame=s, **it)
            core.visible(layer, max(s, sc.frame_start), s + int(dur) - 1)
        else:
            raise ValueError(f"series item needs 'build' (precomp) or 'sequence': {sorted(item)}")
        if int(dur) < 1:
            raise ValueError(f'series item {name!r}: duration must be >= 1')
        out.append((layer, s, int(dur)))
        cur = s + int(dur)
    return out
