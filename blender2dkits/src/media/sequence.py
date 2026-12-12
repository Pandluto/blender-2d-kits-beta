"""blender2dkits.sequence - image-sequence layers (and sequence-driven alpha/luma sources) on top of blender2dkits.core.

A sequence is a mapping position -> PNG path. Which position is shown on which scene frame is computed here in Python
(`timeline`) and written as constant keyframes, so the result is deterministic and survives save / reopen:

* numbered family (``band%03d.png`` or a list of files that differ only in one number): ONE Blender image datablock with
  ``source='SEQUENCE'``; the animated ``image_user.frame_offset`` selects the file number per scene frame (the same
  mechanism a production port used for its front-glass masks). Any number of files, positions may have gaps.
* arbitrary file names (explicit list / dict): one Image Texture per file and a keyed ``Index`` selector. Eevee limits the
  number of textures per shader, so this is capped at `MAX_FILES_UNNUMBERED` files.

Visibility is a keyed ``Show`` value multiplied into the alpha (hidden = alpha 0), so z order, opacity, blend, blur and
masks from other modules behave as for any core layer.
"""
from __future__ import annotations

import glob
import json
import os
import re
from pathlib import Path

import bpy

from . import core

MAX_FILES_UNNUMBERED = 12
HOLDS = ('last', 'loop', 'hide', 'pingpong')

__all__ = ['sequence_layer', 'sequence_alpha_layer', 'sequence_source', 'SeqSource', 'timeline', 'parse_frames',
           'MAX_FILES_UNNUMBERED']


# ---------------------------------------------------------------- frame spec

_PAT = re.compile(r'%0?(\d*)d|(#+)')


def _pattern_regex(pattern):
    """'dir/band%03d.png' or 'band####.png' -> compiled regex for the file name with one number group."""
    name = os.path.basename(pattern)
    m = _PAT.search(name)
    if not m:
        raise ValueError(f'frame pattern needs %0Nd or ### : {pattern!r}')
    return re.compile(re.escape(name[:m.start()]) + r'(\d+)' + re.escape(name[m.end():]) + '$')


def parse_frames(frames, numbers=None):
    """Normalise `frames` to ``(positions: {int: Path}, kind)``; kind 'numbered' or 'frame_map' / 'list'.

    frames: pattern string ``'dir/band%03d.png'`` (or ``(folder, 'band%03d.png')``) -> positions are the file numbers
            (every matching file; `numbers=(first, last)` restricts); a list of paths -> positions 0..n-1, or the
            file numbers when all names differ only in one number; a dict ``{position: path}`` -> as given (positions
            are scene frames when no other timing is set, see `sequence_layer`)."""
    if isinstance(frames, dict):
        pos = {int(k): Path(v) for k, v in frames.items()}
        kind = 'frame_map'
    elif isinstance(frames, (tuple, list)) and len(frames) == 2 and not isinstance(frames[0], (list, tuple)) \
            and isinstance(frames[1], str) and _PAT.search(frames[1]) and Path(str(frames[0])).is_dir():
        return parse_frames(str(Path(frames[0]) / frames[1]), numbers)
    elif isinstance(frames, (str, Path)):
        rx = _pattern_regex(str(frames))
        d = Path(frames).parent
        pos = {}
        for p in sorted(d.iterdir()):
            m = rx.match(p.name)
            if m:
                pos[int(m.group(1))] = p
        if numbers:
            pos = {k: v for k, v in pos.items() if numbers[0] <= k <= numbers[1]}
        if not pos:
            raise FileNotFoundError(f'no files match {frames}')
        return pos, 'numbered'
    else:
        paths = [Path(p) for p in frames]
        if not paths:
            raise ValueError('empty frame list')
        nums = _family_numbers(paths)
        if nums is not None:
            return dict(zip(nums, paths)), 'numbered'
        pos = dict(enumerate(paths))
        kind = 'list'
    for p in pos.values():
        if not p.is_file():
            raise FileNotFoundError(p)
    if not pos:
        raise ValueError('empty frame map')
    return pos, kind


def _family_numbers(paths, *, frame_map=False):
    """Recognise Blender's final filename number in one directory.
    Lists use unique positive positions. Frame maps can repeat files, include zero, and cross a padding boundary."""
    if len({p.parent for p in paths}) != 1:
        return None
    parts = []
    for p in paths:
        m = re.match(r'^(.*?)(\d+)(\D*)$', p.name)
        if not m:
            return None
        parts.append(m.groups())
    if len({(a, c) for a, _, c in parts}) != 1:
        return None
    nums = [int(b) for _, b, _ in parts]
    if frame_map:
        width = min(len(b) for _, b, _ in parts)
        return nums if all(b == str(n).zfill(width) for (_, b, _), n in zip(parts, nums)) else None
    if len({len(b) for _, b, _ in parts}) != 1:
        return None
    return nums if len(set(nums)) == len(nums) and min(nums) >= 1 else None


def timeline(positions, frames_range, start_frame=1, offset=0, hold='last', absolute=False):
    """Position shown on each scene frame: ``{scene_frame: position or None}`` (None = hidden).

    positions: iterable of defined positions (gaps are hidden).  absolute: positions are scene frames
    (p = f + offset, start_frame ignored); otherwise p = first + (f - start_frame) + offset where first = min(positions).
    Before the first position nothing is shown; after the last: hold 'last' keeps it, 'loop' wraps over
    first..last, 'hide' hides, 'pingpong' plays back to the first and forward again, forever, without repeating the
    endpoints (0 1 2 3 2 1 0 1 2 ...; a single position just holds)."""
    if hold not in HOLDS:
        raise ValueError(f'hold must be one of {HOLDS}')
    have = set(positions)
    lo, hi = min(have), max(have)
    out = {}
    for f in range(frames_range[0], frames_range[1] + 1):
        if not absolute and f < start_frame:
            out[f] = None
            continue
        p = f + offset if absolute else lo + (f - start_frame) + offset
        if p < lo:
            out[f] = None
            continue
        if p > hi:
            if hold == 'hide':
                out[f] = None
                continue
            if hold == 'last':
                p = hi
            elif hold == 'loop':
                p = lo + (p - lo) % (hi - lo + 1)
            else:                                    # pingpong; period 2*span, endpoints not repeated
                span = hi - lo
                if span == 0:
                    p = hi
                else:
                    r = (p - lo) % (2 * span)
                    p = lo + (r if r <= span else 2 * span - r)
        out[f] = p if p in have else None
    return out


# ---------------------------------------------------------------- source

class SeqSource:
    """Sockets of a sequence inside a material: `.color`, `.alpha` (already times Show), `.luma`, plus `.tree`."""

    def __init__(self, tree, color, alpha, luma, info):
        self.tree, self.color, self.alpha, self.luma, self.info = tree, color, alpha, luma, info

    def channel(self, which):
        """'alpha' | 'luma' | 'r' | 'g' | 'b' -> float socket (times Show)."""
        if which == 'alpha':
            return self.alpha
        if which == 'luma':
            return self.luma
        n = self.tree.nodes.new('ShaderNodeSeparateColor')
        n.label = f'channel {which}'
        self.tree.links.new(self.color, n.inputs[0])
        base = n.outputs['rgb'.index(which)]
        m = self.tree.nodes.new('ShaderNodeMath')
        m.operation = 'MULTIPLY'
        self.tree.links.new(base, m.inputs[0])
        self.tree.links.new(self._show, m.inputs[1])
        return m.outputs[0]


def sequence_source(m, frames, *, name='Sequence', numbers=None, start_frame=1, offset=0, hold='last',
                    frame_range=None, uv=None, interpolation='Linear', extension='CLIP', scene=None):
    """Build the sequence nodes in LayerMaterial `m` and return a `SeqSource` (colour, alpha, luma sockets).

    The caller wires them (``m.color = src.color; m.alpha = src.alpha``) or uses a channel as another layer's alpha.
    `frames`, `numbers`: see `parse_frames`. Timing: see `timeline`. frame_range: (first, last) scene frames to key
    (default: the scene's range). uv: UV socket (default: the material's UV)."""
    sc = scene or bpy.context.scene
    pos, kind = parse_frames(frames, numbers)
    rng = tuple(frame_range) if frame_range else (sc.frame_start, sc.frame_end)
    absolute = kind == 'frame_map'
    tl = timeline(pos, rng, start_frame, offset, hold, absolute)
    g, tree = m, m.tree
    uv = uv if uv is not None else m.uv()
    show = g.node('ShaderNodeValue', f'{name} Show')
    show.name = f'{name} Show'
    show.outputs[0].default_value = 1.0

    file_numbers = None
    if kind == 'frame_map' and len(pos) > MAX_FILES_UNNUMBERED:
        nums = _family_numbers(list(pos.values()), frame_map=True)
        if nums is not None:
            file_numbers = dict(zip(pos, nums))
    if kind == 'numbered' or file_numbers is not None:
        first_position = min(pos, key=file_numbers.get) if file_numbers is not None else min(pos)
        first = pos[first_position]
        img = bpy.data.images.load(str(first.resolve()), check_existing=False)
        img.name = name
        img.source = 'SEQUENCE'
        img.colorspace_settings.name = 'Non-Color'
        img.alpha_mode = 'CHANNEL_PACKED'
        n = g.node('ShaderNodeTexImage', name)
        n.name = f'{name} Tex'
        n.image = img
        n.extension, n.interpolation = extension, interpolation
        tree.links.new(uv, n.inputs[0])
        iu = n.image_user
        # Blender clamps (scene frame - frame_start + 1) to 1..duration BEFORE adding frame_offset, so the window
        # must cover the whole scene range; number shown = f - frame_start + 1 + frame_offset.
        iu.frame_start, iu.frame_duration, iu.use_auto_refresh, iu.use_cyclic = rng[0], rng[1] - rng[0] + 1, True, False
        color, alpha = n.outputs['Color'], n.outputs['Alpha']
        last_off = None
        for f, p in tl.items():
            position = first_position if p is None else p
            number = file_numbers[position] if file_numbers is not None else position
            off = number - (f - rng[0] + 1)
            if off != last_off:
                core.key(iu, 'frame_offset', off, f)
                last_off = off
    else:
        order = sorted(pos)
        paths = [pos[p] for p in order]
        indices = dict(zip(order, range(len(order))))
        if len(paths) > MAX_FILES_UNNUMBERED:
            paths = list(dict.fromkeys(paths))
            by_path = {path: i for i, path in enumerate(paths)}
            indices = {p: by_path[path] for p, path in pos.items()}
        if len(paths) > MAX_FILES_UNNUMBERED:
            raise ValueError(f'{len(paths)} files with free names; the limit is {MAX_FILES_UNNUMBERED} (Eevee texture '
                             'slots). Use one numbered family, e.g. frames=(folder, "F%04d.png"), numbers=(first, last).')
        idx = g.node('ShaderNodeValue', f'{name} Index')
        idx.name = f'{name} Index'
        color, alpha = (0.0, 0.0, 0.0, 1.0), 0.0
        for i, path in enumerate(paths):
            n = g.node('ShaderNodeTexImage', path.stem)
            n.image = core.load_image(path)
            n.extension, n.interpolation = extension, interpolation
            tree.links.new(uv, n.inputs[0])
            w = g.op('COMPARE', idx.outputs[0], float(i))
            tree.nodes[-1].inputs[2].default_value = 0.5
            for which, sock in (('c', n.outputs['Color']), ('a', n.outputs['Alpha'])):
                if which == 'c':
                    term = g.mix((0, 0, 0, 1), sock, w)
                    color = term if i == 0 else g.mix(color, term, 1.0, 'ADD')
                else:
                    term = g.op('MULTIPLY', sock, w)
                    alpha = term if i == 0 else g.op('ADD', alpha, term)
        last_i = None
        for f, p in tl.items():
            i = indices[p] if p is not None else -1
            if i != last_i:
                core.key(idx.outputs[0], 'default_value', float(i), f)
                last_i = i
    # Show: 1 where a frame is defined, else 0
    last_s = None
    for f, p in tl.items():
        s = 0.0 if p is None else 1.0
        if s != last_s:
            core.key(show.outputs[0], 'default_value', s, f)
            last_s = s
    shown = g.op('MULTIPLY', alpha, show.outputs[0], f'{name} alpha x Show')
    bw = g.node('ShaderNodeRGBToBW', f'{name} luma')
    tree.links.new(color, bw.inputs[0]) if not isinstance(color, tuple) else None
    luma = g.op('MULTIPLY', bw.outputs[0], show.outputs[0], f'{name} luma x Show')
    info = dict(kind=kind, files=len(pos), first=min(pos), last=max(pos), start_frame=start_frame, offset=offset,
                hold=hold, shown=[f for f, p in tl.items() if p is not None])
    src = SeqSource(tree, color, shown, luma, info)
    src._show = show.outputs[0]
    return src


# ---------------------------------------------------------------- layers

def _register(obj, m, src, z, opacity, blend, collection, blur, soft, kind='sequence'):
    obj['k2d_kind'] = kind
    obj['k2d_seq_info'] = json.dumps({k: v for k, v in src.info.items() if k != 'shown'})
    obj.data.materials.append(m.finish(opacity))
    core.register_layer(obj, z, blend, collection, blur, soft)
    pending = getattr(m, '_fx_pending', None)
    if pending:
        from . import fx
        fx.set(obj, pending)
    return core.Layer(obj, m)


def _plane(name, x, y, w, h, z):
    """Unit-UV rect plane, same geometry as core's image_layer (1 px = 0.01 BU, top-left origin)."""
    s = core.S
    mesh = bpy.data.meshes.new(name)
    hw, hh = w * s / 2, h * s / 2
    mesh.from_pydata([(-hw, -hh, 0), (hw, -hh, 0), (hw, hh, 0), (-hw, hh, 0)], [], [(0, 1, 2, 3)])
    uv = mesh.uv_layers.new(name='UVMap')
    for loop, co in zip(uv.data, [(0, 0), (1, 0), (1, 1), (0, 1)]):
        loop.uv = co
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    obj.location = ((x + w / 2) * s, -(y + h / 2) * s, z * core.LAYER_DZ)
    obj['k2d_origin'] = (w / 2, h / 2)
    return obj


def sequence_layer(name, frames, rect, z=1, *, start_frame=1, offset=0, hold='last', opacity=1.0, blend='normal',
                   blur=None, soft=None, numbers=None, effects=None, frame_range=None, extension='CLIP',
                   interpolation='Linear', collection=None):
    """Image-sequence plane: a normal core layer showing one PNG per scene frame.

    frames : pattern ``'dir/band%03d.png'`` / ``(folder, pattern)`` / list of paths / dict ``{position: path}``;
             `numbers=(first, last)` restricts a pattern. rect=(x, y, w, h) px, top-left origin.
    start_frame : scene frame on which the first position appears (nothing before it).
    offset      : positions skipped (+) or delayed (-): position = first + (frame - start_frame) + offset.
    hold        : after the last position: 'last' keeps it, 'loop' wraps, 'hide' hides, 'pingpong' bounces back and forth.
    Dict frames use scene frames as positions (position = frame + offset; start_frame is ignored), frames without an
    entry are hidden (gaps). Large maps sharing one numbered family use a single sequence texture.
    Positions missing from a numbered family are hidden too.
    Other parameters as `core.image_layer`. Returns a `core.Layer` with `.seq` (the `SeqSource`)."""
    x, y, w, h = rect
    m = core.LayerMaterial(name)
    src = sequence_source(m, frames, name=name, numbers=numbers, start_frame=start_frame, offset=offset, hold=hold,
                          frame_range=frame_range, interpolation=interpolation, extension=extension)
    m.color, m.alpha = src.color, src.alpha
    core._effects(m, effects)            # legacy (fn, params) tuples and fx effects
    layer = _register(_plane(name, x, y, w, h, z), m, src, z, opacity, blend, collection, blur, soft)
    layer.seq = src
    return layer


def sequence_alpha_layer(name, frames, rect, color, z=1, *, channel='luma', invert=False, start_frame=1, offset=0,
                         hold='last', opacity=1.0, blend='normal', blur=None, soft=None, numbers=None,
                         frame_range=None, extension='CLIP', interpolation='Linear', collection=None, effects=None):
    """Solid `color` whose alpha is a channel of a sequence (``'luma'``, ``'alpha'``, ``'r'``, ``'g'``, ``'b'``),
    times the colour's own alpha; `invert=True` uses 1 - channel. Hidden frames give alpha 0 either way.
    Same timing and layer parameters as `sequence_layer`."""
    x, y, w, h = rect
    c = core.rgba(color)
    m = core.LayerMaterial(name)
    src = sequence_source(m, frames, name=name, numbers=numbers, start_frame=start_frame, offset=offset, hold=hold,
                          frame_range=frame_range, interpolation=interpolation, extension=extension)
    a = src.channel(channel)
    if invert:
        a = m.op('MULTIPLY', m.op('SUBTRACT', 1.0, a), src._show)
    m.color = c[:3] + (1.0,)
    m.alpha = m.op('MULTIPLY', a, c[3])
    core._effects(m, effects)
    layer = _register(_plane(name, x, y, w, h, z), m, src, z, opacity, blend, collection, blur, soft)
    layer.seq = src
    return layer
