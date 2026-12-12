"""blender2dkits.mask - shader-level masks on a layer's alpha (no compositor, no extra render layer).

A mask is a node group ``blender2dkits.mask_*`` that multiplies an alpha socket by a 0..1 coverage computed per pixel from
the **frame pixel position** (origin top left of the frame, x right, y down, like everything in blender2dkits). Kinds:

* ``rect``      rectangle (optional corner radius)           group ``blender2dkits.mask_rect``
* ``ellipse``   ellipse in a bounding rectangle              group ``blender2dkits.mask_ellipse``
* ``gradient``  linear gradient between two points           group ``blender2dkits.mask_gradient``
* ``polygon``   any simple polygon (even-odd), pixel coords  group ``blender2dkits.mask_polygon.<hash>``
* ``image``     mask image, alpha / luma / r / g / b channel group ``blender2dkits.mask_image.<image>.<channel>``
* ``tile_image`` tileable texture mask (scale, rotation, levels) group ``blender2dkits.mask_tile.<image>.<channel>``

Edge treatment: shapes are signed distances ``d`` (px, negative inside); coverage = clamp(0.5 - d / w) with
``w = max(feather, 1)`` px. ``feather = 0`` therefore is a 1 px linear anti-aliased edge (exact box coverage for
straight axis-aligned edges), ``feather = F`` a ramp F px wide centred on the shape edge. ``smooth`` (0..1) blends the
ramp towards smoothstep. ``invert`` flips the mask, ``opacity`` (0..1) is the mask strength (0 = mask off).
Exposed, keyframable group inputs: ``Offset X``, ``Offset Y`` (px, moves the mask), ``Feather``, ``Invert``,
``Opacity``, ``Smooth`` plus the shape inputs (``X Y W H Radius`` / ``X1 Y1 X2 Y2``).
``rect``, ``ellipse`` and ``polygon`` also have ``Expansion`` (px, AE Mask Expansion: > 0 grows the shape outwards, < 0
shrinks it; keyable with ``Mask.key_expansion``). Rect and polygon: the signed distance minus the expansion (a rect's
corner radius grows with it, sharp corners round off; shrinking keeps them sharp). Ellipse: both radii plus the expansion,
same centre (the mask disappears when a radius reaches 0).

`add_mask(..., follow=True)` attaches the mask to the layer (coordinates of the layer's rest pose, evaluated in
object space, so it follows the layer's own, pivot and group transforms).

Helpers follow the blender2dkits contract ``fn(tree, alpha_socket, **params) -> alpha_socket``; `add_mask(layer, kind, **p)`
inserts a mask between the layer's material alpha and its "Opacity" node and returns a `Mask` handle.
Polygon masks (and image masks with a feather, or given as an array) are baked once to a float image; a polygon
bakes a signed-distance field so its feather and offset stay keyable. Image-mask feather is static (a baked
Gaussian blur, feather = sigma * 2).
"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

import bpy

from . import core

S = core.S
__all__ = ['rect', 'ellipse', 'gradient', 'polygon', 'image', 'tile_image', 'points', 'bars', 'points_layer',
           'bars_layer', 'add_mask', 'swap_image', 'Mask', 'ensure_rect_group', 'ensure_ellipse_group',
           'ensure_gradient_group', 'ensure_polygon_group', 'ensure_image_group', 'ensure_tile_group',
           'ensure_marks_group']

KINDS = ('rect', 'ellipse', 'gradient', 'polygon', 'image', 'tile_image', 'points', 'bars')
LUMA = (0.2126, 0.7152, 0.0722)


# ---------------------------------------------------------------- group building

_COMMON = [('Offset X', 0.0, -1e5, 1e5), ('Offset Y', 0.0, -1e5, 1e5), ('Feather', 0.0, 0.0, 1e5),
           ('Invert', 0.0, 0.0, 1.0), ('Opacity', 1.0, 0.0, 1.0), ('Smooth', 0.0, 0.0, 1.0),
           ('Follow', 0.0, 0.0, 1.0), ('Rest X', 0.0, -1e5, 1e5), ('Rest Y', 0.0, -1e5, 1e5)]


class _B(core.Graph):
    def lerp(self, a, b, f):
        return self.op('ADD', a, self.op('MULTIPLY', self.op('SUBTRACT', b, a), f))

    def clamp01(self, x):
        n = self.node('ShaderNodeMath')
        n.operation = 'ADD'
        n.use_clamp = True
        core.put(self.tree, n.inputs[0], x)
        n.inputs[1].default_value = 0.0
        return n.outputs[0]

    def sqr(self, x):
        return self.op('MULTIPLY', x, x)

    def smoothstep01(self, t):
        return self.op('MULTIPLY', self.sqr(t), self.op('SUBTRACT', 3, self.op('MULTIPLY', t, 2)))


_EXPANSION = [('Expansion', 0.0, -1e5, 1e5)]


def _new_group(name, extra, tail=()):
    """Group with inputs Alpha + extra [(name, default, lo, hi)] + common + tail, output Alpha. Returns (tree, B, inputs).
    `tail` goes after the common inputs so the input indices of older groups stay the same."""
    t = bpy.data.node_groups.new(name, 'ShaderNodeTree')
    for nm, default, lo, hi in [('Alpha', 1.0, 0.0, 1.0)] + list(extra) + _COMMON + list(tail):
        s = t.interface.new_socket(name=nm, in_out='INPUT', socket_type='NodeSocketFloat')
        s.default_value, s.min_value, s.max_value = default, lo, hi
    t.interface.new_socket(name='Alpha', in_out='OUTPUT', socket_type='NodeSocketFloat')
    t.interface.new_socket(name='Cover', in_out='OUTPUT', socket_type='NodeSocketFloat')    # mask factor (intersect)
    t.interface.new_socket(name='Amount', in_out='OUTPUT', socket_type='NodeSocketFloat')   # Opacity * inverted shape
    gi = t.nodes.new('NodeGroupInput')
    go = t.nodes.new('NodeGroupOutput')
    b = _B(t)
    return t, b, gi.outputs, go


def _pixel(b, i):
    """Pixel position minus the mask offset: (x, y) float sockets. Follow = 0: the frame pixel (world position).
    Follow = 1: the pixel in the layer's REST frame, from the object-space position, so the mask is carried along by
    every transform of the layer (its own, its pivot's, its group's): (Rest X, Rest Y) + object-local px."""
    pos = b.node('ShaderNodeNewGeometry').outputs['Position']
    sep = b.node('ShaderNodeSeparateXYZ')
    b.tree.links.new(pos, sep.inputs[0])
    wx, wy = b.op('MULTIPLY', sep.outputs[0], 1 / S), b.op('MULTIPLY', sep.outputs[1], -1 / S)
    loc = b.node('ShaderNodeTexCoord').outputs['Object']
    sepl = b.node('ShaderNodeSeparateXYZ')
    b.tree.links.new(loc, sepl.inputs[0])
    lx = b.op('ADD', i['Rest X'], b.op('MULTIPLY', sepl.outputs[0], 1 / S))
    ly = b.op('ADD', i['Rest Y'], b.op('MULTIPLY', sepl.outputs[1], -1 / S))
    px = b.op('SUBTRACT', b.lerp(wx, lx, i['Follow']), i['Offset X'])
    py = b.op('SUBTRACT', b.lerp(wy, ly, i['Follow']), i['Offset Y'])
    return px, py


def _tail_m(b, i, go, m):
    """invert, strength, multiply the incoming alpha."""
    m = b.op('ADD', m, b.op('MULTIPLY', i['Invert'], b.op('SUBTRACT', 1, b.op('MULTIPLY', m, 2))))
    cover = b.op('SUBTRACT', 1, b.op('MULTIPLY', i['Opacity'], b.op('SUBTRACT', 1, m)))
    out = b.op('MULTIPLY', i['Alpha'], cover)
    b.tree.links.new(out, go.inputs[0])
    b.tree.links.new(cover, go.inputs[1])
    b.tree.links.new(b.op('MULTIPLY', i['Opacity'], m), go.inputs[2])
    b.arrange()


def _tail_sd(b, i, go, d):
    w = b.op('MAXIMUM', i['Feather'], 1)
    t = b.clamp01(b.op('SUBTRACT', 0.5, b.op('DIVIDE', d, w)))
    m = b.lerp(t, b.smoothstep01(t), i['Smooth'])
    _tail_m(b, i, go, m)


def _rect_sd(b, x, y, w, h, r, px, py):
    cx, cy = b.op('ADD', x, b.op('MULTIPLY', w, .5)), b.op('ADD', y, b.op('MULTIPLY', h, .5))
    hw = b.op('SUBTRACT', b.op('MULTIPLY', w, .5), r)
    hh = b.op('SUBTRACT', b.op('MULTIPLY', h, .5), r)
    qx = b.op('SUBTRACT', b.op('ABSOLUTE', b.op('SUBTRACT', px, cx)), hw)
    qy = b.op('SUBTRACT', b.op('ABSOLUTE', b.op('SUBTRACT', py, cy)), hh)
    out = b.op('SQRT', b.op('ADD', b.sqr(b.op('MAXIMUM', qx, 0)), b.sqr(b.op('MAXIMUM', qy, 0))))
    inner = b.op('MINIMUM', b.op('MAXIMUM', qx, qy), 0)
    return b.op('SUBTRACT', b.op('ADD', out, inner), r)


def ensure_rect_group():
    """``blender2dkits.mask_rect``: inputs Alpha, X, Y, W, H (px), Radius (px) + common + Expansion (px); output Alpha.
    Expansion E: the signed distance minus E, i.e. the rect grown by E on every side with corner radius Radius + E
    (E < 0: shrunk, radius max(Radius + E, 0))."""
    if 'blender2dkits.mask_rect' in bpy.data.node_groups:
        return bpy.data.node_groups['blender2dkits.mask_rect']
    t, b, i, go = _new_group('blender2dkits.mask_rect', [('X', 0, -1e5, 1e5), ('Y', 0, -1e5, 1e5), ('W', 100, 0, 1e5),
                                                 ('H', 100, 0, 1e5), ('Radius', 0, 0, 1e5)], _EXPANSION)
    px, py = _pixel(b, i)
    d = _rect_sd(b, i['X'], i['Y'], i['W'], i['H'], i['Radius'], px, py)
    _tail_sd(b, i, go, b.op('SUBTRACT', d, i['Expansion']))
    return t


def ensure_ellipse_group():
    """``blender2dkits.mask_ellipse``: inputs Alpha, X, Y, W, H (bounding rectangle, px) + common + Expansion (px). The
    distance is the first-order ellipse approximation d = k0 (k0 - 1) / k1 (exact for circles). Expansion E: radii
    W / 2 + E and H / 2 + E around the same centre; when one of them reaches 0 the mask is empty."""
    if 'blender2dkits.mask_ellipse' in bpy.data.node_groups:
        return bpy.data.node_groups['blender2dkits.mask_ellipse']
    t, b, i, go = _new_group('blender2dkits.mask_ellipse', [('X', 0, -1e5, 1e5), ('Y', 0, -1e5, 1e5), ('W', 100, 1e-3, 1e5),
                                                    ('H', 100, 1e-3, 1e5)], _EXPANSION)
    px, py = _pixel(b, i)
    hx, hy = b.op('MULTIPLY', i['W'], .5), b.op('MULTIPLY', i['H'], .5)       # centre offsets (unchanged by expansion)
    ex, ey = b.op('ADD', hx, i['Expansion']), b.op('ADD', hy, i['Expansion'])
    gone = b.op('MAXIMUM', b.op('LESS_THAN', ex, 1e-4), b.op('LESS_THAN', ey, 1e-4))
    rx, ry = b.op('MAXIMUM', ex, 1e-4), b.op('MAXIMUM', ey, 1e-4)
    dx = b.op('ADD', b.op('SUBTRACT', px, b.op('ADD', i['X'], hx)), 1e-3)
    dy = b.op('ADD', b.op('SUBTRACT', py, b.op('ADD', i['Y'], hy)), 1e-3)
    k0 = b.op('SQRT', b.op('ADD', b.sqr(b.op('DIVIDE', dx, rx)), b.sqr(b.op('DIVIDE', dy, ry))))
    k1 = b.op('SQRT', b.op('ADD', b.sqr(b.op('DIVIDE', dx, b.sqr(rx))), b.sqr(b.op('DIVIDE', dy, b.sqr(ry)))))
    d = b.op('DIVIDE', b.op('MULTIPLY', k0, b.op('SUBTRACT', k0, 1)), b.op('MAXIMUM', k1, 1e-9))
    _tail_sd(b, i, go, b.op('ADD', d, b.op('MULTIPLY', gone, 1e6)))
    return t


def ensure_gradient_group():
    """``blender2dkits.mask_gradient``: inputs Alpha, X1, Y1, X2, Y2 (px) + common. Mask 1 at point 1, 0 at point 2
    (linear in between; ``Feather`` is unused: the gradient length is the feather)."""
    if 'blender2dkits.mask_gradient' in bpy.data.node_groups:
        return bpy.data.node_groups['blender2dkits.mask_gradient']
    t, b, i, go = _new_group('blender2dkits.mask_gradient', [('X1', 0, -1e5, 1e5), ('Y1', 0, -1e5, 1e5),
                                                     ('X2', 100, -1e5, 1e5), ('Y2', 0, -1e5, 1e5)])
    px, py = _pixel(b, i)
    ex, ey = b.op('SUBTRACT', i['X2'], i['X1']), b.op('SUBTRACT', i['Y2'], i['Y1'])
    den = b.op('MAXIMUM', b.op('ADD', b.sqr(ex), b.sqr(ey)), 1e-9)
    num = b.op('ADD', b.op('MULTIPLY', b.op('SUBTRACT', px, i['X1']), ex),
               b.op('MULTIPLY', b.op('SUBTRACT', py, i['Y1']), ey))
    s = b.clamp01(b.op('SUBTRACT', 1, b.op('DIVIDE', num, den)))
    _tail_m(b, i, go, b.lerp(s, b.smoothstep01(s), i['Smooth']))
    return t


def _bake_image(name, rows_top_first):
    """Generated float image (R=G=B=value, A=1) from a (H, W) array, top row first. Packed into the file."""
    import numpy as np
    a = np.asarray(rows_top_first, np.float32)
    h, w = a.shape
    img = bpy.data.images.get(name)
    if img is not None and tuple(img.size) == (w, h):
        return img
    if img is not None:
        bpy.data.images.remove(img)
    img = bpy.data.images.new(name, w, h, alpha=True, float_buffer=True, is_data=True)
    img.colorspace_settings.name = 'Non-Color'
    img.alpha_mode = 'CHANNEL_PACKED'
    buf = np.ones((h, w, 4), np.float32)
    buf[..., 0] = buf[..., 1] = buf[..., 2] = a[::-1]
    img.pixels.foreach_set(buf.ravel())
    img.update()
    try:
        img.pack()
    except RuntimeError:
        pass
    return img


def ensure_polygon_group(image):
    """``blender2dkits.mask_polygon.<image>``: samples a baked signed-distance image (R = px, negative inside).
    Inputs: Alpha, X, Y, W, H (px rectangle the image covers) + common + Expansion (px: the distance threshold moves by it,
    so the edge moves outwards by E, convex corners round off when growing)."""
    name = f'blender2dkits.mask_polygon.{image.name}'
    if name in bpy.data.node_groups:
        return bpy.data.node_groups[name]
    t, b, i, go = _new_group(name, [('X', 0, -1e5, 1e5), ('Y', 0, -1e5, 1e5), ('W', 100, 1, 1e5), ('H', 100, 1, 1e5)],
                             _EXPANSION)
    px, py = _pixel(b, i)
    u = b.op('DIVIDE', b.op('SUBTRACT', px, i['X']), i['W'])
    v = b.op('SUBTRACT', 1, b.op('DIVIDE', b.op('SUBTRACT', py, i['Y']), i['H']))
    xyz = b.node('ShaderNodeCombineXYZ')
    t.links.new(u, xyz.inputs[0])
    t.links.new(v, xyz.inputs[1])
    tex = b.node('ShaderNodeTexImage', 'Signed distance (px)')
    tex.image = image
    tex.extension = 'EXTEND'
    tex.interpolation = 'Linear'
    t.links.new(xyz.outputs[0], tex.inputs[0])
    sep = b.node('ShaderNodeSeparateColor')
    t.links.new(tex.outputs['Color'], sep.inputs[0])
    _tail_sd(b, i, go, b.op('SUBTRACT', sep.outputs[0], i['Expansion']))
    return t


def _extract_channel(b, tex, channel):
    """Extract a scalar mask socket from a ShaderNodeTexImage (alpha | luma | red | green | blue)."""
    if channel == 'alpha':
        return tex.outputs['Alpha']
    sep = b.node('ShaderNodeSeparateColor')
    b.tree.links.new(tex.outputs['Color'], sep.inputs[0])
    if channel == 'luma':
        return b.op('ADD', b.op('ADD', b.op('MULTIPLY', sep.outputs[0], LUMA[0]),
                                b.op('MULTIPLY', sep.outputs[1], LUMA[1])),
                    b.op('MULTIPLY', sep.outputs[2], LUMA[2]))
    return sep.outputs[('red', 'green', 'blue').index(channel)]


def ensure_image_group(image, channel='alpha'):
    """``blender2dkits.mask_image.<image>.<channel>``: channel in alpha|luma|red|green|blue. Inputs: Alpha, X, Y, W, H (px
    rectangle the image is stretched over) + common (Feather is unused: static blur is baked)."""
    if channel not in ('alpha', 'luma', 'red', 'green', 'blue'):
        raise ValueError("channel must be alpha|luma|red|green|blue")
    name = f'blender2dkits.mask_image.{image.name}.{channel}'
    if name in bpy.data.node_groups:
        return bpy.data.node_groups[name]
    t, b, i, go = _new_group(name, [('X', 0, -1e5, 1e5), ('Y', 0, -1e5, 1e5), ('W', 100, 1, 1e5), ('H', 100, 1, 1e5)])
    px, py = _pixel(b, i)
    u = b.op('DIVIDE', b.op('SUBTRACT', px, i['X']), i['W'])
    v = b.op('SUBTRACT', 1, b.op('DIVIDE', b.op('SUBTRACT', py, i['Y']), i['H']))
    xyz = b.node('ShaderNodeCombineXYZ')
    t.links.new(u, xyz.inputs[0])
    t.links.new(v, xyz.inputs[1])
    tex = b.node('ShaderNodeTexImage', 'Mask image')
    tex.image = image
    tex.extension = 'CLIP'
    tex.interpolation = 'Linear'
    t.links.new(xyz.outputs[0], tex.inputs[0])
    _tail_m(b, i, go, _extract_channel(b, tex, channel))
    return t


def ensure_tile_group(image, channel='luma'):
    """``blender2dkits.mask_tile.<image>.<channel>``: seamless repeating image mask with scale, rotation (deg clockwise),
    and Black/White level remap. Inputs: Alpha, Tile W, Tile H, Scale, Rotation, Black, White + common."""
    if channel not in ('alpha', 'luma', 'red', 'green', 'blue'):
        raise ValueError("channel must be alpha|luma|red|green|blue")
    name = f'blender2dkits.mask_tile.{image.name}.{channel}'
    if name in bpy.data.node_groups:
        return bpy.data.node_groups[name]
    iw, ih = max(1.0, float(image.size[0])), max(1.0, float(image.size[1]))
    extra = [('Tile W', iw, 1.0, 1e5), ('Tile H', ih, 1.0, 1e5), ('Scale', 1.0, 1e-4, 1e4),
             ('Rotation', 0.0, -3600.0, 3600.0), ('Black', 0.0, 0.0, 1.0), ('White', 1.0, 0.0, 1.0)]
    t, b, i, go = _new_group(name, extra)
    px, py = _pixel(b, i)
    rad = b.op('RADIANS', i['Rotation'])
    ca, sa = b.op('COSINE', rad), b.op('SINE', rad)
    rx = b.op('ADD', b.op('MULTIPLY', px, ca), b.op('MULTIPLY', py, sa))
    ry = b.op('SUBTRACT', b.op('MULTIPLY', py, ca), b.op('MULTIPLY', px, sa))
    tw = b.op('MAXIMUM', b.op('MULTIPLY', i['Tile W'], i['Scale']), 1e-4)
    th = b.op('MAXIMUM', b.op('MULTIPLY', i['Tile H'], i['Scale']), 1e-4)
    u = b.op('DIVIDE', rx, tw)
    v = b.op('SUBTRACT', 1.0, b.op('DIVIDE', ry, th))
    xyz = b.node('ShaderNodeCombineXYZ')
    t.links.new(u, xyz.inputs[0])
    t.links.new(v, xyz.inputs[1])
    tex = b.node('ShaderNodeTexImage', 'Tile mask image')
    tex.image = image
    tex.extension = 'REPEAT'
    tex.interpolation = 'Linear'
    t.links.new(xyz.outputs[0], tex.inputs[0])
    raw = _extract_channel(b, tex, channel)
    span = b.op('MAXIMUM', b.op('SUBTRACT', i['White'], i['Black']), 1e-4)
    lvl = b.clamp01(b.op('DIVIDE', b.op('SUBTRACT', raw, i['Black']), span))
    m = b.lerp(lvl, b.smoothstep01(lvl), i['Smooth'])
    _tail_m(b, i, go, m)
    return t


# ---------------------------------------------------------------- wiring helpers

def _instance(tree, group, alpha, values, name=None):
    n = tree.nodes.new('ShaderNodeGroup')
    n.node_tree = group
    n.label = name or group.name
    if name:
        n.name = name
    core.put(tree, n.inputs['Alpha'], alpha)
    for k, v in values.items():
        if k not in n.inputs:
            if k == 'Expansion' and float(v) == 0.0:      # a group saved before Expansion existed: same picture at 0
                continue
            raise ValueError(f'node group {group.name!r} has no input {k!r} (a group from an older blender2dkits version in '
                             f'this file: delete it and let blender2dkits create it again)')
        n.inputs[k].default_value = float(v)
    return n


def _common(feather, invert, opacity, offset, smooth, follow=False, rest=(0, 0)):
    ox, oy = offset
    return {'Feather': feather, 'Invert': 1.0 if invert else 0.0, 'Opacity': opacity, 'Offset X': ox,
            'Offset Y': oy, 'Smooth': float(smooth), 'Follow': 1.0 if follow else 0.0, 'Rest X': rest[0],
            'Rest Y': rest[1]}


def rect(tree, alpha, rect, radius=0.0, feather=0.0, invert=False, opacity=1.0, offset=(0, 0), smooth=0.0, name=None,
         follow=False, rest=(0, 0), expansion=0.0):
    """Rectangle mask. rect=(x, y, w, h) frame px; radius = corner radius px; feather/offset/opacity: see module doc.
    expansion: px, > 0 grows the rect on every side (corner radius + expansion), < 0 shrinks it; keyable.
    Returns the new alpha socket (`socket.node` is the group node)."""
    x, y, w, h = rect
    v = dict(X=x, Y=y, W=w, H=h, Radius=radius, Expansion=float(expansion),
             **_common(feather, invert, opacity, offset, smooth, follow, rest))
    return _instance(tree, ensure_rect_group(), alpha, v, name).outputs['Alpha']


def ellipse(tree, alpha, rect, feather=0.0, invert=False, opacity=1.0, offset=(0, 0), smooth=0.0, name=None,
            follow=False, rest=(0, 0), expansion=0.0):
    """Ellipse inscribed in rect=(x, y, w, h) frame px. expansion: px added to both radii (same centre), keyable."""
    x, y, w, h = rect
    v = dict(X=x, Y=y, W=w, H=h, Expansion=float(expansion), **_common(feather, invert, opacity, offset, smooth, follow, rest))
    return _instance(tree, ensure_ellipse_group(), alpha, v, name).outputs['Alpha']


def gradient(tree, alpha, p1, p2=None, invert=False, opacity=1.0, offset=(0, 0), smooth=0.0, name=None, feather=0.0,
             follow=False, rest=(0, 0)):
    """Linear gradient mask: 1 at p1=(x1, y1), 0 at p2=(x2, y2) frame px, linear in between, clamped outside.
    Supply the two frame-pixel points separately or packed flat or nested in p1."""
    p1, p2 = core._two_points(p1, p2)
    v = dict(X1=p1[0], Y1=p1[1], X2=p2[0], Y2=p2[1], **_common(feather, invert, opacity, offset, smooth, follow, rest))
    return _instance(tree, ensure_gradient_group(), alpha, v, name).outputs['Alpha']


def _polygon_sdf(points, bx0, by0, bw, bh, margin):
    import numpy as np
    xs = bx0 + np.arange(bw, dtype=np.float32)[None, :] + .5
    ys = by0 + np.arange(bh, dtype=np.float32)[:, None] + .5
    xs, ys = np.broadcast_to(xs, (bh, bw)), np.broadcast_to(ys, (bh, bw))
    best = np.full((bh, bw), 1e9, np.float32)
    inside = np.zeros((bh, bw), bool)
    n = len(points)
    for k in range(n):
        x1, y1 = points[k]
        x2, y2 = points[(k + 1) % n]
        ex, ey = x2 - x1, y2 - y1
        den = max(ex * ex + ey * ey, 1e-12)
        t = np.clip(((xs - x1) * ex + (ys - y1) * ey) / den, 0, 1)
        best = np.minimum(best, np.hypot(xs - (x1 + t * ex), ys - (y1 + t * ey)))
        if y1 != y2:
            cross = (y1 > ys) != (y2 > ys)
            xi = x1 + (ys - y1) * ex / (y2 - y1)
            inside ^= cross & (xs < xi)
    sd = np.where(inside, -best, best)
    return np.clip(sd, -margin, margin)


FULL_SUFFIX = '_f'   # a polygon mask's full-float distance image: `<image>_f`, with its own group


def _full_float(img):
    """The full-float twin ``<image>_f`` of a polygon mask's baked distance image (made from its pixels when missing).

    Blender sends float images to the GPU as half floats by default: exact enough at the edge (distance 0), but an expanded
    edge reads the field at |d| = expansion, where half floats step 1/128 px at 8-16 px and 1/16 px at 64 px (up to ~16 code
    values on a hard edge). The half-float image is shared by every polygon mask with the same points and margin, so a mask
    with an expansion gets this separate twin: masks without one keep the half-float image and render exactly as before."""
    import numpy as np
    if img.name.endswith(FULL_SUFFIX) and not img.use_half_precision:
        return img
    tw = bpy.data.images.get(img.name + FULL_SUFFIX)
    if tw is None:
        w, h = img.size
        buf = np.empty(w * h * 4, np.float32)
        img.pixels.foreach_get(buf)
        tw = _bake_image(img.name + FULL_SUFFIX, buf.reshape(h, w, 4)[::-1, :, 0])
    tw.use_half_precision = False
    return tw


def _sdf_full_precision(node):
    """Point this polygon mask node at the group of its full-float distance image (`_full_float`); input values, keys and
    links stay (same inputs). Other masks that share the half-float group are not touched."""
    tex = next((n for n in node.node_tree.nodes if n.bl_idname == 'ShaderNodeTexImage' and n.image is not None), None)
    if tex is None or not tex.image.use_half_precision:
        return
    group = ensure_polygon_group(_full_float(tex.image))
    vals = {s.identifier: s.default_value for s in node.inputs if hasattr(s, 'default_value')}
    node.node_tree = group
    for s in node.inputs:
        if s.identifier in vals and hasattr(s, 'default_value'):
            s.default_value = vals[s.identifier]


def polygon(tree, alpha, points, feather=0.0, invert=False, opacity=1.0, offset=(0, 0), smooth=0.0, margin=64,
            name=None, follow=False, rest=(0, 0), expansion=0.0):
    """Polygon mask, points=[(x, y), ...] frame px (even-odd fill). The signed-distance field is baked once for
    the polygon's bounding box + `margin` px (so keep every keyed |expansion| + feather / 2 below margin - 2 and a keyed
    offset modest; the field continues outwards constant past the baked area). expansion: px, the distance threshold
    moves by it (> 0 grows, < 0 shrinks; keyable). A nonzero build-time expansion raises `margin` to at least
    |expansion| + max(feather, 1) / 2 + 4."""
    pts = [(float(x), float(y)) for x, y in points]
    if len(pts) < 3:
        raise ValueError('polygon needs at least 3 points')
    if float(expansion) != 0.0:       # room for the expanded edge and its ramp (unchanged when there is no expansion)
        margin = max(int(margin), int(math.ceil(abs(float(expansion)) + max(float(feather), 1.0) / 2.0)) + 4)
    bx0 = int(math.floor(min(p[0] for p in pts))) - margin
    by0 = int(math.floor(min(p[1] for p in pts))) - margin
    bw = int(math.ceil(max(p[0] for p in pts))) + margin - bx0
    bh = int(math.ceil(max(p[1] for p in pts))) + margin - by0
    key = hashlib.md5(json.dumps([pts, margin]).encode()).hexdigest()[:10]
    name_img = f'k2d_mask_poly_{key}' + (FULL_SUFFIX if float(expansion) != 0.0 else '')   # see _full_float
    img = bpy.data.images.get(name_img)
    if img is None:
        img = _bake_image(name_img, _polygon_sdf(pts, bx0, by0, bw, bh, margin))
    if float(expansion) != 0.0:
        img.use_half_precision = False
    v = dict(X=bx0, Y=by0, W=bw, H=bh, Expansion=float(expansion),
             **_common(feather, invert, opacity, offset, smooth, follow, rest))
    return _instance(tree, ensure_polygon_group(img), alpha, v, name).outputs['Alpha']


def _gauss_blur(a, sigma):
    import numpy as np
    r = max(1, int(math.ceil(3 * sigma)))
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2)
    k /= k.sum()
    p = np.pad(a, r)
    p = sum(k[j] * p[:, j:j + a.shape[1]] for j in range(2 * r + 1))
    return sum(k[j] * p[j:j + a.shape[0]] for j in range(2 * r + 1))


def _gauss_blur_wrap(a, sigma):
    import numpy as np
    r = max(1, int(math.ceil(3 * sigma)))
    h, w = a.shape
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2)
    k /= k.sum()
    yi = np.arange(-r, h + r) % h
    xi = np.arange(-r, w + r) % w
    p = a[np.ix_(yi, xi)]
    p = sum(k[j] * p[:, j:j + w] for j in range(2 * r + 1))
    return sum(k[j] * p[j:j + h] for j in range(2 * r + 1))


def _channel_array(img, channel):
    import numpy as np
    w, h = img.size
    a = np.empty(w * h * 4, np.float32)
    img.pixels.foreach_get(a)
    a = a.reshape(h, w, 4)[::-1]                    # top row first
    if channel == 'alpha':
        return a[..., 3]
    if channel == 'luma':
        return a[..., 0] * LUMA[0] + a[..., 1] * LUMA[1] + a[..., 2] * LUMA[2]
    return a[..., ('red', 'green', 'blue').index(channel)]


def _prepare_mask_image(path, array, channel, feather, wrap=False):
    """Load PNG or pack numpy array into a bpy Image for mask/tile use. Returns (img, eff_channel, w, h, pad)."""
    import numpy as np
    if (path is None) == (array is None):
        raise ValueError('give exactly one of path / array')
    if array is not None:
        arr = np.asarray(array, np.float32)
        if arr.ndim == 2:
            channel = 'red'
        else:
            rgba_ = np.ones(arr.shape[:2] + (4,), np.float32)
            rgba_[..., :arr.shape[2]] = arr
            arr = (rgba_[..., 3] if channel == 'alpha' else
                   rgba_[..., 0] * LUMA[0] + rgba_[..., 1] * LUMA[1] + rgba_[..., 2] * LUMA[2] if channel == 'luma'
                   else rgba_[..., ('red', 'green', 'blue').index(channel)])
            channel = 'red'
        h, w = arr.shape
        src = None
        tag = hashlib.md5(arr.tobytes() + bytes(str(arr.shape), 'ascii')).hexdigest()[:10]
    else:
        src = core.load_image(path)
        w, h = src.size
        arr = None
        tag = None
    pad = 0
    if feather > 0 or src is None:
        if arr is None:
            arr = _channel_array(src, channel)
            tag = hashlib.md5((str(Path(path).resolve()) + channel).encode()).hexdigest()[:10]
            channel = 'red'
        if feather > 0:
            sigma = feather / 2.0
            if wrap:
                arr = _gauss_blur_wrap(arr, sigma)
            else:
                pad = int(math.ceil(3 * sigma))
                arr = _gauss_blur(np.pad(arr, pad), sigma)
        prefix = 'k2d_mask_tile' if wrap else 'k2d_mask_img'
        img = _bake_image(f'{prefix}_{tag}_{feather:g}', arr)
    else:
        img = src
    return img, channel, w, h, pad


def image(tree, alpha, path=None, array=None, rect=None, channel='alpha', feather=0.0, invert=False, opacity=1.0,
          offset=(0, 0), smooth=0.0, name=None, follow=False, rest=(0, 0)):
    """Image mask. Source: `path` (PNG, raw code values) or `array` ((H, W) or (H, W, 3|4) floats 0..1, top row
    first). channel: alpha|luma|red|green|blue (luma = Rec.709 weights on code values; array: its own channel
    meaning, a 2-D array is the mask itself). rect=(x, y, w, h) frame px the image is stretched over (default: image
    size at (0, 0)); outside the image the mask is 0 (before invert). feather: static, a baked Gaussian blur with
    sigma = feather / 2 px (the image is padded, so the edges blur outwards too)."""
    img, channel, w, h, pad = _prepare_mask_image(path, array, channel, feather, wrap=False)
    if rect is None:
        rect = (0, 0, w, h)
    x, y, rw, rh = rect
    if pad > 0:
        sx, sy = rw / w, rh / h                         # px of frame per image pixel
        x, y, rw, rh = x - pad * sx, y - pad * sy, rw + 2 * pad * sx, rh + 2 * pad * sy
    v = dict(X=x, Y=y, W=rw, H=rh, **_common(0.0, invert, opacity, offset, smooth, follow, rest))
    return _instance(tree, ensure_image_group(img, channel), alpha, v, name).outputs['Alpha']


def tile_image(tree, alpha, path=None, array=None, tile_size=None, channel='luma', scale=1.0, rotation=0.0,
               levels=(0.0, 1.0), feather=0.0, invert=False, opacity=1.0, offset=(0, 0), smooth=0.0, name=None,
               follow=False, rest=(0, 0)):
    """Seamless repeating texture mask. Source: `path` or `array` ((H, W) or (H, W, 3|4) 0..1). `tile_size=(tw, th)` px
    overrides the base tile dimensions (default: image size); `scale` scales tiles uniformly; `rotation` rotates
    clockwise in degrees; `levels=(black, white)` remaps contrast before invert/opacity; `feather` runs a wrap-padded
    periodic Gaussian blur (sigma = feather / 2 px)."""
    img, channel, w, h, _ = _prepare_mask_image(path, array, channel, feather, wrap=True)
    tw, th = tile_size if tile_size is not None else (w, h)
    blk, wht = float(levels[0]), float(levels[1])
    v = dict(Tile_W=tw, Tile_H=th, Scale=scale, Rotation=rotation, Black=blk, White=wht,
             **_common(0.0, invert, opacity, offset, smooth, follow, rest))
    v = {'Tile W': v.pop('Tile_W'), 'Tile H': v.pop('Tile_H'), **v}
    return _instance(tree, ensure_tile_group(img, channel), alpha, v, name).outputs['Alpha']


# ---------------------------------------------------------------- batch marks: dots and bars

def ensure_marks_group(image):
    """``blender2dkits.mask_marks.<image>``: samples a baked coverage image (R) like the image mask, times a keyable reveal
    window. Inputs: Alpha, X, Y, W, H (px rectangle the image covers), Win X0, Win X1, Win Y0, Win Y1 (px; the marks show
    only inside the window, 1 px box-coverage edges; defaults +-1e5 = everything) + common."""
    name = f'blender2dkits.mask_marks.{image.name}'
    if name in bpy.data.node_groups:
        return bpy.data.node_groups[name]
    t, b, i, go = _new_group(name, [('X', 0, -1e5, 1e5), ('Y', 0, -1e5, 1e5), ('W', 100, 1, 1e5), ('H', 100, 1, 1e5),
                                    ('Win X0', -1e5, -1e6, 1e6), ('Win X1', 1e5, -1e6, 1e6),
                                    ('Win Y0', -1e5, -1e6, 1e6), ('Win Y1', 1e5, -1e6, 1e6)])
    px, py = _pixel(b, i)
    u = b.op('DIVIDE', b.op('SUBTRACT', px, i['X']), i['W'])
    v = b.op('SUBTRACT', 1, b.op('DIVIDE', b.op('SUBTRACT', py, i['Y']), i['H']))
    xyz = b.node('ShaderNodeCombineXYZ')
    t.links.new(u, xyz.inputs[0])
    t.links.new(v, xyz.inputs[1])
    tex = b.node('ShaderNodeTexImage', 'Marks coverage')
    tex.image = image
    tex.extension = 'CLIP'
    tex.interpolation = 'Linear'
    t.links.new(xyz.outputs[0], tex.inputs[0])
    sep = b.node('ShaderNodeSeparateColor')
    t.links.new(tex.outputs['Color'], sep.inputs[0])
    wx = core._overlap(b, px, i['Win X0'], i['Win X1'])
    wy = core._overlap(b, py, i['Win Y0'], i['Win Y1'])
    _tail_m(b, i, go, b.op('MULTIPLY', sep.outputs[0], b.op('MULTIPLY', wx, wy)))
    return t


def _bbox(x0, y0, x1, y1):
    return int(math.floor(x0)), int(math.floor(y0)), int(math.ceil(x1)), int(math.ceil(y1))


def _disc_cov(px, py, r, xs, ys, n=64):
    """Area coverage of the disc (px, py, r) in pixels xs (columns) x ys (rows) (integer pixel indices): integrates the
    chord length over n sub-columns per pixel, exact in y."""
    import numpy as np
    sx = xs[:, None] + (np.arange(n) + .5) / n
    h = np.sqrt(np.maximum(r * r - (sx - px) ** 2, 0.0))
    lo, hi = py - h, py + h
    y0 = ys[:, None, None]
    ln = np.clip(np.minimum(y0 + 1, hi[None]) - np.maximum(y0, lo[None]), 0, 1)
    return ln.mean(axis=2)


class _Field(tuple):
    """(coverage array (H, W) top row first, x0, y0) plus `.col`: None, or the per-mark colour image (H, W, 4) straight RGBA
    code values (the colour of the mark with the highest coverage in each pixel, the later one on ties)."""
    col = None


def _field(arr, x0, y0, col=None):
    f = _Field((arr, x0, y0))
    f.col = col
    return f


def _color_table(color, n):
    """`color` of the marks layers -> None (one colour for the layer) or an (n, 4) float32 array of straight RGBA code values.
    A single colour is a string or a tuple / list of 3-4 numbers; anything else must hold exactly one colour per mark."""
    import numpy as np
    if isinstance(color, str):
        return None
    if isinstance(color, np.ndarray):
        if color.ndim == 1:
            return None
        rows = list(color)
    else:
        seq = list(color)
        if all(isinstance(v, (int, float, np.number)) for v in seq):
            return None
        rows = seq
    if len(rows) != n:
        raise ValueError(f'color: {len(rows)} colours for {n} marks (one colour, or exactly one per mark)')
    return np.asarray([core.rgba(c) for c in rows], np.float32)


def _points_field(pts, radius, sigma, amp, colors=None):
    """Baked coverage of dots: (array (H, W) top row first, x0, y0), pixel aligned. `pts` rows are (x, y[, size]); size
    overrides `radius` / `sigma` per point. Overlaps combine with max."""
    import numpy as np
    if (radius is None) == (sigma is None):
        raise ValueError('give exactly one of radius / sigma')
    p = np.asarray(pts, np.float64)
    if p.ndim != 2 or p.shape[1] not in (2, 3) or len(p) == 0:
        raise ValueError('points = [(x, y)] or [(x, y, size)], at least one')
    size = p[:, 2] if p.shape[1] == 3 else np.full(len(p), float(radius if radius is not None else sigma))
    ext = (np.ceil(size) + 2) if radius is not None else (np.ceil(3 * size) + 1)
    x0, y0, x1, y1 = _bbox((p[:, 0] - ext).min(), (p[:, 1] - ext).min(), (p[:, 0] + ext).max(), (p[:, 1] + ext).max())
    a = np.zeros((y1 - y0, x1 - x0), np.float32)
    ct = _color_table(colors, len(p)) if colors is not None else None
    col = np.zeros((y1 - y0, x1 - x0, 4), np.float32) if ct is not None else None
    for k, ((px, py), s_, e) in enumerate(zip(p[:, :2], size, ext)):
        i0, i1, j0, j1 = int(np.floor(px - e)), int(np.ceil(px + e)), int(np.floor(py - e)), int(np.ceil(py + e))
        xs, ys = np.arange(i0, i1), np.arange(j0, j1)
        if radius is not None:
            c = _disc_cov(px, py, s_, xs, ys) * amp
        else:
            c = amp * np.exp(-((xs[None, :] + .5 - px) ** 2 + (ys[:, None] + .5 - py) ** 2) / (2 * s_ * s_))
        w = a[j0 - y0:j1 - y0, i0 - x0:i1 - x0]
        c = c.astype(np.float32)
        if col is not None:
            col[j0 - y0:j1 - y0, i0 - x0:i1 - x0][(c >= w) & (c > 0)] = ct[k]
        np.maximum(w, c, out=w)
    return _field(np.clip(a, 0, 1), x0, y0, col)


def _bars_field(rects, amp, colors=None):
    import numpy as np
    r = np.asarray(rects, np.float64)
    if r.ndim != 2 or r.shape[1] != 4 or len(r) == 0:
        raise ValueError('bars = [(x, y, w, h)], at least one')
    x0, y0, x1, y1 = _bbox(r[:, 0].min(), r[:, 1].min(), (r[:, 0] + r[:, 2]).max(), (r[:, 1] + r[:, 3]).max())
    a = np.zeros((y1 - y0, x1 - x0), np.float32)
    ct = _color_table(colors, len(r)) if colors is not None else None
    col = np.zeros((y1 - y0, x1 - x0, 4), np.float32) if ct is not None else None
    for k, (x, y, w, h) in enumerate(r):
        i0, i1, j0, j1 = int(np.floor(x)), int(np.ceil(x + w)), int(np.floor(y)), int(np.ceil(y + h))
        xs, ys = np.arange(i0, i1), np.arange(j0, j1)
        cx = np.clip(np.minimum(xs + 1, x + w) - np.maximum(xs, x), 0, 1)
        cy = np.clip(np.minimum(ys + 1, y + h) - np.maximum(ys, y), 0, 1)
        win = a[j0 - y0:j1 - y0, i0 - x0:i1 - x0]
        c = (np.outer(cy, cx) * amp).astype(np.float32)
        if col is not None:
            col[j0 - y0:j1 - y0, i0 - x0:i1 - x0][(c >= win) & (c > 0)] = ct[k]
        np.maximum(win, c, out=win)
    return _field(np.clip(a, 0, 1), x0, y0, col)


def _marks(tree, alpha, field, window, invert, opacity, offset, name, follow, rest):
    arr, x0, y0 = field
    tag = hashlib.md5(arr.tobytes() + bytes(str(arr.shape), 'ascii')).hexdigest()[:12]
    img = _bake_image(f'k2d_marks_{tag}', arr)
    h, w = arr.shape
    v = dict(X=x0, Y=y0, W=w, H=h, **_common(0.0, invert, opacity, offset, 0.0, follow, rest))
    if window is not None:
        v.update({'Win X0': window[0], 'Win X1': window[1]})
        if len(window) > 2:
            v.update({'Win Y0': window[2], 'Win Y1': window[3]})
    return _instance(tree, ensure_marks_group(img), alpha, v, name).outputs['Alpha']


def points(tree, alpha, points, radius=None, sigma=None, amp=1.0, window=None, invert=False, opacity=1.0,
           offset=(0, 0), name=None, follow=False, rest=(0, 0)):
    """Batch of dots as ONE mask. points = [(x, y)] (or [(x, y, size)] to size each dot) in frame px, pixel centres at
    +0.5. Give `radius` (hard disc, area coverage with a ~1 px anti-aliased edge, integrated analytically to 1/64 px) or
    `sigma` (Gaussian splat amp * exp(-d^2 / 2 sigma^2) sampled at pixel centres, like a soft dot). `amp` scales the dots;
    overlaps take the max. The coverage is BAKED once (numpy) into a float image covering just the dots' bounding box (pixel
    aligned, packed in the .blend: 16 bytes per px, so 100 x 100 px = 160 kB), because the dots' positions are arbitrary
    data; hence the dots are fixed, but the reveal is not: `window=(x0, x1[, y0, y1])` (frame px) shows only the part of
    the dots inside the window (1 px box-coverage edge; keyable through `Mask.key_window`, group inputs `Win X0 ..`),
    which gives a right-to-left sweep or a growing region without stacking masks. `offset`, `invert`, `opacity`, `follow`
    as the other masks. Identical dot sets share the image."""
    return _marks(tree, alpha, _points_field(points, radius, sigma, amp), window, invert, opacity, offset, name,
                  follow, rest)


def bars(tree, alpha, rects, amp=1.0, window=None, invert=False, opacity=1.0, offset=(0, 0), name=None, follow=False,
         rest=(0, 0)):
    """Batch of rectangles (tick rows, bar charts) as ONE mask. rects = [(x, y, w, h)] frame px, continuous (sub-pixel)
    edges, exact box coverage; overlaps take the max. Baked and windowed exactly like `points` (see there)."""
    return _marks(tree, alpha, _bars_field(rects, amp), window, invert, opacity, offset, name, follow, rest)


def _bake_color(name, rgba_top_first):
    """Generated float RGBA image (straight code values) from an (H, W, 4) array, top row first. Packed into the file."""
    import numpy as np
    a = np.ascontiguousarray(np.asarray(rgba_top_first, np.float32)[::-1])
    h, w = a.shape[:2]
    img = bpy.data.images.get(name)
    if img is not None and tuple(img.size) == (w, h):
        return img
    if img is not None:
        bpy.data.images.remove(img)
    img = bpy.data.images.new(name, w, h, alpha=True, float_buffer=True, is_data=True)
    img.colorspace_settings.name = 'Non-Color'
    img.alpha_mode = 'CHANNEL_PACKED'
    img.pixels.foreach_set(a.ravel())
    img.update()
    try:
        img.pack()
    except RuntimeError:
        pass
    return img


def _marks_layer(name, field, color, z, opacity, blend, collection, blur, soft, mask_kw, effects=None):
    arr, x0, y0 = field
    h, w = arr.shape
    if getattr(field, 'col', None) is None:
        layer = core.color_layer(name, (x0, y0, w, h), color, z=z, opacity=opacity, blend=blend, collection=collection,
                                 blur=blur, soft=soft, effects=effects)
    else:       # one colour per mark: the colour (and its alpha) comes from a baked image, sampled 1:1 without filtering
        tag = hashlib.md5(field.col.tobytes() + bytes(str(field.col.shape), 'ascii')).hexdigest()[:12]
        m = core.LayerMaterial(name)
        tex = m.node('ShaderNodeTexImage', 'Marks colours')
        tex.image = _bake_color(f'k2d_marks_col_{tag}', field.col)
        tex.extension, tex.interpolation = 'EXTEND', 'Closest'
        core.put(m.tree, tex.inputs[0], m.uv())
        m.color, m.alpha = tex.outputs['Color'], tex.outputs['Alpha']
        core._effects(m, effects)
        layer = core._finish_layer(core._plane(name, x0, y0, w, h, z), m, z, opacity, blend, collection, blur, soft, None,
                                   'color')
    kw = dict(mask_kw)
    follow = kw.pop('follow', True)
    tree = layer.material.mat.node_tree
    opa = tree.nodes['Opacity']
    inp = opa.inputs[0]
    src = inp.links[0].from_socket if inp.links else inp.default_value
    out = _marks(tree, src, field, kw.get('window'), kw.get('invert', False), kw.get('opacity', 1.0),
                 kw.get('offset', (0, 0)), kw.get('name'), follow, (x0 + w / 2, y0 + h / 2) if follow else (0, 0))
    tree.links.new(out, inp)
    layer.marks = Mask(out.node, 'marks')
    return layer


def points_layer(name, points, color, radius=None, sigma=None, amp=1.0, z=1, opacity=1.0, blend='normal',
                 collection=None, blur=None, soft=None, effects=None, **mask_kw):
    """Layer equivalent of `points`: a colour layer just covering the dots' bounding box with the dot mask attached
    (`follow=True` by default, so `key_position` / groups carry the dots). `mask_kw`: window, invert, opacity, offset, name,
    follow. Returns the `core.Layer`; its mask handle is `layer.marks` (for `key_window`).
    `color` is one colour (str / (r, g, b[, a]), unchanged) or a list with one colour per point (str or (r, g, b[, a]);
    the alpha multiplies the dot): the colours are baked next to the coverage (see `bars_layer`)."""
    return _marks_layer(name, _points_field(points, radius, sigma, amp, color), color, z, opacity, blend, collection, blur,
                        soft, mask_kw, effects)


def bars_layer(name, rects, color, amp=1.0, z=1, opacity=1.0, blend='normal', collection=None, blur=None, soft=None,
               effects=None, **mask_kw):
    """Layer equivalent of `bars`; see `points_layer`. `color`: one colour for the layer (unchanged, a plain colour layer), or a
    list with exactly one colour per rect (`'#rrggbb'` or `(r, g, b[, a])` code values; alpha multiplies that bar), e.g. the
    measured ink bars. Per-mark colours are baked into a second float image (RGBA, same pixel grid as the coverage, 16 bytes
    per px, packed) and sampled 1:1 with no filtering; where marks overlap, a pixel takes the colour of the mark with the
    higher coverage (the later one on a tie: whole-pixel bars paint in list order). The coverage / `amp` / `window` /
    `opacity` / `blur` / `blend` / `effects` / `show` / keys are the same as for one colour."""
    return _marks_layer(name, _bars_field(rects, amp, color), color, z, opacity, blend, collection, blur, soft, mask_kw, effects)


# ---------------------------------------------------------------- layers

class Mask:
    """Handle for a mask node on a layer: `.node`, `.kind`, `.socket(name)`, keyframe helpers."""

    def __init__(self, node, kind):
        self.node, self.kind = node, kind

    @property
    def mode(self):
        """Compositing mode this mask was added with (custom prop `k2d_mask_mode`; 'intersect' if absent)."""
        return self.node.get('k2d_mask_mode', 'intersect')

    def socket(self, name):
        return self.node.inputs[name]

    def key(self, name, value, frame, interpolation=None, curve=None):
        """Keyframe a group input (e.g. 'Feather', 'Opacity', 'X', 'Win X0'). Hard cut by default (like `core.key`);
        `curve` = CSS easing (`anim.parse_curve`) of the segment starting at this key, or `interpolation` ('LINEAR' for a
        ramp, ...); passing both raises."""
        if name == 'Expansion' and self.node.node_tree.name.startswith('blender2dkits.mask_polygon.'):
            _sdf_full_precision(self.node)
        core.key(self.socket(name), 'default_value', float(value), frame, interpolation, curve)

    def key_offset(self, dx, dy, frame, interpolation=None, curve=None):
        self.key('Offset X', dx, frame, interpolation, curve)
        self.key('Offset Y', dy, frame, interpolation, curve)

    def key_feather(self, feather, frame, interpolation=None, curve=None):
        self.key('Feather', feather, frame, interpolation, curve)

    def key_expansion(self, expansion, frame, interpolation=None, curve=None):
        """Keyframe the AE Mask Expansion (px, > 0 grows, < 0 shrinks) of a rect / ellipse / polygon mask."""
        if 'Expansion' not in self.node.inputs:
            raise ValueError(f'mask group {self.node.node_tree.name!r} has no Expansion input (a {self.kind} mask, or a '
                             f'group saved by an older blender2dkits: delete it and rebuild the mask)')
        self.key('Expansion', expansion, frame, interpolation, curve)

    def key_opacity(self, opacity, frame, interpolation=None, curve=None):
        self.key('Opacity', opacity, frame, interpolation, curve)

    def key_window(self, frame=None, x0=None, x1=None, y0=None, y1=None, interpolation=None, curve=None):
        """Keyframe the reveal window of a `points` / `bars` mask (px; only the given edges are keyed). Two equal call forms:
        `m.key_window(10, x0=5, x1=90)` (legacy, frame first) and `m.key_window(x0=5, x1=90, frame=10)` (convention: values by
        keyword, `frame=` by keyword)."""
        core._need_frame('key_window', frame)
        core._resolve_interp('key_window', interpolation, curve)
        for nm, v in (('Win X0', x0), ('Win X1', x1), ('Win Y0', y0), ('Win Y1', y1)):
            if v is not None:
                self.key(nm, v, frame, interpolation, curve)


_FUNCS = {'rect': rect, 'ellipse': ellipse, 'gradient': gradient, 'polygon': polygon, 'image': image,
          'tile_image': tile_image, 'points': points, 'bars': bars}

MODES = ('intersect', 'add', 'subtract', 'exclude')
_MODE_ALIAS = {'difference': 'exclude'}
_COMB = 'k2d_mask_combine'       # custom prop on the node that multiplies the layer alpha by the combined mask


def _is_mask_node(n):
    return n.bl_idname == 'ShaderNodeGroup' and n.node_tree is not None and n.node_tree.name.startswith('blender2dkits.mask_')


def _old_group(n, what):
    return ValueError(f'mask group {n.node_tree.name!r} in this file has no "{what}" output (older blender2dkits): delete the '
                      f'blender2dkits.mask_* groups and rebuild to combine masks with a mode')


def _walk(tree, inp):
    """Read the mask stack feeding `inp`: returns (base, m, covers). base = source of the unmasked alpha (socket or float),
    m = combined-mask socket of the last combine node (None if there is none), covers = Cover sockets of the plain
    (intersect) masks added after it."""
    covers, comb = [], None
    cur = inp.links[0].from_socket if inp.links else inp.default_value
    while not isinstance(cur, float):
        n = cur.node
        if n.get(_COMB):
            comb = n
            break
        if not _is_mask_node(n):
            break
        if 'Cover' not in n.outputs:
            raise _old_group(n, 'Cover')
        covers.append(n.outputs['Cover'])
        a = n.inputs['Alpha']
        cur = a.links[0].from_socket if a.links else a.default_value
    if comb is None:
        return cur, None, covers
    a, m = comb.inputs[0], comb.inputs[1]
    base = a.links[0].from_socket if a.links else a.default_value
    return base, m.links[0].from_socket, covers


def _combine(tree, inp, node, mode):
    """Fold the new (non-intersect) mask node into the layer's combined mask and rewire `inp` (the Opacity input) to
    base_alpha * combined."""
    base, m, covers = _walk(tree, inp)
    b = core.Graph(tree)
    for c in covers:                              # earlier plain masks multiply into m
        m = c if m is None else b.op('MULTIPLY', m, c)
    k = node.outputs['Amount']
    if mode == 'add':
        new = k if m is None else b.op('ADD', k, b.op('MULTIPLY', m, b.op('SUBTRACT', 1, k)))
    elif mode == 'subtract':
        new = b.op('SUBTRACT', 1, k) if m is None else b.op('MULTIPLY', m, b.op('SUBTRACT', 1, k))
    else:                                         # exclude
        new = k if m is None else b.op('ADD', b.op('MULTIPLY', m, b.op('SUBTRACT', 1, k)),
                                       b.op('MULTIPLY', k, b.op('SUBTRACT', 1, m)))
    old = inp.links[0].from_node if inp.links else None
    comb = tree.nodes.new('ShaderNodeMath')
    comb.operation = 'MULTIPLY'
    comb.label = 'mask combine'
    comb[_COMB] = True
    core.put(tree, comb.inputs[0], base)
    tree.links.new(new, comb.inputs[1])
    tree.links.new(comb.outputs[0], inp)
    if old is not None and old.get(_COMB):
        tree.nodes.remove(old)
    comb.location = (node.location.x + 240, node.location.y)


def add_mask(layer, kind, follow=False, mode='intersect', **params):
    """Mask a layer's alpha: inserts the `kind` mask (rect|ellipse|gradient|polygon|image|tile_image|points|bars,
    params as the helper of that name, without tree/alpha) between the material alpha and the layer's "Opacity" node.
    Returns a `Mask`. layer: core Layer or an object with a material that has an "Opacity" node.

    mode (CSS `mask-composite` semantics; m = masks so far, k = this mask, 0..1 after its own invert / feather):
    'intersect' (default) m*k, i.e. masks multiply (as always); 'add' k + m(1-k); 'subtract' m(1-k);
    'exclude' (alias 'difference') m(1-k) + k(1-m). The masks are combined first, the result multiplies the alpha once.
    First mask on a layer: add / intersect / exclude give k itself; subtract subtracts from the full layer (1-k).
    `opacity` is the strength of the operation in every mode (0 = this mask has no effect). The mode is fixed (not
    keyframable) and stored as custom property `k2d_mask_mode` on the node (`Mask.mode`).

    follow=False (default): the mask is fixed in the frame (coordinates = frame px) and does not move with the layer.
    follow=True: the mask is attached to the layer. Its coordinates are the frame px of the layer's REST pose (its
    `matrix_basis` position when this is called, i.e. before animation: group / pivot chains are the identity at rest),
    and it moves, rotates and scales with every transform of the layer, its `anim.rig` pivot and its groups, because
    the shader evaluates it in the object's local space. `Offset` / `Feather` / shape inputs stay in rest-frame px
    (so under a scale s a feather of F px is F * s px on screen, and the 1 px anti-aliased edge becomes s px wide)."""
    if kind not in _FUNCS:
        raise ValueError(f'kind must be one of {KINDS}')
    mode = _MODE_ALIAS.get(mode, mode)
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES} (or 'difference')")
    o = layer.obj if isinstance(layer, core.Layer) else layer
    tree = (layer.material.mat if isinstance(layer, core.Layer) else o.active_material).node_tree
    opa = tree.nodes['Opacity']
    inp = opa.inputs[0]
    src = inp.links[0].from_socket if inp.links else inp.default_value
    if follow:
        t = o.matrix_basis.translation
        params['follow'], params['rest'] = True, (t.x / S, -t.y / S)
    out = _FUNCS[kind](tree, src, **params)
    node = out.node
    node['k2d_mask_mode'] = mode
    node.location = (opa.location.x - 220, opa.location.y - 220)
    if mode == 'intersect':
        tree.links.new(out, inp)
    else:
        if 'Amount' not in node.outputs:
            raise _old_group(node, 'Amount')
        for l in list(node.inputs['Alpha'].links):     # the Alpha path is not used by a combined mask
            tree.links.remove(l)
        _combine(tree, inp, node, mode)
    return Mask(node, kind)


def _resolve_image_mask_node(target):
    if isinstance(target, Mask):
        return target.node
    if isinstance(target, bpy.types.ShaderNodeGroup) and _is_mask_node(target):
        return target
    o = target.obj if isinstance(target, core.Layer) else target
    mat = target.material.mat if isinstance(target, core.Layer) else getattr(o, 'active_material', None)
    if mat is None or mat.node_tree is None:
        raise ValueError('swap_image target has no material node tree')
    nodes = [n for n in mat.node_tree.nodes if _is_mask_node(n) and (
        n.node_tree.name.startswith('blender2dkits.mask_tile.') or
        n.node_tree.name.startswith('blender2dkits.mask_image.'))]
    if not nodes:
        raise ValueError('no image or tile_image mask found on target layer')
    if len(nodes) > 1:
        raise ValueError('target has multiple image/tile_image masks; pass the specific Mask handle')
    return nodes[0]


def swap_image(target, path=None, array=None, channel=None, feather=0.0, tile_size=None):
    """Swap the source image/array of an existing `image` or `tile_image` mask without breaking links or keys.
    `target`: `Mask` handle, `core.Layer`, Blender object (with one image/tile mask), or `ShaderNodeGroup`."""
    node = _resolve_image_mask_node(target)
    tname = node.node_tree.name
    if tname.startswith('blender2dkits.mask_tile.'):
        is_tile = True
    elif tname.startswith('blender2dkits.mask_image.'):
        is_tile = False
    else:
        raise ValueError(f'swap_image only supports image or tile_image masks (got {tname!r})')
    old_ch = tname.rsplit('.', 1)[-1]
    old_img = next((t.image for t in node.node_tree.nodes if t.bl_idname == 'ShaderNodeTexImage' and t.image), None)
    ch = channel or old_ch
    img, eff_ch, w, h, _ = _prepare_mask_image(path, array, ch, feather, wrap=is_tile)
    new_grp = ensure_tile_group(img, eff_ch) if is_tile else ensure_image_group(img, eff_ch)

    tree = node.id_data
    ad = tree.animation_data
    keyed_paths = {fc.data_path for fc in core._fcurves(ad.action)} if (ad and ad.action) else set()
    in_links = [(s.name, [(l.from_node, l.from_socket.name) for l in s.links]) for s in node.inputs if s.is_linked]
    out_links = [(s.name, [(l.to_node, l.to_socket.name) for l in s.links]) for s in node.outputs if s.is_linked]
    vals = {s.name: float(s.default_value) for i_s, s in enumerate(node.inputs)
            if s.name != 'Alpha' and f'nodes["{node.name}"].inputs[{i_s}].default_value' not in keyed_paths}
    if is_tile:
        if tile_size is not None:
            vals['Tile W'], vals['Tile H'] = float(tile_size[0]), float(tile_size[1])
        elif old_img is not None:
            if 'Tile W' in vals and abs(vals['Tile W'] - old_img.size[0]) < 1e-3:
                vals['Tile W'] = float(w)
            if 'Tile H' in vals and abs(vals['Tile H'] - old_img.size[1]) < 1e-3:
                vals['Tile H'] = float(h)

    node.node_tree = new_grp
    for k, v in vals.items():
        if k in node.inputs:
            node.inputs[k].default_value = v
    for sname, srcs in in_links:
        dst = node.inputs.get(sname)
        if dst is not None and not dst.is_linked:
            for fn, fs in srcs:
                tree.links.new(fn.outputs[fs], dst)
    for sname, dsts in out_links:
        src = node.outputs.get(sname)
        if src is not None:
            existing = {(l.to_node, l.to_socket) for l in src.links}
            for tn, ts in dsts:
                if (tn, tn.inputs[ts]) not in existing:
                    tree.links.new(src, tn.inputs[ts])
    return target if isinstance(target, Mask) else Mask(node, 'tile_image' if is_tile else 'image')
