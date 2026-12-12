"""blender2dkits.core - layered 2D scenes in Blender 5.3 (headless, scripted).

Pixel space: origin top left of the full frame, x right, y down. 1 px = 0.01 Blender units (BU), orthographic camera.
Layers are emission planes whose colour values are CSS sRGB code values; blending happens on those values and the
compositor decodes once at the end so the Standard view transform gives the same code values back.

Everything outside `render`/`save`/`mae` only builds datablocks. `finalize()` (called by render/save) builds the
compositor from the layers' custom properties, so a layer is just an object with ``k2d_*`` properties:
``k2d_z`` (stack order), ``k2d_blend``, ``k2d_blur`` / ``k2d_soft`` (optional per-layer blur), ``k2d_pixelate`` (optional
cell size ``[cx, cy]``), ``k2d_origin`` (px
offset used by `key_position`), ``k2d_kind`` (optional, written by layer modules such as text), ``k2d_pass_*``
(collections made by `finalize`). Groups (precomps) are empties with ``k2d_kind = 'group'``; their members carry
``k2d_group`` (the group's name) and are parented to it (through their pivot empty when `anim.rig` made one:
group empty -> pivot -> layer; pivots carry no ``k2d_z`` so they are never layers). Matte links live on the target (``k2d_matte*``) and animated
blur / group opacity on custom properties (``k2d_blur_sigma``, ``k2d_opacity``) that drivers feed into the compositor. Other modules keep their own source parameters under their own prefix
(text uses ``k2d_text_*``). Any module can register its objects with `register_layer`.
"""
from __future__ import annotations

import json
import math
import numbers
import os
import re
import sys
import warnings
from pathlib import Path

import bpy
from mathutils import Matrix

from . import blur as _blur
from ._compat import comp_tree, new_material

S = 0.01            # BU per pixel
LAYER_DZ = 0.01     # BU per z unit (z is in "layer index" units; keep 0 <= z < 899)
LETTERBOX_Z = 900   # z of the letterbox bars (above every layer)
BLENDS = ('normal', 'multiply', 'screen', 'overlay', 'darken', 'lighten', 'color-dodge', 'color-burn', 'hard-light',
          'soft-light', 'difference', 'exclusion', 'hue', 'saturation', 'color', 'luminosity',   # the 16 CSS mix-blend-modes
          'add')   # + additive (AE Add / Linear Dodge, CSS plus-lighter): min(1, backdrop + source)
_BLEND_ALIASES = {'linear-dodge': 'add', 'plus-lighter': 'add', 'plus': 'add'}


def norm_blend(blend):
    """Canonical blend name (one of BLENDS, hyphenated). Case-insensitive; underscores count as hyphens, so the old
    spelling ``'soft_light'`` (and e.g. ``'color_burn'``) keeps working. Raises ValueError for anything else."""
    name = str(blend).strip().lower().replace('_', '-')
    name = _BLEND_ALIASES.get(name, name)
    if name not in BLENDS:
        raise ValueError(f'blend must be one of {BLENDS} (got {blend!r}; "soft_light" is accepted as "soft-light")')
    return name


__all__ = [
    'new_scene', 'image_layer', 'color_layer', 'gradient_layer', 'poly_layer', 'Layer', 'Graph', 'LayerMaterial',
    'rgba', 'put', 'key', 'set_interpolation', 'visible', 'key_position', 'key_opacity', 'finalize', 'render', 'save',
    'mae', 'load_image', 'register_layer', 'set_blur', 'layer_blur', 'norm_blend', 'BLENDS', 'ensure_blend_group', 'set_pixelate', 'layer_pixelate',
    'as_object', 'ensure_fcurve', 'Group', 'group', 'matte', 'clear_matte', 'key_blur', 'clear_key_blur',
    'ring_layer', 'line_layer', 'key_ring', 'key_line', 'key_table', 'show', 'resolve_collection',
    'ensure_ring_group', 'ensure_line_group', 'ensure_aa_box_group',
    'shader_layer', 'pixel_xy', 'pixels', 'data_image', 'data_array', 'texel_uv',
    'frame_list', 'write_png', 'array_png', 'fit_box', 'FITS', 'FIT_ALIASES', 'NAMED_COLORS',
]


def frame_list(frames, scene):
    """Normalize an integer, inclusive pair, iterable or full scene range to ordered frame numbers."""
    if frames is None:
        return list(range(scene.frame_start, scene.frame_end + 1))
    if isinstance(frames, int):
        return [frames]
    if isinstance(frames, tuple) and len(frames) == 2:
        return list(range(int(frames[0]), int(frames[1]) + 1))
    out = sorted({int(f) for f in frames})
    if not out:
        raise ValueError('frames is empty')
    return out


# ---------------------------------------------------------------- colours / small helpers

def rgba(color, alpha=1.0):
    """Colour -> (r, g, b, a) floats holding CSS sRGB code values (0..1).

    Accepts (all case-insensitive, surrounding spaces ignored):
      '#rgb', '#rgba', '#rrggbb', '#rrggbbaa' (and the bare 6 digits 'rrggbb' this function always took);
      'rgb(r, g, b)' / 'rgba(r, g, b, a)' and the space syntax 'rgb(r g b / a)': r g b are numbers 0..255 or percentages,
      a is a number 0..1 or a percentage; out-of-range values are clamped, as CSS does; the keyword ``none`` counts as 0;
      'hsl(h, s, l)' / 'hsla(h, s, l, a)' / 'hsl(h s l / a)': h a number of degrees or with deg / rad / grad / turn (any
      value, wraps), s and l percentages (a bare number counts as percent), clamped to 0..100 %;
      'transparent' (0, 0, 0, 0); one of the 148 CSS named colours ('red', 'rebeccapurple', 'grey', ...);
      'color(xyz-d65 x y z)' (converted to sRGB code values); an (r, g, b[, a]) tuple / list of code values 0..1.
    Channel values are not rounded to 8 bit ('rgb(128, 0, 0)' gives 128 / 255). An alpha the colour itself carries
    ('#ff000080', 'rgba(...)', 'transparent', a 4-tuple) wins; otherwise `alpha` is used. Anything else raises ValueError."""
    if isinstance(color, (tuple, list)) or (hasattr(color, '__len__') and hasattr(color, 'dtype')):
        c = tuple(float(v) for v in color)
        return c[:3] + ((c[3],) if len(c) > 3 else (alpha,))
    if not isinstance(color, str):
        raise ValueError(f'unrecognised colour {color!r} (a CSS colour string or an (r, g, b[, a]) tuple)')
    if color.startswith('color(xyz-d65 '):
        x, y, z = map(float, color[14:-1].split())
        lin = (3.24097 * x - 1.53738 * y - .49861 * z, -.96924 * x + 1.87597 * y + .04156 * z,
               .05563 * x - .20398 * y + 1.05697 * z)

        def enc(v):
            v = max(0.0, min(1.0, v))
            return 12.92 * v if v <= .0031308 else 1.055 * v ** (1 / 2.4) - .055
        return tuple(map(enc, lin)) + (alpha,)
    rgb_a = _css_color(color)
    return rgb_a[:3] + ((rgb_a[3],) if rgb_a[3] is not None else (alpha,))


NAMED_COLORS = {
    'aliceblue': 0xf0f8ff, 'antiquewhite': 0xfaebd7, 'aqua': 0x00ffff, 'aquamarine': 0x7fffd4, 'azure': 0xf0ffff,
    'beige': 0xf5f5dc, 'bisque': 0xffe4c4, 'black': 0x000000, 'blanchedalmond': 0xffebcd, 'blue': 0x0000ff,
    'blueviolet': 0x8a2be2, 'brown': 0xa52a2a, 'burlywood': 0xdeb887, 'cadetblue': 0x5f9ea0, 'chartreuse': 0x7fff00,
    'chocolate': 0xd2691e, 'coral': 0xff7f50, 'cornflowerblue': 0x6495ed, 'cornsilk': 0xfff8dc, 'crimson': 0xdc143c,
    'cyan': 0x00ffff, 'darkblue': 0x00008b, 'darkcyan': 0x008b8b, 'darkgoldenrod': 0xb8860b, 'darkgray': 0xa9a9a9,
    'darkgreen': 0x006400, 'darkgrey': 0xa9a9a9, 'darkkhaki': 0xbdb76b, 'darkmagenta': 0x8b008b,
    'darkolivegreen': 0x556b2f, 'darkorange': 0xff8c00, 'darkorchid': 0x9932cc, 'darkred': 0x8b0000,
    'darksalmon': 0xe9967a, 'darkseagreen': 0x8fbc8f, 'darkslateblue': 0x483d8b, 'darkslategray': 0x2f4f4f,
    'darkslategrey': 0x2f4f4f, 'darkturquoise': 0x00ced1, 'darkviolet': 0x9400d3, 'deeppink': 0xff1493,
    'deepskyblue': 0x00bfff, 'dimgray': 0x696969, 'dimgrey': 0x696969, 'dodgerblue': 0x1e90ff, 'firebrick': 0xb22222,
    'floralwhite': 0xfffaf0, 'forestgreen': 0x228b22, 'fuchsia': 0xff00ff, 'gainsboro': 0xdcdcdc,
    'ghostwhite': 0xf8f8ff, 'gold': 0xffd700, 'goldenrod': 0xdaa520, 'gray': 0x808080, 'green': 0x008000,
    'greenyellow': 0xadff2f, 'grey': 0x808080, 'honeydew': 0xf0fff0, 'hotpink': 0xff69b4, 'indianred': 0xcd5c5c,
    'indigo': 0x4b0082, 'ivory': 0xfffff0, 'khaki': 0xf0e68c, 'lavender': 0xe6e6fa, 'lavenderblush': 0xfff0f5,
    'lawngreen': 0x7cfc00, 'lemonchiffon': 0xfffacd, 'lightblue': 0xadd8e6, 'lightcoral': 0xf08080,
    'lightcyan': 0xe0ffff, 'lightgoldenrodyellow': 0xfafad2, 'lightgray': 0xd3d3d3, 'lightgreen': 0x90ee90,
    'lightgrey': 0xd3d3d3, 'lightpink': 0xffb6c1, 'lightsalmon': 0xffa07a, 'lightseagreen': 0x20b2aa,
    'lightskyblue': 0x87cefa, 'lightslategray': 0x778899, 'lightslategrey': 0x778899, 'lightsteelblue': 0xb0c4de,
    'lightyellow': 0xffffe0, 'lime': 0x00ff00, 'limegreen': 0x32cd32, 'linen': 0xfaf0e6, 'magenta': 0xff00ff,
    'maroon': 0x800000, 'mediumaquamarine': 0x66cdaa, 'mediumblue': 0x0000cd, 'mediumorchid': 0xba55d3,
    'mediumpurple': 0x9370db, 'mediumseagreen': 0x3cb371, 'mediumslateblue': 0x7b68ee, 'mediumspringgreen': 0x00fa9a,
    'mediumturquoise': 0x48d1cc, 'mediumvioletred': 0xc71585, 'midnightblue': 0x191970, 'mintcream': 0xf5fffa,
    'mistyrose': 0xffe4e1, 'moccasin': 0xffe4b5, 'navajowhite': 0xffdead, 'navy': 0x000080, 'oldlace': 0xfdf5e6,
    'olive': 0x808000, 'olivedrab': 0x6b8e23, 'orange': 0xffa500, 'orangered': 0xff4500, 'orchid': 0xda70d6,
    'palegoldenrod': 0xeee8aa, 'palegreen': 0x98fb98, 'paleturquoise': 0xafeeee, 'palevioletred': 0xdb7093,
    'papayawhip': 0xffefd5, 'peachpuff': 0xffdab9, 'peru': 0xcd853f, 'pink': 0xffc0cb, 'plum': 0xdda0dd,
    'powderblue': 0xb0e0e6, 'purple': 0x800080, 'rebeccapurple': 0x663399, 'red': 0xff0000, 'rosybrown': 0xbc8f8f,
    'royalblue': 0x4169e1, 'saddlebrown': 0x8b4513, 'salmon': 0xfa8072, 'sandybrown': 0xf4a460, 'seagreen': 0x2e8b57,
    'seashell': 0xfff5ee, 'sienna': 0xa0522d, 'silver': 0xc0c0c0, 'skyblue': 0x87ceeb, 'slateblue': 0x6a5acd,
    'slategray': 0x708090, 'slategrey': 0x708090, 'snow': 0xfffafa, 'springgreen': 0x00ff7f, 'steelblue': 0x4682b4,
    'tan': 0xd2b48c, 'teal': 0x008080, 'thistle': 0xd8bfd8, 'tomato': 0xff6347, 'turquoise': 0x40e0d0,
    'violet': 0xee82ee, 'wheat': 0xf5deb3, 'white': 0xffffff, 'whitesmoke': 0xf5f5f5, 'yellow': 0xffff00,
    'yellowgreen': 0x9acd32,
}
"""The 148 CSS named colours (CSS Color Level 4) -> 0xRRGGBB. ('transparent' is handled separately.)"""

_NUM = r'[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?'
_RE_HEX = re.compile(r'^#?([0-9a-fA-F]{3,4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$')
_RE_VAL = re.compile(rf'^({_NUM})(%)?$')
_RE_HUE = re.compile(rf'^({_NUM})(deg|grad|rad|turn)?$')
_RE_FUNC = re.compile(r'^(rgba?|hsla?)\(([^()]*)\)$')


def _css_color(text):
    """CSS colour string -> (r, g, b, a or None) code values 0..1 (a None = the string carries no alpha)."""
    t = text.strip().lower()
    err = ValueError(f'unrecognised colour {text!r} (use #rgb[a], #rrggbb[aa], rgb()/rgba(), hsl()/hsla(), a CSS colour name, '
                     f'"transparent" or an (r, g, b[, a]) tuple)')
    if t == 'transparent':
        return (0.0, 0.0, 0.0, 0.0)
    if t in NAMED_COLORS:
        v = NAMED_COLORS[t]
        return ((v >> 16 & 255) / 255, (v >> 8 & 255) / 255, (v & 255) / 255, None)
    m = _RE_HEX.match(t)
    if m and (t.startswith('#') or len(m.group(1)) == 6):          # bare digits only as 6 (the old behaviour)
        h = m.group(1)
        if len(h) in (3, 4):
            h = ''.join(c * 2 for c in h)
        v = [int(h[i:i + 2], 16) / 255 for i in range(0, len(h), 2)]
        return (v[0], v[1], v[2], v[3] if len(v) == 4 else None)
    m = _RE_FUNC.match(t)
    if not m:
        raise err
    toks = m.group(2).replace(',', ' ').replace('/', ' ').split()
    if len(toks) not in (3, 4):
        raise err

    def val(tok, full):
        """number -> value / full; percentage -> value / 100; 'none' -> 0; clamped to 0..1."""
        if tok == 'none':
            return 0.0
        mm = _RE_VAL.match(tok)
        if not mm:
            raise err
        x = float(mm.group(1)) / (100.0 if mm.group(2) else full)
        return min(1.0, max(0.0, x))
    a = val(toks[3], 1.0) if len(toks) == 4 else None
    if m.group(1).startswith('rgb'):
        return (val(toks[0], 255.0), val(toks[1], 255.0), val(toks[2], 255.0), a)
    if toks[0] == 'none':
        hue = 0.0
    else:
        mh = _RE_HUE.match(toks[0])
        if not mh:
            raise err
        hue = float(mh.group(1)) * {None: 1.0, 'deg': 1.0, 'grad': 0.9, 'rad': 180.0 / math.pi, 'turn': 360.0}[mh.group(2)]
    hue %= 360.0
    s, l = val(toks[1], 100.0), val(toks[2], 100.0)
    k = s * min(l, 1.0 - l)

    def chan(n):
        kk = (n + hue / 30.0) % 12.0
        return l - k * max(-1.0, min(kk - 3.0, 9.0 - kk, 1.0))
    return (chan(0), chan(8), chan(4), a)


def put(tree, socket, value):
    """Link a socket (NodeSocket) into `socket`, or set a plain default value."""
    if isinstance(value, bpy.types.NodeSocket):
        tree.links.new(value, socket)
    else:
        socket.default_value = value


def load_image(path):
    """Load a PNG as raw code values (Non-Color, channel-packed alpha, no sRGB decode). Reused by path."""
    img = bpy.data.images.load(str(Path(path).resolve()), check_existing=True)
    img.colorspace_settings.name = 'Non-Color'
    img.alpha_mode = 'CHANNEL_PACKED'
    return img


def texel_uv(g, img, i, j):
    """UV (vector socket) of the CENTRE of texel (i, j): i = column from the left, j = row from the top (row 0 at v = 1),
    the index order of a numpy array. `img` is a bpy Image or a (width, height) pair; `i`, `j` are numbers or float
    sockets. Feed it to a 'Closest' lookup to read that texel exactly (`Graph.texel` does both)."""
    w, h = img.size if hasattr(img, 'size') else img
    u = g.op('DIVIDE', g.op('ADD', i, 0.5), float(w)) if isinstance(i, bpy.types.NodeSocket) else (i + 0.5) / w
    v = g.op('SUBTRACT', 1.0, g.op('DIVIDE', g.op('ADD', j, 0.5), float(h))) if isinstance(j, bpy.types.NodeSocket) \
        else 1.0 - (j + 0.5) / h
    return g._xyz(u, v)


def data_image(name, array, packed=True):
    """A float32, non-colour image holding numbers, from a numpy array. Returns the bpy Image.

    `array`: (H, W) or (H, W, C) with C = 1..4, row 0 at the TOP (v = 1), like `pixels()`. Channels: C = 1 (or 2-D) fills
    R = G = B with the values and A = 1; C = 2, 3 fill R, G(, B) and leave the rest 0 with A = 1; C = 4 is RGBA as given.
    Values may be negative or above 1 and are not converted (Non-Color, alpha mode CHANNEL_PACKED); NaN / inf raise.
    `packed=True` (default) packs the image into the .blend (Blender stores it as 32-bit float OpenEXR: bit-exact through
    save + reopen, measured) and sets a fake user so it is kept even while no node uses it. `packed=False` leaves a generated
    image that does NOT survive a save. An existing image of that name and size is refilled in place (users keep it);
    one of another size is replaced. Read it back with `data_array`. Look it up exactly with `Graph.texel` /
    `Graph.tex(img, uv, interp='Closest')` + `texel_uv`, or in the compositor with `ctx.image(name)` (docs/reference/effects_2d/fx.md)."""
    import numpy as np
    a = np.asarray(array, dtype=np.float32)
    if a.ndim == 2:
        a = a[..., None]
    if a.ndim != 3 or not 1 <= a.shape[2] <= 4 or a.shape[0] < 1 or a.shape[1] < 1:
        raise ValueError('array must be (H, W) or (H, W, C) with C = 1..4')
    if not np.isfinite(a).all():
        raise ValueError('data_image: NaN / inf in the array')
    h, w, c = a.shape
    buf = np.zeros((h, w, 4), np.float32)
    buf[..., 3] = 1.0
    if c == 1:
        buf[..., :3] = a
    else:
        buf[..., :c] = a
    img = bpy.data.images.get(name)
    if img is not None and (tuple(img.size) != (w, h) or not img.is_float):
        bpy.data.images.remove(img)
        img = None
    if img is None:
        img = bpy.data.images.new(name, w, h, alpha=True, float_buffer=True, is_data=True)
    img.colorspace_settings.name = 'Non-Color'
    img.alpha_mode = 'CHANNEL_PACKED'
    img.pixels.foreach_set(np.ascontiguousarray(buf[::-1]).ravel())
    img.update()
    img.use_fake_user = True
    if packed:
        img.pack()
    return img


def data_array(img):
    """The pixels of an image (bpy Image or its name) as a float32 array (H, W, 4), row 0 at the top, no conversion: the
    inverse of `data_image`."""
    import numpy as np
    if isinstance(img, str):
        img = bpy.data.images[img]
    w, h = img.size
    a = np.empty(w * h * 4, np.float32)
    img.pixels.foreach_get(a)
    return a.reshape(h, w, 4)[::-1].copy()


# ---------------------------------------------------------------- node graph helpers

class Graph:
    """Thin node-building helper over any node tree (shader or compositor)."""

    def __init__(self, tree):
        self.tree = tree

    def node(self, kind, label=''):
        n = self.tree.nodes.new(kind)
        if label:
            n.label = label
        return n

    def glare(self, image, kind='Fog Glow', label='', **inputs):
        """Add a compositor Glare node and link its Image input. kind selects the Type menu.
        Pass Blender socket names as keywords, e.g. Quality='High', Threshold=1, Strength=0.5,
        Size=0.4. Omitted sockets keep their Blender defaults. Returns the node."""
        node = self.node('CompositorNodeGlare', label)
        put(self.tree, node.inputs['Image'], image)
        menu = node.inputs['Type']
        menu.default_value = kind.upper().replace(' ', '_') if menu.default_value.isupper() else kind
        for name, value in inputs.items():
            put(self.tree, node.inputs[name], value)
        return node

    def op(self, kind, a, b=None, label=''):
        """Scalar Math node; a/b are numbers or float sockets. Returns the output socket."""
        n = self.node('ShaderNodeMath', label)
        n.operation = kind
        put(self.tree, n.inputs[0], a)
        if b is not None:
            put(self.tree, n.inputs[1], b)
        return n.outputs[0]

    def vec(self, kind, a, b):
        n = self.node('ShaderNodeVectorMath')
        n.operation = kind
        put(self.tree, n.inputs[0], a)
        put(self.tree, n.inputs[1], b)
        return n.outputs['Value' if kind == 'DOT_PRODUCT' else 'Vector']

    def mix(self, a, b, fac, mode='MIX'):
        n = self.node('ShaderNodeMixRGB')
        n.blend_type = mode
        for s, v in zip(n.inputs, (fac, a, b)):
            put(self.tree, s, v)
        return n.outputs[0]

    def tex(self, path, uv=None, extend='EXTEND', interp='Linear'):
        """Image texture lookup; returns (colour, alpha) sockets.

        `path`: a PNG path (loaded as raw code values with `load_image`) or a bpy Image (used as is, e.g. a `data_image`).
        `interp`: 'Linear', 'Closest', 'Cubic' (the Image Texture node's own filters) or 'Exact': four Closest fetches
        and a lerp, i.e. true bilinear at the texel centres with no mip-level selection (see `docs/reference/composition/core.md`, "Exact
        bilinear lookup"). 'Exact' supports `extend` 'EXTEND', 'REPEAT' and 'CLIP' (not 'MIRROR') and needs a shader tree."""
        is_img = isinstance(path, bpy.types.Image)
        img = path if is_img else load_image(path)
        if interp == 'Exact':
            return self._tex_exact(img, uv, extend)
        n = self.node('ShaderNodeTexImage', img.name if is_img else Path(path).stem)
        n.image = img
        n.extension = extend
        n.interpolation = interp
        if uv is not None:
            put(self.tree, n.inputs[0], uv)
        return n.outputs['Color'], n.outputs['Alpha']

    def _xyz(self, x, y):
        n = self.node('ShaderNodeCombineXYZ')
        put(self.tree, n.inputs[0], x)
        put(self.tree, n.inputs[1], y)
        return n.outputs[0]

    def texel(self, img, i, j, extend='EXTEND'):
        """Exact fetch of texel (i, j) of `img` (i = column from the left, j = row from the TOP, the order of the numpy
        array given to `data_image` and returned by `pixels`); numbers or float sockets. Returns (colour, alpha)."""
        return self.tex(img, texel_uv(self, img, i, j), extend, 'Closest')

    def _tex_exact(self, img, uv, extend):
        if extend not in ('EXTEND', 'REPEAT', 'CLIP'):
            raise ValueError("interp='Exact' supports extend 'EXTEND', 'REPEAT' and 'CLIP'")
        w, h = img.size
        if uv is None:
            uv = self.node('ShaderNodeTexCoord').outputs['UV']
        sep = self.node('ShaderNodeSeparateXYZ')
        put(self.tree, sep.inputs[0], uv)
        x = self.op('SUBTRACT', self.op('MULTIPLY', sep.outputs[0], float(w)), 0.5)               # texel column, fractional
        y = self.op('SUBTRACT', self.op('MULTIPLY', self.op('SUBTRACT', 1.0, sep.outputs[1]), float(h)), 0.5)   # row from the top
        x0, y0 = self.op('FLOOR', x), self.op('FLOOR', y)
        fx, fy = self.op('SUBTRACT', x, x0), self.op('SUBTRACT', y, y0)

        def index(i, n):
            if extend == 'EXTEND':
                return self.op('MINIMUM', self.op('MAXIMUM', i, 0.0), float(n - 1))
            if extend == 'REPEAT':
                return self.op('SUBTRACT', i, self.op('MULTIPLY', self.op('FLOOR', self.op('DIVIDE', i, float(n))), float(n)))
            return i                                                                             # CLIP: outside reads transparent black

        xs = (index(x0, w), index(self.op('ADD', x0, 1.0), w))
        ys = (index(y0, h), index(self.op('ADD', y0, 1.0), h))
        fetch = {}
        for jy in (0, 1):
            for ix in (0, 1):
                n = self.node('ShaderNodeTexImage', f'{img.name} exact {ix}{jy}')
                n.image, n.interpolation, n.extension = img, 'Closest', 'CLIP' if extend == 'CLIP' else 'EXTEND'
                self.tree.links.new(texel_uv(self, (w, h), xs[ix], ys[jy]), n.inputs[0])
                fetch[ix, jy] = (n.outputs['Color'], n.outputs['Alpha'])

        def lerp_col(a, b, f):
            m = self.node('ShaderNodeMixRGB')
            m.blend_type, m.use_clamp = 'MIX', False
            for s_, v in zip(m.inputs, (f, a, b)):
                put(self.tree, s_, v)
            return m.outputs[0]

        col = lerp_col(lerp_col(fetch[0, 0][0], fetch[1, 0][0], fx), lerp_col(fetch[0, 1][0], fetch[1, 1][0], fx), fy)
        alpha = self.lerp(self.lerp(fetch[0, 0][1], fetch[1, 0][1], fx), self.lerp(fetch[0, 1][1], fetch[1, 1][1], fx), fy)
        return col, alpha

    def ramp(self, fac, stops, label='Stops'):
        """Colour ramp from [(position, colour, alpha), ...] (linear interpolation of code values)."""
        n = self.node('ShaderNodeValToRGB', label)
        r = n.color_ramp
        r.elements.remove(r.elements[1])
        for i, (at, col, alpha) in enumerate(stops):
            e = r.elements.new(at) if i else r.elements[0]
            e.position = at
            e.color = rgba(col, alpha)
        put(self.tree, n.inputs[0], fac)
        return n.outputs[0], n.outputs[1]

    def clamp01(self, x):
        """Clamp a float socket / number to 0..1 (Math node with Clamp on)."""
        n = self.node('ShaderNodeMath')
        n.operation = 'ADD'
        n.use_clamp = True
        put(self.tree, n.inputs[0], x)
        n.inputs[1].default_value = 0.0
        return n.outputs[0]

    def sqr(self, x):
        return self.op('MULTIPLY', x, x)

    def lerp(self, a, b, f):
        return self.op('ADD', a, self.op('MULTIPLY', self.op('SUBTRACT', b, a), f))

    def _is_comp(self):
        return self.tree.bl_idname == 'CompositorNodeTree'

    def split_color(self, color):
        """Separate a colour socket into float sockets: (r, g, b) in a shader tree, (r, g, b, a) in the compositor."""
        comp = self._is_comp()
        n = self.node('CompositorNodeSeparateColor' if comp else 'ShaderNodeSeparateColor')
        put(self.tree, n.inputs[0], color)
        return tuple(n.outputs[i] for i in range(4 if comp else 3))

    def join_color(self, r, g, b, a=None):
        """Combine float sockets / numbers into a colour socket (alpha only exists in the compositor; default 1 there)."""
        comp = self._is_comp()
        n = self.node('CompositorNodeCombineColor' if comp else 'ShaderNodeCombineColor')
        for i, v in enumerate((r, g, b)):
            put(self.tree, n.inputs[i], v)
        if comp:
            put(self.tree, n.inputs[3], 1.0 if a is None else a)
        return n.outputs[0]

    def arrange(self):
        memo = {}

        def level(n):
            if n not in memo:
                src = [lk.from_node for s in n.inputs for lk in s.links]
                memo[n] = 1 + max(map(level, src), default=-1)
            return memo[n]
        counts = {}
        for n in self.tree.nodes:
            col = level(n)
            n.location = (col * 235, -counts.get(col, 0) * 270)
            counts[col] = counts.get(col, 0) + 1
            n.width = 200


class LayerMaterial(Graph):
    """Emission material builder. Effects hook in between the source and the output:

        m = LayerMaterial('name')
        c, a = m.tex(path)                    # or m.color_in / m.ramp ...
        m.color, m.alpha = c, a
        m.apply(fn, **params)                 # m.color = fn(m.tree, m.color, **params)
        m.apply_alpha(fn, **params)           # m.alpha = fn(m.tree, m.alpha, **params)
        mat = m.finish(opacity=1.0)

    `m.color` / `m.alpha` are the exposed sockets (or plain values). `finish` multiplies alpha by a Math node named
    "Opacity" (second input = layer opacity, keyframable) and builds Emission -> Transparent mix -> Output.
    """

    def __init__(self, name):
        self.mat = new_material(name)
        self.mat.surface_render_method = 'BLENDED'
        super().__init__(self.mat.node_tree)
        self.tree.nodes.clear()
        self.color = (0.0, 0.0, 0.0, 1.0)
        self.alpha = 1.0

    def uv(self):
        return self.node('ShaderNodeTexCoord').outputs['UV']

    def apply(self, fn, **params):
        self.color = fn(self.tree, self.color, **params)
        return self.color

    def apply_alpha(self, fn, **params):
        self.alpha = fn(self.tree, self.alpha, **params)
        return self.alpha

    def finish(self, opacity=1.0):
        opa = self.node('ShaderNodeMath', 'Opacity')
        opa.name = 'Opacity'
        opa.operation = 'MULTIPLY'
        opa.use_clamp = True
        put(self.tree, opa.inputs[0], self.alpha)
        opa.inputs[1].default_value = opacity
        emit = self.node('ShaderNodeEmission')
        put(self.tree, emit.inputs[0], self.color)
        mix = self.node('ShaderNodeMixShader')
        mix.inputs[0].default_value = 1.0
        self.tree.links.new(opa.outputs[0], mix.inputs[0])
        self.tree.links.new(self.node('ShaderNodeBsdfTransparent').outputs[0], mix.inputs[1])
        self.tree.links.new(emit.outputs[0], mix.inputs[2])
        out = self.node('ShaderNodeOutputMaterial')
        self.tree.links.new(mix.outputs[0], out.inputs[0])
        self.arrange()
        return self.mat


class Layer:
    """Handle returned by the layer functions: .obj (plane/mesh), .material (LayerMaterial), .name."""

    def __init__(self, obj, material):
        self.obj, self.material, self.name = obj, material, obj.name

    @property
    def opacity_socket(self):
        return self.material.mat.node_tree.nodes['Opacity'].inputs[1]

    @property
    def stroke(self):
        """The `Stroke` group node of a ring / line layer (None for other layers); its inputs are keyable."""
        return self.material.mat.node_tree.nodes.get('Stroke')


class Group:
    """Handle returned by `group`: .obj (the empty that carries the group's properties), .name, .members (objects).

    `members` is looked up live (by the `k2d_group` property), so it stays right after a text engine switch replaced a
    member object; pivot empties made by `anim.rig` are never members."""

    def __init__(self, obj, members):
        self.obj, self.name = obj, obj.name
        self._names = [m.name for m in members]

    @property
    def members(self):
        objs = bpy.data.objects
        return [objs[n] for n in self._names if n in objs and objs[n].get('k2d_group') == self.name]


def as_object(target):
    """Return the object wrapped by a Layer or Group, or pass the target through."""
    return target.obj if isinstance(target, (Layer, Group)) else target


_obj = as_object


def _is_group(o):
    return o.get('k2d_kind') == 'group'


RIG_PROP = 'k2d_anim_rig'     # written by anim.rig on a layer / group: name of its pivot empty
PARALLAX_PROP = 'k2d_parallax_rig'   # written by anim.parallax: name of the outer virtual-camera empty


def _top(o):
    """The object that sits in the parent chain below the layer's group: the outermost of the layer's own helper
    empties (group empty -> parallax -> pivot -> layer; either may be missing), else the layer itself. A group is
    handled the same way (its own helpers, if any, sit between the group empty and the group it belongs to)."""
    t = o
    name = o.get(RIG_PROP)
    if name and t.parent is not None and t.parent.name == name:
        t = t.parent
    name = o.get(PARALLAX_PROP)
    if name and t.parent is not None and t.parent.name == name:
        t = t.parent
    return t


# ---------------------------------------------------------------- scene

def new_scene(name, frame_start, frame_end, width=1920, height=1080, fps=30, letterbox=None, reset=True):
    """Reset Blender to an empty file and set up the 2D scene. Returns the scene.

    width, height : output px.  fps : frames per second.
    letterbox     : None or (top_px, bottom_px) black bar heights; bars are planes at z=900 (above all layers).
    Camera: orthographic, 1 px = 0.01 BU, covers px (0,0)-(width,height). Eevee, filter size 0, 1 sample,
    Standard view transform, sRGB display, PNG 8-bit RGB without dither, constant keyframes by default.
    The compositor is built later by `finalize()` (render/save call it).
    """
    if not reset:
        raise NotImplementedError('new_scene always resets the Blender file (headless use)')
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.context.preferences.filepaths.save_version = 0
    bpy.context.preferences.edit.keyframe_new_interpolation_type = 'CONSTANT'
    sc = bpy.context.scene
    sc.name = name
    r = sc.render
    items = bpy.types.RenderSettings.bl_rna.properties['engine'].enum_items.keys()
    r.engine = next(c for c in ('BLENDER_EEVEE', 'BLENDER_EEVEE_NEXT') if c in items)
    r.resolution_x, r.resolution_y, r.resolution_percentage = width, height, 100
    r.pixel_aspect_x = r.pixel_aspect_y = 1
    r.fps, r.fps_base = fps, 1
    sc.frame_start, sc.frame_end = frame_start, frame_end
    r.film_transparent = True
    r.filter_size = 0
    r.use_motion_blur = False
    r.dither_intensity = 0
    sc.eevee.taa_render_samples = 1
    sc.display_settings.display_device = 'sRGB'
    sc.view_settings.view_transform = 'Standard'
    sc.view_settings.look = 'None'
    sc.view_settings.exposure = 0.0
    sc.view_settings.gamma = 1.0
    sc.sequencer_colorspace_settings.name = 'sRGB'
    im = r.image_settings
    im.file_format, im.color_mode, im.color_depth, im.compression = 'PNG', 'RGB', '8', 15
    r.use_file_extension = True
    cam_data = bpy.data.cameras.new('Cam2D')
    cam_data.type = 'ORTHO'
    cam_data.sensor_fit = 'HORIZONTAL'
    cam_data.ortho_scale = width * S
    cam_data.clip_start, cam_data.clip_end = 0.001, 100.0
    cam = bpy.data.objects.new('Cam2D', cam_data)
    cam.location = (width * S / 2, -height * S / 2, 10.0)
    sc.collection.objects.link(cam)
    sc.camera = cam
    tree = bpy.data.node_groups.new(name, 'CompositorNodeTree')
    comp_tree(sc, tree)
    tree.interface.new_socket(name='Image', in_out='OUTPUT', socket_type='NodeSocketColor')
    if letterbox:
        top, bottom = letterbox
        if top:
            color_layer('Letterbox top', (0, 0, width, top), '#000000', LETTERBOX_Z)
        if bottom:
            color_layer('Letterbox bottom', (0, height - bottom, width, bottom), '#000000', LETTERBOX_Z)
    return sc


def _plane(name, x, y, w, h, z, collection=None, pad=0.0, uv=None):
    """Quad for rect (x, y, w, h) px. `pad` grows it by that many px on every side (the UVs keep mapping the
    unpadded rect, so UV 0..1 still spans (x, y, w, h)); used by `aa=True` so partly covered edge pixels get drawn.
    `uv=(u0, v0, u1, v1)`: the UV window the (unpadded) rect maps to (default 0, 0, 1, 1; v = 1 is the top of an image)."""
    mesh = bpy.data.meshes.new(name)
    hw, hh = (w / 2 + pad) * S, (h / 2 + pad) * S
    mesh.from_pydata([(-hw, -hh, 0), (hw, -hh, 0), (hw, hh, 0), (-hw, hh, 0)], [], [(0, 1, 2, 3)])
    layer = mesh.uv_layers.new(name='UVMap')
    wu0, wv0, wu1, wv1 = uv if uv is not None else (0.0, 0.0, 1.0, 1.0)
    du, dv = (wu1 - wu0), (wv1 - wv0)
    u0, v0 = (wu0 - du * pad / w, wv0 - dv * pad / h) if pad else (wu0, wv0)
    u1, v1 = (wu1 + du * pad / w, wv1 + dv * pad / h) if pad else (wu1, wv1)
    for loop, co in zip(layer.data, [(u0, v0), (u1, v0), (u1, v1), (u0, v1)]):
        loop.uv = co
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    obj.location = ((x + w / 2) * S, -(y + h / 2) * S, z * LAYER_DZ)
    obj['k2d_origin'] = (w / 2, h / 2)
    return obj


def _norm_blur(blur):
    """blur -> None or (sx, sy) px. Accepts a number or a pair; (0, 0) means no blur."""
    if blur is None:
        return None
    pair = (blur, blur) if isinstance(blur, (int, float)) else tuple(blur)
    if len(pair) != 2:
        raise ValueError('blur must be a number or (sigma_x, sigma_y)')
    sx, sy = float(pair[0]), float(pair[1])
    if not (math.isfinite(sx) and math.isfinite(sy)) or sx < 0 or sy < 0:
        raise ValueError('blur sigma must be finite and >= 0')
    return None if sx == 0 and sy == 0 else (sx, sy)


def _norm_soft(soft):
    """soft -> None or (sigma, mix). mix in 0..1; sigma 0 or mix 0 means no soft blur."""
    if soft is None:
        return None
    if len(soft) != 2:
        raise ValueError('soft must be (sigma, mix)')
    sigma, mix = float(soft[0]), float(soft[1])
    if not math.isfinite(sigma) or sigma < 0 or not 0 <= mix <= 1:
        raise ValueError('soft = (sigma >= 0, mix in 0..1)')
    return None if sigma == 0 or mix == 0 else (sigma, mix)


def set_blur(target, blur=None, soft=None):
    """Set (or clear, with None) a layer's blur: `blur` = sigma px or (sigma_x, sigma_y); `soft` = (sigma px, mix)
    for the sharp/blurred mix (`blender2dkits.blur.soft`). Applied by `finalize` to the layer's own pass, blur first,
    then soft on that result, before the layer is blended onto the stack below. target: Layer or object."""
    o = _obj(target)
    for prop, val in (('k2d_blur', _norm_blur(blur)), ('k2d_soft', _norm_soft(soft))):
        if val is None:
            if prop in o:
                del o[prop]
        else:
            o[prop] = list(val)


def layer_blur(target):
    """(blur, soft) currently set on the layer: (sx, sy) or None, (sigma, mix) or None."""
    o = _obj(target)
    b, s = o.get('k2d_blur'), o.get('k2d_soft')
    return (tuple(b) if b is not None else None), (tuple(s) if s is not None else None)


PIXELATE_PROP = 'k2d_pixelate'


def _norm_pixelate(pixelate):
    """pixelate -> None or (cx, cy) whole px >= 1. Accepts a number or a pair; 1 (or (1, 1)) means no pixelate."""
    if pixelate is None:
        return None
    pair = (pixelate, pixelate) if isinstance(pixelate, (int, float)) else tuple(pixelate)
    if len(pair) != 2:
        raise ValueError('pixelate must be a cell size in px or (cx, cy)')
    out = []
    for v in pair:
        f = float(v)
        if not math.isfinite(f) or f < 1 or f != int(f):
            raise ValueError(f'pixelate cell sizes are whole pixels >= 1 (got {v!r})')
        out.append(int(f))
    return None if out == [1, 1] else tuple(out)


def set_pixelate(target, pixelate=None):
    """Set (or clear, with None or 1) a layer's pixelate: cell size in px, a number or `(cx, cy)`, whole pixels. The frame is
    cut into cx x cy cells from its top-left corner and every cell becomes the mean of its premultiplied RGBA (cells at
    the right / bottom edge are smaller and average what lies inside). Applied by `finalize` to the layer's own pass after
    blur / soft and before matte, opacity and blend. Static (not keyable). target: Layer or object."""
    o = _obj(target)
    val = _norm_pixelate(pixelate)
    if val is None:
        if PIXELATE_PROP in o:
            del o[PIXELATE_PROP]
    else:
        o[PIXELATE_PROP] = list(val)


def layer_pixelate(target):
    """(cx, cy) currently set on the layer, or None."""
    v = _obj(target).get(PIXELATE_PROP)
    return None if v is None else (int(v[0]), int(v[1]))


def resolve_collection(collection=None):
    """`collection=` argument -> a bpy collection. None: the scene's master collection; a bpy collection: itself;
    a name: the collection of that name, created (and linked under the scene's master collection) if it does not exist."""
    if collection is None:
        return bpy.context.scene.collection
    if isinstance(collection, str):
        col = bpy.data.collections.get(collection)
        if col is None:
            col = bpy.data.collections.new(collection)
            bpy.context.scene.collection.children.link(col)
        return col
    return collection


def register_layer(obj, z, blend='normal', collection=None, blur=None, soft=None, pixelate=None):
    """Make `obj` a core layer: sets k2d_z / k2d_blend / k2d_blur / k2d_soft / k2d_pixelate and links it into `collection`
    (default: the scene's master collection). Layer modules (text, ...) call this for their own objects."""
    blend = norm_blend(blend)
    blur, soft = _norm_blur(blur), _norm_soft(soft)
    obj['k2d_z'] = float(z)
    obj['k2d_blend'] = blend
    set_blur(obj, blur, soft)
    set_pixelate(obj, pixelate)
    resolve_collection(collection).objects.link(obj)


def _finish_layer(obj, m, z, opacity, blend, collection, blur=None, soft=None, pixelate=None, kind=None):
    obj.data.materials.append(m.finish(opacity))
    register_layer(obj, z, blend, collection, blur, soft, pixelate)
    if kind:
        obj['k2d_kind'] = kind          # image / color / gradient / poly / ring / line (read by `readback`)
    pending = getattr(m, '_fx_pending', None)
    if pending:
        from . import fx
        fx.set(obj, pending)
    return Layer(obj, m)


def _effects(m, effects):
    """`effects=` of the layer functions: legacy `(fn, params)` tuples are applied now to the colour socket (they must come
    first); `fx.Effect`s are collected and installed by `_finish_layer` (see `blender2dkits.fx`)."""
    from . import fx
    pending = []
    for e in effects or ():
        if isinstance(e, fx.Effect):
            pending.append(e)
        elif pending:
            raise ValueError('legacy (fn, params) effects must come before fx effects in the list')
        else:
            fn, params = e
            m.apply(fn, **params)
    m._fx_pending = pending


FITS = ('fill', 'contain', 'cover', 'none', 'scale-down')
FIT_ALIASES = {'stretch': 'fill'}     # the name `video.video_layer` used first; 'fill' is the CSS name
_POS_WORDS = {'left': '0%', 'top': '0%', 'center': '50%', 'right': '100%', 'bottom': '100%'}


def _pos_offset(value, free, axis):
    """One `object-position` component -> the offset (px) of the image's left / top edge from the rect's: a percentage
    puts that fraction of the free space before the image, a number / 'Npx' is the offset itself, keywords as in CSS."""
    if isinstance(value, str):
        v = value.strip().lower()
        if v in _POS_WORDS:
            if (v in ('left', 'right') and axis == 1) or (v in ('top', 'bottom') and axis == 0):
                raise ValueError(f'position: {value!r} does not apply to the {"x" if axis == 0 else "y"} axis')
            v = _POS_WORDS[v]
        try:
            if v.endswith('%'):
                return free * float(v[:-1]) / 100.0
            return float(v[:-2] if v.endswith('px') else v)
        except ValueError:
            raise ValueError(f'position: unrecognised value {value!r} (a number of px, "Npx", "N%", left / center / right / top / bottom)') from None
    return float(value)


def fit_box(image_size, rect_size, fit='fill', position=('50%', '50%')):
    """CSS ``object-fit`` / ``object-position``: where an image of `image_size` = (iw, ih) px is drawn inside a box of
    `rect_size` = (w, h) px. Returns (dx, dy, dw, dh): the drawn image box in px relative to the box's top-left (it may
    stick out of the box: cover, none). fit: 'fill' (stretch), 'contain' (uniform, whole image visible), 'cover' (uniform,
    box filled, rest cropped), 'none' (natural size), 'scale-down' (the smaller of 'none' and 'contain'); 'stretch' is
    accepted as an alias of 'fill' (`FIT_ALIASES`).
    position: (x, y) as a tuple, or one string such as 'left top' / 'center'; each of x, y is 'N%' (the CSS rule: the
    point at N % of the image is put on the point at N % of the box), a number or 'Npx' (offset of the image's left / top
    edge) or a keyword."""
    iw, ih = float(image_size[0]), float(image_size[1])
    w, h = float(rect_size[0]), float(rect_size[1])
    fit = FIT_ALIASES.get(fit, fit)
    if fit not in FITS:
        raise ValueError(f'fit must be one of {FITS} (got {fit!r})')
    if iw <= 0 or ih <= 0 or w <= 0 or h <= 0:
        raise ValueError('fit_box: sizes must be positive')
    if fit == 'fill':
        dw, dh = w, h
    else:
        if fit == 'none':
            k = 1.0
        elif fit == 'contain':
            k = min(w / iw, h / ih)
        elif fit == 'cover':
            k = max(w / iw, h / ih)
        else:
            k = min(1.0, min(w / iw, h / ih))
        dw, dh = iw * k, ih * k
    if isinstance(position, str):
        parts = position.split()
        if len(parts) == 1:
            if parts[0].lower() == 'center':
                parts = ['center', 'center']
            elif parts[0].lower() in ('left', 'right'):
                parts = [parts[0], 'center']
            else:
                parts = ['center', parts[0]]
        if len(parts) == 2 and parts[0].lower() in ('top', 'bottom') and parts[1].lower() in ('left', 'right'):
            parts = parts[::-1]
        position = parts
    if len(position) != 2:
        raise ValueError('position takes (x, y)')
    return _pos_offset(position[0], w - dw, 0), _pos_offset(position[1], h - dh, 1), dw, dh


def write_png(path, array, compress_level=1):
    """Write a numpy array as a PNG (no Pillow): `array` is (H, W), (H, W, 1) grey, (H, W, 2) grey + alpha, (H, W, 3) RGB or
    (H, W, 4) RGBA, row 0 at the TOP. dtype uint8 = code values 0..255; float = code values 0..1, clipped and rounded
    with ``np.rint`` (NaN / inf raise ValueError); other dtypes raise. Alpha is stored as given (straight). The values are
    written as they are (no colour conversion), which is also how `image_layer` / `load_image` read them. Returns the Path."""
    import struct
    import zlib

    import numpy as np
    a = np.asarray(array)
    if a.ndim == 2:
        a = a[..., None]
    if a.ndim != 3 or a.shape[2] not in (1, 2, 3, 4) or a.shape[0] < 1 or a.shape[1] < 1:
        raise ValueError(f'write_png: array must be (H, W) or (H, W, C) with C = 1..4 (got shape {a.shape})')
    if a.dtype == np.uint8:
        u = a
    elif a.dtype.kind == 'f':
        if not np.isfinite(a).all():
            raise ValueError('write_png: NaN / inf in the array')
        u = np.rint(np.clip(a, 0.0, 1.0) * 255.0).astype(np.uint8)
    else:
        raise ValueError(f'write_png: dtype {a.dtype} not supported (uint8 code values 0..255 or float 0..1)')
    h, w, c = u.shape
    raw = np.concatenate([np.zeros((h, 1), np.uint8), np.ascontiguousarray(u).reshape(h, w * c)], axis=1).tobytes()

    def chunk(tag, data):
        return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', zlib.crc32(tag + data) & 0xffffffff)
    ctype = {1: 0, 2: 4, 3: 2, 4: 6}[c]
    blob = (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, ctype, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(raw, compress_level)) + chunk(b'IEND', b''))
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f'.{os.getpid()}.tmp')
    tmp.write_bytes(blob)
    os.replace(tmp, path)
    return path


def array_png(array):
    """Write `array` (as `write_png`) into the bake cache folder under a name made from its content; returns the Path. The
    same pixels give the same file (nothing is written twice)."""
    import hashlib

    import numpy as np
    from . import bake
    a = np.asarray(array)
    if a.dtype != np.uint8:
        if a.dtype.kind != 'f' or not np.isfinite(a).all():
            raise ValueError('array: uint8 code values 0..255 or finite float 0..1')
        a = np.rint(np.clip(a, 0.0, 1.0) * 255.0).astype(np.uint8)
    key = hashlib.blake2b(a.tobytes() + repr(a.shape).encode(), digest_size=12).hexdigest()
    path = bake.cache_dir() / 'images' / f'img_{key}.png'
    if not path.exists():
        write_png(path, a)
    return path


def image_layer(name, path=None, rect=None, z=1, opacity=1.0, blend='normal', effects=None, extension='CLIP',
                interpolation='Linear', collection=None, blur=None, soft=None, aa=False, pixelate=None,
                array=None, fit='fill', position=('50%', '50%')):
    """PNG plane. rect=(x, y, w, h) px (top-left origin); None = the image's own size at (0, 0).
    z: stacking order (higher = in front). opacity 0..1. blend: any of `core.BLENDS` (the 16 CSS modes, e.g. 'multiply', 'soft-light').
    effects: [(fn, params), ...] each applied as fn(tree, colour_socket, **params) -> colour_socket.
    blur: sigma px or (sx, sy); soft: (sigma px, mix); per-layer blur, see `set_blur` (all layer functions).
    aa=True: the rect's edges are anti-aliased by exact box coverage (see `color_layer`); `extension='CLIP'` is then
    sampled as 'EXTEND' (otherwise the half-texel soft clip edge would multiply in); default False.
    collection: a bpy collection or a collection name (created if missing).
    array: a numpy array (`write_png` rules: uint8 0..255 or float 0..1, (H, W[, C]), row 0 on top) instead of `path`; it is
    written to the bake cache folder (`bake.cache_dir()`, content-named) and loaded from there. Give `path` or `array`, not both.
    fit, position: CSS ``object-fit`` / ``object-position`` of the image inside `rect` (`FITS`; `fit_box` explains the maths).
    'fill' (default; alias 'stretch', the name `video.video_layer` used first) is the old behaviour: the image is stretched
    over the rect. Any other fit keeps the image's aspect:
    'contain' / 'scale-down' / a small 'none' leave transparent margins, 'cover' / a large 'none' crop. The plane then
    covers only the visible part of the image (the intersection of the drawn image and `rect`), with the matching UV window,
    so the layer's own rect (`readback`) is that part, and `extension='CLIP'` is sampled as 'EXTEND' (the plane is the clip).
    A drawn image that does not overlap `rect` raises ValueError."""
    fit = FIT_ALIASES.get(fit, fit)
    if fit not in FITS:
        raise ValueError(f'fit must be one of {FITS} (got {fit!r})')
    if array is not None:
        if path is not None:
            raise ValueError('image_layer: give path or array, not both')
        path = array_png(array)
    elif path is None:
        raise ValueError('image_layer: path or array is required')
    img = load_image(path)
    if rect is None:
        rect = (0, 0, img.size[0], img.size[1])
    x, y, w, h = rect
    uv = None
    if fit != 'fill':
        dx, dy, dw, dh = fit_box(img.size, (w, h), fit, position)
        x0, y0, x1, y1 = max(0.0, dx), max(0.0, dy), min(float(w), dx + dw), min(float(h), dy + dh)
        if x1 - x0 <= 1e-9 or y1 - y0 <= 1e-9:
            raise ValueError(f'image_layer: with fit={fit!r}, position={position!r} the image does not overlap the rect')
        uv = ((x0 - dx) / dw, 1.0 - (y1 - dy) / dh, (x1 - dx) / dw, 1.0 - (y0 - dy) / dh)
        x, y, w, h = x + x0, y + y0, x1 - x0, y1 - y0
        if extension == 'CLIP':
            extension = 'EXTEND'
    m = LayerMaterial(name)
    if aa and extension == 'CLIP':
        extension = 'EXTEND'      # the exact box coverage replaces the (half-texel soft) CLIP edge
    c, a = m.tex(path, m.uv(), extension, interpolation)
    m.color, m.alpha = c, (_aa_box(m, a, w, h) if aa else a)
    _effects(m, effects)
    return _finish_layer(_plane(name, x, y, w, h, z, pad=1.0 if aa else 0.0, uv=uv), m, z, opacity, blend, collection, blur, soft,
                         pixelate, 'image')


def color_layer(name, rect, color, z=1, opacity=1.0, blend='normal', effects=None, collection=None,
                blur=None, soft=None, aa=False, pixelate=None):
    """Solid rectangle. color: '#rrggbb' / xyz-d65 string / (r,g,b[,a]) code values; opacity multiplies colour alpha.
    aa=False (default): the plane is rasterised by Eevee (a pixel is either in or out, edges snap to pixel centres).
    aa=True: the plane is grown by 1 px and the alpha is multiplied by the exact box coverage of the rect in every pixel
    (product of the two 1-D overlaps, evaluated in object space), so sub-pixel positions and sizes (a 0.4 px line) come
    out as true area coverage and move smoothly with `key_position`. Under a layer scale s the edge ramp is s px wide.
    collection: a bpy collection or a collection name (created if missing)."""
    x, y, w, h = rect
    c = rgba(color)
    m = LayerMaterial(name)
    m.color, m.alpha = c, (_aa_box(m, c[3], w, h) if aa else c[3])
    _effects(m, effects)
    return _finish_layer(_plane(name, x, y, w, h, z, pad=1.0 if aa else 0.0), m, z, opacity, blend, collection, blur,
                         soft, pixelate, 'color')


def _two_points(points, second=None):
    """Unpack flat coordinates, a pair of points, or two separate points."""
    if second is not None:
        points = (points, second)
    else:
        points = tuple(points)
    if len(points) == 4:
        x1, y1, x2, y2 = points
    else:
        (x1, y1), (x2, y2) = points
    return (x1, y1), (x2, y2)


def _axis(g, uv, w, h, x1, y1, x2, y2):
    dx, dy = x2 - x1, y2 - y1
    den = dx * dx + dy * dy
    dot = g.vec('DOT_PRODUCT', uv, (w * dx / den, -h * dy / den, 0))
    return g.op('ADD', dot, ((h - y1) * dy - x1 * dx) / den)


def gradient_layer(name, rect, stops, endpoints=None, z=1, opacity=1.0, blend='normal', effects=None, bbox=False,
                   collection=None, blur=None, soft=None, pixelate=None):
    """Linear gradient plane.
    stops: [(position 0..1, colour, alpha), ...] sampled in sRGB code-value space (linear interpolation).
    endpoints: (x1, y1, x2, y2) or ((x1, y1), (x2, y2)), in layer-local px relative to the rect's top left.
    Position 0 is at (x1, y1), position 1 at (x2, y2).
    bbox=True: SVG objectBoundingBox gradient on the unit square diagonal (0,0)->(1,1), stretched to the rect;
    endpoints are ignored."""
    x, y, w, h = rect
    m = LayerMaterial(name)
    uv = m.uv()
    if bbox:
        t = m.op('ADD', m.vec('DOT_PRODUCT', uv, (.5, -.5, 0)), .5)
    else:
        if endpoints is None:
            raise ValueError('endpoints required unless bbox=True')
        p1, p2 = _two_points(endpoints)
        t = _axis(m, uv, w, h, *p1, *p2)
    m.color, m.alpha = m.ramp(t, stops, 'Measured sRGB stops')
    _effects(m, effects)
    return _finish_layer(_plane(name, x, y, w, h, z), m, z, opacity, blend, collection, blur, soft, pixelate, 'gradient')


def poly_layer(name, points, color, z=1, opacity=1.0, blend='normal', effects=None, collection=None,
               blur=None, soft=None, aa=False, pixelate=None):
    """Filled polygon, points [(x, y), ...] in full-frame px. The bounding box provides UVs for effects.
    The object origin is the frame origin, so `key_position` moves it by an offset.
    aa=True: the mesh becomes the polygon's bounding box grown by 3 px and the alpha is multiplied by a baked 1 px
    anti-aliased polygon mask (`blender2dkits.mask`, signed-distance rule: exact for axis-aligned edges, up to ~30 levels off
    true area coverage on diagonals and curves) that follows the layer, so `key_position` still works. Default False
    keeps the old hard-edged mesh."""
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    x0, y0, bw, bh = min(xs), min(ys), (max(xs) - min(xs)) or 1, (max(ys) - min(ys)) or 1
    mesh = bpy.data.meshes.new(name)
    if aa:
        pad = 3.0
        quad = [(x0 - pad, y0 - pad), (x0 + bw + pad, y0 - pad), (x0 + bw + pad, y0 + bh + pad),
                (x0 - pad, y0 + bh + pad)]
        mesh.from_pydata([(px * S, -py * S, 0) for px, py in quad], [], [[3, 2, 1, 0]])
    else:
        quad = list(points)
        mesh.from_pydata([(px * S, -py * S, 0) for px, py in points], [], [list(reversed(range(len(points))))])
    mesh.update()
    uv = mesh.uv_layers.new(name='UVMap')
    for loop in mesh.loops:
        px, py = quad[loop.vertex_index]
        uv.data[loop.index].uv = ((px - x0) / bw, 1 - (py - y0) / bh)
    obj = bpy.data.objects.new(name, mesh)
    obj.location.z = z * LAYER_DZ
    obj['k2d_origin'] = (0.0, 0.0)
    c = rgba(color)
    m = LayerMaterial(name)
    m.color, m.alpha = c, c[3]
    _effects(m, effects)
    layer = _finish_layer(obj, m, z, opacity, blend, collection, blur, soft, pixelate, 'poly')
    if aa:
        from . import mask
        mask.add_mask(layer, 'polygon', points=[(float(px), float(py)) for px, py in points], margin=4, follow=True)
    return layer


def shader_layer(name, rect, build, z=1, opacity=1.0, blend='normal', effects=None, collection=None,
                 blur=None, soft=None, pixelate=None, kind=None, source=None):
    """A layer whose picture is computed per pixel by your own node graph. A plane `rect=(x, y, w, h)` px.

    `build(g, px)` is called once with `g`, a `Graph` on the layer's material (use `g.op`, `g.vec`, `g.mix`, `g.tex`,
    `g.texel`, `g.ramp`, `g.node`, `g.split_color`, `g.join_color`, `g.uv()`, ... or raw `g.tree` nodes) and `px = (x, y)`:
    float sockets of the pixel position in frame px, y down, at pixel centres (`pixel_xy`). It returns `(colour, alpha)`:
    `colour` a colour socket or an `(r, g, b)` tuple of CSS sRGB code values (the same unit as every layer; a 4th value is
    ignored), `alpha` a float socket or number, **straight** (not premultiplied). Raise or return anything else -> ValueError.

    The result is a normal layer, a peer of `color_layer`: `z`, `opacity` (keyable, the `Opacity` node), `blend` (16 CSS modes),
    `effects` (shader effects are built in this material between your output and the Opacity node, the rest in the compositor),
    `blur` / `soft` / `pixelate`, masks (`mask.add_mask`), groups, mattes, `key_position` and the `anim` rigs, `show`,
    `readback.describe`, save + reopen (the graph is stored in the material; the Python `build` is not needed again).
    Layer transforms move what you draw (see `pixel_xy`).

    `kind` / `source`: `readback` reports `kind='shader'` and `source` = `source` (a JSON-serialisable dict; default
    `{'builder': <build.__name__>}`). A builder module that wraps this passes its own `kind` and the call parameters as `source`."""
    x, y, w, h = rect
    m = LayerMaterial(name)
    px = pixel_xy(m, rect)
    out = build(m, px)
    if not (isinstance(out, (tuple, list)) and len(out) == 2):
        raise ValueError('build(g, px) must return (colour, alpha)')
    colour, alpha = out
    if isinstance(colour, (tuple, list)):
        colour = rgba(colour)[:3] + (1.0,)
    elif isinstance(colour, str):
        colour = rgba(colour)[:3] + (1.0,)
    elif not isinstance(colour, bpy.types.NodeSocket):
        raise ValueError('colour must be a socket, an (r, g, b) tuple or a colour string')
    if not (isinstance(alpha, bpy.types.NodeSocket) or isinstance(alpha, (int, float))):
        raise ValueError('alpha must be a float socket or a number')
    m.color, m.alpha = colour, alpha
    _effects(m, effects)
    layer = _finish_layer(_plane(name, x, y, w, h, z), m, z, opacity, blend, collection, blur, soft, pixelate, kind or 'shader')
    import json
    layer.obj['k2d_source'] = json.dumps(source if source is not None else {'builder': getattr(build, '__name__', 'build')})
    return layer


# ---------------------------------------------------------------- strokes: rings, lines, anti-aliased boxes

def _local_px(g, rest_x, rest_y):
    """(px, py) float sockets: the shaded pixel's position in the layer's REST frame px (object-space position scaled to
    px, plus the plane centre `Rest X/Y`), so the layer's own transforms and its groups carry the stroke along."""
    loc = g.node('ShaderNodeTexCoord').outputs['Object']
    sep = g.node('ShaderNodeSeparateXYZ')
    g.tree.links.new(loc, sep.inputs[0])
    return (g.op('ADD', rest_x, g.op('MULTIPLY', sep.outputs[0], 1 / S)),
            g.op('ADD', rest_y, g.op('MULTIPLY', sep.outputs[1], -1 / S)))


def pixel_xy(g, where):
    """(x, y) float sockets: the shaded pixel's position in frame px (origin top left, x right, y DOWN), at pixel centres
    (the first pixel of the frame reads (0.5, 0.5)). For use inside a layer's material graph `g` (a `Graph` / `LayerMaterial`;
    `shader_layer` passes the result to its `build`).

    `where`: a rect `(x, y, w, h)` (frame px of the plane) or a Layer / object (its position when called is the rest pose, like
    `mask.add_mask(follow=True)`; a plain rect plane and a `poly_layer` both work, a plane built with `aa=True` is centred too).
    The value is evaluated in the layer's own space and expressed in REST-frame px, so the layer's transforms
    (`key_position`, `anim` rigs, groups, scale, rotation) carry whatever you draw with it along, exactly like
    `ring_layer`; with no transform it is the true frame position (measured exact to < 0.01 px at pixel centres, `tests/platform_api`).
    Under a layer scale `s` the coordinates still count rest px (one screen pixel = 1/s units)."""
    if isinstance(where, (tuple, list)):
        x, y, w, h = where
        rest = (x + w / 2, y + h / 2)
    else:
        o = _obj(where)
        t = o.matrix_basis.translation
        rest = (t.x / S, -t.y / S)
    return _local_px(g, *rest)


def _overlap(g, c, lo, hi, f=1.0):
    """Fraction of the interval [c - f/2, c + f/2] (a pixel's footprint, f = 1 px) that lies inside [lo, hi]. Exact area
    coverage for an edge parallel to the pixel grid; sockets or numbers."""
    half = g.op('MULTIPLY', f, .5) if isinstance(f, bpy.types.NodeSocket) else f / 2
    top = g.op('MINIMUM', g.op('ADD', c, half), hi)
    bot = g.op('MAXIMUM', g.op('SUBTRACT', c, half), lo)
    d = g.op('SUBTRACT', top, bot)
    return g.clamp01(d if (not isinstance(f, bpy.types.NodeSocket) and f == 1.0) else g.op('DIVIDE', d, f))


def _clampb(g, x, lo, hi):
    return g.op('MINIMUM', g.op('MAXIMUM', x, lo), hi)


def _strip(g, c, lo, hi, a, b):
    """Exact area coverage of a pixel (unit square centred at coordinate `c` along a direction n) by the half-space strip
    lo <= n.p <= hi. a = max(|nx|, |ny|), b = min(|nx|, |ny|) (sockets; b > 0): the projection of the unit square on n
    has a trapezoid density (support +-(a+b)/2, plateau |u| <= (a-b)/2); coverage = F(hi - c) - F(lo - c) with F its
    cumulative distribution. For axis-aligned n (b -> 0) this is the plain 1-px box overlap."""
    two_ab = g.op('MULTIPLY', g.op('MULTIPLY', a, b), 2)
    s = g.op('MULTIPLY', g.op('ADD', a, b), .5)
    p = g.op('MULTIPLY', g.op('SUBTRACT', a, b), .5)
    p2 = g.op('MULTIPLY', p, 2)

    def cdf(u):
        t1 = _clampb(g, g.op('ADD', u, s), 0, b)
        t3 = _clampb(g, g.op('SUBTRACT', u, p), 0, b)
        mid = _clampb(g, g.op('ADD', u, p), 0, p2)
        up = g.op('DIVIDE', g.op('SUBTRACT', g.sqr(t1), g.sqr(t3)), two_ab)
        return g.op('ADD', up, g.op('DIVIDE', g.op('ADD', mid, t3), a))
    return g.clamp01(g.op('SUBTRACT', cdf(g.op('SUBTRACT', hi, c)), cdf(g.op('SUBTRACT', lo, c))))


def _dash_strip(g, t, off, period, half, a, b, lo=None, hi=None):
    """Coverage of a periodic dash pattern along coordinate t. `off` = signed offset of t from the nearest dash centre
    (|off| <= period / 2), so that centre is at t - off; each dash is [centre - half, centre + half], optionally clipped
    to [lo, hi]. The dash on the near side's neighbour is added, so gaps under 1 px stay right."""
    def one(centre):
        d0, d1 = g.op('SUBTRACT', centre, half), g.op('ADD', centre, half)
        if lo is not None:
            d0, d1 = g.op('MAXIMUM', d0, lo), g.op('MINIMUM', d1, hi)
        return _strip(g, t, d0, d1, a, b)
    own = g.op('SUBTRACT', t, off)
    near = g.op('ADD', own, g.op('MULTIPLY', g.op('SIGN', off), period))
    return g.clamp01(g.op('ADD', one(own), one(near)))


def _ab(g, nx, ny):
    ax, ay = g.op('ABSOLUTE', nx), g.op('ABSOLUTE', ny)
    return g.op('MAXIMUM', ax, ay), g.op('MAXIMUM', g.op('MINIMUM', ax, ay), 1e-4)


def _stroke_group(name, extra):
    t = bpy.data.node_groups.new(name, 'ShaderNodeTree')
    for nm, default in list(extra) + [('Rest X', 0.0), ('Rest Y', 0.0)]:
        s = t.interface.new_socket(name=nm, in_out='INPUT', socket_type='NodeSocketFloat')
        s.min_value, s.max_value = -1e6, 1e6
        s.default_value = default
    t.interface.new_socket(name='Alpha', in_out='OUTPUT', socket_type='NodeSocketFloat')
    gi = t.nodes.new('NodeGroupInput')
    go = t.nodes.new('NodeGroupOutput')
    return t, Graph(t), gi.outputs, go


def ensure_ring_group():
    """`blender2dkits.stroke_ring`: ring coverage. Inputs CX, CY, R, Width (px, rest-frame px), Dash Count (0 = solid),
    Dash Duty (0..1), Dash Phase (degrees; a dash is centred on this angle, clockwise on screen), Rest X, Rest Y;
    output Alpha. The stroke is centred on R. Across the radius and across the dash ends (arc length at the pixel's
    own radius) the coverage is the exact area of the pixel square inside the locally straight strip."""
    name = 'blender2dkits.stroke_ring'
    if name in bpy.data.node_groups:
        return bpy.data.node_groups[name]
    t, g, i, go = _stroke_group(name, [('CX', 0.0), ('CY', 0.0), ('R', 50.0), ('Width', 2.0), ('Dash Count', 0.0),
                                       ('Dash Duty', 0.5), ('Dash Phase', 0.0)])
    px, py = _local_px(g, i['Rest X'], i['Rest Y'])
    dx, dy = g.op('SUBTRACT', px, i['CX']), g.op('SUBTRACT', py, i['CY'])
    rho = g.op('MAXIMUM', g.op('SQRT', g.op('ADD', g.sqr(dx), g.sqr(dy))), 1e-6)
    a, b = _ab(g, g.op('DIVIDE', dx, rho), g.op('DIVIDE', dy, rho))      # same pair across and along the stroke
    half = g.op('MULTIPLY', i['Width'], .5)
    ov = _strip(g, rho, g.op('SUBTRACT', i['R'], half), g.op('ADD', i['R'], half), a, b)
    th = g.op('ARCTAN2', dy, dx)
    pitch = g.op('DIVIDE', 2 * math.pi, g.op('MAXIMUM', i['Dash Count'], 1))
    hp = g.op('MULTIPLY', pitch, .5)
    rel = g.op('ADD', g.op('SUBTRACT', th, g.op('MULTIPLY', i['Dash Phase'], math.pi / 180)), hp)
    ang = g.op('SUBTRACT', g.op('FLOORED_MODULO', rel, pitch), hp)
    arc = g.op('MULTIPLY', pitch, rho)
    s_arc = g.op('MULTIPLY', ang, rho)
    dash = _dash_strip(g, s_arc, s_arc, arc, g.op('MULTIPLY', g.op('MULTIPLY', arc, i['Dash Duty']), .5), a, b)
    use = g.op('MULTIPLY', g.op('GREATER_THAN', i['Dash Count'], .5), g.op('LESS_THAN', i['Dash Duty'], 1))
    t.links.new(g.op('MULTIPLY', ov, g.lerp(1, dash, use)), go.inputs[0])
    g.arrange()
    return t


def ensure_line_group():
    """`blender2dkits.stroke_line`: straight stroke. Inputs X1, Y1, X2, Y2, Width (px), Cap (0 butt, 1 square: extends by
    Width / 2 at both ends), Dash Pitch (px, 0 = solid), Dash Duty, Dash Phase (px: a dash is centred at distance Phase
    from point 1, then every Pitch; dashes are clipped to the line), Rest X, Rest Y; output Alpha. Across the line and at
    the ends / dash ends the coverage is the exact area of the pixel square inside the strip (the product of the
    two is used at corners)."""
    name = 'blender2dkits.stroke_line'
    if name in bpy.data.node_groups:
        return bpy.data.node_groups[name]
    t, g, i, go = _stroke_group(name, [('X1', 0.0), ('Y1', 0.0), ('X2', 100.0), ('Y2', 0.0), ('Width', 2.0), ('Cap', 0.0),
                                       ('Dash Pitch', 0.0), ('Dash Duty', 0.5), ('Dash Phase', 0.0)])
    px, py = _local_px(g, i['Rest X'], i['Rest Y'])
    ex, ey = g.op('SUBTRACT', i['X2'], i['X1']), g.op('SUBTRACT', i['Y2'], i['Y1'])
    ln = g.op('MAXIMUM', g.op('SQRT', g.op('ADD', g.sqr(ex), g.sqr(ey))), 1e-6)
    ux, uy = g.op('DIVIDE', ex, ln), g.op('DIVIDE', ey, ln)
    rx, ry = g.op('SUBTRACT', px, i['X1']), g.op('SUBTRACT', py, i['Y1'])
    along = g.op('ADD', g.op('MULTIPLY', rx, ux), g.op('MULTIPLY', ry, uy))
    across = g.op('SUBTRACT', g.op('MULTIPLY', ry, ux), g.op('MULTIPLY', rx, uy))
    a, b = _ab(g, ux, uy)
    half = g.op('MULTIPLY', i['Width'], .5)
    ext = g.op('MULTIPLY', i['Cap'], half)
    lo, hi = g.op('MULTIPLY', ext, -1), g.op('ADD', ln, ext)
    plain = _strip(g, along, lo, hi, a, b)
    pitch = g.op('MAXIMUM', i['Dash Pitch'], 1e-3)
    hp = g.op('MULTIPLY', pitch, .5)
    off = g.op('SUBTRACT', g.op('FLOORED_MODULO', g.op('ADD', g.op('SUBTRACT', along, i['Dash Phase']), hp), pitch), hp)
    dash = _dash_strip(g, along, off, pitch, g.op('MULTIPLY', g.op('MULTIPLY', pitch, i['Dash Duty']), .5), a, b, lo, hi)
    use = g.op('MULTIPLY', g.op('GREATER_THAN', i['Dash Pitch'], 1e-3), g.op('LESS_THAN', i['Dash Duty'], 1))
    cov = g.op('MULTIPLY', _strip(g, across, g.op('MULTIPLY', half, -1), half, a, b), g.lerp(plain, dash, use))
    t.links.new(cov, go.inputs[0])
    g.arrange()
    return t


def ensure_aa_box_group():
    """`blender2dkits.aa_box`: inputs Alpha, Half W, Half H (px); output Alpha x exact box coverage of the rectangle centred on
    the object origin (object-space position, 1 px footprint). Used by `aa=True` on colour and image layers."""
    name = 'blender2dkits.aa_box'
    if name in bpy.data.node_groups:
        return bpy.data.node_groups[name]
    t = bpy.data.node_groups.new(name, 'ShaderNodeTree')
    for nm, default, hi in (('Alpha', 1.0, 1.0), ('Half W', 50.0, 1e6), ('Half H', 50.0, 1e6)):
        s = t.interface.new_socket(name=nm, in_out='INPUT', socket_type='NodeSocketFloat')
        s.min_value, s.max_value = 0.0, hi
        s.default_value = default
    t.interface.new_socket(name='Alpha', in_out='OUTPUT', socket_type='NodeSocketFloat')
    gi, go = t.nodes.new('NodeGroupInput'), t.nodes.new('NodeGroupOutput')
    g, i = Graph(t), gi.outputs
    px, py = _local_px(g, 0.0, 0.0)
    cx = _overlap(g, px, g.op('MULTIPLY', i['Half W'], -1), i['Half W'])
    cy = _overlap(g, py, g.op('MULTIPLY', i['Half H'], -1), i['Half H'])
    t.links.new(g.op('MULTIPLY', i['Alpha'], g.op('MULTIPLY', cx, cy)), go.inputs[0])
    g.arrange()
    return t


def _aa_box(m, alpha, w, h):
    n = m.node('ShaderNodeGroup', 'AA box')
    n.node_tree = ensure_aa_box_group()
    put(m.tree, n.inputs['Alpha'], alpha)
    n.inputs['Half W'].default_value, n.inputs['Half H'].default_value = w / 2, h / 2
    return n.outputs['Alpha']


def _stroke_layer(name, group, values, color, bounds, z, opacity, blend, effects, collection, blur, soft, pixelate=None):
    sc = bpy.context.scene
    x, y, w, h = bounds if bounds is not None else (0, 0, sc.render.resolution_x, sc.render.resolution_y)
    c = rgba(color)
    m = LayerMaterial(name)
    n = m.node('ShaderNodeGroup', group.name)
    n.node_tree = group
    n.name = 'Stroke'
    for k, v in values.items():
        n.inputs[k].default_value = float(v)
    n.inputs['Rest X'].default_value, n.inputs['Rest Y'].default_value = x + w / 2, y + h / 2
    m.color, m.alpha = c, (n.outputs['Alpha'] if c[3] == 1.0 else m.op('MULTIPLY', n.outputs['Alpha'], c[3]))
    _effects(m, effects)
    return _finish_layer(_plane(name, x, y, w, h, z), m, z, opacity, blend, collection, blur, soft, pixelate,
                         'ring' if 'ring' in group.name else 'line')


def ring_layer(name, cx, cy, r, width, color, dash=None, z=1, opacity=1.0, blend='normal', effects=None,
               collection=None, blur=None, soft=None, bounds=None, pixelate=None):
    """Circle outline: a stroke `width` px wide centred on radius `r` px around (cx, cy) (frame px, pixel centres at
    +0.5, like every blender2dkits coordinate). Sub-pixel exact: 1 px footprint across the radius, so a 0.4 px ring has 40 %
    coverage. `dash=dict(count=N, duty=0..1, phase=deg)` makes N angular dashes (duty = lit fraction of each pitch, a dash
    is centred on `phase` degrees, angles run clockwise on screen from +x); computed in nodes, no arrays; the ends are
    anti-aliased 1 px in arc length at the pixel's radius. `bounds=(x, y, w, h)` = plane area (default the whole
    frame); the stroke is clipped to it. Key with `key_ring` (r, width, centre, dash, opacity). Other params: see
    `color_layer`. The plane lies in the layer's rest frame, so `key_position` / groups / `anim` move the ring."""
    d = dict(count=0, duty=0.5, phase=0.0)
    if dash:
        d.update(dash)
    vals = {'CX': cx, 'CY': cy, 'R': r, 'Width': width, 'Dash Count': d['count'], 'Dash Duty': d['duty'],
            'Dash Phase': d['phase']}
    return _stroke_layer(name, ensure_ring_group(), vals, color, bounds, z, opacity, blend, effects, collection, blur,
                         soft, pixelate)


def line_layer(name, p1, p2=None, width=None, color=None, dash=None, cap='butt', z=1, opacity=1.0, blend='normal', effects=None,
               collection=None, blur=None, soft=None, bounds=None, pixelate=None):
    """Straight stroke in frame px. Pass p1 and p2 separately or both in p1 (flat or nested), and supply width and color by keyword
    with packed points. The stroke has butt caps (`cap='square'` extends each end by
    width / 2). `dash=dict(pitch=px, duty=0..1, phase=px)`: lit length duty * pitch, a dash centred `phase` px from p1
    and every `pitch`. Exact box coverage for horizontal / vertical lines (sub-pixel positions and widths); a linear
    1-px-wide-footprint ramp on diagonals. Key with `key_line`. See `ring_layer` for `bounds` and the rest."""
    p1, p2 = _two_points(p1, p2)
    if width is None or color is None:
        raise TypeError('line_layer requires width and color')
    if cap not in ('butt', 'square'):
        raise ValueError("cap must be 'butt' or 'square'")
    d = dict(pitch=0.0, duty=0.5, phase=0.0)
    if dash:
        d.update(dash)
    vals = {'X1': p1[0], 'Y1': p1[1], 'X2': p2[0], 'Y2': p2[1], 'Width': width, 'Cap': 1.0 if cap == 'square' else 0.0,
            'Dash Pitch': d['pitch'], 'Dash Duty': d['duty'], 'Dash Phase': d['phase']}
    return _stroke_layer(name, ensure_line_group(), vals, color, bounds, z, opacity, blend, effects, collection, blur,
                         soft, pixelate)


def _key_stroke(layer, frame, sockets, opacity, interpolation, curve=None):
    node = layer.stroke if isinstance(layer, Layer) else _obj(layer).active_material.node_tree.nodes.get('Stroke')
    if node is None:
        raise ValueError('not a ring / line layer')
    for sock, v in sockets.items():
        if v is not None:
            key(node.inputs[sock], 'default_value', float(v), frame, interpolation, curve)
    if opacity is not None:
        key_opacity(layer, opacity, frame, interpolation, curve)


def key_ring(layer, frame=None, cx=None, cy=None, r=None, width=None, opacity=None, dash_count=None, dash_duty=None,
             dash_phase=None, interpolation=None, curve=None):
    """Keyframe a ring layer's state at `frame`; only the given values are keyed (hard cut by default).
    Two equal call forms: `key_ring(L, 10, cx=5, r=40)` (legacy, frame second) and `key_ring(L, cx=5, r=40, frame=10)`
    (convention: values by keyword, `frame=` by keyword). `curve` = CSS easing of the segment starting at this key, or
    `interpolation` (not both)."""
    _need_frame('key_ring', frame)
    _resolve_interp('key_ring', interpolation, curve)
    _key_stroke(layer, frame, {'CX': cx, 'CY': cy, 'R': r, 'Width': width, 'Dash Count': dash_count,
                               'Dash Duty': dash_duty, 'Dash Phase': dash_phase}, opacity, interpolation, curve)


def key_line(layer, frame=None, p1=None, p2=None, width=None, opacity=None, dash_pitch=None, dash_duty=None,
             dash_phase=None, interpolation=None, curve=None, *, endpoints=None):
    """Keyframe a line layer's state at `frame` (frame px, p1 / p2 separately or endpoints flat or nested); only the given values are keyed. Same two call
    forms, `curve` and `interpolation` rules as `key_ring`."""
    if endpoints is not None:
        if p1 is not None or p2 is not None:
            raise TypeError('give endpoints or p1/p2')
        p1, p2 = _two_points(endpoints)
    _need_frame('key_line', frame)
    _resolve_interp('key_line', interpolation, curve)
    _key_stroke(layer, frame, {'X1': p1[0] if p1 else None, 'Y1': p1[1] if p1 else None,
                               'X2': p2[0] if p2 else None, 'Y2': p2[1] if p2 else None, 'Width': width,
                               'Dash Pitch': dash_pitch, 'Dash Duty': dash_duty, 'Dash Phase': dash_phase},
                opacity, interpolation, curve)


# ---------------------------------------------------------------- key convention helpers (see CONTRACT.md)

def _resolve_interp(fn, interpolation, curve):
    """-> (blender interpolation of the inserted key, parsed curve or None). `interpolation=` and `curve=` are exclusive."""
    if curve is not None and interpolation is not None:
        raise ValueError(f'{fn}: pass curve= (CSS easing of the segment starting at this key) or interpolation= '
                         '(CONSTANT / LINEAR / BEZIER), not both')
    if curve is None:
        return (interpolation or 'CONSTANT'), None
    from . import anim
    c = anim.parse_curve(curve)
    return ('CONSTANT' if c == 'step' else 'LINEAR' if c == 'linear' else 'BEZIER'), c


def _curve_record(t, prop, frame, c):
    """Remember (c parsed) or forget (c None) the easing of the segment starting at the key at `frame` of `t.prop` in the
    ID property `k2d_anim_curves` (the store of `anim` / `fx`), then rebuild the handles."""
    from . import anim
    idb = t.id_data
    if c is None and anim._STORE not in idb:
        return
    path = anim._path(t, prop)
    data = json.loads(idb.get(anim._STORE, '{}'))
    rec = data.get(path, {})
    if c is None and not rec:
        return
    k = anim._fkey(frame)
    if c is None:
        rec.pop(k, None)
    else:
        rec[k] = c if isinstance(c, str) else list(c)
    if rec:
        data[path] = rec
    else:
        data.pop(path, None)
    idb[anim._STORE] = json.dumps(data)
    if rec:        # also after a hard key: its neighbour's handle must be rebuilt (a new key resets the handles beside it)
        anim._rebuild(t, prop)


def _need_frame(fn, frame):
    """`frame` of a multi-value key function must be a number; a clear error when the call forms get mixed up."""
    if isinstance(frame, bool) or not isinstance(frame, numbers.Real):
        raise TypeError(f'{fn}: frame must be a number, got {frame!r}. Convention: key_<thing>(target, <value(s)>, frame, '
                        'curve=None); several optional values: pass them by keyword and give frame= by keyword too')
    return frame


# ---------------------------------------------------------------- groups, mattes, animated blur

MATTE_MODES = ('alpha', 'alpha_inverted', 'luma', 'luma_inverted')
SIGMA_PROP = 'k2d_blur_sigma'     # keyed custom property: animated blur sigma (px, isotropic)
ADJUSTMENT_PROP = 'k2d_adjustment'
ADJUSTMENT_VISIBLE = 'k2d_adjustment_visible'
OPACITY_PROP = 'k2d_opacity'      # group opacity (keyable custom property)


def group(name, layers, z=None, opacity=1.0, blend='normal', blur=None, soft=None, collection=None, pixelate=None,
          effects=None):
    """Precomp: composite `layers` (Layers, text objects or other groups) together, then treat the result as one layer.

    The members keep their own z (order inside the group); `z` orders the group among its siblings (default: the lowest
    member z). Group `opacity` multiplies the combined premultiplied result (two overlapping members do not show through
    each other); `blend`, `blur` / `soft` / `pixelate` are applied once to that result, in the order blur, soft, pixelate,
    matte, opacity, blend; `effects` is a `blender2dkits.fx` stack run on the combined result before them (every effect in
    the compositor). Members are parented to an empty at the frame origin, so `key_position(group, x, y, frame)` moves them all
    (px offset). Nested groups work (a group is a valid member). A layer can belong to one group only. Returns a `Group`.
    Inside a group a non-normal member blends against the group's own (possibly transparent) content, not the scene.
    """
    blend = norm_blend(blend)
    if isinstance(layers, Group) or (isinstance(layers, bpy.types.Object) and _is_group(layers)):
        layers = [layers]
    members = [_obj(m) for m in layers]
    if not members:
        raise ValueError('a group needs at least one member')
    for o in members:
        if 'k2d_z' not in o:
            raise ValueError(f'{o.name!r} is not a blender2dkits layer')
        if o.get('k2d_group'):
            raise ValueError(f'{o.name!r} already belongs to group {o["k2d_group"]!r}; '
                             'pass the group handle or its empty to nest it')
    if z is None:
        z = min(o['k2d_z'] for o in members)
    obj = bpy.data.objects.new(name, None)
    obj.empty_display_type = 'PLAIN_AXES'
    obj['k2d_kind'] = 'group'
    obj['k2d_origin'] = (0.0, 0.0)
    obj[OPACITY_PROP] = float(opacity)
    register_layer(obj, z, blend, collection, blur, soft, pixelate)
    for o in members:
        top = _top(o)                       # a rigged member brings its pivot along: group -> pivot -> layer
        top.parent = obj
        top.matrix_parent_inverse = Matrix.Identity(4)     # the group empty is at the frame origin at rest
        o['k2d_group'] = obj.name
    if effects:
        from . import fx
        fx.set(obj, effects)
    return Group(obj, members)


def matte(target, source, mode='alpha', show_source=False):
    """Use `source`'s rendered result as the track matte of `target` (layers or groups).

    mode: 'alpha' (target * source alpha), 'alpha_inverted' (target * (1 - alpha)), 'luma' / 'luma_inverted'
    (Rec.709 luma 0.2126 R + 0.7152 G + 0.0722 B of the source's code values over black, i.e. of its premultiplied
    colour). The matte is the source as it would be seen (its own blur, matte, opacity and group content included, blend
    mode ignored); it scales all four premultiplied channels of the target after the target's blur and before its opacity
    and blend. The source is not drawn unless `show_source=True`. One matte per target; calling again replaces it.
    """
    if mode not in MATTE_MODES:
        raise ValueError(f'mode must be one of {MATTE_MODES}')
    t, s = _obj(target), _obj(source)
    for o in (t, s):
        if 'k2d_z' not in o:
            raise ValueError(f'{o.name!r} is not a blender2dkits layer or group')
    if t is s:
        raise ValueError('a layer cannot be its own matte')
    t['k2d_matte'], t['k2d_matte_mode'], t['k2d_matte_show'] = s.name, mode, bool(show_source)


def clear_matte(target):
    """Remove the target's track matte."""
    t = _obj(target)
    for p in ('k2d_matte', 'k2d_matte_mode', 'k2d_matte_show'):
        if p in t:
            del t[p]


def _key_prop(o, prop, value, frame, interpolation=None, curve=None):
    """Keyframe a float custom property of object `o` (the animation lives in the object's own action).
    `interpolation` (CONSTANT default) or `curve` (CSS easing of the segment starting here), never both."""
    interp, c = _resolve_interp('key', interpolation, curve)
    o[prop] = float(value)
    o.keyframe_insert(data_path=f'["{prop}"]', frame=frame)
    for fc in _fcurves(o.animation_data.action):
        if fc.data_path == f'["{prop}"]':
            for kp in fc.keyframe_points:
                if abs(kp.co[0] - frame) < 1e-4:
                    kp.interpolation = interp
    _curve_record(o, f'["{prop}"]', frame, c)


def _prop_animated(o, prop):
    ad = o.animation_data
    return bool(ad and ad.action and any(fc.data_path == f'["{prop}"]' for fc in _fcurves(ad.action)))


def key_blur(target, sigma_px, frame, interpolation=None, curve=None):
    """Keyframe the Gaussian sigma (px, isotropic) of a layer or group.

    The keys live on the object's custom property `k2d_blur_sigma` (Dope Sheet / Graph Editor, editable in the UI).
    `finalize` wires that property by a driver (Single Property, no Python) into a Value node, and
    `blender2dkits.blur.gaussian_calibrated` turns it into the Blur node Size at every frame with the same calibration table as
    static blur (Color Ramp node), so a keyed sigma of 4.78 renders like a static `blur=4.78` on that frame. When keys
    exist they replace `blur` for that layer; `soft` (if set) still applies after it. `curve` = CSS easing of the segment
    starting at this key (`anim.parse_curve`); or `interpolation`: CONSTANT (default, hard cut), LINEAR, BEZIER (not both).
    """
    sigma = float(sigma_px)
    if not math.isfinite(sigma) or sigma < 0:
        raise ValueError('sigma must be finite and non-negative')
    _key_prop(_obj(target), SIGMA_PROP, sigma, frame, interpolation, curve)


def clear_key_blur(target):
    """Remove the keyed blur sigma (and its keys) from a layer or group; static `blur` applies again."""
    o = _obj(target)
    path = f'["{SIGMA_PROP}"]'
    ad = o.animation_data
    if ad and ad.action:
        for layer in ad.action.layers:
            for strip in layer.strips:
                for bag in strip.channelbags:
                    for fc in [fc for fc in bag.fcurves if fc.data_path == path]:
                        bag.fcurves.remove(fc)
    if SIGMA_PROP in o:
        del o[SIGMA_PROP]


# ---------------------------------------------------------------- animation

def ensure_fcurve(owner, data_path, index=0):
    """Get or create an F-curve in the owner's active action slot (no key inserted).
    For a shader socket, pass its node tree and socket.path_from_id('default_value').
    index selects the array component (0 for a scalar)."""
    owner = as_object(owner)
    ad = owner.animation_data_create()
    if ad.action is None:
        ad.action = bpy.data.actions.new(owner.name)
    if ad.action_slot is None:
        ad.action_slot = ad.action.slots.new(owner.id_type, owner.name)
    return ad.action.fcurve_ensure_for_datablock(owner, data_path, index=index)


def _fcurves(action):
    for layer in getattr(action, 'layers', ()):
        for strip in layer.strips:
            for bag in strip.channelbags:
                yield from bag.fcurves


def set_interpolation(target='all', interpolation='CONSTANT'):
    """Set every keyframe's interpolation. target: 'all' (every action) or an ID/Layer (its animation_data action)."""
    if target == 'all':
        actions = list(bpy.data.actions)
    else:
        t = _obj(target)
        t = t.id_data if hasattr(t, 'id_data') else t
        ad = getattr(t, 'animation_data', None)
        actions = [ad.action] if ad and ad.action else []
    for a in actions:
        for fc in _fcurves(a):
            for kp in fc.keyframe_points:
                kp.interpolation = interpolation


def key(target, prop, value, frame, interpolation=None, curve=None):
    """Set `target.prop = value` and keyframe it at `frame`. target: any ID/struct with keyframe_insert, including
    node sockets (prop 'default_value'). Hard cut (CONSTANT) by default; `interpolation` (CONSTANT / LINEAR / BEZIER) applies
    to the key just inserted (and the pref is restored); `curve` = CSS easing of the segment starting at this key (a name, a
    4-tuple or 'cubic-bezier(...)', `anim.parse_curve`; stored in `k2d_anim_curves`). Not both."""
    interp, c = _resolve_interp('key', interpolation, curve)
    _key_raw(target, prop, value, frame, interp)
    _curve_record(_obj(target), prop, frame, c)


def _key_raw(target, prop, value, frame, interpolation):
    edit = bpy.context.preferences.edit
    old = edit.keyframe_new_interpolation_type
    edit.keyframe_new_interpolation_type = interpolation
    try:
        t = _obj(target)
        setattr(t, prop, value)
        t.keyframe_insert(data_path=prop, frame=frame)
    finally:
        edit.keyframe_new_interpolation_type = old
    _set_key_interpolation(t, prop, frame, interpolation)


def _set_key_interpolation(t, prop, frame, interpolation):
    """Set the interpolation of the key just inserted. The user preference is not honoured for node-socket
    properties (they came out Bezier), so it is set on the key itself."""
    idb = t.id_data
    ad = getattr(idb, 'animation_data', None)
    if not (ad and ad.action):
        return
    path = prop if t is idb else t.path_from_id(prop)
    for fc in _fcurves(ad.action):
        if fc.data_path == path:
            for kp in fc.keyframe_points:
                if abs(kp.co[0] - frame) < 1e-4:
                    kp.interpolation = interpolation


def _render_members(o, sc):
    """Render visibility on an ordinary precomp reaches the drawable leaves, including beneath adjustments."""
    if _is_group(o):
        for child in sc.objects:
            if child.get('k2d_group') == o.name:
                yield from _render_members(child, sc)
    else:
        yield o


def visible(target, first, last=None, scene=None, interpolation='CONSTANT', *, children='replace'):
    """Show the layer only on frames first..last (inclusive; last=None -> scene end).
    On groups, children='intersect' also keeps each child's existing visibility schedule."""
    sc = scene or bpy.context.scene
    o = _obj(target)
    last = sc.frame_end if last is None else last
    if ADJUSTMENT_PROP in o:
        return show(o, [(first, last)], sc, interpolation)
    _check_children(children)
    if _is_group(o):
        if children == 'intersect':
            return show(o, [(first, last)], sc, interpolation, children=children)
        for m in _render_members(o, sc):
            _warn_visibility(m, o)
            _visible_range(m, first, last, sc, interpolation)
            m[VIS_OWNER_PROP] = o.name
        return o
    _visible_range(o, first, last, sc, interpolation)
    o[VIS_OWNER_PROP] = o.name
    return o


def _visible_range(o, first, last, sc, interpolation):
    for prop in ('hide_render', 'hide_viewport'):
        if first > sc.frame_start:
            key(o, prop, True, sc.frame_start, interpolation)
        key(o, prop, False, first, interpolation)
        if last < sc.frame_end:
            key(o, prop, True, last + 1, interpolation)


_WARNED = set()      # one-time warnings of this session (clear it to see them again)


def _warn_once(tag, msg, stacklevel=3):
    if tag not in _WARNED:
        _WARNED.add(tag)
        warnings.warn(msg, UserWarning, stacklevel=stacklevel)


def _location_animated(o):
    ad = o.animation_data
    return bool(ad and ad.action and any(fc.data_path == 'location' for fc in _fcurves(ad.action)))


def _has_transform(o):
    """True when the object has an `anim` pivot or its own rotation / scale (set or keyed)."""
    if RIG_PROP in o:
        return True
    if any(abs(a) > 1e-9 for a in o.rotation_euler) or any(abs(v - 1.0) > 1e-9 for v in o.scale):
        return True
    ad = o.animation_data
    return bool(ad and ad.action and any(fc.data_path in ('rotation_euler', 'scale') for fc in _fcurves(ad.action)))


REST_PROP = 'k2d_rest_loc'   # position (BU) of the layer when it was first keyed by key_position / key_offset


def _note_rest(o):
    if REST_PROP not in o and not _location_animated(o):
        o[REST_PROP] = [float(v) for v in o.location]


def key_position(target, x, y, frame, interpolation=None, curve=None):
    """Keyframe the layer position in the layer's OWN coordinates (the object's `location`, i.e. before any `anim` pivot
    rotation / scale). Rect layers: (x, y) = top-left px of the plane. Poly layers: (x, y) = offset px from the polygon's
    authored position. Groups: px offset, every member moves. Hard cut by default; `curve` = CSS easing of the segment
    starting here (or `interpolation`, not both).

    On a layer that has an `anim` pivot or a rotation / scale this offsets inside the rotated / scaled frame: a warning
    (once per session) says so. To move such a layer on screen use `anim.key_position(layer, x, y, frame)` (puts the anchor at
    frame px (x, y)); for a plain offset in px from the layer's authored position, `core.key_offset`."""
    o = _obj(target)
    if _has_transform(o):
        _warn_once('key_position', 'core.key_position moves the layer inside its own (pre-transform) frame, but this layer has '
                   'an anim pivot / rotation / scale, so the result is rotated / scaled with it. For a move on screen use '
                   "anim.key_position(layer, x, y, frame); for an offset in the layer's own coordinates use core.key_offset "
                   '(no warning).')
    _note_rest(o)
    ox, oy = o['k2d_origin']
    key(o, 'location', ((x + ox) * S, -(y + oy) * S, o.location.z), frame, interpolation, curve)


def key_offset(target, dx, dy, frame, interpolation=None, curve=None):
    """Keyframe an offset (dx, dy) px, y down, from the layer's authored position, in the layer's OWN coordinates (before any
    `anim` pivot rotation / scale: it travels, turns and scales with the pivot). Same as `key_position` for poly layers and
    groups; for rect / image layers `key_offset(L, 0, 0, f)` is the authored place, where `key_position` takes an absolute
    top-left. Never warns. The authored position is the one the layer had when it was first keyed by `key_position` /
    `key_offset` (location keyed by other means first: ValueError). Hard cut by default; `curve` or `interpolation`."""
    o = _obj(target)
    _note_rest(o)
    rest = o.get(REST_PROP)
    if rest is None:
        raise ValueError(f'{o.name}: its location was keyed before key_offset, so the authored position is unknown; '
                         'use key_position or clear the location keys first')
    key(o, 'location', (rest[0] + dx * S, rest[1] - dy * S, o.location.z), frame, interpolation, curve)


def key_opacity(target, value, frame, interpolation=None, curve=None):
    """Keyframe layer opacity (0..1) on the material's "Opacity" node; for a group, on its `k2d_opacity` property.
    Hard cut by default; `curve` = CSS easing of the segment starting here (or `interpolation`, not both)."""
    if _is_group(_obj(target)):
        _key_prop(_obj(target), OPACITY_PROP, value, frame, interpolation, curve)
        return
    if isinstance(target, Layer):
        sock = target.opacity_socket
    else:
        sock = _obj(target).active_material.node_tree.nodes['Opacity'].inputs[1]
    key(sock, 'default_value', value, frame, interpolation, curve)


def _remove_fcurves(o, paths):
    ad = o.animation_data
    if not (ad and ad.action):
        return
    for layer in ad.action.layers:
        for strip in layer.strips:
            for bag in strip.channelbags:
                for fc in [fc for fc in bag.fcurves if fc.data_path in paths]:
                    bag.fcurves.remove(fc)


def _frame_runs(frames):
    """frames spec -> sorted list of inclusive runs [(first, last)]. An int is one frame; a `range` or a 2-tuple /
    2-list *inside* the spec is an inclusive range; any other item is a single frame (numpy ints fine)."""
    if isinstance(frames, (int, float)) or hasattr(frames, '__index__'):
        frames = [frames]
    out = set()
    for it in frames:
        if isinstance(it, range):
            out.update(it)
        elif isinstance(it, (tuple, list)):
            if len(it) != 2:
                raise ValueError('a range inside `frames` is (first, last)')
            out.update(range(int(it[0]), int(it[1]) + 1))
        else:
            out.add(int(it))
    runs = []
    for f in sorted(out):
        if runs and f == runs[-1][1] + 1:
            runs[-1][1] = f
        else:
            runs.append([f, f])
    return [tuple(r) for r in runs]


def _check_children(children):
    if children not in ('intersect', 'replace'):
        raise ValueError("children must be 'replace' or 'intersect'")


def _visibility_curves(obj):
    ad = obj.animation_data
    if ad and ad.action and ad.action_slot:
        for layer in ad.action.layers:
            for strip in layer.strips:
                bag = strip.channelbag(ad.action_slot)
                if bag:
                    for fc in bag.fcurves:
                        if fc.data_path in ('hide_render', 'hide_viewport'):
                            yield bag, fc


VIS_OWNER_PROP = 'k2d_vis_owner'


def _warn_visibility(obj, group):
    if obj.get(VIS_OWNER_PROP) == group.name:
        return
    if any(len(fc.keyframe_points) for _, fc in _visibility_curves(obj)):
        warnings.warn(f"Group visibility overwrites keys on {obj.name!r}. "
                      "Use children='intersect' or group opacity to keep its schedule.", stacklevel=3)


def _show_object(obj, runs, sc, interpolation, intersect=False):
    curves = {fc.data_path: (bag, fc) for bag, fc in _visibility_curves(obj)}
    for prop in ('hide_render', 'hide_viewport'):
        selected = runs
        bag, fc = curves.get(prop, (None, None))
        if intersect:
            if fc is not None and not fc.mute:
                selected = _frame_runs(f for a, b in runs for f in range(a, b + 1)
                                       if fc.evaluate(f) < 0.5)
            elif getattr(obj, prop):
                selected = []
        if fc is not None:
            bag.fcurves.remove(fc)
        if not selected or selected[0][0] > sc.frame_start:
            key(obj, prop, True, sc.frame_start, interpolation)
        elif intersect:
            key(obj, prop, True, selected[0][0] - 1, interpolation)
        for a, b in selected:
            key(obj, prop, False, a, interpolation)
            key(obj, prop, True, b + 1, interpolation)


def show(target, frames, scene=None, interpolation='CONSTANT', *, children='replace'):
    """Recommended visibility API: the layer (or group, every member) is rendered ONLY on `frames`.

    `frames`: an int, a list / set / `range` of ints, or a list mixing ints and inclusive `(first, last)` ranges, e.g.
    `show(L, [(3, 5), 9, 12])` = frames 3, 4, 5, 9, 12 (a bare top-level tuple `(3, 5)` is the two frames 3 and 5,
    not a range; write `[(3, 5)]` or `range(3, 6)`). Frames not listed are hidden, including all frames before the first
    and after the last. On ordinary groups children='replace' replaces descendant visibility keys;
    children='intersect' restricts each descendant's existing schedule to the requested frames. On an
    adjustment it keys only the effect bypass, preserving child visibility and adjustment opacity. Default hard cuts.

    `visible` vs opacity: `show` / `visible` flip the object's render toggle (`hide_render`, `hide_viewport`): a hidden layer
    is not drawn at all (and costs nothing). Opacity (`key_opacity`, the material's Opacity node, or `k2d_opacity` for a
    group) only scales the alpha of a layer that is drawn, and is the one to fade with. A layer is seen when it is shown
    AND its opacity is above 0; the two multiply and never interfere. Use `show` for appear / disappear, `key_opacity` for
    flashes, fades and dimming. (`visible(layer, first, last)` is the older single-range form of `show`.)"""
    sc = scene or bpy.context.scene
    o = _obj(target)
    runs = _frame_runs(frames)
    if ADJUSTMENT_PROP in o:
        _remove_fcurves(o, (f'["{ADJUSTMENT_VISIBLE}"]',))
        if not runs or runs[0][0] > sc.frame_start:
            _key_prop(o, ADJUSTMENT_VISIBLE, 0, sc.frame_start, interpolation)
        for a, b in runs:
            _key_prop(o, ADJUSTMENT_VISIBLE, 1, a, interpolation)
            _key_prop(o, ADJUSTMENT_VISIBLE, 0, b + 1, interpolation)
        return o
    _check_children(children)
    if _is_group(o):
        for m in _render_members(o, sc):
            if children == 'replace':
                _warn_visibility(m, o)
            _show_object(m, runs, sc, interpolation, intersect=children == 'intersect')
            m[VIS_OWNER_PROP] = o.name
    else:
        _show_object(o, runs, sc, interpolation)
        o[VIS_OWNER_PROP] = o.name
    return o


def key_table(target, prop_or_socket, table, interpolation=None, curve=None):
    """Key a value table `{frame: value}` in one call (hard cuts by default).

    `prop_or_socket` picks what is keyed on `target`:
    - a node socket (e.g. `mask.socket('Offset X')`, `layer.stroke.inputs['R']`): its `default_value`;
    - `'opacity'` (layer or group, `key_opacity`), `'blur'` (`key_blur`), `'position'` (value `(x, y)`, `key_position`);
    - on a mask handle (`target.socket` exists): the name of a group input (`'Win X0'`, `'Feather'`, ...);
    - on a ring / line layer: a stroke input name or its lower-case alias (`'r'`, `'width'`, `'cx'`, `'x1'`, ...);
    - any other string: an RNA property of the object / ID (value may be a tuple for vectors, e.g. `'location'`).
    Values are keyed in frame order, so a table can be given in any order. `curve` (or `interpolation`, not both) applies to
    every key, i.e. to every segment. Returns `target`."""
    _resolve_interp('key_table', interpolation, curve)
    items = sorted((int(f), v) for f, v in table.items())
    p = prop_or_socket
    if isinstance(p, bpy.types.NodeSocket):
        for f, v in items:
            key(p, 'default_value', v, f, interpolation, curve)
        return target
    if p == 'position':
        for f, (x, y) in items:
            key_position(target, x, y, f, interpolation, curve)
        return target
    fn = {'opacity': key_opacity, 'blur': key_blur}.get(p)
    if fn is not None:
        for f, v in items:
            fn(target, v, f, interpolation, curve)
        return target
    if hasattr(target, 'socket') and hasattr(target, 'kind'):          # blender2dkits.mask handle
        for f, v in items:
            key(target.socket(p), 'default_value', float(v), f, interpolation, curve)
        return target
    node = target.stroke if isinstance(target, Layer) else None
    if node is not None:
        names = {n.lower().replace(' ', '_'): n for n in node.inputs.keys()}
        sock = p if p in node.inputs else names.get(str(p).lower())
        if sock is not None:
            for f, v in items:
                key(node.inputs[sock], 'default_value', float(v), f, interpolation, curve)
            return target
    o = _obj(target)
    for f, v in items:
        key(o, p, v, f, interpolation, curve)
    return target


# ---------------------------------------------------------------- compositor / render / save

_EPS = 1e-6
# modes that are one Mix node: name -> (Mix blend_type, swap inputs). hard-light is overlay with backdrop and source swapped.
_MIX_MODES = {'multiply': ('MULTIPLY', False), 'screen': ('SCREEN', False), 'overlay': ('OVERLAY', False),
              'darken': ('DARKEN', False), 'lighten': ('LIGHTEN', False), 'color-dodge': ('DODGE', False),
              'hard-light': ('OVERLAY', True), 'difference': ('DIFFERENCE', False), 'exclusion': ('EXCLUSION', False),
              'add': ('ADD', False)}
_MIX_CLAMP = {'add'}   # clamped Mix (8-bit AE Add saturates at white)


def _lum(g, c):
    """W3C Lum of an [r, g, b] list of float sockets."""
    return g.op('ADD', g.op('ADD', g.op('MULTIPLY', c[0], .3), g.op('MULTIPLY', c[1], .59)), g.op('MULTIPLY', c[2], .11))


def _min3(g, c):
    return g.op('MINIMUM', g.op('MINIMUM', c[0], c[1]), c[2])


def _max3(g, c):
    return g.op('MAXIMUM', g.op('MAXIMUM', c[0], c[1]), c[2])


def _set_lum(g, c, lum):
    """W3C SetLum(c, lum) incl. ClipColor. The two ClipColor scalings (n < 0, x > 1) are one multiplier min(1, k_n, k_x):
    exact, see docs/notes/blend_modes.md."""
    d = g.op('SUBTRACT', lum, _lum(g, c))
    c = [g.op('ADD', v, d) for v in c]
    n, x = _min3(g, c), _max3(g, c)
    k_n = g.op('MINIMUM', g.op('DIVIDE', lum, g.op('MAXIMUM', g.op('SUBTRACT', lum, n), _EPS)), 1.0)
    k_x = g.op('MINIMUM', g.op('DIVIDE', g.op('SUBTRACT', 1.0, lum), g.op('MAXIMUM', g.op('SUBTRACT', x, lum), _EPS)), 1.0)
    k = g.op('MINIMUM', k_n, k_x)
    return [g.op('ADD', lum, g.op('MULTIPLY', g.op('SUBTRACT', v, lum), k)) for v in c]


def _sat(g, c):
    return g.op('SUBTRACT', _max3(g, c), _min3(g, c))


def _set_sat(g, c, sat):
    """W3C SetSat without the max/mid/min branches: per channel (c - min) * sat / max(max - min, eps)."""
    mn = _min3(g, c)
    rng = g.op('MAXIMUM', g.op('SUBTRACT', _max3(g, c), mn), _EPS)
    return [g.op('MULTIPLY', g.op('DIVIDE', g.op('SUBTRACT', v, mn), rng), sat) for v in c]


def _net_color_burn(g, cb, cs):
    # W3C: 1 - min(1, (1 - cb) / cs); the eps keeps cs = 0 finite (cb = 1 -> 1, otherwise 0), as W3C says
    return [g.op('SUBTRACT', 1.0, g.op('MINIMUM', g.op('DIVIDE', g.op('SUBTRACT', 1.0, b), g.op('MAXIMUM', s, _EPS)), 1.0))
            for b, s in zip(cb, cs)]


def _net_soft_light(g, cb, cs):
    """W3C soft light per channel (incl. the dark cubic D(cb))."""
    out = []
    for v, s in zip(cb, cs):
        twice = g.op('SUBTRACT', g.op('MULTIPLY', s, 2), 1)
        pos, neg = g.op('MAXIMUM', twice, 0), g.op('MINIMUM', twice, 0)
        cubic = g.op('MULTIPLY', g.op('ADD', g.op('MULTIPLY', g.op('SUBTRACT', g.op('MULTIPLY', 16, v), 12), v), 4), v)
        root = g.op('SQRT', v)
        d = g.op('ADD', root, g.op('MULTIPLY', g.op('LESS_THAN', v, .25), g.op('SUBTRACT', cubic, root)))
        light = g.op('MULTIPLY', pos, g.op('SUBTRACT', d, v))
        dark = g.op('MULTIPLY', neg, g.op('MULTIPLY', v, g.op('SUBTRACT', 1, v)))
        out.append(g.op('ADD', v, g.op('ADD', dark, light)))
    return out


_NETS = {
    'color-burn': _net_color_burn,
    'soft-light': _net_soft_light,
    'hue': lambda g, cb, cs: _set_lum(g, _set_sat(g, cs, _sat(g, cb)), _lum(g, cb)),
    'saturation': lambda g, cb, cs: _set_lum(g, _set_sat(g, cb, _sat(g, cs)), _lum(g, cb)),
    'color': lambda g, cb, cs: _set_lum(g, cs, _lum(g, cb)),
    'luminosity': lambda g, cb, cs: _set_lum(g, cb, _lum(g, cs)),
}


def ensure_blend_group(mode):
    """Compositor node group ``blender2dkits.blend_<mode>`` (hyphens become underscores: ``blend_color_burn``), created once,
    then returned. For the six modes that need a Math network: color-burn, soft-light, hue, saturation, color, luminosity.
    Inputs Backdrop, Source (straight RGB code values); output Color = W3C B(cb, cs), alpha 1. The caller mixes it by the
    source alpha (`_blend_over`)."""
    mode = norm_blend(mode)
    if mode not in _NETS:
        raise ValueError(f'{mode!r} is a single Mix node, it has no node group (groups: {tuple(_NETS)})')
    name = 'blender2dkits.blend_' + mode.replace('-', '_')
    grp = bpy.data.node_groups.get(name)
    if grp is not None:
        return grp
    grp = bpy.data.node_groups.new(name, 'CompositorNodeTree')
    for label, io in (('Backdrop', 'INPUT'), ('Source', 'INPUT'), ('Color', 'OUTPUT')):
        s = grp.interface.new_socket(name=label, in_out=io, socket_type='NodeSocketColor')
        if io == 'INPUT':
            s.default_value = (0, 0, 0, 1)
    g = Graph(grp)
    gi, go = g.node('NodeGroupInput'), g.node('NodeGroupOutput')
    parts = []
    for label in ('Backdrop', 'Source'):
        sep = g.node('CompositorNodeSeparateColor')
        put(grp, sep.inputs[0], gi.outputs[label])
        parts.append([sep.outputs[i] for i in range(3)])
    res = _NETS[mode](g, *parts)
    join = g.node('CompositorNodeCombineColor', f'W3C {mode}')
    for i in range(3):
        put(grp, join.inputs[i], res[i])
    put(grp, join.inputs[3], 1.0)
    put(grp, go.inputs[0], join.outputs[0])
    gi.location, go.location = (-1200, 0), (400, 0)
    return grp


def _blend_group_node(g, mode, base_rgb, src_rgb):
    n = g.node('CompositorNodeGroup', f'W3C {mode}')
    n.node_tree = ensure_blend_group(mode)
    put(g.tree, n.inputs['Backdrop'], base_rgb)
    put(g.tree, n.inputs['Source'], src_rgb)
    return n.outputs['Color']


def _blend_over(g, base, img, mode):
    """Blend a pass (premultiplied RGBA) onto `base` with a non-normal CSS mode (W3C formulas on code values): blend the
    straight source colour with the backdrop, mix by the source alpha, keep the backdrop alpha. Opaque backdrop assumed."""
    mode = norm_blend(mode)
    un = g.node('CompositorNodePremulKey', 'Straight')
    un.inputs['Type'].default_value = 'To Straight'
    put(g.tree, un.inputs[0], img)
    sep = g.node('CompositorNodeSeparateColor')
    put(g.tree, sep.inputs[0], un.outputs[0])
    a = sep.outputs[3]
    if mode in _MIX_MODES:
        kind, swap = _MIX_MODES[mode]
        pair = (un.outputs[0], base) if swap else (base, un.outputs[0])
        # fac 1: Blender folds fac into some modes (dodge), so the mix by alpha is a separate node below
        blended = g.mix(pair[0], pair[1], 1.0, kind)
        if mode in _MIX_CLAMP:
            blended.node.use_clamp = True
    else:
        blended = _blend_group_node(g, mode, base, un.outputs[0])
    out = g.mix(base, blended, a, 'MIX')
    # keep the backdrop alpha
    sb = g.node('CompositorNodeSeparateColor')
    put(g.tree, sb.inputs[0], base)
    sa = g.node('CompositorNodeSetAlpha')
    sa.inputs['Type'].default_value = 'Replace Alpha'
    put(g.tree, sa.inputs[0], out)
    put(g.tree, sa.inputs[1], sb.outputs[3])
    return sa.outputs[0]


_PIXELATE_FORCE_GENERAL = False     # tests: build square cells with the general network too (normally the Pixelate node)


def _shift(g, img, dx, dy):
    """out(p) = img(p + (dx, dy)) in buffer pixels (+y up), exact integer shift, transparent outside the frame."""
    n = g.node('CompositorNodeTranslate')
    put(g.tree, n.inputs[0], img)
    n.inputs['X'].default_value, n.inputs['Y'].default_value = -float(dx), -float(dy)
    n.inputs['Interpolation'].default_value = 'Nearest'
    return n.outputs[0]


def _add_rgb(g, a, b):
    return g.mix(a, b, 1.0, 'ADD')


def _window_sum(g, img, n, axis):
    """out(p) = sum of img over the n pixels p, p+1, ..., p+n-1 along `axis` (0 = x, 1 = y), RGB only (the Mix node takes the
    alpha of its first input). Binary doubling: O(log n) nodes."""
    size, cur, acc, offset = 1, img, None, 0
    while True:
        if n & size:
            term = cur if offset == 0 else _shift(g, cur, offset if axis == 0 else 0, offset if axis == 1 else 0)
            acc = term if acc is None else _add_rgb(g, acc, term)
            offset += size
        if size * 2 > n:
            return acc
        cur = _add_rgb(g, cur, _shift(g, cur, size if axis == 0 else 0, size if axis == 1 else 0))
        size *= 2


def _cell_mean(g, img, cx, cy, width, height):
    """Mean of premultiplied RGBA over cx x cy cells whose grid starts at the buffer's (0, 0) (any cx, cy >= 1; cells cut by
    the frame edge average what is inside). Window sum at every pixel (x and y passes, RGB and alpha as two chains), sampled
    at each pixel's cell origin with an exact Displace, divided by the number of in-frame pixels of that cell."""
    sep = g.node('CompositorNodeSeparateColor')
    put(g.tree, sep.inputs[0], img)
    rgb = g.node('CompositorNodeCombineColor')
    alpha = g.node('CompositorNodeCombineColor')
    for i in range(3):
        put(g.tree, rgb.inputs[i], sep.outputs[i])
        put(g.tree, alpha.inputs[i], sep.outputs[3])
    rgb.inputs[3].default_value = alpha.inputs[3].default_value = 1.0
    sums = []
    for chain in (rgb.outputs[0], alpha.outputs[0]):
        v = chain
        if cx > 1:
            v = _window_sum(g, v, cx, 0)
        if cy > 1:
            v = _window_sum(g, v, cy, 1)
        sums.append(v)
    s_rgb, s_a = g.node('CompositorNodeSeparateColor'), g.node('CompositorNodeSeparateColor')
    put(g.tree, s_rgb.inputs[0], sums[0])
    put(g.tree, s_a.inputs[0], sums[1])
    both = g.node('CompositorNodeCombineColor', 'Window sums')
    for i in range(3):
        put(g.tree, both.inputs[i], s_rgb.outputs[i])
    put(g.tree, both.inputs[3], s_a.outputs[0])
    # per-pixel cell geometry from the pixel coordinates
    co = g.node('CompositorNodeImageCoordinates')
    put(g.tree, co.inputs[0], img)
    xyz = g.node('ShaderNodeSeparateXYZ')
    g.tree.links.new(co.outputs['Pixel'], xyz.inputs[0])
    ix, iy = g.op('FLOOR', xyz.outputs[0]), g.op('FLOOR', xyz.outputs[1])
    # x mod cx. The compositor's Math MODULO divides on the GPU (x * (1 / y)), so an exact multiple (33 mod 33) can come
    # out as 33 instead of 0: take the modulo of (i + 0.5), which is never near a multiple, and round back to a whole pixel.
    mx = g.op('ROUND', g.op('SUBTRACT', g.op('MODULO', g.op('ADD', ix, .5), float(cx)), .5))
    my = g.op('ROUND', g.op('SUBTRACT', g.op('MODULO', g.op('ADD', iy, .5), float(cy)), .5))
    disp = g.node('ShaderNodeCombineXYZ')
    g.tree.links.new(mx, disp.inputs[0])
    g.tree.links.new(my, disp.inputs[1])
    at_origin = g.node('CompositorNodeDisplace', 'To cell origin')
    put(g.tree, at_origin.inputs[0], both.outputs[0])
    g.tree.links.new(disp.outputs[0], at_origin.inputs['Displacement'])
    at_origin.inputs['Interpolation'].default_value = 'Nearest'
    cnt_x = g.op('MINIMUM', float(cx), g.op('SUBTRACT', float(width), g.op('SUBTRACT', ix, mx)))
    cnt_y = g.op('MINIMUM', float(cy), g.op('SUBTRACT', float(height), g.op('SUBTRACT', iy, my)))
    inv = g.op('DIVIDE', 1.0, g.op('MULTIPLY', cnt_x, cnt_y))
    return _scale_rgba(g, at_origin.outputs[0], inv)


def _pixelate(g, img, cx, cy, width, height):
    """Mean of the premultiplied RGBA over cx x cy cells, grid anchored at the frame's top-left (0, 0). Square cells use the
    compositor's Pixelate node (measured: exact box mean for any whole size, grid from the buffer's bottom-left, so the frame
    is flipped around it); other shapes use `_cell_mean`. See docs/reference/composition/core.md."""
    flip = g.node('CompositorNodeFlip', 'Top-left grid')
    flip.inputs['Flip Y'].default_value = True
    put(g.tree, flip.inputs[0], img)
    if cx == cy and not _PIXELATE_FORCE_GENERAL:
        px = g.node('CompositorNodePixelate', f'Pixelate {cx}')
        put(g.tree, px.inputs[0], flip.outputs[0])
        px.inputs['Size'].default_value = cx
        out = px.outputs[0]
    else:
        out = _cell_mean(g, flip.outputs[0], cx, cy, width, height)
    back = g.node('CompositorNodeFlip', 'Flip back')
    back.inputs['Flip Y'].default_value = True
    put(g.tree, back.inputs[0], out)
    return back.outputs[0]


def _drive(socket, obj, prop):
    """Drive a float socket's default_value from the custom property `prop` of `obj` (Single Property variable)."""
    fc = socket.driver_add('default_value')
    for m in list(fc.modifiers):
        fc.modifiers.remove(m)
    d = fc.driver
    d.type = 'SUM'
    v = d.variables.new()
    v.name = 'v'
    v.type = 'SINGLE_PROP'
    v.targets[0].id_type = 'OBJECT'
    v.targets[0].id = obj
    v.targets[0].data_path = f'["{prop}"]'


def _prop_socket(g, obj, prop, label):
    """Float socket carrying obj[prop]: a plain value, or driven by the property when it is keyframed."""
    n = g.node('ShaderNodeMath', label)
    n.operation = 'ADD'
    n.inputs[0].default_value = float(obj.get(prop, 0.0))
    n.inputs[1].default_value = 0.0
    if _prop_animated(obj, prop):
        _drive(n.inputs[0], obj, prop)
    return n.outputs[0]


def _scale_rgba(g, img, factor):
    """img (premultiplied RGBA) times a float socket on all four channels."""
    sep = g.node('CompositorNodeSeparateColor')
    put(g.tree, sep.inputs[0], img)
    join = g.node('CompositorNodeCombineColor', 'Matte / opacity')
    for i in range(4):
        put(g.tree, join.inputs[i], g.op('MULTIPLY', sep.outputs[i], factor))
    return join.outputs[0]


def _matte_factor(g, src_img, mode):
    sep = g.node('CompositorNodeSeparateColor')
    put(g.tree, sep.inputs[0], src_img)
    if mode.startswith('alpha'):
        m = sep.outputs[3]
    else:
        m = g.op('ADD', g.op('ADD', g.op('MULTIPLY', sep.outputs[0], 0.2126), g.op('MULTIPLY', sep.outputs[1], 0.7152)),
                 g.op('MULTIPLY', sep.outputs[2], 0.0722))
    return g.op('SUBTRACT', 1.0, m) if mode.endswith('inverted') else m


class _Unit:
    """One thing in a stack: a run of plain layers sharing a pass, a single layer with its own pass, or a group."""
    __slots__ = ('objs', 'group', 'sub', 'mergeable', 'pass_name', 'image')

    def __init__(self, objs, group=False):
        self.objs, self.group, self.sub, self.mergeable, self.pass_name, self.image = objs, group, [], False, None, None

    @property
    def primary(self):
        return self.objs[0] if self.objs else None


def _warn_disabled_adjustment_passes(scene):
    disabled = {vl.name for vl in scene.view_layers if not vl.use}
    if not disabled or not any(ADJUSTMENT_PROP in o for o in scene.objects):
        return
    tree = comp_tree(scene)
    if tree is None:
        return
    missing = sorted({n.layer for n in tree.nodes if n.bl_idname == 'CompositorNodeRLayers'
                      and n.layer in disabled and n.scene in (None, scene) and n.outputs['Image'].is_linked})
    if missing:
        warnings.warn(f'{scene.name}: disabled ViewLayer input(s) {", ".join(missing)} in the adjustment composite '
                      'can truncate the image. Keep referenced passes enabled and use core.show on source layers '
                      'to skip drawing them.', stacklevel=2)


def finalize(scene=None):
    """(Re)build passes and the compositor from the layers. Idempotent; called by render() and save().

    Consecutive plain `normal` layers share one Eevee view layer (blended in z order by Eevee). Every non-normal,
    blurred, pixelated or matte-related layer is rendered in its own view layer, blurred there (blender2dkits.blur), pixelated, and blended onto the
    stack below in the compositor, on code values (the 16 CSS modes, W3C formulas; the backdrop is assumed opaque).
    A group's members are stacked the same way on a transparent backdrop; the group result then gets blur, soft, pixelate, matte,
    opacity and blend like a layer. The last node decodes sRGB -> scene linear.
    """
    return _finalize(scene)


def _finalize(scene=None, tap=None):
    """`finalize`; `tap=(object name, effect index)` builds a different compositor for `bake`: its output is the premultiplied
    pass of that layer (or the composite of that group's members) after its effects BEFORE the given index, raw (no sRGB decode,
    no blur / matte / opacity / blend), and only the view layers that image needs are enabled."""
    from . import fx
    sc = scene or bpy.context.scene
    objs = sorted((o for o in sc.objects if 'k2d_z' in o), key=lambda o: (o['k2d_z'], o.name))
    for o in objs:
        if 'k2d_fx' in o and not fx.material_in_sync(o):      # e.g. a text layer whose object / material was replaced
            fx.ensure_material(o)
    by_name = {o.name: o for o in objs}
    children = {}
    for o in objs:
        gname = o.get('k2d_group')
        children.setdefault(gname if gname in by_name else None, []).append(o)
    matte_of = {o.name: by_name[o['k2d_matte']] for o in objs if o.get('k2d_matte') in by_name}
    shown_src = {t['k2d_matte'] for t in objs if t.get('k2d_matte') in by_name and t.get('k2d_matte_show')}
    sources = {t.name for t in matte_of.values()}
    passes = []    # layer units, one view layer each

    def plan(scope):
        units = []
        for o in scope:
            if _is_group(o):
                u = _Unit([o], group=True)
                u.sub = plan(children.get(o.name, []))
                units.append(u)
                continue
            blur_, soft_ = layer_blur(o)
            plain = (norm_blend(o['k2d_blend']) == 'normal' and blur_ is None and soft_ is None and SIGMA_PROP not in o
                     and PIXELATE_PROP not in o and not fx.has_comp(o)
                     and o.name not in matte_of and o.name not in sources)
            if plain and units and units[-1].mergeable:
                units[-1].objs.append(o)
            else:
                u = _Unit([o])
                u.mergeable = plain
                passes.append(u)
                units.append(u)
        return units

    top = plan(children.get(None, []))
    if not passes:
        empty = _Unit([])
        passes.append(empty)
        if not top:
            top = [empty]
    # clean previous passes
    for vl in list(sc.view_layers)[1:]:
        sc.view_layers.remove(vl)
    for c in [c for c in bpy.data.collections if c.name.startswith('k2d_pass_')]:
        for o in list(c.objects):
            c.objects.unlink(o)
            if not o.users_collection:
                sc.collection.objects.link(o)
        bpy.data.collections.remove(c)
    for i, u in enumerate(passes):
        u.pass_name = name = f'k2d_pass_{i}'
        c = bpy.data.collections.new(name)
        sc.collection.children.link(c)
        for o in u.objs:
            for old in list(o.users_collection):
                old.objects.unlink(o)
            c.objects.link(o)
        vl = sc.view_layers[0] if i == 0 else sc.view_layers.new(name)
        vl.name = name
        vl.use = True
    for vl in sc.view_layers:
        for lc in vl.layer_collection.children:
            lc.exclude = lc.name != vl.name
    # compositor
    tree = comp_tree(sc)
    tree.animation_data_clear()      # drivers of the previous build
    tree.nodes.clear()
    g = Graph(tree)
    unit_of = {}

    def index(units):
        for u in units:
            for o in u.objs:
                unit_of[o.name] = u
            index(u.sub)
    index(top)
    building = set()

    def transparent(label):
        n = g.node('CompositorNodeRGB', label)
        n.outputs[0].default_value = (0, 0, 0, 0)
        return n.outputs[0]

    def image(u):
        if u.image is not None:
            return u.image
        o = u.primary
        key_ = o.name if o is not None else ''
        if key_ in building:
            raise ValueError(f'track matte loop through {key_!r}')
        building.add(key_)
        if u.group:
            img = stack(u.sub) or transparent('Empty group')
            unadjusted = img
        else:
            rl = g.node('CompositorNodeRLayers', u.pass_name)
            rl.layer = u.pass_name
            img = rl.outputs['Image']
        if o is not None and tap is not None and o.name == tap[0]:
            img = fx.apply_comp(g, img, o, sc.render.resolution_x, sc.render.resolution_y, upto=tap[1])
            building.discard(key_)
            u.image = img
            return img
        if o is not None:
            img = fx.apply_comp(g, img, o, sc.render.resolution_x, sc.render.resolution_y) if 'k2d_fx' in o else img
            blur_, soft_ = layer_blur(o)
            if SIGMA_PROP in o:
                img = _blur.gaussian_calibrated(tree, img, _prop_socket(g, o, SIGMA_PROP, 'Blur sigma (px)'))
            elif blur_ is not None:
                img = _blur.gaussian(tree, img, *blur_)
            if soft_ is not None:
                img = _blur.soft(tree, img, *soft_)
            if PIXELATE_PROP in o:
                img = _pixelate(g, img, *layer_pixelate(o), sc.render.resolution_x, sc.render.resolution_y)
            if u.group and ADJUSTMENT_VISIBLE in o:
                # A separate gate preserves keyed effect parameters and works with retimed NLA actions.
                gate = g.node('ShaderNodeMath', 'Adjustment visibility')
                gate.operation = 'MULTIPLY'
                gate.inputs[1].default_value = 1.0
                _drive(gate.inputs[0], o, ADJUSTMENT_VISIBLE)
                img = g.join_color(*(g.lerp(a, b, gate.outputs[0])
                                     for a, b in zip(g.split_color(unadjusted), g.split_color(img))))
            if o.name in matte_of:
                src = image(unit_of[matte_of[o.name].name])
                img = _scale_rgba(g, img, _matte_factor(g, src, o['k2d_matte_mode']))
            if u.group and (_prop_animated(o, OPACITY_PROP) or o.get(OPACITY_PROP, 1.0) != 1.0):
                img = _scale_rgba(g, img, _prop_socket(g, o, OPACITY_PROP, 'Group opacity'))
        building.discard(key_)
        u.image = img
        return img

    def stack(units):
        base = None
        for u in units:
            o = u.primary
            if o is not None and o.name in sources and o.name not in shown_src:
                continue                    # a matte source is not drawn unless asked
            img = image(u)
            mode = norm_blend(o['k2d_blend']) if o is not None else 'normal'
            if base is None:
                base = img
            elif mode == 'normal':
                n = g.node('CompositorNodeAlphaOver')
                for i, v in enumerate((base, img, 1)):
                    put(tree, n.inputs[i], v)
                base = n.outputs[0]
            else:
                base = _blend_over(g, base, img, mode)
        return base

    if tap is not None:
        if tap[0] not in unit_of:
            raise ValueError(f'tap: {tap[0]!r} is not a layer or group of this scene')
        base = image(unit_of[tap[0]])
        needed = {n.layer for n in tree.nodes if n.bl_idname == 'CompositorNodeRLayers'}
        for vl in sc.view_layers:
            vl.use = vl.name in needed
        if not needed:
            sc.view_layers[0].use = True
        conv = None
    else:
        base = stack(top) or transparent('Empty')
        conv = g.node('CompositorNodeConvertColorSpace', 'CSS sRGB to scene-linear')
        conv.from_color_space = 'sRGB'
        conv.to_color_space = 'Linear Rec.709'
        put(tree, conv.inputs[0], base)
    if not any(s.name == 'Image' and s.in_out == 'OUTPUT' for s in tree.interface.items_tree if hasattr(s, 'in_out')):
        tree.interface.new_socket(name='Image', in_out='OUTPUT', socket_type='NodeSocketColor')
    put(tree, g.node('NodeGroupOutput').inputs[0], base if conv is None else conv.outputs[0])
    g.arrange()
    if any(ADJUSTMENT_PROP in o for o in objs) and _warn_disabled_adjustment_passes not in bpy.app.handlers.render_pre:
        bpy.app.handlers.render_pre.append(_warn_disabled_adjustment_passes)
    return sc


def render(scene, frames, out_dir, prefix='F'):
    """Render `frames` (iterable of ints) to out_dir/<prefix>####.png. Returns the list of written paths.

    Before rendering it runs `keyframe_check.pre_render` on these frames (stop-and-go between keys; env
    ``BLENDER2DKITS_KEYFRAME_CHECK`` = warn / strict / off, default warn: print and render anyway)."""
    from . import keyframe_check
    frames = list(frames)
    keyframe_check.pre_render(scene, frames)
    return _render(scene, frames, out_dir, prefix, scheduled=True)


def _render(scene, frames, out_dir, prefix, scheduled):
    from . import bake, devices, _render_jobs as jobs
    devices.setup(scene)
    frames = list(frames)
    if scheduled and jobs.controlled():
        return jobs.render(scene, frames, Path(out_dir), prefix)
    bake.ensure(scene, frames)
    finalize(scene)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for f in frames:
        jobs.gate(scene.render.engine)
        base = out_dir / f'{prefix}{f:04d}'
        _write_frame(scene, f, base)
        paths.append(str(base) + '.png')
    return paths


def _render_output(scene, *, animation=False):
    """Render a prepared scene without altering its compositor, frame range, format or filename."""
    from . import devices, _render_jobs
    devices.setup(scene)
    _render_jobs.gate(scene.render.engine)
    return bpy.ops.render.render(scene=scene.name, animation=animation, write_still=not animation)


def _write_frame(scene, frame, base):
    import time
    scene.frame_set(frame)
    scene.render.filepath = str(base)
    start = time.perf_counter()
    result = _render_output(scene)
    print(f'[blender2dkits] frame {frame} {time.perf_counter() - start:.2f}s', flush=True)
    return result


def save(path):
    """Save the .blend with relative paths where possible. Other volumes stay absolute."""
    path = Path(path).resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    from . import bake
    bake.ensure(bpy.context.scene)      # no-op unless a layer has a 'bake' effect: bakes the whole frame range
    finalize(bpy.context.scene)
    for im in bpy.data.images:
        if im.filepath and Path(bpy.path.abspath(im.filepath)).is_absolute() and im.source in ('FILE', 'SEQUENCE'):
            absolute = Path(bpy.path.abspath(im.filepath)).resolve()
            # Windows cannot represent a relative path between volumes.
            im.filepath = (bpy.path.relpath(str(absolute), start=str(path.parent))
                           if absolute.anchor.casefold() == path.anchor.casefold() else str(absolute))
    fp = bpy.context.scene.render.filepath
    if (fp and not fp.startswith('//') and Path(fp).is_absolute()
            and Path(fp).anchor.casefold() == path.anchor.casefold()):
        bpy.context.scene.render.filepath = '//' + os.path.relpath(fp, path.parent).replace(os.sep, '/')
    bpy.ops.wm.save_as_mainfile(filepath=str(path), relative_remap=False)
    return str(path)


def pixels(png, alpha=False):
    """A PNG as a float64 numpy array (H, W, 3) (or (H, W, 4) with `alpha=True`) of 8-bit code values 0..255, top row first.
    Raw values: no colour management, alpha **straight** (colour not premultiplied), so an RGB PNG written by `render` reads
    back as it was shown. 16-bit files are rounded to 8 bit."""
    import numpy as np
    img = bpy.data.images.load(str(Path(png).resolve()), check_existing=False)
    try:
        img.colorspace_settings.name = 'Non-Color'
        img.alpha_mode = 'CHANNEL_PACKED'
        w, h = img.size
        a = np.empty(w * h * 4, dtype=np.float32)
        img.pixels.foreach_get(a)
        a = a.reshape(h, w, 4)[::-1, :, :4 if alpha else 3]   # top row first
        return np.rint(a * 255).astype(np.float64)
    finally:
        bpy.data.images.remove(img)


_pixels = pixels      # the old private name keeps working


def mae(png_a, png_b, rows=None):
    """RGB mean absolute error between two PNGs in 8-bit code values (0..255).
    rows=(first, last): inclusive top-origin row range to compare; None = all rows."""
    import numpy as np
    a, b = _pixels(png_a), _pixels(png_b)
    if a.shape != b.shape:
        raise ValueError(f'size mismatch {a.shape} vs {b.shape}')
    if rows:
        a, b = a[rows[0]:rows[1] + 1], b[rows[0]:rows[1] + 1]
    return float(np.abs(a - b).mean())
