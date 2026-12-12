"""blender2dkits.readback - read the scene back as plain data, so an agent sees what is there before it changes anything.

    from blender2dkits import readback
    rows = readback.describe(sc)           # JSON-serialisable list of dicts in stacking order (back to front)
    print(readback.describe_text(sc))      # compact markdown table
    readback.diff(script_scene, 'tuned.blend')   # what a person changed by hand: [{'layer', 'path', 'before', 'after'}]
    readback.to_script(sc)                 # Python source that rebuilds the described values with public calls

One row per layer or group (groups carry ``"members"``, the same rows one level down). Empty fields are left out. Values are
read from the objects' custom properties, materials and fcurves, so a value a person changed by hand in Blender shows up too.
Field reference and an example: ``docs/reference/inspection/readback.md``.
"""
from __future__ import annotations

import json
import keyword
import math
import os
import re
import subprocess
import tempfile
from pathlib import Path

import bpy

from . import curves as _curves_library
from . import anim, core, fx

__all__ = ['describe', 'describe_text', 'diff', 'diff_text', 'to_script']

_S = core.S
_HIDE = ('hide_render', 'hide_viewport')
_MASK_DEFAULT = {'Expansion': 0.0, 'Feather': 0.0, 'Invert': 0.0, 'Opacity': 1.0, 'Smooth': 0.0, 'Offset X': 0.0, 'Offset Y': 0.0,
                 'Follow': 0.0}
_MASK_SKIP = ('Alpha', 'Rest X', 'Rest Y')
SOURCE_PROP = 'k2d_source'   # JSON dict a layer builder outside core writes; reported as row["source"] (see docs/reference/inspection/readback.md)
_KINDS = ('image', 'color', 'gradient', 'poly', 'ring', 'line', 'text', 'sequence', 'group', 'shader')
_NODE_PATH = re.compile(r'nodes\["(.+?)"\]\.(inputs|outputs)\[(\d+)\]\.default_value$')


# ---------------------------------------------------------------- small helpers

def _r(v):
    """Rounded float (4 decimals: Blender stores locations as float32, 4 decimals of a pixel hide that noise and survive a
    save / reopen unchanged)."""
    v = float(v)
    return 0.0 if v == 0 else round(v, 4)


def _frame(f):
    f = float(f)
    return int(f) if f == int(f) else _r(f)


def _vals(vs):
    return [_r(v) for v in vs]


def _name(c):
    """A curve (stored form, or from handles) -> CSS name, 'linear', 'step', or [x1, y1, x2, y2]."""
    spec = _curves_library._native_spec(c)
    if isinstance(spec, tuple):
        return {'name': spec[0], **spec[1]}
    if spec is not None:
        return spec
    if isinstance(c, str):
        return c
    c = tuple(float(v) for v in c)
    for nm, pre in (*anim.PRESETS.items(), *_curves_library.PRESETS.items()):
        if isinstance(pre, tuple) and all(abs(a - b) < 1e-3 for a, b in zip(c, pre)):
            return nm
    return [_r(v) for v in c]


def _from_handles(kp, nxt):
    """Invert the handle formula of `docs/reference/motion/anim.md` for the segment kp -> nxt (used when `k2d_anim_curves` has no entry)."""
    if kp.interpolation == 'CONSTANT':
        return 'step'
    if kp.interpolation == 'LINEAR':
        return 'linear'
    if kp.interpolation != 'BEZIER':
        return _curves_library._read_native(kp) or kp.interpolation.lower()
    if kp.handle_right_type != 'FREE' or nxt.handle_left_type != 'FREE':
        return 'bezier'                            # Blender's own automatic handles, not a CSS curve
    f0, v0 = kp.co
    f1, v1 = nxt.co
    dx, dv = f1 - f0, v1 - v0
    if abs(dx) < 1e-9 or abs(dv) < 1e-9:
        return 'linear'
    c = ((kp.handle_right[0] - f0) / dx, (kp.handle_right[1] - v0) / dv,
         (nxt.handle_left[0] - f0) / dx, (nxt.handle_left[1] - v0) / dv)
    return 'linear' if all(abs(a - b) < 1e-4 for a, b in zip(c, (0, 0, 1, 1))) else _name(c)


_UNSET = object()


def _action_fcurves(action, slot=_UNSET):
    """Yield F-curves from a Blender 5.x layered Action (respecting `slot` when given) or legacy `action.fcurves`."""
    if action is None:
        return
    layers = getattr(action, 'layers', None)
    if layers:
        if slot is None and hasattr(action, 'slots'):
            return
        seen = set()
        for layer in layers:
            for strip in getattr(layer, 'strips', ()):
                bags = []
                if slot is not _UNSET and slot is not None and hasattr(strip, 'channelbag'):
                    bag = strip.channelbag(slot)
                    if bag is not None:
                        bags.append(bag)
                elif slot is _UNSET or not hasattr(action, 'slots'):
                    bags.extend(getattr(strip, 'channelbags', ()))
                for bag in bags:
                    for fc in bag.fcurves:
                        ptr = fc.as_pointer() if hasattr(fc, 'as_pointer') else id(fc)
                        if ptr not in seen:
                            seen.add(ptr)
                            yield fc
        if slot is not _UNSET or hasattr(action, 'slots'):
            return
    for fc in getattr(action, 'fcurves', ()):
        yield fc


def _anim_fcurves(idb):
    ad = getattr(idb, 'animation_data', None)
    if ad and ad.action:
        slot = getattr(ad, 'action_slot', _UNSET) if hasattr(ad, 'action_slot') else _UNSET
        yield from _action_fcurves(ad.action, slot)


def _group_fcurves(idb):
    """{data_path: [fcurves sorted by array index]} of the keyed (not driven) properties of an ID."""
    out = {}
    for fc in _anim_fcurves(idb):
        if fc.keyframe_points:
            out.setdefault(fc.data_path, []).append(fc)
    for fcs in out.values():
        fcs.sort(key=lambda f: f.array_index)
    return out


def _keys(idb, fcs, conv=None):
    """``{"frames": [...], "values": [...], "curves": [...]}`` of one property (`fcs` = its component fcurves).
    `conv(list of component values) -> value` (default: the scalar, or the list for arrays). curves[i] is the easing of the
    segment frames[i] -> frames[i + 1] (so it has one entry less than frames), read from `k2d_anim_curves` or inverted from the
    key handles."""
    kps = sorted(fcs[0].keyframe_points, key=lambda k: k.co[0])
    frames = [k.co[0] for k in kps]
    values = []
    for f in frames:
        comp = [_eval_raw(fc, f) for fc in fcs]
        v = conv(comp) if conv else (comp[0] if len(comp) == 1 else comp)
        values.append(_r(v) if not isinstance(v, (list, tuple)) else _vals(v))
    store = {}
    try:
        store = json.loads(idb.get('k2d_anim_curves', '{}')).get(fcs[0].data_path, {})
    except (ValueError, AttributeError):
        pass
    curves = []
    others = [sorted(fc.keyframe_points, key=lambda k: k.co[0]) for fc in fcs]
    for i, (kp, nxt) in enumerate(zip(kps, kps[1:])):
        c = store.get(anim._fkey(kp.co[0]))
        live = _curves_library._read_native(kp)
        if live is not None:
            c = live
        elif _curves_library._native_spec(c) is not None:
            c = None
        if c is None:                              # first component that actually moves in this segment
            c = 'linear'
            for ks in others:
                if i + 1 < len(ks) and (kp.interpolation != 'BEZIER' or abs(ks[i + 1].co[1] - ks[i].co[1]) > 1e-9):
                    c = _from_handles(ks[i], ks[i + 1])
                    break
        curves.append(_name(c))
    out = {'frames': [_frame(f) for f in frames], 'values': values, 'curves': curves}
    mods = _modifiers(fcs)
    if mods:
        out['modifiers'] = mods
    return out


def _eval_raw(fc, f):
    """The key's own value at `f`: STEPPED modifiers (motionfx.posterize_time) are muted while evaluating, so a key off the
    step grid is reported as keyed, not as the held value (the modifier itself is listed in `modifiers`)."""
    ms = [m for m in fc.modifiers if m.type == 'STEPPED' and not m.mute]
    for m in ms:
        m.mute = True
    try:
        return fc.evaluate(f)
    finally:
        for m in ms:
            m.mute = False


_MOD_SKIP = {'rna_type', 'type', 'show_expanded', 'active', 'is_valid', 'name'}


def _modifiers(fcs):
    """F-curve modifiers (Noise = anim.wiggle, Cycles = anim.loop, Limits, ...) of a property's component fcurves:
    ``[{'index': array index, 'type': 'NOISE', <its plain settings>}]``; [] when none."""
    out = []
    for fc in fcs:
        for m in fc.modifiers:
            d = {'index': fc.array_index, 'type': m.type}
            for p in m.bl_rna.properties:
                if p.identifier in _MOD_SKIP or p.type not in ('BOOLEAN', 'INT', 'FLOAT', 'ENUM') or getattr(p, 'is_array', False):
                    continue
                v = getattr(m, p.identifier)
                d[p.identifier] = _r(v) if isinstance(v, float) else v
            out.append(d)
    return out


def _constraints(o, owner):
    """Constraints on a layer / its pivot (anim.follow_path's ``k2d_follow``, key_skew's ``k2d_skew``, user ones):
    ``[{'owner', 'name', 'type', 'target', 'influence', ...}]``."""
    out = []
    for c in o.constraints:
        d = {'owner': owner, 'name': c.name, 'type': c.type, 'influence': _r(c.influence)}
        tgt = getattr(c, 'target', None)
        if tgt is not None:
            d['target'] = tgt.name
        if c.mute:
            d['mute'] = True
        if c.type == 'FOLLOW_PATH':
            d.update(follow=bool(c.use_curve_follow), forward=c.forward_axis, offset=_r(c.offset))
            path = getattr(getattr(tgt, 'data', None), 'eval_time', None) if tgt is not None else None
            if path is not None:
                ets = _group_fcurves(tgt.data).get('eval_time')
                d['eval_time'] = _keys(tgt.data, ets) if ets else _r(path)
        out.append(d)
    return out


def _nla(o, label_of=None):
    """NLA tracks of an object (comp.precomp's native time remap): ``[{'track', 'strips': [{'action', 'start', 'end',
    'action_start', 'action_end', 'scale', 'repeat', 'reversed', 'blend', 'extrapolation', 'keys'}]}]``. `keys` are the
    strip action's keys in ACTION time (the strip maps them onto the scene)."""
    ad = getattr(o, 'animation_data', None)
    if not ad or not ad.nla_tracks:
        return []
    out = []
    for t in ad.nla_tracks:
        strips = []
        for s in t.strips:
            e = {'action': s.action.name if s.action else None, 'start': _r(s.frame_start), 'end': _r(s.frame_end),
                 'action_start': _r(s.action_frame_start), 'action_end': _r(s.action_frame_end), 'scale': _r(s.scale),
                 'repeat': _r(s.repeat), 'reversed': bool(s.use_reverse), 'blend': s.blend_type,
                 'extrapolation': s.extrapolation}
            if s.mute:
                e['mute'] = True
            if s.action:
                groups = {}
                for fc in core._fcurves(s.action):
                    if fc.keyframe_points:
                        groups.setdefault(fc.data_path, []).append(fc)
                ks = []
                for path, fcs in sorted(groups.items()):
                    fcs.sort(key=lambda f: f.array_index)
                    spec = label_of(path) if label_of else None
                    ks.append({'path': spec[0] if spec else path, **_keys(o, fcs, spec[1] if spec else None)})
                if ks:
                    e['keys'] = ks
            strips.append(e)
        out.append({'track': t.name, **({'mute': True} if t.mute else {}), 'strips': strips})
    return out


def _is_keys(v):
    return isinstance(v, dict) and 'frames' in v


# ---------------------------------------------------------------- one layer

def _material(o):
    mats = getattr(getattr(o, 'data', None), 'materials', None)
    return mats[0] if mats else None


def _kind(o, mat):
    k = o.get('k2d_kind')
    if k not in _KINDS and not (isinstance(k, str) and k and SOURCE_PROP in o):   # a new source kind declares itself
        k = None
    if mat is not None:
        for n in mat.node_tree.nodes:
            if n.bl_idname == 'ShaderNodeGroup' and n.node_tree and n.node_tree.name.startswith('blender2dkits.mask_marks.'):
                return 'marks'
    if k:
        return k
    if core._is_group(o):
        return 'group'
    if mat is None:
        return 'layer'
    nodes = mat.node_tree.nodes
    for n in nodes:
        if n.bl_idname == 'ShaderNodeGroup' and n.node_tree:
            if n.node_tree.name == 'blender2dkits.stroke_ring':
                return 'ring'
            if n.node_tree.name == 'blender2dkits.stroke_line':
                return 'line'
    if any(n.bl_idname == 'ShaderNodeTexImage' for n in nodes):
        return 'image'
    if any(n.bl_idname == 'ShaderNodeValToRGB' for n in nodes):
        return 'gradient'
    origin = o.get('k2d_origin')
    if origin is not None and abs(origin[0]) < 1e-9 and abs(origin[1]) < 1e-9:
        return 'poly'
    return 'color'


def _location_at(o, frame):
    loc = [o.location.x, o.location.y, o.location.z]
    for fc in _anim_fcurves(o):
        if fc.data_path == 'location' and fc.array_index < 3 and fc.keyframe_points:
            loc[fc.array_index] = fc.evaluate(frame)
    return loc


def _own_rect(o, frame):
    """[x, y, w, h] frame px of the layer's own geometry (mesh bounding box at `frame`; rig, parallax and group transforms
    are not applied), or None for objects without a mesh."""
    if o.type != 'MESH' or not o.data.vertices:
        return None
    lx, ly, _ = _location_at(o, frame)
    xs = [(lx + v.co.x) / _S for v in o.data.vertices]
    ys = [-(ly + v.co.y) / _S for v in o.data.vertices]
    r = [min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)]
    mat = _material(o)
    if o.get('k2d_kind') == 'poly' and mat is not None and any(
            n.bl_idname == 'ShaderNodeGroup' and n.node_tree and n.node_tree.name.startswith('blender2dkits.mask_polygon.')
            for n in mat.node_tree.nodes):
        r = [r[0] + 3, r[1] + 3, r[2] - 6, r[3] - 6]          # anti-aliased poly layer: the mesh is the bounding box grown by 3 px
    return r


def _union(rects):
    rects = [r for r in rects if r]
    if not rects:
        return None
    x0, y0 = min(r[0] for r in rects), min(r[1] for r in rects)
    x1, y1 = max(r[0] + r[2] for r in rects), max(r[1] + r[3] for r in rects)
    return [x0, y0, x1 - x0, y1 - y0]


def _show(o, sc):
    """Inclusive frame runs [[first, last], ...] on which the layer is shown (render toggle), or None when always shown."""
    fcs = [fc for fc in _anim_fcurves(o) if fc.data_path == 'hide_render' and fc.keyframe_points]
    if not fcs:
        return [] if o.hide_render else None
    fc = fcs[0]
    runs = []
    for f in range(sc.frame_start, sc.frame_end + 1):
        if fc.evaluate(f) < 0.5:
            if runs and runs[-1][1] == f - 1:
                runs[-1][1] = f
            else:
                runs.append([f, f])
    return None if runs == [[sc.frame_start, sc.frame_end]] else runs


def _merge_runs(runs):
    """Merge overlapping or contiguous integer [first, last] runs into sorted disjoint inclusive runs."""
    pts = sorted((int(a), int(b)) for a, b in runs if int(b) >= int(a))
    if not pts:
        return []
    merged = [list(pts[0])]
    for a, b in pts[1:]:
        if a <= merged[-1][1] + 1:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    return merged


def _visible_runs(o, sc, _seen=None):
    """Resolved inclusive visible frame runs [[first, last], ...] for a layer, group, `.xform`/`.parallax` empty, or object."""
    _seen = set() if _seen is None else _seen
    if o.name in _seen:
        return []
    _seen.add(o.name)
    full = [[int(sc.frame_start), int(sc.frame_end)]]
    # Rig / parallax helper empties inherit visibility from the layer(s) or group(s) they drive.
    owners = [m for m in sc.objects
              if m.get(core.RIG_PROP) == o.name or m.get(core.PARALLAX_PROP) == o.name]
    if owners:
        all_runs = []
        for owner in owners:
            all_runs.extend(_visible_runs(owner, sc, _seen))
        return _merge_runs(all_runs)
    # Groups have no geometry of their own; derive visibility from their members unless explicitly keyed on the group.
    if core._is_group(o):
        own_fcs = [fc for fc in _anim_fcurves(o) if fc.data_path == 'hide_render' and fc.keyframe_points]
        if not own_fcs and not o.hide_render:
            members = [m for m in sc.objects if m.get('k2d_group') == o.name]
            if members:
                all_runs = []
                for m in members:
                    all_runs.extend(_visible_runs(m, sc, _seen))
                return _merge_runs(all_runs)
    shown = _show(o, sc)
    return full if shown is None else shown


def _friendly(path, tree):
    """`nodes["Stroke"].inputs[3].default_value` -> 'Stroke.Width' (the raw path when the node is gone)."""
    m = _NODE_PATH.match(path)
    if not m:
        return path
    n = tree.nodes.get(m.group(1))
    if n is None:
        return path
    socks = n.inputs if m.group(2) == 'inputs' else n.outputs
    i = int(m.group(3))
    return f'{n.name}.{socks[i].name}' if i < len(socks) else path


def _masks(mat, tree_keys, used):
    from . import mask
    out = []
    for n in mat.node_tree.nodes:
        if not mask._is_mask_node(n):
            continue
        kind = n.node_tree.name[len('blender2dkits.mask_'):].split('.')[0]
        row = {'kind': kind, 'mode': n.get('k2d_mask_mode', 'intersect')}
        params = {}
        for i, s in enumerate(n.inputs):
            if s.name in _MASK_SKIP:
                continue
            path = f'nodes["{n.name}"].inputs[{i}].default_value'
            keyed = tree_keys.get(path)
            if keyed:
                params[s.name] = _keys(mat.node_tree, keyed)
                used.add(path)
                continue
            v = s.default_value
            if s.name in _MASK_DEFAULT and abs(v - _MASK_DEFAULT[s.name]) < 1e-9:
                continue
            params[s.name] = bool(v) if s.name in ('Invert', 'Follow') else _r(v)
        if params:
            row['params'] = params
        img = next((t.image.name for t in n.node_tree.nodes if t.bl_idname == 'ShaderNodeTexImage' and t.image), None)
        if img:
            row['source'] = img
        out.append(row)
    return out


def _effects(o):
    try:
        rows = fx.stack(o)
    except ValueError:                                     # a custom effect that is not registered in this session
        rows = [{'id': r['id'], 'stage': '?', 'params': r['params']} for r in json.loads(o.get(fx.PROP, '[]'))]
    groups = _group_fcurves(o)
    out = []
    for i, r in enumerate(rows):
        params = {}
        for k, v in r['params'].items():
            fcs = groups.get(f'["{fx._pname(i, k)}"]')
            params[k] = _keys(o, fcs) if fcs else _pval(v)   # a colour = [r, g, b, a]; data params pass through
        out.append({'id': r['id'], 'stage': r['stage'], 'params': params})
    return out


def _pval(v):
    """A static effect parameter as plain JSON: numbers rounded, lists / dicts walked, strings and None kept."""
    if isinstance(v, bool) or v is None or isinstance(v, str):
        return v
    if isinstance(v, (int, float)):
        return _r(v)
    if isinstance(v, dict):
        return {str(k): _pval(x) for k, x in v.items()}
    if isinstance(v, (tuple, list)):
        return [_pval(x) for x in v]
    try:
        return _r(v)
    except (TypeError, ValueError):
        try:
            return [_pval(x) for x in v]                    # IDPropertyArray and other sequences
        except TypeError:
            return str(v)


def _conv_for(o, path, own_pivot):
    """(label, conv) for an object-level keyed property, or None to skip it."""
    ox, oy = o.get('k2d_origin', (0.0, 0.0)) if not own_pivot else (0.0, 0.0)
    if path in _HIDE:
        return None
    if own_pivot:
        if path == 'location':
            return 'rig.position', lambda c: [c[0] / _S, -c[1] / _S]
        if path == 'rotation_euler':
            return 'rig.rotation', lambda c: -math.degrees(c[2])
        if path == 'scale':
            return 'rig.scale', lambda c: [c[0], c[1]]
        return f'rig.{path}', None
    if path == 'location':
        return 'position', lambda c: [c[0] / _S - ox, -c[1] / _S - oy]
    m = _GN_INPUT.match(path)
    if m:                                         # a keyed Geometry Nodes modifier input (particles): '<modifier>.<input name>'
        md = o.modifiers.get(m.group(1))
        ng = getattr(md, 'node_group', None)
        if ng is not None:
            for it in ng.interface.items_tree:
                if getattr(it, 'identifier', None) == m.group(2):
                    return f'{m.group(1)}.{it.name}', None
    return path, None


_GN_INPUT = re.compile(r'^modifiers\["([^"]+)"\]\.properties\.inputs\["([^"]+)"\]')


def _row(o, sc, children, rect_of):
    mat = _material(o)
    is_group = core._is_group(o)
    kind = _kind(o, mat)
    row = {'name': o.name, 'kind': kind, 'z': _frame(o['k2d_z'])}
    members = [_row(m, sc, children, rect_of) for m in children.get(o.name, [])] if is_group else []
    rect = rect_of(o)
    if rect:
        row['rect'] = _vals(rect)
    row['blend'] = core.norm_blend(o.get('k2d_blend', 'normal'))
    obj_fcs = _group_fcurves(o)
    tree_fcs = _group_fcurves(mat.node_tree) if mat is not None else {}
    used_obj, used_tree = set(_HIDE), set()

    # opacity
    if is_group:
        key = f'["{core.OPACITY_PROP}"]'
        row['opacity'] = _keys(o, obj_fcs[key]) if key in obj_fcs else _r(o.get(core.OPACITY_PROP, 1.0))
        used_obj.add(key)
    elif mat is not None and 'Opacity' in mat.node_tree.nodes:
        opa = mat.node_tree.nodes['Opacity']
        path = 'nodes["Opacity"].inputs[1].default_value'
        row['opacity'] = _keys(mat.node_tree, tree_fcs[path]) if path in tree_fcs else _r(opa.inputs[1].default_value)
        used_tree.add(path)

    shown = _show(o, sc)
    if shown is not None:
        row['show'] = shown

    # blur / soft / pixelate
    blur, soft = core.layer_blur(o)
    skey = f'["{core.SIGMA_PROP}"]'
    if skey in obj_fcs:
        row['blur'] = _keys(o, obj_fcs[skey])
        used_obj.add(skey)
    elif blur is not None:
        row['blur'] = _vals(blur)
    if soft is not None:
        row['soft'] = _vals(soft)
    pix = core.layer_pixelate(o)
    if pix is not None:
        row['pixelate'] = list(pix)

    # effects
    if fx.PROP in o:
        row['effects'] = _effects(o)
    for k in o.keys():
        if k.startswith(fx.PROP + '_'):
            used_obj.add(f'["{k}"]')

    # masks
    if mat is not None:
        masks = _masks(mat, tree_fcs, used_tree)
        if masks:
            row['masks'] = masks

    # matte
    if o.get('k2d_matte'):
        row['matte'] = {'source': o['k2d_matte'], 'mode': o.get('k2d_matte_mode', 'alpha'),
                        'show_source': bool(o.get('k2d_matte_show', False))}
    if o.get('k2d_group'):
        row['group'] = o['k2d_group']

    # rig, parallax
    pivot = bpy.data.objects.get(o.get(core.RIG_PROP, '')) if o.get(core.RIG_PROP) else None
    if pivot is not None:
        row['rig'] = {'anchor': _vals(pivot['k2d_anim_anchor'])}
    pi = anim.parallax_info(o)
    if pi:
        row['parallax'] = {'factor': _r(pi['factor']), 'center': _vals(pi['center']),
                           'keys': [[_frame(k[0]), _r(k[1]), _r(k[2]), _r(k[3]), _name(k[4])] for k in pi['keys']]}
    else:
        from . import shared_motion as _motion
        mi = _motion.info(o)
        if mi:
            m = mi['motion']
            row['motion'] = {'gain': _vals(mi['gain']), 'center': _vals(mi['center']), 'frames': [_frame(f) for f in m.frames],
                             'values': [_vals(v) for v in m.values.tolist()]}

    # text, sequence
    if kind == 'text':
        g = lambda k, d=None: o.get('k2d_text_' + k, d)
        t = {'text': str(g('text', '')), 'font': str(g('font', '')), 'size_px': _r(g('size_px', 0)),
             'engine': str(g('engine', 'raster')), 'x': _r(g('x', 0)), 'y': _r(g('y', 0)), 'color': str(g('color', ''))}
        if str(g('align', 'left')) != 'left':
            t['align'] = str(g('align'))
        if g('tracking', 0):
            t['tracking'] = _r(g('tracking'))
        for k in ('body', 'reveal'):
            if g(k, ''):
                t[k] = json.loads(g(k))
        row['text'] = t
    if o.get('k2d_seq_info'):
        row['sequence'] = json.loads(o['k2d_seq_info'])
    if o.get(SOURCE_PROP):
        try:
            row['source'] = json.loads(o[SOURCE_PROP])
        except (TypeError, ValueError):
            row['source'] = str(o[SOURCE_PROP])

    # every other keyed property
    keys = []
    for path, fcs in obj_fcs.items():
        if path in used_obj:
            continue
        spec = _conv_for(o, path, False)
        if spec:
            keys.append({'path': spec[0], **_keys(o, fcs, spec[1])})
    if pivot is not None:
        for path, fcs in _group_fcurves(pivot).items():
            label, conv = _conv_for(pivot, path, True)
            keys.append({'path': label, **_keys(pivot, fcs, conv)})
    for path, fcs in tree_fcs.items():
        if path not in used_tree and kind not in ('sequence', 'video', 'grain', 'glsl', 'gltf', 'precomp'):   # timing nodes are described by `sequence` / `source`
            keys.append({'path': _friendly(path, mat.node_tree), **_keys(mat.node_tree, fcs)})
    if keys:
        row['keys'] = keys
    cons = _constraints(o, 'layer') + (_constraints(pivot, 'rig') if pivot is not None else [])
    if cons:
        row['constraints'] = cons
    nla = _nla(o, lambda p: _conv_for(o, p, False))
    if pivot is not None:
        nla += [dict(t, owner='rig') for t in _nla(pivot, lambda p: _conv_for(pivot, p, True))]
    if nla:
        row['nla'] = nla
    if o.get('k2d_anim_procs'):
        try:
            row['procs'] = json.loads(o['k2d_anim_procs'])
        except (TypeError, ValueError):
            pass
    if members:
        row['members'] = members
    return row


def describe(scene=None):
    """The scene's layers as a JSON-serialisable list of dicts, in stacking order (back to front, by z then name); a group row
    carries ``"members"`` (the same kind of rows, in stacking order inside the group). See ``docs/reference/inspection/readback.md`` for the fields."""
    sc = scene or bpy.context.scene
    objs = sorted((o for o in sc.objects if 'k2d_z' in o), key=lambda o: (o['k2d_z'], o.name))
    by_name = {o.name: o for o in objs}
    children = {}
    for o in objs:
        g = o.get('k2d_group')
        children.setdefault(g if g in by_name else None, []).append(o)

    def rect_of(o):                               # a group's rect is the union of its members'
        if core._is_group(o):
            return _union([rect_of(m) for m in children.get(o.name, [])])
        return _own_rect(o, sc.frame_start)

    return [_row(o, sc, children, rect_of) for o in children.get(None, [])]


# ---------------------------------------------------------------- text table

def _g(v):
    return f'{v:g}' if isinstance(v, float) else str(v)


def _val(v):
    if _is_keys(v):
        return f"keyed({len(v['frames'])})"
    if isinstance(v, list):
        return ','.join(_g(x) for x in v)
    return _g(v)


def _runs(runs):
    return ','.join(f'{a}' if a == b else f'{a}-{b}' for a, b in runs) or 'never'


def _flat(rows, prefix=''):
    for r in rows:
        yield prefix + r['name'], r
        yield from _flat(r.get('members', []), prefix + r['name'] + '/')


def describe_text(scene=None):
    """`describe` as a compact markdown table: name (group members as ``group/name``), kind, z, rect, blend, opacity, effects, notes
    (blur / soft / pixelate, masks, matte, rig, parallax, show, text, sequence, other keys)."""
    lines = ['| name | kind | z | rect | blend | opacity | effects | notes |', '|---|---|---|---|---|---|---|---|']
    for path, r in _flat(describe(scene)):
        eff = ' '.join(f"{e['id']}({','.join(_val(v) for v in e['params'].values())})" for e in r.get('effects', []))
        notes = []
        for k in ('blur', 'soft', 'pixelate'):
            if k in r:
                notes.append(f'{k} {_val(r[k])}')
        for m in r.get('masks', []):
            notes.append(f"mask {m['kind']}" + ('' if m['mode'] == 'intersect' else f"({m['mode']})"))
        if 'matte' in r:
            notes.append(f"matte {r['matte']['source']} {r['matte']['mode']}")
        if 'rig' in r:
            notes.append('rig@' + _val(r['rig']['anchor']))
        if 'parallax' in r:
            notes.append(f"parallax f={_g(r['parallax']['factor'])}")
        if 'motion' in r:
            notes.append('motion gain=' + '/'.join(_g(x) for x in r['motion']['gain']))
        if 'show' in r:
            notes.append('show ' + _runs(r['show']))
        if 'text' in r:
            t = r['text']
            notes.append(f"{t['text']!r} {t['font']} {_g(t['size_px'])}px {t['engine']}")
        if 'sequence' in r:
            notes.append('seq ' + ' '.join(f'{k}={_g(v)}' for k, v in r['sequence'].items() if k in ('kind', 'files', 'hold')))
        if isinstance(r.get('source'), dict):
            sc_ = [f'{k}={_g(v)}' for k, v in r['source'].items() if isinstance(v, (int, float, str)) and not isinstance(v, bool)]
            notes.append('source ' + ' '.join(sc_[:6]))
        if 'keys' in r:
            notes.append('keys ' + ','.join(k['path'] + ''.join(f"~{m['type'].lower()}" for m in k.get('modifiers', []))
                                            for k in r['keys']))
        for c in r.get('constraints', []):
            notes.append(f"con {c['type'].lower()}" + (f"->{c['target']}" if 'target' in c else ''))
        if 'nla' in r:
            notes.append(f"nla {sum(len(t['strips']) for t in r['nla'])} strip(s)")
        rect = ','.join(_g(round(v, 2)) for v in r['rect']) if 'rect' in r else ''
        op = _val(r['opacity']) if 'opacity' in r else ''
        lines.append(f"| {path} | {r['kind']} | {_g(r['z'])} | {rect} | {r['blend']} | {op} | {eff} | {'; '.join(notes)} |")
    return '\n'.join(lines)


# ================================================================ diff

_OPS = ('changed', 'added', 'removed')


def _describe_blend(path):
    """`describe` of the active scene of a .blend file, read by a separate background Blender (this session is untouched)."""
    pkg = (__package__ or 'blender2dkits').split('.')[0]
    root = Path(__file__).resolve().parents[3]
    fd, out = tempfile.mkstemp(suffix='.json')
    os.close(fd)
    code = (f"import sys, json; sys.path.insert(0, {str(root)!r}); import bpy; from {pkg} import readback; "
            f"open({out!r}, 'w', encoding='utf-8').write(json.dumps(readback.describe(bpy.context.scene)))")
    cmd = [bpy.app.binary_path, '-b', '--factory-startup', '--python-exit-code', '1', str(path), '--python-expr', code]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(f'could not read {path} in a background Blender (exit {r.returncode}):\n'
                               + (r.stdout or '')[-800:] + (r.stderr or '')[-400:])
        return json.loads(Path(out).read_text(encoding='utf-8'))
    finally:
        try:
            os.remove(out)
        except OSError:
            pass


def _as_rows(x):
    """A scene, a .blend path, a .json path / JSON text, a `describe` row list, or None (the current scene) -> row list."""
    if x is None:
        return describe(None)
    if isinstance(x, bpy.types.Scene):
        return describe(x)
    if isinstance(x, (list, tuple)):
        return list(x)
    if isinstance(x, (str, os.PathLike)):
        s = os.fspath(x)
        if s.lstrip().startswith('['):
            return json.loads(s)
        suf = Path(s).suffix.lower()
        if suf == '.json':
            return json.loads(Path(s).read_text(encoding='utf-8'))
        if suf == '.blend':
            return _describe_blend(s)
    raise TypeError(f'readback: expected a scene, a .blend / .json path, or describe() rows, got {x!r}')


def _flat_layers(rows, out=None):
    """{name: row without its members} for every layer and group (nested members included, in stacking order). A group's
    `rect` is derived from its members, so it is left out (the member that moved is reported on its own)."""
    out = {} if out is None else out
    for r in rows:
        own = {k: v for k, v in r.items() if k != 'members'}
        if 'members' in r:
            own.pop('rect', None)
        out[r['name']] = own
        _flat_layers(r.get('members', []), out)
    return out


def _same(a, b, tol):
    if isinstance(a, bool) or isinstance(b, bool):
        return a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(a - b) <= tol
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(_same(x, y, tol) for x, y in zip(a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_same(a[k], b[k], tol) for k in a)
    return a == b


def _join(path, k):
    return f'{path}.{k}' if path else str(k)


def _change(layer, path, before, after, op='changed', note=None):
    c = {'layer': layer, 'path': path, 'before': before, 'after': after, 'op': op}
    if note:
        c['note'] = note
    return c


def _cmp_map(layer, path, a, b, out, tol, fmt):
    """Compare two {label: value} maps: shared labels recurse, others are added / removed fields."""
    for k in list(a) + [k for k in b if k not in a]:
        p = fmt(k)
        if k in a and k in b:
            _cmp(layer, p, a[k], b[k], out, tol)
        elif k in a:
            out.append(_change(layer, p, a[k], None, 'removed'))
        else:
            out.append(_change(layer, p, None, b[k], 'added'))


def _cmp(layer, path, a, b, out, tol):
    if _same(a, b, tol):
        return
    if _is_keys(a) and _is_keys(b):
        if _same(a['frames'], b['frames'], tol):
            for field in ('values', 'curves'):
                for i, (x, y) in enumerate(zip(a[field], b[field])):
                    if not _same(x, y, tol):
                        out.append(_change(layer, f'{path}.{field}[{i}]', x, y))
        else:
            fa, fb = a['frames'], b['frames']
            add = [f for f in fb if not any(_same(f, g, tol) for g in fa)]
            rem = [f for f in fa if not any(_same(f, g, tol) for g in fb)]
            out.append(_change(layer, path, a, b, note=f'keys added at {add}, removed at {rem}'))
        return
    if isinstance(a, dict) and isinstance(b, dict):
        _cmp_map(layer, path, a, b, out, tol, lambda k: _join(path, k))
        return
    if isinstance(a, list) and isinstance(b, list) and a and b and all(isinstance(x, dict) for x in a + b):
        if all('path' in x for x in a + b):                       # `keys`: matched by their path label
            _cmp_map(layer, path, {x['path']: x for x in a}, {x['path']: x for x in b}, out, tol, lambda k: f'{path}[{k}]')
        else:                                                      # effects, masks: by position
            _cmp_map(layer, path, dict(enumerate(a)), dict(enumerate(b)), out, tol, lambda k: f'{path}[{k}]')
        return
    out.append(_change(layer, path, a, b))


def diff(a, b=None, tol=5e-5):
    """What changed between two states of a scene, as a list of ``{"layer", "path", "before", "after", "op"}``.

    `a`, `b`: a scene, a .blend path (read by a background Blender), a .json path or JSON text of `describe` rows, or the rows
    themselves; ``b=None`` = the current scene. Layers are matched by name (group members too; a group's derived `rect` is not
    compared). ``op`` is ``"changed"``, ``"added"`` or ``"removed"``; an added / removed layer has ``path == ""`` and its row
    in ``after`` / ``before``; an added / removed field has ``None`` on the missing side. Paths follow the row: ``opacity``,
    ``blend``, ``effects[1].params.amount``, ``masks[0].params.Feather``, ``keys[position].values[2]`` (``keys[...]`` is
    matched by the key's own path; numeric vectors such as ``rect`` or a position value are compared whole). Two keyed values
    with the same frames report each changed ``values[i]`` / ``curves[i]``; with different frames one change at the keyed
    value itself carries a ``note`` naming the frames added / removed. Numbers closer than `tol` are equal (rows are rounded
    to 4 decimals). Typical use: ``readback.diff(script_scene, "tuned.blend")`` shows exactly what a person tuned by hand."""
    fa, fb = _flat_layers(_as_rows(a)), _flat_layers(_as_rows(b))
    out = []
    for name, ra in fa.items():
        if name not in fb:
            out.append(_change(name, '', ra, None, 'removed'))
        else:
            _cmp_map(name, '', ra, fb[name], out, tol, str)
    for name, rb in fb.items():
        if name not in fa:
            out.append(_change(name, '', None, rb, 'added'))
    return out


def _compact(v):
    if isinstance(v, float):
        return f'{v:g}'
    if isinstance(v, (list, tuple)):
        return '[' + ','.join(_compact(x) for x in v) + ']'
    if isinstance(v, dict):
        return '{' + ','.join(f'{json.dumps(k)}:{_compact(x)}' for k, x in v.items()) + '}'
    return json.dumps(v, ensure_ascii=False)


def _fmt(v, width=48):
    if v is None:
        return '-'
    s = _compact(v).replace('|', '/')
    return s if len(s) <= width else s[:width - 1] + '...'


def _is_changes(x):
    return isinstance(x, list) and (not x or (isinstance(x[0], dict) and 'op' in x[0] and 'before' in x[0]))


def diff_text(a, b=None, tol=5e-5):
    """`diff` as a compact markdown table (layer, path, before, after; an added / removed layer shows its kind). `a` may
    also be the list `diff` returned."""
    changes = a if (_is_changes(a) and b is None) else diff(a, b, tol)
    if not changes:
        return '(no differences)'
    lines = ['| layer | path | before | after |', '|---|---|---|---|']
    for c in changes:
        if c['path'] == '':
            row = c['after'] if c['op'] == 'added' else c['before']
            kind = f"kind {row.get('kind', '?')}"
            lines.append(f"| {c['layer']} | ({c['op']} layer) | {kind if c['op'] == 'removed' else '-'} | {kind if c['op'] == 'added' else '-'} |")
            continue
        extra = f" ({c['note']})" if c.get('note') else ''
        lines.append(f"| {c['layer']} | {c['path']} | {_fmt(c['before'])} | {_fmt(c['after'])}{extra} |")
    return '\n'.join(lines)


# ================================================================ to_script

def _lit(v):
    """Python literal of JSON data (lists become tuples: they are points, rects and curves in the toolkit's calls)."""
    if isinstance(v, (list, tuple)):
        inner = ', '.join(_lit(x) for x in v)
        return f'({inner},)' if len(v) == 1 else f'({inner})'
    if isinstance(v, dict):
        return '{' + ', '.join(f'{k!r}: {_lit(x)}' for k, x in v.items()) + '}'
    return repr(v)


def _curves(cs):
    """One curve per segment as a *list* (anim.ease reads a tuple as a single cubic-bezier)."""
    return '[' + ', '.join(_lit(c) for c in cs) + ']'


def _interp(c):
    """Curve -> core.key_* interpolation name, or None when only an easing curve can express it."""
    return {'step': 'CONSTANT', 'linear': 'LINEAR'}.get(c) if isinstance(c, str) else None


def _css_curve(c):
    """True when `anim.ease` can take this curve (a CSS name, 'linear', 'step' or a cubic-bezier 4-list)."""
    if isinstance(c, str):
        return c in anim.PRESETS or c in _curves_library.PRESETS or c in _curves_library._NATIVE
    return isinstance(c, list) or _curves_library._native_spec(c) is not None


def _interp_arg(cs, j):
    """Extra `, 'LINEAR'` argument for key j of a core.key_* call (step is the default)."""
    it = _interp(cs[j]) if j < len(cs) else None
    return f', {it!r}' if it and it != 'CONSTANT' else ''


def _scene_extras(sc):
    """What `describe` does not carry but the scene still knows: colours and image paths of the layers, per layer name."""
    out = {}
    for o in sc.objects:
        if 'k2d_z' not in o:
            continue
        d = {}
        mat = _material(o)
        if mat is not None:
            nodes = mat.node_tree.nodes
            img = next((n.image for n in nodes if n.bl_idname == 'ShaderNodeTexImage' and n.image), None)
            if img is not None and img.filepath:
                d['path'] = bpy.path.abspath(img.filepath)
            col = None
            emit = next((n for n in nodes if n.bl_idname == 'ShaderNodeEmission'), None)
            if emit is not None and not emit.inputs[0].is_linked:
                col = emit.inputs[0].default_value
            else:
                mix = next((n for n in nodes if n.bl_idname == 'ShaderNodeMixRGB' and not n.inputs[1].is_linked), None)
                if mix is not None:
                    col = mix.inputs[1].default_value
            if col is not None:
                c = [round(float(x), 6) for x in col]
                d['color'] = tuple(c[:3]) if abs(c[3] - 1) < 1e-9 else tuple(c)
        out[o.name] = d
    return out


_MASK_SCALARS = {'Feather': 'feather', 'Opacity': 'opacity', 'Smooth': 'smooth', 'Expansion': 'expansion'}
_RESERVED = ('sc', 'core', 'anim', 'fx', 'mask', 'np')


class _Gen:
    def __init__(self, extras):
        self.lines, self.used, self.var, self.extras = [], set(), {}, extras or {}
        self.late = []                       # matte lines: they need every layer to exist
        self.parallax = []
        self.numpy = False

    def ident(self, name):
        s = re.sub(r'\W', '_', name)
        if not s or s[0].isdigit() or keyword.iskeyword(s) or s in _RESERVED:
            s = 'L_' + s
        base, i = s, 2
        while s in self.used:
            s, i = f'{base}_{i}', i + 1
        self.used.add(s)
        self.var[name] = s
        return s

    def w(self, line=''):
        self.lines.append(line)

    def todo(self, what, value=None, why='no public setter', layer=None, into=None):
        tail = '' if value is None else f' = {json.dumps(value, ensure_ascii=False, separators=(",", ":"))}'
        (self.lines if into is None else into).append(f'# TODO: {layer + "." if layer else ""}{what}{tail} ({why})')


def _first(v):
    return v['values'][0] if _is_keys(v) else v


def _common_kw(g, r, kw):
    """z / opacity / blend / blur / soft / pixelate / effects keyword arguments of a layer or group constructor. Returns the
    effects that were emitted (their index in the list is their index in the stack)."""
    kw.append(f"z={_lit(r['z'])}")
    if 'opacity' in r and _first(r['opacity']) != 1.0:
        kw.append(f"opacity={_lit(_first(r['opacity']))}")
    if r.get('blend', 'normal') != 'normal':
        kw.append(f"blend={r['blend']!r}")
    if isinstance(r.get('blur'), list):
        kw.append(f"blur={_lit(r['blur'])}")
    if 'soft' in r:
        kw.append(f"soft={_lit(r['soft'])}")
    if 'pixelate' in r:
        kw.append(f"pixelate={_lit(r['pixelate'])}")
    fxs = []
    for e in r.get('effects', []):
        if e.get('stage') == '?':
            g.todo(f"effects entry {e['id']!r}", e['params'], 'custom effect not registered in this session', r['name'])
            continue
        fxs.append(e)
    if fxs:
        eff = ', '.join(f"fx.Effect({e['id']!r}, {_lit({k: _first(v) for k, v in e['params'].items()})})" for e in fxs)
        kw.append(f'effects=[{eff}]')
    return fxs


def _emit_mask(g, name, v, i, m):
    kind, params = m['kind'], dict(m.get('params', {}))
    if kind not in ('rect', 'ellipse', 'gradient'):
        g.todo(f'masks[{i}] ({kind})', m, 'polygon / image / marks masks are not rebuilt from rows', name)
        return
    keyed = {k: p for k, p in params.items() if _is_keys(p)}
    take = lambda k, d=None: _first(params.pop(k)) if k in params else d      # noqa: E731
    kw = []
    if kind in ('rect', 'ellipse'):
        kw.append(f"rect={_lit([take('X'), take('Y'), take('W'), take('H')])}")
        if kind == 'rect' and 'Radius' in params:
            rad = take('Radius')
            if rad or 'Radius' in keyed:
                kw.append(f'radius={_lit(rad)}')
    else:
        kw.append(f"p1={_lit([take('X1'), take('Y1')])}")
        kw.append(f"p2={_lit([take('X2'), take('Y2')])}")
    for k, a in _MASK_SCALARS.items():
        if k in params:
            kw.append(f'{a}={_lit(take(k))}')
    if 'Invert' in params:
        kw.append(f'invert={bool(take("Invert"))!r}')
    if 'Offset X' in params or 'Offset Y' in params:
        kw.append(f"offset={_lit([take('Offset X', 0.0), take('Offset Y', 0.0)])}")
    follow = bool(take('Follow', False))
    if params:
        g.todo(f'masks[{i}].params {list(params)}', dict(params), 'no add_mask argument for these inputs', name)
    head = f'mask.add_mask({v}, {kind!r}'
    if m.get('mode', 'intersect') != 'intersect':
        head += f", mode={m['mode']!r}"
    if follow:
        head += ', follow=True'
    call = head + (', ' + ', '.join(kw) if kw else '') + ')'
    if not keyed:
        g.w(call)
        return
    mv = f'{v}_m{i}'
    g.w(f'{mv} = {call}')
    for k, kv in keyed.items():
        n = len(kv['frames'])
        for j, (f, val) in enumerate(zip(kv['frames'], kv['values'])):
            tail = f', curve={_lit(kv["curves"][j])}' if j < n - 1 else ''
            g.w(f'{mv}.key({k!r}, {_lit(val)}, {_lit(f)}{tail})')


def _emit_position(g, name, v, k):
    fr, vs, cs = k['frames'], k['values'], k['curves']
    if len(fr) == 1:
        g.w(f'core.key_position({v}, {_lit(vs[0][0])}, {_lit(vs[0][1])}, {_lit(fr[0])})')
    elif all(_interp(c) for c in cs):
        for j, (f, val) in enumerate(zip(fr, vs)):
            g.w(f'core.key_position({v}, {_lit(val[0])}, {_lit(val[1])}, {_lit(f)}{_interp_arg(cs, j)})')
    elif all(_css_curve(c) for c in cs):                    # easing: key the object's location through anim.ease
        o = f'{v}.obj'
        pts = ', '.join(f"({_lit(f)}, (({_lit(val[0])} + {o}['k2d_origin'][0]) * core.S, "
                        f"-({_lit(val[1])} + {o}['k2d_origin'][1]) * core.S, {o}.location.z))" for f, val in zip(fr, vs))
        g.w(f"anim.ease({o}, 'location', [{pts}], {_curves(cs)})")
    else:
        g.todo('keys[position] curves', cs, "a curve anim.ease cannot take (Blender's automatic handles)", name)
        for f, val in zip(fr, vs):
            g.w(f"core.key_position({v}, {_lit(val[0])}, {_lit(val[1])}, {_lit(f)}, 'LINEAR')")


def _emit_keys(g, r, v, is_group, fxs):
    """Everything after construction: masks, keyed values, show, position / rig keys, parallax, other keys."""
    name = r['name']
    for i, m in enumerate(r.get('masks', [])):         # before any position key: follow=True reads the rest position
        _emit_mask(g, name, v, i, m)
    op = r.get('opacity')
    if _is_keys(op):
        fr, vs, cs = op['frames'], op['values'], op['curves']
        if len(fr) == 1:
            g.w(f'core.key_opacity({v}, {_lit(vs[0])}, {_lit(fr[0])})')
        elif not is_group:
            g.w(f"anim.ease({v}.opacity_socket, 'default_value', {_lit(list(zip(fr, vs)))}, {_curves(cs)})")
        else:
            if not all(_interp(c) for c in cs):
                g.todo('opacity curves', cs, 'group opacity keys take only step / linear', name)
            for j, (f, val) in enumerate(zip(fr, vs)):
                g.w(f'core.key_opacity({v}, {_lit(val)}, {_lit(f)}{_interp_arg(cs, j)})')
    for j, e in enumerate(fxs):
        for k, pv in e['params'].items():
            if not _is_keys(pv):
                continue
            if len(pv['frames']) == 1:
                g.w(f"fx.of({v})[{j}].key({k!r}, {_lit(pv['values'][0])}, {_lit(pv['frames'][0])})")
            else:
                g.w(f"fx.of({v})[{j}].ease({k!r}, {_lit(list(zip(pv['frames'], pv['values'])))}, {_curves(pv['curves'])})")
    bl = r.get('blur')
    if _is_keys(bl):
        if not all(_interp(c) for c in bl['curves']):
            g.todo('blur curves', bl['curves'], 'core.key_blur takes only step / linear', name)
        for j, (f, val) in enumerate(zip(bl['frames'], bl['values'])):
            g.w(f'core.key_blur({v}, {_lit(val)}, {_lit(f)}{_interp_arg(bl["curves"], j)})')
    if 'show' in r:
        g.w(f"core.show({v}, {_lit([tuple(x) for x in r['show']]) if r['show'] else '[]'}, sc)")
    rig_done = False
    anchor = r.get('rig', {}).get('anchor')
    for k in r.get('keys', []):
        p, fr, vs, cs = k['path'], k['frames'], k['values'], k['curves']
        if k.get('modifiers'):
            g.todo(f'keys[{p}].modifiers', k['modifiers'], 'F-curve modifiers (anim.wiggle / anim.loop) are not re-emitted', name)
        if p == 'position':
            _emit_position(g, name, v, k)
        elif p in ('rig.position', 'rig.scale', 'rig.rotation') and anchor is not None:
            fn = {'rig.position': 'key_position', 'rig.scale': 'key_scale', 'rig.rotation': 'key_rotation'}[p]
            for j, (f, val) in enumerate(zip(fr, vs)):
                a = ', '.join(_lit(x) for x in (val if isinstance(val, list) else [val]))
                kw = [] if rig_done else [f'anchor={_lit(anchor)}']
                if j < len(cs):
                    kw.append(f'curve={_lit(cs[j])}')
                g.w(f"anim.{fn}({v}, {a}, {_lit(f)}" + (', ' + ', '.join(kw) if kw else '') + ')')
                rig_done = True
        else:
            g.todo(f'keys[{p}]', {kk: k[kk] for kk in ('frames', 'values', 'curves')}, layer=name)
    if anchor is not None and not rig_done:
        g.w(f'anim.rig({v}, anchor={_lit(anchor)})')
    if 'parallax' in r:
        g.parallax.append((v, r['parallax']))
    if 'matte' in r:
        g.late.append((name, r['matte']))


_HANDLED = {'name', 'kind', 'z', 'rect', 'blend', 'opacity', 'show', 'blur', 'soft', 'pixelate', 'effects', 'masks', 'matte',
            'group', 'members', 'rig', 'parallax', 'keys'}


def _emit_row(g, r):
    """Emit one layer / group (members first). Returns True when it was emitted."""
    name, kind = r['name'], r['kind']
    if kind == 'group':
        mem = [m for m in r.get('members', []) if _emit_row(g, m)]
        skipped = [m['name'] for m in r.get('members', []) if m['name'] not in g.var]
        if not mem:
            g.todo(f'group {name!r}', {'members': skipped}, 'no member could be rebuilt')
            g.w()
            return False
        if skipped:
            g.todo(f'group {name!r} members {skipped}', None, 'left out of the group: not rebuilt')
        v = g.ident(name)
        kw = []
        fxs = _common_kw(g, r, kw)
        g.w(f"{v} = core.group({name!r}, [{', '.join(g.var[m['name']] for m in mem)}], {', '.join(kw)})")
        for k in r:
            if k not in _HANDLED:
                g.todo(k, r[k], layer=name)
        _emit_keys(g, r, v, True, fxs)
        g.w()
        return True
    if kind not in ('color', 'image'):
        g.todo(f'layer {name!r} (kind {kind})', {k: x for k, x in r.items() if k != 'members'},
               'no builder can be inferred from a describe row')
        g.w()
        return False
    v = g.ident(name)
    ex = g.extras.get(name, {})
    kw = []
    fxs = _common_kw(g, r, kw)
    rect = _lit(r['rect'])
    if kind == 'color':
        if 'color' in ex:
            col, why = _lit(ex['color']), ''
        else:
            col, why = "'#808080'", '  # TODO: color (not in the rows)'
        g.w(f"{v} = core.color_layer({name!r}, {rect}, {col}, {', '.join(kw)}){why}")
    else:
        if ex.get('path'):
            src, why = f"path={ex['path']!r}", ''
        else:
            g.numpy = True
            src, why = 'array=np.zeros((4, 4, 4), np.uint8)', '  # TODO: image path (not in the rows)'
        g.w(f"{v} = core.image_layer({name!r}, {src}, rect={rect}, {', '.join(kw)}){why}")
    for k in r:
        if k not in _HANDLED:
            g.todo(k, r[k], layer=name)
    _emit_keys(g, r, v, False, fxs)
    g.w()
    return True


def to_script(src, style='calls', scene=None):
    """Python source that rebuilds the described values with the toolkit's public calls.

    `src`: a scene or `describe` rows. `style='calls'` (the only style): ``core.color_layer`` / ``core.image_layer`` /
    ``core.group`` lines with z, opacity, blend, blur / soft / pixelate and the ``fx`` stack, then ``mask.add_mask`` (rect /
    ellipse / gradient, modes, keyed inputs), keyed opacity / blur / effect parameters / position, ``core.show``,
    ``anim.rig`` + ``anim.key_scale`` / ``key_rotation`` / ``key_position``, ``anim.parallax`` and ``core.matte``, each with its
    easing curve where a public call can take it. Layers of other kinds (gradient, poly, ring, line, text, sequence, ...),
    polygon / image / marks masks, node-socket keys, raw Blender keys and fields such as ``text`` / ``sequence`` / ``source``
    cannot be rebuilt from a row: each becomes ``# TODO: <path> = <value> (reason)``. Colours and image paths are not in the
    rows: they are read from the scene when `src` is a scene (or `scene=` is given), else a grey / a zero image stands in,
    marked TODO. For the supported subset ``describe`` of the rebuilt scene equals the rows (tested)."""
    if style != 'calls':
        raise ValueError("to_script: style must be 'calls'")
    if isinstance(src, bpy.types.Scene):
        scene = scene or src
    rows = _as_rows(src)
    g = _Gen(_scene_extras(scene) if scene is not None else None)
    for r in rows:
        _emit_row(g, r)
    head = ['"""Generated by blender2dkits.readback.to_script. TODO comments mark what a describe row cannot rebuild."""',
            'from blender2dkits import anim, core, fx, mask']
    if g.numpy:
        head.append('import numpy as np')
    head.append('')
    if scene is not None:
        extra = f', fps={scene.render.fps}' if scene.render.fps != 30 else ''
        head.append(f"sc = core.new_scene({scene.name!r}, {scene.frame_start}, {scene.frame_end}, "
                    f"width={scene.render.resolution_x}, height={scene.render.resolution_y}{extra})")
    else:
        head.append("sc = core.new_scene('scene', 1, 30, width=1920, height=1080)  # TODO: name, frame range and size (not in the rows)")
    head.append('')
    tail = []
    for name, mt in g.late:
        a, b = g.var.get(name), g.var.get(mt['source'])
        if a is None or b is None:
            g.todo('matte', mt, 'layer or its source was not rebuilt', name, into=tail)
            continue
        tail.append(f"core.matte({a}, {b}, {mt['mode']!r}" + (', show_source=True' if mt.get('show_source') else '') + ')')
    seen = []
    for v, pa in g.parallax:
        key = (json.dumps(pa['keys']), json.dumps(pa['center']))
        for item in seen:
            if item[0] == key:
                item[1].append((v, pa['factor']))
                break
        else:
            seen.append([key, [(v, pa['factor'])], pa])
    for _, layers, pa in seen:
        lay = ', '.join(f'({v}, {_lit(f)})' for v, f in layers)
        tail.append(f"anim.parallax([{lay}], {_lit([tuple(k) for k in pa['keys']])}, center={_lit(pa['center'])})")
    return '\n'.join(head + g.lines + tail) + '\n'
