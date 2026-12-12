# SPDX-License-Identifier: GPL-3.0-or-later
"""blender2dkits.stylefx - ready-made stylize, matte, layer-style and depth-of-field effects (comp stage) on native nodes.

    from blender2dkits import core, fx, stylefx           # importing stylefx registers the effects
    L = core.image_layer("logo", path, rect, effects=[fx.simple_choker(2), fx.bevel_alpha(3, -60),
                                                      fx.inner_shadow(5, 120, 8)])
    fx.add(L, fx.twirl(angle=0, radius=300))
    fx.of(L)[3].key("angle", 0, 1, curve="ease-in-out"); fx.of(L)[3].key("angle", 180, 30)

| id              | replaces                                                     | native nodes                                        |
|-----------------|--------------------------------------------------------------|-----------------------------------------------------|
| `find_edges`    | AE Find Edges, Resolve Edge Detect                           | Premul Key -> Filter (Sobel / Prewitt / Kirsch / Laplace) -> Math |
| `roughen_edges` | AE Roughen Edges (Cut)                                       | Dilate/Erode (Distance) -> Noise Texture 4D -> Displace -> Blur |
| `simple_choker` | AE Simple Choker, Matte Choker (choke part)                  | Dilate/Erode (Distance), two sizes mixed for sub-px  |
| `bevel_alpha`   | AE Bevel Alpha                                               | Blur (calibrated) -> two Translates -> Math          |
| `inner_shadow`  | AE / Photoshop Inner Shadow layer style                      | Translate -> Dilate/Erode -> Blur -> Math            |
| `twirl`         | AE Twirl                                                     | Image Coordinates + Math -> Map UV                   |
| `offset`        | AE Offset (wrap-around)                                      | Translate (Extension Repeat) -> Math                 |
| `lens_blur`     | AE Camera Lens Blur, Resolve Lens Blur                       | Bokeh Image -> Bokeh Blur (Size from the blur map)   |
| `tilt_shift`    | Resolve Tilt-Shift Blur                                      | Image Coordinates + Math -> Bokeh Blur variable Size |
| `scanlines`     | Periodic CRT scanlines (`blender2dkits.scanlines` group)     | Image Coordinates + Math -> RGB modulation           |
| `edge_hollow`   | Edge outline with dark interior hollowing (`edge_hollow` grp)| Sobel Filter -> Blur -> Interior lift -> Chroma shift |
| `ionization`    | Glass relief prism, scale-gated hollow & scan smear (`ionization`)| Displace -> Narrow/Wide scale mask -> Relief + Prism |
| `photomosh`     | 4-layer optical glass refraction, wide prism, smear & ghost (`photomosh`)| Liquid/Scan warp -> Refract glass + 3-tap prism + ghost |
| `motion_tile`   | AE Motion Tile                                               | Image Coordinates + Math (Fract / Ping-Pong) -> Map UV |
| `kaleida`       | AE CC Kaleida (look-alike symmetry modes)                    | Image Coordinates + Math (Round / Ping-Pong / Arctan2) -> Map UV |
| `emboss`        | AE Emboss                                                    | Translate x2 (height sampled toward / away from the light) -> Math |

Conventions (as distortfx): positions in frame px, origin top left, y DOWN; angles in degrees; AE percentages stay 0..100.
Every number is keyable except the mode switches (`invert`, `kernel`, `blend_mode`, `blades`, `map_invert`, `mirror_edges`,
`horizontal_phase_shift`, `mirroring`, `edge`), the `box` of motion_tile, colours and the blur map. A static value that
switches an effect off (border 0, choke 0, radius 0 ...) builds no nodes. Formulas, guessed constants and measured node
facts: ``docs/reference/effects_2d/stylefx.md``.

Comp-stage canvas: a comp effect gets the layer's pass at the size of the FRAME (the layer drawn where it sits, transparent
elsewhere), so it can draw anywhere inside the frame, also outside the layer's rect (motion_tile output > 100 %), but never
outside the frame, and it only sees the part of the layer that is inside the frame. For a canvas larger than the frame,
put the layer and the effect in `comp.precomp(..., size=(big w, h), mode='render')` and move that layer.

Measured node facts (Blender 5.3.0, probes for this module):
- Filter Sobel / Prewitt / Kirsch output the unnormalised kernel response per channel: a ramp of slope s (code value / px) gives
  8 s (Sobel), 6 s (Prewitt), about 22 s (Kirsch); a hard step of 1 saturates (> 1). Laplace gives about 0.53 on a step.
- Dilate/Erode 'Distance' is grey-scale morphology (min / max over a disc) on soft values: a soft ramp moves by Size px
  unchanged in shape. Size > 0 dilates, < 0 erodes; whole px (an int socket; a float link is truncated).
- Bokeh Blur: Size = kernel radius in px (Size 10 spreads a dot over 21-22 px). A linked, per-pixel Size gives a true
  variable-size blur. The Mask input is not a size factor (any value > 0 blurs fully, 0 keeps the pixel).
- Translate with Extension 'Repeat' wraps the content around the frame (tested after resampling onto the frame).
"""
from __future__ import annotations

import math

from . import blur, core, fx
from .distortfx import (TURB_GAIN, _DECORR, _Ar, _comp_group, _enum, _frame_size, _map_uv, _noise, _num, _pair,
                        _screen_xy, _static_zero)
from .fx import Param, register

IDS = ('find_edges', 'roughen_edges', 'simple_choker', 'bevel_alpha', 'inner_shadow', 'twirl', 'offset', 'lens_blur',
       'tilt_shift', 'scanlines', 'edge_hollow', 'ionization', 'photomosh', 'motion_tile', 'kaleida', 'emboss')

ROUGH_PX_PER_SCALE = 0.4
"""roughen_edges: noise cell = scale * ROUGH_PX_PER_SCALE px (AE Scale 100 % -> 40 px features). A GUESS for AE."""
ROUGH_SOFT_PX = 0.6
"""roughen_edges: the roughened alpha is blurred with sigma = ROUGH_SOFT_PX / sharpness px (AE Edge Sharpness 1 -> 0.6 px,
10 -> crisp, 0.2 -> 3 px soft). A GUESS for AE's scale."""
BEVEL_SIGMA_PER_PX = 1.0
"""bevel_alpha: Gaussian sigma of the blurred alpha = edge thickness * BEVEL_SIGMA_PER_PX. A GUESS for AE."""
INNER_SIGMA_PER_SIZE = 0.5
"""inner_shadow: Gaussian sigma = size * (1 - choke / 100) * INNER_SIGMA_PER_SIZE (Photoshop Size ~ a CSS blur radius = 2 sigma).
A GUESS (Photoshop's blur is not a published Gaussian)."""
_PHI1 = 0.6826894921370859        # erf(1 / sqrt 2): b(p - sigma l) - b(p + sigma l) at a straight edge, Gaussian-blurred step
EMBOSS_GAIN = 0.5
"""emboss: grey = 0.5 + EMBOSS_GAIN * contrast / 100 * (h(p - relief l) - h(p + relief l)), so a full black-to-white step
reaches pure white / black at AE's default Contrast 100. A GUESS for AE's scale."""
KALEIDA_WHEEL_SEGMENTS = 12
"""kaleida 'wheel': number of mirrored wedges around the centre (a mirror every 360 / 12 = 30 degrees). Our choice."""

_KERNELS = {'sobel': 0, 'prewitt': 1, 'kirsch': 2, 'laplace': 3}
_KERNEL_MENU = ('Sobel', 'Prewitt', 'Kirsch', 'Laplace')
SCALE_REF_PX = 1920.0
"""`scale='auto'`: the px constants of the effects below (stroke widths, wave periods, blur sigmas, shifts) were tuned on a frame
about 1920 px wide, so ``auto`` = max(width, height) / SCALE_REF_PX (1.0 at 1920, 2.0 at 3840). Every px value of an effect is
multiplied by its `scale`; the default 1.0 changes nothing."""


def resolve_scale(scale='auto', width=None, height=None):
    """'auto' / None -> max(width, height) / SCALE_REF_PX (the current scene size when not given); a number -> that number."""
    if scale is None or (isinstance(scale, str) and scale.strip().lower() == 'auto'):
        if width is None or height is None:
            width, height = _frame_size()
        return max(float(width), float(height), 1.0) / SCALE_REF_PX
    v = float(scale)
    if not math.isfinite(v) or v <= 0.0:
        raise ValueError(f"scale must be 'auto' or a positive number (got {scale!r})")
    return v


def _scale_p(scale):
    """Factory helper: a number stays, 'auto' / None is resolved against the current scene (a keyed value is not possible here)."""
    return resolve_scale(scale) if (scale is None or isinstance(scale, str)) else scale


def _col(v, default=None):
    """Colour argument -> (r, g, b, a) floats (None -> `default`)."""
    return fx.parse_color(default if v is None else v)


_BLEND = {'normal': 0, 'multiply': 1, 'screen': 2}
_WAVEFORMS = {'sine': 0, 'square': 1, 'triangle': 2}


# ---------------------------------------------------------------- small helpers

def _bool01(v):
    return int(bool(v)) if isinstance(v, bool) else v


def _straight(g, img):
    return g.split_color(fx._straight(g, img))


def _premul(g, r, gg, b, a):
    return g.join_color(g.op('MULTIPLY', r, a), g.op('MULTIPLY', gg, a), g.op('MULTIPLY', b, a), a)


def _gray(g, ch):
    """A float channel as an opaque grey colour socket (for the image-only nodes: Translate, Blur, Displace, Filter)."""
    return g.join_color(ch, ch, ch, 1.0)


def _gauss(g, sock, sigma):
    """Calibrated Gaussian; sigma a number or a float socket (keyed)."""
    if _num(sigma):
        return blur.gaussian(g.tree, sock, sigma) if sigma > 0 else sock
    return blur.gaussian_calibrated(g.tree, sock, sigma)


def _shift(g, ch, zero, dx, dy, extend='Clip', label='Shift'):
    """Float channel `ch` moved by (dx, dy) screen px (y down; numbers or sockets), bilinear, resampled onto the frame grid
    (ADD to `zero`, a 0 float on the frame's own domain: see fx._realize). `extend`: 'Clip' (0 moves in) or 'Extend'."""
    ar = _Ar(g)
    n = g.node('CompositorNodeTranslate', label)
    core.put(g.tree, n.inputs[0], _gray(g, ch))
    core.put(g.tree, n.inputs['X'], dx)
    core.put(g.tree, n.inputs['Y'], ar.mul(dy, -1.0))      # Translate +Y is up
    n.inputs['Interpolation'].default_value = 'Bilinear'
    n.inputs['Extension X'].default_value = extend
    n.inputs['Extension Y'].default_value = extend
    return g.op('ADD', zero, g.split_color(n.outputs[0])[0])


def _morph(g, ch, size, label):
    """Grey-scale dilate (size > 0) / erode (size < 0) over a disc of |size| whole px: Dilate/Erode node, 'Distance'."""
    if _num(size) and int(size) == 0:
        return ch
    n = g.node('CompositorNodeDilateErode', label)
    n.inputs['Type'].default_value = 'Distance'
    core.put(g.tree, n.inputs['Mask'], ch)
    core.put(g.tree, n.inputs['Size'], int(size) if _num(size) else size)
    return n.outputs[0]


def _round(g, v):
    return float(math.floor(v + 0.5)) if _num(v) else g.op('ROUND', v)


def _lerp(g, a, b, f):
    if _num(f) and f == 0:
        return a
    if _num(f) and f == 1:
        return b
    return g.op('ADD', a, g.op('MULTIPLY', g.op('SUBTRACT', b, a), f))


# ---------------------------------------------------------------- find_edges

def _find_edges_factory(invert=False, blend=0.0, kernel='sobel', line_color=None, paper_color=None, **kw):
    custom = line_color is not None or paper_color is not None
    inv = bool(invert)
    lc = _col(line_color, (1.0, 1.0, 1.0, 1.0) if inv else (0.0, 0.0, 0.0, 1.0))
    pc = _col(paper_color, (0.0, 0.0, 0.0, 1.0) if inv else (1.0, 1.0, 1.0, 1.0))
    return dict(dict(invert=_bool01(invert), blend=blend, kernel=_enum(_KERNELS, 'kernel')(kernel), custom_colors=int(custom),
                     line_color=lc, paper_color=pc), **kw)


@register('find_edges', 'comp',
          [Param('invert', 0, '', (0, 1), 'AE Invert: 0 = dark edges on white (AE default), 1 = bright edges on black',
                 keyable=False, type='int'),
           Param('blend', 0.0, '%', (0.0, 100.0), 'AE Blend With Original, 0..100 %'),
           Param('kernel', 0, '', (0, 3), "edge operator: 0 'sobel', 1 'prewitt', 2 'kirsch', 3 'laplace' (Filter node Type)",
                 keyable=False, type='int'),
           Param('custom_colors', 0, '', (0, 1), '1 when line_color / paper_color were given (set by fx.find_edges)',
                 keyable=False, type='int'),
           Param('line_color', (0.0, 0.0, 0.0, 1.0), '', (None, None), 'colour of the edge lines (static). Giving it (or '
                 'paper_color) switches to ONE edge strength e = max over R, G, B: out = lerp(paper, line, e); the alpha of the '
                 'colours scales the layer alpha (paper alpha 0 = lines only, on transparent)', keyable=False, type='color'),
           Param('paper_color', (1.0, 1.0, 1.0, 1.0), '', (None, None), 'colour between the lines (static), see line_color',
                 keyable=False, type='color')],
          'AE Find Edges: the native Filter node (Sobel by default) on the straight colour, per channel, e = raw kernel response; '
          'out = 1 - e (invert 0, AE default: dark coloured lines on white) or e (invert 1), clamped 0..1, then '
          'lerp(out, original, blend / 100); alpha unchanged. Resolve Edge Detect = invert 1 with kernel sobel / prewitt / kirsch. '
          'With line_color and / or paper_color (fx.find_edges(line_color="#1d3557", paper_color="#f1faee")): e = max(e_r, e_g, '
          'e_b), out = lerp(paper, line, e), alpha = a * lerp(paper.a, line.a, e) (the defaults of a missing colour are the '
          "invert 0 / 1 pair: black on white / white on black).",
          factory=_find_edges_factory)
def _find_edges_fx(g, img, p, ctx):
    r, gg, b, a = _straight(g, img)
    n = g.node('CompositorNodeFilter', 'Find edges (Filter)')
    core.put(g.tree, n.inputs['Image'], g.join_color(r, gg, b, 1.0))
    n.inputs['Type'].default_value = _KERNEL_MENU[p['kernel']]
    n.inputs['Factor'].default_value = 1.0
    e = g.split_color(n.outputs[0])[:3]
    f = _Ar(g).mul(p['blend'], 0.01)
    if p['custom_colors']:
        es = g.clamp01(g.op('MAXIMUM', e[0], g.op('MAXIMUM', e[1], e[2])))
        lc, pc = p['line_color'], p['paper_color']
        out = [_lerp(g, g.op('ADD', pc[i], g.op('MULTIPLY', es, lc[i] - pc[i])), src, f) for i, src in enumerate((r, gg, b))]
        ka = g.op('ADD', pc[3], g.op('MULTIPLY', es, lc[3] - pc[3]))
        return _premul(g, *out, _lerp(g, g.op('MULTIPLY', a, ka), a, f))
    out = []
    for c, src in zip(e, (r, gg, b)):
        v = g.clamp01(c if p['invert'] else g.op('SUBTRACT', 1.0, c))
        out.append(_lerp(g, v, src, f))
    return _premul(g, *out, a)


# ---------------------------------------------------------------- roughen_edges

def _rough_factory(border=8.0, sharpness=1.0, scale=100.0, complexity=2.0, evolution=0.0, influence=1.0, offset=(0.0, 0.0), **kw):
    ox, oy = _pair(offset, 'offset')
    return dict(dict(border=border, sharpness=sharpness, scale=scale, complexity=complexity, evolution=evolution,
                     influence=influence, offset_x=ox, offset_y=oy), **kw)


@register('roughen_edges', 'comp',
          [Param('border', 8.0, 'px', (0.0, None), 'AE Border: how far the rough edge reaches into the layer, px; 0 = off'),
           Param('sharpness', 1.0, '', (0.01, 10.0), 'AE Edge Sharpness: the edge is blurred with sigma = ROUGH_SOFT_PX / sharpness'),
           Param('scale', 100.0, '%', (1.0, None), 'AE Scale %: noise cell = scale * ROUGH_PX_PER_SCALE px (100 % -> 40 px)'),
           Param('complexity', 2.0, '', (1.0, 16.0), 'AE Complexity: noise octaves (Noise Texture Detail = complexity - 1)'),
           Param('evolution', 0.0, 'deg', (None, None), 'AE Evolution: 4th noise coordinate W = evolution / 360 (key it to animate)'),
           Param('influence', 1.0, '', (0.0, 2.0), 'AE Fractal Influence: Noise Texture Roughness = 0.5 * influence (fine detail)'),
           Param('offset_x', 0.0, 'px', (None, None), 'AE Offset (Turbulence) x: shift of the noise field, px right'),
           Param('offset_y', 0.0, 'px', (None, None), 'shift of the noise field, px down')],
          'AE Roughen Edges (Edge Type Cut): the alpha is eroded by border / 2 (Dilate/Erode Distance), displaced by two '
          'decorrelated fBM noises (Noise Texture 4D, as turbulent_displace, amplitude border / 2: Displace node), blurred '
          '(sigma = ROUGH_SOFT_PX / sharpness) and capped by the original alpha; the colour is untouched. The edge ends up '
          'between 0 and border px inside the original edge, with fractal detail; the interior stays opaque. Edge colours '
          '(Rusty / Spiky types) and Stretch Width or Height are not supported.',
          factory=_rough_factory)
def _roughen_edges_fx(g, img, p, ctx):
    border = p['border']
    if _static_zero(border):
        return img
    ar = _Ar(g)
    r, gg, b, a = _straight(g, img)
    half = ar.mul(border, 0.5)
    er = _morph(g, a, ar.mul(_round(g, half), -1.0), 'Roughen: erode border / 2')
    X, Y = _screen_xy(g, img, ctx.height)
    inv = ar.div(1.0, ar('MAXIMUM', ar.mul(p['scale'], ROUGH_PX_PER_SCALE), 1e-3))
    qx, qy = ar.mul(ar.sub(X, p['offset_x']), inv), ar.mul(ar.sub(Y, p['offset_y']), inv)
    w = ar.mul(p['evolution'], 1.0 / 360.0)
    detail = ar.sub(p['complexity'], 1.0)
    rough = ar.mul(p['influence'], 0.5)

    def disp(n):                                           # clamp((n - .5) * TURB_GAIN, -1, 1) * border / 2
        core.put(g.tree, n.node.inputs['Roughness'], rough)
        t = g.clamp01(ar.add(ar.mul(ar.sub(n, 0.5), 0.5 * TURB_GAIN), 0.5))
        return ar.mul(ar.sub(ar.mul(t, 2.0), 1.0), half)
    dx = disp(_noise(g, qx, qy, w, detail, 'Roughen x'))
    dy = disp(_noise(g, ar.add(qx, _DECORR[0]), ar.add(qy, _DECORR[1]), w, detail, 'Roughen y'))
    n = g.node('CompositorNodeDisplace', 'Roughen: displace the eroded alpha')
    core.put(g.tree, n.inputs[0], _gray(g, er))
    core.put(g.tree, n.inputs['Displacement'], g._xyz(dx, ar.mul(dy, -1.0)))
    n.inputs['Interpolation'].default_value = 'Bilinear'
    for nm in ('Extension X', 'Extension Y'):
        n.inputs[nm].default_value = 'Clip'
    sig = ar.div(ROUGH_SOFT_PX, ar('MAXIMUM', p['sharpness'], 0.01))
    soft = g.split_color(_gauss(g, n.outputs[0], sig))[0]
    a2 = g.op('MINIMUM', soft, a)
    return _premul(g, r, gg, b, a2)


# ---------------------------------------------------------------- simple_choker

@register('simple_choker', 'comp',
          [Param('choke', 0.0, 'px', (None, None), 'AE Choke Matte, px: > 0 shrinks the matte, < 0 grows it; fractions are sub-px')],
          'AE Simple Choker: grey-scale erode (choke > 0) / dilate (choke < 0) of the alpha over a disc (Dilate/Erode node, '
          "'Distance', whole px); a fractional choke mixes the floor and floor + 1 results, so the soft edge moves smoothly "
          'and keeps its shape. Growing: the new edge pixels take the colour of the nearest opaque pixels (the premultiplied '
          'colour dilated the same way, divided by the dilated alpha). Matte Choker\'s Gray Level Softness is not modelled.')
def _simple_choker_fx(g, img, p, ctx):
    c = p['choke']
    if _static_zero(c):
        return img
    ar = _Ar(g)
    r, gg, b, a = _straight(g, img)
    if _num(c):
        f = math.floor(c)
        fr = c - f
        a0 = _morph(g, a, -f, 'Choke (floor)')
        a2 = a0 if fr == 0 else _lerp(g, a0, _morph(g, a, -(f + 1), 'Choke (floor + 1)'), fr)
        grow = math.ceil(max(-c, 0.0))
    else:
        f = g.op('FLOOR', c)
        fr = g.op('SUBTRACT', c, f)
        a2 = _lerp(g, _morph(g, a, ar.mul(f, -1.0), 'Choke (floor)'),
                   _morph(g, a, g.op('SUBTRACT', -1.0, f), 'Choke (floor + 1)'), fr)
        grow = g.op('CEIL', g.op('MAXIMUM', ar.mul(c, -1.0), 0.0))
    col = (r, gg, b)
    if not (_num(grow) and grow == 0):                    # colour for the grown rim: dilated premultiplied / dilated alpha
        pr, pg, pb, pa = g.split_color(img)
        da = g.op('MAXIMUM', _morph(g, pa, grow, 'Grow: alpha'), 1e-6)
        col = tuple(_lerp(g, g.op('DIVIDE', _morph(g, ch, grow, f'Grow: {nm}'), da), s, a)
                    for ch, s, nm in zip((pr, pg, pb), col, 'RGB'))
    return _premul(g, *col, a2)


# ---------------------------------------------------------------- bevel_alpha

@register('bevel_alpha', 'comp',
          [Param('thickness', 2.0, 'px', (0.0, None), 'AE Edge Thickness, px: Gaussian sigma of the alpha = thickness * BEVEL_SIGMA_PER_PX'),
           Param('angle', -60.0, 'deg', (None, None), 'AE Light Angle: where the light comes from, degrees clockwise from up (-60 = upper left)'),
           Param('color', (1.0, 1.0, 1.0, 1.0), '', (None, None), 'AE Light Color (highlights), static', keyable=False, type='color'),
           Param('intensity', 0.4, '', (0.0, 1.0), 'AE Light Intensity 0..1; 0 = off'),
           Param('shadow_color', (0.0, 0.0, 0.0, 1.0), '', (None, None), 'colour of the shaded side (static); black (default) = '
                 'darken c * (1 - k), any other colour = lerp toward it by k', keyable=False, type='color')],
          'AE Bevel Alpha: b = Gaussian(alpha, sigma = thickness); l = (sin angle, -cos angle) points to the light (y down); '
          's = (b(p - sigma l) - b(p + sigma l)) / 0.6827 (1 on a straight edge facing the light, -1 facing away). '
          'Highlight h = clamp(s * intensity) lerps the colour toward the light colour, shadow k = clamp(-s * intensity) '
          'darkens it (c * (1 - k)), or with shadow_color lerps toward that colour by k; alpha unchanged, nothing outside the alpha. '
          'Two Translate nodes sample b.')
def _bevel_alpha_fx(g, img, p, ctx):
    t, inten = p['thickness'], p['intensity']
    if _static_zero(t) or _static_zero(inten):
        return img
    ar = _Ar(g)
    r, gg, b, a = g.split_color(img)
    zero = g.op('MULTIPLY', a, 0.0)
    sig = ar.mul(t, BEVEL_SIGMA_PER_PX)
    bl = g.split_color(_gauss(g, _gray(g, a), sig))[0]
    rad = ar.mul(p['angle'], math.pi / 180.0)
    ox, oy = ar.mul(sig, ar('SINE', rad)), ar.mul(sig, ar.mul(ar('COSINE', rad), -1.0))
    inner = _shift(g, bl, zero, ox, oy, 'Extend', 'Bevel: b(p - sigma l)')          # content moved toward the light
    outer = _shift(g, bl, zero, ar.mul(ox, -1.0), ar.mul(oy, -1.0), 'Extend', 'Bevel: b(p + sigma l)')
    s = g.op('MULTIPLY', g.op('SUBTRACT', inner, outer), 1.0 / _PHI1)
    hl = g.clamp01(ar.mul(s, inten))
    sh = g.clamp01(ar.mul(s, ar.mul(inten, -1.0)))
    cr, cg, cb, _ = p['color']
    sr, sg, sb, _ = p['shadow_color']
    out = []
    for ch, lc, sc in zip((r, gg, b), (cr, cg, cb), (sr, sg, sb)):
        d = g.op('MULTIPLY', ch, g.op('SUBTRACT', 1.0, sh))
        if sc:                                            # a coloured shade: + a * shadow_color * k
            d = g.op('ADD', d, g.op('MULTIPLY', g.op('MULTIPLY', a, sh), sc))
        out.append(g.op('ADD', d, g.op('MULTIPLY', g.op('SUBTRACT', g.op('MULTIPLY', a, lc), d), hl)))
    return g.join_color(*out, a)


# ---------------------------------------------------------------- inner_shadow

def _inner_factory(distance=5.0, angle=120.0, size=5.0, choke=0.0, color=(0.0, 0.0, 0.0, 1.0), opacity=75.0,
                   blend_mode='multiply', **kw):
    return dict(dict(distance=distance, angle=angle, size=size, choke=choke, color=color, opacity=opacity,
                     blend_mode=_enum(_BLEND, 'blend_mode')(blend_mode)), **kw)


@register('inner_shadow', 'comp',
          [Param('distance', 5.0, 'px', (None, None), 'Distance: shadow offset, px, away from the light'),
           Param('angle', 120.0, 'deg', (None, None), 'Angle of the light, degrees counter-clockwise from +x (Photoshop / AE; 120 = upper left)'),
           Param('size', 5.0, 'px', (0.0, None), 'Size: softness; Gaussian sigma = size * (1 - choke / 100) * INNER_SIGMA_PER_SIZE'),
           Param('choke', 0.0, '%', (0.0, 100.0), 'Choke %: share of Size that is a solid spread instead of blur'),
           Param('color', (0.0, 0.0, 0.0, 1.0), '', (None, None), 'shadow colour, static; its alpha scales the opacity',
                 keyable=False, type='color'),
           Param('opacity', 75.0, '%', (0.0, 100.0), 'Opacity %'),
           Param('blend_mode', 1, '', (0, 2), "Blend Mode: 0 'normal', 1 'multiply' (default), 2 'screen'", keyable=False, type='int')],
          'Layer Style Inner Shadow (AE / Photoshop): m = 1 - alpha, moved by distance away from the light (offset '
          '(-cos a, +sin a) * distance, screen y down), spread by round(choke / 100 * size) px (Dilate/Erode Distance), '
          'Gaussian-blurred, k = clamp(m * opacity / 100 * color.a); the colour inside the alpha is blended with the shadow '
          'colour by k (normal: lerp; multiply: c * lerp(1, colour, k); screen). Alpha unchanged. Global Light and Noise '
          'are not modelled. AE Inner Glow = this with distance 0, a light colour and blend_mode screen (approx.).',
          factory=_inner_factory)
def _inner_shadow_fx(g, img, p, ctx):
    op = p['opacity']
    if _static_zero(op):
        return img
    ar = _Ar(g)
    r, gg, b, a = g.split_color(img)
    zero = g.op('MULTIPLY', a, 0.0)
    m = g.op('SUBTRACT', 1.0, a)
    rad = ar.mul(p['angle'], math.pi / 180.0)
    dx = ar.mul(p['distance'], ar.mul(ar('COSINE', rad), -1.0))
    dy = ar.mul(p['distance'], ar('SINE', rad))
    if not _static_zero(dx, dy):
        m = _shift(g, m, zero, dx, dy, 'Extend', 'Inner shadow offset')
    ck = ar.mul(p['choke'], 0.01)
    spread = _round(g, ar.mul(ck, p['size']))
    m = _morph(g, m, spread, 'Inner shadow choke')
    sig = ar.mul(ar.mul(p['size'], ar.sub(1.0, ck)), INNER_SIGMA_PER_SIZE)
    m = g.split_color(_gauss(g, _gray(g, m), sig))[0]
    sr, sg, sb, sa = p['color']
    k = g.clamp01(g.op('MULTIPLY', m, ar.mul(op, 0.01 * sa)))
    mode = p['blend_mode']
    out = []
    for ch, sc in zip((r, gg, b), (sr, sg, sb)):
        if mode == 0:                                     # c (1 - k) + a k s
            v = g.op('ADD', g.op('MULTIPLY', ch, g.op('SUBTRACT', 1.0, k)), g.op('MULTIPLY', g.op('MULTIPLY', a, k), sc))
        elif mode == 1:                                   # c (1 - k + k s)
            v = g.op('MULTIPLY', ch, g.op('ADD', g.op('MULTIPLY', k, sc - 1.0), 1.0))
        else:                                             # c + k s (a - c)
            v = g.op('ADD', ch, g.op('MULTIPLY', g.op('MULTIPLY', k, sc), g.op('SUBTRACT', a, ch)))
        out.append(v)
    return g.join_color(*out, a)


# ---------------------------------------------------------------- twirl

def _twirl_factory(angle=50.0, radius=None, center=None, **kw):
    W, H = _frame_size()
    if center is None:
        center = (W / 2.0, H / 2.0)
    cx, cy = _pair(center, 'center')
    return dict(dict(angle=angle, radius=0.3 * max(W, H) if radius is None else radius, center_x=cx, center_y=cy), **kw)


@register('twirl', 'comp',
          [Param('angle', 50.0, 'deg', (None, None), 'AE Angle: rotation at the centre, degrees, > 0 clockwise; 0 = off'),
           Param('radius', 300.0, 'px', (0.01, None), 'twirl radius, px (AE Twirl Radius % -> px = % / 100 * max(layer W, H))'),
           Param('center_x', 960.0, 'px', (None, None), 'AE Twirl Center x, frame px (default the frame centre)'),
           Param('center_y', 540.0, 'px', (None, None), 'AE Twirl Center y, frame px (y down)')],
          'AE Twirl as a Map UV warp: r = |p - c|, f = max(0, 1 - r / radius)^2, phi = angle * f; the pixel at p shows the '
          'source at c + R(-phi)(p - c), so the content turns clockwise by phi (screen y down). Outside the radius nothing '
          'moves. The (1 - r / R)^2 falloff is a GUESS for AE. Bilinear, transparent outside the frame.',
          factory=_twirl_factory)
def _twirl_fx(g, img, p, ctx):
    ang = p['angle']
    if _static_zero(ang):
        return img
    W, H = float(ctx.width), float(ctx.height)
    ar = _Ar(g)
    X, Y = _screen_xy(g, img, H)
    dx, dy = ar.sub(X, p['center_x']), ar.sub(Y, p['center_y'])
    rr = ar('SQRT', ar.add(ar.mul(dx, dx), ar.mul(dy, dy)))
    t = ar('MAXIMUM', ar.sub(1.0, ar.div(rr, p['radius'])), 0.0)
    phi = ar.mul(ar.mul(ang, math.pi / 180.0), ar.mul(t, t))
    cs, sn = ar('COSINE', phi), ar('SINE', phi)
    sx = ar.add(p['center_x'], ar.add(ar.mul(dx, cs), ar.mul(dy, sn)))
    sy = ar.add(p['center_y'], ar.sub(ar.mul(dy, cs), ar.mul(dx, sn)))
    return _map_uv(g, img, sx, sy, W, H, 1.0, 'Twirl (Map UV)')


# ---------------------------------------------------------------- offset

def _offset_factory(shift=(0.0, 0.0), blend=0.0, center_to=None, **kw):
    if center_to is not None:
        W, H = _frame_size()
        tx, ty = _pair(center_to, 'center_to')
        shift = (tx - W / 2.0, ty - H / 2.0)
    sx, sy = _pair(shift, 'shift')
    return dict(dict(shift_x=sx, shift_y=sy, blend=blend), **kw)


@register('offset', 'comp',
          [Param('shift_x', 0.0, 'px', (None, None), 'shift right, px (AE Shift Center To x minus the layer centre x)'),
           Param('shift_y', 0.0, 'px', (None, None), 'shift down, px'),
           Param('blend', 0.0, '%', (0.0, 100.0), 'AE Blend With Original, 0..100 %')],
          'AE Offset: the picture moves by (shift_x, shift_y) and wraps around the frame (Translate node, Extension Repeat, '
          'bilinear for fractions), then lerp(shifted, original, blend / 100). fx.offset(shift=(dx, dy)) or '
          'fx.offset(center_to=(x, y)) (shift = point - frame centre). The wrap period is the frame, not the layer rect.',
          factory=_offset_factory)
def _offset_fx(g, img, p, ctx):
    sx, sy = p['shift_x'], p['shift_y']
    if _static_zero(sx, sy):
        return img
    ar = _Ar(g)
    n = g.node('CompositorNodeTranslate', 'Offset (wrap)')
    core.put(g.tree, n.inputs[0], img)
    core.put(g.tree, n.inputs['X'], sx)
    core.put(g.tree, n.inputs['Y'], ar.mul(sy, -1.0))
    n.inputs['Interpolation'].default_value = 'Bilinear'
    n.inputs['Extension X'].default_value = 'Repeat'
    n.inputs['Extension Y'].default_value = 'Repeat'
    src = g.split_color(img)
    zero = g.op('MULTIPLY', src[3], 0.0)
    f = ar.mul(p['blend'], 0.01)
    out = [_lerp(g, g.op('ADD', zero, ch), s, f) for ch, s in zip(g.split_color(n.outputs[0]), src)]
    return g.join_color(*out)


# ---------------------------------------------------------------- lens_blur and tilt_shift (Bokeh Blur)

def _norm_opt_map(v):
    if v is None:
        return ''
    if not isinstance(v, str):
        raise ValueError('map must be an image name, a file path or "" (none)')
    return v


def _lens_factory(radius=5.0, blades=6, rotation=0.0, roundness=0.0, map=None, map_invert=False, **kw):
    name = ''
    if map is not None and not (isinstance(map, str) and map == ''):
        name = fx._map_factory(map=map)['map']             # image name / path / numpy array -> an image name (fx.displace's rules)
    return dict(dict(radius=radius, blades=blades, rotation=rotation, roundness=roundness, map=name,
                     map_invert=_bool01(map_invert)), **kw)


def _bokeh(g, blades, rotation, roundness):
    bk = g.node('CompositorNodeBokehImage', 'Iris (Bokeh Image)')
    bk.inputs['Flaps'].default_value = int(blades)
    core.put(g.tree, bk.inputs['Angle'], _Ar(g).mul(rotation, math.pi / 180.0))
    core.put(g.tree, bk.inputs['Roundness'], roundness)
    bk.inputs['Catadioptric Size'].default_value = 0.0
    bk.inputs['Color Shift'].default_value = 0.0
    return bk.outputs[0]


def _bokeh_blur(g, img, bokeh, size, label):
    n = g.node('CompositorNodeBokehBlur', label)
    core.put(g.tree, n.inputs['Image'], img)
    g.tree.links.new(bokeh, n.inputs['Bokeh'])
    core.put(g.tree, n.inputs['Size'], size)
    n.inputs['Extend Bounds'].default_value = False
    return n.outputs[0]


@register('lens_blur', 'comp',
          [Param('radius', 5.0, 'px', (0.0, None), 'AE Blur Radius: Bokeh Blur Size = kernel radius, px; 0 = off'),
           Param('blades', 6, '', (3, 24), 'AE Iris Shape: number of blades (Triangle 3 ... Decagon 10; Bokeh Image Flaps)',
                 keyable=False, type='int'),
           Param('rotation', 0.0, 'deg', (None, None), 'AE Iris Rotation, degrees (Bokeh Image Angle)'),
           Param('roundness', 0.0, '%', (0.0, 100.0), 'AE Iris Roundness %, 100 = a disc (Bokeh Image Roundness)'),
           Param('map', '', '', (None, None), 'AE Blur Map: image name / PNG path (fx.lens_blur also takes a numpy array); '
                 '"" = none. Per-pixel radius = radius * Rec.709 luma of the map', keyable=False, type='data',
                 normalize=_norm_opt_map),
           Param('map_invert', 0, '', (0, 1), 'AE Invert Blur Map: radius * (1 - luma)', keyable=False, type='int')],
          'AE Camera Lens Blur / Resolve Lens Blur: native Bokeh Blur with a Bokeh Image iris (blades, rotation, roundness), '
          'Size = radius px (measured: kernel radius). With a blur map the Size socket gets radius * luma(map) per pixel '
          '(Bokeh Blur does a true variable-size blur from a linked Size). Specular highlights (AE Specular Brightness / '
          'Threshold), Diffraction Fringe and Blur Focal Distance are not modelled.',
          factory=_lens_factory)
def _lens_blur_fx(g, img, p, ctx):
    rad = p['radius']
    if _static_zero(rad):
        return img
    size = rad
    if p['map']:
        ch = g.split_color(ctx.image(fx._resolve_map(p['map']), frame=True))
        lum = g.op('ADD', g.op('ADD', g.op('MULTIPLY', ch[0], 0.2126), g.op('MULTIPLY', ch[1], 0.7152)),
                   g.op('MULTIPLY', ch[2], 0.0722))
        lum = g.clamp01(g.op('SUBTRACT', 1.0, lum) if p['map_invert'] else lum)
        size = g.op('MULTIPLY', lum, rad)
    bk = _bokeh(g, p['blades'], p['rotation'], _Ar(g).mul(p['roundness'], 0.01))
    return _bokeh_blur(g, img, bk, size, 'Lens blur (Bokeh Blur)')


def _tilt_factory(center=None, angle=0.0, size=None, falloff=None, max_blur=12.0, blades=8, roundness=100.0, **kw):
    W, H = _frame_size()
    if center is None:
        center = (W / 2.0, H / 2.0)
    cx, cy = _pair(center, 'center')
    return dict(dict(center_x=cx, center_y=cy, angle=angle, size=H / 5.0 if size is None else size,
                     falloff=H / 4.0 if falloff is None else falloff, max_blur=max_blur, blades=blades, roundness=roundness), **kw)


@register('tilt_shift', 'comp',
          [Param('center_x', 960.0, 'px', (None, None), 'a point on the focus line, x (Resolve Focus Area position), frame px'),
           Param('center_y', 540.0, 'px', (None, None), 'a point on the focus line, y (down)'),
           Param('angle', 0.0, 'deg', (None, None), 'focus line angle, degrees clockwise from horizontal'),
           Param('size', 216.0, 'px', (0.0, None), 'height of the sharp band, px (default H / 5)'),
           Param('falloff', 270.0, 'px', (0.0, None), 'distance from the band edge to full blur, px (default H / 4)'),
           Param('max_blur', 12.0, 'px', (0.0, None), 'blur radius at full blur, px (Bokeh Blur Size); 0 = off'),
           Param('blades', 8, '', (3, 24), 'iris blades (Bokeh Image Flaps)', keyable=False, type='int'),
           Param('roundness', 100.0, '%', (0.0, 100.0), 'iris roundness %, 100 = a disc')],
          'Resolve Tilt-Shift Blur: d = (p - c) . (-sin a, cos a) (signed distance to the focus line, screen y down), '
          't = clamp((|d| - size / 2) / falloff), per-pixel blur radius = max_blur * t, fed as a linked Size to one Bokeh '
          'Blur node (true variable-size blur); inside the band the picture is untouched. Linear falloff (a look guess).',
          factory=_tilt_factory)
def _tilt_shift_fx(g, img, p, ctx):
    mb = p['max_blur']
    if _static_zero(mb):
        return img
    ar = _Ar(g)
    X, Y = _screen_xy(g, img, ctx.height)
    rad = ar.mul(p['angle'], math.pi / 180.0)
    d = ar.add(ar.mul(ar.sub(X, p['center_x']), ar.mul(ar('SINE', rad), -1.0)), ar.mul(ar.sub(Y, p['center_y']), ar('COSINE', rad)))
    edge = ar.sub(ar('ABSOLUTE', d), ar.mul(p['size'], 0.5))
    t = g.clamp01(ar.div(edge, ar('MAXIMUM', p['falloff'], 1e-3)))
    bk = _bokeh(g, p['blades'], 0.0, ar.mul(p['roundness'], 0.01))
    return _bokeh_blur(g, img, bk, ar.mul(t, mb), 'Tilt-shift (Bokeh Blur, variable size)')


# ---------------------------------------------------------------- scanlines

def ensure_scanlines_group():
    """Return the versioned ``blender2dkits.scanlines`` compositor node group (v2: line colour and `Scale`; the defaults
    reproduce v1 exactly)."""
    params = (
        ('Period px', 6.0, 1.0, 4096.0),
        ('Depth', 0.25, 0.0, 1.0),
        ('Angle', 0.0, -3600.0, 3600.0),
        ('Phase', 0.0, -1000.0, 1000.0),
        ('Waveform', 0.0, 0.0, 2.0),
        ('Mix', 1.0, 0.0, 1.0),
        ('Scale', 1.0, 0.01, 100.0),
        ('Color R', 0.0, 0.0, 1.0),
        ('Color G', 0.0, 0.0, 1.0),
        ('Color B', 0.0, 0.0, 1.0),
    )

    def build(g, img, i):
        pixels = fx._pixel_coords(g, img)
        xyz = g.node('ShaderNodeSeparateXYZ')
        g.tree.links.new(pixels, xyz.inputs[0])
        px = g.op('ADD', xyz.outputs[0], 0.5)
        py = g.op('ADD', xyz.outputs[1], 0.5)
        rad = g.op('MULTIPLY', i['Angle'], math.pi / 180.0)
        u = g.op('SUBTRACT', g.op('MULTIPLY', px, g.op('SINE', rad)), g.op('MULTIPLY', py, g.op('COSINE', rad)))
        period = g.op('MULTIPLY', i['Period px'], i['Scale'])
        t = g.op('ADD', g.op('DIVIDE', u, g.op('MAXIMUM', period, 1e-4)), i['Phase'])
        c = g.op('COSINE', g.op('MULTIPLY', t, 2.0 * math.pi))
        w_sine = g.op('ADD', 0.5, g.op('MULTIPLY', 0.5, c))
        w_square = g.op('GREATER_THAN', c, 0.0)
        c_clamp = g.op('MINIMUM', g.op('MAXIMUM', c, -1.0), 1.0)
        w_tri = g.clamp01(g.op('SUBTRACT', 1.0, g.op('DIVIDE', g.op('ARCCOSINE', c_clamp), math.pi)))
        is_tri = g.op('GREATER_THAN', i['Waveform'], 1.5)
        is_sq = g.op('MULTIPLY', g.op('GREATER_THAN', i['Waveform'], 0.5), g.op('SUBTRACT', 1.0, is_tri))
        w = _lerp(g, _lerp(g, w_sine, w_square, is_sq), w_tri, is_tri)
        dark = g.op('MULTIPLY', g.clamp01(i['Mix']), g.op('MULTIPLY', g.clamp01(i['Depth']), g.op('SUBTRACT', 1.0, w)))
        gain = g.op('SUBTRACT', 1.0, dark)
        r, gg, b, a = g.split_color(img)
        ak = g.op('MULTIPLY', a, dark)                        # the line colour (premultiplied) fills the trough share
        out = [g.op('ADD', g.op('MULTIPLY', ch, gain), g.op('MULTIPLY', ak, i[f'Color {nm}'])) for ch, nm in zip((r, gg, b), 'RGB')]
        return g.join_color(*out, a)

    return _comp_group('blender2dkits.scanlines', 2, params, build)


_SCAN_MODES = {'darken': 0, 'lighten': 1}


def _scanlines_factory(period_px=6.0, depth=0.25, angle=0.0, phase=0.0, waveform='sine', mix=1.0, mode='darken', color=None,
                       scale=1.0, **kw):
    m = _enum(_SCAN_MODES, 'mode')(mode)
    c = _col(color, (1.0, 1.0, 1.0, 1.0) if m else (0.0, 0.0, 0.0, 1.0))
    return dict(dict(period_px=period_px, depth=depth, angle=angle, phase=phase, waveform=_enum(_WAVEFORMS, 'waveform')(waveform),
                     mix=mix, mode=m, color=c, scale=_scale_p(scale)), **kw)


@register('scanlines', 'comp',
          [Param('period_px', 6.0, 'px', (1.0, None), 'spatial period of scanline cycle in px (x scale)'),
           Param('depth', 0.25, '', (0.0, 1.0), 'how far the troughs go toward the line colour (0..1)'),
           Param('angle', 0.0, 'deg', (None, None), 'scanline tilt angle in degrees (0 = horizontal, 90 = vertical)'),
           Param('phase', 0.0, 'cycles', (None, None), 'phase offset in cycles (1.0 = one full period)'),
           Param('waveform', 0, '', (0, 2), "0 'sine', 1 'square', 2 'triangle'", keyable=False, type='int'),
           Param('mix', 1.0, '', (0.0, 1.0), 'effect mix (0 = off, 1 = full)'),
           Param('mode', 0, '', (0, 1), "0 'darken' (default: troughs go toward black), 1 'lighten' (toward white); only picks "
                 "the default of `color`", keyable=False, type='int'),
           Param('color', (0.0, 0.0, 0.0, 1.0), '', (None, None), 'colour the troughs go toward (static); default black for '
                 "'darken', white for 'lighten'", keyable=False, type='color'),
           Param('scale', 1.0, '', (0.01, 100.0), "px multiplier for period_px; 'auto' = max(W, H) / 1920 (see resolve_scale)")],
          'Periodic CRT scanline modulation (`sine`, `square`, `triangle`) via `blender2dkits.scanlines` group: '
          'c = c * (1 - k) + a * color * k with k = mix * depth * (1 - wave); `mode` / `color` choose dark or light lines.',
          factory=_scanlines_factory)
def _scanlines_fx(g, img, p, ctx):
    if _static_zero(p['depth']) or _static_zero(p['mix']):
        return img
    n = g.node('CompositorNodeGroup', 'Scanlines')
    n.node_tree = ensure_scanlines_group()
    core.put(g.tree, n.inputs['Image'], img)
    for key, sock in (('period_px', 'Period px'), ('depth', 'Depth'), ('angle', 'Angle'),
                      ('phase', 'Phase'), ('waveform', 'Waveform'), ('mix', 'Mix'), ('scale', 'Scale')):
        core.put(g.tree, n.inputs[sock], float(p[key]) if _num(p[key]) else p[key])
    for ch, nm in zip(p['color'][:3], 'RGB'):
        n.inputs[f'Color {nm}'].default_value = float(ch)
    return n.outputs['Image']


# ---------------------------------------------------------------- edge_hollow

def ensure_edge_hollow_group():
    """Return the versioned ``blender2dkits.edge_hollow`` compositor node group (v2: interior / outline colours, dark level and
    `Scale` as inputs; the defaults reproduce v1)."""
    params = (
        ('Threshold', 0.18, 0.0, 1.0),
        ('Stroke Width', 2.0, 0.0, 100.0),
        ('Hollow', 0.85, 0.0, 1.0),
        ('Outline Mix', 0.9, 0.0, 1.0),
        ('Chroma Split', 0.0, -200.0, 200.0),
        ('Mix', 1.0, 0.0, 1.0),
        ('Dark Level', 0.50, 0.0, 1.0),
        ('Scale', 1.0, 0.01, 100.0),
        ('Hollow R', 0.95, 0.0, 1.0), ('Hollow G', 0.95, 0.0, 1.0), ('Hollow B', 0.95, 0.0, 1.0),
        ('Outline R', 0.015, 0.0, 1.0), ('Outline G', 0.015, 0.0, 1.0), ('Outline B', 0.015, 0.0, 1.0),
    )

    def build(g, img, i):
        r, gg, b, a = _straight(g, img)
        lum = g.op('ADD', g.op('ADD', g.op('MULTIPLY', r, 0.2126), g.op('MULTIPLY', gg, 0.7152)),
                   g.op('MULTIPLY', b, 0.0722))

        flt = g.node('CompositorNodeFilter', 'Edge Sobel')
        core.put(g.tree, flt.inputs['Image'], g.join_color(r, gg, b, 1.0))
        flt.inputs['Type'].default_value = 'Sobel'
        flt.inputs['Factor'].default_value = 1.0
        er, eg, eb, _ = g.split_color(flt.outputs[0])
        edge_raw = g.op('MAXIMUM', er, g.op('MAXIMUM', eg, eb))
        edge_bin = g.clamp01(g.op('MULTIPLY', g.op('SUBTRACT', edge_raw, i['Threshold']), 4.0))

        stroke = g.op('MULTIPLY', i['Stroke Width'], i['Scale'])
        sigma = g.op('MULTIPLY', g.op('MAXIMUM', stroke, 0.0), 0.4)
        eb_img = blur.gaussian_calibrated(g.tree, _gray(g, edge_bin), sigma)
        edge_blur = g.split_color(eb_img)[0]
        edge_mask = g.op('MULTIPLY', g.clamp01(g.op('MULTIPLY', edge_blur, 2.4)),
                         g.op('GREATER_THAN', stroke, 1e-4))

        dark_mask = g.clamp01(g.op('MULTIPLY', g.op('SUBTRACT', i['Dark Level'], lum), 4.0))
        hollow_fac = g.op('MULTIPLY', g.clamp01(i['Hollow']), g.op('MULTIPLY', dark_mask, g.op('SUBTRACT', 1.0, edge_mask)))
        outline_fac = g.op('MULTIPLY', g.clamp01(i['Outline Mix']), edge_mask)

        proc = []
        for ch, nm in zip((r, gg, b), 'RGB'):
            c_h = _lerp(g, ch, i[f'Hollow {nm}'], hollow_fac)
            proc.append(_lerp(g, c_h, i[f'Outline {nm}'], outline_fac))

        def shift_x(ch, dx, label):
            tr = g.node('CompositorNodeTranslate', label)
            core.put(g.tree, tr.inputs[0], _gray(g, ch))
            core.put(g.tree, tr.inputs['X'], dx)
            tr.inputs['Y'].default_value = 0.0
            tr.inputs['Interpolation'].default_value = 'Bilinear'
            tr.inputs['Extension X'].default_value = 'Extend'
            tr.inputs['Extension Y'].default_value = 'Extend'
            return g.split_color(tr.outputs[0])[0]

        split = g.op('MULTIPLY', i['Chroma Split'], i['Scale'])
        pr = shift_x(proc[0], g.op('MULTIPLY', split, -1.0), 'Edge chroma (R)')
        pg = proc[1]
        pb = shift_x(proc[2], split, 'Edge chroma (B)')
        mix = g.clamp01(i['Mix'])
        out_r, out_g, out_b = _lerp(g, r, pr, mix), _lerp(g, gg, pg, mix), _lerp(g, b, pb, mix)
        return _premul(g, out_r, out_g, out_b, a)

    return _comp_group('blender2dkits.edge_hollow', 2, params, build)


def _edge_hollow_factory(threshold=0.18, stroke_width=2.0, hollow=0.85, outline_mix=0.9, chroma_split=0.0, mix=1.0,
                         hollow_color=None, outline_color=None, dark_level=0.50, scale=1.0, **kw):
    return dict(dict(threshold=threshold, stroke_width=stroke_width, hollow=hollow, outline_mix=outline_mix,
                     chroma_split=chroma_split, mix=mix, hollow_color=_col(hollow_color, (0.95, 0.95, 0.95, 1.0)),
                     outline_color=_col(outline_color, (0.015, 0.015, 0.015, 1.0)), dark_level=dark_level,
                     scale=_scale_p(scale)), **kw)


@register('edge_hollow', 'comp',
          [Param('threshold', 0.18, '', (0.0, 1.0), 'Sobel edge threshold'),
           Param('stroke_width', 2.0, 'px', (0.0, None), 'outline stroke spread width in px'),
           Param('hollow', 0.85, '', (0.0, 1.0), 'amount to lift dark non-edge interiors toward light neutral'),
           Param('outline_mix', 0.9, '', (0.0, 1.0), 'dark outline ink blend on detected edges'),
           Param('chroma_split', 0.0, 'px', (None, None), 'horizontal R/B fringe shift in px'),
           Param('mix', 1.0, '', (0.0, 1.0), 'effect mix (0 = off, 1 = full)'),
           Param('hollow_color', (0.95, 0.95, 0.95, 1.0), '', (None, None), 'colour the hollowed dark interiors are lifted toward '
                 '(static; default light grey 0.95 = "paper")', keyable=False, type='color'),
           Param('outline_color', (0.015, 0.015, 0.015, 1.0), '', (None, None), 'colour of the outline ink on the edges (static; '
                 'default near black)', keyable=False, type='color'),
           Param('dark_level', 0.50, '', (0.0, 1.0), 'luma below which an interior counts as dark and is hollowed: '
                 'dark_mask = clamp((dark_level - L) * 4)'),
           Param('scale', 1.0, '', (0.01, 100.0), "px multiplier for stroke_width and chroma_split; 'auto' = max(W, H) / 1920")],
          'Sobel edge extraction that hollows dark interiors and preserves crisp outlines (`blender2dkits.edge_hollow` group). '
          'hollow_color / outline_color / dark_level replace the built-in light-grey interior, near-black ink and 0.50 threshold.',
          factory=_edge_hollow_factory)
def _edge_hollow_fx(g, img, p, ctx):
    if _static_zero(p['mix']):
        return img
    n = g.node('CompositorNodeGroup', 'Edge hollow')
    n.node_tree = ensure_edge_hollow_group()
    core.put(g.tree, n.inputs['Image'], img)
    for key, sock in (('threshold', 'Threshold'), ('stroke_width', 'Stroke Width'), ('hollow', 'Hollow'),
                      ('outline_mix', 'Outline Mix'), ('chroma_split', 'Chroma Split'), ('mix', 'Mix'),
                      ('dark_level', 'Dark Level'), ('scale', 'Scale')):
        core.put(g.tree, n.inputs[sock], p[key])
    for key, nm in (('hollow_color', 'Hollow'), ('outline_color', 'Outline')):
        for ch, c in zip(p[key][:3], 'RGB'):
            n.inputs[f'{nm} {c}'].default_value = float(ch)
    return n.outputs['Image']


# ---------------------------------------------------------------- ionization & photomosh

def _shift_xy(g, ch, dx, dy, label):
    """Translate float channel `ch` by `(dx, dy)` px (Compositor +Y up, Extend border)."""
    tr = g.node('CompositorNodeTranslate', label)
    core.put(g.tree, tr.inputs[0], _gray(g, ch))
    core.put(g.tree, tr.inputs['X'], dx)
    core.put(g.tree, tr.inputs['Y'], dy)
    tr.inputs['Interpolation'].default_value = 'Bilinear'
    tr.inputs['Extension X'].default_value = 'Extend'
    tr.inputs['Extension Y'].default_value = 'Extend'
    return g.split_color(tr.outputs[0])[0]


class _Px:
    """Pixel constants of the ionization / photomosh groups: plain numbers in the original groups (`scale` None), multiplied
    by the `Scale` input in the `_ext` groups."""

    def __init__(self, g, scale=None):
        self.g, self.scale = g, scale

    def __call__(self, v):
        return v if self.scale is None else self.g.op('MULTIPLY', v, self.scale)


def _liquid_scan_warp(g, img, amp, wobble_sock, shear_sock, seed_sock, evol_sock, prefix, S=None):
    """Smooth liquid ripple wobble + intermittent 3px horizontal scanline shear (Extend). `S`: a `_Px` (default: no scale)."""
    S = S or _Px(g)
    pixels = fx._pixel_coords(g, img)
    xyz = g.node('ShaderNodeSeparateXYZ')
    g.tree.links.new(pixels, xyz.inputs[0])
    px = g.op('ADD', xyz.outputs[0], 0.5)
    py = g.op('ADD', xyz.outputs[1], 0.5)

    evol_w = g.op('MULTIPLY', evol_sock, 1.0 / 360.0)
    evol_rad = g.op('MULTIPLY', evol_sock, math.pi / 180.0)
    seed_off = g.op('MULTIPLY', seed_sock, 1.73)

    n_wob = _noise(g, g.op('DIVIDE', px, S(64.0)), g.op('DIVIDE', py, S(48.0)), evol_w, 1.0, f'{prefix} wobble')
    sin_y = g.op('SINE', g.op('ADD', g.op('DIVIDE', py, S(24.0)), g.op('ADD', evol_rad, seed_off)))
    cos_xy = g.op('COSINE', g.op('ADD', g.op('ADD', g.op('DIVIDE', px, S(42.0)), g.op('DIVIDE', py, S(56.0))),
                                 g.op('ADD', evol_rad, seed_off)))
    wave_x = g.op('ADD', g.op('MULTIPLY', sin_y, 0.6), g.op('MULTIPLY', g.op('SUBTRACT', g.op('MULTIPLY', n_wob, 2.0), 1.0), 0.4))
    wob_amp = g.op('MULTIPLY', g.op('MAXIMUM', S(wobble_sock), 0.0), amp)
    wob_x = g.op('MULTIPLY', wave_x, wob_amp)
    wob_y = g.op('MULTIPLY', cos_xy, g.op('MULTIPLY', wob_amp, 0.4))

    band = g.op('FLOOR', g.op('DIVIDE', g.op('ADD', xyz.outputs[1], 1e-3), S(3.0)))
    band_c = g.op('MULTIPLY', band, 2.13)
    seed_s = g.op('MULTIPLY', seed_sock, 13.7)
    n_gate = _noise(g, band_c, seed_s, evol_w, 0.0, f'{prefix} shear gate')
    n_sdir = _noise(g, g.op('ADD', band_c, _DECORR[0]), g.op('ADD', seed_s, _DECORR[1]), evol_w, 0.0, f'{prefix} shear dir')
    shear_gate = g.clamp01(g.op('MULTIPLY', g.op('SUBTRACT', n_gate, 0.56), 10.0))
    shear_dir = g.op('SUBTRACT', g.op('MULTIPLY', g.clamp01(g.op('ADD', g.op('MULTIPLY', g.op('SUBTRACT', n_sdir, 0.5), 2.5), 0.5)), 2.0), 1.0)
    shear_x = g.op('MULTIPLY', g.op('MULTIPLY', shear_dir, shear_gate), g.op('MULTIPLY', g.op('MAXIMUM', S(shear_sock), 0.0), amp))

    disp = g.node('CompositorNodeDisplace', f'{prefix} warp')
    core.put(g.tree, disp.inputs[0], img)
    core.put(g.tree, disp.inputs['Displacement'], g._xyz(g.op('ADD', wob_x, shear_x), wob_y))
    disp.inputs['Interpolation'].default_value = 'Bilinear'
    disp.inputs['Extension X'].default_value = 'Extend'
    disp.inputs['Extension Y'].default_value = 'Extend'

    r_w, g_w, b_w, a_w = _straight(g, disp.outputs[0])
    lum = g.op('ADD', g.op('ADD', g.op('MULTIPLY', r_w, 0.2126), g.op('MULTIPLY', g_w, 0.7152)),
               g.op('MULTIPLY', b_w, 0.0722))
    return r_w, g_w, b_w, a_w, lum, wob_x, wob_y, sin_y, disp.outputs[0]


def _directional_relief(g, lum, relief_sock, amp01, prefix, S=None):
    """Extend-safe tight directional emboss bevel gradients and highlight/shadow masks."""
    S = S or _Px(g)
    l_l1 = _shift_xy(g, lum, S(1.0), 0.0, f'{prefix} L1')
    l_r1 = _shift_xy(g, lum, S(-1.0), 0.0, f'{prefix} R1')
    l_l2 = _shift_xy(g, lum, S(2.2), 0.0, f'{prefix} L2')
    l_r2 = _shift_xy(g, lum, S(-2.2), 0.0, f'{prefix} R2')
    l_u1 = _shift_xy(g, lum, 0.0, S(-1.2), f'{prefix} U1')
    l_d1 = _shift_xy(g, lum, 0.0, S(1.2), f'{prefix} D1')
    gx = g.op('ADD', g.op('MULTIPLY', g.op('SUBTRACT', l_l1, l_r1), 0.7),
              g.op('MULTIPLY', g.op('SUBTRACT', l_l2, l_r2), 0.3))
    gy = g.op('SUBTRACT', l_u1, l_d1)
    bev = g.op('ADD', g.op('MULTIPLY', gx, 0.85), g.op('MULTIPLY', gy, 0.35))
    grad_mag = g.op('ADD', g.op('ABSOLUTE', gx), g.op('ABSOLUTE', gy))
    edge_gate = g.clamp01(g.op('MULTIPLY', g.op('SUBTRACT', grad_mag, 0.16), 3.0))
    rel_scale = g.op('MULTIPLY', g.op('MAXIMUM', relief_sock, 0.0), g.op('MULTIPLY', edge_gate, amp01))
    dark_bev = g.clamp01(g.op('MULTIPLY', g.clamp01(g.op('MULTIPLY', bev, 1.9)), rel_scale))
    spec_bev = g.clamp01(g.op('MULTIPLY', g.clamp01(g.op('MULTIPLY', g.op('MULTIPLY', bev, -1.0), 1.6)), rel_scale))
    return gx, gy, grad_mag, dark_bev, spec_bev


def _stroke_scale_mask(g, lum, grad_mag, S=None):
    """Three-way band-pass mask: triggers on isolated sharp strokes (L_narrow < 0.60, L_wide > 0.42,
    local sharp edges present); keeps thin grids, soft nebula clouds, and solid dark masses un-hollowed."""
    S = S or _Px(g)
    lum_gray = _gray(g, lum)
    l_narrow = g.split_color(_gauss(g, lum_gray, S(2.6)))[0]
    ref_l = g.op('MAXIMUM', lum, l_narrow)
    narrow_dark = g.clamp01(g.op('MULTIPLY', g.op('SUBTRACT', 0.60, ref_l), 4.8))
    l_wide = g.split_color(_gauss(g, lum_gray, S(20.0)))[0]
    wide_bright = g.clamp01(g.op('MULTIPLY', g.op('SUBTRACT', l_wide, 0.43), 6.5))
    sharp = g.split_color(_gauss(g, _gray(g, grad_mag), S(7.0)))[0]
    sharp_gate = g.clamp01(g.op('MULTIPLY', g.op('SUBTRACT', sharp, 0.060), 16.0))
    bold_core = g.op('MULTIPLY', narrow_dark, g.op('MULTIPLY', wide_bright, sharp_gate))
    return bold_core, l_wide, sharp_gate


def _prism_flares(g, ink_drop, cs, amp01, hold_mask, taps, gain, prefix):
    """Multi-tap directional warm-left / cool-right dispersion flares masked off bright paper/hollows."""
    flare_l = None
    flare_r = None
    for idx, (xf, yf, wt) in enumerate(taps):
        tl = g.op('MULTIPLY', _shift_xy(g, ink_drop, g.op('MULTIPLY', cs, -xf), g.op('MULTIPLY', cs, yf), f'{prefix} L{idx}'), wt)
        tr = g.op('MULTIPLY', _shift_xy(g, ink_drop, g.op('MULTIPLY', cs, xf), g.op('MULTIPLY', cs, -yf), f'{prefix} R{idx}'), wt)
        flare_l = tl if flare_l is None else g.op('ADD', flare_l, tl)
        flare_r = tr if flare_r is None else g.op('ADD', flare_r, tr)
    scale = g.op('MULTIPLY', g.op('MULTIPLY', gain, amp01), hold_mask)
    return g.op('MULTIPLY', flare_l, scale), g.op('MULTIPLY', flare_r, scale)


_ION_PARAMS = (
    ('Intensity', 1.0, 0.0, 4.0),
    ('Chroma Shift', 7.0, -200.0, 200.0),
    ('Hollow', 0.92, 0.0, 1.0),
    ('Relief', 1.0, 0.0, 4.0),
    ('Wobble', 3.5, 0.0, 200.0),
    ('Scan Shear', 4.0, 0.0, 200.0),
    ('Smear', 0.45, 0.0, 1.0),
    ('Flash Invert', 0.0, 0.0, 1.0),
    ('Seed', 0.0, -1e6, 1e6),
    ('Evolution', 0.0, -1e6, 1e6),
    ('Mix', 1.0, 0.0, 1.0),
)
_ION_DEFAULTS = dict(warm_color=(1.0, 0.52, 0.10, 1.0), cool_color=(0.15, 0.75, 1.0, 1.0), lift_level=0.96,
                     shadow_level=0.03, ink_threshold=0.45, scale=1.0)
_MOSH_DEFAULTS = dict(warm_color=(1.0, 0.46, 0.06, 1.0), cool_color=(0.12, 0.74, 1.0, 1.0), lift_level=0.82,
                      shadow_level=0.04, ink_threshold=0.32, scale=1.0)
_EXT_KEYS = (('Scale', 'scale'), ('Lift Level', 'lift_level'), ('Shadow Level', 'shadow_level'),
             ('Ink Threshold', 'ink_threshold'))


def _ext_params(d):
    """Extra inputs of the `_ext` groups, defaults = the preset `d` (the original look)."""
    out = [('Scale', d['scale'], 0.01, 100.0), ('Lift Level', d['lift_level'], 0.0, 1.0),
           ('Shadow Level', d['shadow_level'], 0.0, 1.0), ('Ink Threshold', d['ink_threshold'], 0.0, 1.0)]
    for nm in ('Warm', 'Cool'):
        for c, v in zip('RGB', d[nm.lower() + '_color']):
            out.append((f'{nm} {c}', v, 0.0, 1.0))
    return tuple(out)


def _ext_unpack(g, i):
    """(S, warm_absorb, cool_absorb, lift, shadow, ink) of an `_ext` group: absorb = 1 - colour per channel."""
    S = _Px(g, i['Scale'])
    warm = tuple(g.op('SUBTRACT', 1.0, i[f'Warm {c}']) for c in 'RGB')
    cool = tuple(g.op('SUBTRACT', 1.0, i[f'Cool {c}']) for c in 'RGB')
    return S, warm, cool, i['Lift Level'], i['Shadow Level'], i['Ink Threshold']


def _ionization_build(g, img, i, ext):
    amp = g.op('MAXIMUM', i['Intensity'], 0.0)
    amp01 = g.clamp01(amp)
    mix = g.clamp01(i['Mix'])
    r_in, g_in, b_in, a_in = _straight(g, img)
    if ext:
        S, warm_tint, cool_tint, lift, shadow, ink_thr = _ext_unpack(g, i)
    else:
        S, warm_tint, cool_tint, lift, shadow, ink_thr = _Px(g), (0.0, 0.48, 0.90), (0.85, 0.25, 0.0), 0.96, 0.03, 0.45

    r_w, g_w, b_w, a_w, lum, _wx, _wy, _sy, _wimg = _liquid_scan_warp(
        g, img, amp, i['Wobble'], i['Scan Shear'], i['Seed'], i['Evolution'], 'Ionization', S)

    _gx, _gy, grad_mag, dark_bev, spec_bev = _directional_relief(g, lum, i['Relief'], amp01, 'Ionization relief', S)
    bold_core, _l_wide, _sg = _stroke_scale_mask(g, lum, grad_mag, S)
    hollow_fac = g.op('MULTIPLY', g.clamp01(i['Hollow']), g.op('MULTIPLY', bold_core, amp01))

    c_rel = []
    for ch in (r_w, g_w, b_w):
        ch_h = _lerp(g, ch, lift, hollow_fac)
        ch_d = _lerp(g, ch_h, shadow, dark_bev)
        c_rel.append(g.clamp01(g.op('ADD', ch_d, g.op('MULTIPLY', spec_bev, 0.40))))

    cs = g.op('MULTIPLY', S(i['Chroma Shift']), amp)
    ink_drop = g.clamp01(g.op('MULTIPLY', g.op('SUBTRACT', ink_thr, lum), 3.6))
    not_hollow = g.op('SUBTRACT', 1.0, hollow_fac)
    flare_l, flare_r = _prism_flares(
        g, ink_drop, cs, amp01, not_hollow,
        ((0.55, 0.12, 1.0), (1.05, -0.08, 1.0)), 0.42, 'Ion flare')

    cs_tight = g.op('MULTIPLY', cs, 0.22)
    base_shifts = (cs_tight, 0.0, g.op('MULTIPLY', cs_tight, -1.0))

    sm_w = g.op('MULTIPLY', g.clamp01(i['Smear']), g.op('MULTIPLY', amp01, not_hollow))
    inv_f = g.clamp01(i['Flash Invert'])

    out_chans = []
    for idx, (ch_rel, b_shift, wt, ct) in enumerate(zip(c_rel, base_shifts, warm_tint, cool_tint)):
        pc = _shift_xy(g, ch_rel, b_shift, 0.0, f'Prism base {idx}') if b_shift != 0.0 else ch_rel
        flared = g.clamp01(g.op('MULTIPLY', g.op('MULTIPLY', pc, g.op('SUBTRACT', 1.0, g.op('MULTIPLY', flare_l, wt))),
                                g.op('SUBTRACT', 1.0, g.op('MULTIPLY', flare_r, ct))))
        t_ul = _shift_xy(g, ch_rel, g.op('MULTIPLY', cs, -1.0), g.op('MULTIPLY', cs, 0.50), f'Smear UL {idx}')
        t_hl = _shift_xy(g, ch_rel, g.op('MULTIPLY', cs, -0.55), 0.0, f'Smear HL {idx}')
        t_hr = _shift_xy(g, ch_rel, g.op('MULTIPLY', cs, 0.65), 0.0, f'Smear HR {idx}')
        echo = g.op('ADD', g.op('MULTIPLY', t_ul, 0.40),
                    g.op('ADD', g.op('MULTIPLY', t_hl, 0.35), g.op('MULTIPLY', t_hr, 0.25)))
        prism_smear = _lerp(g, flared, g.op('MINIMUM', flared, echo), sm_w)
        flashed = _lerp(g, prism_smear, g.op('SUBTRACT', 1.0, prism_smear), inv_f)
        out_chans.append(_lerp(g, (r_in, g_in, b_in)[idx], flashed, mix))

    out_a = _lerp(g, a_in, a_w, mix)
    return _premul(g, out_chans[0], out_chans[1], out_chans[2], out_a)


def ensure_ionization_group(ext=False):
    """Return the versioned ``blender2dkits.ionization`` compositor node group (v2: wide-scale nebula guard).

    ext=True: ``blender2dkits.ionization_ext``, the same maths with the look constants as inputs (`Scale`, the warm / cool
    fringe colours, `Lift Level`, `Shadow Level`, `Ink Threshold`). Its defaults are the original look; `fx.ionization` uses it
    only when one of those parameters is changed, so the original group and its renders stay as they were."""
    if ext:
        return _comp_group('blender2dkits.ionization_ext', 1, _ION_PARAMS + _ext_params(_ION_DEFAULTS),
                           lambda g, img, i: _ionization_build(g, img, i, True))
    return _comp_group('blender2dkits.ionization', 2, _ION_PARAMS, lambda g, img, i: _ionization_build(g, img, i, False))


_MOSH_PARAMS = (
    ('Intensity', 1.0, 0.0, 4.0),
    ('Chroma Shift', 13.0, -200.0, 200.0),
    ('Glass Translucent', 0.72, 0.0, 1.0),
    ('Relief', 1.2, 0.0, 4.0),
    ('Wobble', 4.0, 0.0, 200.0),
    ('Scan Shear', 4.5, 0.0, 200.0),
    ('Smear', 0.60, 0.0, 1.0),
    ('Ghost Mix', 0.32, 0.0, 1.0),
    ('Seed', 0.0, -1e6, 1e6),
    ('Evolution', 0.0, -1e6, 1e6),
    ('Mix', 1.0, 0.0, 1.0),
)


def _photomosh_build(g, img, i, ext):
    amp = g.op('MAXIMUM', i['Intensity'], 0.0)
    amp01 = g.clamp01(amp)
    mix = g.clamp01(i['Mix'])
    r_in, g_in, b_in, a_in = _straight(g, img)
    if ext:
        S, warm_tint, cool_tint, lift, shadow, ink_thr = _ext_unpack(g, i)
        smear_thr = g.op('ADD', ink_thr, 0.10)
    else:
        S, warm_tint, cool_tint, lift, shadow, ink_thr = _Px(g), (0.0, 0.54, 0.94), (0.88, 0.26, 0.0), 0.82, 0.04, 0.32
        smear_thr = 0.42

    # Layer (d): smooth liquid wave wobble + 3px horizontal scanline cracks
    r_w, g_w, b_w, a_w, lum, wob_x, wob_y, sin_y, warped_img = _liquid_scan_warp(
        g, img, amp, i['Wobble'], i['Scan Shear'], i['Seed'], i['Evolution'], 'Mosh', S)

    # Tight edge bevel gradients + 3-way scale/sharpness mask (protects grids & nebula smoke)
    gx, gy, grad_mag, dark_bev, spec_bev = _directional_relief(g, lum, i['Relief'], amp01, 'Mosh relief', S)
    bold_core, l_wide, sharp_gate = _stroke_scale_mask(g, lum, grad_mag, S)

    # Layer (a): translucent gradient-refracted crystal glass (never opaque flat white cutout)
    ref_disp = g.node('CompositorNodeDisplace', 'Mosh refract')
    core.put(g.tree, ref_disp.inputs[0], warped_img)
    core.put(g.tree, ref_disp.inputs['Displacement'], g._xyz(
        g.op('ADD', g.op('MULTIPLY', gx, 10.0), g.op('MULTIPLY', wob_x, 0.65)),
        g.op('ADD', g.op('MULTIPLY', gy, 6.0), g.op('MULTIPLY', wob_y, 0.5))))
    ref_disp.inputs['Interpolation'].default_value = 'Bilinear'
    ref_disp.inputs['Extension X'].default_value = 'Extend'
    ref_disp.inputs['Extension Y'].default_value = 'Extend'
    r_ref, g_ref, b_ref, _a_ref = _straight(g, ref_disp.outputs[0])

    glass_fac = g.op('MULTIPLY', g.clamp01(i['Glass Translucent']), g.op('MULTIPLY', bold_core, amp01))
    paper_glow = g.clamp01(g.op('ADD', g.op('ADD', lift, g.op('MULTIPLY', l_wide, 0.14)), g.op('MULTIPLY', sin_y, 0.04)))

    c_rel = []
    for ch, ch_ref in zip((r_w, g_w, b_w), (r_ref, g_ref, b_ref)):
        c_glass = _lerp(g, paper_glow, ch_ref, 0.20)
        ch_h = _lerp(g, ch, c_glass, glass_fac)
        ch_d = _lerp(g, ch_h, shadow, dark_bev)
        c_rel.append(g.clamp01(g.op('ADD', ch_d, g.op('MULTIPLY', spec_bev, 0.38))))

    # Layer (b): wide 3-band warm-amber left / cool-cyan-cobalt right prism gated to dark ink/nebula (not gray grids)
    cs = g.op('MULTIPLY', S(i['Chroma Shift']), amp)
    ink_drop = g.clamp01(g.op('MULTIPLY', g.op('SUBTRACT', ink_thr, lum), 4.5))
    not_glass = g.clamp01(g.op('SUBTRACT', 1.0, g.op('MULTIPLY', glass_fac, 1.35)))
    flare_l, flare_r = _prism_flares(
        g, ink_drop, cs, amp01, not_glass,
        ((0.35, 0.08, 0.44), (0.72, -0.06, 0.36), (1.12, 0.03, 0.22)), 0.82, 'Mosh flare')

    prism_zone = g.clamp01(g.op('ADD', g.op('MULTIPLY', g.split_color(_gauss(g, _gray(g, ink_drop), S(6.0)))[0], 1.8), bold_core))
    cs_base = g.op('MULTIPLY', cs, 0.14)
    base_shifts = (cs_base, 0.0, g.op('MULTIPLY', cs_base, -1.0))

    # Layer (c): smooth anisotropic 1D horizontal cyan/amber streak smear + subtle upper-left chromatic ghost
    sm_sigma_x = g.op('MAXIMUM', g.op('MULTIPLY', g.op('ABSOLUTE', cs), 0.60), S(0.5))
    smear_src = g.clamp01(g.op('MULTIPLY', g.op('SUBTRACT', smear_thr, lum), 3.4))
    sm_band = g.split_color(blur.gaussian(g.tree, _gray(g, smear_src), sm_sigma_x, S(0.75)))[0]
    sm_w = g.op('MULTIPLY', g.clamp01(i['Smear']), g.op('MULTIPLY', g.op('MULTIPLY', amp01, not_glass), 1.35))
    sm_l = g.clamp01(g.op('MULTIPLY', _shift_xy(g, sm_band, g.op('MULTIPLY', cs, -0.58), 0.0, 'Mosh smear L'), sm_w))
    sm_r = g.clamp01(g.op('MULTIPLY', _shift_xy(g, sm_band, g.op('MULTIPLY', cs, 0.58), 0.0, 'Mosh smear R'), sm_w))

    ghost_w = g.op('MULTIPLY', g.clamp01(i['Ghost Mix']),
                   g.op('MULTIPLY', amp01, g.op('MULTIPLY', not_glass, g.op('ADD', 0.45, g.op('MULTIPLY', sharp_gate, 0.55)))))
    ghost_dx = (-0.95, -0.82, -0.70)

    out_chans = []
    for idx, (ch_rel, b_shift, wt, ct, gdx) in enumerate(zip(c_rel, base_shifts, warm_tint, cool_tint, ghost_dx)):
        pc_shift = _shift_xy(g, ch_rel, b_shift, 0.0, f'Mosh prism {idx}') if b_shift != 0.0 else ch_rel
        pc = _lerp(g, ch_rel, pc_shift, prism_zone) if b_shift != 0.0 else ch_rel
        flared = g.clamp01(g.op('MULTIPLY', g.op('MULTIPLY', pc, g.op('SUBTRACT', 1.0, g.op('MULTIPLY', flare_l, wt))),
                                g.op('SUBTRACT', 1.0, g.op('MULTIPLY', flare_r, ct))))
        smeared = g.clamp01(g.op('MULTIPLY', g.op('MULTIPLY', flared, g.op('SUBTRACT', 1.0, g.op('MULTIPLY', sm_l, wt))),
                                 g.op('SUBTRACT', 1.0, g.op('MULTIPLY', sm_r, ct))))

        t_gh = _shift_xy(g, ch_rel, g.op('MULTIPLY', cs, gdx), g.op('MULTIPLY', cs, 0.42), f'Mosh ghost {idx}')
        ghosted = _lerp(g, smeared, g.op('MINIMUM', smeared, t_gh), ghost_w)
        out_chans.append(_lerp(g, (r_in, g_in, b_in)[idx], ghosted, mix))

    out_a = _lerp(g, a_in, a_w, mix)
    return _premul(g, out_chans[0], out_chans[1], out_chans[2], out_a)


def ensure_photomosh_group(ext=False):
    """Return the versioned ``blender2dkits.photomosh`` compositor node group. ext=True: ``blender2dkits.photomosh_ext``, the
    same maths with `Scale`, the warm / cool fringe colours, `Lift Level` (glass brightness), `Shadow Level` and `Ink Threshold`
    as inputs (defaults = the original look; `fx.photomosh` uses it only when one of them is changed)."""
    if ext:
        return _comp_group('blender2dkits.photomosh_ext', 1, _MOSH_PARAMS + _ext_params(_MOSH_DEFAULTS),
                           lambda g, img, i: _photomosh_build(g, img, i, True))
    return _comp_group('blender2dkits.photomosh', 1, _MOSH_PARAMS, lambda g, img, i: _photomosh_build(g, img, i, False))


def _ext_wanted(p, d):
    """True when a look parameter differs from the preset `d` (or is keyed): then the `_ext` group is needed."""
    for k, v in d.items():
        pv = p[k]
        if isinstance(v, tuple):
            if any(abs(x - y) > 1e-9 for x, y in zip(pv[:3], v[:3])):
                return True
        elif not _num(pv) or abs(pv - v) > 1e-9:
            return True
    return False


def _ext_inputs(g, n, p):
    for sock, key in _EXT_KEYS:
        core.put(g.tree, n.inputs[sock], p[key])
    for nm, key in (('Warm', 'warm_color'), ('Cool', 'cool_color')):
        for c, v in zip('RGB', p[key][:3]):
            n.inputs[f'{nm} {c}'].default_value = float(v)


def _look_factory(defaults, names):
    """Factory of ionization / photomosh: positional args by `names`, `warm_color` / `cool_color` None = the preset colour,
    `scale` 'auto' resolved against the current scene."""
    def factory(*args, **kw):
        out = dict(kw)
        out.update(zip(names, args))
        for k in ('warm_color', 'cool_color'):
            out[k] = _col(out.get(k), defaults[k])
        out['scale'] = _scale_p(out.get('scale', 1.0))
        return out
    return factory


@register('ionization', 'comp',
          [Param('intensity', 1.0, '', (0.0, 4.0), 'overall warp, emboss, prism and smear strength; 0 disables geometric/prism distortion'),
           Param('chroma_shift', 7.0, 'px', (None, None), 'directional horizontal R/B prism offset in px (+ = warm orange left, cold cyan right)'),
           Param('hollow', 0.92, '', (0.0, 1.0), 'glassy interior brightening inside thick high-contrast strokes (thin grid lines and large dark masses unaffected)'),
           Param('relief', 1.0, '', (0.0, 4.0), 'directional bevel shadow and bright specular rim strength'),
           Param('wobble', 3.5, 'px', (0.0, None), 'smooth liquid ripple displacement amplitude in px'),
           Param('scan_shear', 4.0, 'px', (0.0, None), 'fine horizontal scanline crack shear amplitude in px'),
           Param('smear', 0.45, '', (0.0, 1.0), 'horizontal directional prism smear and upper-left echo ghost mix'),
           Param('flash_invert', 0.0, '', (0.0, 1.0), 'flash-cut luminance inversion mix (0..1)'),
           Param('seed', 0.0, '', (None, None), 'noise seed selecting wave and scan-shear pattern'),
           Param('evolution', 0.0, 'deg', (None, None), 'noise phase evolution in degrees (key it to animate)'),
           Param('mix', 1.0, '', (0.0, 1.0), 'effect mix (0 = off, 1 = full)'),
           Param('warm_color', _ION_DEFAULTS['warm_color'], '', (None, None), 'colour of the left (warm) fringe / flare (static); '
                 'default orange. The group absorbs 1 - colour per channel', keyable=False, type='color'),
           Param('cool_color', _ION_DEFAULTS['cool_color'], '', (None, None), 'colour of the right (cool) fringe / flare (static); '
                 'default cyan', keyable=False, type='color'),
           Param('lift_level', 0.96, '', (0.0, 1.0), 'brightness the hollowed stroke interiors are lifted to (0.96 = near white). '
                 'On a dark picture lower it so the glass is not a white hole'),
           Param('shadow_level', 0.03, '', (0.0, 1.0), 'brightness of the dark relief wall (0.03 = near black)'),
           Param('ink_threshold', 0.45, '', (0.0, 1.0), 'luma below which a pixel counts as ink and throws the prism flares: '
                 'ink = clamp((ink_threshold - L) * 3.6)'),
           Param('scale', 1.0, '', (0.01, 100.0), "px multiplier for every px value and constant (wave periods, shear band, "
                 "blur sigmas, shifts, chroma_shift, wobble, scan_shear); 'auto' = max(W, H) / 1920")],
          'Optical glass relief emboss, multi-scale thick-stroke hollowing, liquid wobble, horizontal scan shear and warm-orange/cold-cyan prism smear (`blender2dkits.ionization` group; '
          'a changed warm_color / cool_color / lift_level / shadow_level / ink_threshold / scale uses `blender2dkits.ionization_ext`, same maths with those as inputs).',
          factory=_look_factory(_ION_DEFAULTS, ('intensity', 'chroma_shift', 'hollow', 'relief', 'wobble', 'scan_shear', 'smear', 'flash_invert', 'seed', 'evolution', 'mix', 'warm_color', 'cool_color', 'lift_level', 'shadow_level', 'ink_threshold', 'scale')))
def _ionization_fx(g, img, p, ctx):
    if _static_zero(p['mix']) or (_static_zero(p['intensity']) and _static_zero(p['flash_invert'])):
        return img
    n = g.node('CompositorNodeGroup', 'Ionization')
    ext = _ext_wanted(p, _ION_DEFAULTS)
    n.node_tree = ensure_ionization_group(ext)
    core.put(g.tree, n.inputs['Image'], img)
    if ext:
        _ext_inputs(g, n, p)
    for key, sock in (('intensity', 'Intensity'), ('chroma_shift', 'Chroma Shift'), ('hollow', 'Hollow'),
                      ('relief', 'Relief'), ('wobble', 'Wobble'), ('scan_shear', 'Scan Shear'),
                      ('smear', 'Smear'), ('flash_invert', 'Flash Invert'), ('seed', 'Seed'),
                      ('evolution', 'Evolution'), ('mix', 'Mix')):
        core.put(g.tree, n.inputs[sock], p[key])
    return n.outputs['Image']


@register('photomosh', 'comp',
          [Param('intensity', 1.0, '', (0.0, 4.0), 'overall refraction, prism, smear, wobble and ghost strength; 0 disables all distortion'),
           Param('chroma_shift', 13.0, 'px', (None, None), 'wide warm-amber left / cool-cyan-cobalt right rainbow dispersion distance in px'),
           Param('glass_translucent', 0.72, '', (0.0, 1.0), 'translucent gradient-refracted crystal fill inside isolated bold strokes (keeps thin grids and wide dark clouds intact)'),
           Param('relief', 1.2, '', (0.0, 4.0), 'directional refractive shadow wall and bright specular bevel rim strength'),
           Param('wobble', 4.0, 'px', (0.0, None), 'smooth liquid wave displacement amplitude in px'),
           Param('scan_shear', 4.5, 'px', (0.0, None), 'intermittent 3px horizontal scanline shear amplitude in px'),
           Param('smear', 0.60, '', (0.0, 1.0), 'asymmetric directional horizontal color smear mix'),
           Param('ghost_mix', 0.32, '', (0.0, 1.0), 'upper-left chromatic double-echo ghost mix'),
           Param('seed', 0.0, '', (None, None), 'noise seed selecting wave and scan-shear pattern'),
           Param('evolution', 0.0, 'deg', (None, None), 'noise phase evolution in degrees (key it to animate)'),
           Param('mix', 1.0, '', (0.0, 1.0), 'effect mix (0 = off, 1 = full)'),
           Param('warm_color', _MOSH_DEFAULTS['warm_color'], '', (None, None), 'colour of the left (warm) prism bands and smear '
                 '(static); default amber. The group absorbs 1 - colour per channel', keyable=False, type='color'),
           Param('cool_color', _MOSH_DEFAULTS['cool_color'], '', (None, None), 'colour of the right (cool) prism bands and smear '
                 '(static); default cyan-cobalt', keyable=False, type='color'),
           Param('lift_level', 0.82, '', (0.0, 1.0), 'base brightness of the glass fill inside the isolated strokes '
                 '(paper_glow = lift_level + 0.14 L_wide + 0.04 sin)'),
           Param('shadow_level', 0.04, '', (0.0, 1.0), 'brightness of the dark relief wall (0.04 = near black)'),
           Param('ink_threshold', 0.32, '', (0.0, 1.0), 'luma below which a pixel counts as ink and throws prism flares '
                 '(smear threshold = this + 0.10)'),
           Param('scale', 1.0, '', (0.01, 100.0), "px multiplier for every px value and constant (wave periods, shear band, "
                 "blur sigmas, shifts, chroma_shift, wobble, scan_shear); 'auto' = max(W, H) / 1920")],
          'Optical photomosh stack combining liquid/scan warp, translucent gradient-refracted glass relief, wide 3-layer warm/cool rainbow prism, horizontal color smear and diagonal ghost (`blender2dkits.photomosh` group; '
          'a changed warm_color / cool_color / lift_level / shadow_level / ink_threshold / scale uses `blender2dkits.photomosh_ext`).',
          factory=_look_factory(_MOSH_DEFAULTS, ('intensity', 'chroma_shift', 'glass_translucent', 'relief', 'wobble', 'scan_shear', 'smear', 'ghost_mix', 'seed', 'evolution', 'mix', 'warm_color', 'cool_color', 'lift_level', 'shadow_level', 'ink_threshold', 'scale')))
def _photomosh_fx(g, img, p, ctx):
    if _static_zero(p['mix']) or _static_zero(p['intensity']):
        return img
    n = g.node('CompositorNodeGroup', 'Photomosh')
    ext = _ext_wanted(p, _MOSH_DEFAULTS)
    n.node_tree = ensure_photomosh_group(ext)
    core.put(g.tree, n.inputs['Image'], img)
    if ext:
        _ext_inputs(g, n, p)
    for key, sock in (('intensity', 'Intensity'), ('chroma_shift', 'Chroma Shift'),
                      ('glass_translucent', 'Glass Translucent'), ('relief', 'Relief'), ('wobble', 'Wobble'),
                      ('scan_shear', 'Scan Shear'), ('smear', 'Smear'), ('ghost_mix', 'Ghost Mix'),
                      ('seed', 'Seed'), ('evolution', 'Evolution'), ('mix', 'Mix')):
        core.put(g.tree, n.inputs[sock], p[key])
    return n.outputs['Image']


# ---------------------------------------------------------------- motion_tile, kaleida, emboss: shared helpers

_SQRT3 = math.sqrt(3.0)


def _pingpong(a, b):
    """Blender Math 'PINGPONG' in Python: `a` folded into 0..b, mirrored at every multiple of b."""
    if not b:
        return 0.0
    t = (a - b) / (b * 2.0)
    return abs((t - math.floor(t)) * b * 2.0 - b)


_FOLD_MORE = {'FLOOR': lambda a: float(math.floor(a)), 'ROUND': lambda a: float(math.floor(a + 0.5)),
              'MODULO': lambda a, b: math.fmod(a, b) if b else 0.0,
              'FLOORED_MODULO': lambda a, b: a - math.floor(a / b) * b if b else 0.0,
              'PINGPONG': _pingpong}


def _op(g, kind, a, b=None):
    """`_Ar` plus the folds above (FLOOR, ROUND, MODULO = C fmod, FLOORED_MODULO, PINGPONG, as Blender's Math node)."""
    if kind in _FOLD_MORE and _num(a) and (b is None or _num(b)):
        return float(_FOLD_MORE[kind](a) if b is None else _FOLD_MORE[kind](a, b))
    return _Ar(g)(kind, a, b)


def _is(v, x):
    return _num(v) and abs(v - x) < 1e-9


def _hyp(ar, x, y):
    return ar('SQRT', ar.add(ar.mul(x, x), ar.mul(y, y)))


# ---------------------------------------------------------------- motion_tile

def _motion_tile_factory(center=None, tile_width=100.0, tile_height=100.0, output_width=100.0, output_height=100.0,
                         mirror_edges=False, phase=0.0, horizontal_phase_shift=False, box=None, **kw):
    if box is None:
        W, H = _frame_size()
        bx = by = bw = bh = 0.0
        c0 = (W / 2.0, H / 2.0)
    else:
        try:
            bx, by, bw, bh = (float(v) for v in box)
        except (TypeError, ValueError):
            raise ValueError(f'box must be (x, y, w, h) frame px (got {box!r})') from None
        if not (bw > 0 and bh > 0):
            raise ValueError(f'box width and height must be > 0 (got {box!r})')
        c0 = (bx + bw / 2.0, by + bh / 2.0)
    cx, cy = c0 if center is None else _pair(center, 'center')
    return dict(dict(center_x=cx, center_y=cy, tile_width=tile_width, tile_height=tile_height, output_width=output_width,
                     output_height=output_height, mirror_edges=_bool01(mirror_edges), phase=phase,
                     horizontal_phase_shift=_bool01(horizontal_phase_shift), box_x=bx, box_y=by, box_w=bw, box_h=bh), **kw)


@register('motion_tile', 'comp',
          [Param('center_x', 960.0, 'px', (None, None), 'AE Tile Center x, frame px (default the centre of the box); key it to '
                 'slide the tiles (they wrap, no gap)'),
           Param('center_y', 540.0, 'px', (None, None), 'AE Tile Center y, frame px, y down'),
           Param('tile_width', 100.0, '%', (0.0, 100.0), 'AE Tile Width %: one tile = tile_width / 100 * box width (at least 1 px)'),
           Param('tile_height', 100.0, '%', (0.0, 100.0), 'AE Tile Height %: one tile = tile_height / 100 * box height'),
           Param('output_width', 100.0, '%', (0.0, None), 'AE Output Width %: the drawn area is output_width / 100 * box width, '
                 'centred on the box; > 100 also fills around the box (up to the frame edge), < 100 crops'),
           Param('output_height', 100.0, '%', (0.0, None), 'AE Output Height %'),
           Param('mirror_edges', 0, '', (0, 1), 'AE Mirror Edges: 1 = every other tile is flipped, so neighbouring tiles meet '
                 'without a seam', keyable=False, type='int'),
           Param('phase', 0.0, 'deg', (None, None), 'AE Phase: every other column (every other row with '
                 'horizontal_phase_shift) slides by fmod(phase / 360, 1) of a tile; 180 = a brick pattern'),
           Param('horizontal_phase_shift', 0, '', (0, 1), 'AE Horizontal Phase Shift: 0 = the odd columns slide down, '
                 '1 = the odd rows slide right', keyable=False, type='int'),
           Param('box_x', 0.0, 'px', (None, None), 'left of the box that is tiled (AE: the layer bounds), static', keyable=False),
           Param('box_y', 0.0, 'px', (None, None), 'top of the box, static', keyable=False),
           Param('box_w', 0.0, 'px', (0.0, None), 'box width, static; 0 = the whole frame', keyable=False),
           Param('box_h', 0.0, 'px', (0.0, None), 'box height, static; 0 = the whole frame', keyable=False)],
          'AE Motion Tile as one Map UV warp: the box (default the frame; AE: the layer) is scaled into a tile of tile_width % x '
          'tile_height % of the box, centred on center, and repeated (mirror_edges: every other tile flipped, Ping-Pong); the '
          'odd columns (rows with horizontal_phase_shift) are slid by fmod(phase / 360, 1) of a tile; only the output area '
          '(output_width % x output_height % of the box, centred on the box) is drawn. Bilinear. The comp stage works on the '
          'frame: output > 100 % fills around the layer up to the frame edge, never beyond it (for a larger canvas: '
          "comp.precomp(..., size=, mode='render')). fx.motion_tile(center=None, tile_width=100, tile_height=100, "
          'output_width=100, output_height=100, mirror_edges=False, phase=0, horizontal_phase_shift=False, box=None).',
          factory=_motion_tile_factory)
def _motion_tile_fx(g, img, p, ctx):
    W, H = float(ctx.width), float(ctx.height)
    if p['box_w'] > 0 and p['box_h'] > 0:
        bx, by, bw, bh = float(p['box_x']), float(p['box_y']), float(p['box_w']), float(p['box_h'])
    else:
        bx, by, bw, bh = 0.0, 0.0, W, H
    cx, cy, ph = p['center_x'], p['center_y'], p['phase']
    no_phase = _num(ph) and math.fmod(ph / 360.0, 1.0) == 0.0
    if ((bx, by, bw, bh) == (0.0, 0.0, W, H) and _is(p['tile_width'], 100.0) and _is(p['tile_height'], 100.0) and no_phase
            and _is(cx, W / 2.0) and _is(cy, H / 2.0) and _num(p['output_width']) and p['output_width'] >= 100.0
            and _num(p['output_height']) and p['output_height'] >= 100.0):
        return img                                        # one tile = the frame, nothing cropped: the layer as it is
    ar = _Ar(g)
    X, Y = _screen_xy(g, img, H)
    tw = ar('MAXIMUM', ar.mul(ar.clamp(p['tile_width'], 0.0, 100.0), bw / 100.0), 1.0)
    th = ar('MAXIMUM', ar.mul(ar.clamp(p['tile_height'], 0.0, 100.0), bh / 100.0), 1.0)
    tx, ty = ar.sub(cx, ar.mul(tw, 0.5)), ar.sub(cy, ar.mul(th, 0.5))     # corner of the main tile
    qx, qy = X, Y
    if not no_phase:
        frac = _op(g, 'MODULO', ar.mul(ph, 1.0 / 360.0), 1.0)
        rows = bool(p['horizontal_phase_shift'])
        k = ar.div(ar.sub(Y, ty), ar.mul(th, 2.0)) if rows else ar.div(ar.sub(X, tx), ar.mul(tw, 2.0))
        odd = ar.sub(1.0, ar('LESS_THAN', ar('FRACT', k), 0.5))   # 1 in every other column (row), from the main tile on
        d = ar.mul(odd, ar.mul(tw if rows else th, frac))
        if rows:
            qx = ar.sub(X, d)
        else:
            qy = ar.sub(Y, d)
    u, v = ar.div(ar.sub(qx, tx), tw), ar.div(ar.sub(qy, ty), th)          # position in tiles from the main tile's corner
    if p['mirror_edges']:
        fu, fv = _op(g, 'PINGPONG', u, 1.0), _op(g, 'PINGPONG', v, 1.0)
    else:
        fu, fv = ar('FRACT', u), ar('FRACT', v)
    sx = ar.clamp(ar.add(bx, ar.mul(fu, bw)), bx + 0.5, bx + bw - 0.5)       # inside the box: no bleed at the seams
    sy = ar.clamp(ar.add(by, ar.mul(fv, bh)), by + 0.5, by + bh - 0.5)

    def cover(Z, b0, bs, pct, lim):                       # pixel coverage of the output span along one axis
        if _num(pct):
            half = pct * 0.005 * bs
            lo, hi = b0 + bs / 2.0 - half, b0 + bs / 2.0 + half
            if lo <= 0.0 and hi >= lim:
                return 1.0
        else:
            half = ar.mul(pct, 0.005 * bs)
            lo, hi = ar.sub(b0 + bs / 2.0, half), ar.add(b0 + bs / 2.0, half)
        return g.clamp01(ar.add(ar('MINIMUM', ar.sub(Z, lo), ar.sub(hi, Z)), 0.5))
    mask = ar.mul(cover(X, bx, bw, p['output_width'], W), cover(Y, by, bh, p['output_height'], H))
    return _map_uv(g, img, sx, sy, W, H, mask, 'Motion tile (Map UV)', 0)


# ---------------------------------------------------------------- kaleida

_KALEIDA = {'flower': 0, 'starlish': 1, 'square': 2, 'diamond': 3, 'wheel': 4, 'mirror': 5}


def _kaleida_factory(center=None, size=100.0, mirroring='flower', rotation=0.0, edge='clip', **kw):
    if center is None:
        W, H = _frame_size()
        center = (W / 2.0, H / 2.0)
    cx, cy = _pair(center, 'center')
    return dict(dict(center_x=cx, center_y=cy, size=size, mirroring=_enum(_KALEIDA, 'mirroring')(mirroring),
                     rotation=rotation, edge=fx.edge_mode(edge)), **kw)


def _fold_triangle(g, x, y, s):
    """(x, y) relative to the centre -> the same point of the equilateral triangle U = (0, 0), (s, 0), (s / 2, s sqrt3 / 2)
    (y down) under the reflections in U's three sides (wallpaper group p3m1). 1. the nearest 3-fold centre equivalent to
    the origin (a triangular lattice of spacing s sqrt3 = two rectangular grids 3s x 2h, the second shifted by (1.5 s, h));
    2. the angle around it folded into 0..60 deg (the six triangles around a centre, a mirror every 60 deg)."""
    ar = _Ar(g)
    h = ar.mul(s, _SQRT3 / 2.0)
    per_x, per_y = ar.mul(s, 3.0), ar.mul(h, 2.0)

    def near(x0, y0):
        qx = ar.sub(x0, ar.mul(_op(g, 'ROUND', ar.div(x0, per_x)), per_x))
        qy = ar.sub(y0, ar.mul(_op(g, 'ROUND', ar.div(y0, per_y)), per_y))
        return qx, qy, ar.add(ar.mul(qx, qx), ar.mul(qy, qy))
    ax, ay, ad = near(x, y)
    bx, by, bd = near(ar.sub(x, ar.mul(s, 1.5)), ar.sub(y, h))
    first = ar('LESS_THAN', ad, bd)
    qx, qy = _lerp(g, bx, ax, first), _lerp(g, by, ay, first)
    phi = _op(g, 'PINGPONG', ar('ARCTAN2', qy, qx), math.pi / 3.0)
    r = _hyp(ar, qx, qy)
    return ar.mul(r, ar('COSINE', phi)), ar.mul(r, ar('SINE', phi))


def _fold_star(g, x, y, s):
    """p3m1 fold, then the D3 fold around the centroid G of U (its altitudes are mirrors too: group p6m). The result lies
    in the 30-60-90 triangle (0, 0), (s / 2, 0), G, i.e. the wedge -150..-90 deg seen from G."""
    ar = _Ar(g)
    x, y = _fold_triangle(g, x, y, s)
    gx, gy = ar.mul(s, 0.5), ar.mul(s, _SQRT3 / 6.0)
    qx, qy = ar.sub(x, gx), ar.sub(y, gy)
    a0 = -5.0 * math.pi / 6.0
    phi = ar.add(_op(g, 'PINGPONG', ar.sub(ar('ARCTAN2', qy, qx), a0), math.pi / 3.0), a0)
    r = _hyp(ar, qx, qy)
    return ar.add(gx, ar.mul(r, ar('COSINE', phi))), ar.add(gy, ar.mul(r, ar('SINE', phi)))


def _fold_square(g, x, y, s):
    """Reflections in the lines x = k s, y = k s and the diagonal (p4m): -> the triangle (0, 0), (s, 0), (s, s)."""
    ar = _Ar(g)
    a, b = _op(g, 'PINGPONG', x, s), _op(g, 'PINGPONG', y, s)
    return ar('MAXIMUM', a, b), ar('MINIMUM', a, b)


@register('kaleida', 'comp',
          [Param('center_x', 960.0, 'px', (None, None), 'CC Kaleida Center x, frame px (default the frame centre): the point the '
                 'mirrors meet at and the picture is sampled around'),
           Param('center_y', 540.0, 'px', (None, None), 'Center y, frame px, y down'),
           Param('size', 100.0, 'px', (1.0, None), 'CC Kaleida Size: side of the mirror triangle / square, px (wheel: width of '
                 'one mirrored ring)'),
           Param('mirroring', 0, '', (0, 5), "Mirroring: 0 'flower' (equilateral triangle, 3 mirrors: 6-fold flowers), "
                 "1 'starlish' (30-60-90 triangle: 12-fold stars), 2 'square' (45-45-90 triangle: square kaleidoscope), "
                 "3 'diamond' (the square one turned 45 deg), 4 'wheel' (12 wedges round the centre, mirrored rings of size "
                 "px), 5 'mirror' (four-way mirror of a size x size square)", keyable=False, type='int'),
           Param('rotation', 0.0, 'deg', (None, None), 'CC Kaleida Rotation: turns the picture under the fixed mirrors, '
                 'degrees clockwise'),
           fx.edge_param(0)],
          'CC Kaleida look-alike as one Map UV warp: the offset p - c is folded by the mirrors of the chosen pattern into one '
          'base cell f (a reflection group: flower p3m1, starlish p6m, square / diamond p4m, mirror pmm; wheel = 12 angular '
          'mirrors and mirrored rings), then the pixel shows the source at c + R(-rotation) f (inside the base cell, at '
          'rotation 0, the picture is untouched). Bilinear. The pattern geometry is ours; CC Kaleida\'s own styles are not '
          'published. fx.kaleida(center=None, size=100, mirroring="flower", rotation=0, edge="clip").',
          factory=_kaleida_factory)
def _kaleida_fx(g, img, p, ctx):
    W, H = float(ctx.width), float(ctx.height)
    ar = _Ar(g)
    X, Y = _screen_xy(g, img, H)
    cx, cy = p['center_x'], p['center_y']
    s = ar('MAXIMUM', p['size'], 1.0)
    dx, dy = ar.sub(X, cx), ar.sub(Y, cy)
    mode = int(p['mirroring'])
    if mode == 0:
        fx_, fy_ = _fold_triangle(g, dx, dy, s)
    elif mode == 1:
        fx_, fy_ = _fold_star(g, dx, dy, s)
    elif mode == 2:
        fx_, fy_ = _fold_square(g, dx, dy, s)
    elif mode == 3:                                       # lattice axes e1 = (1, 1) / sqrt2, e2 = (-1, 1) / sqrt2
        k = math.sqrt(0.5)
        a, b = _fold_square(g, ar.mul(ar.add(dx, dy), k), ar.mul(ar.sub(dy, dx), k), s)
        fx_, fy_ = ar.mul(ar.sub(a, b), k), ar.mul(ar.add(a, b), k)
    elif mode == 4:
        phi = _op(g, 'PINGPONG', ar('ARCTAN2', dy, dx), 2.0 * math.pi / KALEIDA_WHEEL_SEGMENTS)
        r = _op(g, 'PINGPONG', _hyp(ar, dx, dy), s)
        fx_, fy_ = ar.mul(r, ar('COSINE', phi)), ar.mul(r, ar('SINE', phi))
    else:
        fx_, fy_ = _op(g, 'PINGPONG', dx, s), _op(g, 'PINGPONG', dy, s)
    rot = p['rotation']
    if _is(rot, 0.0):
        sx, sy = ar.add(cx, fx_), ar.add(cy, fy_)
    else:
        rad = ar.mul(rot, math.pi / 180.0)
        cs, sn = ar('COSINE', rad), ar('SINE', rad)
        sx = ar.add(cx, ar.add(ar.mul(fx_, cs), ar.mul(fy_, sn)))
        sy = ar.add(cy, ar.sub(ar.mul(fy_, cs), ar.mul(fx_, sn)))
    return _map_uv(g, img, sx, sy, W, H, 1.0, 'Kaleida (Map UV)', p['edge'])


# ---------------------------------------------------------------- emboss

@register('emboss', 'comp',
          [Param('direction', 45.0, 'deg', (None, None), 'AE Direction: where the light comes from, degrees clockwise from up '
                 '(45 = upper right, the AE default)'),
           Param('relief', 1.0, 'px', (0.0, None), 'AE Relief, px: the height is read relief px toward and away from the light, '
                 'so a hard edge gives a lit (or shaded) band about 2 * relief px wide; 0 = flat grey'),
           Param('contrast', 100.0, '%', (0.0, None), 'AE Contrast %: grey = 0.5 + EMBOSS_GAIN * contrast / 100 * height '
                 'difference (100 = a full black-white step reaches pure white / black)'),
           Param('blend', 0.0, '%', (0.0, 100.0), 'AE Blend With Original %: lerp(emboss, original, blend / 100)')],
          'AE Emboss: height h = Rec.709 luma of the premultiplied colour (transparent = 0); l = (sin direction, -cos '
          'direction) points to the light (y down); two Translate nodes (bilinear, Extend) read h(p - relief l) and h(p + '
          'relief l); grey e = clamp(0.5 + EMBOSS_GAIN * contrast / 100 * (h(p - relief l) - h(p + relief l))), so slopes '
          'facing the light are bright, facing away dark, flat areas 50 % grey; colour = lerp(e, original, blend / 100), '
          'alpha unchanged. A 2-tap directional convolution whose direction and distance can be keyed (the Filter node\'s '
          "'Shadow' kernel is a fixed 3 x 3 in one direction).")
def _emboss_fx(g, img, p, ctx):
    bl = p['blend']
    if _num(bl) and bl >= 100.0:
        return img
    ar = _Ar(g)
    r, gg, b, a = g.split_color(img)
    zero = g.op('MULTIPLY', a, 0.0)
    rel = p['relief']
    if _static_zero(rel) or _static_zero(p['contrast']):
        e = 0.5
    else:
        h = g.op('ADD', g.op('ADD', g.op('MULTIPLY', r, 0.2126), g.op('MULTIPLY', gg, 0.7152)), g.op('MULTIPLY', b, 0.0722))
        rad = ar.mul(p['direction'], math.pi / 180.0)
        ox, oy = ar.mul(rel, ar('SINE', rad)), ar.mul(rel, ar.mul(ar('COSINE', rad), -1.0))
        toward = _shift(g, h, zero, ox, oy, 'Extend', 'Emboss: h(p - relief l)')     # content moved toward the light
        away = _shift(g, h, zero, ar.mul(ox, -1.0), ar.mul(oy, -1.0), 'Extend', 'Emboss: h(p + relief l)')
        k = ar.mul(p['contrast'], EMBOSS_GAIN / 100.0)
        e = g.clamp01(g.op('ADD', 0.5, g.op('MULTIPLY', g.op('SUBTRACT', toward, away), k)))
    ea = g.op('MULTIPLY', a, e)
    f = ar.mul(bl, 0.01)
    return g.join_color(*(_lerp(g, ea, ch, f) for ch in (r, gg, b)), a)
