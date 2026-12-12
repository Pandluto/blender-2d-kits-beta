# SPDX-License-Identifier: GPL-3.0-or-later
"""Perspective Blender scenes baked into ordinary 2D sequence layers."""
from __future__ import annotations

import hashlib
import json
import math
import os
import tempfile
import time
from pathlib import Path

__all__ = ['scene_layer', 'register_builder', 'camera_dolly_zoom', 'camera_zoom', 'volume_cloud',
           'glass_panel', 'water_surface', 'light_over_art']

_DEFAULT_CYCLES_SAMPLES = 32
_BUILDERS = {}


def register_builder(name, build, *, version=1):
    """Register build(ctx, **params). Bump version when helper code or external inputs change."""
    if not isinstance(name, str) or not name or not callable(build):
        raise ValueError('register_builder requires a name and callable')
    _BUILDERS[name] = (build, version)


def camera_dolly_zoom(frames, distances, *, target, lens=50, curve=None):
    """Face straight down at target, keeping lens / distance fixed across the key segments.

    Keys are linear by default. ``curve`` (any name `curves.value` knows, e.g. ``'cinema'``) shapes every segment; the
    subject size stays fixed under any curve, because position and lens move together. The camera dict carries it as
    ``'curve'`` and `scene_layer` applies it to every keyed camera field."""
    frames, distances = list(frames), list(distances)
    if not frames or len(frames) != len(distances) or sorted(set(frames)) != frames:
        raise ValueError('supply one distance per frame, in increasing frame order')
    if any(not math.isfinite(d) or d <= 0 for d in distances) or not math.isfinite(lens) or lens <= 0:
        raise ValueError('distances and lens must be positive')
    x, y, z = target
    positions = {f: [x, y, z + d] for f, d in zip(frames, distances)}
    lenses = {f: lens * d / distances[0] for f, d in zip(frames, distances)}
    cam = dict(target=[x, y, z], position=positions, lens=lenses)
    if curve is not None:
        _curves_for(curve, max(len(frames) - 1, 1))  # validate now, not at bake time
        cam['curve'] = curve
    return cam


def camera_zoom(frames, lenses, *, position, target, curve='cinema', optical=True, step=1):
    """Camera that only zooms (focal length) from a fixed ``position`` (a triple, or ``{frame: triple}`` keyed with
    ``curve``) at a fixed ``target``. ``optical=True`` runs 1/lens through the curve (`curves.optical_zoom`), so the field of
    view changes evenly; ``optical=False`` keys the lens itself with the curve."""
    from . import curves
    frames, lenses = list(frames), list(lenses)
    if len(frames) != len(lenses) or len(frames) < 2:
        raise ValueError('supply one lens per frame, two or more, in increasing frame order')
    if optical:
        lens = {int(f) if float(f).is_integer() else f: l
                for f, l in curves.optical_zoom(list(zip(frames, lenses)), curve, step)}
    else:
        lens = dict(zip(frames, lenses))
    cam = dict(target=list(target), position=position if isinstance(position, dict) else list(position), lens=lens)
    keyed = {}
    if not optical:
        keyed['lens'] = curve
    if isinstance(position, dict):
        keyed['position'] = curve
    if keyed:
        cam['curve'] = keyed
    return cam


def _is_native_dict(curve):
    return isinstance(curve, dict) and 'name' in curve


def _curves_for(curve, n):
    """One curve per segment: a single spec repeats, a list of specs must have n entries."""
    from . import curves
    one = isinstance(curve, list) and (all(isinstance(v, (int, float)) for v in curve) or
                                       (len(curve) == 2 and isinstance(curve[1], dict)))
    if isinstance(curve, list) and not one:
        if len(curve) != n:
            raise ValueError(f'one curve per segment expected ({n})')
        out = list(curve)
    else:
        out = [curve] * n
    for c in out:
        curves._parse_curve(c)
    return out


def _field_curve(curve, prop):
    """Curve of one camera field: a spec for all fields, or {field: spec} (unlisted fields stay linear)."""
    if isinstance(curve, dict) and not _is_native_dict(curve):
        return curve.get(prop)
    return curve


def _set(owner, prop, spec, convert=float, curve=None):
    from . import core
    if isinstance(spec, dict):
        if not spec:
            raise ValueError(f'no keys for {prop}')
        items = sorted(spec.items(), key=lambda item: int(item[0]))
        if curve is not None and len(items) > 1:
            from . import anim
            anim.ease(owner, prop, [(int(f), convert(v)) for f, v in items], _curves_for(curve, len(items) - 1))
            return
        for frame, value in items:
            core.key(owner, prop, convert(value), int(frame), interpolation='LINEAR')
    else:
        setattr(owner, prop, convert(spec))


class _Context:
    def __init__(self, scene, rect):
        self.scene, self.rect = scene, rect
        self.width, self.height = rect[2:]
        self._framing_checks = []
        self._art_lamps = []

    def world(self, x, y, z=0):
        from .core import S
        return ((x - self.width / 2) * S, (self.height / 2 - y) * S, z * S)

    def add(self, name, data=None):
        import bpy
        obj = bpy.data.objects.new(name, data)
        self.scene.collection.objects.link(obj)
        return obj


def _camera(ctx, *, position=None, target=None, lens=50, sensor=36, focus_distance=None, f_stop=2.8,
            curve=None):
    """curve: one curve for every keyed field, or {field: curve}; None keeps linear keys."""
    import bpy
    from .core import S
    c = bpy.data.cameras.new('Perspective')
    c.sensor_fit = 'HORIZONTAL'
    c.clip_start, c.clip_end = .0001, 10000
    cam = ctx.add('Perspective', c)
    ctx.scene.camera = cam
    mid = [ctx.width/2, ctx.height/2, 0]
    _set(cam, 'location', position if position is not None else [*mid[:2], ctx.width*50/36],
         lambda p: ctx.world(*p), _field_curve(curve, 'position'))
    aim = ctx.add('Camera target')
    _set(aim, 'location', target if target is not None else mid, lambda p: ctx.world(*p), _field_curve(curve, 'target'))
    track = cam.constraints.new('DAMPED_TRACK')
    track.target, track.track_axis = aim, 'TRACK_NEGATIVE_Z'
    _set(c, 'lens', lens, curve=_field_curve(curve, 'lens'))
    _set(c, 'sensor_width', sensor, curve=_field_curve(curve, 'sensor'))
    if focus_distance is not None:
        c.dof.use_dof = True
        _set(c.dof, 'focus_distance', focus_distance, lambda v: v*S, _field_curve(curve, 'focus_distance'))
    _set(c.dof, 'aperture_fstop', f_stop, curve=_field_curve(curve, 'f_stop'))


def _plane(ctx, name, width, height, z=0):
    import bpy
    from .core import S
    x, y = width*S/2, height*S/2
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata([(-x, -y, 0), (x, -y, 0), (x, y, 0), (-x, y, 0)], [], [(0, 1, 2, 3)])
    uv = mesh.uv_layers.new()
    for loop, point in zip(uv.data, [(0, 0), (1, 0), (1, 1), (0, 1)]):
        loop.uv = point
    mesh.update()
    obj = ctx.add(name, mesh)
    obj.location.z = z*S
    return obj


def _surface(obj):
    from ._compat import new_material
    mat = new_material(obj.name)
    obj.data.materials.append(mat)
    return mat.node_tree, mat.node_tree.nodes.get('Principled BSDF')


def _art(ctx, image, emissive=False):
    import bpy
    art = _plane(ctx, 'Artwork', ctx.width, ctx.height)
    tree, bsdf = _surface(art)
    tex = tree.nodes.new('ShaderNodeTexImage')
    try:
        texture = bpy.data.images.load(image, check_existing=False)
        # Access the dimensions and pixel buffer to force decoding a lazily loaded image.
        if min(texture.size) <= 0 or not len(texture.pixels) or not texture.has_data:
            raise ValueError('image has no decoded pixels')
    except (RuntimeError, ValueError, OSError) as exc:
        raise ValueError(f"Cannot load artwork image '{image}': {exc}") from exc
    tex.image = texture
    uv = tree.nodes.new('ShaderNodeUVMap')
    uv.uv_map = art.data.uv_layers.active.name
    tree.links.new(uv.outputs['UV'], tex.inputs['Vector'])
    if emissive:
        tree.links.new(tex.outputs['Color'], bsdf.inputs['Emission Color'])
        bsdf.inputs['Emission Strength'].default_value = 1
        tree.links.new(tex.outputs['Alpha'], bsdf.inputs['Alpha'])
    else:
        tree.nodes.remove(bsdf)
        diffuse = tree.nodes.new('ShaderNodeBsdfDiffuse')
        tree.links.new(tex.outputs['Color'], diffuse.inputs['Color'])
        coverage = tree.nodes.new('ShaderNodeMixShader')
        tree.links.new(tex.outputs['Alpha'], coverage.inputs[0])
        tree.links.new(tree.nodes.new('ShaderNodeBsdfTransparent').outputs[0], coverage.inputs[1])
        tree.links.new(diffuse.outputs[0], coverage.inputs[2])
        tree.links.new(coverage.outputs[0], tree.nodes.get('Material Output').inputs['Surface'])
    return art


def _light(ctx, position, power, color=(1, 1, 1), radius=10):
    import bpy
    from .core import S
    lamp = bpy.data.lights.new('Light', 'POINT')
    lamp.energy, lamp.color, lamp.shadow_soft_size = power, color, radius*S
    _set(ctx.add('Light', lamp), 'location', position, lambda p: ctx.world(*p))


def glass_panel(ctx, *, image, ior=1.5, roughness=.06, thickness=6, size=None, tilt=8):
    """Solid refractive pane, tilted around its vertical axis, above textured artwork."""
    from .core import S
    _art(ctx, image, emissive=True)
    w, h = size or (ctx.width*.7, ctx.height*.7)
    pane = _plane(ctx, 'Glass', w, h, thickness + abs(w*math.sin(math.radians(tilt)))/2 + 1)
    pane.rotation_euler.y = math.radians(tilt)
    solid = pane.modifiers.new('Slab thickness', 'SOLIDIFY')
    solid.thickness = thickness*S
    _, glass = _surface(pane)
    glass.inputs['Transmission Weight'].default_value = 1
    glass.inputs['IOR'].default_value = ior
    glass.inputs['Roughness'].default_value = roughness
    if ctx.scene.render.engine.startswith('BLENDER_EEVEE'):
        ctx.scene.eevee.use_raytracing = True
        pane.active_material.use_raytrace_refraction = True


def volume_cloud(ctx, *, anchors=None, radius=40, density=2, noise_scale=4,
                 scattering=(.9, .95, 1), absorption=(.65, .75, .85)):
    """Ellipsoidal noisy scattering and absorption volumes, with keyed density and centres."""
    import bpy
    import bmesh
    from .core import S
    if anchors is None:
        anchors = [[ctx.width / 2, ctx.height / 2, 0]]
    for anchor in anchors:
        mesh = bpy.data.meshes.new('Cloud')
        bm = bmesh.new()
        try:
            bmesh.ops.create_icosphere(bm, subdivisions=3, radius=radius*S)
            bm.to_mesh(mesh)
        finally:
            bm.free()
        obj = ctx.add('Cloud', mesh)
        obj.scale = (1, .75, .65)
        _set(obj, 'location', anchor, lambda p: ctx.world(*p))
        tree, bsdf = _surface(obj)
        tree.nodes.remove(bsdf)
        noise = tree.nodes.new('ShaderNodeTexNoise')
        noise.inputs['Scale'].default_value = noise_scale
        ramp = tree.nodes.new('ShaderNodeValToRGB')
        ramp.color_ramp.elements[0].position = .35
        ramp.color_ramp.elements[1].position = .7
        tree.links.new(noise.outputs['Fac'], ramp.inputs['Fac'])
        scale = tree.nodes.new('ShaderNodeMath')
        scale.operation = 'MULTIPLY'
        tree.links.new(ramp.outputs[0], scale.inputs[0])
        _set(scale.inputs[1], 'default_value', density)
        add = tree.nodes.new('ShaderNodeAddShader')
        for i, (kind, color) in enumerate([('Scatter', scattering), ('Absorption', absorption)]):
            node = tree.nodes.new('ShaderNodeVolume' + kind)
            node.inputs['Color'].default_value = (*color, 1)
            tree.links.new(scale.outputs[0], node.inputs['Density'])
            tree.links.new(node.outputs[0], add.inputs[i])
        tree.links.new(add.outputs[0], tree.nodes['Material Output'].inputs['Volume'])
    _light(ctx, [0, 0, ctx.width], 1000*(ctx.width*S)**2)


def _has_visible_triangle(clip, triangles):
    """Does any triangle cover area inside the six camera clip planes?"""
    import numpy as np
    xyz, w = clip[:, :3], clip[:, 3:]
    distances = np.column_stack((w + xyz, w - xyz))
    codes = (distances < 0).astype(np.uint8) @ np.array([1, 2, 4, 8, 16, 32], dtype=np.uint8)
    a, b, c = triangles.T
    for tri in triangles[(codes[a] & codes[b] & codes[c]) == 0]:
        poly = clip[tri]
        # A large face can intersect the view with all three vertices offscreen.
        for plane in np.flatnonzero(np.any(distances[tri] < 0, axis=0)):
            d = poly[:, 3] + (1 if plane < 3 else -1) * poly[:, plane % 3]
            inside = d >= 0
            if not inside.any():
                break
            clipped = []
            for i in range(len(poly)):
                j = i - 1
                if inside[i] != inside[j]:
                    clipped.append(poly[j] + d[j] / (d[j] - d[i]) * (poly[i] - poly[j]))
                if inside[i]:
                    clipped.append(poly[i])
            poly = np.asarray(clipped)
        else:
            xy = poly[:, :2] / poly[:, 3:]
            x, y = xy.T
            if abs(x @ np.roll(y, 1) - y @ np.roll(x, 1)) > 1e-12:
                return True
    return False


def _check_mesh_view(scene, mesh_object, builder):
    import bpy
    import numpy as np
    deps = bpy.context.evaluated_depsgraph_get()
    obj = mesh_object.evaluated_get(deps)
    camera = scene.camera.evaluated_get(deps)
    mesh = obj.data
    mesh.calc_loop_triangles()
    triangles = np.empty((len(mesh.loop_triangles), 3), dtype=np.int32)
    mesh.loop_triangles.foreach_get('vertices', triangles.ravel())
    points = np.empty((len(mesh.vertices), 3), dtype=np.float32)
    mesh.vertices.foreach_get('co', points.ravel())
    r = scene.render
    proj = camera.calc_matrix_camera(deps, x=r.resolution_x, y=r.resolution_y)
    transform = np.asarray(proj @ camera.matrix_world.inverted() @ obj.matrix_world)
    clip = points @ transform[:, :3].T + transform[:, 3]
    if not _has_visible_triangle(clip, triangles):
        raise ValueError(f'{builder}: no visible surface in camera frustum at frame {scene.frame_current} '
                         f'({len(triangles)} evaluated triangles). Check camera position and target.')


def _set_world_color(scene, name, world_color):
    import bpy
    world = bpy.data.worlds.new(name)
    scene.world = world
    tree = world.node_tree
    tree.nodes.clear()
    background = tree.nodes.new('ShaderNodeBackground')
    background.inputs['Color'].default_value = (*world_color, 1)
    background.inputs['Strength'].default_value = 1
    tree.links.new(background.outputs[0], tree.nodes.new('ShaderNodeOutputWorld').inputs['Surface'])


def water_surface(ctx, *, resolution=5, wave_scale=1, wind=12, foam_coverage=0,
                  ripple=None, color=(.025, .15, .22), world_color=(.32, .48, .68), check_framing=True):
    """Animated Ocean mesh with foam colour attribute and optional radial Wave displacement."""
    import bpy
    from .core import S
    side = max(ctx.width, ctx.height)*S
    obj = _plane(ctx, 'Water', ctx.width, ctx.height)
    ocean = obj.modifiers.new('Ocean', 'OCEAN')
    ocean.geometry_mode = 'GENERATE'
    ocean.size = 1
    ocean.resolution = ocean.viewport_resolution = resolution
    ocean.spatial_size = 50
    obj.scale = (side / ocean.spatial_size,) * 3
    ocean.wave_scale, ocean.wind_velocity = wave_scale, wind
    ocean.use_foam, ocean.foam_layer_name, ocean.foam_coverage = True, 'Foam', foam_coverage
    sc = ctx.scene
    if check_framing:
        ctx._framing_checks.append((obj, 'water_surface'))
    fps = sc.render.fps/sc.render.fps_base
    _set(ocean, 'time', {f: 1+(f-sc.frame_start)/fps for f in (sc.frame_start, sc.frame_end)})
    if ripple is not None:
        wave = obj.modifiers.new('Ripple', 'WAVE')
        co = ctx.world(*ripple.get('center', (ctx.width/2, ctx.height/2)))
        local = S/obj.scale.x
        wave.start_position_x, wave.start_position_y = (v/obj.scale.x for v in co[:2])
        wave.height = ripple.get('height', 2)*local
        wave.width = ripple.get('width', 16)*local
        wave.speed = ripple.get('speed', 1)*local
        wave.time_offset = ripple.get('start', sc.frame_start)
    tree, bsdf = _surface(obj)
    attr = tree.nodes.new('ShaderNodeAttribute')
    attr.attribute_name = ocean.foam_layer_name
    mix = tree.nodes.new('ShaderNodeMixRGB')
    tree.links.new(attr.outputs['Fac'], mix.inputs[0])
    mix.inputs[1].default_value, mix.inputs[2].default_value = (*color, 1), (.95, .97, 1, 1)
    tree.links.new(mix.outputs[0], bsdf.inputs['Base Color'])
    bsdf.inputs['Roughness'].default_value = .15
    bsdf.inputs['IOR'].default_value = 1.333
    _set_world_color(sc, 'Water sky', world_color)
    # A sun lights every patch size equally. Its oblique angle brings out wave slopes.
    sun = bpy.data.lights.new('Water sun', 'SUN')
    sun.energy, sun.angle = 3, math.radians(8)
    ctx.add('Water sun', sun).rotation_euler = (math.radians(48), math.radians(24), 0)


def _prepare_art_frame(ctx, clip_limits):
    """Check the evaluated default rig. A standalone art scene only needs the depth of its sheet."""
    import bpy
    deps = bpy.context.evaluated_depsgraph_get()
    for art, lamp in ctx._art_lamps:
        sheet = art.evaluated_get(deps)
        if lamp is not None:
            # Transform the lamp into the face's coordinates, including the object's evaluated transform.
            pos = sheet.matrix_world.inverted() @ lamp.evaluated_get(deps).matrix_world.translation
            face = sheet.data.polygons[0]
            distance = (pos - face.center).dot(face.normal)
            if distance <= 0:
                raise ValueError(f'light_over_art: default lamp is on or behind the artwork at frame '
                                 f'{ctx.scene.frame_current} (signed local distance {distance:g})')
        if clip_limits is not None:
            cam = ctx.scene.camera
            view = cam.evaluated_get(deps).matrix_world.inverted() @ sheet.matrix_world
            depths = [-(view @ v.co).z for v in sheet.data.vertices]
            near, far = _art_clip_range(depths, clip_limits)
            cam.data.clip_start, cam.data.clip_end = near, far


def _art_clip_range(depths, limits):
    """Keep the visible sheet inside the original range with headroom for local-light culling."""
    near, far = limits
    if max(depths) < near or min(depths) > far:
        return limits
    return max(near, min(depths) / 16), min(far, max(depths) * 16)


def light_over_art(ctx, *, image, lights=None, glare=None, glare_only=False, threshold=1,
                   check_framing=True):
    """Sweep a point light over diffuse artwork, or supply point lights. Optionally composite streaks or ghosts."""
    import bpy
    from ._compat import comp_tree
    from .core import Graph, S
    art = _art(ctx, image)
    if check_framing:
        ctx._framing_checks.append((art, 'light_over_art'))
    _set_world_color(ctx.scene, 'Art world', (0, 0, 0))
    lamp = None
    if lights is None:
        height = ctx.width * .2
        data = bpy.data.lights.new('Artwork key', 'POINT')
        data.color = (1, 1, 1)
        data.diffuse_factor = 1
        data.normalize = True
        data.energy = 100 * (height * S) ** 2
        data.shadow_soft_size = height * S * .1
        data.use_shadow = False
        lamp = ctx.add('Artwork key', data)
        travel = {f: [ctx.width * x, ctx.height / 2, height]
                  for f, x in [(ctx.scene.frame_start, .2), (ctx.scene.frame_end, .8)]}
        _set(lamp, 'location', travel, lambda p: ctx.world(*p))
    else:
        for light in lights:
            _light(ctx, **light)
    ctx._art_lamps.append((art, lamp))
    if glare_only and not glare:
        raise ValueError('glare_only needs a glare mode')
    if glare:
        mode = {'streaks':'Streaks', 'ghosts':'Ghosts'}[glare]
        tree = bpy.data.node_groups.new('Art glare', 'CompositorNodeTree')
        comp_tree(ctx.scene, tree)
        tree.interface.new_socket(name='Image', in_out='OUTPUT', socket_type='NodeSocketColor')
        source = tree.nodes.new('CompositorNodeRLayers')
        source.scene = ctx.scene
        source.layer = ctx.scene.view_layers[0].name
        glare_node = Graph(tree).glare(source.outputs['Image'], mode, Threshold=threshold)
        tree.links.new(glare_node.outputs['Glare' if glare_only else 'Image'],
                       tree.nodes.new('NodeGroupOutput').inputs['Image'])


for _builder in (volume_cloud, glass_panel, water_surface, light_over_art):
    register_builder(_builder.__name__, _builder)


def _digest(data):
    # Normalize JSON object keys (frame maps may come from Python or readback JSON).
    plain = json.loads(json.dumps(data, allow_nan=False))
    return hashlib.sha256(json.dumps(plain, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def _render_missing(main, build, spec, missing, render_hook):
    import bpy
    from . import core, devices, _render_jobs

    before = set(bpy.data.user_map())
    sub = bpy.data.scenes.new('k2d_layer3d')
    try:
        r = sub.render
        engine = spec['engine']
        if engine == 'EEVEE':
            choices = bpy.types.RenderSettings.bl_rna.properties['engine'].enum_items.keys()
            r.engine = next(e for e in ('BLENDER_EEVEE', 'BLENDER_EEVEE_NEXT') if e in choices)
            sub.eevee.taa_render_samples = spec['samples']
        else:
            r.engine = 'CYCLES'
            sub.cycles.samples = spec['samples']
        r.fps, r.fps_base = main.render.fps, main.render.fps_base
        sub.frame_start, sub.frame_end = main.frame_start, main.frame_end
        r.resolution_x, r.resolution_y = map(round, spec['rect'][2:])
        r.resolution_percentage = 100
        r.film_transparent = spec['film_transparent']
        r.dither_intensity = 0
        r.image_settings.file_format = 'PNG'
        r.image_settings.color_mode, r.image_settings.color_depth = 'RGBA', '8'
        sub.view_settings.view_transform, sub.view_settings.look = 'Standard', 'None'
        ctx = _Context(sub, spec['rect'])
        hook = _render_jobs.hook_command(engine)
        with bpy.context.temp_override(scene=sub, view_layer=sub.view_layers[0]):
            sub.frame_set(sub.frame_start)
            _camera(ctx, **spec['camera'])
            build(ctx, **spec['params'])
            devices.setup(sub)
            clip_limits = None
            if build is light_over_art:
                cam = sub.camera.data
                clip_limits = cam.clip_start, cam.clip_end
            with tempfile.TemporaryDirectory(dir=missing[0][1].parent) as stage:
                temp = Path(stage) / 'render.png'
                checked = None
                for frame, dest in missing:
                    # The GPU gate (`macair route`) takes 1-3 s; asking before every frame doubled the bake time.
                    # Ask before the first frame and then at most every BLENDER2DKITS_HOOK_EVERY seconds (default 30).
                    if hook and (checked is None or time.time() - checked > float(os.environ.get('BLENDER2DKITS_HOOK_EVERY', 30))):
                        ok, why = _render_jobs.wait_for_go(hook, owned=1)
                        if not ok:
                            raise RuntimeError(why)
                        checked = time.time()
                    if render_hook is not None:
                        render_hook(engine, frame)
                    _render_jobs.gate(r.engine)
                    sub.frame_set(frame)
                    if ctx._art_lamps:
                        _prepare_art_frame(ctx, clip_limits)
                    for obj, builder in ctx._framing_checks:
                        _check_mesh_view(sub, obj, builder)
                    r.filepath = str(temp)
                    result = core._render_output(sub)
                    if 'FINISHED' not in result or not temp.is_file():
                        raise RuntimeError(f'3D render failed at frame {frame}: {result}')
                    temp.replace(dest)
    finally:
        bpy.data.scenes.remove(sub)
        created = set(bpy.data.user_map()) - before
        # Blender owns its session-wide Render Result / Viewer images.
        created = [idb for idb in created if getattr(idb, 'source', None) != 'VIEWER']
        if created:
            bpy.data.batch_remove(created)


def scene_layer(name, rect, build, *, params=None, frames=None, engine='EEVEE', samples=None,
                camera=None, film_transparent=True, cache=True, cache_dir=None, cache_token=None, render_hook=None,
                z=1, opacity=1, blend='normal', effects=None, collection=None, blur=None, soft=None):
    """Bake selected scene frames as a sequence. build is a registered name or build(ctx, **params).

    Optional `render_hook(engine, frame)` runs before each uncached render, in addition to the shared GPU gate.
    It may wait or raise to cancel rendering. It is never stored in the scene or cache key."""
    from . import devices
    import bpy
    from . import bake, core, sequence

    main = bpy.context.scene
    fr = core.frame_list(frames, main)
    if not fr or fr[0] < main.frame_start or fr[-1] > main.frame_end:
        raise ValueError('frames must select at least one frame within the main scene')
    rect = tuple(map(float, rect))
    if len(rect) != 4 or any(round(s) < 4 for s in rect[2:]):
        raise ValueError('rect must be (x,y,width,height) with render dimensions of at least 4 px')
    if engine not in ('EEVEE', 'CYCLES'):
        raise ValueError("engine must be 'EEVEE' or 'CYCLES'")
    if samples is None:
        samples = 16 if engine == 'EEVEE' else _DEFAULT_CYCLES_SAMPLES
    if type(samples) is not int or samples < 1:
        raise ValueError('samples must be a positive integer')
    if isinstance(build, str):
        if build not in _BUILDERS:
            raise ValueError(f'unknown 3D builder {build!r}')
        builder_name = build
        fn, version = _BUILDERS[build]
    else:
        if not callable(build):
            raise TypeError('build must be a registered name or a callable')
        fn, version = build, None
        builder_name = getattr(build, '__qualname__', type(build).__qualname__)
    params = dict(params or {})
    image_hash = None
    if fn in (glass_panel, light_over_art):
        image = Path(bpy.path.abspath(os.fspath(params['image']))).resolve()
        image_hash = hashlib.sha256(image.read_bytes()).hexdigest()
        params['image'] = str(image)
    spec = dict(builder=builder_name, registered=isinstance(build, str), params=params, rect=rect,
                camera=camera or {}, engine=engine, samples=samples, film_transparent=film_transparent,
                cache_token=cache_token)
    # Callbacks may capture values without listing them in params. Never share an
    # opaque closure or callable instance across bakes without an explicit revision.
    captured = None
    if cache and cache_token is None:
        try:
            captured = _digest([fn.__defaults__, fn.__kwdefaults__,
                                [cell.cell_contents for cell in fn.__closure__ or ()]])
            if getattr(fn, '__self__', None) is not None:
                cache = False
        except (AttributeError, TypeError, ValueError):
            cache = False
    spec = json.loads(json.dumps(spec, allow_nan=False))
    device_key = devices._cache_settings(spec['engine'])
    if spec['engine'] == 'CYCLES' and getattr(fn, 'k2d_raw_cycles', False):
        # A raw Cycles pass never evaluates EEVEE or compositor nodes. Reuse that
        # bake when the downstream 2D compositor profiles another graphics backend.
        device_key = [os.getenv('BLENDER2DKITS_DEVICE', os.getenv('BLENDER2DKITS_CYCLES_DEVICE','GPU'))]
    digest = _digest([1, bpy.app.version, spec, version, bake._code_hash(getattr(fn, '__func__', fn)), captured, image_hash,
                      main.frame_start, main.frame_end, main.render.fps, main.render.fps_base, device_key])
    root = Path(cache_dir or os.getenv('BLENDER2DKITS_LAYER3D_CACHE') or
                Path(tempfile.gettempdir()) / 'blender2dkits_layer3d').resolve()
    root.mkdir(parents=True, exist_ok=True)
    folder = root / digest if cache else Path(tempfile.mkdtemp(dir=root))
    folder.mkdir(exist_ok=True)
    paths = [folder / f'F{f-main.frame_start+1:08d}.png' for f in fr]
    missing = [(f, path) for f, path in zip(fr, paths) if not path.is_file()]
    if missing:
        _render_missing(main, fn, spec, missing, render_hook)
    layer = sequence.sequence_layer(name, paths, rect, z, start_frame=fr[0], hold='hide',
                                    opacity=opacity, blend=blend, effects=effects, collection=collection,
                                    blur=blur, soft=soft)
    layer.obj['k2d_kind'] = 'layer3d'
    layer.obj['k2d_source'] = json.dumps(dict(spec, frames=fr, input_hash=digest))
    layer.bake = dict(folder=str(folder), rendered=len(missing), cached=len(fr)-len(missing), frames=len(fr))
    return layer
