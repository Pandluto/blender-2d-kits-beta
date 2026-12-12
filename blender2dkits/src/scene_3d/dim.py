# SPDX-License-Identifier: GPL-3.0-or-later
"""2D <-> 3D: one outline, two forms. A flat 2D shape and a solid Blender object whose perspective projection lies on it.

    from blender2dkits import dim
    star = dim.star(960, 540, 190)                                   # one outline: SVG path `d` + polygon contours
    flat = dim.layer2d('Star 2D', star, fill='#ffffff', z=20)       # ordinary shape.path_layer
    solid = dim.solid_layer('Star 3D', star, frames=(66, 150), rotation=[(66, (0, 0, 0)), (150, (0, 360, 0))], z=21)
    dim.cut(flat, solid, 66, flash=dict(frames=9))                  # 2D off, 3D on, white flash

The geometry (`solid_mesh`, `project`, `overlap_error`) is plain numpy and runs without Blender; `dim_solid` (the registered
`layer3d` builder) and the layer helpers need bpy. Docs: docs/reference/scene_3d/dim.md.
"""
from __future__ import annotations

import math

import numpy as np

__all__ = ['Outline', 'star', 'polygon', 'from_path', 'from_text', 'camera_distance', 'solid_mesh', 'project',
           'overlap_error', 'layer2d', 'solid_layer', 'dim_solid', 'default_spots', 'default_lights', 'cut', 'flash', 'PALETTE']

# Default look for a bright blue sky ground: pale cyan glass, white flat state, cool rim, warm key.
PALETTE = dict(
    flat='#ffffff',            # colour of the flat 2D state (the 2D layer's fill)
    tint='#bcdcff',            # glass base colour (tints what passes through)
    sky_top='#1a4ca8',         # environment above the star (seen in reflections)
    sky_mid='#74b2ee',         # environment straight behind it (seen through refraction)
    sky_bottom='#b4d6f6',      # environment below
    key='#fff4e0',             # main softbox
    rim='#9fe2ff',             # rim softbox
    accent='#ffffff',          # small hard highlights
)


# ------------------------------------------------------------------ colours
def _rgb(c):
    """CSS colour string or (r, g, b) 0..255 code values -> (r, g, b) sRGB 0..1."""
    if isinstance(c, str):
        from .core import _css_color
        return _css_color(c)[:3]
    return tuple(float(v) / 255.0 for v in c[:3])


def _linear(c):
    out = []
    for v in _rgb(c):
        out.append(v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4)
    return tuple(out)


# ------------------------------------------------------------------ outlines
class Outline:
    """One shape in two forms: SVG path data `d` (what the 2D layer draws) and the same boundary as polygon `contours`
    (what the 3D mesh is built from), both in frame pixels, y down. `center` is the point the 3D object spins about
    and the apex of a 'pyramid'. A star is built from its path; contours are that path flattened to 0.1 px."""

    def __init__(self, d, contours=None, center=None, rule='nonzero', tol=0.1):
        self.d = d
        self.rule = rule
        if contours is None:
            from . import shape
            contours = []
            for sp in shape._flatten(shape.parse_path(d), tol):
                pts = np.asarray(sp['P'], float)
                if len(pts) > 2 and np.allclose(pts[0], pts[-1]):
                    pts = pts[:-1]
                if len(pts) >= 3:
                    contours.append(pts)
        self.contours = [np.asarray(c, float) for c in contours]
        if not self.contours:
            raise ValueError('outline has no closed contour')
        outer = max(self.contours, key=lambda c: abs(_area(c)))
        allp = np.vstack(self.contours)
        self.bounds = (*allp.min(axis=0), *allp.max(axis=0))
        self.center = tuple(center) if center is not None else _centroid(outer)

    def to_dict(self):
        return dict(d=self.d, contours=[c.round(4).tolist() for c in self.contours], center=list(self.center),
                    rule=self.rule)

    @classmethod
    def from_dict(cls, data):
        return cls(data['d'], data['contours'], data['center'], data.get('rule', 'nonzero'))


def _area(p):
    x, y = p[:, 0], p[:, 1]
    return 0.5 * float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))


def _centroid(p):
    x, y = p[:, 0], p[:, 1]
    x1, y1 = np.roll(x, -1), np.roll(y, -1)
    cr = x * y1 - x1 * y
    a = cr.sum() / 2
    if abs(a) < 1e-9:
        return (float(x.mean()), float(y.mean()))
    return (float(((x + x1) * cr).sum() / (6 * a)), float(((y + y1) * cr).sum() / (6 * a)))


def _num(v):
    return f'{v:.4f}'.rstrip('0').rstrip('.')


def star(cx, cy, r, *, points=4, inner=None, curved=True, rotation=-90.0):
    """Star centred at (cx, cy), tips on radius `r`, first tip at `rotation` degrees (-90 = straight up, y down).

    curved=True: concave edges, each a quadratic curve through a control point at radius `inner * r` (default 0.2) midway
    between two tips, the four-point sparkle. curved=False: straight edges to inner vertices at radius `inner * r`
    (default 0.4), a faceted star."""
    if points < 3:
        raise ValueError('points must be at least 3')
    n = points
    inner = (0.2 if curved else 0.4) if inner is None else float(inner)
    tips = [(cx + r * math.cos(math.radians(rotation + 360.0 * i / n)),
             cy + r * math.sin(math.radians(rotation + 360.0 * i / n))) for i in range(n)]
    mids = [(cx + inner * r * math.cos(math.radians(rotation + 360.0 * (i + .5) / n)),
             cy + inner * r * math.sin(math.radians(rotation + 360.0 * (i + .5) / n))) for i in range(n)]
    f = lambda p: f'{_num(p[0])} {_num(p[1])}'      # noqa: E731
    if curved:
        d = f'M {f(tips[0])} ' + ' '.join(f'Q {f(mids[i])} {f(tips[(i + 1) % n])}' for i in range(n)) + ' Z'
    else:
        d = f'M {f(tips[0])} ' + ' '.join(f'L {f(mids[i])} L {f(tips[(i + 1) % n])}' for i in range(n)) + ' Z'
    return Outline(d, center=(cx, cy))


def polygon(cx, cy, r, sides=6, *, rotation=-90.0):
    """Regular polygon, corners on radius `r`."""
    pts = [(cx + r * math.cos(math.radians(rotation + 360.0 * i / sides)),
            cy + r * math.sin(math.radians(rotation + 360.0 * i / sides))) for i in range(sides)]
    return Outline('M ' + ' L '.join(f'{_num(x)} {_num(y)}' for x, y in pts) + ' Z', center=(cx, cy))


def from_path(d, *, center=None, rule='nonzero', tol=0.1):
    """Outline from SVG path data in frame pixels (any of M L H V C S Q T A Z; every closed subpath is a contour, holes
    included: use rule='evenodd' for a shape with holes)."""
    return Outline(d, center=center, rule=rule, tol=tol)


def from_text(body, size, x, y, *, font=None, align='center', resolution=12):
    """Outline of a line of text through Blender's own font engine (needs bpy). `size` = em height in px; (x, y) = the
    centre of the text box (align='center') or the left edge (align='left'), y down. `font` = path to a font file
    (default: Blender's built-in font, Latin only). Holes (the inside of an 'O') are kept: the outline uses rule
    'evenodd'. The `d` it carries is straight-edged (flattened curves), 0.1 px accurate at `resolution` 12 and up."""
    import bpy
    from .core import S
    cu = bpy.data.curves.new('dim_text', 'FONT')
    cu.body, cu.size = body, size * S
    cu.resolution_u = resolution
    cu.align_x = {'center': 'CENTER', 'left': 'LEFT', 'right': 'RIGHT'}[align]
    cu.align_y = 'CENTER'
    if font:
        cu.font = bpy.data.fonts.load(str(font))
    obj = bpy.data.objects.new('dim_text', cu)
    bpy.context.scene.collection.objects.link(obj)
    try:
        deps = bpy.context.evaluated_depsgraph_get()
        ev = obj.evaluated_get(deps)
        tmp = ev.to_curve(deps, apply_modifiers=True)
        contours = []
        for sp in tmp.splines:
            pts = []
            if sp.type == 'BEZIER':
                bp = sp.bezier_points
                for i in range(len(bp)):
                    a, b = bp[i], bp[(i + 1) % len(bp)]
                    p0, p1, p2, p3 = a.co, a.handle_right, b.handle_left, b.co
                    for k in range(resolution):
                        t = k / resolution
                        u = 1 - t
                        v = u * u * u * p0 + 3 * u * u * t * p1 + 3 * u * t * t * p2 + t * t * t * p3
                        pts.append((v.x / S, -v.y / S))
            else:
                pts = [(p.co.x / S, -p.co.y / S) for p in sp.points]
            if len(pts) >= 3:
                contours.append(np.asarray(pts, float))
        ev.to_curve_clear()
    finally:
        bpy.data.objects.remove(obj)
        bpy.data.curves.remove(cu)
    if not contours:
        raise ValueError('text produced no outline (missing glyphs in this font?)')
    allp = np.vstack(contours)
    lo, hi = allp.min(axis=0), allp.max(axis=0)
    if align == 'center':
        shift = np.array([x - (lo[0] + hi[0]) / 2, y - (lo[1] + hi[1]) / 2])
    else:
        shift = np.array([x - lo[0], y - (lo[1] + hi[1]) / 2])
    contours = [c + shift for c in contours]
    d = ' '.join('M ' + ' L '.join(f'{_num(px)} {_num(py)}' for px, py in c) + ' Z' for c in contours)
    return Outline(d, contours, rule='evenodd')


# ------------------------------------------------------------------ geometry (numpy, no bpy)
def camera_distance(width, lens=50.0, sensor=36.0):
    """Distance in px from the default `layer3d` camera to the z=0 plane. At this distance z=0 is shown 1:1."""
    return float(width) * lens / sensor


def project(points, distance):
    """Pinhole projection of points (x, y, z), x/y measured from the optical axis in px (any y direction), z toward the
    camera, onto the z=0 plane: (x, y) * distance / (distance - z). Returns (n, 2)."""
    p = np.asarray(points, float)
    return p[:, :2] * (distance / (distance - p[:, 2]))[:, None]


def _resample(c, step):
    """Closed polyline c -> points no further than `step` apart (corners kept)."""
    out = []
    for a, b in zip(c, np.roll(c, -1, axis=0)):
        n = max(1, int(math.ceil(np.hypot(*(b - a)) / step)))
        out.extend(a + (b - a) * (k / n) for k in range(n))
    return np.asarray(out)


def _dist_to_contours(pts, contours):
    best = np.full(len(pts), np.inf)
    for c in contours:
        a, b = c, np.roll(c, -1, axis=0)
        ab = b - a
        L2 = np.maximum((ab ** 2).sum(axis=1), 1e-12)
        for i in range(0, len(pts), 512):
            q = pts[i:i + 512, None, :] - a[None]
            t = np.clip((q * ab[None]).sum(axis=2) / L2[None], 0, 1)
            d = np.hypot(*(q - t[..., None] * ab[None]).transpose(2, 0, 1))
            best[i:i + 512] = np.minimum(best[i:i + 512], d.min(axis=1))
    return best


def _inside(pts, contours, rule='evenodd'):
    """Even-odd point-in-polygon for all contours."""
    x, y = pts[:, 0], pts[:, 1]
    hit = np.zeros(len(pts), bool)
    for c in contours:
        x0, y0 = c[:, 0], c[:, 1]
        x1, y1 = np.roll(x0, -1), np.roll(y0, -1)
        for a, b, p, q in zip(x0, y0, x1, y1):
            if a == p and b == q:
                continue
            cross = ((b > y) != (q > y)) & (x < (p - a) * (y - b) / (q - b + 1e-30) + a)
            hit ^= cross
    return hit


def _simplify(c, eps):
    """Douglas-Peucker on a closed polygon: fewest vertices keeping every dropped one within `eps` px of the chord."""
    n = len(c)
    if n <= 8 or eps <= 0:
        return c
    b = int(np.argmax(np.hypot(*(c - c[0]).T)))
    keep = {0, b}

    def dp(idx):                         # idx: list of loop indices of an open chain, first and last are kept
        if len(idx) < 3:
            return
        p, q = c[idx[0]], c[idx[-1]]
        pq = q - p
        L = max(float(np.hypot(*pq)), 1e-12)
        mid = c[idx[1:-1]]
        d = np.abs(pq[0] * (mid[:, 1] - p[1]) - pq[1] * (mid[:, 0] - p[0])) / L
        k = int(np.argmax(d))
        if d[k] > eps:
            keep.add(idx[k + 1])
            dp(idx[:k + 2])
            dp(idx[k + 1:])
    dp(list(range(0, b + 1)))
    dp(list(range(b, n)) + [0])
    return c[sorted(keep)]


def solid_mesh(outline, *, origin, distance, thickness=24.0, bulge=70.0, back_bulge=None, mode='pyramid',
               step=None, profile=1.0, table=0.0, tol=0.4):
    """Mesh of the solid form, numpy only. Frame px, x right, y UP, z toward the camera, measured from `origin`
    (the optical axis: the rect centre in frame px).

    The solid vertices are pre-warped by (distance - z) / distance about the optical axis, so every vertex projects (at
    rest) exactly onto the 2D position it was designed at: the rim (the 2D outline) is on the 2D outline, the side wall is
    edge-on (zero area), the apex falls on the centre. `flat` holds the same vertices squashed onto z=0 (unwarped); a
    blend between the two (a shape key) is the continuous 2D -> 3D transition.

    mode: 'pyramid' = facets from the rim up to a flat top ("table", `table` x the outline size about outline.center;
    table=0 = one sharp apex), for star-shaped outlines, ridges run to the tips; the rim polygon keeps every vertex within
    `tol` px of the outline (Douglas-Peucker), so the solid stays inside the outline's width by at most `tol`,
    'pillow' = interior points + Delaunay triangulation, height by distance from the rim (any outline, holes included;
    needs mathutils), 'flat' = pillow with no bulge. thickness = straight side wall (px, centred on z=0), bulge / back_bulge
    = extra height of the front / back surface over the wall (back_bulge defaults to bulge), profile = exponent of the
    pillow height curve (1 round, <1 plumper). Returns dict(flat, solid, faces, rim_front, rim_back, apex_front, apex_back)."""
    if mode not in ('pyramid', 'pillow', 'flat'):
        raise ValueError("mode must be 'pyramid', 'pillow' or 'flat'")
    back_bulge = bulge if back_bulge is None else back_bulge
    ox, oy = origin
    contours = [np.column_stack([c[:, 0] - ox, oy - c[:, 1]]) for c in outline.contours]      # y up, optical axis
    ctr = np.array([outline.center[0] - ox, oy - outline.center[1]])
    half = thickness / 2.0
    if mode == 'flat':
        bulge = back_bulge = 0.0
    if mode == 'pyramid':
        if len(contours) > 1:
            raise ValueError("'pyramid' needs one contour; use mode='pillow' for shapes with holes")
        c0 = _simplify(contours[0], tol)
        if _area(c0) < 0:
            c0 = c0[::-1]
        n = len(c0)
        if table > 0:
            xy = np.vstack([c0, ctr + (c0 - ctr) * table])
            hgt = np.concatenate([np.zeros(n), np.ones(n)])
            polys = [(i, (i + 1) % n, n + (i + 1) % n, n + i) for i in range(n)] + [tuple(range(n, 2 * n))]
        else:
            xy = np.vstack([c0, ctr[None]])
            hgt = np.concatenate([np.zeros(n), [1.0]])
            polys = [(i, (i + 1) % n, n) for i in range(n)]
        rim = np.arange(n)
        ring_order = [rim]
        tris = polys
    else:
        xy, hgt, tris, ring_order = _pillow_surface(contours, step, profile)
    N = len(xy)
    zf = half + bulge * hgt
    zb = -(half + back_bulge * hgt)
    front = np.column_stack([xy, zf])
    back = np.column_stack([xy, zb])
    faces = [tuple(int(i) for i in t) for t in tris]
    faces += [tuple(int(i) + N for i in t[::-1]) for t in tris]      # back, reversed winding
    for ring in ring_order:
        m = len(ring)
        for k in range(m):
            a, b = ring[k], ring[(k + 1) % m]
            faces.append((a, a + N, b + N, b))                         # outward side wall
    flat = np.vstack([np.column_stack([xy, np.zeros(N)]), np.column_stack([xy, np.zeros(N)])])
    verts = np.vstack([front, back])
    k = (distance - verts[:, 2]) / distance
    solid = verts.copy()
    solid[:, :2] *= k[:, None]
    rim_f = np.concatenate([np.asarray(r) for r in ring_order])
    return dict(flat=flat, solid=solid, design=verts, faces=faces, rim_front=rim_f, rim_back=rim_f + N, rings=[np.asarray(r) for r in ring_order], n_surface=N)


def _pillow_surface(contours, step, profile):
    """Interior triangulation (constrained Delaunay) of the contours with a height field by rim distance."""
    import mathutils
    allp = np.vstack(contours)
    lo, hi = allp.min(axis=0), allp.max(axis=0)
    step = step or max(hi - lo) / 20.0
    contours = [c if _area(c) > 0 else c[::-1] for c in contours]
    # outer contour first, holes after, all as given; orientation does not matter for the CDT
    rim_pts, edges, rings = [], [], []
    for c in contours:
        r = _resample(c, step)
        base = len(rim_pts)
        rim_pts.extend(r.tolist())
        m = len(r)
        edges.extend((base + i, base + (i + 1) % m) for i in range(m))
        rings.append(list(range(base, base + m)))
    gx, gy = np.meshgrid(np.arange(lo[0] + step / 2, hi[0], step), np.arange(lo[1] + step / 2, hi[1], step))
    grid = np.column_stack([gx.ravel(), gy.ravel()])
    grid = grid[_inside(grid, contours)]
    grid = grid[_dist_to_contours(grid, contours) > step * 0.55]
    pts = np.vstack([np.asarray(rim_pts), grid]) if len(grid) else np.asarray(rim_pts)
    v, e, f, ov, oe, of = mathutils.geometry.delaunay_2d_cdt([mathutils.Vector(p) for p in pts.tolist()],
                                                              edges, [], 2, 1e-6)
    xy = np.asarray([(p.x, p.y) for p in v])
    tris = [tuple(t) for t in f if len(t) == 3]
    # map the rim rings to output indices
    index = {}
    for out_i, orig in enumerate(ov):
        for o in orig:
            index[o] = out_i
    ring_order = [[index[i] for i in r] for r in rings]
    d = _dist_to_contours(xy, contours)
    dmax = max(d.max(), 1e-9)
    u = np.clip(d / dmax, 0, 1)
    hgt = (1 - (1 - u) ** 2) ** (0.5 * profile)
    # orientation: all front triangles face +z
    fixed = []
    for t in tris:
        a, b, c = xy[t[0]], xy[t[1]], xy[t[2]]
        cr = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
        fixed.append(t if cr > 0 else (t[0], t[2], t[1]))
    # rings must run counter-clockwise for the outer contour and clockwise for holes (outward wall normals)
    rings2 = []
    for r, c in zip(ring_order, contours):
        pr = xy[r]
        rings2.append(r if _area(pr) > 0 else r[::-1])
    if len(rings2) > 1:
        rings2 = [rings2[0]] + [r[::-1] for r in rings2[1:]]
    return xy, hgt, fixed, rings2


def overlap_error(outline, mesh, *, origin, distance):
    """Where does the solid land on the 2D outline at rest? Pure geometry (no render).

    rim_max     largest distance (px) between a projected rim vertex (front and back) and its 2D contour vertex
    outside_max how far (px) the projected rim (sampled along every edge) pokes out of the 2D shape (0 = on or inside)
    Returns a dict."""
    ox, oy = origin
    proj = project(mesh['solid'], distance)
    target = np.column_stack([mesh['design'][:, 0], mesh['design'][:, 1]])
    rim = np.concatenate([mesh['rim_front'], mesh['rim_back']])
    rim_max = float(np.hypot(*(proj[rim] - target[rim]).T).max())
    samples = np.vstack([proj[ring] + (proj[np.roll(ring, -1)] - proj[ring]) * t
                         for ring in mesh['rings'] for t in (0, .25, .5, .75)])   # points along every rim edge, not only corners
    pts = np.column_stack([samples[:, 0] + ox, oy - samples[:, 1]])        # back to frame px, y down
    inside = _inside(pts, outline.contours, outline.rule)
    on_edge = _dist_to_contours(pts, outline.contours) < 1e-3
    out = pts[~inside & ~on_edge]
    outside = float(_dist_to_contours(out, outline.contours).max()) if len(out) else 0.0
    return dict(rim_max=rim_max, outside_max=outside, vertices=len(proj))


# ------------------------------------------------------------------ Blender side
def _keys(spec):
    """[[frame, value], ...] (or {frame: value}) -> sorted [(int frame, value)]."""
    if spec is None:
        return None
    items = spec.items() if isinstance(spec, dict) else spec
    return sorted(((int(f), v) for f, v in items), key=lambda kv: kv[0])


def _animate(obj, prop, keys, curve, convert=lambda v: v):
    """Constant when one key, `anim.ease` between keys otherwise."""
    from . import anim
    keys = _keys(keys)
    if len(keys) == 1:
        setattr(obj, prop, convert(keys[0][1]))
        return
    anim.ease(obj, prop, [(f, convert(v)) for f, v in keys], curve)


def _animate_socket(socket, keys, curve, convert=lambda v: v):
    from . import anim
    keys = _keys(keys)
    if len(keys) == 1:
        socket.default_value = convert(keys[0][1])
        return
    anim.ease(socket, 'default_value', [(f, convert(v)) for f, v in keys], curve)


def _use_gpu(scene):
    from . import devices
    return devices.setup(scene)['cycles']


def _sky_world(ctx, pal, spots, yaw, yaw_curve, strength):
    """Procedural environment: a vertical sky gradient plus soft round light patches (softboxes) painted into it. Glass
    shows nothing without things to reflect and refract; these are the things. `yaw` keys rotate it about the vertical
    axis, sweeping the glints across the facets."""
    import bpy
    world = bpy.data.worlds.new('dim_sky')
    ctx.scene.world = world
    t = world.node_tree
    t.nodes.clear()
    N = t.nodes
    coord = N.new('ShaderNodeTexCoord')
    mapping = N.new('ShaderNodeMapping')
    mapping.vector_type = 'POINT'
    t.links.new(coord.outputs['Generated'], mapping.inputs['Vector'])
    if yaw:
        _animate_socket(mapping.inputs['Rotation'], yaw, yaw_curve, lambda v: (0.0, math.radians(v), 0.0))
    sep = N.new('ShaderNodeSeparateXYZ')
    t.links.new(mapping.outputs['Vector'], sep.inputs['Vector'])
    rng = N.new('ShaderNodeMapRange')
    rng.inputs['From Min'].default_value, rng.inputs['From Max'].default_value = -.9, .9
    t.links.new(sep.outputs['Y'], rng.inputs['Value'])
    ramp = N.new('ShaderNodeValToRGB')
    ramp.color_ramp.elements[0].position, ramp.color_ramp.elements[1].position = 0.0, 1.0
    ramp.color_ramp.elements[0].color = (*_linear(pal['sky_bottom']), 1)
    ramp.color_ramp.elements[1].color = (*_linear(pal['sky_top']), 1)
    mid = ramp.color_ramp.elements.new(.5)
    mid.color = (*_linear(pal['sky_mid']), 1)
    t.links.new(rng.outputs['Result'], ramp.inputs['Fac'])
    last = ramp.outputs['Color']
    for sp in spots:
        dx, dy, dz = sp['dir']
        ln = math.sqrt(dx * dx + dy * dy + dz * dz)
        dot = N.new('ShaderNodeVectorMath')
        dot.operation = 'DOT_PRODUCT'
        dot.inputs[1].default_value = (dx / ln, dy / ln, dz / ln)
        t.links.new(mapping.outputs['Vector'], dot.inputs[0])
        size, soft = sp.get('size', 20.0), sp.get('soft', 8.0)
        m = N.new('ShaderNodeMapRange')
        m.clamp = True
        m.inputs['From Min'].default_value = math.cos(math.radians(size + soft))
        m.inputs['From Max'].default_value = math.cos(math.radians(size))
        t.links.new(dot.outputs['Value'], m.inputs['Value'])
        mix = N.new('ShaderNodeMixRGB')
        mix.blend_type = 'MIX'
        t.links.new(m.outputs['Result'], mix.inputs['Fac'])
        t.links.new(last, mix.inputs['Color1'])
        col = _linear(sp.get('color', pal['key']))
        k = float(sp.get('strength', 10.0))
        mix.inputs['Color2'].default_value = (col[0] * k, col[1] * k, col[2] * k, 1)
        last = mix.outputs['Color']
    bg = N.new('ShaderNodeBackground')
    bg.inputs['Strength'].default_value = strength
    t.links.new(last, bg.inputs['Color'])
    out = N.new('ShaderNodeOutputWorld')
    t.links.new(bg.outputs['Background'], out.inputs['Surface'])


def _material(ctx, pal, m, mix_keys, mix_curve):
    """Glass (Principled, full transmission, dispersion) mixed with the flat 2D colour by a keyed `mix` (1 = glass)."""
    from ._compat import new_material
    mat = new_material('dim_glass')
    t = mat.node_tree
    out = t.nodes['Material Output']
    glass = t.nodes['Principled BSDF']
    glass.inputs['Base Color'].default_value = (*_linear(pal['tint']), 1)
    glass.inputs['Roughness'].default_value = m['roughness']
    glass.inputs['IOR'].default_value = m['ior']
    glass.inputs['Transmission Weight'].default_value = 1.0
    glass.inputs['Specular IOR Level'].default_value = m.get('specular', 0.5)
    glass.inputs['Transmission Dispersion Scale'].default_value = m['dispersion']
    glass.inputs['Transmission Dispersion Abbe Number'].default_value = m.get('abbe', 20.0)
    if m.get('coat', 0):
        glass.inputs['Coat Weight'].default_value = m['coat']
    if mix_keys is None or (len(mix_keys) == 1 and mix_keys[0][1] >= 1):
        t.links.new(glass.outputs['BSDF'], out.inputs['Surface'])
    else:
        flat = t.nodes.new('ShaderNodeEmission')
        flat.inputs['Color'].default_value = (*_linear(pal['flat']), 1)
        flat.inputs['Strength'].default_value = 1.0
        mx = t.nodes.new('ShaderNodeMixShader')
        val = t.nodes.new('ShaderNodeValue')
        _animate_socket(val.outputs[0], mix_keys, mix_curve)
        t.links.new(val.outputs[0], mx.inputs['Fac'])
        t.links.new(flat.outputs['Emission'], mx.inputs[1])
        t.links.new(glass.outputs['BSDF'], mx.inputs[2])
        t.links.new(mx.outputs['Shader'], out.inputs['Surface'])
    if ctx.scene.render.engine.startswith('BLENDER_EEVEE'):
        ctx.scene.eevee.use_raytracing = True
        mat.use_raytrace_refraction = True
    return mat


def _build_object(ctx, mesh, depth_keys, depth_curve, bevel, smooth_angle, offset):
    """Mesh object (vertices in Blender units from the optical axis) shifted by `offset` so its origin is the pivot."""
    import bmesh
    import bpy
    from .core import S
    me = bpy.data.meshes.new('dim_solid')
    off = np.asarray(offset, float)
    solid = mesh['solid'] * S - off
    me.from_pydata(solid.tolist(), [], [list(f) for f in mesh['faces']])
    me.update()
    bm = bmesh.new()
    bm.from_mesh(me)
    thresh = math.radians(smooth_angle)
    for f in bm.faces:
        f.smooth = True
    for e in bm.edges:
        e.smooth = not (len(e.link_faces) == 2 and e.calc_face_angle(0.0) > thresh)
    bm.to_mesh(me)
    bm.free()
    obj = ctx.add('Solid', me)
    if depth_keys is not None:
        flat = mesh['flat'] * S - off
        # basis = flat (value 0), key 'Solid' = the warped solid; the key's value is the 2D -> 3D blend
        basis = obj.shape_key_add(name='Flat')
        sk = obj.shape_key_add(name='Solid')
        basis.data.foreach_set('co', flat.ravel())
        sk.data.foreach_set('co', solid.ravel())
        _animate(sk, 'value', depth_keys, depth_curve)
    if bevel:
        bv = obj.modifiers.new('Bevel', 'BEVEL')
        bv.width = bevel * S
        bv.segments = 3
        bv.limit_method = 'ANGLE'
        bv.angle_limit = thresh
    return obj


def dim_solid(ctx, *, outline, mode='pyramid', thickness=24.0, bulge=70.0, back_bulge=None, profile=1.0, step=None,
              table=0.0, tol=0.4, bevel=3.0, smooth_angle=38.0, rotation=None, rotation_curve='cinema', scale=None, scale_curve='ease-out-expo',
              depth=None, depth_curve='cinema', mix=None, mix_curve='cinema', palette=None, material=None, spots=None,
              yaw=None, yaw_curve='cinema', env_strength=1.0, lights=None, light_gain=5.0, bounces=16, clamp=8.0, denoise=True):
    """layer3d builder (registered as 'dim_solid'): the solid form of `outline` (a `dim.Outline.to_dict()`, frame px).

    mesh        mode, thickness, bulge, back_bulge, profile, step, table, tol (see `solid_mesh`); bevel = rim bevel width in px;
                smooth_angle = degrees above which an edge stays sharp (ridges), below it shading is smooth.
    motion      rotation = [(frame, (rx, ry, rz)), ...] degrees about the star centre: rx tilts (top away from you for
                positive), ry spins about the vertical axis, rz rolls clockwise on screen; or a dict {'x': keys, 'y': keys,
                'z': keys} with its own frames per axis. rotation_curve = curve per segment (name or list), or a dict
                per axis. The three axes are separate pivots (roll > tilt > spin), so each has its own timing. scale = [(frame, s), ...]. depth = [(frame, 0..1), ...] blends flat (0, exactly
                the 2D shape) to solid (1): a shape key. mix = [(frame, 0..1)] blends the flat 2D colour (0) to glass (1).
    look        palette (colours, default `PALETTE`), material = dict(ior, roughness, dispersion, abbe, coat, specular),
                spots = softbox list [dict(dir=(x,y,z), size=deg, soft=deg, strength=, color=)], yaw = [(frame, deg)]
                keys rotating the environment, env_strength, light_gain (x the default softbox strengths), lights = rectangular softboxes [dict(position=(x,y,z) px from the star
                centre (y up), size=(w,h) px, strength=radiance, color=)] (None = `default_lights`, [] = none), bounces,
                clamp (indirect clamp, fireflies)."""
    import bpy
    from .core import S
    out = Outline.from_dict(outline)
    pal = dict(PALETTE, **(palette or {}))
    w, h = ctx.width, ctx.height
    origin = (ctx.rect[0] + w / 2, ctx.rect[1] + h / 2)
    mesh = solid_mesh(out, origin=origin, distance=camera_distance(w), thickness=thickness, bulge=bulge,
                      back_bulge=back_bulge, mode=mode, step=step, profile=profile, table=table, tol=tol)
    scene = ctx.scene
    if scene.render.engine == 'CYCLES':
        _use_gpu(scene)
        c = scene.cycles
        c.max_bounces = c.glossy_bounces = bounces
        c.transmission_bounces, c.diffuse_bounces, c.transparent_max_bounces = bounces, 2, 8
        c.sample_clamp_indirect, c.sample_clamp_direct = clamp, 0
        c.use_denoising = bool(denoise)
        if denoise:
            c.denoiser = 'OPENIMAGEDENOISE'
        c.seed, c.use_animated_seed = 7, False
        # No diffuse surface to catch caustics: turning them off leaves the image the same (max 1 code value) and is faster.
        c.caustics_reflective = c.caustics_refractive = False
    # pivot at the star centre (z = 0); the mesh is measured from the optical axis (rect centre)
    cx, cy = out.center
    pv = np.array([(cx - origin[0]) * S, -(cy - origin[1]) * S, 0.0])
    obj = _build_object(ctx, mesh, _keys(depth), depth_curve, bevel, smooth_angle, pv)
    obj.data.materials.append(_material(
        ctx, pal, dict(dict(ior=1.55, roughness=0.02, dispersion=3.0), **(material or {})), _keys(mix), mix_curve))
    pivot = ctx.add('Solid pivot')                  # roll (z) -> tilt (x) -> spin (y) -> mesh
    pivot.location = tuple(pv)
    rot = _rotation_dict(rotation)
    inner = pivot
    for axis, name in (('z', 'roll'), ('x', 'tilt'), ('y', 'spin')):
        child = ctx.add(f'Solid {name}')
        child.parent = inner
        if axis in rot:
            conv = {'x': lambda v: (math.radians(v), 0.0, 0.0), 'y': lambda v: (0.0, math.radians(v), 0.0),
                    'z': lambda v: (0.0, 0.0, -math.radians(v))}[axis]
            cv = rotation_curve[axis] if isinstance(rotation_curve, dict) else rotation_curve
            _animate(child, 'rotation_euler', rot[axis], cv, conv)
        inner = child
    obj.parent = inner
    if scale:
        _animate(pivot, 'scale', scale, scale_curve, lambda v: (v, v, v))
    if spots is None:
        spots = default_spots(pal)
    _sky_world(ctx, pal, spots, yaw, yaw_curve, env_strength)
    tip = max(float(np.hypot(c[:, 0] - cx, c[:, 1] - cy).max()) for c in out.contours)
    if lights is None:
        lights = default_lights(tip, pal, light_gain)
    for i, L in enumerate(lights):
        w_px, h_px = L['size'] if not np.isscalar(L['size']) else (L['size'], L['size'])
        data = bpy.data.lights.new(f'dim_light{i}', 'AREA')
        data.shape = 'RECTANGLE'
        data.size, data.size_y = w_px * S, h_px * S
        # `strength` is the radiance of the panel; Blender wants watts: P = pi * area * radiance (area in Blender units^2)
        data.energy = math.pi * (w_px * S) * (h_px * S) * float(L.get('strength', 10.0))
        data.color = _rgb(L.get('color', pal['key']))
        lamp = ctx.add(f'dim_light{i}', data)
        px, py, pz = L['position']
        lamp.location = (pv[0] + px * S, pv[1] + py * S, pz * S)
        track = lamp.constraints.new('TRACK_TO')
        track.target, track.track_axis, track.up_axis = pivot, 'TRACK_NEGATIVE_Z', 'UP_Y'
    return obj


def _rotation_dict(rotation):
    """[(frame, (rx, ry, rz)), ...] or {'x': [(frame, deg)], 'y': ..., 'z': ...} -> {'x': keys, ...} (axes with keys only)."""
    if not rotation:
        return {}
    if isinstance(rotation, dict):
        return {k: v for k, v in rotation.items() if k in 'xyz' and v}
    out = {}
    for i, axis in enumerate('xyz'):
        keys = [(f, v[i]) for f, v in _keys(rotation)]
        if any(abs(v) > 1e-9 for _, v in keys):
            out[axis] = keys
    return out


def default_lights(tip, pal=None, gain=1.0):
    """Four rectangular softboxes around the star (positions in px from its centre, y up, z toward the camera; sizes in
    px; strength = panel radiance): a big warm key upper left in front, a cool vertical strip right, a thin top strip, and a
    small hard accent below. Their reflections are the white edge lines and glints on the facets."""
    pal = dict(PALETTE, **(pal or {}))
    R = tip
    return [dict(position=(-1.7 * R, 1.3 * R, 2.2 * R), size=(1.5 * R, 1.0 * R), strength=6.0 * gain, color=pal['key']),
            dict(position=(2.1 * R, .1 * R, 1.5 * R), size=(.3 * R, 2.0 * R), strength=9.0 * gain, color=pal['rim']),
            dict(position=(0, 2.1 * R, 1.3 * R), size=(2.0 * R, .22 * R), strength=7.0 * gain, color=pal['accent']),
            dict(position=(.5 * R, -1.3 * R, 2.6 * R), size=(.18 * R, .18 * R), strength=30.0 * gain, color=pal['accent'])]


def default_spots(pal=None):
    """The default environment patch: one broad soft glow above, so the body of the glass is not a flat sky colour.
    Directions in Blender world axes (x right, y up, z toward the camera)."""
    pal = dict(PALETTE, **(pal or {}))
    return [dict(dir=(0, .9, .4), size=35, soft=30, strength=1.8, color=pal['accent'])]


try:
    from . import layer3d as _layer3d
    dim_solid.k2d_raw_cycles = True
    _layer3d.register_builder('dim_solid', dim_solid, version=1)
except ImportError:          # imported outside the package (tests of the pure part)
    pass


# ------------------------------------------------------------------ layers: 2D form, 3D form, the hand-over
def _source_token():
    import hashlib
    from pathlib import Path
    return hashlib.sha1(Path(__file__).read_bytes()).hexdigest()[:12]


def layer2d(name, outline, fill='#ffffff', *, z=1, stroke=None, stroke_width=2.0, **kw):
    """The flat form: `shape.path_layer` of the outline's path (same geometry the solid is built from). Pass
    `effects=`, `opacity=`, `blend=` and the rest of `path_layer`'s arguments as usual. Pivot for `anim.rig`: `outline.center`."""
    import json
    from . import shape
    layer = shape.path_layer(name, outline.d, fill=fill, stroke=stroke, stroke_width=stroke_width,
                             fill_rule=outline.rule, z=z, **kw)
    layer.obj['k2d_dim'] = json.dumps(dict(form='2d', outline=outline.to_dict()))
    return layer


def solid_layer(name, outline, frames, *, rect=None, margin=None, engine='CYCLES', samples=64, z=1, opacity=1.0,
                blend='normal', effects=None, cache_dir=None, mode='pyramid', thickness=None, bulge=None,
                back_bulge=None, camera=None, **params):
    """The solid form as a 2D layer: bakes `frames` of the `dim_solid` builder (see `dim_solid` for every parameter) into a
    transparent sequence over `rect` and returns the `core.Layer`.

    rect     (x, y, w, h) in frame px; default a square around the outline centre, half-size = tip radius * 1.4 +
             `margin`. The rect is made even-sized and integer-positioned, so the optical axis is a whole pixel and the
             projection lands on the 2D shape (docs/reference/scene_3d/dim.md). `margin` (px) grows it for glare and spin clearance.
    camera   a `layer3d` camera dict (e.g. `layer3d.camera_zoom(...)`) instead of the default one: a push-in / pull-out. The
             projection only equals the 2D shape at the default optics (lens 50, position `(w/2, h/2, w*50/36)`), so
             key the lens back to 50 on the frame you hand over to the 2D layer.
    engine   'CYCLES' (default: glass needs it, OptiX / Metal GPU when present) or 'EEVEE' (fast draft: ray-traced
             refraction, no dispersion).
    thickness / bulge / bevel default to 0.19 / 0.38 / 0.012 of the outline's tip radius. Bake cost: see docs/reference/scene_3d/dim.md."""
    import json
    from . import layer3d
    cx, cy = outline.center
    tip = max(float(np.hypot(c[:, 0] - cx, c[:, 1] - cy).max()) for c in outline.contours)
    if rect is None:
        half = math.ceil(tip * 1.4 + (margin or 0))
        half += half % 2
        rect = (int(round(cx)) - half, int(round(cy)) - half, 2 * half, 2 * half)
    rect = tuple(int(v) for v in rect)
    if rect[2] % 2 or rect[3] % 2:
        raise ValueError('rect width and height must be even so the optical axis is on a whole pixel')
    params = dict(params, outline=outline.to_dict(), mode=mode,
                  thickness=round(0.19 * tip, 3) if thickness is None else thickness,
                  bulge=round(0.38 * tip, 3) if bulge is None else bulge, back_bulge=back_bulge)
    params.setdefault('bevel', round(0.012 * tip, 3))
    layer = layer3d.scene_layer(name, rect, 'dim_solid', params=params, frames=frames, engine=engine, samples=samples,
                                z=z, opacity=opacity, blend=blend, effects=effects, cache_dir=cache_dir,
                                cache_token=_source_token(), camera=camera)
    layer.obj['k2d_dim'] = json.dumps(dict(form='3d', outline=outline.to_dict(), rect=list(rect)))
    return layer


def flash(frame, *, frames=9, peak=1.0, color='#ffffff', curve='ease-out-expo', rise=1, z=850, center=None, radius=None,
          name='Flash'):
    """White flash over everything: opacity 0 -> `peak` in `rise` frames (linear, ending on `frame`), then back to 0
    over `frames` frames along `curve`. Full frame by default; with `center=(x, y)` and `radius` (px) a round burst
    with a soft edge instead. Returns the layer."""
    import bpy
    from . import core, shape
    sc = bpy.context.scene
    W, H = sc.render.resolution_x, sc.render.resolution_y
    if center is not None and radius:
        layer = shape.radial_gradient_layer(name, (0, 0, W, H), [(0, color, 1.0), (0.55, color, 1.0), (1, color, 0.0)],
                                            shape='circle', size=float(radius), center=tuple(center), z=z)
    else:
        layer = core.color_layer(name, (0, 0, W, H), color, z=z)
    f0 = max(frame - rise, 1)
    core.key_opacity(layer, 0.0, f0, curve='linear')
    core.key_opacity(layer, float(peak), frame, curve=curve)
    core.key_opacity(layer, 0.0, frame + frames)
    return layer


def cut(old, new, frame, *, flash_args=None):
    """Hand over from layer `old` to layer `new` on `frame` (hard cut, the whole point of a flash cut): `old` is fully
    visible through frame-1 and gone from `frame`, `new` the other way round. Assumes both have no opacity keys yet.
    `flash_args` (a dict for `flash`, e.g. dict(frames=9, peak=1)) adds the white flash on that frame; returns it
    (or None)."""
    from . import core
    f = max(frame - 1, 1)
    core.key_opacity(old, 1.0, f)
    core.key_opacity(old, 0.0, frame)
    core.key_opacity(new, 0.0, f)
    core.key_opacity(new, 1.0, frame)
    return flash(frame, **flash_args) if flash_args is not None else None
