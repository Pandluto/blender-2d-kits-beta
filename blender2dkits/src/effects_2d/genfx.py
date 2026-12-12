# SPDX-License-Identifier: GPL-3.0-or-later
"""blender2dkits.genfx - ready-made "Generate" effects of After Effects / Fusion / DaVinci Resolve on native Blender nodes.

    from blender2dkits import core, fx, genfx
    G = genfx.four_color_gradient_layer("bg", (0, 0, 1920, 1080), points=[(200, 150), (1700, 150), (200, 930), (1700, 930)],
                                        colors=["#ff3060", "#ffd040", "#3080ff", "#20e0a0"], blend_amount=100)
    C = genfx.cell_pattern_layer("cells", (0, 0, 1920, 1080), cell_type="bubbles", size=60)
    genfx.key_cell_pattern(C, evolution=0, frame=1, curve="linear"); genfx.key_cell_pattern(C, evolution=360, frame=120)
    L = core.image_layer("hero", path, rect, effects=[fx.light_rays(center=(960, 400), intensity=1.2, length=0.4),
                                                      fx.noise(0.2), fx.lens_flare(center=(1400, 260), brightness=1.0)])
    fx.of(L)[2].key("center_x", 1400, 1, curve="ease-in-out"); fx.of(L)[2].key("center_x", 500, 90)

Why layers vs comp-stage effects (how AE uses each one):

``four_color_gradient_layer`` / ``cell_pattern_layer`` (layers)
    AE 4-Color Gradient and Cell Pattern are generators: they REPLACE the layer's picture with a pattern that depends only on
    its parameters (Blend With Original aside). In the kit that is a layer (a `core.shader_layer`, like
    `lookfx.fractal_noise_layer` and `shape.radial_gradient_layer`); blend mode, opacity, masks and `core.matte` give AE's
    blending with what is below. The material holds one node group per effect, so the pattern renders without any Python.
``noise``, ``light_rays``, ``lens_flare`` (comp stage, ``fx.<id>(...)``)
    These work ON a picture: AE Noise perturbs the layer's own pixels, Light Rays smear the layer's bright parts, and
    Lens Flare is drawn over the layer it is applied to (in AE usually a black solid in Screen / Add mode, or the footage
    itself). So they are effects in the per-layer stack; on `comp.adjustment_layer` they act on everything below.

Comp-stage effects registered here (every numeric parameter keyable with ``fx.of(L)[i].key``):

``noise``        AE Noise (Amount of Noise, Use Color Noise, Clip Result Values): per-pixel White Noise Texture (4D) whose W is
                 the scene frame (CompositorNodeSceneTime), a new pattern every frame without keys.
``light_rays``   AE CC Light Rays / Fusion Rays / Resolve Light Rays: the compositor Glare node in 'Sun Beams' mode
                 (threshold -> radial smear away from the source point) x intensity x tint, added onto the layer.
``lens_flare``   AE Lens Flare / Resolve Lens Flare: a synthetic point source built from Math nodes, run through Glare
                 'Ghosts' (the discs mirrored along the line through the frame centre) and Glare 'Streaks' (the star), plus an
                 analytic halo and ring; type presets for AE's three lens types.

Importing this module registers the effects. A reopened .blend that uses them imports it by itself once the ids are in
`fx.BUILTIN_PROVIDERS`. See docs/reference/effects_2d/genfx.md.
"""
from __future__ import annotations

import math

import bpy

from . import core, fx
from .distortfx import _frame_size
from .fx import Param, _choice, _group_node, _is_num, _premul, _screen_xy, _straight

__all__ = ['four_color_gradient_layer', 'key_four_color_gradient', 'cell_pattern_layer', 'key_cell_pattern',
           'ensure_four_color_group', 'ensure_cell_group', 'FOUR_COLOR_GROUP', 'CELL_GROUP', 'CELL_TYPES', 'OVERFLOW',
           'FOUR_COLOR_BLEND_K', 'NOISE_GAIN', 'LIGHT_RAYS_LENGTH_PER_RADIUS', 'FLARE_TYPES', 'IDS', 'LAYER_FUNCTIONS']

IDS = ('noise', 'light_rays', 'lens_flare')
LAYER_FUNCTIONS = ('four_color_gradient_layer', 'cell_pattern_layer')

_EPS = 1e-6


_LIGHT_OPS = ('add', 'screen')


def _add_light(g, img, light, operation='add'):
    """Premultiplied 'plus' of a light picture (r, g, b sockets, >= 0) onto `img`: rgb = min(o + l, alpha_out),
    alpha_out = a + la (1 - a), la = clamp(max(l.rgb)). The light shows where the layer is transparent too.
    operation 'screen': rgb = min(o + l' - o l', alpha_out) with l' = clamp(l): a bright sky is not pushed to white as fast."""
    m = fx._M(g)
    r, gg, b, a = g.split_color(img)
    la = g.clamp01(g.op('MAXIMUM', g.op('MAXIMUM', light[0], light[1]), light[2]))
    ao = g.op('SUBTRACT', g.op('ADD', a, la), g.op('MULTIPLY', a, la))
    if operation == 'screen':
        out = []
        for c, lc in zip((r, gg, b), light):
            lc = g.clamp01(lc)
            out.append(m('MINIMUM', g.op('SUBTRACT', g.op('ADD', c, lc), g.op('MULTIPLY', c, lc)), ao))
        return g.join_color(*out, ao)
    out = [m('MINIMUM', g.op('ADD', c, lc), ao) for c, lc in zip((r, gg, b), light)]
    return g.join_color(*out, ao)


def _norm_op(v):
    return fx._choice('operation', _LIGHT_OPS)(v)


def _frame_centre(center):
    """`center` None = the middle of the current scene's frame; a given (x, y) is used as is."""
    if center is None:
        W, H = _frame_size()
        return W / 2.0, H / 2.0
    return float(center[0]), float(center[1])


def _vec_to_tree(g, x, y):
    return g._xyz(x, y)


# =================================================================================================== noise

NOISE_GAIN = 1.0
"""`noise`: the uniform noise added at amount 1 spans +-NOISE_GAIN / 2 (stdev NOISE_GAIN / sqrt(12) = 0.289 code values).
A look guess for AE's Amount of Noise 100 % (AE does not publish its formula); amount scales it linearly."""


@fx.register('noise', 'comp',
             [Param('amount', 0.0, '', (0.0, None), 'AE Amount of Noise % / 100: noise c += amount * NOISE_GAIN * (u - 0.5)'),
              Param('color_noise', 1, '', (0, 1), 'AE Noise Type "Use Color Noise": 1 = independent R, G, B noise, 0 = one '
                    'value for all three', keyable=False, type='int'),
              Param('clip', 1, '', (0, 1), 'AE Clipping "Clip Result Values": 1 = clamp to 0..1, 0 = wrap around (a bright '
                    'pixel pushed over 1 comes back dark)', keyable=False, type='int'),
              Param('seed', 0, '', (0, 100000), 'pattern seed (W offset 1000 per seed)', keyable=False, type='int'),
              Param('animated', 1, '', (0, 1), '1 = a new pattern every frame (W = scene frame), 0 = one held pattern',
                    keyable=False, type='int')],
             'After Effects Noise. u = White Noise Texture (4D) at the integer pixel, W = frame (CompositorNodeSceneTime) + 1000 '
             'seed: uniform 0..1, independent per pixel and per frame. Straight colour c = c + amount * NOISE_GAIN (1.0, a guess) '
             '* (u - 0.5), u per channel (color_noise 1) or shared (0); clip 1: clamp 0..1, clip 0: wrap (fract). Alpha unchanged.')
def _noise_fx(g, img, p, ctx):
    m = fx._M(g)
    k = m('MULTIPLY', p['amount'], NOISE_GAIN)
    if _is_num(k) and k == 0:
        return img
    pixels = fx._pixel_coords(g, img)
    wsock = fx._noise_w(g, p, 0.5)
    nz = g.node('ShaderNodeTexWhiteNoise', 'White noise')
    nz.noise_dimensions = '4D'
    g.tree.links.new(pixels, nz.inputs['Vector'])
    core.put(g.tree, nz.inputs['W'], wsock)
    if p['color_noise']:
        ch = g.split_color(nz.outputs['Color'])[:3]
    else:
        ch = (nz.outputs['Value'],) * 3
    r, gg, b, a = g.split_color(_straight(g, img))
    out = []
    for c, u in zip((r, gg, b), ch):
        v = m('MULTIPLY_ADD', g.op('SUBTRACT', u, 0.5), k, c)
        if p['clip']:
            v = g.clamp01(v)
        else:
            n = g.node('ShaderNodeMath', 'Wrap')
            n.operation = 'WRAP'
            core.put(g.tree, n.inputs[0], v)
            n.inputs[1].default_value = 1.0
            n.inputs[2].default_value = 0.0
            v = n.outputs[0]
        out.append(v)
    return _premul(g, g.join_color(*out, a))


# =================================================================================================== light rays

LIGHT_RAYS_LENGTH_PER_RADIUS = 0.01
"""CC Light Rays Radius -> `length` (the Glare Sun Beams Size, a fraction of the frame): length = Radius * 0.01 (a guess:
CC's default Radius 40 -> 0.4)."""

_QUALITY = ('low', 'medium', 'high')
_WARM = (1.0, 0.80, 0.55)
_COOL = (0.60, 0.80, 1.0)


def _rays_factory(center=None, intensity=1.0, length=0.4, threshold=0.5, softness=0.1, warmth=0.0, color=(1, 1, 1, 1),
                  rays_only=0, quality='high', operation='add', **kw):
    if kw:
        raise ValueError(f'fx.light_rays has no parameter(s) {sorted(kw)}')
    cx, cy = _frame_centre(center)
    return dict(center_x=cx, center_y=cy, intensity=intensity, length=length, threshold=threshold,
                softness=softness, warmth=warmth, color=color, rays_only=rays_only, quality=quality, operation=operation)


def _tint(g, warmth, color, i):
    """Channel i of the ray tint: color[i] * lerp toward _WARM (warmth > 0) or _COOL (warmth < 0)."""
    m = fx._M(g)
    w = m('MULTIPLY', m('ADD', 1.0, m('MULTIPLY', m('MAXIMUM', warmth, 0.0), _WARM[i] - 1.0)), color[i])
    return m('ADD', w, m('MULTIPLY', m('MAXIMUM', m('MULTIPLY', warmth, -1.0), 0.0), (_COOL[i] - 1.0) * color[i]))


@fx.register('light_rays', 'comp',
             [Param('center_x', 960.0, 'px', (None, None), 'source point x, frame px (AE Center / Fusion Center / Resolve Source X)'),
              Param('center_y', 540.0, 'px', (None, None), 'source point y, frame px (y down)'),
              Param('intensity', 1.0, '', (0.0, None), 'gain on the rays (AE Intensity / 100; Fusion Weight x Exposure; Resolve Brightness)'),
              Param('length', 0.4, '', (0.0, 1.0), 'ray length, fraction of the frame (Glare Size; CC Radius * 0.01, Fusion Decay, Resolve Length)'),
              Param('threshold', 0.5, '', (0.0, None), 'only pixels brighter than this cast rays (Glare Threshold; Fusion / Resolve Threshold)'),
              Param('softness', 0.1, '', (0.0, 1.0), 'soft knee of the threshold (Glare Smoothness)'),
              Param('warmth', 0.0, '', (-1.0, 1.0), 'ray tint: +1 warm (1, .8, .55), -1 cool (.6, .8, 1), 0 the source colours'),
              Param('color', (1.0, 1.0, 1.0, 1.0), '', (None, None), 'static ray tint (CC "Color" with Color from Source off)',
                    keyable=False, type='color'),
              Param('rays_only', 0, '', (0, 1), '1 = output the rays alone (CC Transfer Mode None / Resolve "Rays only")',
                    keyable=False, type='int'),
              Param('quality', 'high', '', (None, None), "Glare Quality: 'low', 'medium', 'high'", keyable=False, type='data',
                    normalize=_choice('quality', _QUALITY)),
              Param('operation', 'add', '', (None, None), "how the rays go onto the layer: 'add' (plus, default) or 'screen' "
                    "(o + r - o r, gentler on a bright layer)", keyable=False, type='data', normalize=_norm_op)],
             'AE CC Light Rays, Fusion Rays, Resolve Light Rays. CompositorNodeGlare Type "Sun Beams" on the premultiplied layer: '
             'Threshold = threshold, Smoothness = softness, Size = length, Sun Position = (center_x / W, 1 - center_y / H), '
             'Strength 1; rays = Glare output x intensity x tint (color x warmth lerp); out = layer PLUS rays (premultiplied, '
             'rgb <= alpha, alpha = a + ra (1 - a), ra = max channel of the rays). fx.light_rays(center=(x, y), ...); center None (default) = the frame centre at the time of the call. operation="screen" screens them on.',
             factory=_rays_factory)
def _light_rays_fx(g, img, p, ctx):
    m = fx._M(g)
    W, H = ctx.width, ctx.height
    k = p['intensity']
    if _is_num(k) and k == 0 and not p['rays_only']:
        return img
    sun = _vec_to_tree(g, m('MULTIPLY', p['center_x'], 1.0 / W), m('SUBTRACT', 1.0, m('MULTIPLY', p['center_y'], 1.0 / H)))
    gl = g.glare(img, 'Sun Beams', 'Light rays (Sun Beams)', Threshold=p['threshold'], Smoothness=p['softness'],
                 Size=p['length'], Strength=1.0, Saturation=1.0, Quality=p['quality'].capitalize())
    g.tree.links.new(sun, gl.inputs['Sun Position'])
    rr, rg, rb, _ = g.split_color(gl.outputs['Glare'])
    col = p['color']
    rays = [g.op('MAXIMUM', m('MULTIPLY', m('MULTIPLY', c, k), _tint(g, p['warmth'], col, i)), 0.0)
            for i, c in enumerate((rr, rg, rb))]
    if p['rays_only']:
        la = g.clamp01(g.op('MAXIMUM', g.op('MAXIMUM', rays[0], rays[1]), rays[2]))
        return g.join_color(*(m('MINIMUM', c, la) for c in rays), la)
    return _add_light(g, img, rays, p['operation'])


# =================================================================================================== lens flare

# Look presets (guesses by eye, no AE render compared). Sizes are fractions of the frame diagonal; gains are code values
# of the light at brightness 1. tint = RGB multiplier of that element.
FLARE_TYPES = {
    'zoom': dict(       # AE "50-300mm Zoom": bright core, wide halo, rainbow-ish ring, many ghosts, soft 6-point star
        core=0.010, core_gain=1.6, halo=0.07, halo_gain=0.35, halo_tint=(1.0, 0.9, 0.75),
        ring=0.16, ring_width=0.008, ring_gain=0.18, ring_tint=(0.75, 0.9, 1.0),
        ghost_size=0.035, ghost_gain=3.0, ghost_iterations=5, ghost_modulation=0.6, ghost_tint=(0.9, 0.95, 1.0),
        discs=((0.6, 0.012, .25, (1, .8, .5)), (0.25, 0.03, .12, (.6, 1, .6)), (-0.2, 0.02, .18, (.5, .7, 1)),
               (-0.45, 0.05, .10, (.8, .6, 1)), (-0.7, 0.015, .25, (1, .6, .4)), (-1.0, 0.07, .08, (.5, .9, 1))),
        streaks=6, streak_gain=0.6, streak_fade=0.93, streak_angle=15.0),
    'prime35': dict(    # AE "35mm Prime": warm, large soft glow, few faint ghosts, no star
        core=0.014, core_gain=1.4, halo=0.12, halo_gain=0.45, halo_tint=(1.0, 0.82, 0.6),
        ring=0.0, ring_width=0.01, ring_gain=0.0, ring_tint=(1, 1, 1),
        ghost_size=0.05, ghost_gain=1.5, ghost_iterations=3, ghost_modulation=0.35, ghost_tint=(1.0, 0.85, 0.7),
        discs=((0.3, 0.04, .10, (1, .7, .4)), (-0.4, 0.06, .08, (1, .8, .5)), (-0.9, 0.03, .12, (.9, .6, .3))),
        streaks=0, streak_gain=0.0, streak_fade=0.9, streak_angle=0.0),
    'prime105': dict(   # AE "105mm Prime": tight cool core, crisp 4-point star, small ghosts
        core=0.007, core_gain=1.8, halo=0.04, halo_gain=0.3, halo_tint=(0.8, 0.9, 1.0),
        ring=0.0, ring_width=0.01, ring_gain=0.0, ring_tint=(1, 1, 1),
        ghost_size=0.025, ghost_gain=2.5, ghost_iterations=4, ghost_modulation=0.5, ghost_tint=(0.8, 0.9, 1.0),
        discs=((0.5, 0.01, .25, (.6, .8, 1)), (-0.3, 0.02, .15, (.5, .7, 1)), (-0.6, 0.035, .10, (.7, .6, 1)),
               (-1.1, 0.015, .20, (.6, .9, 1))),
        streaks=4, streak_gain=0.9, streak_fade=0.95, streak_angle=45.0),
}
_FLARE_ALIASES = {'50_300mm_zoom': 'zoom', '50_300mm': 'zoom', '35mm_prime': 'prime35', '35mm': 'prime35',
                  '105mm_prime': 'prime105', '105mm': 'prime105'}


def _flare_factory(center=None, brightness=1.0, type='zoom', blend_with_original=0.0, halo=1.0, ring=1.0, ghosts=1.0,
                   streaks=1.0, flare_only=0, tint=(1, 1, 1, 1), saturation=1.0, operation='add',
                   **kw):                                  # noqa: A002 - AE's parameter name
    if kw:
        raise ValueError(f'fx.lens_flare has no parameter(s) {sorted(kw)}')
    cx, cy = _frame_centre(center)
    return dict(center_x=cx, center_y=cy, brightness=brightness, type=type,
                blend_with_original=blend_with_original, halo=halo, ring=ring, ghosts=ghosts, streaks=streaks,
                flare_only=flare_only, tint=tint, saturation=saturation, operation=operation)


@fx.register('lens_flare', 'comp',
             [Param('center_x', 960.0, 'px', (None, None), 'AE Flare Center x, frame px'),
              Param('center_y', 540.0, 'px', (None, None), 'AE Flare Center y, frame px (y down)'),
              Param('brightness', 1.0, '', (0.0, None), 'AE Flare Brightness % / 100 (gain on the whole flare)'),
              Param('type', 'zoom', '', (None, None), "AE Lens Type: 'zoom' (50-300mm Zoom), 'prime35' (35mm Prime), "
                    "'prime105' (105mm Prime); the AE names work too", keyable=False, type='data',
                    normalize=_choice('type', tuple(FLARE_TYPES), _FLARE_ALIASES)),
              Param('blend_with_original', 0.0, '', (0.0, 1.0), 'AE Blend With Original % / 100: flare x (1 - this)'),
              Param('halo', 1.0, '', (0.0, None), 'gain on the soft halo (1 = the type preset)'),
              Param('ring', 1.0, '', (0.0, None), 'gain on the ring (only zoom has one)'),
              Param('ghosts', 1.0, '', (0.0, None), 'gain on the ghost discs (Glare Ghosts)'),
              Param('streaks', 1.0, '', (0.0, None), 'gain on the star (Glare Streaks)'),
              Param('flare_only', 0, '', (0, 1), '1 = output the flare alone (on transparent)', keyable=False, type='int'),
              Param('tint', (1.0, 1.0, 1.0, 1.0), '', (None, None), 'colour multiplied onto the whole flare, static (white = '
                    'the preset colours). Pick it from the picture: a pale blue for a bright sky, a warm cream for a dark one',
                    keyable=False, type='color'),
              Param('saturation', 1.0, '', (0.0, 4.0), 'colour saturation of the flare light about its luma: 1 = the preset, '
                    '0 = grey / white light, > 1 = more colourful (applied before tint)'),
              Param('operation', 'add', '', (None, None), "how the flare goes onto the layer: 'add' (plus, default) or 'screen' "
                    "(o + f - o f with f clamped to 1; a bright sky is not blown out as fast)", keyable=False, type='data',
                    normalize=_norm_op)],
             'AE Lens Flare / Resolve Lens Flare, look-alike from native nodes. Built per pixel from Math nodes at distance d from '
             'the centre (D = frame diagonal): core exp(-(d / (c D))^2), halo 1 / (1 + (d / (h D))^2), ring exp(-((d - R D) / (w D))^2), '
             'crisp ghost discs at frame centre + t (centre - frame centre) for the preset t list; a soft disc (radius ghost_size D) through CompositorNodeGlare "Ghosts" (copies scaled about the frame centre, '
             'so the discs line up on the axis centre -> frame centre and beyond, colour modulation on); the core through Glare '
             '"Streaks" (preset count / angle / fade). Light = brightness (1 - blend_with_original) x sum(gain x tint x element), '
             'added onto the layer (premultiplied plus, or screen with operation=\'screen\'); light = lerp(luma, light, saturation) x tint. '
             'center None (default) = the frame centre when the effect is made. Presets in genfx.FLARE_TYPES (look guesses).',
             factory=_flare_factory)
def _lens_flare_fx(g, img, p, ctx):
    m = fx._M(g)
    W, H = ctx.width, ctx.height
    D = math.hypot(W, H)
    pr = FLARE_TYPES[p['type']]
    gain = m('MULTIPLY', p['brightness'], m('SUBTRACT', 1.0, p['blend_with_original']))
    if _is_num(gain) and gain == 0 and not p['flare_only']:
        return img
    x, y = _screen_xy(g, img, H)
    dx, dy = g.op('SUBTRACT', x, p['center_x']), g.op('SUBTRACT', y, p['center_y'])
    d = g.op('SQRT', g.op('ADD', g.op('MULTIPLY', dx, dx), g.op('MULTIPLY', dy, dy)))

    def gauss(r, w):
        t = g.op('DIVIDE', g.op('SUBTRACT', d, r * D) if r else d, max(w * D, 0.5))
        return g.op('EXPONENT', g.op('MULTIPLY', g.op('MULTIPLY', t, t), -1.0))
    core_v = gauss(0.0, pr['core'])
    hd = g.op('DIVIDE', d, pr['halo'] * D)
    halo_v = g.op('DIVIDE', 1.0, g.op('ADD', 1.0, g.op('MULTIPLY', hd, hd)))
    terms = [(core_v, pr['core_gain'], (1.0, 1.0, 1.0), None),
             (halo_v, pr['halo_gain'], pr['halo_tint'], p['halo'])]
    if pr['ring_gain'] > 0:
        terms.append((gauss(pr['ring'], pr['ring_width']), pr['ring_gain'], pr['ring_tint'], p['ring']))
    light = [0.0, 0.0, 0.0]
    for v, k0, tint, user in terms:
        kk = m('MULTIPLY', k0, user) if user is not None else k0
        for i in range(3):
            light[i] = m('ADD', light[i], m('MULTIPLY', v, m('MULTIPLY', kk, tint[i])))
    kd = m('MULTIPLY', 1.0, p['ghosts'])
    for t, rr, k0, tint in pr['discs']:              # crisp ghost discs on the axis flare centre -> frame centre
        ex = m('ADD', W / 2, m('MULTIPLY', m('SUBTRACT', p['center_x'], W / 2), t))
        ey = m('ADD', H / 2, m('MULTIPLY', m('SUBTRACT', p['center_y'], H / 2), t))
        ddx, ddy = g.op('SUBTRACT', x, ex), g.op('SUBTRACT', y, ey)
        dd = g.op('SQRT', g.op('ADD', g.op('MULTIPLY', ddx, ddx), g.op('MULTIPLY', ddy, ddy)))
        disc = g.clamp01(g.op('DIVIDE', g.op('SUBTRACT', rr * D, dd), max(0.15 * rr * D, 0.75)))
        for i in range(3):
            light[i] = m('ADD', light[i], m('MULTIPLY', disc, m('MULTIPLY', kd, k0 * tint[i])))
    if pr['ghost_gain'] > 0:
        rg = pr['ghost_size'] * D
        disc = g.clamp01(g.op('DIVIDE', g.op('SUBTRACT', rg, d), max(0.25 * rg, 1.0)))
        gs = g.glare(g.join_color(disc, disc, disc, 1.0), 'Ghosts', 'Flare ghosts (Glare Ghosts)', Threshold=0.0,
                    Smoothness=0.0, Strength=1.0, Saturation=1.0, Iterations=pr['ghost_iterations'],
                    Quality='High', **{'Color Modulation': pr['ghost_modulation']})
        gc = g.split_color(gs.outputs['Glare'])
        kk = m('MULTIPLY', pr['ghost_gain'], p['ghosts'])
        for i in range(3):
            light[i] = m('ADD', light[i], m('MULTIPLY', gc[i], m('MULTIPLY', kk, pr['ghost_tint'][i])))
    if pr['streaks'] > 0 and pr['streak_gain'] > 0:
        st = g.glare(g.join_color(core_v, core_v, core_v, 1.0), 'Streaks', 'Flare star (Glare Streaks)', Threshold=0.0,
                    Smoothness=0.0, Strength=1.0, Saturation=0.0, Streaks=int(pr['streaks']),
                    Quality='High', Fade=pr['streak_fade'], **{'Streaks Angle': math.radians(pr['streak_angle'])})
        sc_ = g.split_color(st.outputs['Glare'])
        kk = m('MULTIPLY', pr['streak_gain'], p['streaks'])
        for i in range(3):
            light[i] = m('ADD', light[i], m('MULTIPLY', sc_[i], kk))
    sat = p['saturation']
    if not (_is_num(sat) and sat == 1):                   # about the Rec.709 luma of the light
        lum = fx._luma(m, light[0], light[1], light[2])
        light = [m('ADD', lum, m('MULTIPLY', m('SUBTRACT', c, lum), sat)) for c in light]
    tint = p['tint']
    if any(abs(t - 1.0) > 1e-9 for t in tint[:3]):
        light = [m('MULTIPLY', c, t) for c, t in zip(light, tint[:3])]
    light = [g.op('MAXIMUM', m('MULTIPLY', c, gain), 0.0) for c in light]
    if p['flare_only']:
        la = g.clamp01(g.op('MAXIMUM', g.op('MAXIMUM', light[0], light[1]), light[2]))
        return g.join_color(*(m('MINIMUM', c, la) for c in light), la)
    return _add_light(g, img, light, p['operation'])


# =================================================================================================== 4-color gradient layer

FOUR_COLOR_GROUP = 'blender2dkits.four_color_gradient'
_FOUR_VERSION = 2
FOUR_COLOR_BLEND_K = 200.0
"""AE Blend -> inverse-distance exponent: p = FOUR_COLOR_BLEND_K / Blend (Blend 100 -> p = 2, Shepard's classic; larger
Blend = smoother, smaller = sharper, Voronoi-like regions). A guess by eye: AE does not publish its blend formula."""
_FC_EPS = 1e-3


def ensure_four_color_group():
    """The shader node group `blender2dkits.four_color_gradient` (built once per .blend). Inputs X, Y (pixel, frame px),
    P1 X .. P4 Y (points, frame px), Color 1..4, Blend (AE Blend); output Color = sum(w_i C_i) / sum(w_i),
    w_i = ((dmin + eps) / (d_i + eps)) ^ (FOUR_COLOR_BLEND_K / Blend)."""
    ng, build = fx._shader_group(FOUR_COLOR_GROUP, _FOUR_VERSION)
    if not build:
        return ng

    fx._input_socket(ng, 'X', 'NodeSocketFloat', 0.0, 'pixel x, frame px')
    fx._input_socket(ng, 'Y', 'NodeSocketFloat', 0.0, 'pixel y, frame px (down)')
    for i in range(1, 5):
        fx._input_socket(ng, f'P{i} X', 'NodeSocketFloat', 0.0, f'point {i} x, frame px')
        fx._input_socket(ng, f'P{i} Y', 'NodeSocketFloat', 0.0, f'point {i} y, frame px (down)')
    for i in range(1, 5):
        fx._input_socket(ng, f'Color {i}', 'NodeSocketColor', (1.0, 1.0, 1.0, 1.0), f'colour {i}, sRGB code values')
    for i in range(1, 5):
        fx._input_socket(ng, f'Alpha {i}', 'NodeSocketFloat', 1.0, f'alpha of colour {i} (the colour is weighted by it too)')
    fx._input_socket(ng, 'Blend', 'NodeSocketFloat', 100.0, 'AE Blend: exponent p = 200 / Blend')
    ng.interface.new_socket('Color', in_out='OUTPUT', socket_type='NodeSocketColor')
    ng.interface.new_socket('Alpha', in_out='OUTPUT', socket_type='NodeSocketFloat')
    g = core.Graph(ng)
    gi = g.node('NodeGroupInput')
    go = g.node('NodeGroupOutput')
    X, Y = gi.outputs['X'], gi.outputs['Y']
    ds = []
    for i in range(1, 5):
        ddx = g.op('SUBTRACT', X, gi.outputs[f'P{i} X'])
        ddy = g.op('SUBTRACT', Y, gi.outputs[f'P{i} Y'])
        ds.append(g.op('SQRT', g.op('ADD', g.op('MULTIPLY', ddx, ddx), g.op('MULTIPLY', ddy, ddy))))
    dmin = g.op('MINIMUM', g.op('MINIMUM', ds[0], ds[1]), g.op('MINIMUM', ds[2], ds[3]))
    num = g.op('ADD', dmin, _FC_EPS)
    pexp = g.op('DIVIDE', FOUR_COLOR_BLEND_K, g.op('MAXIMUM', gi.outputs['Blend'], 1.0))
    ws = [g.op('POWER', g.op('DIVIDE', num, g.op('ADD', di, _FC_EPS)), pexp) for di in ds]      # nearest point: weight 1
    tot = g.op('ADD', g.op('ADD', ws[0], ws[1]), g.op('ADD', ws[2], ws[3]))
    chans = [0.0, 0.0, 0.0]
    wsum = 0.0                                              # sum(w_i a_i): the colour is weighted by alpha too
    for i, w in enumerate(ws):
        sep = g.node('ShaderNodeSeparateColor')
        g.tree.links.new(gi.outputs[f'Color {i + 1}'], sep.inputs[0])
        wa = g.op('MULTIPLY', w, gi.outputs[f'Alpha {i + 1}'])
        wsum = wa if i == 0 else g.op('ADD', wsum, wa)
        for c in range(3):
            t = g.op('MULTIPLY', sep.outputs[c], wa)
            chans[c] = t if i == 0 else g.op('ADD', chans[c], t)
    comb = g.node('ShaderNodeCombineColor')
    den = g.op('MAXIMUM', wsum, 1e-6)
    for c in range(3):
        g.tree.links.new(g.op('DIVIDE', chans[c], den), comb.inputs[c])
    g.tree.links.new(comb.outputs[0], go.inputs['Color'])
    g.tree.links.new(g.op('DIVIDE', wsum, tot), go.inputs['Alpha'])
    g.arrange()
    return ng


def _points4(points, rect):
    x, y, w, h = rect
    if points is None:
        points = [(x + w * .1, y + h * .1), (x + w * .9, y + h * .1), (x + w * .1, y + h * .9), (x + w * .9, y + h * .9)]
    pts = [tuple(float(v) for v in q) for q in points]
    if len(pts) != 4 or any(len(q) != 2 or not all(math.isfinite(v) for v in q) for q in pts):
        raise ValueError('points is four (x, y) frame px points')
    return pts


_FC_DEFAULT_COLORS = ('#ffff00', '#00ff00', '#ff00ff', '#0000ff')      # AE defaults: yellow, green, magenta, blue


def four_color_gradient_layer(name, rect, points=None, colors=None, blend_amount=100.0, z=1, opacity=1.0, blend='normal',
                              effects=None, collection=None, blur=None, soft=None, pixelate=None):
    """AE 4-Color Gradient as a layer: a plane `rect=(x, y, w, h)` px whose material evaluates the node group
    `blender2dkits.four_color_gradient` at every pixel.

    points = four (x, y) frame px (AE Point 1..4; default 10 % in from the rect corners: top-left, top-right, bottom-left,
    bottom-right); colors = four colours (AE Color 1..4, default AE's yellow, green, magenta, blue; an RGBA / 'rgba()' /
    '#rrggbbaa' colour carries its alpha: the layer alpha = sum(w_i a_i) / sum(w_i), the colour is weighted by w_i a_i, so a
    gradient can fade to transparent); blend_amount = AE Blend
    (exponent p = FOUR_COLOR_BLEND_K / blend_amount = 200 / blend_amount, a guess; `blend` stays the kit's CSS blend mode). Colour = sum(w_i C_i) / sum(w_i), w_i = (dmin / d_i)^p
    (inverse-distance weights, sRGB code values). AE Jitter is not built (add `fx.noise` at a tiny amount for dither);
    Opacity / Blending Mode = the layer's `opacity` / `blend` (CSS names). Keyable: `key_four_color_gradient`."""
    pts = _points4(points, rect)
    cols = [fx.parse_color(c) for c in (colors or _FC_DEFAULT_COLORS)]
    if len(cols) != 4:
        raise ValueError('colors is four colours')
    if not (math.isfinite(float(blend_amount)) and float(blend_amount) > 0):
        raise ValueError('blend_amount must be > 0')

    def build(g, px):
        n = g.node('ShaderNodeGroup', '4-Color Gradient')
        n.node_tree = ensure_four_color_group()
        n.name = '4-Color Gradient'
        g.tree.links.new(px[0], n.inputs['X'])
        g.tree.links.new(px[1], n.inputs['Y'])
        for i, (q, c) in enumerate(zip(pts, cols), 1):
            n.inputs[f'P{i} X'].default_value, n.inputs[f'P{i} Y'].default_value = q
            n.inputs[f'Color {i}'].default_value = (c[0], c[1], c[2], 1.0)
            n.inputs[f'Alpha {i}'].default_value = float(c[3])
        n.inputs['Blend'].default_value = float(blend_amount)
        return n.outputs['Color'], (n.outputs['Alpha'] if any(c[3] < 1.0 for c in cols) else 1.0)

    src = {'builder': 'genfx.four_color_gradient_layer', 'points': [list(q) for q in pts],
           'colors': [list(c) for c in cols], 'blend_amount': float(blend_amount)}
    return core.shader_layer(name, rect, build, z=z, opacity=opacity, blend=blend, effects=effects, collection=collection,
                             blur=blur, soft=soft, pixelate=pixelate, kind='four_color_gradient', source=src)


def key_four_color_gradient(layer, frame=None, points=None, colors=None, blend_amount=None, opacity=None, interpolation=None,
                            curve=None):
    """Keyframe a four_color_gradient_layer at `frame` (by keyword, CONTRACT.md); only the given values are keyed (hard cut
    by default). points / colors: lists of four entries; an entry None is left alone. Colours are keyed as RGBA code values."""
    core._need_frame('key_four_color_gradient', frame)
    core._resolve_interp('key_four_color_gradient', interpolation, curve)
    node = _group_node(layer, '4-Color Gradient', 'four_color_gradient_layer')
    for name, vals in (('points', points), ('colors', colors)):
        if vals is not None and len(vals) != 4:
            raise ValueError(f'{name} is a list of four entries (None = leave that one)')
    for i, q in enumerate(points or (), 1):
        if q is not None:
            core.key(node.inputs[f'P{i} X'], 'default_value', float(q[0]), frame, interpolation, curve)
            core.key(node.inputs[f'P{i} Y'], 'default_value', float(q[1]), frame, interpolation, curve)
    for i, c in enumerate(colors or (), 1):
        if c is not None:
            cc = fx.parse_color(c)
            core.key(node.inputs[f'Color {i}'], 'default_value', (cc[0], cc[1], cc[2], 1.0), frame, interpolation, curve)
            core.key(node.inputs[f'Alpha {i}'], 'default_value', float(cc[3]), frame, interpolation, curve)
    if blend_amount is not None:
        core.key(node.inputs['Blend'], 'default_value', float(blend_amount), frame, interpolation, curve)
    if opacity is not None:
        core.key_opacity(layer, opacity, frame, interpolation, curve)
    return layer


# =================================================================================================== cell pattern layer

CELL_GROUP = 'blender2dkits.cell_pattern'
_CELL_VERSION = 2
CELL_TYPES = ('bubbles', 'crystals', 'plates', 'crystallize', 'pillow', 'tubular')
"""Cell shapes (index = the group's Type input). Look guesses of AE's patterns from two Voronoi Texture nodes (4D):
bubbles  1 - (F1 / 0.7)^2, F1 = 4D distance to the nearest point (bright domes that grow and shrink with evolution)
crystals clamp(e / 0.3), e = distance to the cell edge (faceted pyramids, black seams)
plates   r * clamp(e / 0.04), r = random grey of the cell (flat tiles with thin dark seams)
crystallize r (flat random grey per cell, no seams)
pillow   sqrt(clamp(e / 0.25)) (rounded cushions)
tubular  sqrt(1 - clamp(e / 0.12)^2) (round tubes along the cell edges)."""
_CELL_ALIASES = {'crystals_hq': 'crystals', 'mixed_crystals': 'crystals', 'plates_hq': 'plates', 'static_plates': 'plates',
                 'static_plates_hq': 'plates', 'crystallize_hq': 'crystallize', 'bubble': 'bubbles'}
OVERFLOW = ('clip', 'soft_clamp', 'wrap_back')
_OVERFLOW_ALIASES = {'soft': 'soft_clamp', 'wrap': 'wrap_back', 'clamp': 'clip'}
_CELL_ORIGIN = (0.3183, 0.1592, 0.4142, 0.2718)
_CELL_INPUTS = (  # name, default, doc
    ('X', 0.0, 'pixel x, frame px'), ('Y', 0.0, 'pixel y, frame px (down)'),
    ('Type', 0.0, 'cell shape index: ' + ', '.join(f'{i} {t}' for i, t in enumerate(CELL_TYPES))),
    ('Size', 60.0, 'AE Size: cell spacing, px'), ('Offset X', 0.0, 'AE Offset x, frame px'), ('Offset Y', 0.0, 'AE Offset y, frame px'),
    ('Disperse', 1.0, 'AE Disperse (0 = a square grid, 1 = fully random; Voronoi Randomness, clamped to 1)'),
    ('Evolution', 0.0, 'AE Evolution, degrees (360 = one W unit of the 4D Voronoi)'), ('Seed', 0.0, 'random seed (W offset 10 per seed)'),
    ('Contrast', 100.0, 'AE Contrast (100 = unchanged)'), ('Invert', 0.0, '1 = AE Invert'),
    ('Overflow', 0.0, 'AE Overflow: 0 clip, 1 soft clamp, 2 wrap back'),
    ('Seam', 1.0, 'seam width factor of crystals / plates / pillow / tubular (1 = the built-in 0.3 / 0.04 / 0.25 / 0.12 of a cell)'))
_CELL_KEYS = {'size': 'Size', 'disperse': 'Disperse', 'evolution': 'Evolution', 'seed': 'Seed', 'contrast': 'Contrast',
              'invert': 'Invert', 'seam': 'Seam'}


def ensure_cell_group():
    """The shader node group `blender2dkits.cell_pattern` (built once per .blend): inputs `_CELL_INPUTS`, output Value 0..1."""
    ng, build = fx._shader_group(CELL_GROUP, _CELL_VERSION)
    if not build:
        return ng
    for nm, dv, doc in _CELL_INPUTS:
        fx._input_socket(ng, nm, 'NodeSocketFloat', dv, doc)
    ng.interface.new_socket('Value', in_out='OUTPUT', socket_type='NodeSocketFloat')
    g = core.Graph(ng)
    gi = g.node('NodeGroupInput')
    go = g.node('NodeGroupOutput')
    I = {nm: gi.outputs[nm] for nm, _, _ in _CELL_INPUTS}
    sz = g.op('MAXIMUM', I['Size'], 1e-3)
    u = g.op('ADD', g.op('DIVIDE', g.op('SUBTRACT', I['X'], I['Offset X']), sz), _CELL_ORIGIN[0])
    v = g.op('ADD', g.op('DIVIDE', g.op('SUBTRACT', I['Y'], I['Offset Y']), sz), _CELL_ORIGIN[1])
    vec = g._xyz(u, v)
    vec.node.inputs[2].default_value = _CELL_ORIGIN[2]
    wv = g.op('ADD', g.op('DIVIDE', I['Evolution'], 360.0), g.op('ADD', g.op('MULTIPLY', I['Seed'], 10.0), _CELL_ORIGIN[3]))
    rnd = g.clamp01(I['Disperse'])

    def voronoi(feature, label):
        n = g.node('ShaderNodeTexVoronoi', label)
        n.voronoi_dimensions = '4D'
        n.feature = feature
        n.distance = 'EUCLIDEAN'
        n.inputs['Scale'].default_value = 1.0
        g.tree.links.new(vec, n.inputs['Vector'])
        core.put(ng, n.inputs['W'], wv)
        core.put(ng, n.inputs['Randomness'], rnd)
        return n
    f1 = voronoi('F1', 'Cells (F1)')
    edge = voronoi('DISTANCE_TO_EDGE', 'Cell edges')
    sep = g.node('ShaderNodeSeparateColor')
    g.tree.links.new(f1.outputs['Color'], sep.inputs[0])
    r = sep.outputs[0]
    e = edge.outputs['Distance']
    sq = lambda a: g.op('MULTIPLY', a, a)
    bub = g.clamp01(g.op('SUBTRACT', 1.0, sq(g.op('DIVIDE', f1.outputs['Distance'], 0.7))))
    seam = g.op('MAXIMUM', I['Seam'], 1e-3)
    sw = lambda w: g.op('MULTIPLY', seam, w)
    cry = g.clamp01(g.op('DIVIDE', e, sw(0.3)))
    pla = g.op('MULTIPLY', r, g.clamp01(g.op('DIVIDE', e, sw(0.04))))
    pil = g.op('SQRT', g.clamp01(g.op('DIVIDE', e, sw(0.25))))
    tub = g.op('SQRT', g.op('SUBTRACT', 1.0, sq(g.clamp01(g.op('DIVIDE', e, sw(0.12))))))
    vals = (bub, cry, pla, r, pil, tub)

    def pick(index, options):
        out = None
        for k, val in enumerate(options):
            n = g.node('ShaderNodeMath')
            n.operation = 'COMPARE'
            core.put(ng, n.inputs[0], index)
            n.inputs[1].default_value = float(k)
            n.inputs[2].default_value = 0.5
            t = g.op('MULTIPLY', n.outputs[0], val)
            out = t if out is None else g.op('ADD', out, t)
        return out
    val = pick(I['Type'], vals)
    val = g.op('ADD', val, g.op('MULTIPLY', I['Invert'], g.op('SUBTRACT', 1.0, g.op('MULTIPLY', val, 2.0))))
    c = g.op('ADD', g.op('MULTIPLY', g.op('SUBTRACT', val, 0.5), g.op('DIVIDE', I['Contrast'], 100.0)), 0.5)
    clip = g.clamp01(c)
    soft = g.clamp01(g.op('ADD', 0.5, g.op('MULTIPLY', g.op('TANH', g.op('MULTIPLY', g.op('SUBTRACT', c, 0.5), 2.0)),
                                             0.5 / math.tanh(1.0))))
    pp = g.node('ShaderNodeMath', 'Wrap back')
    pp.operation = 'PINGPONG'
    g.tree.links.new(c, pp.inputs[0])
    pp.inputs[1].default_value = 1.0
    out = g.clamp01(pick(I['Overflow'], (clip, soft, pp.outputs[0])))
    g.tree.links.new(out, go.inputs['Value'])
    g.arrange()
    return ng


def cell_pattern_layer(name, rect, cell_type='bubbles', size=60.0, disperse=1.0, contrast=100.0, overflow='clip', invert=False,
                       offset=None, evolution=0.0, seed=0, colors=None, z=1, opacity=1.0, blend='normal', effects=None,
                       collection=None, blur=None, soft=None, pixelate=None, seam=1.0):
    """AE Cell Pattern as a layer: a plane `rect=(x, y, w, h)` px whose material evaluates the node group
    `blender2dkits.cell_pattern` (two 4D Voronoi Texture nodes: F1 and distance to edge) at every pixel.

    cell_type: one of CELL_TYPES ('bubbles', 'crystals', 'plates', 'crystallize', 'pillow', 'tubular'; AE's HQ / Static /
    Mixed variants map to their base type); size = AE Size (cell spacing px); disperse = AE Disperse (Voronoi Randomness,
    0..1; AE's 1..1.5 counts as 1); contrast (AE, 100 = unchanged); overflow 'clip' | 'soft_clamp' | 'wrap_back';
    invert; offset = (x, y) frame px of the pattern origin (default the rect centre); evolution degrees (4D W = evolution /
    360: key it linearly for continuous motion; cells drift, grow and shrink); seed; colors = (dark, light) maps 0 -> dark,
    1 -> light (default black -> white). Value = overflow((v' - 0.5) * contrast / 100 + 0.5), v' = v (inverted when invert).
    seam = width factor of the seams (crystals / plates / pillow / tubular; 1 = built in, 0.3 = hair-thin, 3 = broad; keyable).
    Keyable: `key_cell_pattern`. readback reports kind 'cell_pattern'."""
    ct = _choice('cell_type', CELL_TYPES, _CELL_ALIASES)(cell_type)
    ov = _choice('overflow', OVERFLOW, _OVERFLOW_ALIASES)(overflow)
    x, y, w, h = rect
    ox, oy = (x + w / 2, y + h / 2) if offset is None else (float(offset[0]), float(offset[1]))
    vals = {'Type': float(CELL_TYPES.index(ct)), 'Size': size, 'Offset X': ox, 'Offset Y': oy, 'Disperse': disperse,
            'Evolution': evolution, 'Seed': seed, 'Contrast': contrast, 'Invert': 1.0 if invert else 0.0,
            'Overflow': float(OVERFLOW.index(ov)), 'Seam': seam}
    for k, v in vals.items():
        if not math.isfinite(float(v)):
            raise ValueError(f'cell_pattern_layer: {k} must be finite')
    if float(size) <= 0:
        raise ValueError('size must be > 0 px')
    if float(seam) <= 0:
        raise ValueError('seam must be > 0')
    dark, light = ((0, 0, 0), (1, 1, 1)) if colors is None else colors
    dark, light = fx.parse_color(dark), fx.parse_color(light)

    def build(g, px):
        n = g.node('ShaderNodeGroup', 'Cell Pattern')
        n.node_tree = ensure_cell_group()
        n.name = 'Cell Pattern'
        g.tree.links.new(px[0], n.inputs['X'])
        g.tree.links.new(px[1], n.inputs['Y'])
        for k, v in vals.items():
            n.inputs[k].default_value = float(v)
        val = n.outputs['Value']
        if colors is None:
            return g.join_color(val, val, val), 1.0
        col = g.node('ShaderNodeMix', 'Colors')
        col.data_type = 'RGBA'
        g.tree.links.new(val, col.inputs[0])
        col.inputs[6].default_value = dark
        col.inputs[7].default_value = light
        alpha = 1.0 if dark[3] == light[3] == 1.0 else g.op('ADD', dark[3], g.op('MULTIPLY', val, light[3] - dark[3]))
        return col.outputs[2], alpha

    src = {'builder': 'genfx.cell_pattern_layer', 'cell_type': ct, 'size': float(size), 'disperse': float(disperse),
           'contrast': float(contrast), 'overflow': ov, 'invert': bool(invert), 'offset': [ox, oy],
           'evolution': float(evolution), 'seed': float(seed), 'colors': None if colors is None else [list(dark), list(light)],
           'seam': float(seam)}
    return core.shader_layer(name, rect, build, z=z, opacity=opacity, blend=blend, effects=effects, collection=collection,
                             blur=blur, soft=soft, pixelate=pixelate, kind='cell_pattern', source=src)


def key_cell_pattern(layer, frame=None, size=None, disperse=None, contrast=None, evolution=None, offset=None, seed=None,
                     invert=None, opacity=None, interpolation=None, curve=None, seam=None):
    """Keyframe a cell_pattern_layer at `frame` (by keyword); only the given values are keyed (hard cut by default; use
    curve='linear' for a steady evolution). offset = (x, y) frame px."""
    core._need_frame('key_cell_pattern', frame)
    core._resolve_interp('key_cell_pattern', interpolation, curve)
    node = _group_node(layer, 'Cell Pattern', 'cell_pattern_layer')
    given = dict(size=size, disperse=disperse, contrast=contrast, evolution=evolution, seed=seed, invert=invert, seam=seam)
    socks = {_CELL_KEYS[k]: float(v) for k, v in given.items() if v is not None}
    if offset is not None:
        socks['Offset X'], socks['Offset Y'] = float(offset[0]), float(offset[1])
    return fx._key_group_inputs(layer, node, socks, frame, interpolation, curve, opacity)
