"""blender2dkits.gltf - a three.js scene (exported as glTF) as a layer.

    from blender2dkits import core, gltf
    sc = core.new_scene('demo', 1, 30)
    gltf.gltf_layer('logo3d', 'logo.gltf', frames=(1, 30), units_px=100, z=2)      # three.js unit 1 = 100 px
    core.render(sc, range(1, 31), 'out')

How it works (and why it is a baked sequence): the glTF is imported with Blender's own importer into a **private scene** (`k2d_gltf_*`,
removed again afterwards, with everything the importer added), mapped onto the toolkit's pixel space, rendered with Eevee to RGBA PNGs
(one per frame, cached by hash of the file + settings), and shown as an ordinary image-sequence layer (`sequence.sequence_layer`). So the
3D part never touches the 2D compositor: the layer takes z, opacity, the 16 blend modes, effects, blur, masks, mattes, groups, rigs,
save + reopen like any other layer, and a saved .blend does not carry the imported meshes. The alternative (importing into the layer
scene and giving it its own view layer) would have to teach the `finalize` view-layer builder about 3D objects and keep their
lights / cameras out of the other layers; the bake is deterministic and checkable frame by frame, which is what the toolkit is for.
Cost: one Eevee render per frame the first time (about 0.1-0.3 s at 1080p for a small scene), none after.

Mapping onto the toolkit (measured, docs/notes/threejs.md): the importer turns glTF Y-up into Blender Z-up, `(X, Y, Z) -> (X, -Z, Y)`.
All imported root objects get one parent empty with `rotation_euler = (-pi/2, 0, 0)`, `location = origin px` and scale
`units_px / 100`, so a point `(X, Y, 0)` of the three.js scene lands on frame pixel `(ox + units_px * X, oy - units_px * Y)`, the render
camera is the toolkit's orthographic 1 px = 0.01 BU camera cropped to `rect` (camera='toolkit'), or the camera of the file
(camera='file') with the importer's ortho / perspective bugs fixed. See ``docs/reference/scene_3d/gltf.md``.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import struct
import tempfile
from pathlib import Path

__all__ = ['gltf_layer', 'GltfError', 'set_cache_dir', 'cache_dir', 'inspect']

BAKE_VERSION = 1
CAMERAS = ('toolkit', 'file')


class GltfError(ValueError):
    pass


_cache_dir = None


def set_cache_dir(path):
    """Folder of the baked-frame cache. Default: ``$BLENDER2DKITS_GLTF_CACHE`` or ``<temp>/blender2dkits_gltf``."""
    global _cache_dir
    _cache_dir = Path(path) if path else None


def cache_dir():
    d = _cache_dir or Path(os.environ.get('BLENDER2DKITS_GLTF_CACHE') or Path(tempfile.gettempdir()) / 'blender2dkits_gltf')
    d.mkdir(parents=True, exist_ok=True)
    return d


# ---------------------------------------------------------------- reading the file

def _read_json(path):
    """The JSON part of a .gltf / .glb file (pure Python)."""
    b = Path(path).read_bytes()
    if b[:4] == b'glTF':
        length, ctype = struct.unpack_from('<II', b, 12)
        if ctype != 0x4E4F534A:
            raise GltfError('first GLB chunk is not JSON')
        return json.loads(b[20:20 + length].decode('utf8'))
    return json.loads(b.decode('utf8'))


def inspect(path):
    """What is in the file, as plain data: `{'cameras': [{'node', 'type', 'xmag', 'ymag', 'yfov', ...}], 'lights': n,
    'animations': [{'name', 'duration_s'}], 'external': [uris]}` (no Blender needed)."""
    j = _read_json(path)
    nodes = j.get('nodes', [])
    cams = []
    for i, n in enumerate(nodes):
        if 'camera' in n:
            c = dict(j['cameras'][n['camera']])
            d = {'node': n.get('name', f'node{i}'), 'type': c['type']}
            d.update({k: v for k, v in c.get(c['type'], {}).items()})
            cams.append(d)
    anims = []
    for a in j.get('animations', []):
        dur = 0.0
        for s in a.get('samplers', []):
            acc = j['accessors'][s['input']]
            dur = max(dur, float(acc.get('max', [0.0])[0]))
        anims.append({'name': a.get('name', ''), 'duration_s': dur})
    lights = len(j.get('extensions', {}).get('KHR_lights_punctual', {}).get('lights', []))
    ext = [x['uri'] for x in j.get('buffers', []) + j.get('images', []) if 'uri' in x and not x['uri'].startswith('data:')]
    return {'cameras': cams, 'lights': lights, 'animations': anims, 'external': ext,
            'unlit': 'KHR_materials_unlit' in j.get('extensionsUsed', [])}


def _file_hash(path):
    from urllib.parse import unquote
    p = Path(path)
    h = hashlib.sha1(p.read_bytes())
    for uri in inspect(p)['external']:
        q = p.parent / unquote(uri)
        if not q.is_file():
            raise GltfError(f'{p.name} refers to {uri}, which is not next to it')
        h.update(q.read_bytes())
    return h.hexdigest()


# ---------------------------------------------------------------- Blender side

_ID_COLLECTIONS = ('objects', 'meshes', 'materials', 'images', 'cameras', 'lights', 'actions', 'collections', 'node_groups',
                   'textures', 'worlds', 'curves', 'armatures', 'shape_keys')


def _snapshot():
    import bpy
    return {c: set(getattr(bpy.data, c).keys()) for c in _ID_COLLECTIONS if hasattr(bpy.data, c)}


def _clean_new(before):
    """Remove every datablock the import added (the .blend keeps only the baked sequence)."""
    import bpy
    for c in _ID_COLLECTIONS:
        if c not in before:
            continue
        coll = getattr(bpy.data, c)
        for name in [n for n in coll.keys() if n not in before[c]]:
            try:
                coll.remove(coll[name])
            except Exception:                       # noqa: BLE001  (already gone with its owner)
                pass


def _emissive(mat):
    """Principled material -> Emission of its base colour (the toolkit's unlit convention; glTF baseColor is linear and the
    Standard view transform encodes it, so the picture shows the sRGB code values)."""
    import bpy
    nt = mat.node_tree
    if nt is None:
        return
    pb = next((n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED'), None)
    out = next((n for n in nt.nodes if n.type == 'OUTPUT_MATERIAL'), None)
    if pb is None or out is None:
        return
    em = nt.nodes.new('ShaderNodeEmission')
    bc = pb.inputs['Base Color']
    if bc.links:
        nt.links.new(bc.links[0].from_socket, em.inputs['Color'])
    else:
        em.inputs['Color'].default_value = bc.default_value
    surf = em.outputs[0]
    al = pb.inputs['Alpha']
    if al.links or al.default_value < 1.0:
        tr = nt.nodes.new('ShaderNodeBsdfTransparent')
        mix = nt.nodes.new('ShaderNodeMixShader')
        if al.links:
            nt.links.new(al.links[0].from_socket, mix.inputs[0])
        else:
            mix.inputs[0].default_value = al.default_value
        nt.links.new(tr.outputs[0], mix.inputs[1])
        nt.links.new(em.outputs[0], mix.inputs[2])
        surf = mix.outputs[0]
    nt.links.new(surf, out.inputs['Surface'])


def _fix_camera(obj, info):
    """The importer's camera bugs (docs/notes/threejs.md): orthographic -> sensor_fit HORIZONTAL and ortho_scale = 2 * xmag
    (the importer uses 2 * max(xmag, ymag) with AUTO fit, right only for 16:9); perspective -> sensor_fit VERTICAL, angle_y = yfov."""
    cd = obj.data
    if info['type'] == 'orthographic':
        cd.type = 'ORTHO'
        cd.sensor_fit = 'HORIZONTAL'
        cd.ortho_scale = 2.0 * float(info['xmag'])
    else:
        cd.type = 'PERSP'
        cd.sensor_fit = 'VERTICAL'
        cd.angle_y = float(info['yfov'])
    if 'znear' in info:
        cd.clip_start = float(info['znear'])
    if info.get('zfar'):
        cd.clip_end = float(info['zfar'])


def _bake(path, folder, frames, first, w, h, rect, origin, units_px, camera, camera_name, unlit, samples):
    """Import `path` into a private scene and render `frames` (scene frame numbers; glTF time 0 = scene frame `first`) to
    folder/F####.png. Everything created is removed again."""
    import bpy
    from . import core
    main = bpy.context.scene
    before = _snapshot()
    sub = bpy.data.scenes.new('k2d_gltf_tmp')
    try:
        r = sub.render
        from . import devices, _render_jobs
        r.engine = main.render.engine
        devices.setup(sub)
        r.resolution_x, r.resolution_y, r.resolution_percentage = w, h, 100
        r.pixel_aspect_x = r.pixel_aspect_y = 1
        r.fps, r.fps_base = main.render.fps, main.render.fps_base          # BEFORE the import: key times = seconds x fps
        r.film_transparent = True
        r.filter_size = 0.0 if samples == 1 else 1.5
        r.use_motion_blur = False
        r.dither_intensity = 0
        sub.eevee.taa_render_samples = samples
        sub.display_settings.display_device = 'sRGB'
        sub.view_settings.view_transform = 'Standard'
        sub.view_settings.look = 'None'
        sub.view_settings.exposure, sub.view_settings.gamma = 0.0, 1.0
        im = r.image_settings
        im.file_format, im.color_mode, im.color_depth, im.compression = 'PNG', 'RGBA', '8', 15
        r.use_file_extension = True
        sub.frame_start, sub.frame_end = 0, max(frames) - first

        pre_objs = set(bpy.data.objects.keys())
        with bpy.context.temp_override(scene=sub, view_layer=sub.view_layers[0]):
            res = bpy.ops.import_scene.gltf(filepath=str(path))
        if 'FINISHED' not in res:
            raise GltfError(f'the glTF importer returned {res}')
        imported = [bpy.data.objects[n] for n in bpy.data.objects.keys() if n not in pre_objs]
        if not imported:
            raise GltfError('the glTF has no objects')
        roots = [o for o in imported if o.parent is None]
        # make sure everything is in the private scene (the importer's collection, or the scene collection)
        for o in imported:
            if sub.objects.get(o.name) is None:
                sub.collection.objects.link(o)
        has_light = any(o.type == 'LIGHT' for o in imported)
        if unlit is True or (unlit == 'auto' and not has_light):
            for m in {s.material for o in imported if o.type == 'MESH' for s in o.material_slots if s.material}:
                _emissive(m)

        info = inspect(path)['cameras']
        cam_objs = [o for o in imported if o.type == 'CAMERA']
        if camera == 'file':
            if not cam_objs:
                raise GltfError("the glTF has no camera: use camera='toolkit'")
            by_node = {}
            for o in cam_objs:
                base = re.sub(r'\.\d+$', '', o.name)
                for c in info:
                    if c['node'] in (o.name, base):
                        by_node[c['node']] = (o, c)
            if camera_name is not None:
                if camera_name not in by_node:
                    raise GltfError(f"camera '{camera_name}' not in the file (cameras: {sorted(by_node)})")
                cam_obj, cinfo = by_node[camera_name]
            else:
                cam_obj, cinfo = next(by_node[c['node']] for c in info if c['node'] in by_node)
            _fix_camera(cam_obj, cinfo)
            sub.camera = cam_obj
        else:
            rig = bpy.data.objects.new('k2d_gltf_rig', None)
            sub.collection.objects.link(rig)
            rig.rotation_euler = (-math.pi / 2, 0.0, 0.0)
            rig.location = (origin[0] * core.S, -origin[1] * core.S, 0.0)
            rig.scale = (units_px / 100.0,) * 3
            for o in roots:
                o.parent = rig                     # parent inverse stays identity: local transforms read in the glTF frame
            cd = bpy.data.cameras.new('k2d_gltf_cam')
            cd.type, cd.sensor_fit = 'ORTHO', 'HORIZONTAL'
            cd.ortho_scale = w * core.S
            cd.clip_start, cd.clip_end = 0.001, 1000.0
            co = bpy.data.objects.new('k2d_gltf_cam', cd)
            co.location = ((rect[0] + w / 2) * core.S, -(rect[1] + h / 2) * core.S, 100.0)
            sub.collection.objects.link(co)
            sub.camera = co
        folder.mkdir(parents=True, exist_ok=True)
        for f in frames:
            _render_jobs.gate(r.engine)
            r.filepath = str(folder / f'F{f:04d}')
            with bpy.context.temp_override(scene=sub, view_layer=sub.view_layers[0]):
                sub.frame_set(f - first)
                core._render_output(sub)
    finally:
        bpy.data.scenes.remove(sub)
        _clean_new(before)


def gltf_layer(name, path, rect=None, frames=None, units_px=100.0, origin=None, camera='toolkit', camera_name=None, z=1,
               opacity=1.0, blend='normal', effects=None, collection=None, blur=None, soft=None, pixelate=None,
               start_frame=None, unlit='auto', samples=1):
    """A glTF scene (e.g. exported by three.js `GLTFExporter`) as a layer.

    name, z, opacity, blend, effects, collection, blur, soft, pixelate: as every core layer.
    path        : .gltf / .glb. Textures and buffers next to it are read (their bytes are part of the cache key).
    rect        : (x, y, w, h) px of the layer in the frame (top-left origin); default the whole frame. The render is exactly
                  that region of the toolkit's view, at 1:1 pixels (`camera='toolkit'`), or the file camera's picture stretched
                  to it (`camera='file'`: keep w:h equal to the camera's aspect, other aspects are untested).
    frames      : None = the scene's frame range; an int; `(first, last)` inclusive; or a list / range of scene frames. Frames
                  outside are hidden.
    start_frame : scene frame at which glTF animation time 0 plays (default: first of `frames`); time = (frame - start_frame) / fps.
    units_px    : px per three.js unit (default 100: a 1920 x 1080 frame is 19.2 x 10.8 units), `camera='toolkit'` only.
    origin      : frame px (x, y) of the three.js origin (default: the centre of the scene frame), `camera='toolkit'` only.
                  A point (X, Y, 0) lands on (ox + units_px * X, oy - units_px * Y); +Z is toward the viewer (orthographic).
    camera      : 'toolkit' (default): ignore the file's cameras, render with the toolkit's orthographic camera through the
                  mapping above. 'file': render through the file's camera (`camera_name` picks one by node name, default the
                  first), with the importer's orthographic / perspective setup corrected; `units_px`, `origin` are not used.
    unlit       : 'auto' (default): if the file has no lights, every Principled material is replaced by an Emission of its base
                  colour (alpha kept), the toolkit's convention (colours show as their sRGB code values); `KHR_materials_unlit`
                  (three.js MeshBasicMaterial) is already unlit. True: always; False: keep the materials (you need lights).
    samples     : Eevee samples per frame, 1 (default) = hard pixel edges, deterministic and cheapest; >1 also uses a 1.5 px filter.
    Returns a `core.Layer` (kind 'gltf', `k2d_source` = JSON of these parameters + the file hash); `layer.bake` =
    ``{'folder', 'rendered', 'cached', 'frames'}``."""
    import bpy
    from . import core, devices, glsl, sequence
    if camera not in CAMERAS:
        raise ValueError(f'camera must be one of {CAMERAS}')
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(path)
    sc = bpy.context.scene
    W, H = sc.render.resolution_x, sc.render.resolution_y
    rect = tuple(float(v) for v in (rect or (0, 0, W, H)))
    w, h = int(round(rect[2])), int(round(rect[3]))
    if w < 1 or h < 1:
        raise ValueError('rect must be at least 1 px')
    origin = tuple(float(v) for v in (origin or (W / 2.0, H / 2.0)))
    fr = glsl._frames_list(frames, sc)
    first = start_frame if start_frame is not None else fr[0]
    fhash = _file_hash(path)
    fps = sc.render.fps / (sc.render.fps_base or 1.0)
    key = hashlib.sha1(json.dumps([BAKE_VERSION, fhash, units_px, origin, camera, camera_name, rect, w, h, fps, first, unlit,
                                   samples, sc.render.engine, devices._cache_settings(sc.render.engine), fr[0], fr[-1]]).encode()).hexdigest()[:20]
    folder = cache_dir() / f'gltf_{key}'
    missing = [f for f in fr if not (folder / f'F{f:04d}.png').is_file()]
    if missing:
        _bake(path, folder, missing, first, w, h, rect, origin, float(units_px), camera, camera_name, unlit, int(samples))
        still = [f for f in missing if not (folder / f'F{f:04d}.png').is_file()]
        if still:
            raise GltfError(f'the render wrote no file for frames {still}')
    layer = sequence.sequence_layer(name, str(folder / 'F%04d.png'), rect, z, start_frame=fr[0], hold='hide', opacity=opacity,
                                    blend=blend, blur=blur, soft=soft, numbers=(fr[0], fr[-1]), effects=effects,
                                    collection=collection)
    if pixelate:
        core.set_pixelate(layer, pixelate)
    src = {'path': str(path), 'file_hash': fhash, 'camera': camera, 'camera_name': camera_name, 'units_px': float(units_px),
           'origin': list(origin), 'size': [w, h], 'frames': [fr[0], fr[-1]], 'start_frame': first, 'fps': fps,
           'unlit': unlit, 'samples': int(samples), 'cache': str(folder)}
    layer.obj['k2d_kind'] = 'gltf'
    layer.obj['k2d_source'] = json.dumps(src)
    layer.bake = {'folder': str(folder), 'rendered': len(missing), 'cached': len(fr) - len(missing), 'frames': len(fr)}
    return layer
