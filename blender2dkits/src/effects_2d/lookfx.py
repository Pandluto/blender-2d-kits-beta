# SPDX-License-Identifier: GPL-3.0-or-later
"""blender2dkits.lookfx - ready-made "look" effects of After Effects / Fusion / DaVinci Resolve on native Blender nodes.

    from blender2dkits import core, fx, lookfx
    L = core.image_layer("hero", path, rect, effects=[fx.ae_glow(0.6, 12, 1.5), fx.hue_saturation(30, -20, 0),
                                                      fx.curves(rgb=[(0, 0), (0.5, 0.62), (1, 1)]), fx.film_grain(1.0, 1.5)])
    fx.of(L)[0].key("intensity", 0.0, 1, curve="ease-out"); fx.of(L)[0].key("intensity", 1.5, 20)
    N = lookfx.fractal_noise_layer("noise", (0, 0, 1920, 1080), scale=200, complexity=5, evolution=0)
    lookfx.key_fractal_noise(N, evolution=0, frame=1, curve="linear"); lookfx.key_fractal_noise(N, evolution=720, frame=120)

Comp-stage effects registered here (``fx.<id>(...)``; every numeric parameter keyable with ``fx.of(L)[i].key``):

``ae_glow``         AE Glow / Fusion Glow, Soft Glow / Resolve Glow: brightness threshold -> calibrated Gaussian -> x intensity
                    -> add / screen / lighten onto the original (or the original on top, or the glow alone).
``hue_saturation``  AE Hue/Saturation master controls + Colorize (Photoshop formulas: HSL saturation, lightness mixes to
                    black / white), on Blender's Separate / Combine Color nodes in HSL mode.
``curves``          AE Curves / Resolve Custom Curves / Fusion Color Curves: CompositorNodeCurveRGB with your control points.
``film_grain``      Resolve Film Grain / AE Add Grain / Fusion Film Grain: Perlin noise (ShaderNodeTexNoise 4D) whose W is the
                    scene frame (CompositorNodeSceneTime), so every frame has new grain without keys or drivers.

Layer builder: ``fractal_noise_layer(name, rect, ...)`` (AE Fractal Noise / Fusion Fast Noise) - a `core.shader_layer` whose
material holds one node group ``blender2dkits.fractal_noise`` (4D Noise Texture); key it with ``key_fractal_noise``.

Importing this module registers the effects. A reopened .blend that uses them imports it by itself once the ids are in
`fx.BUILTIN_PROVIDERS`. See docs/reference/effects_2d/lookfx.md.
"""
from __future__ import annotations

import math

import bpy

from . import blur, core, fx
from .fx import Param, _hsl, _is_num, _premul, _straight

__all__ = ['GLOW_SIGMA_PER_RADIUS', 'GRAIN_STDEV', 'FRACTAL_PX_PER_SCALE', 'fractal_noise_layer', 'key_fractal_noise',
           'ensure_fractal_group', 'FRACTAL_GROUP', 'IDS']

IDS = ('ae_glow', 'hue_saturation', 'curves', 'film_grain')

GLOW_SIGMA_PER_RADIUS = 0.5
"""Gaussian sigma (px) per px of AE Glow Radius. A GUESS (the value `translate_data` suggests until someone measures AE:
render a hard edge through AE Glow, read a row, `blur.step_sigma(profile)` -> sigma, k = sigma / radius)."""

GRAIN_STDEV = 0.04
"""Standard deviation (sRGB code values 0..1) of the grain `film_grain` adds at intensity 1, size 1, softness 0, before the
tonal weights. A look guess (about 10 / 255, close to AE Add Grain's default look); intensity scales it linearly."""

FRACTAL_PX_PER_SCALE = 1.0
"""`fractal_noise_layer(scale=)` is the size of the base noise cell in px. AE's Scale 100 % looks like ~100 px cells
(a guess by eye), so ``scale = AE Scale % * FRACTAL_PX_PER_SCALE``."""

_EPS = 1e-6


def _choice(name, options):
    aliases = {'ontop': 'on_top', 'a_b': 'ab', 'a__b': 'ab', 'horizontal_and_vertical': 'both',
               'h': 'horizontal', 'v': 'vertical', 'hv': 'both'}
    return fx._choice(name, options, aliases, strip_ampersand=True)


def _clamped(g, kind, a, b, label=''):
    n = g.node('ShaderNodeMath', label)
    n.operation = kind
    n.use_clamp = True
    core.put(g.tree, n.inputs[0], a)
    core.put(g.tree, n.inputs[1], b)
    return n.outputs[0]


# =================================================================================================== ae_glow

_COMPOSITE = ('behind', 'on_top', 'none')
_OPERATION = ('add', 'screen', 'lighten')
_GLOW_COLORS = ('original', 'ab')
_DIMENSIONS = ('both', 'horizontal', 'vertical')


@fx.register('ae_glow', 'comp',
             [Param('threshold', 0.6, '', (0.0, 1.0), 'Glow Threshold / 100: only parts whose luma (straight colour) is above it glow'),
              Param('radius', 10.0, 'px', (0.0, None), 'Glow Radius; Gaussian sigma = radius * GLOW_SIGMA_PER_RADIUS (0.5, a guess)'),
              Param('intensity', 1.0, '', (0.0, None), 'Glow Intensity: gain on the blurred glow (linear)'),
              Param('softness', 0.05, '', (0.0, 1.0), 'width of the threshold ramp above the threshold (0 = hard)'),
              Param('composite', 'behind', '', (None, None), "Composite Original: 'behind' (glow combined onto the original by "
                    "operation), 'on_top' (original over the glow), 'none' (the glow alone)", keyable=False, type='data',
                    normalize=_choice('composite', _COMPOSITE)),
              Param('operation', 'add', '', (None, None), "Glow Operation: 'add' (Porter-Duff plus), 'screen', 'lighten'",
                    keyable=False, type='data', normalize=_choice('operation', _OPERATION)),
              Param('colors', 'original', '', (None, None), "Glow Colors: 'original' (the layer's own colours) or 'ab' "
                    "(color_b at the faint edge -> color_a at the core)", keyable=False, type='data',
                    normalize=_choice('colors', _GLOW_COLORS)),
              Param('color_a', (1.0, 1.0, 1.0, 1.0), '', (None, None), "Color A (colors='ab'): the core", keyable=False, type='color'),
              Param('color_b', (0.0, 0.0, 0.0, 1.0), '', (None, None), "Color B (colors='ab'): the faint edge", keyable=False,
                    type='color'),
              Param('dimensions', 'both', '', (None, None), "Glow Dimensions: 'both', 'horizontal', 'vertical'", keyable=False,
                    type='data', normalize=_choice('dimensions', _DIMENSIONS))],
             'After Effects Glow (Color Channels), also Fusion Glow / Soft Glow and Resolve Glow. m = clamp((L - threshold) / softness), '
             'L = Rec.709 luma of the straight colour; glow = gaussian(premultiplied RGBA * m, sigma = radius * 0.5) * intensity; '
             "composite 'behind': out = operation(original, glow) on premultiplied RGBA (add = clamp(o + g), screen = o + g - o g, "
             "lighten = W3C lighten); 'on_top': original OVER the glow; 'none': the glow. colors 'ab': glow colour = "
             'lerp(color_b, color_a, clamp(e)), e = luma of the glow, alpha e.')
def _ae_glow_fx(g, img, p, ctx):
    m = fx._M(g)
    t, soft = p['threshold'], p['softness']
    r, gg, b, a = g.split_color(img)
    if _is_num(t) and t == 0:
        src = img
    else:
        lum = m('DIVIDE', fx._luma(m, r, gg, b), m('MAXIMUM', a, _EPS))             # luma of the straight colour
        mask = _clamped(g, 'DIVIDE', m('SUBTRACT', lum, t), m('MAXIMUM', soft, _EPS), 'Glow threshold')
        src = g.join_color(*(g.op('MULTIPLY', c, mask) for c in (r, gg, b, a)))
    sig = m('MULTIPLY', p['radius'], GLOW_SIGMA_PER_RADIUS)
    dims = p['dimensions']
    sx = 0.0 if dims == 'vertical' else sig
    sy = 0.0 if dims == 'horizontal' else sig
    if _is_num(sx) and _is_num(sy):
        bl = blur.gaussian(g.tree, src, sx, sy)
    else:
        bl = blur.gaussian_calibrated(g.tree, src, sx, sy)
    k = p['intensity']
    gr, gg_, gb, ga = g.split_color(bl)
    if p['colors'] == 'ab':
        e = g.clamp01(m('MULTIPLY', fx._luma(m, gr, gg_, gb), k))
        ca, cb = p['color_a'], p['color_b']
        glow = [g.op('MULTIPLY', g.op('ADD', cb[i], g.op('MULTIPLY', e, ca[i] - cb[i])), e) for i in range(3)] + [e]
    else:
        glow = [g.clamp01(m('MULTIPLY', c, k)) for c in (gr, gg_, gb, ga)]
    comp = p['composite']
    if comp == 'none':
        return g.join_color(*glow)
    if comp == 'on_top':
        n = g.node('CompositorNodeAlphaOver', 'Original on top of the glow')
        core.put(g.tree, n.inputs['Background'], g.join_color(*glow))
        core.put(g.tree, n.inputs['Foreground'], img)
        return n.outputs[0]
    op = p['operation']
    o = (r, gg, b, a)
    if op == 'add':
        out = [_clamped(g, 'ADD', oc, gc, 'Glow add') for oc, gc in zip(o, glow)]
    elif op == 'screen':
        out = [g.op('SUBTRACT', g.op('ADD', oc, gc), g.op('MULTIPLY', oc, gc)) for oc, gc in zip(o, glow)]
    else:                                            # W3C lighten on premultiplied values
        ga2 = glow[3]
        out = []
        for oc, gc in zip(o[:3], glow[:3]):
            hi = g.op('MAXIMUM', g.op('MULTIPLY', oc, ga2), g.op('MULTIPLY', gc, a))
            rest = g.op('ADD', g.op('MULTIPLY', oc, g.op('SUBTRACT', 1.0, ga2)), g.op('MULTIPLY', gc, g.op('SUBTRACT', 1.0, a)))
            out.append(g.op('ADD', hi, rest))
        out.append(g.op('SUBTRACT', g.op('ADD', a, ga2), g.op('MULTIPLY', a, ga2)))
    return g.join_color(*out)


# =================================================================================================== hue_saturation

@fx.register('hue_saturation', 'comp',
             [Param('hue', 0.0, 'deg', (None, None), 'Master Hue, degrees (rotation of the HSL hue)'),
              Param('saturation', 0.0, '', (-100.0, 100.0), 'Master Saturation -100..100 (-100 = grey of HSL lightness)'),
              Param('lightness', 0.0, '', (-100.0, 100.0), 'Master Lightness -100..100: mixes towards black (< 0) / white (> 0)'),
              Param('colorize', 0, '', (0, 1), '1 = Colorize: every pixel gets colorize_hue / colorize_saturation at its own luma',
                    keyable=False, type='int'),
              Param('colorize_hue', 0.0, 'deg', (None, None), 'Colorize Hue, degrees'),
              Param('colorize_saturation', 25.0, '', (0.0, 100.0), 'Colorize Saturation 0..100 (AE default 25)'),
              Param('colorize_lightness', 0.0, '', (-100.0, 100.0), 'Colorize Lightness -100..100 (same formula as lightness)')],
             'After Effects / Photoshop Hue/Saturation (master channel). Straight colour -> Separate Color (HSL): H = fract(H + hue / 360), '
             'S = clamp(S * f), f = 1 + s for s = saturation / 100 <= 0, f = 1 / (1 - s) above 0; Combine Color (HSL); then lightness '
             'l = lightness / 100: c = c (1 - |l|) + max(l, 0). colorize 1: HSL(colorize_hue, colorize_saturation / 100, luma) then '
             'colorize_lightness. Not fx.hue_rotate (the W3C matrix, which changes luma).')
def _hue_saturation_fx(g, img, p, ctx):
    m = fx._M(g)
    st = _straight(g, img)
    if p['colorize']:
        r, gg, b, a = g.split_color(st)
        lum = fx._luma(m, r, gg, b)
        comb = _hsl(g, None, separate=False)
        core.put(g.tree, comb.inputs[0], g.op('FRACT', m('MULTIPLY', p['colorize_hue'], 1 / 360)))
        core.put(g.tree, comb.inputs[1], m('MULTIPLY', p['colorize_saturation'], 0.01, clamp=True))
        core.put(g.tree, comb.inputs[2], g.clamp01(lum))
        core.put(g.tree, comb.inputs[3], a)
        lt = p['colorize_lightness']
    else:
        h, s, lq, a = _hsl(g, st)
        hue, sat = p['hue'], p['saturation']
        comb = _hsl(g, None, separate=False)
        core.put(g.tree, comb.inputs[0], h if _is_num(hue) and hue % 360 == 0 else g.op('FRACT', g.op('ADD', h, m('MULTIPLY', hue, 1 / 360))))
        if _is_num(sat) and sat == 0:
            core.put(g.tree, comb.inputs[1], s)
        else:
            sn = m('MULTIPLY', sat, 0.01)
            f = m('DIVIDE', m('ADD', 1.0, m('MINIMUM', sn, 0.0)), m('MAXIMUM', m('SUBTRACT', 1.0, m('MAXIMUM', sn, 0.0)), 1e-4))
            core.put(g.tree, comb.inputs[1], _clamped(g, 'MULTIPLY', s, f, 'Saturation'))
        core.put(g.tree, comb.inputs[2], lq)
        core.put(g.tree, comb.inputs[3], a)
        lt = p['lightness']
    out = comb.outputs[0]
    if not (_is_num(lt) and lt == 0):
        ln = m('MULTIPLY', lt, 0.01)
        keep = m('SUBTRACT', 1.0, abs(ln) if _is_num(ln) else g.op('ABSOLUTE', ln))
        add = m('MAXIMUM', ln, 0.0)
        r, gg, b, a = g.split_color(out)
        out = g.join_color(*(m('MULTIPLY_ADD', c, keep, add, clamp=True) for c in (r, gg, b)), a)
    return _premul(g, out)


# =================================================================================================== curves

_IDENT = ((0.0, 0.0), (1.0, 1.0))
_CURVE_INTERP = {'smooth': 'AUTO', 'smooth_clamped': 'AUTO_CLAMPED', 'linear': 'VECTOR'}


def _norm_points(v):
    if v is None:
        return _IDENT
    if not isinstance(v, (list, tuple)) or len(v) < 2:
        raise ValueError('a curve is a list of at least two (x, y) points, 0..1')
    out = fx._curve_points(v, 'curve', 'x', 'divide AE / Resolve 0..255 values by 255')
    return tuple(out)


def _norm_curves(v):
    if not isinstance(v, (list, tuple)) or len(v) != 4:
        raise ValueError('curves data is (rgb, r, g, b), each a list of (x, y) points')
    return tuple(_norm_points(c) for c in v)


def _curves_factory(rgb=None, r=None, g=None, b=None, mix=1.0, interpolation='smooth', **kw):
    if kw:
        raise ValueError(f'fx.curves has no parameter(s) {sorted(kw)} (rgb, r, g, b, mix, interpolation)')
    return {'points': (rgb, r, g, b), 'mix': mix, 'interpolation': interpolation}


@fx.register('curves', 'comp',
             [Param('points', (_IDENT,) * 4, '', (None, None), 'control points (rgb, r, g, b): each [(x, y), ...] in 0..1 '
                    '(fx.curves(rgb=, r=, g=, b=); a missing curve is the identity)', keyable=False, type='data',
                    normalize=_norm_curves),
              Param('mix', 1.0, '', (0.0, 1.0), 'share of the curved colour (CompositorNodeCurveRGB Factor); key this, not the points'),
              Param('interpolation', 'smooth', '', (None, None), "'smooth' (Blender Auto handles, like AE's spline), "
                    "'smooth_clamped' (no overshoot), 'linear' (straight segments)", keyable=False, type='data',
                    normalize=_choice('interpolation', tuple(_CURVE_INTERP)))],
             'After Effects Curves / Resolve Custom Curves / Fusion Color Curves: CompositorNodeCurveRGB on the straight colour, '
             'points 0..1 (x = input, y = output; 8-bit values / 255). Blender 5.3 GPU applies master then channel. CPU applies '
             'channel then master. Outside the first / last point the curve holds the end value.',
             factory=_curves_factory)
def _curves_fx(g, img, p, ctx):
    pts = p['points']
    mix = p['mix']
    if all(c == _IDENT for c in pts) or (_is_num(mix) and mix == 0):
        return img
    # Keep the original single node. Blender 5.3 CPU applies channel then master,
    # while GPU applies master then channel. Splitting it changes existing CPU pixels.
    n = g.node('CompositorNodeCurveRGB', 'Curves')
    mp = n.mapping
    mp.extend = 'HORIZONTAL'
    mp.use_clip = True
    ht = _CURVE_INTERP[p['interpolation']]
    for ci, cpts in zip((3, 0, 1, 2), pts):            # Blender: curves[3] = C (master), 0..2 = R, G, B
        cv = mp.curves[ci]
        fx._set_curve_points(cv, cpts, ht)
    mp.update()
    core.put(g.tree, n.inputs['Factor'], mix)
    core.put(g.tree, n.inputs['Image'], _straight(g, img))
    return _premul(g, n.outputs[0])


# =================================================================================================== film_grain

_GRAIN_BLENDS = ('add', 'overlay', 'soft_light')
_GRAIN_ANGLE = 0.61       # rad: the grain grid is turned by this angle (see _film_grain_fx)
_PERLIN_STDEV = 0.1109     # stdev of the 4D Noise Texture Factor (detail 0, normalised, integer W, turned grid);
                           # measured in Blender 5.3 (tests/lookfx/run.py checks the resulting grain stdev)


@fx.register('film_grain', 'comp',
             [Param('intensity', 1.0, '', (0.0, None), 'grain strength; stdev added = intensity * GRAIN_STDEV (0.04) at size 1, softness 0'),
              Param('size', 1.0, 'px', (0.05, None), 'grain size: the Perlin cell, px'),
              Param('softness', 0.0, 'px', (0.0, None), 'Gaussian sigma (px) on the grain: softer and weaker grain (raise intensity to compensate)'),
              Param('saturation', 0.0, '', (0.0, 1.0), '0 = monochrome grain, 1 = independent R, G, B grain'),
              Param('shadows', 1.0, '', (0.0, None), 'grain weight at luma 0'),
              Param('midtones', 1.0, '', (0.0, None), 'grain weight at luma 0.5'),
              Param('highlights', 1.0, '', (0.0, None), 'grain weight at luma 1'),
              Param('seed', 0, '', (0, 100000), 'pattern seed (W offset 1000 per seed)', keyable=False, type='int'),
              Param('animated', 1, '', (0, 1), '1 = a new pattern every frame (W = scene frame), 0 = one held pattern',
                    keyable=False, type='int'),
              Param('blend', 'add', '', (None, None), "how the grain goes onto the picture: 'add' (default, c + d, lifts pure black), "
                    "'overlay' (c + 2 d min(c, 1 - c): none at pure black / white, full strength at mid grey) or 'soft_light' "
                    "(c + 2 d c (1 - c): half the strength of overlay at mid grey, none at the ends); d = the grain term of 'add'",
                    keyable=False, type='data', normalize=_choice('blend', _GRAIN_BLENDS))],
             'Resolve Film Grain / AE Add Grain / Fusion Film Grain. n = Noise Texture (4D, detail 0) at ((px + 0.5) / size), '
             'W = frame (CompositorNodeSceneTime) + 1000 seed; grain = (n - 0.5) / 0.1109 (unit stdev), then a Gaussian of sigma softness; '
             'straight colour c = clamp(c + intensity * 0.04 * w(L) * grain), w(L) = shadows (1 - L)^2 + midtones 2 L (1 - L) + '
             'highlights L^2 (L = Rec.709 luma). Alpha unchanged. blend overlay / soft_light replace the plain add by c + 2 d min(c, 1 - c) / '
             'c + 2 d c (1 - c) (the overlay / soft-light of a grey 0.5 + d grain).')
def _film_grain_fx(g, img, p, ctx):
    m = fx._M(g)
    k = m('MULTIPLY', p['intensity'], GRAIN_STDEV / _PERLIN_STDEV)
    if _is_num(k) and k == 0:
        return img
    pixels = fx._pixel_coords(g, img)
    inv = m('DIVIDE', 1.0, m('MAXIMUM', p['size'], 0.05))
    ca, sa = m('MULTIPLY', inv, math.cos(_GRAIN_ANGLE)), m('MULTIPLY', inv, math.sin(_GRAIN_ANGLE))
    xyz = g.node('ShaderNodeSeparateXYZ')
    g.tree.links.new(pixels, xyz.inputs[0])
    x, y = g.op('ADD', xyz.outputs[0], 0.5), g.op('ADD', xyz.outputs[1], 0.5)      # pixel centres
    # grain cells on a grid turned by _GRAIN_ANGLE: the samples fall everywhere inside the noise cells (not on one spot of
    # each cell, which would make the stdev depend on the size), so the statistics are the same for every size
    u = g.op('ADD', g.op('ADD', g.op('MULTIPLY', x, ca), g.op('MULTIPLY', y, sa)), 0.37)
    v = g.op('ADD', g.op('SUBTRACT', g.op('MULTIPLY', y, ca), g.op('MULTIPLY', x, sa)), 0.71)
    wsock = fx._noise_w(g, p)

    def noise(dx, dy, label):
        """Grain noise centred on 0. Integer W only: all channels and frames have the same statistics."""
        nz = fx._fbm_node(g, label)
        nz.inputs['Detail'].default_value = 0.0
        nz.inputs['Distortion'].default_value = 0.0
        core.put(g.tree, nz.inputs['Vector'], g._xyz(g.op('ADD', u, dx), g.op('ADD', v, dy)) if dx else g._xyz(u, v))
        core.put(g.tree, nz.inputs['W'], wsock)
        return g.op('SUBTRACT', nz.outputs['Factor'], 0.5)
    mono = noise(0.0, 0.0, 'Grain noise')
    sat = p['saturation']
    if _is_num(sat) and sat == 0:
        gch = (mono, mono, mono)
    else:                                                # R = the mono noise; G, B = the same noise far away (independent)
        gch = (mono,) + tuple(g.op('ADD', mono, g.op('MULTIPLY', g.op('SUBTRACT', noise(dx, dy, lbl), mono), sat))
                              for dx, dy, lbl in ((517.0, 211.0, 'Grain noise G'), (-389.0, 743.0, 'Grain noise B')))
    soft = p['softness']
    if not (_is_num(soft) and soft == 0):                # a plain blur: softer and weaker grain (docs/reference/effects_2d/lookfx.md has the ratios)
        gimg = g.join_color(*gch, 1.0)
        gimg = blur.gaussian(g.tree, gimg, soft) if _is_num(soft) else blur.gaussian_calibrated(g.tree, gimg, soft)
        gch = g.split_color(gimg)[:3]
    st = _straight(g, img)
    r, gg, b, a = g.split_color(st)
    sh, mid, hi = p['shadows'], p['midtones'], p['highlights']
    if all(_is_num(v) and v == 1 for v in (sh, mid, hi)):
        amp = k
    else:
        L = g.clamp01(fx._luma(m, r, gg, b))
        iL = g.op('SUBTRACT', 1.0, L)
        w = m('ADD', m('MULTIPLY', m('MULTIPLY', iL, iL), sh),
              m('ADD', m('MULTIPLY', m('MULTIPLY', m('MULTIPLY', L, iL), 2.0), mid), m('MULTIPLY', m('MULTIPLY', L, L), hi)))
        amp = m('MULTIPLY', w, k)
    mode = p.get('blend', 'add')  # tracefx.homogenize calls this builder directly without 'blend'
    if mode == 'add':
        out = [m('MULTIPLY_ADD', gc, amp, c, clamp=True) for gc, c in zip(gch, (r, gg, b))]
    else:
        out = []
        for gc, c in zip(gch, (r, gg, b)):
            d = m('MULTIPLY', gc, amp)
            ic = g.op('SUBTRACT', 1.0, c)
            wgt = g.op('MINIMUM', c, ic) if mode == 'overlay' else g.op('MULTIPLY', c, ic)
            out.append(m('ADD', c, m('MULTIPLY', d, m('MULTIPLY', wgt, 2.0)), clamp=True))
    return _premul(g, g.join_color(*out, a))


# =================================================================================================== fractal noise layer

FRACTAL_GROUP = 'blender2dkits.fractal_noise'
_FRACTAL_VERSION = 2
_FN_ORIGIN = (0.3183, 0.1592, 0.4142, 0.2718)   # noise-space point the offset point maps to (x, y, z, W)
FRACTAL_TURB_GAIN = 4.5
"""Turbulent type: v = clamp(|n - 0.5| * 2 * FRACTAL_TURB_GAIN) (creases where the fBM crosses its middle). Gain chosen so the
mean is about 0.4 at the defaults (look match; AE sums |noise| per octave, Blender's Noise node has no per-octave abs)."""
FRACTAL_GAIN = 2.75
"""Basic type: v = 0.5 + (n - 0.5) * FRACTAL_GAIN. Blender's normalised fBM is narrow (stdev ~0.055 at the defaults); the
gain widens it to stdev ~0.17, the contrast AE shows at Contrast 100 (look guess, measured on the Blender side only)."""

_FN_INPUTS = (  # name, default, doc
    ('X', 0.0, 'pixel x, frame px'), ('Y', 0.0, 'pixel y, frame px (down)'),
    ('Contrast', 100.0, 'AE Contrast (100 = unchanged)'), ('Brightness', 0.0, 'AE Brightness (-100..100: offset / 100)'),
    ('Scale', 100.0, 'base cell size, px'), ('Complexity', 6.0, 'AE Complexity = octaves (Detail = Complexity - 1)'),
    ('Sub Influence', 70.0, 'AE Sub Influence %: Roughness = / 100'), ('Sub Scaling', 56.0, 'AE Sub Scaling %: Lacunarity = 100 / it'),
    ('Evolution', 0.0, 'AE Evolution, degrees (360 = one W unit of the 4D noise)'),
    ('Offset X', 0.0, 'AE Offset Turbulence x, frame px'), ('Offset Y', 0.0, 'AE Offset Turbulence y, frame px'),
    ('Rotation', 0.0, 'AE Rotation, degrees clockwise'), ('Invert', 0.0, '1 = invert'),
    ('Turbulent', 0.0, '0 = Basic, 1 = Turbulent'), ('Seed', 0.0, 'random seed (W offset 10 per seed)'))
_KEY_NAMES = {'contrast': 'Contrast', 'brightness': 'Brightness', 'scale': 'Scale', 'complexity': 'Complexity',
              'sub_influence': 'Sub Influence', 'sub_scaling': 'Sub Scaling', 'evolution': 'Evolution', 'rotation': 'Rotation',
              'invert': 'Invert', 'seed': 'Seed'}


def ensure_fractal_group():
    """The shader node group `blender2dkits.fractal_noise` (built once per .blend): inputs `_FN_INPUTS`, output Value 0..1."""
    ng, build = fx._shader_group(FRACTAL_GROUP, _FRACTAL_VERSION)
    if not build:
        return ng
    for nm, dv, doc in _FN_INPUTS:
        fx._input_socket(ng, nm, 'NodeSocketFloat', dv, doc)
    ng.interface.new_socket('Value', in_out='OUTPUT', socket_type='NodeSocketFloat')
    g = core.Graph(ng)
    gi = g.node('NodeGroupInput')
    go = g.node('NodeGroupOutput')
    I = {nm: gi.outputs[nm] for nm, _, _ in _FN_INPUTS}
    dx = g.op('SUBTRACT', I['X'], I['Offset X'])
    dy = g.op('SUBTRACT', I['Y'], I['Offset Y'])
    rad = g.op('RADIANS', I['Rotation'])
    c, s = g.op('COSINE', rad), g.op('SINE', rad)
    u = g.op('ADD', g.op('MULTIPLY', dx, c), g.op('MULTIPLY', dy, s))
    v = g.op('SUBTRACT', g.op('MULTIPLY', dy, c), g.op('MULTIPLY', dx, s))
    sc = g.op('MAXIMUM', I['Scale'], 1e-3)
    # + a fixed point off the noise lattice: at the lattice origin every octave of Blender's fBM is 0, which would draw a
    # straight crease through the offset point (seen on the turbulent type)
    vec = g._xyz(g.op('ADD', g.op('DIVIDE', u, sc), _FN_ORIGIN[0]),
                 g.op('ADD', g.op('DIVIDE', g.op('MULTIPLY', v, -1.0), sc), _FN_ORIGIN[1]))
    vec.node.inputs[2].default_value = _FN_ORIGIN[2]
    nz = fx._fbm_node(g, 'Fractal noise')
    g.tree.links.new(vec, nz.inputs['Vector'])
    core.put(ng, nz.inputs['W'], g.op('ADD', g.op('DIVIDE', I['Evolution'], 360.0),
                                     g.op('ADD', g.op('MULTIPLY', I['Seed'], 10.0), _FN_ORIGIN[3])))
    core.put(ng, nz.inputs['Detail'], g.op('SUBTRACT', I['Complexity'], 1.0))
    core.put(ng, nz.inputs['Roughness'], g.op('DIVIDE', I['Sub Influence'], 100.0))
    core.put(ng, nz.inputs['Lacunarity'], g.op('DIVIDE', 100.0, g.op('MAXIMUM', I['Sub Scaling'], 1.0)))
    d = g.op('SUBTRACT', nz.outputs['Factor'], 0.5)
    basic = g.op('ADD', g.op('MULTIPLY', d, FRACTAL_GAIN), 0.5)
    turb = g.clamp01(g.op('MULTIPLY', g.op('ABSOLUTE', d), 2.0 * FRACTAL_TURB_GAIN))
    val = g.op('ADD', basic, g.op('MULTIPLY', I['Turbulent'], g.op('SUBTRACT', turb, basic)))
    val = g.op('ADD', val, g.op('MULTIPLY', I['Invert'], g.op('SUBTRACT', 1.0, g.op('MULTIPLY', val, 2.0))))
    out = g.op('ADD', g.op('MULTIPLY', g.op('SUBTRACT', val, 0.5), g.op('DIVIDE', I['Contrast'], 100.0)),
               g.op('ADD', 0.5, g.op('DIVIDE', I['Brightness'], 100.0)))
    n = g.node('ShaderNodeMath', 'Clip')
    n.operation, n.use_clamp = 'ADD', True
    g.tree.links.new(out, n.inputs[0])
    n.inputs[1].default_value = 0.0
    g.tree.links.new(n.outputs[0], go.inputs['Value'])
    g.arrange()
    return ng


def _fractal_node(layer):
    return fx._group_node(layer, 'Fractal Noise', 'fractal_noise_layer')


def fractal_noise_layer(name, rect, fractal_type='basic', contrast=100.0, brightness=0.0, scale=100.0, complexity=6.0,
                        sub_influence=70.0, sub_scaling=56.0, evolution=0.0, offset=None, rotation=0.0, invert=False, seed=0,
                        colors=None, z=1, opacity=1.0, blend='normal', effects=None, collection=None, blur=None, soft=None,
                        pixelate=None):
    """AE Fractal Noise (Fusion Fast Noise) as a layer: a plane `rect=(x, y, w, h)` px whose material evaluates the node group
    `blender2dkits.fractal_noise` (4D Noise Texture, fBM, normalised) at every pixel.

    fractal_type 'basic' | 'turbulent'; contrast (AE %, 100), brightness (AE, -100..100 = offset / 100); scale = base cell px
    (AE Scale % * FRACTAL_PX_PER_SCALE); complexity = octaves (1..16; Detail = complexity - 1); sub_influence % (Roughness);
    sub_scaling % (Lacunarity = 100 / it); evolution degrees (4D W = evolution / 360: key it linearly for smooth motion);
    offset = (x, y) frame px of the noise origin (AE Offset Turbulence; default the rect centre); rotation degrees clockwise;
    invert; seed (W offset); colors = (dark, light) maps 0 -> dark, 1 -> light (default black -> white).
    Value = clip((v - 0.5) * contrast / 100 + 0.5 + brightness / 100), v = basic / turbulent (inverted first when invert).
    Keyable: `key_fractal_noise(L, evolution=..., frame=...)`. readback reports kind 'fractal_noise' and the call parameters."""
    ft = str(fractal_type).lower()
    if ft not in ('basic', 'turbulent'):
        raise ValueError("fractal_type must be 'basic' or 'turbulent'")
    x, y, w, h = rect
    ox, oy = (x + w / 2, y + h / 2) if offset is None else (float(offset[0]), float(offset[1]))
    vals = {'Contrast': contrast, 'Brightness': brightness, 'Scale': scale, 'Complexity': complexity,
            'Sub Influence': sub_influence, 'Sub Scaling': sub_scaling, 'Evolution': evolution, 'Offset X': ox, 'Offset Y': oy,
            'Rotation': rotation, 'Invert': 1.0 if invert else 0.0, 'Turbulent': 1.0 if ft == 'turbulent' else 0.0, 'Seed': seed}
    for k, v in vals.items():
        if not math.isfinite(float(v)):
            raise ValueError(f'fractal_noise_layer: {k} must be finite')
    if not 1 <= float(complexity) <= 16:
        raise ValueError('complexity must be within 1..16')
    if float(scale) <= 0:
        raise ValueError('scale must be > 0 px')
    dark, light = ((0, 0, 0), (1, 1, 1)) if colors is None else colors
    dark, light = fx.parse_color(dark), fx.parse_color(light)

    def build(g, px):
        n = g.node('ShaderNodeGroup', 'Fractal Noise')
        n.node_tree = ensure_fractal_group()
        n.name = 'Fractal Noise'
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

    src = {'builder': 'lookfx.fractal_noise_layer', 'fractal_type': ft, 'contrast': float(contrast),
           'brightness': float(brightness), 'scale': float(scale), 'complexity': float(complexity),
           'sub_influence': float(sub_influence), 'sub_scaling': float(sub_scaling), 'evolution': float(evolution),
           'offset': [ox, oy], 'rotation': float(rotation), 'invert': bool(invert), 'seed': float(seed),
           'colors': None if colors is None else [list(dark), list(light)]}
    return core.shader_layer(name, rect, build, z=z, opacity=opacity, blend=blend, effects=effects, collection=collection,
                             blur=blur, soft=soft, pixelate=pixelate, kind='fractal_noise', source=src)


def key_fractal_noise(layer, frame=None, contrast=None, brightness=None, scale=None, complexity=None, sub_influence=None,
                      sub_scaling=None, evolution=None, offset=None, rotation=None, invert=None, seed=None, opacity=None,
                      interpolation=None, curve=None):
    """Keyframe a fractal_noise_layer at `frame`; only the given values are keyed (hard cut by default, like every kit key).
    Values by keyword, `frame=` by keyword (CONTRACT.md). `curve` = CSS easing of the segment starting here ('linear' for a
    steady evolution), or `interpolation` (not both). offset = (x, y) frame px."""
    core._need_frame('key_fractal_noise', frame)
    core._resolve_interp('key_fractal_noise', interpolation, curve)
    node = _fractal_node(layer)
    given = dict(contrast=contrast, brightness=brightness, scale=scale, complexity=complexity, sub_influence=sub_influence,
                 sub_scaling=sub_scaling, evolution=evolution, rotation=rotation, invert=invert, seed=seed)
    socks = {_KEY_NAMES[k]: v for k, v in given.items() if v is not None}
    if offset is not None:
        socks['Offset X'], socks['Offset Y'] = offset
    return fx._key_group_inputs(layer, node, socks, frame, interpolation, curve, opacity)
