# SPDX-License-Identifier: GPL-3.0-or-later
"""Texture-threshold dissolves in the compositor (see docs/reference/transitions/dissolvefx.md).

    ink = dissolve_layer(layer, dissolve_tex=cloud, sharpness=6)
    ink.key('threshold', -0.22, 1, curve='ease-in')
    ink.key('threshold', 1.22, 40)
    # Fog: sharpness=1 and dissolve_uv={'speed': (.015, .01)}.
    # Burning paper: rim_color=<a light tone of YOUR palette>, rim_width=.08, rim_intensity=2, rim_blend='add' (the rim brightens
    # instead of replacing the paper colour); add a glow only if the palette wants it: fx.glow(..., mode='add', color=<palette colour>).
    # rim_width sets the grey-level band width; rim_intensity scales its target RGB. The rim colour is YOURS to pick: take it from
    # the picture's own palette (its accent / highlight), not a fixed orange or cyan.
    # Energy: a rim in the palette's accent with a scrolling flow map and disturb_strength=(.03, .02).
    # Directional reveal: use a ramp, sharpness=17.7 and animate threshold down.
    # The dissolve goes on any layer or group (fx.add / dissolve_layer on a Layer or a Group).
"""
import hashlib
import os

import bpy

from . import core, fx, readback
from .distortfx import _Ar, _map_uv, _static_zero
from .wipes import _apply, _box, _box_kw, _coords, _num, _P_box

__all__ = ['dissolve_layer', 'IDS', 'SOFT_HALF_WIDTH', 'RIM_BLENDS']
IDS = ('dissolve',)
RIM_BLENDS = ('replace', 'add', 'screen', 'multiply')
"""`rim_blend=` of the dissolve rim (index = the stored `rim_blend` value): 'replace' (default) pulls the colour in the rim band toward
rim_color * rim_intensity; 'add' adds that light (premultiplied, clamped to the alpha); 'screen' screens it over the colour;
'multiply' tints the colour by rim_color (rim_intensity as the strength of the tint)."""
SOFT_HALF_WIDTH = .22
_SLOTS = ('dissolve', 'mask', 'disturb')
_MAPS = {}


def _name(value):
    if value is None:
        return ''
    if isinstance(value, (str, os.PathLike)):
        value = os.fspath(value)
        image = bpy.data.images.get(value)
        if image is None:
            return os.path.abspath(value) if os.path.isfile(value) else value
        value = image
    if isinstance(value, bpy.types.Image):
        # The stack stores a string, not an ID link. Keep even an unused, short-circuited map on save.
        value.use_fake_user = True
        return value.name
    if hasattr(value, 'dtype'):
        import numpy as np
        a = np.array(value, dtype=np.float32, order='C', copy=True)
        digest = hashlib.sha1(a.tobytes() + str(a.shape).encode()).hexdigest()[:16]
        name = 'k2d_dissolvemap_' + digest
        core.data_image(name, a)
        _MAPS[name] = a
        return name
    raise ValueError('expected an image name, path, Image or numpy array')


def _resolve(name):
    image = bpy.data.images.get(name)
    if image is None:
        if name in _MAPS:
            return core.data_image(name, _MAPS[name])
        return core.load_image(name)
    if image.colorspace_settings.name != 'Non-Color' or image.alpha_mode != 'CHANNEL_PACKED':
        # Leave an image shared by unrelated materials alone. Cache its raw interpretation.
        raw = next((im for im in bpy.data.images if im.get('k2d_dissolve_raw_source') == name), None)
        if raw is None:
            raw = image.copy()
            raw['k2d_dissolve_raw_source'] = name
            raw.colorspace_settings.name = 'Non-Color'
            raw.alpha_mode = 'CHANNEL_PACKED'
        return raw
    return image


def _factory(dissolve, mask=None, disturb=None, box=None, disturb_strength=None, **kw):
    for slot, value in zip(_SLOTS, (dissolve, mask, disturb)):
        kw[slot] = _name(value)
        for part in ('scale', 'offset', 'speed'):
            key = f'{slot}_{part}'
            if key in kw:
                kw[key + '_u'], kw[key + '_v'] = kw.pop(key)
        key = slot + '_wrap'
        if isinstance(kw.get(key), str):
            kw[key] = ('repeat', 'extend').index(kw[key].lower())
    if not kw['dissolve']:
        raise ValueError('dissolve needs a texture')
    if disturb_strength is not None:
        kw['disturb_strength_u'], kw['disturb_strength_v'] = disturb_strength
    for key, names in [('dissolve_channel', ('r', 'g', 'b', 'a', 'luma')), ('mask_mode', ('max', 'r')), ('rim_blend', RIM_BLENDS)]:
        if isinstance(kw.get(key), str):
            kw[key] = names.index(kw[key].lower())
    return dict(**kw, **_box_kw(box))


def _smooth(ar, t):
    t = ar.clamp(t, 0, 1)
    return ar.mul(ar.mul(t, t), ar.sub(3, ar.mul(2, t)))


def _decode(ar, c):
    low = ar.div(c, 12.92)
    high = ar.g.op('POWER', ar.div(ar.add(c, .055), 1.055), 2.4)
    return ar.add(low, ar.mul(ar('LESS_THAN', .04045, c), ar.sub(high, low)))


def _sample(ar, image, slot, p, uv, seconds):
    g = ar.g
    node = g.node('CompositorNodeImage', slot)
    node.image = image
    source = node.outputs[0]
    if p[slot + '_srgb']:
        rgb = g.split_color(source)
        join = g.node('CompositorNodeCombineColor', slot + ' decoded texels')
        for i in range(3):
            core.put(g.tree, join.inputs[i], _decode(ar, rgb[i]))
        core.put(g.tree, join.inputs[3], rgb[3])
        source = join.outputs[0]

    vector = g.node('ShaderNodeCombineXYZ', slot + ' UV')
    extend = p[slot + '_wrap']
    for i, axis in enumerate('uv'):
        # Keep the frame domain even for a constant lookup (both scale components zero).
        coord = g.op('MULTIPLY', uv[i], p[f'{slot}_scale_{axis}'])
        offset = ar.add(p[f'{slot}_offset_{axis}'], ar.mul(seconds, p[f'{slot}_speed_{axis}']))
        coord = ar.add(coord, offset)
        coord = ar.clamp(coord, 0, 1) if extend else g.op('FLOORED_MODULO', coord, 1.)
        core.put(g.tree, vector.inputs[i], coord)
    vector.inputs[2].default_value = 1.
    sample = g.node('CompositorNodeMapUV', slot + ' on frame')
    core.put(g.tree, sample.inputs[0], source)
    core.put(g.tree, sample.inputs['UV'], vector.outputs[0])
    sample.inputs['Interpolation'].default_value = 'Bilinear'
    for axis in ('X', 'Y'):
        sample.inputs['Extension ' + axis].default_value = 'Extend' if extend else 'Repeat'
    return g.split_color(sample.outputs[0])


def _build(g, img, p, ctx):
    ar = _Ar(g)
    threshold, sharp = p['threshold'], p['sharpness']
    width, intensity = p['rim_width'], p['rim_intensity']
    rim = bool(p['rim_color'][3]) and not _static_zero(width)
    warp = bool(p['disturb']) and not _static_zero(p['disturb_strength_u'], p['disturb_strength_v'])
    noise = _resolve(p['dissolve'])
    visible = False
    if _num(threshold):
        half = SOFT_HALF_WIDTH / (max(1, sharp) if _num(sharp) else 1)
        # Byte textures have known bounds. A float data image may legitimately contain HDR.
        if threshold >= 1 + half or threshold <= -half:
            bounded = not noise.is_float
            if noise.is_float:
                data = core.data_array(noise)
                bounded = data.min() >= 0 and data.max() <= 1
            if bounded and threshold >= 1 + half:
                return _apply(g, img, 0.)
            visible = bounded and threshold <= -half
    if visible and not (warp or rim or p['mask']):
        return img

    x, y = _coords(g, img, ctx)
    bx, by, bw, bh = _box(p, ctx)
    uv = ar.div(ar.sub(x, bx), bw), ar.sub(1, ar.div(ar.sub(y, by), bh))
    seconds = 0.
    slots = ['dissolve'] + (['mask'] if p['mask'] else []) + (['disturb'] if warp else [])
    if any(p[f'{slot}_speed_{axis}'] for slot in slots for axis in 'uv'):
        render = bpy.context.scene.render
        seconds = ar.sub(g.node('CompositorNodeSceneTime').outputs['Seconds'],
                         p['time_origin'] * render.fps_base / render.fps)

    cov = 1.
    if not visible or rim:
        ch = _sample(ar, noise, 'dissolve', p, uv, seconds)
        index = p['dissolve_channel']
        n = ch[index] if index < 4 else ar.add(ar.mul(ch[0], .2126),
                                                ar.add(ar.mul(ch[1], .7152), ar.mul(ch[2], .0722)))
        d = ar.sub(ar.sub(1, n) if p['invert'] else n, threshold)
        if not visible:
            signed = ar.mul(d, ar('MAXIMUM', 1, sharp))
            cov = _smooth(ar, ar.add(.5, ar.div(signed, 2 * SOFT_HALF_WIDTH)))
    if p['mask']:
        r, green, b, a = _sample(ar, _resolve(p['mask']), 'mask', p, uv, seconds)
        density = r if p['mask_mode'] else ar('MAXIMUM', r, ar('MAXIMUM', green, b))
        cov = ar.mul(cov, ar.mul(density, a))
    if warp:
        r, green, _, _ = _sample(ar, _resolve(p['disturb']), 'disturb', p, uv, seconds)
        dx = ar.mul(ar.sub(r, .5), ar.mul(bw, p['disturb_strength_u']))
        dy = ar.mul(ar.sub(green, .5), ar.mul(bh, p['disturb_strength_v']))
        img = _map_uv(g, img, ar.add(x, dx), ar.sub(y, dy), ctx.width, ctx.height)
    if rim:
        band = ar.sub(1, _smooth(ar, ar.div(d, width)))
        weight = ar.mul(ar.clamp(band, 0, 1), p['rim_color'][3])
        weight = ar.mul(weight, ar('LESS_THAN', 0, width))
        channels = g.split_color(img)
        join = g.node('CompositorNodeCombineColor', 'Premultiplied rim')
        mode = p['rim_blend']
        for i, c in enumerate(p['rim_color'][:3]):
            target = ar.mul(channels[3], ar.mul(c, intensity))
            if mode == 1:                                  # add: premultiplied light on top, never above the alpha
                value = ar('MINIMUM', ar.add(channels[i], ar.mul(weight, target)), channels[3])
            elif mode == 2:                                # screen: c + t - c t / alpha  (premultiplied screen), blended by the rim weight
                t = ar.mul(weight, target)
                value = ar.sub(ar.add(channels[i], t), ar.div(ar.mul(channels[i], t), ar('MAXIMUM', channels[3], 1e-6)))
            elif mode == 3:                                # multiply: tint by the rim colour, strength = rim_intensity
                tint = ar.add(1.0, ar.mul(weight, ar.mul(ar.sub(c, 1.0), intensity)))
                value = ar.mul(channels[i], ar('MAXIMUM', tint, 0.0))
            else:
                value = ar.add(channels[i], ar.mul(weight, ar.sub(target, channels[i])))
            core.put(g.tree, join.inputs[i], value)
        core.put(g.tree, join.inputs[3], channels[3])
        img = join.outputs[0]
    return _apply(g, img, cov)


def _stored_name(value):
    if not isinstance(value, str):
        raise ValueError('expected a stored texture name')
    return value


def _register_all():
    P = fx.Param
    params = [P('threshold', 0.), P('sharpness', 1., range=(0, None)),
              P('rim_width', 0., range=(0, None)), P('rim_intensity', 1., range=(0, None)),
              P('rim_color', (0, 0, 0, 0), keyable=False, type='color'),
              P('rim_blend', 0, '', (0, 3), "how the rim meets the layer: 0 'replace' (default), 1 'add', 2 'screen', 3 'multiply'",
                keyable=False, type='int'),
              P('time_origin', 0., 'frames', keyable=False),
              P('dissolve_channel', 0, range=(0, 4), type='int', keyable=False),
              P('mask_mode', 0, range=(0, 1), type='int', keyable=False),
              P('invert', 0, range=(0, 1), type='int', keyable=False),
              P('disturb_strength_u', 0., 'UV'), P('disturb_strength_v', 0., 'UV')]
    for slot in _SLOTS:
        required = slot == 'dissolve'
        params += [P(slot, 'dissolve' if required else '', type='data', keyable=False,
                     normalize=fx._norm_map if required else _stored_name),
                   P(slot + '_wrap', int(slot == 'mask'), range=(0, 1), keyable=False, type='int'),
                   P(slot + '_srgb', 0, range=(0, 1), keyable=False, type='int')]
        for part, default, unit in [('scale', 1., ''), ('offset', 0., 'UV'), ('speed', 0., 'UV/s')]:
            params.extend(P(f'{slot}_{part}_{axis}', default, unit, keyable=(part == 'offset')) for axis in 'uv')
    fx.register('dissolve', 'comp', params + _P_box(), 'Texture threshold dissolve with mask, flow and coloured rim (rim_color is yours to pick from the palette; rim_blend replace / add / '
                'screen / multiply). Goes on any layer or group; the dissolve itself only multiplies the alpha.',
                factory=_factory)(_build)


if not all(i in fx.registry() for i in IDS):
    _register_all()


def dissolve_layer(target_or_main_tex, *, dissolve_tex, mask_tex=None, disturb_tex=None,
                   threshold=0, sharpness=1, rim_color=None, rim_width=0, rim_intensity=1, rim_blend='replace',
                   disturb_strength=(0, 0), dissolve_uv=None, mask_uv=None, disturb_uv=None,
                   invert=False, dissolve_channel='r', mask_mode='max', srgb=None,
                   name=None, rect=None, z=1, box=None):
    """Append a dissolve to a layer/group or create an image layer first. Return its animation handle."""
    scene = bpy.context.scene
    target = target_or_main_tex
    existing = isinstance(target, (core.Layer, core.Group))
    if box is None and existing:
        def bounds(obj):
            if core._is_group(obj):
                return readback._union([bounds(child) for child in scene.objects if child.get('k2d_group') == obj.name])
            return readback._own_rect(obj, scene.frame_start)
        box = bounds(target.obj)
        if box and min(box[2:]) <= 0:
            box = None
    elif not existing:
        rect = rect if rect is not None else (0, 0, scene.render.resolution_x, scene.render.resolution_y)
        box = box if box is not None else rect

    options = {}
    for slot, config in zip(_SLOTS, (dissolve_uv, mask_uv, disturb_uv)):
        if srgb is not None:
            options[slot + '_srgb'] = srgb.get(slot, False) if isinstance(srgb, dict) else srgb
        for key, value in (config or {}).items():
            if key not in ('scale', 'offset', 'speed', 'wrap', 'srgb'):
                raise ValueError(f'unknown {slot}_uv key {key!r}')
            options[f'{slot}_{key}'] = value
    effect = fx.dissolve(dissolve_tex, mask_tex, disturb_tex, box=box, threshold=threshold, sharpness=sharpness,
                         rim_color='transparent' if rim_color is None else rim_color, rim_width=rim_width,
                         rim_intensity=rim_intensity, rim_blend=rim_blend, disturb_strength=disturb_strength, time_origin=scene.frame_start,
                         invert=invert, dissolve_channel=dissolve_channel, mask_mode=mask_mode, **options)
    if not existing:
        if isinstance(target, bpy.types.Image):
            target = core.data_array(_resolve(target.name))
        source = dict(array=target) if hasattr(target, 'dtype') else dict(path=target)
        target = core.image_layer(name or 'Dissolve', rect=rect, z=z, **source)
    return fx.add(target, effect)[-1]
