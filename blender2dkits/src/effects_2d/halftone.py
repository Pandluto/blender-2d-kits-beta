"""blender2dkits.halftone -- single-ink rotated-grid halftone screen as shader node groups.

Two node groups (Blender has no image socket, and a group cannot sample an image at a coordinate
derived inside the group, so the screen is split at its one texture lookup):

* ``blender2dkits.halftone_grid``  UV, size, cell, angle  -> Centre UV (where to read the tone), Local (-1..1 in the cell)
* ``blender2dkits.halftone``       Tone, Local, ...       -> Colour, Coverage

``halftone()`` wires grid -> tone-image lookup at the cell centre -> screen and returns the colour socket.
Colours are CSS sRGB code values (see CONTRACT.md); nothing is converted.

Algorithm (ported from the HalftoneInk of a production shot):
  q      = Rot(angle) * pixel / cell          pixel = (x, y) from the top left of the picture
  centre = floor(q) + .5                      tone is read at Rot(-angle)*centre*cell
  local  = fract(q)*2 - 1
  k      = 1 - tone                           tone: grey map, 1 = no ink
  radius = merge * k^2                        merge > ~1.41 lets neighbouring dots touch and fuse
  cover  = ink * smoothstep(edge_lo, edge_hi, radius - |local|) * (k > threshold)
  colour = mix(paper, ink_colour, cover)
Everything is per pixel and deterministic; no numpy pre-pass is needed for this variant.

The print variant of another shot (two-axis measured grid, per-cell radius/width LUTs and
tone-dependent dot/gap colours) is NOT covered: it depends on per-frame measured maps.
"""
import math
import bpy

GRID = "blender2dkits.halftone_grid"
SCREEN = "blender2dkits.halftone"


class _G:
    """Tiny node builder bound to one tree."""

    def __init__(self, tree):
        self.t = tree

    def node(self, kind, **kw):
        n = self.t.nodes.new(kind)
        for k, v in kw.items():
            setattr(n, k, v)
        return n

    def _put(self, sock, v):
        if isinstance(v, bpy.types.NodeSocket):
            self.t.links.new(v, sock)
        else:
            sock.default_value = v

    def op(self, kind, a, b=None, c=None):
        n = self.node("ShaderNodeMath", operation=kind)
        for s, v in zip(n.inputs, (a, b, c)):
            if v is not None:
                self._put(s, v)
        return n.outputs[0]

    def vec(self, kind, a, b=None):
        n = self.node("ShaderNodeVectorMath", operation=kind)
        self._put(n.inputs[0], a)
        if b is not None:
            self._put(n.inputs[1], b)
        return n.outputs["Value" if kind in ("DOT_PRODUCT", "LENGTH") else "Vector"]

    def xyz(self, x, y, z=0.0):
        n = self.node("ShaderNodeCombineXYZ")
        for s, v in zip(n.inputs, (x, y, z)):
            self._put(s, v)
        return n.outputs[0]

    def sep(self, v):
        n = self.node("ShaderNodeSeparateXYZ")
        self.t.links.new(v, n.inputs[0])
        return n.outputs


def _iface(tree, name, kind, default, in_out="INPUT", lo=None, hi=None, desc=""):
    s = tree.interface.new_socket(name=name, in_out=in_out, socket_type=kind)
    if in_out == "INPUT":
        s.default_value = default
        if lo is not None:
            s.min_value = lo
        if hi is not None:
            s.max_value = hi
    if desc:
        s.description = desc
    return s


def _rot(g, xy, c, s, sign):
    """GLSL mat2 columns (c,-s),(s,c) for sign=+1; the inverse for sign=-1."""
    p = g.sep(xy)
    x, y = p[0], p[1]
    ss = g.op("MULTIPLY", s, sign)
    nx = g.op("ADD", g.op("MULTIPLY", x, c), g.op("MULTIPLY", y, ss))
    ny = g.op("SUBTRACT", g.op("MULTIPLY", y, c), g.op("MULTIPLY", x, ss))
    return g.xyz(nx, ny)


def ensure_halftone_grid_group():
    """Node group ``blender2dkits.halftone_grid``. Returns the existing one if present."""
    if GRID in bpy.data.node_groups:
        return bpy.data.node_groups[GRID]
    t = bpy.data.node_groups.new(GRID, "ShaderNodeTree")
    _iface(t, "UV", "NodeSocketVector", (0, 0, 0), desc="Object UV of the picture plane (0..1, v up)")
    _iface(t, "Width", "NodeSocketFloat", 1920.0, lo=1, desc="Picture width, px")
    _iface(t, "Height", "NodeSocketFloat", 816.0, lo=1, desc="Picture height, px")
    _iface(t, "Cell Size", "NodeSocketFloat", 3.84, lo=0.1, desc="Screen pitch, px")
    _iface(t, "Angle", "NodeSocketFloat", -30.0, desc="Screen angle, degrees")
    _iface(t, "Centre UV", "NodeSocketVector", None, "OUTPUT", desc="UV at the cell centre: sample the tone map here")
    _iface(t, "Local", "NodeSocketVector", None, "OUTPUT", desc="Position inside the cell, -1..1 per axis")
    g = _G(t)
    i = g.node("NodeGroupInput")
    o = g.node("NodeGroupOutput")
    uv = g.sep(i.outputs["UV"])
    W, H = i.outputs["Width"], i.outputs["Height"]
    st = g.xyz(g.op("MULTIPLY", uv[0], W), g.op("SUBTRACT", H, g.op("MULTIPLY", uv[1], H)))
    a = g.op("MULTIPLY", i.outputs["Angle"], math.pi / 180)
    c, s = g.op("COSINE", a), g.op("SINE", a)
    cell = i.outputs["Cell Size"]
    inv = g.op("DIVIDE", 1.0, cell)
    q = g.vec("MULTIPLY", _rot(g, st, c, s, 1), g.xyz(inv, inv))
    centre = g.vec("ADD", g.vec("FLOOR", q), (0.5, 0.5, 0))
    px = g.sep(g.vec("MULTIPLY", _rot(g, centre, c, s, -1), g.xyz(cell, cell)))
    pos = g.xyz(g.op("DIVIDE", px[0], W), g.op("SUBTRACT", 1.0, g.op("DIVIDE", px[1], H)))
    local = g.vec("SUBTRACT", g.vec("MULTIPLY", g.vec("FRACTION", q), (2, 2, 0)), (1, 1, 0))
    t.links.new(pos, o.inputs["Centre UV"])
    t.links.new(local, o.inputs["Local"])
    return t


def ensure_halftone_group():
    """Node group ``blender2dkits.halftone`` (the screen proper). Returns the existing one if present."""
    if SCREEN in bpy.data.node_groups:
        return bpy.data.node_groups[SCREEN]
    t = bpy.data.node_groups.new(SCREEN, "ShaderNodeTree")
    _iface(t, "Tone", "NodeSocketFloat", 1.0, lo=0, hi=1, desc="Tone at the cell centre, 1 = paper, 0 = full ink")
    _iface(t, "Local", "NodeSocketVector", (0, 0, 0), desc="From blender2dkits.halftone_grid")
    _iface(t, "Threshold", "NodeSocketFloat", 0.02, lo=0, hi=1, desc="Ink (1 - tone) must exceed this for a dot")
    _iface(t, "Ink Amount", "NodeSocketFloat", 0.9, lo=0, hi=1, desc="Maximum ink opacity")
    _iface(t, "Dot Merge", "NodeSocketFloat", 1.52, lo=0,
           desc="Dot radius at full ink, in half-cells; above ~1.41 neighbouring dots fuse")
    _iface(t, "Edge Low", "NodeSocketFloat", -0.14, desc="Dot edge smoothstep start (half-cell units; <0 = outside the rim)")
    _iface(t, "Edge High", "NodeSocketFloat", 0.10, desc="Dot edge smoothstep end")
    _iface(t, "Ink Colour", "NodeSocketColor", (0x6A / 255, 0x67 / 255, 0xB6 / 255, 1), desc="CSS sRGB code values")
    _iface(t, "Paper Colour", "NodeSocketColor", (1, 1, 1, 1), desc="CSS sRGB code values")
    _iface(t, "Colour", "NodeSocketColor", None, "OUTPUT")
    _iface(t, "Coverage", "NodeSocketFloat", None, "OUTPUT", desc="Ink opacity, 0..Ink Amount")
    g = _G(t)
    i = g.node("NodeGroupInput")
    o = g.node("NodeGroupOutput")
    k = g.op("SUBTRACT", 1.0, i.outputs["Tone"])
    radius = g.op("MULTIPLY", i.outputs["Dot Merge"], g.op("MULTIPLY", k, k))
    dist = g.vec("LENGTH", i.outputs["Local"])
    m = g.node("ShaderNodeMapRange", interpolation_type="SMOOTHSTEP")
    t.links.new(g.op("SUBTRACT", radius, dist), m.inputs[0])
    t.links.new(i.outputs["Edge Low"], m.inputs[1])
    t.links.new(i.outputs["Edge High"], m.inputs[2])
    # the original compares with .01999999 so that an 8-bit 0.02 passes
    on = g.op("GREATER_THAN", k, g.op("SUBTRACT", i.outputs["Threshold"], 1e-8))
    cover = g.op("MULTIPLY", i.outputs["Ink Amount"], g.op("MULTIPLY", m.outputs[0], on))
    mix = g.node("ShaderNodeMixRGB")
    t.links.new(cover, mix.inputs[0])
    t.links.new(i.outputs["Paper Colour"], mix.inputs[1])
    t.links.new(i.outputs["Ink Colour"], mix.inputs[2])
    t.links.new(mix.outputs[0], o.inputs["Colour"])
    t.links.new(cover, o.inputs["Coverage"])
    return t


def _group(tree, group, **inputs):
    n = tree.nodes.new("ShaderNodeGroup")
    n.node_tree = group
    for k, v in inputs.items():
        if isinstance(v, bpy.types.NodeSocket):
            tree.links.new(v, n.inputs[k])
        else:
            n.inputs[k].default_value = v
    return n


def _scene_size():
    r = bpy.context.scene.render
    return int(r.resolution_x), int(r.resolution_y)


def halftone(tree, input_socket=None, *, tone_image, uv=None, size=None, under_alpha=None,
             cell=3.84, angle=-30.0, threshold=0.02, ink=0.9, merge=1.52, edge=(-0.14, 0.10),
             ink_color=(0x6A / 255, 0x67 / 255, 0xB6 / 255, 1), paper_color=(1, 1, 1, 1), filter='gpu',
             return_coverage=False, transparent_paper=False):
    """Wire a halftone screen into a shader ``tree``; return the colour output socket.

    input_socket : optional colour drawn *over* the screen where ``under_alpha`` is 1 (e.g. a
                   continuous-tone image); None = just the dots on paper.
    tone_image   : bpy Image, grey tone map in picture space (1 = paper), Non-Color, same orientation as
                   ``uv``; it is read at the cell centres only.
    uv           : socket with the picture-plane UV; default is a new Texture Coordinate -> UV.
    size         : (width, height) px of the picture the UV covers; None (default) = the current scene's render size
                   (the default used to be (1920, 816), the size of the shot this was ported from).
    cell px; angle deg; threshold 0..1; ink 0..1; merge (half-cell radius at full ink); edge (lo, hi) half-cell
    units; ink_color / paper_color CSS sRGB RGBA. Numbers or sockets are accepted for all of them.
    filter       : how the tone map is read at the cell centre. 'gpu' (default, 'linear' is an alias; what the original port does):
                   one Image Texture 'Linear' lookup, whose mip level the GPU picks from the UV derivatives; since the UV
                   jumps from cell to cell this picks a coarse level at the jumps and the tone is slightly off at cell
                   borders. 'exact': `Graph.tex(..., interp='Exact')`, true bilinear (four nearest fetches and a lerp), no mip.
                   Measured numbers: docs/reference/effects_2d/halftone.md.
    return_coverage : True = return ``(colour, coverage)``; coverage is the screen's own ink opacity (0..ink), the same value
                   the dots are mixed with, so it can drive a mask, a Mix factor or an alpha. Without ``input_socket`` it is the
                   dots only.
    transparent_paper : True = no paper: the colour is the solid ``ink_color`` (``paper_color`` is ignored) and the function
                   returns ``(colour, alpha)`` with alpha = the dot coverage, straight (not premultiplied), ready for
                   ``core.shader_layer`` or a Mix. With ``input_socket`` the picture shows where ``under_alpha`` is 1 and
                   alpha = ``under_alpha + coverage * (1 - under_alpha)``. ``return_coverage`` is implied.
    """
    if filter not in ('gpu', 'linear', 'exact'):
        raise ValueError("filter must be 'gpu' (alias 'linear') or 'exact'")
    if size is None:
        size = _scene_size()
    if uv is None:
        uv = tree.nodes.new("ShaderNodeTexCoord").outputs["UV"]
    grid = _group(tree, ensure_halftone_grid_group(), UV=uv, Width=size[0], Height=size[1],
                  **{"Cell Size": cell, "Angle": angle})
    if filter == 'exact':
        from . import core
        tone_col, _ = core.Graph(tree).tex(tone_image, grid.outputs["Centre UV"], "EXTEND", "Exact")
    else:
        tex = tree.nodes.new("ShaderNodeTexImage")
        tex.image = tone_image
        tex.interpolation = "Linear"
        tex.extension = "EXTEND"
        tree.links.new(grid.outputs["Centre UV"], tex.inputs[0])
        tone_col = tex.outputs["Color"]
    sep = tree.nodes.new("ShaderNodeSeparateColor")
    tree.links.new(tone_col, sep.inputs[0])
    scr = _group(tree, ensure_halftone_group(), Local=grid.outputs["Local"], Threshold=threshold,
                 **{"Ink Amount": ink, "Dot Merge": merge, "Edge Low": edge[0], "Edge High": edge[1],
                    "Ink Colour": ink_color, "Paper Colour": ink_color if transparent_paper else paper_color})
    tree.links.new(sep.outputs[0], scr.inputs["Tone"])
    out = scr.outputs["Colour"]
    cover = scr.outputs["Coverage"]
    ua = 1.0 if under_alpha is None else under_alpha
    if input_socket is not None:
        mix = tree.nodes.new("ShaderNodeMixRGB")
        if isinstance(under_alpha, bpy.types.NodeSocket):
            tree.links.new(under_alpha, mix.inputs[0])
        else:
            mix.inputs[0].default_value = ua
        tree.links.new(out, mix.inputs[1])
        tree.links.new(input_socket, mix.inputs[2])
        out = mix.outputs[0]
    if transparent_paper:
        g = _G(tree)
        alpha = cover if input_socket is None else g.op("ADD", ua, g.op("MULTIPLY", cover, g.op("SUBTRACT", 1.0, ua)))
        return out, alpha
    if return_coverage:
        return out, cover
    return out
