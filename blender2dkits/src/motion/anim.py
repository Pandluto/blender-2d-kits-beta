"""blender2dkits.anim - anchored transforms and CSS-style easing on top of `blender2dkits.core` keyframes.

Easing
------
`ease(target, data_path, keys, curve)` keys any animatable property (object property, node-socket
``default_value``, array properties such as ``location``) between ``keys=[(frame, value), ...]`` with a CSS timing
function. Curves: ``'linear'``, ``'ease'`` (.25,.1,.25,1), ``'ease-in'`` (.42,0,1,1), ``'ease-out'`` (0,0,.58,1),
``'ease-in-out'`` (.42,0,.58,1), ``'step'`` (hold the start value until the next key, = CSS step-end), a 4-tuple
``(x1, y1, x2, y2)`` or the string ``'cubic-bezier(x1,y1,x2,y2)'``.

CSS cubic-bezier is mapped **exactly** onto Blender's Bezier keyframes, no baking: a segment from key (f0, v0) to
(f1, v1) gets the right handle of the first key at (f0 + x1 (f1-f0), v0 + y1 (v1-v0)) and the left handle of the
second key at (f0 + x2 (f1-f0), v0 + y2 (v1-v0)), both FREE. Blender solves x(s) = frame on that cubic and returns
y(s), which is the CSS definition. (x1, x2 must lie in 0..1 as in CSS; y may overshoot.) The curve of a key is the
timing function of the segment that STARTS at that key (like CSS keyframes); it is remembered in the ID property
``k2d_anim_curves`` of the animated ID, so handles stay right when more keys are inserted later.

`ease` also keys Blender 3D objects and data: a camera's ``location`` and ``rotation_euler``, ``camera.data`` ``lens``, a light's
``energy``. Use a film curve for camera moves (``'cinema'``, see `docs/reference/motion/curves.md`). Curve values without Blender (numpy effects, ramps):
`blender2dkits.curves.value / remap / ramp`. `in_hold_out` keys enter - drift - exit in one call; `ease_lens` zooms a lens evenly in field of view.

Anchored transforms
-------------------
Scale / rotation / position about a pixel anchor are done with a pivot empty ``<layer>.xform`` placed at the anchor
(frame px, y down) that the layer object is parented to (parent inverse = rest pose, so the layer does not move
when the rig is created). The empty carries the keys, so composed scale + rotation + position are exact at every
frame, with any easing, including the circular arc of a rotation about a point away from the layer centre.
`key_*` take ``anchor=(px, py)`` in the layer's REST frame position (the anchor is fixed the first time; default =
centre of the layer's bounding box). Rotation degrees are clockwise on screen (CSS/AE), scale is applied before
rotation. `key_position(layer, x, y, frame)` puts the ANCHOR point at (x, y). Layers AND groups can be rigged, in a
group or not, in either order (group empty -> pivot -> layer; outer empty -> pivot -> inner group empty). Do not combine with
`core.key_position` on the same layer unless you want an extra offset inside the rotated/scaled frame (it warns once; the
deliberate form is `core.key_offset`). Key convention and the table of every key function: `CONTRACT.md`, `docs/reference/motion/anim.md`.

Procedural helpers
------------------
All built from native Blender parts a person can tweak in the UI: `stagger` (same keys per layer, shifted in time: ordinary
keys), `wiggle` (F-curve Noise modifier), `loop` (F-curve Cycles modifier: repeat / offset / pingpong), `follow_path` (Follow Path
constraint on a Bezier curve object made from SVG path data or points), `key_skew` (CSS skew(): keyed custom properties
`k2d_skew_x/y` drive two helper empties that a Copy Transforms constraint folds into the layer), `shake` (Fusion Shake: `wiggle` on
position and rotation), `parent` (AE pick-whip parenting: native object parenting, keep-transform).
Calls are logged in `k2d_anim_procs` (`procs`). Details and formulas: `docs/reference/motion/anim.md`.
"""
from __future__ import annotations

import json
import math
import re

import bpy
from mathutils import Matrix, Vector

from . import core, curves as _library

S = core.S
__all__ = ['PRESETS', 'ease', 'in_hold_out', 'ease_lens', 'cubic_bezier_value', 'parse_curve', 'key_scale', 'key_rotation', 'key_position',
           'rig', 'anchor_of', 'parallax', 'parallax_info', 'clear_keys',
           'stagger', 'stagger_frames', 'wiggle', 'loop', 'loop_info', 'follow_path', 'key_skew', 'skew_info', 'procs',
           'shake', 'parent', 'parent_of']

# Keep the legacy CSS inventory enumerable for check.curve and existing callers.
PRESETS = _library._CSS_PRESETS
_STORE = 'k2d_anim_curves'


def parse_curve(curve):
    """Resolve a name, native easing specification or CSS control points."""
    return _library._parse_curve(curve)


def cubic_bezier_value(curve, t):
    """Evaluate CSS progress by solving x(s) = t and returning y(s)."""
    return _library._bezier_value(parse_curve(curve), t)


# ---------------------------------------------------------------- keyframing

def _fcurves(action):
    for layer in getattr(action, 'layers', ()):
        for strip in layer.strips:
            for bag in strip.channelbags:
                yield from bag.fcurves


def _resolve(target):
    return target.obj if isinstance(target, (core.Layer, core.Group)) else target


def _path(t, prop):
    idb = t.id_data
    return prop if t is idb else t.path_from_id(prop)


def _fkey(frame):
    return f'{float(frame):g}'


def _store(t, prop, frame, curve):
    idb = t.id_data
    data = json.loads(idb.get(_STORE, '{}'))
    data.setdefault(_path(t, prop), {})[_fkey(frame)] = curve if isinstance(curve, str) else list(curve)
    idb[_STORE] = json.dumps(data)


def _stored(t, prop):
    return json.loads(t.id_data.get(_STORE, '{}')).get(_path(t, prop), {})


def _rebuild(t, prop):
    """Apply the remembered curves to the keys of every fcurve of `prop` (interpolation + handles)."""
    idb = t.id_data
    ad = getattr(idb, 'animation_data', None)
    if not (ad and ad.action):
        return
    path = _path(t, prop)
    rec = _stored(t, prop)
    for fc in _fcurves(ad.action):
        if fc.data_path != path:
            continue
        kps = sorted(fc.keyframe_points, key=lambda k: k.co[0])
        speeds = None
        if len(kps) > 1 and any(rec.get(_fkey(kp.co[0])) == 'smooth' for kp in kps[:-1]):
            from . import shared_motion as _motion       # speeds through every key of this curve (steady rule, auto ends)
            speeds = _motion.tangents([k.co[0] for k in kps], [k.co[1] for k in kps])
        for i, (kp, nxt) in enumerate(zip(kps, kps[1:])):
            c = rec.get(_fkey(kp.co[0]))
            if c is None:
                continue
            native = _library._native_spec(c)
            if c == 'smooth':
                f0, v0 = kp.co
                f1, v1 = nxt.co
                h = (f1 - f0) / 3.0
                kp.interpolation = 'BEZIER'
                kp.handle_right_type = 'FREE'
                nxt.handle_left_type = 'FREE'
                kp.handle_right = (f0 + h, v0 + float(speeds[1][i][0]) * h)
                nxt.handle_left = (f1 - h, v1 - float(speeds[0][i + 1][0]) * h)
            elif native is not None:
                _library._apply_native(kp, native)
            elif c in ('step', 'linear'):
                kp.interpolation = 'CONSTANT' if c == 'step' else 'LINEAR'
                # A key with one FREE and one auto handle gets its FREE handle moved when Blender recalculates, which bent
                # the Bezier segment next to a linear or step one. Both FREE keeps the neighbours' handles where we put them.
                kp.handle_right_type = 'FREE'
                nxt.handle_left_type = 'FREE'
            else:
                x1, y1, x2, y2 = c
                f0, v0 = kp.co
                f1, v1 = nxt.co
                kp.interpolation = 'BEZIER'
                kp.handle_right_type = 'FREE'
                nxt.handle_left_type = 'FREE'
                kp.handle_right = (f0 + x1 * (f1 - f0), v0 + y1 * (v1 - v0))
                nxt.handle_left = (f0 + x2 * (f1 - f0), v0 + y2 * (v1 - v0))
        if kps:
            last_native = _library._native_spec(rec.get(_fkey(kps[-1].co[0])))
            if last_native is not None:
                _library._apply_native(kps[-1], last_native)
        fc.update()


def _key(target, prop, value, frame, curve='linear', record=True):
    """Insert one key and (optionally) remember `curve` for the segment starting at it."""
    t = _resolve(target)
    c = parse_curve(curve)
    interp = 'CONSTANT' if c == 'step' else 'LINEAR' if c == 'linear' else 'BEZIER'
    core._key_raw(t, prop, value, frame, interp)
    if record:
        _store(t, prop, frame, c)
    _rebuild(t, prop)


def ease(target, data_path, keys, curve='ease-out'):
    """Key `data_path` of `target` through `keys=[(frame, value), ...]` with a CSS timing function per segment.

    target: Layer / object / any ID / node socket (``data_path='default_value'``; a layer's opacity:
    ``ease(layer.opacity_socket, 'default_value', ...)``). value: number, or a tuple for array properties.
    curve: one curve for every segment, or a list with one curve per segment (len(keys) - 1)."""
    keys = sorted(keys, key=lambda k: k[0])
    n = len(keys) - 1
    if n < 1:
        raise ValueError('ease needs at least two keys')
    curves = list(curve) if isinstance(curve, list) else [curve] * n
    if len(curves) != n:
        raise ValueError('one curve per segment expected')
    parsed = [parse_curve(c) for c in curves]
    for i, (f, v) in enumerate(keys):
        _key(target, data_path, v, f, parsed[i] if i < n else 'linear', record=i < n)
    return _resolve(target)


def in_hold_out(target, prop, frames, values, curves=('ease-out-expo', 'drift', 'ease-in-cubic')):
    """Enter, drift, leave in one call: four keys, three segments.

    ``frames=(start, land, leave, end)`` and ``values=(from, land_value, leave_value, to)``. The first segment runs
    ``start -> land`` from ``from`` to ``land_value`` (the entrance), the second ``land -> leave`` from ``land_value`` to
    ``leave_value`` (the hold: a slow drift, or no change at all when the two are equal), the third ``leave -> end`` to
    ``to`` (the exit). ``curves`` is one curve per segment. A value may be a number or a tuple for array properties
    (``location``, ``scale``). At 60 fps: entrance 12-24 frames, exit 8-14 frames. Returns the keyed object."""
    frames, values, curves = list(frames), list(values), list(curves)
    if len(frames) != 4 or len(values) != 4 or len(curves) != 3:
        raise ValueError('in_hold_out needs 4 frames, 4 values and 3 curves')
    if any(b <= a for a, b in zip(frames, frames[1:])):
        raise ValueError('frames must increase: (start, land, leave, end)')
    return ease(target, prop, list(zip(frames, values)), curves)


def ease_lens(camera, keys, curve='cinema', optical=True, step=1):
    """Key a camera's focal length through ``keys=[(frame, lens_mm), ...]``. ``camera`` is a camera object or camera data.

    ``optical=True`` (default) runs ``1/lens`` through the curve, one linear key every ``step`` frames, so the field of view
    changes more evenly (`curves.optical_zoom`). ``optical=False`` keys the lens itself with the curve like `ease`: the plain
    F-curve, the right choice when you will edit the handles. ``curve`` is one curve or a list per segment."""
    data = getattr(camera, 'data', camera)
    if not optical:
        return ease(data, 'lens', [(f, float(l)) for f, l in keys], curve)
    for frame, lens in _library.optical_zoom(keys, curve, step):
        _key(data, 'lens', lens, frame, 'linear', record=False)
    return camera


# ---------------------------------------------------------------- anchored transforms

def _rest_points(obj):
    """Rest-pose corners (frame BU, y up) of a layer, or of every member of a group (recursively). A layer's rest
    position is its `matrix_basis` (the pivot / group chain is the identity at rest)."""
    if core._is_group(obj):
        pts = []
        for m in bpy.data.objects:
            if m.get('k2d_group') == obj.name and 'k2d_z' in m:
                pts += _rest_points(m)
        return pts
    box = [Vector(c) for c in obj.bound_box] if obj.type != 'EMPTY' else []
    if obj.type == 'MESH' and obj.data.vertices:
        box = [v.co.copy() for v in obj.data.vertices]
    if not box:
        box = [Vector((0.0, 0.0, 0.0))]
    return [obj.matrix_basis @ v for v in box]


def _bbox_center_px(obj):
    pts = _rest_points(obj)
    xs, ys = [p.x for p in pts], [p.y for p in pts]
    return ((min(xs) + max(xs)) / 2 / S, -(min(ys) + max(ys)) / 2 / S)


def rig(layer, anchor=None):
    """Create (or fetch) the pivot empty of a layer or group. Returns the empty. anchor = (px, py) frame px of the rest
    pose; fixed once created (a different anchor later raises ValueError).

    The pivot goes between the object and whatever it hangs under: a layer in a group becomes
    group empty -> pivot -> layer, a group inside another group becomes outer empty -> pivot -> inner empty.
    Rigging before or after `core.group` gives the same hierarchy. Any other parent raises ValueError."""
    o = _resolve(layer)
    name = o.get('k2d_anim_rig')
    if name and name in bpy.data.objects and o.parent is bpy.data.objects[name]:
        emp = bpy.data.objects[name]
        if anchor is not None:
            a = emp['k2d_anim_anchor']
            if abs(a[0] - anchor[0]) > 1e-6 or abs(a[1] - anchor[1]) > 1e-6:
                raise ValueError(f'{o.name}: anchor already fixed at {tuple(a)}; the pivot cannot change after keys')
        return emp
    outer = o.parent
    under_parallax = outer is not None and o.get(core.PARALLAX_PROP) == outer.name   # parallax -> pivot -> layer
    if outer is not None and not under_parallax and not (core._is_group(outer) and o.get('k2d_group') == outer.name):
        raise ValueError(f'{o.name} already has a parent ({outer.name})')
    ax, ay = anchor if anchor is not None else _bbox_center_px(o)
    emp = bpy.data.objects.new(f'{o.name}.xform', None)
    emp.empty_display_type = 'PLAIN_AXES'
    emp.empty_display_size = 0.2
    emp.location = (ax * S, -ay * S, o.matrix_basis.translation.z)
    emp['k2d_anim_anchor'] = (float(ax), float(ay))
    # the master collection is part of every k2d view layer, so the pivot is visible to all passes
    bpy.context.scene.collection.objects.link(emp)
    if outer is not None:                  # keep the group link: outer -> pivot (identity: the group is at rest the frame origin)
        emp.parent = outer
        emp.matrix_parent_inverse = (Matrix.Translation(-Vector(_rest_loc(outer))) if under_parallax
                                     else Matrix.Identity(4))
    o.parent = emp
    o.matrix_parent_inverse = Matrix.Translation(-Vector(emp.location))
    o['k2d_anim_rig'] = emp.name
    return emp


def anchor_of(layer):
    """(x, y) anchor px of a rigged layer, or None."""
    o = _resolve(layer)
    name = o.get('k2d_anim_rig')
    return tuple(bpy.data.objects[name]['k2d_anim_anchor']) if name in bpy.data.objects else None


def key_scale(layer, sx, sy, frame, anchor=None, curve='linear'):
    """Scale (sx, sy) about `anchor` at `frame`; curve = easing of the segment to the next scale key."""
    emp = rig(layer, anchor)
    _key(emp, 'scale', (float(sx), float(sy), 1.0), frame, curve)
    return emp


def key_rotation(layer, degrees, frame, anchor=None, curve='linear'):
    """Rotate by `degrees` (clockwise on screen) about `anchor` at `frame`."""
    emp = rig(layer, anchor)
    _key(emp, 'rotation_euler', (0.0, 0.0, -math.radians(degrees)), frame, curve)
    return emp


def key_position(layer, x, y, frame, anchor=None, curve='linear'):
    """Move the layer so its ANCHOR point is at frame px (x, y) at `frame`."""
    emp = rig(layer, anchor)
    z = emp.location.z
    _key(emp, 'location', (x * S, -y * S, z), frame, curve)
    return emp


# ---------------------------------------------------------------- multiplane parallax (virtual camera)

def _rest_loc(emp):
    """Rest location (BU) of a parallax empty: its stored centre (the empty itself is keyed)."""
    cx, cy = emp['k2d_parallax_center']
    return (cx * S, -cy * S, 0.0)


def _parallax_empty(o, center):
    """Create (or fetch) the outer virtual-camera empty of a layer / group: [group empty ->] parallax -> [pivot ->] obj."""
    name = o.get(core.PARALLAX_PROP)
    if name and name in bpy.data.objects:
        emp = bpy.data.objects[name]
        c = emp['k2d_parallax_center']
        if abs(c[0] - center[0]) > 1e-6 or abs(c[1] - center[1]) > 1e-6:
            raise ValueError(f'{o.name}: parallax centre already fixed at {tuple(c)}')
        return emp
    t = core._top(o)                       # pivot if rigged, else the object itself
    outer = t.parent
    if outer is not None and not (core._is_group(outer) and o.get('k2d_group') == outer.name):
        raise ValueError(f'{o.name} already has a parent ({outer.name})')
    emp = bpy.data.objects.new(f'{o.name}.parallax', None)
    emp.empty_display_type = 'PLAIN_AXES'
    emp.empty_display_size = 0.3
    emp['k2d_parallax_center'] = (float(center[0]), float(center[1]))
    emp.location = _rest_loc(emp)
    bpy.context.scene.collection.objects.link(emp)
    if outer is not None:
        emp.parent = outer
        emp.matrix_parent_inverse = Matrix.Identity(4)
    t.parent = emp
    t.matrix_parent_inverse = Matrix.Translation(-Vector(emp.location))
    o[core.PARALLAX_PROP] = emp.name
    return emp


def _norm_camera_keys(camera_keys):
    keys = []
    for k in camera_keys:
        if len(k) == 4:
            k = (*k, 'linear')
        if len(k) != 5:
            raise ValueError('camera key = (frame, pan_x_px, pan_y_px, zoom[, curve])')
        f, px, py, z, c = k
        if z <= 0:
            raise ValueError('zoom must be > 0')
        keys.append((float(f), float(px), float(py), float(z), parse_curve(c)))
    if not keys:
        raise ValueError('parallax needs at least one camera key')
    keys.sort(key=lambda k: k[0])
    return keys


def parallax(layers, camera_keys, center=None):
    """Multiplane parallax: a virtual camera move (pan + zoom) turned into one 2D transform per layer / group.

    layers: ``[(layer_or_group, factor), ...]``. camera_keys: ``[(frame, pan_x, pan_y, zoom[, curve]), ...]``
    (pan in frame px, y down; zoom 1 = rest; ``curve`` = CSS easing of the segment that starts at that key, default
    'linear', same names as `ease`; the same curve is used for pan and zoom). center: (x, y) frame px of the zoom
    centre (default: the centre of the render frame).

    For a layer with factor f, a rest-pose frame point p lands, with pan P and zoom Z at that frame, at::

        p' = center + s * (p - center) - P * f,        s = 1 + (Z - 1) * f

    f = 1 moves with the scene, f = 0 stays fixed on screen, 0 < f < 1 slower (far), f > 1 faster (near). Pan and zoom are
    interpolated linearly in value (eased in time), so every frame follows the formula exactly (s must stay > 0).

    Composition: each target gets an extra outer empty ``<name>.parallax`` (hierarchy [group empty ->] parallax ->
    [anim pivot ->] layer). It carries only the camera-derived location and scale keys; the layer's own keys
    (`core.key_position`, `anim.key_*`, opacity, ...) live on the layer or its own pivot and are untouched, so they work
    before or after `parallax` (the layer's own motion is simply carried and zoomed by the parallax empty). Calling
    `parallax` again on the same target replaces its parallax keys. Returns the list of parallax empties."""
    keys = _norm_camera_keys(camera_keys)
    if center is None:
        r = bpy.context.scene.render
        center = (r.resolution_x / 2.0, r.resolution_y / 2.0)
    cx, cy = float(center[0]), float(center[1])
    out = []
    for target, factor in layers:
        o = _resolve(target)
        f = float(factor)
        for (fr, px, py, z, c) in keys:
            if 1.0 + (z - 1.0) * f <= 0:
                raise ValueError(f'{o.name}: scale <= 0 at frame {fr:g} (zoom {z:g}, factor {f:g})')
        emp = _parallax_empty(o, (cx, cy))
        if emp.animation_data:
            emp.animation_data_clear()
        if _STORE in emp:
            del emp[_STORE]
        for (fr, px, py, z, c) in keys:
            s = 1.0 + (z - 1.0) * f
            _key(emp, 'location', ((cx - px * f) * S, -(cy - py * f) * S, 0.0), fr, c)
            _key(emp, 'scale', (s, s, 1.0), fr, c)
        emp['k2d_parallax_factor'] = f
        emp['k2d_parallax_keys'] = json.dumps([[fr, px, py, z, c if isinstance(c, str) else list(c)]
                                               for fr, px, py, z, c in keys])
        out.append(emp)
    return out


def parallax_info(layer):
    """Read back a target's parallax setup: ``{'factor', 'center', 'keys'}`` (keys as given to `parallax`), or None."""
    o = _resolve(layer)
    name = o.get(core.PARALLAX_PROP)
    if not name or name not in bpy.data.objects:
        return None
    emp = bpy.data.objects[name]
    if 'k2d_parallax_factor' not in emp:       # driven by shared_motion.drive instead (shared_motion.info)
        return None
    return {'factor': emp['k2d_parallax_factor'], 'center': tuple(emp['k2d_parallax_center']),
            'keys': [tuple(k) for k in json.loads(emp['k2d_parallax_keys'])]}


# ---------------------------------------------------------------- clearing keys

_HIDE_PATHS = ('hide_render', 'hide_viewport')
_OPACITY_PATH = 'nodes["Opacity"].inputs[1].default_value'


def _roles(target):
    """target -> (obj, pivot, tree, node): the IDs / node whose keys `clear_keys` may touch (None where absent)."""
    from . import mask as _mask
    if isinstance(target, _mask.Mask):
        target = target.node
    if isinstance(target, (bpy.types.NodeSocket, bpy.types.Node)):
        return None, None, target.id_data, target
    t = _resolve(target)
    if isinstance(t, bpy.types.Material):
        return None, None, t.node_tree, None
    if isinstance(t, bpy.types.NodeTree):
        return None, None, t, None
    if isinstance(t, bpy.types.Object):
        name = t.get(core.RIG_PROP)
        pivot = bpy.data.objects.get(name) if name else None
        mats = getattr(t.data, 'materials', None) if t.type != 'EMPTY' else None
        mat = mats[0] if mats else None
        return t, pivot, (mat.node_tree if mat else None), None
    if isinstance(t, bpy.types.ID):
        return t, None, getattr(t, 'node_tree', None), None
    raise TypeError(f'clear_keys: cannot clear keys of {target!r}')


def _label(role, idb, dp):
    """The name `readback.describe` gives a keyed property (keys[*].path); 'Opacity' / 'blur' / 'show' for the three it
    reports as fields of the row instead."""
    if role == 'pivot':
        return {'location': 'rig.position', 'rotation_euler': 'rig.rotation', 'scale': 'rig.scale'}.get(dp, f'rig.{dp}')
    if role == 'obj':
        if dp == 'location':
            return 'position'
        if dp == f'["{core.OPACITY_PROP}"]':
            return 'Opacity'
        if dp == f'["{core.SIGMA_PROP}"]':
            return 'blur'
        if dp in _HIDE_PATHS:
            return 'show'
        return dp
    if dp == _OPACITY_PATH:
        return 'Opacity'
    from . import readback
    return readback._friendly(dp, idb)


def _action_fcurves(idb):
    """[(fcurve, collection that owns it, is_driver)] of an ID's keys and drivers."""
    ad = getattr(idb, 'animation_data', None)
    out = []
    if ad is None:
        return out
    if ad.action:
        for layer in getattr(ad.action, 'layers', ()):
            for strip in layer.strips:
                for bag in strip.channelbags:
                    out += [(fc, bag.fcurves, False) for fc in bag.fcurves]
    out += [(fc, ad.drivers, True) for fc in ad.drivers]
    return out


def _keyed(roles):
    """[{'label', 'idb', 'dp', 'role'}]: one per keyed (or driven) data path of the target, in a stable order."""
    obj, pivot, tree, node = roles
    out, seen = [], set()
    for role, idb in (('obj', obj), ('pivot', pivot), ('tree', tree)):
        if idb is None:
            continue
        for fc, _, _ in _action_fcurves(idb):
            if (role, fc.data_path) in seen:
                continue
            if node is not None:
                if isinstance(node, bpy.types.NodeSocket):
                    if fc.data_path != node.path_from_id('default_value'):
                        continue
                elif not fc.data_path.startswith(f'nodes["{node.name}"].'):
                    continue
            seen.add((role, fc.data_path))
            out.append({'label': _label(role, idb, fc.data_path), 'idb': idb, 'dp': fc.data_path, 'role': role})
    return out


def _input_name(node, dp):
    m = re.search(r'\.inputs\[(\d+)\]', dp)
    if not m:
        return None
    i = int(m.group(1))
    return node.inputs[i].name if i < len(node.inputs) else None


def _set_component(idb, dp, idx, v):
    """Write component `idx` (the fcurve's array_index) of the property at data path `dp`."""
    if dp.startswith('["') and dp.endswith('"]') and dp.count('["') == 1:
        name = dp[2:-2]
        cur = idb[name]
        if isinstance(cur, int) and not isinstance(cur, bool):
            idb[name] = int(round(v))
        elif isinstance(cur, float):
            idb[name] = float(v)
        else:
            arr = list(cur)
            arr[idx] = v
            idb[name] = arr
        return
    prefix, _, prop = dp.rpartition('.')
    parent = idb.path_resolve(prefix) if prefix else idb
    cur = getattr(parent, prop)
    if isinstance(cur, bool):
        setattr(parent, prop, v > 0.5)
    elif isinstance(cur, int):
        setattr(parent, prop, int(round(v)))
    elif isinstance(cur, float):
        setattr(parent, prop, float(v))
    else:
        arr = list(cur)
        arr[idx] = v
        setattr(parent, prop, arr)


def _held(fc, hold):
    kps = sorted(fc.keyframe_points, key=lambda k: k.co[0])
    if not kps:
        return None
    if hold == 'last':
        return float(kps[-1].co[1])
    if hold == 'first':
        return float(kps[0].co[1])
    frame = bpy.context.scene.frame_current if hold == 'current' else float(hold)
    return float(fc.evaluate(frame))


def _is_known(roles, p):
    """True when `p` names a property of the target even though nothing is keyed on it (clearing is then a no-op, not a typo)."""
    obj, pivot, tree, node = roles
    if p.lower() in ('position', 'show', 'blur', 'opacity') and (obj is not None or tree is not None):
        return True
    if p.startswith('rig.') and pivot is not None:
        return True
    if tree is not None:
        for i, c in enumerate(p):
            if c == '.' and p[:i] in tree.nodes and p[i + 1:] in [s.name for s in tree.nodes[p[:i]].inputs]:
                return True
    for idb in (obj, pivot, tree):
        if idb is not None:
            try:
                idb.path_resolve(p)
                return True
            except (ValueError, TypeError, KeyError, AttributeError):
                pass
    return False


def clear_keys(target, path=None, hold='last'):
    """Remove the keys (fcurves) and the remembered curves (`k2d_anim_curves`) of ONE animated property, or of everything on
    `target`; drivers on the same property go too. Returns what was removed, ``[{'path', 'data_path', 'id', 'frames',
    'held'}]`` (an empty list when the property was not keyed).

    target: a Layer / Group / object (its own keys, its `anim.rig` pivot and its material), a material, a node tree, a node
    (also a `mask.Mask`: that node's inputs) or one node socket (`path` None or 'default_value').
    path: None = every key on the target. Otherwise the name `readback.describe` reports in ``keys[*].path``, so a path read
    there can be cleared there: ``'position'`` (the object's `location`), ``'rig.position'`` / ``'rig.rotation'`` /
    ``'rig.scale'`` (the pivot), ``'<Node>.<Input>'`` (a keyed node input of the material, e.g. ``'Stroke.Width'``; for a node /
    mask target just the input name, e.g. ``'Feather'``), or a raw Blender data path (``'location'``,
    ``'nodes["X"].inputs[2].default_value'``, ``'["k2d_fx_1_amount"]'``). `describe` shows opacity, blur and visibility as
    fields of the row; they are cleared as ``'Opacity'`` (a group's `k2d_opacity` too), ``'blur'`` (keyed `key_blur`) and
    ``'show'`` (both visibility keys). Array properties go together (all components of `position`, `rig.scale`). An unknown
    path raises ValueError (listing the keyed paths); a known but unkeyed one returns [].
    hold: the value the property keeps once its keys are gone: ``'last'`` (default) = the value of the last key, ``'first'``,
    ``'current'`` = the curve evaluated at the scene's current frame, or a frame number. It is written explicitly, so it never
    depends on what the depsgraph evaluated last. The parallax empty is not covered: call `parallax` again to replace its keys."""
    hit = _select(target, path, 'clear_keys')
    removed = []
    for it in hit:
        idb, dp = it['idb'], it['dp']
        fcs = [(fc, owner, drv) for fc, owner, drv in _action_fcurves(idb) if fc.data_path == dp]
        frames, held = [], {}
        for fc, owner, drv in fcs:
            if drv or not fc.keyframe_points:
                continue
            frames = sorted(set(frames) | {float(k.co[0]) for k in fc.keyframe_points})
            held[fc.array_index] = _held(fc, hold)
        for fc, owner, drv in fcs:
            owner.remove(fc)
        for idx, v in held.items():
            if v is not None:
                try:
                    _set_component(idb, dp, idx, v)
                except (ValueError, TypeError, KeyError, AttributeError):
                    pass
        data = json.loads(idb.get(_STORE, '{}'))
        if dp in data:
            data.pop(dp)
            idb[_STORE] = json.dumps(data)
        try:
            value = idb.path_resolve(dp)
            value = [round(float(x), 6) for x in value] if hasattr(value, '__len__') and not isinstance(value, str) \
                else (round(float(value), 6) if isinstance(value, (int, float)) else value)
        except (ValueError, TypeError, KeyError, AttributeError):
            value = None
        removed.append({'path': it['label'], 'data_path': dp, 'id': idb.name,
                        'frames': [int(f) if f == int(f) else f for f in frames], 'held': value})
    return removed


# ---------------------------------------------------------------- procedural helpers: stagger, wiggle, loop, follow_path, skew
# Built from Blender's own parts so a person can open the .blend and tweak them in the UI: ordinary keys (stagger), F-curve
# Noise / Cycles modifiers (wiggle / loop), a Follow Path constraint on a Bezier curve object (follow_path), keyed custom
# properties + drivers + a Copy Transforms constraint (key_skew). Each call is also logged as JSON in `k2d_anim_procs` (`procs`).

PROCS_PROP = 'k2d_anim_procs'
STAGGER_ORDERS = ('index', 'reverse', 'center', 'edges', 'random')
LOOP_MODES = {'repeat': 'REPEAT', 'offset': 'REPEAT_OFFSET', 'pingpong': 'MIRROR'}
WIGGLE_PROPS = ('position', 'x', 'y', 'rotation', 'scale', 'opacity')
FOLLOW_CON = 'k2d_follow'
SKEW_CON = 'k2d_skew'
SKEW_PROPS = ('k2d_skew_x', 'k2d_skew_y')
NOISE_STRENGTH = 3.0        # Blender noise (depth 0) peaks at about +-0.33 * strength -> strength = 3 * amplitude
NOISE_CROSSINGS = 1.5       # ... and crosses its mean about 1.5 times per `scale` frames -> scale = 1.5 * fps / frequency


def _jsonable(v):
    if isinstance(v, (list, tuple)):
        return [_jsonable(x) for x in v]
    if isinstance(v, dict):
        return {str(k): _jsonable(x) for k, x in v.items()}
    if isinstance(v, (bool, int, float, str)) or v is None:
        return v
    return str(v)


def _proc_id(target):
    o = _resolve(target)
    return getattr(o, 'id_data', o)


def _record_proc(target, entry):
    idb = _proc_id(target)
    lst = json.loads(idb.get(PROCS_PROP, '[]'))
    lst.append(_jsonable(entry))
    idb[PROCS_PROP] = json.dumps(lst)


def procs(target):
    """The procedural calls logged on `target` (`stagger` / `wiggle` / `loop` / `follow_path`), oldest first, as a list of dicts
    ``{'fn': name, ...parameters}``. Saved with the file; [] when none. A log only: the live state is the modifiers / constraints."""
    return json.loads(_proc_id(target).get(PROCS_PROP, '[]'))


def _is_layer(target, o):
    return isinstance(target, (core.Layer, core.Group)) or (isinstance(o, bpy.types.Object) and 'k2d_z' in o)


def _find_fc(idb, path, index):
    ad = getattr(idb, 'animation_data', None)
    if not (ad and ad.action):
        return None
    for fc in _fcurves(ad.action):
        if fc.data_path == path and (index < 0 or fc.array_index == index):
            return fc
    return None


def _frame_range(frames):
    if not (isinstance(frames, (tuple, list)) and len(frames) == 2):
        raise TypeError('frames = (first, last), inclusive')
    f0, f1 = float(frames[0]), float(frames[1])
    if f1 < f0:
        raise ValueError('frames: last < first')
    return f0, f1


# ---------------------------------------------------------------- stagger

def stagger_frames(n, every=1.0, start=0.0, order='index', seed=0):
    """Start frame of each of `n` items: ``start + rank[i] * every``. order: 'index' (rank = i), 'reverse' (n-1-i), 'center'
    (|i - (n-1)/2| minus its minimum: the middle starts first), 'edges' (its maximum minus |i - (n-1)/2|: both ends first),
    'random' (``perm = list(range(n)); random.Random(seed).shuffle(perm)``; item perm[k] gets rank k), or a list of n numbers
    (explicit ranks)."""
    n = int(n)
    if isinstance(order, str):
        o = order.strip().lower()
        if o == 'index':
            ranks = list(range(n))
        elif o == 'reverse':
            ranks = [n - 1 - i for i in range(n)]
        elif o in ('center', 'edges'):
            d = [abs(i - (n - 1) / 2.0) for i in range(n)]
            ranks = [x - min(d) for x in d] if o == 'center' else [max(d) - x for x in d]
        elif o == 'random':
            import random
            perm = list(range(n))
            random.Random(seed).shuffle(perm)
            ranks = [0] * n
            for k, i in enumerate(perm):
                ranks[i] = k
        else:
            raise ValueError(f'stagger order {order!r}: use {STAGGER_ORDERS} or a list of ranks')
    else:
        ranks = [float(r) for r in order]
        if len(ranks) != n:
            raise ValueError(f'stagger: {len(ranks)} ranks for {n} items')
    return [float(start) + float(r) * float(every) for r in ranks]


def _apply_spec(layer, spec, f0):
    for item in spec:
        if not (isinstance(item, (tuple, list)) and len(item) in (3, 4)):
            raise TypeError('stagger spec item = (prop, value, at[, curve])')
        prop, value, at = item[0], item[1], float(item[2])
        kw = {'curve': item[3]} if len(item) == 4 else {}
        f = f0 + at
        if prop == 'opacity':
            core.key_opacity(layer, value, f, **kw)
        elif prop == 'blur':
            core.key_blur(layer, value, f, **kw)
        elif prop == 'offset':
            core.key_offset(layer, value[0], value[1], f, **kw)
        elif prop == 'position':
            key_position(layer, value[0], value[1], f, **kw)
        elif prop == 'scale':
            sx, sy = (value, value) if isinstance(value, (int, float)) else value
            key_scale(layer, sx, sy, f, **kw)
        elif prop == 'rotation':
            key_rotation(layer, value, f, **kw)
        elif prop == 'skew':
            key_skew(layer, value[0], value[1], f, **kw)
        else:
            raise ValueError(f"stagger spec prop {prop!r}: use 'opacity', 'blur', 'offset', 'position', 'scale', 'rotation', 'skew'")


def stagger(layers, key_fn, every=1.0, start=None, order='index', seed=0):
    """Run the same keys on every layer, each shifted in time (GSAP ``stagger``, Remotion ``delay = i * every``).

    key_fn: a function ``key_fn(layer, frame)`` that writes keys relative to `frame`, or a data list of
    ``(prop, value, at[, curve])`` with prop 'opacity' / 'blur' (number), 'offset' / 'position' ((x, y) px; `core.key_offset` /
    `anim.key_position`), 'scale' (s or (sx, sy)), 'rotation' (degrees), 'skew' ((sx_deg, sy_deg)); ``at`` = frames after the layer's
    start; `curve` as everywhere (left out = that key function's default). Layer i starts at ``stagger_frames(...)[i]`` (start
    default = scene start). Ordinary keys only. Returns ``[(layer, start_frame), ...]`` in the input order."""
    layers = list(layers)
    if start is None:
        start = bpy.context.scene.frame_start
    starts = stagger_frames(len(layers), every, start, order, seed)
    spec = None if callable(key_fn) else list(key_fn)
    for i, (L, f) in enumerate(zip(layers, starts)):
        if spec is None:
            key_fn(L, f)
        else:
            _apply_spec(L, spec, f)
        _record_proc(L, {'fn': 'stagger', 'index': i, 'frame': f, 'every': every, 'start': start,
                         'order': order if isinstance(order, str) else list(order), 'seed': seed,
                         'keys': spec if spec is not None else getattr(key_fn, '__name__', 'key_fn')})
    return list(zip(layers, starts))


# ---------------------------------------------------------------- wiggle (F-curve Noise modifier)

def _ensure_fc(t, prop, index, frame):
    """The fcurve of one component; when the property has no keys yet, one key of its current value at `frame` (constant
    extrapolation keeps it as the base value everywhere)."""
    path = _path(t, prop)
    fc = _find_fc(t.id_data, path, index)
    if fc is None or not fc.keyframe_points:
        if index >= 0:
            t.keyframe_insert(data_path=prop, index=index, frame=frame)
        else:
            t.keyframe_insert(data_path=prop, frame=frame)
        fc = _find_fc(t.id_data, path, index)
        for kp in fc.keyframe_points:
            kp.interpolation = 'CONSTANT'
    return fc


def _remove_modifiers(fc, matches):
    old = [m for m in fc.modifiers if matches(m)]
    for m in old:
        fc.modifiers.remove(m)
    return len(old)


def _noise(fc, strength, scale, phase, octaves, amp_mult, f0, f1, limits=None):
    _remove_modifiers(fc, lambda m: m.type in ('NOISE', 'LIMITS') and m.name.startswith('k2d_wiggle'))
    m = fc.modifiers.new('NOISE')
    m.name = 'k2d_wiggle'
    m.blend_type = 'REPLACE'
    m.strength = float(strength)
    m.scale = float(scale)
    m.phase = float(phase)
    m.offset = 0.0
    m.depth = max(0, int(octaves) - 1)
    m.lacunarity = 2.0
    m.roughness = float(amp_mult)
    if f0 is not None:
        m.use_restricted_range = True
        m.frame_start, m.frame_end = f0, f1
    if limits is not None:
        lm = fc.modifiers.new('LIMITS')
        lm.name = 'k2d_wiggle_limits'
        lm.use_min_y = lm.use_max_y = True
        lm.min_y, lm.max_y = limits
    fc.update()
    return m


def wiggle(target, prop, amplitude, frequency, frames=None, seed=0, octaves=1, amp_mult=0.5):
    """AE ``wiggle(freq, amp, octaves, amp_mult)`` as Blender's F-curve **Noise modifier** (Graph Editor > Modifiers, tweakable).

    Mapping (looks like AE, numbers not identical): blend 'Replace' (noise centred on the curve), strength = 3 * amplitude (Blender's
    noise then peaks at about +-amplitude), scale = 1.5 * fps / frequency frames (about `frequency` swings per second), phase =
    1 + 10 * seed + 3 * channel (a different noise per seed and per x / y), depth = octaves - 1, lacunarity 2, roughness = amp_mult.
    frames = (first, last) -> the modifier's restricted frame range (None = always). The noise rides on whatever the property already
    does (its keys); an unkeyed property first gets one constant key of its current value.

    target / prop: a layer or group with prop 'position' (anchor px; amplitude a number or (ax, ay); channels 0 / 1), 'x', 'y',
    'rotation' (degrees), 'scale' (factor; the same noise on x and y) or 'opacity' (plus a Limits modifier 0..1); position / rotation /
    scale go on the `anim.rig` pivot. Any other target (object, ID, node socket) with an RNA data path: channel = array index,
    amplitude a number or one per component (Blender units). Calling it again replaces the toolkit's noise on that property.
    Returns the list of Noise modifiers."""
    sc = bpy.context.scene
    fps = sc.render.fps / sc.render.fps_base
    f0, f1 = _frame_range(frames) if frames is not None else (None, None)
    base = f0 if f0 is not None else sc.frame_start
    scale = NOISE_CROSSINGS * fps / float(frequency)
    o = _resolve(target)

    def amp(ch):
        return float(amplitude) if isinstance(amplitude, (int, float)) else float(amplitude[ch])

    def phase(ch):
        return 1.0 + 10.0 * seed + 3.0 * ch

    mods = []
    if _is_layer(target, o) and prop in WIGGLE_PROPS:
        if prop == 'opacity':
            if core._is_group(o):
                t, p = o, f'["{core.OPACITY_PROP}"]'
            else:
                t, p = (target.opacity_socket if isinstance(target, core.Layer)
                        else o.active_material.node_tree.nodes['Opacity'].inputs[1]), 'default_value'
            mods.append(_noise(_ensure_fc(t, p, -1, base), NOISE_STRENGTH * amp(0), scale, phase(0), octaves, amp_mult, f0, f1,
                               limits=(0.0, 1.0)))
        else:
            emp = rig(target)
            if prop in ('position', 'x', 'y'):
                for c in {'position': (0, 1), 'x': (0,), 'y': (1,)}[prop]:
                    a = amp(c) if prop == 'position' else amp(0)
                    mods.append(_noise(_ensure_fc(emp, 'location', c, base), NOISE_STRENGTH * a * S, scale, phase(c),
                                       octaves, amp_mult, f0, f1))
            elif prop == 'rotation':
                mods.append(_noise(_ensure_fc(emp, 'rotation_euler', 2, base), NOISE_STRENGTH * math.radians(amp(0)), scale,
                                   phase(0), octaves, amp_mult, f0, f1))
            else:
                for c in (0, 1):
                    mods.append(_noise(_ensure_fc(emp, 'scale', c, base), NOISE_STRENGTH * amp(0), scale, phase(0),
                                       octaves, amp_mult, f0, f1))
    else:
        t = o
        cur = t[prop[2:-2]] if prop.startswith('["') else t.path_resolve(prop)
        n = len(cur) if hasattr(cur, '__len__') and not isinstance(cur, str) else 0
        for c in (range(n) if n else [-1]):
            ch = max(c, 0)
            mods.append(_noise(_ensure_fc(t, prop, c, base), NOISE_STRENGTH * amp(ch), scale, phase(ch), octaves, amp_mult, f0, f1))
    _record_proc(target, {'fn': 'wiggle', 'prop': prop, 'amplitude': amplitude, 'frequency': frequency,
                          'frames': None if f0 is None else [f0, f1], 'seed': seed, 'octaves': octaves, 'amp_mult': amp_mult})
    return mods


# ---------------------------------------------------------------- loop (Cycles modifier)

def _select(target, path, who):
    """The keyed properties of `target` that `path` names (the `clear_keys` rules): [{'label', 'idb', 'dp', 'role'}]."""
    roles = _roles(target)
    items = _keyed(roles)
    node = roles[3]
    is_sock = isinstance(node, bpy.types.NodeSocket)
    if path is None or (is_sock and path == 'default_value'):
        return items
    p = str(path).strip()
    hit = [i for i in items if i['label'] == p or i['dp'] == p]
    if not hit:
        hit = [i for i in items if i['label'].lower() == p.lower()]
    if not hit and node is not None and not is_sock:
        hit = [i for i in items if _input_name(node, i['dp']) == p]
        if not hit and not any(s.name == p for s in node.inputs):
            raise ValueError(f'{who}: no input {p!r} on node {node.name!r}')
    elif not hit and not _is_known(roles, p):
        raise ValueError(f'{who}: no property {p!r} on {getattr(target, "name", target)!r}; keyed: '
                         f'{[i["label"] for i in items]}')
    return hit


def loop(target, prop=None, mode='repeat', count=None, before=None, before_count=None):
    """Repeat keys after their last key with Blender's F-curve **Cycles modifier** (AE ``loopOut``, Remotion ``<Loop>``); the cycle
    is the span first key -> last key of each fcurve.

    prop: None = every keyed property of the target, else a `readback` path as in `clear_keys` ('rig.position', 'Opacity',
    '<Node>.<Input>', a raw data path). mode: 'repeat' (Cycles 'Repeat Motion', AE ``loopOut('cycle')``), 'offset' ('Repeat with
    Offset': each cycle starts where the last ended, AE ``loopOut('offset')``), 'pingpong' ('Repeat Mirrored', AE
    ``loopOut('pingpong')``), None = remove the loop. count: total plays including the first (Remotion ``times``), None = forever;
    after the last play the value holds the LAST key's value (Blender behaviour, also after an even number of pingpong plays).
    before: the same modes BEFORE the first key (AE ``loopIn('cycle' | 'offset' | 'pingpong')``: the Cycles modifier's Before
    Mode); None (default) = no loop before, exactly as without this parameter. before_count = plays before the first key,
    counting the first (None = forever). ``loop(L, p, None, before='repeat')`` = loopIn only; mode and before together = loopIn +
    loopOut on one modifier.
    Keys are untouched (`readback.describe` shows the first cycle only); `loop_info` reads the modifiers back.
    Returns ``[{'path', 'data_path', 'id', 'mode', 'count'}]`` (plus 'before', 'before_count' when `before` is given)."""
    if mode is not None and mode not in LOOP_MODES:
        raise ValueError(f'loop mode {mode!r}: use {tuple(LOOP_MODES)} or None')
    if before is not None and before not in LOOP_MODES:
        raise ValueError(f'loop before {before!r}: use {tuple(LOOP_MODES)} or None')
    if count is not None and (int(count) != count or count < 1):
        raise ValueError('loop count = total plays, an integer >= 1 (None = forever)')
    if before_count is not None and (int(before_count) != before_count or before_count < 1):
        raise ValueError('loop before_count = total plays, an integer >= 1 (None = forever)')
    after_on = mode is not None and count != 1
    before_on = before is not None and before_count != 1
    out = []
    for it in _select(target, prop, 'loop'):
        done = False
        for fc, owner, drv in _action_fcurves(it['idb']):
            if drv or fc.data_path != it['dp']:
                continue
            _remove_modifiers(fc, lambda m: m.type == 'CYCLES')
            if not (after_on or before_on) or len(fc.keyframe_points) < 2:
                continue
            m = fc.modifiers.new('CYCLES')
            m.mode_before = LOOP_MODES[before] if before_on else 'NONE'
            m.mode_after = LOOP_MODES[mode] if after_on else 'NONE'
            m.cycles_before = 0 if (not before_on or before_count is None) else int(before_count) - 1
            m.cycles_after = 0 if (not after_on or count is None) else int(count) - 1
            fc.update()
            done = True
        row = {'path': it['label'], 'data_path': it['dp'], 'id': it['idb'].name,
               'mode': mode if (done and after_on) else None, 'count': count if (done and after_on) else None}
        if before is not None:
            row.update(before=before if (done and before_on) else None,
                       before_count=before_count if (done and before_on) else None)
        out.append(row)
    entry = {'fn': 'loop', 'prop': prop, 'mode': mode, 'count': count}
    if before is not None:
        entry.update(before=before, before_count=before_count)
    _record_proc(target, entry)
    return out


def loop_info(target):
    """Loops on the target's keyed properties, read from the Cycles modifiers themselves (hand-made ones too):
    ``[{'path', 'data_path', 'mode': 'repeat' / 'offset' / 'pingpong', 'count': total plays or None, 'span': [first, last]}]``;
    a modifier that also loops before the first key adds ``'before'`` (mode) and ``'before_count'``; 'mode' is None when it
    loops only before."""
    out, seen = [], set()
    names = {v: k for k, v in LOOP_MODES.items()}
    for it in _keyed(_roles(target)):
        for fc, owner, drv in _action_fcurves(it['idb']):
            if drv or fc.data_path != it['dp'] or (it['role'], it['dp']) in seen:
                continue
            for m in fc.modifiers:
                if m.type == 'CYCLES':
                    seen.add((it['role'], it['dp']))
                    kps = sorted(k.co[0] for k in fc.keyframe_points)
                    row = {'path': it['label'], 'data_path': it['dp'],
                           'mode': None if m.mode_after == 'NONE' else names.get(m.mode_after, m.mode_after.lower()),
                           'count': None if (m.cycles_after == 0 or m.mode_after == 'NONE') else m.cycles_after + 1,
                           'span': [kps[0], kps[-1]] if kps else None}
                    if m.mode_before != 'NONE':
                        row.update(before=names.get(m.mode_before, m.mode_before.lower()),
                                   before_count=None if m.cycles_before == 0 else m.cycles_before + 1)
                    out.append(row)
                    break
    return out


# ---------------------------------------------------------------- follow_path (Follow Path constraint on a Bezier curve)

def _path_splines(d_or_points):
    """-> [(bezier points [(co, handle_left, handle_right)], cyclic)] in frame px. SVG path data via `shape.parse_path` (Q and A
    become cubics, lines get straight handles), or a point list (one open spline with straight segments)."""
    def line(p, q):
        return (p[0] + (q[0] - p[0]) / 3, p[1] + (q[1] - p[1]) / 3), (p[0] + 2 * (q[0] - p[0]) / 3, p[1] + 2 * (q[1] - p[1]) / 3)

    if not isinstance(d_or_points, str):
        pts = [(float(p[0]), float(p[1])) for p in d_or_points]
        if len(pts) < 2:
            raise ValueError('follow_path needs at least two points')
        segs = [('L', p[0], p[1]) for p in pts[1:]]
        cmds = [('M', pts[0][0], pts[0][1])] + segs
    else:
        from . import shape
        cmds = []
        for sg in shape.parse_path(d_or_points):
            cmds += shape._arc_cubics(sg) if sg[0] == 'A' else [sg]
    splines, cur, pos, start = [], None, (0.0, 0.0), (0.0, 0.0)
    for sg in cmds:
        k = sg[0]
        if k == 'M':
            pos = start = (sg[1], sg[2])
            cur = None
            continue
        if k == 'Z':
            if cur is not None:
                if math.hypot(pos[0] - start[0], pos[1] - start[1]) > 1e-9:
                    h1, h2 = line(pos, start)
                    cur[0][-1][2] = h1
                    cur[0].append([start, h2, start])
                first, last = cur[0][0], cur[0][-1]
                if math.hypot(first[0][0] - last[0][0], first[0][1] - last[0][1]) < 1e-9 and len(cur[0]) > 1:
                    first[1] = last[1]          # merge the closing point into the first: its left handle
                    cur[0].pop()
                cur[1] = True
            pos, cur = start, None
            continue
        if cur is None:
            cur = [[[pos, pos, pos]], False]
            splines.append(cur)
        if k == 'L':
            q = (sg[1], sg[2])
            h1, h2 = line(pos, q)
        elif k == 'Q':
            q = (sg[3], sg[4])
            h1 = (pos[0] + 2 / 3 * (sg[1] - pos[0]), pos[1] + 2 / 3 * (sg[2] - pos[1]))
            h2 = (q[0] + 2 / 3 * (sg[1] - q[0]), q[1] + 2 / 3 * (sg[2] - q[1]))
        else:                                   # 'C'
            q, h1, h2 = (sg[5], sg[6]), (sg[1], sg[2]), (sg[3], sg[4])
        cur[0][-1][2] = h1
        cur[0].append([q, h2, q])
        pos = q
    splines = [(sp, cyc) for sp, cyc in splines if len(sp) > 1 or cyc]
    if not splines:
        raise ValueError('follow_path: the path has no segments')
    return splines


def _path_curve(name, d_or_points):
    """Bezier curve object (frame px -> BU) for the path; resolution from the longest segment (about 2 px per sample)."""
    splines = _path_splines(d_or_points)
    if len(splines) > 1:
        import warnings
        warnings.warn(f'follow_path: {len(splines)} subpaths; Follow Path uses the first one only', stacklevel=3)
    sp, cyc = splines[0]
    if cyc:                     # Blender starts a cyclic path at the spline's LAST point: put the SVG start last
        sp = sp[1:] + sp[:1]
    cu = bpy.data.curves.new(name, 'CURVE')
    cu.dimensions = '3D'
    cu.use_path = True
    cu.twist_mode = 'Z_UP'
    longest = 0.0
    bs = cu.splines.new('BEZIER')
    bs.bezier_points.add(len(sp) - 1)
    for bp, (co, hl, hr) in zip(bs.bezier_points, sp):
        bp.handle_left_type = bp.handle_right_type = 'FREE'
        bp.co = (co[0] * S, -co[1] * S, 0.0)
        bp.handle_left = (hl[0] * S, -hl[1] * S, 0.0)
        bp.handle_right = (hr[0] * S, -hr[1] * S, 0.0)
    pts = [p for p, _, _ in sp]
    for a, b in zip(pts, pts[1:] + ([pts[0]] if cyc else [])):
        longest = max(longest, math.hypot(b[0] - a[0], b[1] - a[1]))
    bs.use_cyclic_u = bool(cyc)
    bs.resolution_u = int(min(1024, max(12, math.ceil(longest / 2.0))))
    obj = bpy.data.objects.new(name, cu)
    obj.hide_render = True
    bpy.context.scene.collection.objects.link(obj)
    return obj


def follow_path(layer, d_or_points, frames, curve=None, orient=False, offset=0.0, anchor=None, duration=100.0):
    """Move the layer's anchor along a path with Blender's native **Follow Path** constraint (CSS ``offset-path`` +
    ``offset-distance``, AE auto-orient).

    d_or_points: SVG path data (every command `shape.parse_path` reads; arcs become cubics) or ``[(x, y), ...]`` (straight segments).
    It becomes a Bezier curve object ``<layer>.path`` (hidden in renders, editable in Blender). The pivot (`anim.rig`, anchor
    default = layer centre) gets a constraint ``k2d_follow`` targeting it; its own location is set to 0 in x, y, so the anchor sits ON
    the curve. Timing: the curve's ``eval_time`` (Path Animation, ``path_duration = duration``) is keyed ``offset * duration`` at
    first and ``(offset + 1) * duration`` at last with `curve` (None = linear; any `parse_curve` value). Blender places the anchor at
    that fraction of the curve's arc length (wraps on a closed path; clamped on an open one). orient: False, True (constraint
    'Follow Curve': rotation = direction of travel, CSS ``offset-rotate: auto``) or a number (auto plus that many degrees; written
    as the pivot's own rotation). Returns the curve object.

    Limits: the pivot must not already have rig.position keys (raises); the curve is in frame coordinates, so a group / parallax
    parent that rotates or scales the layer is applied before the path offset (pure translation composes correctly); Blender
    smooths the tangent over a few samples (about 2 px) at sharp corners."""
    f0, f1 = _frame_range(frames)
    emp = rig(layer, anchor)
    if _find_fc(emp, 'location', 0) or _find_fc(emp, 'location', 1):
        raise ValueError(f'{emp.name}: follow_path needs a pivot without rig.position keys (clear them with anim.clear_keys)')
    o = _resolve(layer)
    old = emp.constraints.get(FOLLOW_CON)
    if old is not None:
        cobj = old.target
        emp.constraints.remove(old)
        if cobj is not None and cobj.get('k2d_follow_of') == o.name:
            cu = cobj.data
            bpy.data.objects.remove(cobj)
            if cu.users == 0:
                bpy.data.curves.remove(cu)
    cobj = _path_curve(f'{o.name}.path', d_or_points)
    cobj['k2d_follow_of'] = o.name
    cu = cobj.data
    cu.path_duration = int(round(duration))
    cu.use_path_clamp = not cu.splines[0].use_cyclic_u
    emp.location = (0.0, 0.0, emp.location.z)
    con = emp.constraints.new('FOLLOW_PATH')
    con.name = FOLLOW_CON
    con.target = cobj
    con.use_fixed_location = False
    con.offset = 0.0
    con.forward_axis = 'FORWARD_X'
    con.up_axis = 'UP_Z'
    con.use_curve_follow = orient is not False and orient is not None
    if con.use_curve_follow and orient is not True:
        emp.rotation_euler = (0.0, 0.0, -math.radians(float(orient)))
    D = cu.path_duration
    c = 'linear' if curve is None else curve
    if f1 > f0:
        _key(cu, 'eval_time', float(offset) * D, f0, c)
        _key(cu, 'eval_time', (float(offset) + 1.0) * D, f1, 'linear', record=False)
    else:
        _key(cu, 'eval_time', (float(offset) + 1.0) * D, f0, 'step')
    _record_proc(layer, {'fn': 'follow_path', 'path': d_or_points if isinstance(d_or_points, str) else [list(p) for p in d_or_points],
                         'frames': [f0, f1], 'curve': curve if curve is None or isinstance(curve, (str, dict)) else list(curve),
                         'orient': orient, 'offset': offset, 'anchor': list(anchor_of(layer)), 'curve_object': cobj.name})
    return cobj


# ---------------------------------------------------------------- skew (keyed custom properties -> drivers -> Copy Transforms)

def _skew_rig(o, anchor_px):
    """Two helper empties ``<name>.skew`` (A: location, rotation, scale) and ``<name>.skew.r`` (B, child of A: rotation) whose
    channels are DRIVEN by the layer's ``k2d_skew_x`` / ``k2d_skew_y`` (degrees) so that B's world matrix is the shear about the anchor;
    a Copy Transforms constraint ``k2d_skew`` (target B, 'Before Original (Full)', owner Local, target World) puts it inside the pivot.
    Driver expressions are Blender 'simple expressions' (no Python auto-run needed)."""
    name = o.get('k2d_anim_skew_rig')
    if name and name in bpy.data.objects:
        return bpy.data.objects[name]
    for p in SKEW_PROPS:
        if p not in o:
            o[p] = 0.0
        o.id_properties_ui(p).update(min=-89.0, max=89.0, soft_min=-60.0, soft_max=60.0,
                                     description='skew angle in degrees (CSS skew); keyed by anim.key_skew')
    A = bpy.data.objects.new(f'{o.name}.skew', None)
    B = bpy.data.objects.new(f'{o.name}.skew.r', None)
    for e in (A, B):
        e.empty_display_type = 'PLAIN_AXES'
        e.empty_display_size = 0.1
        bpy.context.scene.collection.objects.link(e)
    B.parent = A
    B.matrix_parent_inverse = Matrix.Identity(4)
    abx, aby = anchor_px[0] * S, -anchor_px[1] * S
    tx, ty = 'tan(radians(x))', 'tan(radians(y))'
    G, H = f'(-({tx} + {ty}) / 2)', f'(({tx} - {ty}) / 2)'
    a1, a2 = f'atan2({G}, 0)', f'atan2({H}, 1)'
    Q, R = f'sqrt(1 + {H} * {H})', f'abs({G})'
    exprs = [(A, 'location', 0, f'{tx} * {aby!r}'), (A, 'location', 1, f'{ty} * {abx!r}'),
             (A, 'rotation_euler', 2, f'({a2} + {a1}) / 2'), (A, 'scale', 0, f'{Q} + {R}'), (A, 'scale', 1, f'{Q} - {R}'),
             (B, 'rotation_euler', 2, f'({a2} - {a1}) / 2')]
    for obj, prop, idx, ex in exprs:
        d = obj.driver_add(prop, idx).driver
        d.type = 'SCRIPTED'
        for vn, p in (('x', SKEW_PROPS[0]), ('y', SKEW_PROPS[1])):
            v = d.variables.new()
            v.name = vn
            v.type = 'SINGLE_PROP'
            v.targets[0].id = o
            v.targets[0].data_path = f'["{p}"]'
        d.expression = ex
    con = o.constraints.new('COPY_TRANSFORMS')
    con.name = SKEW_CON
    con.target = B
    con.mix_mode = 'BEFORE_FULL'
    con.owner_space = 'LOCAL'
    con.target_space = 'WORLD'
    o['k2d_anim_skew_rig'] = A.name
    return A


def key_skew(layer, sx_deg, sy_deg, frame, curve=None, anchor=None):
    """CSS ``skew(sx, sy)`` about the anchor at `frame`: x' = x + tan(sx) y, y' = tan(sy) x + y (px, y down, relative to the anchor),
    applied before the pivot's scale and rotation (CSS ``rotate() scale() skew()``). Keys the layer's custom properties
    ``k2d_skew_x`` / ``k2d_skew_y`` (degrees; tweak them in Blender's Object properties > Custom Properties or the Graph Editor) with
    `curve` (None = hard cut; CSS names / cubic-bezier as everywhere, the angles are eased like CSS interpolates skew()). Layers and
    groups. `readback.describe` lists them as keys ``["k2d_skew_x"]`` / ``["k2d_skew_y"]``. Returns the helper empty A."""
    emp = rig(layer, anchor)
    o = _resolve(layer)
    A = _skew_rig(o, tuple(emp['k2d_anim_anchor']))
    c = 'step' if curve is None else curve
    for p, v in zip(SKEW_PROPS, (sx_deg, sy_deg)):
        o[p] = float(v)
        o.keyframe_insert(data_path=f'["{p}"]', frame=frame)
        _store(o, f'["{p}"]', frame, parse_curve(c))
        core._set_key_interpolation(o, f'["{p}"]', frame, 'CONSTANT' if parse_curve(c) == 'step' else 'LINEAR')
        _rebuild(o, f'["{p}"]')
    return A


def skew_info(layer):
    """``{'skew_x', 'skew_y'}``: each the current value (deg) or, when keyed, ``{'frames', 'values', 'curves'}``; None without skew."""
    o = _resolve(layer)
    if SKEW_CON not in o.constraints:
        return None
    out = {}
    for p in SKEW_PROPS:
        fc = _find_fc(o, f'["{p}"]', -1)
        if fc is None or not fc.keyframe_points:
            out[p[4:]] = float(o.get(p, 0.0))
            continue
        kps = sorted(fc.keyframe_points, key=lambda k: k.co[0])
        st = _stored(o, f'["{p}"]')
        out[p[4:]] = {'frames': [k.co[0] for k in kps], 'values': [k.co[1] for k in kps],
                      'curves': [st.get(_fkey(k.co[0]), 'step') for k in kps[:-1]]}
    return out


# ---------------------------------------------------------------- shake (Fusion Shake modifier) and parenting (AE pick-whip)

def shake(target, amplitude_px, rotation_deg=0.0, frequency=2.0, seed=0, frames=None, octaves=1, amp_mult=0.5):
    """Fusion **Shake** modifier (on a layer's Center and Angle) as `wiggle` calls: F-curve Noise modifiers on the `rig` pivot's
    x / y location (`amplitude_px`, a number or (ax, ay) px; 0 = none) and on its rotation (`rotation_deg`; 0 = none).

    Mapping (a look-alike; Fusion's own random curve differs): amplitude_px = (Maximum - Minimum) / 2 * frame width (Fusion
    positions are 0..1 of the width), rotation_deg = (Maximum - Minimum) / 2 of the Angle shake, frequency (swings per second)
    = fps / Smoothness (a guess: Smoothness is about the frames between new random targets), seed = Random Seed (rotation uses
    seed + 0.5, so it does not move in step with x). The shake is centred on the layer's own animation (the Noise modifier
    works around the keyed curve), so Fusion's offset of the centre, (Maximum + Minimum) / 2 - 0.5, is a `key_position` move.
    Fusion 'Lock X and Y' (one noise for both axes) is not supported. Returns the Noise modifiers."""
    mods = []
    if not (isinstance(amplitude_px, (int, float)) and float(amplitude_px) == 0.0):
        mods += wiggle(target, 'position', amplitude_px, frequency, frames=frames, seed=seed, octaves=octaves,
                       amp_mult=amp_mult)
    if float(rotation_deg) != 0.0:
        mods += wiggle(target, 'rotation', float(rotation_deg), frequency, frames=frames, seed=seed + 0.5, octaves=octaves,
                       amp_mult=amp_mult)
    _record_proc(target, {'fn': 'shake', 'amplitude_px': amplitude_px, 'rotation_deg': rotation_deg, 'frequency': frequency,
                          'seed': seed, 'frames': None if frames is None else list(frames)})
    return mods


PARENT_PROP = 'k2d_anim_parent'


def _world_at(o, frame):
    """Evaluated matrix_world of `o` at `frame` (from the depsgraph of a view layer that holds it); the frame is restored."""
    sc = bpy.context.scene
    cur, sub = sc.frame_current, sc.frame_subframe
    fi = int(math.floor(frame))
    sc.frame_set(fi, subframe=float(frame) - fi)
    dg = None
    for vl in sc.view_layers:
        if o.name in vl.objects:
            dg = vl.depsgraph
            break
    if dg is None:
        dg = bpy.context.evaluated_depsgraph_get()
    dg.update()
    m = o.evaluated_get(dg).matrix_world.copy()
    sc.frame_set(cur, subframe=sub)
    return m


def parent_of(child):
    """Name of the object `parent` hung the child on, or None."""
    return _resolve(child).get(PARENT_PROP) or None


def parent(child, parent_obj, frame=None, anchor=None):
    """AE **Parenting** (pick-whip): from now on the child follows every transform of `parent_obj` (native object parenting,
    Object Properties > Relations in Blender).

    child        a layer or group. It is rigged first (`rig(child, anchor)`: the pivot is created if needed) and the pivot (or
                 the parallax empty above it) is what gets parented, so `key_position / key_scale / key_rotation / wiggle /
                 loop / shake` on the child keep working after parenting.
    parent_obj   a layer, a group or any object (e.g. an empty as AE's Null Object). The child follows the parent's whole world
                 transform: its `anim.key_*` pivot, `core.key_position`, its groups and parallax.
    frame        keep-transform frame (default: the scene's current frame): the parent inverse is set so the child does not
                 move at that frame (AE: pick-whip without Shift). The child's own keys stay in frame px of the parent's pose at
                 that frame.
    parent_obj None detaches the child: it goes back under its group (or the scene) and only its own keys move it.
    Rules: no cycles; a child inside a `core.group` can only get a parent inside the same group (it would leave the group's
    transform otherwise); an ungrouped child any parent. Call `core.group` and `parallax` on the child BEFORE `parent` (both
    re-parent the child's top helper). Visibility and opacity are not inherited (as in AE). Returns the parented object (the
    child's pivot or parallax empty)."""
    o = _resolve(child)
    if not isinstance(o, bpy.types.Object):
        raise TypeError('parent: child must be a layer, a group or an object')
    if parent_obj is None:
        top = core._top(o)
        if o.get(PARENT_PROP):
            g = o.get('k2d_group')
            top.parent = bpy.data.objects.get(g) if g else None
            top.matrix_parent_inverse = Matrix.Identity(4)
            del o[PARENT_PROP]
            _record_proc(child, {'fn': 'parent', 'parent': None})
        return top
    p = _resolve(parent_obj)
    if not isinstance(p, bpy.types.Object):
        raise TypeError('parent: parent_obj must be a layer, a group or an object')
    if p is o:
        raise ValueError('parent: a layer cannot be its own parent')
    rig(child, anchor)
    top = core._top(o)
    own, t = set(), o
    while t is not None:
        own.add(t.name)
        if t is top:
            break
        t = t.parent
    a = p
    while a is not None:
        if a.name in own:
            raise ValueError(f'parent: {p.name!r} hangs under {o.name!r} (a cycle)')
        a = a.parent
    g = o.get('k2d_group')
    if g:
        a = p.parent
        while a is not None and a.name != g:
            a = a.parent
        if a is None:
            raise ValueError(f'parent: {o.name!r} is in group {g!r}; its parent must be inside the same group')
    old = top.parent
    if old is not None and not (core._is_group(old) and old.name == g) and not o.get(PARENT_PROP):
        raise ValueError(f'{o.name} already has a parent ({old.name})')
    f = bpy.context.scene.frame_current if frame is None else frame
    old_w = _world_at(old, f) if old is not None else Matrix.Identity(4)
    new_inv = _world_at(p, f).inverted() @ old_w @ top.matrix_parent_inverse
    top.parent = p
    top.matrix_parent_inverse = new_inv
    o[PARENT_PROP] = p.name
    _record_proc(child, {'fn': 'parent', 'parent': p.name, 'frame': f})
    return top
