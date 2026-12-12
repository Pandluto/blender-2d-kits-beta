# SPDX-License-Identifier: GPL-3.0-or-later
"""Shared colour maths and compositor building blocks. See docs/reference/procedural/primitives.md."""
from __future__ import annotations

import math
import operator
import re
import struct
import zlib
from functools import cache
from pathlib import Path

__all__ = [
    'srgb_encode', 'srgb_decode', 'write_png', 'parse_rgba', 'luma_weights', 'is_number',
    'choice_normalizer', 'all_zero', 'MathBuilder', 'to_straight',
    'to_premultiplied', 'separate_hsl', 'screen_xy', 'map_uv', 'frame_size',
    'comp_group', 'group_node',
]


def srgb_encode(v):
    """Linear RGB to sRGB code values, clipping to 0..1. Accept a scalar or NumPy array."""
    if is_number(v):
        v = min(max(float(v), 0.0), 1.0)
        return 12.92 * v if v <= .0031308 else 1.055 * v ** (1 / 2.4) - .055
    import numpy as np
    v = np.clip(v, 0.0, 1.0)
    return np.where(v <= .0031308, 12.92 * v, 1.055 * np.power(v, 1 / 2.4) - .055)


def srgb_decode(v):
    """sRGB code values to linear RGB. Accept a scalar or NumPy array in 0..1."""
    if is_number(v):
        return v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4
    import numpy as np
    v = np.asarray(v)
    return np.where(v <= .04045, v / 12.92, np.power(np.maximum(v + .055, 0.0) / 1.055, 2.4))


def luma_weights() -> tuple[float, float, float]:
    """Rec.709 luma coefficients in RGB order."""
    return .2126, .7152, .0722


def is_number(v) -> bool:
    """True for int and float constants, excluding booleans."""
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def all_zero(*vals) -> bool:
    """True if every argument is a constant numeric zero. Sockets are never constants."""
    return all(is_number(v) and v == 0 for v in vals)


def choice_normalizer(name: str, options, aliases=None, strip_ampersand=False):
    """Build a case-insensitive option parser. Unknown options raise ValueError."""
    options = tuple(options)
    aliases = dict(aliases or {})

    def normalize(value):
        key = str(value).strip().lower().replace('-', '_').replace(' ', '_')
        if strip_ampersand:
            key = key.replace('&', '')
        key = aliases.get(key, key)
        if key not in options:
            raise ValueError(f'{name} must be one of {options} (got {value!r})')
        return key
    return normalize


# Kept in sync with core.rgba while core callers migrate. No Blender imports here.
_NAMED_COLORS = {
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
    if t in _NAMED_COLORS:
        v = _NAMED_COLORS[t]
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


def parse_rgba(value) -> tuple[float, float, float, float]:
    """CSS colour or 3/4 normalised components to straight sRGB RGBA in 0..1."""
    if isinstance(value, str):
        text = value.strip().lower()
        if text.startswith('color(xyz-d65 ') and text.endswith(')'):
            x, y, z = map(float, text[14:-1].split())
            if not all(math.isfinite(v) for v in (x, y, z)):
                raise ValueError(f'non-finite colour {value!r}')
            rgb = (3.24097*x - 1.53738*y - .49861*z, -.96924*x + 1.87597*y + .04156*z,
                   .05563*x - .20398*y + 1.05697*z)
            return tuple(map(srgb_encode, rgb)) + (1.0,)
        r, g, b, a = _css_color(text)
        return r, g, b, 1.0 if a is None else a
    try:
        channels = tuple(float(c) for c in value)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(f'unrecognised colour {value!r}') from None
    if len(channels) not in (3, 4):
        raise ValueError(f'a colour tuple has 3 or 4 numbers (got {value!r})')
    if not all(-1e-9 <= c <= 1 + 1e-9 for c in channels):
        raise ValueError(f'colour components must be within 0..1 (got {value!r})')
    return tuple(min(1.0, max(0.0, c)) for c in channels) + (1.0,) * (4 - len(channels))


_UNARY = {
    'SINE': math.sin, 'COSINE': math.cos, 'TANGENT': math.tan, 'ARCTANGENT': math.atan,
    'ARCSINE': lambda a: math.asin(min(max(a, -1.0), 1.0)), 'ABSOLUTE': abs,
    'SQRT': lambda a: math.sqrt(a) if a > 0 else 0.0, 'FRACT': lambda a: a - math.floor(a),
    'SIGN': lambda a: (a > 0) - (a < 0),
}
_BINARY = {
    'ADD': operator.add, 'SUBTRACT': operator.sub, 'MULTIPLY': operator.mul,
    'DIVIDE': lambda a, b: a / b if b else 0.0, 'MINIMUM': min, 'MAXIMUM': max,
    'LESS_THAN': operator.lt, 'ARCTAN2': math.atan2,
}


class MathBuilder:
    """Fold scalar constants in Python and build Math nodes for socket operands."""

    def __init__(self, graph):
        self.graph = graph

    def __call__(self, op, a, b=None):
        if is_number(a) and (b is None or is_number(b)):
            operations = _UNARY if b is None else _BINARY
            if op not in operations:
                raise ValueError(f'unsupported constant operation or wrong number of operands: {op!r}')
            return float(operations[op](a) if b is None else operations[op](a, b))
        return self.graph.op(op, a, b)

    def add(self, a, b):
        """Add scalars, skipping an addition by zero."""
        if all_zero(a):
            return b
        return a if all_zero(b) else self('ADD', a, b)

    def sub(self, a, b):
        """Subtract b from a, skipping a subtraction of zero."""
        return a if all_zero(b) else self('SUBTRACT', a, b)

    def mul(self, a, b):
        """Multiply, folding constant zero and one factors."""
        if all_zero(a) or all_zero(b):
            return 0.0
        if is_number(a) and a == 1:
            return b
        return a if is_number(b) and b == 1 else self('MULTIPLY', a, b)

    def div(self, a, b):
        """Divide, following Blender's zero result for division by zero."""
        if is_number(b):
            return self.mul(a, 1.0 / b) if b else 0.0
        return self('DIVIDE', a, b)

    def clamp(self, x, lo=0.0, hi=1.0):
        """Constrain x to [lo, hi] using Maximum and Minimum."""
        return self('MINIMUM', self('MAXIMUM', x, lo), hi)


def _convert_alpha(graph, img, label, mode):
    from . import core
    node = graph.node('CompositorNodePremulKey', label)
    node.inputs['Type'].default_value = mode
    core.put(graph.tree, node.inputs[0], img)
    return node.outputs[0]


def to_straight(graph, img, label='To straight'):
    """Premultiplied compositor image socket to straight RGBA."""
    return _convert_alpha(graph, img, label, 'To Straight')


def to_premultiplied(graph, img, label='To premultiplied'):
    """Straight compositor image socket to premultiplied RGBA."""
    return _convert_alpha(graph, img, label, 'To Premultiplied')


def separate_hsl(graph, img, separate=True):
    """Return H, S, L, A sockets, or an unconnected HSL Combine Color node if separate=False."""
    from . import core
    kind = 'CompositorNodeSeparateColor' if separate else 'CompositorNodeCombineColor'
    node = graph.node(kind, 'HSL')
    node.mode = 'HSL'
    if not separate:
        return node
    core.put(graph.tree, node.inputs[0], img)
    return tuple(node.outputs[i] for i in range(4))


def screen_xy(graph, img, height):
    """Return pixel-centre X,Y sockets. Top left is (0.5, 0.5), +Y points down."""
    from . import core
    coords = graph.node('CompositorNodeImageCoordinates', 'Pixel coordinates')
    core.put(graph.tree, coords.inputs[0], img)
    xyz = graph.node('ShaderNodeSeparateXYZ')
    core.put(graph.tree, xyz.inputs[0], coords.outputs['Pixel'])
    m = MathBuilder(graph)
    return m.add(xyz.outputs[0], .5), m.sub(m.sub(height, .5), xyz.outputs[1])


def map_uv(graph, img, sx, sy, width, height, mask=1.0, label='Warp (Map UV)', edge=0):
    """Sample a compositor image at screen coordinates in px. Edge 0 clips, 1 extends, 2 repeats."""
    from . import core
    if not is_number(edge) or edge not in (0, 1, 2):
        raise ValueError(f'edge must be 0, 1 or 2 (got {edge!r})')
    for size in (width, height):
        if is_number(size) and not (math.isfinite(size) and size > 0):
            raise ValueError('width and height must be positive')
    m = MathBuilder(graph)
    uv = graph.node('ShaderNodeCombineXYZ', 'UV (x / W, 1 - y / H, mask)')
    core.put(graph.tree, uv.inputs[0], m.div(sx, width))
    core.put(graph.tree, uv.inputs[1], m.sub(1.0, m.div(sy, height)))
    core.put(graph.tree, uv.inputs[2], mask)
    node = graph.node('CompositorNodeMapUV', label)
    core.put(graph.tree, node.inputs[0], img)
    core.put(graph.tree, node.inputs['UV'], uv.outputs[0])
    node.inputs['Interpolation'].default_value = 'Bilinear'
    for axis in ('Extension X', 'Extension Y'):
        node.inputs[axis].default_value = ('Clip', 'Extend', 'Repeat')[int(edge)]
    return node.outputs[0]


def frame_size() -> tuple[int, int]:
    """Configured width and height of the current scene in pixels, before percentage scaling."""
    import bpy
    render = bpy.context.scene.render
    return int(render.resolution_x), int(render.resolution_y)


def comp_group(name: str, version, params: list, build):
    """Get or build a versioned compositor Image group with optional float inputs."""
    import bpy
    from . import core
    groups = bpy.data.node_groups
    old = groups.get(name)
    if old is not None:
        if old.bl_idname != 'CompositorNodeTree':
            raise ValueError(f'{name!r} already identifies a non-compositor group')
        if old.get('k2d_version') == version:
            return old
    # Finish the replacement before retiring the old name. Failed builders must
    # neither hide a working group nor cache a partial one under the new version.
    group = groups.new(name, 'CompositorNodeTree')
    try:
        group['k2d_version'] = version
        for flag in ('is_strip_modifier', 'allow_usage_in_scene_compositor_effect'):
            if hasattr(group, flag):
                setattr(group, flag, True)
        socket = group.interface.new_socket
        image = socket(name='Image', in_out='INPUT', socket_type='NodeSocketColor')
        image.default_value = (0.0, 0.0, 0.0, 1.0)
        for key, default, lo, hi in params:
            item = socket(name=key, in_out='INPUT', socket_type='NodeSocketFloat')
            if lo is not None:
                item.min_value = float(lo)
            if hi is not None:
                item.max_value = float(hi)
            item.default_value = float(default)
        socket(name='Image', in_out='OUTPUT', socket_type='NodeSocketColor')
        graph = core.Graph(group)
        inputs = graph.node('NodeGroupInput').outputs
        output = graph.node('NodeGroupOutput').inputs['Image']
        core.put(group, output, build(graph, inputs['Image'], inputs))
        graph.arrange()
    except Exception:
        groups.remove(group)
        raise
    if old is not None:
        old.name = name + '.old'
        group.name = name
    return group


def group_node(layer, name: str, what: str):
    """Find a named material node on a Layer or object, raising ValueError when missing."""
    from . import core
    obj = core.as_object(layer)
    tree = getattr(obj.active_material, 'node_tree', None)
    node = tree.nodes.get(name) if tree is not None else None
    if node is None:
        raise ValueError(f'{obj.name} is not a {what}')
    return node


# Shared 8-bit previews. Leave NumPy unloaded until an array is used.
_SIG = b'\x89PNG\r\n\x1a\n'


def _png_chunk(typ, body):
    return struct.pack('>I', len(body)) + typ + body + struct.pack('>I', zlib.crc32(typ + body) & 0xffffffff)


def write_png(path, arr):
    """Write an 8-bit PNG: (H, W) gray, (H, W, 2) gray+alpha, (H, W, 3) RGB, (H, W, 4) RGBA; float arrays are rounded
    and clipped to 0..255. Creates parent folders. Returns the path as a str."""
    import numpy as np
    a = np.asarray(arr)
    if a.ndim == 2:
        a = a[:, :, None]
    if a.dtype != np.uint8:
        a = np.clip(np.rint(a), 0, 255).astype(np.uint8)
    h, w, c = a.shape
    raw = np.concatenate([np.zeros((h, 1), np.uint8), a.reshape(h, w * c)], axis=1).tobytes()
    ihdr = struct.pack('>IIBBBBB', w, h, 8, {1: 0, 2: 4, 3: 2, 4: 6}[c], 0, 0, 0)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_bytes(_SIG + _png_chunk(b'IHDR', ihdr) + _png_chunk(b'IDAT', zlib.compress(raw, 6))
                           + _png_chunk(b'IEND', b''))
    return str(path)


# ---------------------------------------------------------------------------------------------- bitmap font
_FONT_SRC = """
0 .###.|#...#|#..##|#.#.#|##..#|#...#|.###.
1 ..#..|.##..|..#..|..#..|..#..|..#..|.###.
2 .###.|#...#|....#|...#.|..#..|.#...|#####
3 #####|...#.|..#..|...#.|....#|#...#|.###.
4 ...#.|..##.|.#.#.|#..#.|#####|...#.|...#.
5 #####|#....|####.|....#|....#|#...#|.###.
6 ..##.|.#...|#....|####.|#...#|#...#|.###.
7 #####|....#|...#.|..#..|.#...|.#...|.#...
8 .###.|#...#|#...#|.###.|#...#|#...#|.###.
9 .###.|#...#|#...#|.####|....#|...#.|.##..
A .###.|#...#|#...#|#####|#...#|#...#|#...#
B ####.|#...#|#...#|####.|#...#|#...#|####.
C .###.|#...#|#....|#....|#....|#...#|.###.
D ###..|#..#.|#...#|#...#|#...#|#..#.|###..
E #####|#....|#....|####.|#....|#....|#####
F #####|#....|#....|####.|#....|#....|#....
G .###.|#...#|#....|#.###|#...#|#...#|.####
H #...#|#...#|#...#|#####|#...#|#...#|#...#
I .###.|..#..|..#..|..#..|..#..|..#..|.###.
J ..###|...#.|...#.|...#.|...#.|#..#.|.##..
K #...#|#..#.|#.#..|##...|#.#..|#..#.|#...#
L #....|#....|#....|#....|#....|#....|#####
M #...#|##.##|#.#.#|#.#.#|#...#|#...#|#...#
N #...#|#...#|##..#|#.#.#|#..##|#...#|#...#
O .###.|#...#|#...#|#...#|#...#|#...#|.###.
P ####.|#...#|#...#|####.|#....|#....|#....
Q .###.|#...#|#...#|#...#|#.#.#|#..#.|.##.#
R ####.|#...#|#...#|####.|#.#..|#..#.|#...#
S .####|#....|#....|.###.|....#|....#|####.
T #####|..#..|..#..|..#..|..#..|..#..|..#..
U #...#|#...#|#...#|#...#|#...#|#...#|.###.
V #...#|#...#|#...#|#...#|#...#|.#.#.|..#..
W #...#|#...#|#...#|#.#.#|#.#.#|##.##|#...#
X #...#|#...#|.#.#.|..#..|.#.#.|#...#|#...#
Y #...#|#...#|.#.#.|..#..|..#..|..#..|..#..
Z #####|....#|...#.|..#..|.#...|#....|#####
. .....|.....|.....|.....|.....|.##..|.##..
, .....|.....|.....|.....|.##..|..#..|.#...
: .....|..#..|.....|.....|..#..|.....|.....
; .....|..#..|.....|.....|..#..|..#..|.#...
- .....|.....|.....|.###.|.....|.....|.....
_ .....|.....|.....|.....|.....|.....|#####
/ ....#|....#|...#.|..#..|.#...|#....|#....
\\ #....|#....|.#...|..#..|...#.|....#|....#
= .....|.....|#####|.....|#####|.....|.....
+ .....|..#..|..#..|#####|..#..|..#..|.....
( ...#.|..#..|.#...|.#...|.#...|..#..|...#.
) .#...|..#..|...#.|...#.|...#.|..#..|.#...
[ .###.|.#...|.#...|.#...|.#...|.#...|.###.
] .###.|...#.|...#.|...#.|...#.|...#.|.###.
% ##..#|##..#|...#.|..#..|.#...|#..##|#..##
# .#.#.|.#.#.|#####|.#.#.|#####|.#.#.|.#.#.
* .....|#.#.#|.###.|#####|.###.|#.#.#|.....
< ...#.|..#..|.#...|#....|.#...|..#..|...#.
> .#...|..#..|...#.|....#|...#.|..#..|.#...
| ..#..|..#..|..#..|..#..|..#..|..#..|..#..
! ..#..|..#..|..#..|..#..|..#..|.....|..#..
? .###.|#...#|....#|...#.|..#..|.....|..#..
' ..#..|..#..|.#...|.....|.....|.....|.....
"""

@cache
def _bitmap_font():
    import numpy as np
    glyphs: dict = {}
    for _ln in _FONT_SRC.strip('\n').split('\n'):
        _ch, _rows = _ln.split(' ', 1)
        glyphs[_ch] = np.array([[c == '#' for c in r] for r in _rows.split('|')], bool)
    glyphs[' '] = np.zeros((7, 5), bool)
    missing = np.array([[c == '#' for c in r] for r in '#####|#...#|#...#|#...#|#...#|#...#|#####'.split('|')], bool)
    return glyphs, missing


def _text_w(text, scale):
    return len(text) * 6 * scale


def _draw_text(img, x, y, text, color, scale=2):
    """Draw upper-cased text with the built-in 5x7 bitmap font onto float array img (clipped). 6 * scale px per char."""
    import numpy as np
    glyphs, missing = _bitmap_font()
    H, W = img.shape[:2]
    col = np.array(color[:3], np.float64)
    for i, ch in enumerate(text.upper()):
        g = glyphs.get(ch, missing)
        big = np.kron(g, np.ones((scale, scale), bool))
        gx, gy = x + i * 6 * scale, y
        x0, y0, x1, y1 = max(gx, 0), max(gy, 0), min(gx + big.shape[1], W), min(gy + big.shape[0], H)
        if x0 >= x1 or y0 >= y1:
            continue
        m = big[y0 - gy:y1 - gy, x0 - gx:x1 - gx]
        img[y0:y1, x0:x1][m] = col
