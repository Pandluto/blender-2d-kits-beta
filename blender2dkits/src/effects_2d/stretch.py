"""blender2dkits.stretch: pixel stretch (smear trails) and row/band tear helpers for Blender 5.3 shader trees.

WARNING: the defaults are not "off". `fx.pixel_stretch()` with no arguments smears about 60 % of the layer into trails (the defaults are one
production frame: progress 0.488, stretch 0.626) and `fx.pixel_sort()` sorts every pixel of every row (low 0, high 1, horizontal). Pass
`preset=` / `stretch=` / `low=` / `high=` (and `axis=`) on purpose, and keep them on a layer or group of their own, not the whole picture.

Inside Blender this module also registers band_tear, pixel_sort and pixel_stretch for the fx stack; like every fx they go on any layer or
group (`fx.add(layer_or_group, ...)`).
See docs/reference/effects_2d/stretch.md.  Pixel colours are CSS sRGB code values (the blender2dkits convention): images are read
as Non-Color so the shader sees the PNG bytes / 255 unchanged.

Layout
  ensure_stretch_group()      node group `blender2dkits.pixel_stretch` (pure math, no image inside)
  stretch_nodes(...)          instance of the group, returns a dict of output sockets
  pixel_stretch(...)          group + image sampling at the stretched tap, returns a colour socket
  band_tear(...)              hard horizontal shift of row bands, with optional re-exposure (tear strips)
  rank_sample(...)            3-tap box filter over a luminance-ranked row (tear flows)
  rank_order_map(...)         numpy pre-pass for rank_sample (plain function, no bpy)
  pack_index_map(...)         numpy helper: 16-bit integers -> RGB PNG data (plain function, no bpy)
"""
from __future__ import annotations

from pathlib import Path

GROUP_NAME = "blender2dkits.pixel_stretch"

STRETCH_PRESETS = {
    "frame": {},                                          # the registered defaults: progress 0.488, stretch 0.626 (one production frame)
    "light": {"stretch": 0.15, "jitter": 0.65},           # short trails, row noise kept
    "heavy": {"stretch": 1.5, "jitter": 0.65},            # trails longer than the layer, wipes most of it
    "clean": {"stretch": 0.25, "jitter": 0.0},            # same length on every row, no row noise
}
"""`fx.pixel_stretch(preset=...)`: parameter sets applied before your own keywords (`preset='light', progress=.3` keeps progress)."""

# name, socket type, default, min, max, description.
# UV is a vector (Blender UV, origin bottom left, v up); everything else is a scalar except Direction.
_INPUTS = [
    ("UV", "NodeSocketVector", (0.0, 0.0, 0.0), None, None, "UV of the pixel being shaded (0..1 over the stretched area)"),
    ("Direction", "NodeSocketVector", (-1.0, 0.0, 0.0), -1.0, 1.0,
     "Sweep direction (x, y) in image space, y down; (-1,0) sweeps leftwards. Normalised inside."),
    ("Progress", "NodeSocketFloat", 0.488, 0.0, 1.0, "Sweep position 0..1 (eased inside, head runs just outside the area at 0 and 1)"),
    ("Stretch", "NodeSocketFloat", 0.626, 0.0, 4.0, "Trail length as a fraction of the area span along Direction, at mid sweep"),
    ("Jitter", "NodeSocketFloat", 0.65, 0.0, 1.0, "How much row/group noise shortens trails and varies gain"),
    ("Rows", "NodeSocketFloat", 540.0, 1.0, 8192.0, "Row bands across the area (row height = area height / Rows)"),
    ("Groups", "NodeSocketFloat", 60.0, 1.0, 8192.0, "Row-group bands across the area (coarser noise layer)"),
    ("Row Weight", "NodeSocketFloat", 0.6, 0.0, 1.0, "Weight of per-row noise in the trail noise"),
    ("Group Weight", "NodeSocketFloat", 0.4, 0.0, 1.0, "Weight of per-group noise in the trail noise"),
    ("Jitter Depth", "NodeSocketFloat", 0.6, 0.0, 1.0, "Maximum fraction of the trail that Jitter can remove"),
    ("Gain Jitter", "NodeSocketFloat", 0.06, 0.0, 1.0, "Brightness variation of trails, +-Gain Jitter/2 * Jitter at mid sweep"),
    ("Seed", "NodeSocketFloat", 0.0, -1e6, 1e6, "Added to the row and group indices before hashing"),
    ("Edge Width", "NodeSocketFloat", 1e-4, 1e-6, 0.5, "Softness of the trail head and tail in span fractions (1e-4 = hard edge)"),
    ("Edge Margin", "NodeSocketFloat", 0.002, 0.0, 0.5, "Extra head travel beyond the area at Progress 0 and 1, span fractions"),
    ("Clamp Edges", "NodeSocketFloat", 1.0, 0.0, 1.0, "1: Tap is clamped to the area (edge pixels repeat); 0: raw value"),
    ("Width", "NodeSocketFloat", 1920.0, 1.0, 65536.0, "Area width in pixels (stretch_nodes fills the scene width when you do not pass width=)"),
    ("Height", "NodeSocketFloat", 816.0, 1.0, 65536.0, "Area height in pixels (stretch_nodes fills the scene height when you do not pass height=)"),
]
_OUTPUTS = [
    ("Tap", "NodeSocketFloat", "Source position along the sweep for stretched pixels, in the Direction-oriented 'along' coordinate flipped like u (1 - along'): for Direction (-1,0) this is the source u"),
    ("Tap UV", "NodeSocketVector", "UV of the stretched sample: UV moved along Direction to the tap"),
    ("Original", "NodeSocketFloat", "1 = keep the unstretched pixel, 0 = inside the trail (smooth over Edge Width)"),
    ("Gain", "NodeSocketFloat", "Brightness multiplier for trail pixels (1 outside the area ahead of the head)"),
    ("Along", "NodeSocketFloat", "Pixel coordinate along the sweep, 0..1 (head position scale)"),
    ("Head", "NodeSocketFloat", "Head position, same scale as Along"),
    ("Length", "NodeSocketFloat", "Trail length of this pixel's row, same scale as Along"),
    ("Row", "NodeSocketFloat", "Row index of the pixel (before Seed)"),
]


class _G:
    """Tiny node-builder used inside the group (blender2dkits.core is not a dependency)."""

    def __init__(self, tree):
        self.tree = tree

    def node(self, kind, label=""):
        n = self.tree.nodes.new(kind)
        if label:
            n.label = label
        return n

    def put(self, socket, value):
        import bpy
        if isinstance(value, bpy.types.NodeSocket):
            self.tree.links.new(value, socket)
        else:
            socket.default_value = value

    def op(self, kind, a, b=None, c=None, clamp=False):
        n = self.node("ShaderNodeMath")
        n.operation = kind
        n.use_clamp = clamp
        for sock, v in zip(n.inputs, (a, b, c)):
            if v is not None:
                self.put(sock, v)
        return n.outputs[0]

    def vec(self, kind, a, b=None):
        n = self.node("ShaderNodeVectorMath")
        n.operation = kind
        self.put(n.inputs[0], a)
        if b is not None:
            self.put(n.inputs[1], b)
        return n.outputs["Value" if kind in ("DOT_PRODUCT", "LENGTH") else "Vector"]

    def xyz(self, v):
        n = self.node("ShaderNodeSeparateXYZ")
        self.put(n.inputs[0], v)
        return n.outputs[0], n.outputs[1]

    def combine(self, x, y):
        n = self.node("ShaderNodeCombineXYZ")
        self.put(n.inputs[0], x)
        self.put(n.inputs[1], y)
        return n.outputs[0]

    def smooth(self, lo, hi, x):
        n = self.node("ShaderNodeMapRange")
        n.data_type = "FLOAT"
        n.interpolation_type = "SMOOTHSTEP"
        for i, v in enumerate((x, lo, hi)):
            self.put(n.inputs[i], v)
        return n.outputs[0]

    # mul/add/sub shorthands
    def mul(self, a, b): return self.op("MULTIPLY", a, b)
    def add(self, a, b): return self.op("ADD", a, b)
    def sub(self, a, b): return self.op("SUBTRACT", a, b)

    def hash1(self, n):
        # dave-hoskins style 1D hash, as in the original port: fract(n*.1031), n*(n+33.33), fract(n*(n+n))
        n = self.op("FRACT", self.mul(n, 0.1031))
        n = self.mul(n, self.add(n, 33.33))
        return self.op("FRACT", self.mul(n, self.add(n, n)))


def _sweep(g, inp):
    W, H = inp("Width"), inp("Height")
    u, v = g.xyz(inp("UV"))
    dx, dy = g.xyz(g.vec("NORMALIZE", inp("Direction")))
    # Direction-oriented pixel coordinates measured from the area centre (image space, y down).
    px = g.mul(g.sub(u, 0.5), W)
    py = g.mul(g.sub(0.5, v), H)
    span = g.add(g.mul(W, g.op("ABSOLUTE", dx)), g.mul(H, g.op("ABSOLUTE", dy)))
    along_c = g.add(g.mul(px, dx), g.mul(py, dy))
    # For Direction (-1,0): along = 1 - u (exactly the value used by the original port), t = .5 - v
    along = g.add(0.5, g.op("DIVIDE", along_c, span))
    # perpendicular axis (dy, -dx); for (-1,0) -> (0, 1): t = (.5 - v)
    perp_c = g.sub(g.mul(px, dy), g.mul(py, dx))
    perp_span = g.add(g.mul(W, g.op("ABSOLUTE", dy)), g.mul(H, g.op("ABSOLUTE", dx)))
    t = g.op("DIVIDE", perp_c, perp_span)

    row = g.op("FLOOR", g.mul(t, inp("Rows")))
    clump = g.op("FLOOR", g.mul(t, inp("Groups")))
    seed = inp("Seed")
    rnd = g.add(g.mul(inp("Row Weight"), g.hash1(g.add(g.add(row, 17), seed))),
                g.mul(inp("Group Weight"), g.hash1(g.add(g.add(clump, 311), seed))))
    p = inp("Progress")
    eased = g.mul(0.5, g.add(p, g.mul(g.mul(p, p), g.sub(3, g.mul(2, p)))))
    k = inp("Edge Width")
    margin = g.add(k, inp("Edge Margin"))
    nm = g.mul(margin, -1.0)
    a = g.add(nm, g.mul(g.add(1.0, g.mul(2.0, margin)), eased))
    h = g.mul(4.0, g.mul(a, g.sub(1.0, a)))
    jit = inp("Jitter")
    length = g.mul(inp("Stretch"), g.mul(h, g.sub(1.0, g.mul(inp("Jitter Depth"), g.mul(jit, rnd)))))
    delta = g.op("ABSOLUTE", g.sub(along, a))
    blend = g.op("MAXIMUM", 0.0, g.sub(k, delta))
    smax = g.add(g.op("MAXIMUM", along, a), g.mul(g.op("DIVIDE", 0.25, k), g.mul(blend, blend)))
    tap_raw = g.sub(1.0, smax)
    # Clamp Edges blends between the raw and the clamped tap (0/1 switch).
    tap_clamped = g.op("MINIMUM", 1.0, g.op("MAXIMUM", 0.0, tap_raw))
    tap = g.op("MULTIPLY_ADD", inp("Clamp Edges"), g.sub(tap_clamped, tap_raw), tap_raw)
    original = g.smooth(g.sub(length, k), g.add(length, k), g.sub(a, along))
    ahead = g.op("GREATER_THAN", a, along)
    noise2 = g.sub(g.hash1(g.add(g.add(g.mul(row, 3.0), 5.0), seed)), 0.5)
    gain = g.add(1.0, g.mul(inp("Gain Jitter"), g.mul(jit, g.mul(h, g.mul(noise2, ahead)))))
    # Tap UV: move the pixel along Direction by (smax - along) of the span.
    shift = g.mul(g.sub(smax, along), span)
    tu = g.add(u, g.op("DIVIDE", g.mul(g.mul(shift, dx), 1.0), W))
    tv = g.sub(v, g.op("DIVIDE", g.mul(shift, dy), H))
    tap_uv = g.combine(tu, tv)

    return {"Tap": tap, "Tap UV": tap_uv, "Original": original, "Gain": gain, "Along": along,
              "Head": a, "Length": length, "Row": row}


def _build_group(tree):
    import bpy  # noqa: F401
    for name, kind, default, lo, hi, desc in _INPUTS:
        s = tree.interface.new_socket(name=name, in_out="INPUT", socket_type=kind)
        s.default_value = default
        if lo is not None and kind == "NodeSocketFloat":
            s.min_value, s.max_value = lo, hi
        s.description = desc
        if name == "UV":
            s.hide_value = True
    outs = {}
    for name, kind, desc in _OUTPUTS:
        s = tree.interface.new_socket(name=name, in_out="OUTPUT", socket_type=kind)
        s.description = desc
        outs[name] = s
    g = _G(tree)
    gin = g.node("NodeGroupInput")
    gout = g.node("NodeGroupOutput")
    I = gin.outputs

    def inp(name):
        return I[name]

    values = _sweep(g, inp)
    for name, sock in values.items():
        g.put(gout.inputs[name], sock)
    # Layout: simple columns so the group is readable in the UI.
    for i, n in enumerate(tree.nodes):
        n.location = ((i % 8) * 220, -(i // 8) * 200)
    gin.location = (-300, 0)
    gout.location = (2000, 0)


def ensure_stretch_group():
    """Return the shader node group `blender2dkits.pixel_stretch`, building it on first call."""
    import bpy
    g = bpy.data.node_groups.get(GROUP_NAME)
    if g is None:
        g = bpy.data.node_groups.new(GROUP_NAME, "ShaderNodeTree")
        _build_group(g)
    return g


def _link_or_set(tree, socket, value):
    import bpy
    if isinstance(value, bpy.types.NodeSocket):
        tree.links.new(value, socket)
    elif isinstance(value, (tuple, list)):
        v = tuple(value) + (0.0,) * (3 - len(value)) if socket.type == "VECTOR" else value
        socket.default_value = v
    else:
        socket.default_value = value


_PARAM_NAMES = {
    "direction": "Direction", "progress": "Progress", "stretch": "Stretch", "jitter": "Jitter",
    "rows": "Rows", "groups": "Groups", "row_weight": "Row Weight", "group_weight": "Group Weight",
    "jitter_depth": "Jitter Depth", "gain_jitter": "Gain Jitter", "seed": "Seed",
    "edge_width": "Edge Width", "edge_margin": "Edge Margin", "clamp_edges": "Clamp Edges",
    "width": "Width", "height": "Height",
}


def _scene_size():
    """(width, height) of the current scene's render frame, px."""
    import bpy
    r = bpy.context.scene.render
    return float(r.resolution_x), float(r.resolution_y)


def stretch_nodes(tree, uv, **params):
    """Instance the group in `tree`, wire `uv` and `params` (values or sockets), return outputs by name.

    Keys of the result are the group output names lowercased with spaces replaced by `_`:
    tap, tap_uv, original, gain, along, head, length, row. Unknown params raise KeyError.
    Booleans are accepted for clamp_edges. `width` / `height` (the stretched area in px) default to the scene's render size.
    """
    group = ensure_stretch_group()
    if 'width' not in params or 'height' not in params:
        sw, sh = _scene_size()
        params = {'width': sw, 'height': sh, **params}
    n = tree.nodes.new("ShaderNodeGroup")
    n.node_tree = group
    n.label = "Pixel stretch"
    _link_or_set(tree, n.inputs["UV"], uv)
    for key, value in params.items():
        name = _PARAM_NAMES[key]
        if isinstance(value, bool):
            value = float(value)
        _link_or_set(tree, n.inputs[name], value)
    return {o.name.lower().replace(" ", "_"): o for o in n.outputs}


def load_image(path_or_image):
    """Image datablock for a path or an existing Image; Non-Color so the shader sees code values."""
    import bpy
    if isinstance(path_or_image, bpy.types.Image):
        return path_or_image
    img = bpy.data.images.load(str(Path(path_or_image).resolve()), check_existing=True)
    img.colorspace_settings.name = "Non-Color"
    img.alpha_mode = "CHANNEL_PACKED"
    return img


def image_sample(tree, uv, image, interpolation="Linear", extension="EXTEND"):
    """Image Texture node at `uv`; returns (color, alpha) sockets."""
    n = tree.nodes.new("ShaderNodeTexImage")
    n.image = load_image(image)
    n.interpolation = interpolation
    n.extension = extension
    if uv is not None:
        tree.links.new(uv, n.inputs[0])
    return n.outputs["Color"], n.outputs["Alpha"]


def pixel_stretch(tree, uv, image, interpolation="Linear", **params):
    """Smear `image` along `direction`: returns the output colour socket.

    uv    : socket giving the pixel UV (0..1 over the stretched area, v up).
    image : path / bpy Image (read as Non-Color, edge pixels repeat) or a callable
            `sampler(tree, uv_socket) -> color_socket` for custom sources.
    params: progress, stretch, jitter, direction, rows, groups, seed, gain_jitter, edge_width, ... (docs/reference/effects_2d/stretch.md)
    Pixels inside the trail show the image at the stretched tap multiplied by Gain; the others show it unchanged.
    """
    s = stretch_nodes(tree, uv, **params)

    def sample(at):
        if callable(image):
            return image(tree, at)
        return image_sample(tree, at, image, interpolation)[0]

    streak = sample(s["tap_uv"])
    gained = tree.nodes.new("ShaderNodeVectorMath")
    gained.operation = "SCALE"
    tree.links.new(streak, gained.inputs[0])
    tree.links.new(s["gain"], gained.inputs[3])
    plain = sample(uv)
    mix = tree.nodes.new("ShaderNodeMix")
    mix.data_type = "RGBA"
    mix.blend_type = "MIX"
    mix.clamp_factor = True
    tree.links.new(s["original"], mix.inputs[0])
    tree.links.new(gained.outputs[0], mix.inputs[6])
    tree.links.new(plain, mix.inputs[7])
    return mix.outputs[2]


# ---------------------------------------------------------------------------------------------
# Row / band tear helpers (tear frame of a production shot)
# ---------------------------------------------------------------------------------------------
def pack_index_map(values):
    """Pack an integer array (H, W) < 65536 into a uint8 RGB array: R = low byte, G = high byte.

    Reason: image textures cannot carry 16-bit integer addresses reliably in 8-bit PNG data except as
    two bytes; the shader reassembles `low + 256*high` (see rank_sample). Pure numpy, no bpy.
    """
    import numpy as np
    v = np.asarray(values).astype(np.int64)
    return np.stack((v % 256, v // 256, np.zeros_like(v)), axis=-1).astype("uint8")


def rank_order_map(rgb, mask=None, key="luma", descending=False):
    """Numpy pre-pass: for each row, the source x of the pixel with each luminance rank.

    Returns int array (H, W): order[y, x] = source x of the (x)-th darkest pixel of row y (ascending, stable)
    among the pixels where `mask` is True; unmasked pixels keep their own x. Pass the result through
    `pack_index_map` and give the PNG to `rank_sample`.

    Why a pre-pass: a per-row sort/quantile is non-local (it needs the whole row), and a pixel shader cannot
    sort. The sort index is the only thing baked; sampling and filtering stay live in the shader.
    rgb: float or uint8 array (H, W, 3), code values.
    """
    import numpy as np
    a = np.asarray(rgb, dtype=np.float64)
    if key == "luma":
        lum = a @ np.array([0.2126, 0.7152, 0.0722])
    else:
        lum = a[..., 0]
    return _row_order(lum, mask, descending)


def _row_order(lum, mask, descending):
    import numpy as np
    H, W = lum.shape
    order = np.broadcast_to(np.arange(W), (H, W)).copy()
    if mask is None:
        mask = np.ones((H, W), bool)
    for y in range(H):
        xs = np.flatnonzero(mask[y])
        if len(xs) < 2:
            continue
        idx = np.argsort(-lum[y, xs] if descending else lum[y, xs], kind="stable")
        order[y, xs] = xs[idx]
    return order


def _sep(tree, vec):
    n = tree.nodes.new("ShaderNodeSeparateXYZ")
    _link_or_set(tree, n.inputs[0], vec)
    return n.outputs


def _xyz(tree, x, y, z=0.0):
    n = tree.nodes.new("ShaderNodeCombineXYZ")
    for sock, v in zip(n.inputs, (x, y, z)):
        _link_or_set(tree, sock, v)
    return n.outputs[0]


def _m(tree, kind, a, b=None, c=None):
    n = tree.nodes.new("ShaderNodeMath")
    n.operation = kind
    for sock, v in zip(n.inputs, (a, b, c)):
        if v is not None:
            _link_or_set(tree, sock, v)
    return n.outputs[0]


def band_tear(tree, uv, image, shift_x, gain=None, center=None, target=None):
    """Hard horizontal displacement of row bands, optionally re-exposed.

    uv       : pixel UV socket (v up).
    image    : source image (path / Image / callable like pixel_stretch).
    shift_x  : scalar socket, source u (0..1, pixel-centre convention (x+.5)/width) to read for each pixel;
               typically a texture map baked from (x - dx) % width over each band.
    gain, center, target : optional sockets (scalar, scalar, vector). The colour becomes
               (src - center) * gain + target, clamped to 0..1: it re-exposes torn strips around the mean.
    Returns the colour socket. The band bookkeeping (which rows move by how much) lives in the maps given as
    shift_x/gain/center/target; the tear itself is just the one lookup below.
    """
    v = _sep(tree, uv)[1]
    at = _xyz(tree, shift_x, v)
    if callable(image):
        src = image(tree, at)
    else:
        src = image_sample(tree, at, image, "Closest")[0]
    if gain is None:
        return src
    sub = tree.nodes.new("ShaderNodeVectorMath"); sub.operation = "SUBTRACT"
    tree.links.new(src, sub.inputs[0]); _link_or_set(tree, sub.inputs[1], center)
    mul = tree.nodes.new("ShaderNodeVectorMath"); mul.operation = "MULTIPLY"
    tree.links.new(sub.outputs[0], mul.inputs[0]); tree.links.new(_xyz(tree, gain, gain, gain), mul.inputs[1])
    add = tree.nodes.new("ShaderNodeVectorMath"); add.operation = "ADD"
    tree.links.new(mul.outputs[0], add.inputs[0]); _link_or_set(tree, add.inputs[1], target)
    lo = tree.nodes.new("ShaderNodeVectorMath"); lo.operation = "MAXIMUM"
    tree.links.new(add.outputs[0], lo.inputs[0]); lo.inputs[1].default_value = (0, 0, 0)
    hi = tree.nodes.new("ShaderNodeVectorMath"); hi.operation = "MINIMUM"
    tree.links.new(lo.outputs[0], hi.inputs[0]); hi.inputs[1].default_value = (1, 1, 1)
    return hi.outputs[0]


def rank_sample(tree, px, image, order_image, dx=0.0, dy=0.0, radius=1, width=None, height=None, tap=0):
    """One tap of a 3-tap horizontal box filter over a luminance-ranked row.

    px          : vector socket of pixel coordinates (x, y), origin top left, in pixels (x + 0..W-1).
    image       : source image (path / Image).
    order_image : PNG from `pack_index_map(rank_order_map(...))`: source x for each rank slot.
    dx, dy      : integer shift of the rank slot (sockets or numbers).
    radius      : box half-width in pixels; tap is -1, 0 or +1 times radius.
    width, height : the area in px; None (default) = the scene's render size.
    Returns (color, inside): `color` is the tap sample, `inside` is 1 when the tap slot is inside the area.
    Sum the three taps and divide by the count to get the box filter (see the tear frame in tests/stretch/run.py).
    """
    if width is None or height is None:
        sw, sh = _scene_size()
        width = sw if width is None else width
        height = sh if height is None else height
    x, y, _ = _sep(tree, px)
    cx = _m(tree, "MINIMUM", width - 1, _m(tree, "MAXIMUM", 0, _m(tree, "SUBTRACT", x, dx)))
    sy = _m(tree, "MINIMUM", height - 1, _m(tree, "MAXIMUM", 0, _m(tree, "SUBTRACT", y, dy)))
    sx = _m(tree, "ADD", cx, _m(tree, "MULTIPLY", tap, radius))
    v = _m(tree, "SUBTRACT", 1, _m(tree, "DIVIDE", _m(tree, "ADD", sy, 0.5), height))
    slot = _xyz(tree, _m(tree, "DIVIDE", _m(tree, "ADD", sx, 0.5), width), v)
    code = image_sample(tree, slot, order_image, "Closest")[0]
    low, high = _sep(tree, code)[0], _sep(tree, code)[1]
    low = _m(tree, "ROUND", _m(tree, "MULTIPLY", 255, low))
    high = _m(tree, "ROUND", _m(tree, "MULTIPLY", 255, high))
    origin = _m(tree, "DIVIDE", _m(tree, "ADD", _m(tree, "ADD", low, _m(tree, "MULTIPLY", high, 256)), 0.5), width)
    sample = image_sample(tree, _xyz(tree, origin, v), image, "Closest")[0]
    inside = _m(tree, "MULTIPLY", _m(tree, "GREATER_THAN", sx, -0.5), _m(tree, "LESS_THAN", sx, width - 0.5))
    return sample, inside


def _frame_table(rows):
    from numbers import Integral

    result = []
    for row in rows:
        if not isinstance(row, (list, tuple)) or len(row) not in (4, 6) or not all(isinstance(v, Integral) for v in row):
            raise ValueError("expected integer (frame,y0,y1,dx) or (frame,x0,y0,x1,y1,dx)")
        if len(row) == 4:
            _, y0, y1, _ = row
            x0, x1 = 0, 1
        else:
            _, x0, y0, x1, y1, _ = row
        if x0 >= x1 or y0 >= y1:
            raise ValueError("empty or reversed tear rectangle")
        result.append(tuple(map(int, row)))
    return tuple(result)


def _register_stack(fx):
    from . import core
    from .distortfx import _map_uv

    param = fx.Param

    @fx.register('band_tear', 'comp', [
        param('dx', 0, 'px', (None, None), 'continuous strip: horizontal shift in px, positive = right, the source wraps at the frame edges; 0 = no tear'),
        param('y0', 0, 'px', (None, None), 'continuous strip: first row (frame px from the top, inclusive)'),
        param('y1', 1, 'px', (None, None), 'continuous strip: end row (exclusive); the default 0..1 is a one-row strip'),
        param('frame_table', (), keyable=False, type='data', normalize=_frame_table,
              doc='scheduled cuts (frame, y0, y1, dx) or (frame, x0, y0, x1, y1, dx), integers; non-empty replaces the continuous strip'),
        param('amount', 1, 'multiplier', (None, None), 'scales every offset (key it to fade a tear in or out)')])
    def tear(g, img, p, ctx):
        """Displace horizontal bands or scheduled rectangles (dx, y0..y1 or a frame_table), wrapping at the frame edges. Default dx 0 = no change."""
        x, y = fx._screen_xy(g, img, ctx.height)

        def within(value, lo, hi):
            below = g.op('LESS_THAN', value, lo)
            return g.op('SUBTRACT', g.op('LESS_THAN', value, hi), below)

        if p['frame_table']:
            frame = g.node('CompositorNodeSceneTime').outputs['Frame']
            shift = 0
            for row in p['frame_table']:
                if len(row) == 4:
                    f, y0, y1, dx = row
                    x0, x1 = 0, ctx.width
                else:
                    f, x0, y0, x1, y1, dx = row
                active = g.op('COMPARE', frame, f)
                area = g.op('MULTIPLY', within(x, x0, x1), within(y, y0, y1))
                hit = g.op('MULTIPLY', active, area)
                shift = g.op('ADD', shift, g.op('MULTIPLY', hit, g.op('SUBTRACT', dx, shift)))
        else:
            shift = g.op('MULTIPLY', p['dx'], within(y, p['y0'], p['y1']))
        sx = g.op('FLOORED_MODULO', g.op('SUBTRACT', x, g.op('MULTIPLY', p['amount'], shift)), ctx.width)
        sample = _map_uv(g, img, sx, y, ctx.width, ctx.height)
        sample.node.inputs['Extension X'].default_value = 'Repeat'
        return sample

    def _sort_factory(low=0, high=1, descending=0, axis='horizontal'):
        names = {'horizontal': 0, 'rows': 0, 'x': 0, 'vertical': 1, 'columns': 1, 'y': 1}
        ax = names.get(str(axis).lower(), axis) if not isinstance(axis, (int, float)) else axis
        if ax not in (0, 1):
            raise ValueError(f"axis must be 'horizontal' (sort inside each row) or 'vertical' (inside each column), got {axis!r}")
        return dict(low=low, high=high, descending=descending, axis=int(ax))

    @fx.register('pixel_sort', 'bake', [
        param('low', 0, 'luma', (0, 1), 'lowest luminance that takes part in the sort (code values 0..1); 0 = every pixel from black up'),
        param('high', 1, 'luma', (0, 1), 'highest luminance that takes part; 1 = every pixel up to white. Narrow low..high to sort only a band of tones'),
        param('descending', 0, '', (0, 1), '0 = darkest first (ascending luminance along the sort direction), 1 = brightest first', type='int'),
        param('axis', 0, '', (0, 1), "sort direction: 0 'horizontal' (inside each row, the default), 1 'vertical' (inside each column); "
              "fx.pixel_sort also takes the names", keyable=False, type='int')],
        frame_dependent=False, factory=_sort_factory)
    def sort(frame, p, ctx):
        """WARNING: the defaults sort EVERY pixel (low 0, high 1) of EVERY row (axis horizontal): the whole layer is rearranged by luminance, the
        picture turns into horizontal streaks. Narrow low..high and put it on a layer / group of its own. Sort eligible pixels (alpha > 0 and luma
        in low..high) in each row (axis=1: column) by luminance, carrying their alpha."""
        import numpy as np
        rgb = frame[..., :3]
        lum = rgb.astype(np.float64) @ [0.2126, 0.7152, 0.0722]
        mask = (frame[..., 3] > 0) & (lum >= p['low']) & (lum <= p['high'])
        if p['axis'] == 1:
            order = _row_order(lum.T, mask.T, p['descending'])          # order[x, y] = source y of the sort slot y in column x
            return frame[order.T, np.arange(frame.shape[1])[None, :]]
        order = _row_order(lum, mask, p['descending'])
        return frame[np.arange(frame.shape[0])[:, None], order]

    controls = [param(name.lower().replace(' ', '_'), default, range=(lo, hi), doc=desc)
                for name, kind, default, lo, hi, desc in _INPUTS
                if kind == 'NodeSocketFloat' and name not in ('Width', 'Height', 'Clamp Edges')]
    controls += [param('direction_x', -1, '', (-1, 1), 'sweep direction x (image space, y down); (-1, 0) sweeps leftwards, normalised with direction_y'),
                 param('direction_y', 0, '', (-1, 1), 'sweep direction y (image space, y down); (0, 1) sweeps downwards')]
    names = [c.name for c in controls]

    def _stretch_factory(*args, preset=None, direction=None, **kw):
        if len(args) > len(names):
            raise ValueError(f'fx.pixel_stretch takes at most {len(names)} arguments ({names})')
        vals = dict(zip(names, args))
        if preset is not None:
            if preset not in STRETCH_PRESETS:
                raise ValueError(f'preset must be one of {sorted(STRETCH_PRESETS)} (got {preset!r})')
            vals.update(STRETCH_PRESETS[preset])
        if direction is not None:
            vals['direction_x'], vals['direction_y'] = direction
        for k, v in kw.items():
            if k in vals and k not in STRETCH_PRESETS.get(preset, {}):
                raise ValueError(f'fx.pixel_stretch: {k} given twice')
            vals[k] = v
        return vals

    @fx.register('pixel_stretch', 'comp', controls, factory=_stretch_factory)
    def stretch_frame(graph, img, p, ctx):
        """WARNING: the defaults are ONE production frame (progress 0.488, stretch 0.626): fx.pixel_stretch() with no arguments smears about
        60 % of the layer into row-jittered trails (the trail length is a fraction of the layer, at mid sweep). Pick `preset=` ('frame' =
        those defaults, 'light', 'heavy', 'clean') or set `stretch` / `progress` yourself; progress 0 or 1 = the head is off the layer, no
        trail. Sweep row-jittered trails across the upstream RGBA frame; goes on any layer or group."""
        g = _G(graph.tree)
        w, h = ctx.width, ctx.height
        x, y = fx._screen_xy(graph, img, h)
        uv = g.combine(g.mul(x, 1/w), g.sub(1, g.mul(y, 1/h)))
        values = {_PARAM_NAMES[k]: v for k, v in p.items() if k in _PARAM_NAMES}
        values.update({'UV': uv, 'Width': w, 'Height': h, 'Clamp Edges': 1,
                       'Direction': g.combine(p['direction_x'], p['direction_y'])})
        sweep = _sweep(g, values.__getitem__)
        u, v = g.xyz(sweep['Tap UV'])
        tap = _map_uv(graph, img, g.mul(u, w), g.mul(g.sub(1, v), h), w, h)
        for axis in ('X', 'Y'):
            tap.node.inputs['Extension ' + axis].default_value = 'Extend'
        original = sweep['Original']
        trail = g.sub(1, original)
        rgb_weight = g.mul(trail, sweep['Gain'])
        out = graph.node('CompositorNodeCombineColor', 'Stretched RGBA')
        for i, (plain, sample) in enumerate(zip(graph.split_color(img), graph.split_color(tap))):
            value = g.add(g.mul(plain, original), g.mul(sample, trail if i == 3 else rgb_weight))
            core.put(graph.tree, out.inputs[i], value)
        return out.outputs[0]


# Keep rank_order_map and pack_index_map importable in plain Python.
try:
    import bpy as _bpy
except ModuleNotFoundError as _err:
    if _err.name != 'bpy':
        raise
else:
    from . import fx as _fx
    _register_stack(_fx)
