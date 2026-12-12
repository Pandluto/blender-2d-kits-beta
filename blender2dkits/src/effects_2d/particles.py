"""blender2dkits.particles - 2D particle layers (sparks, dust, debris, confetti) as a native Geometry Nodes Simulation Zone.

    from blender2dkits import core, fx, particles
    L = particles.emitter_layer('sparks', None, (1, 60), rate=40, seed=7, emitter=('point', 960, 760),
                                speed=14, speed_jitter=5, direction=-90, spread=70, gravity=0.6, drag=0.02,
                                life=30, life_jitter=8, size=(5, 1), fade_out=0.3, color=['#ffd27a', '#ff8a3d'],
                                shape='streak', z=20, blend='screen')
    particles.key_input(L, 'Rate', 0, 40)          # modifier inputs are keyable (hard cut unless curve=)
    particles.bake()                               # after changing inputs or keys: re-bake (emitter_layer bakes once)
    core.render(sc, range(1, 61), 'out')

Construction (details in docs/reference/effects_2d/particles.md)
-------------------------------------------
One object per emitter with a Geometry Nodes modifier running the shared node group ``blender2dkits.particles``. Every
parameter is a modifier input (editable and keyable in the UI). Inside a Simulation Zone each step advances position and
velocity exactly over the step for constant gravity and linear drag, ages the points, emits the new ones (birth times
e0 + i / rate, pre-advanced by their sub-frame age; random values from Random Value nodes keyed by the particle ID and
the seed) and deletes the dead. After the zone, size / alpha / colour / rotation over life are computed, one quad per
particle is instanced and realised, and the layer material computes anti-aliased coverage (disc, box, streak) or samples
the sprite at each pixel centre. Pixel coordinates throughout; the group converts to Blender units at the end.

A Simulation Zone only advances when frames are evaluated in order, so `emitter_layer` bakes it (packed into the .blend,
``bpy.ops.object.geometry_node_bake_single``) over the scene range; `core.render` can then render any frame list.
"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

import bpy

from . import core

__all__ = ['emitter_layer', 'ensure_particles_group', 'bake', 'is_baked', 'evaluate', 'key_input', 'set_input',
           'get_input', 'inputs', 'params_of', 'INPUTS', 'EMITTERS', 'SHAPES', 'GROUP', 'MODIFIER']

GROUP = 'blender2dkits.particles'
GROUP_VERSION = 3
MODIFIER = 'Particles'
S = core.S
EMITTERS = ('point', 'line', 'rect', 'circle', 'ring', 'path')
SHAPES = ('circle', 'square', 'streak', 'sprite')
PAD = 3.0          # px added to each quad side (1.5 px per edge) so the anti-aliased rim is inside the quad

# (name, socket type, default, min, max, description): the modifier inputs, in UI order
INPUTS = [
    ('Material', 'NodeSocketMaterial', None, None, None, 'layer material (made by emitter_layer)'),
    ('Seed', 'NodeSocketInt', 0, None, None, 'random seed'),
    ('Burst', 'NodeSocketBool', False, None, None, 'one burst of Count at Emit Start instead of Rate'),
    ('Rate', 'NodeSocketFloat', 10.0, 0.0, None, 'particles per frame over Emit Start..Emit End'),
    ('Count', 'NodeSocketInt', 50, 0, None, 'burst size'),
    ('Emit Start', 'NodeSocketFloat', 1.0, None, None, 'first emission frame (before the scene start = pre-warm)'),
    ('Emit End', 'NodeSocketFloat', 250.0, None, None, 'last emission frame (rate mode)'),
    ('Emitter', 'NodeSocketMenu', None, None, None, 'emitter shape'),
    ('Emitter Object', 'NodeSocketObject', None, None, None, 'curve object of the Path emitter (coordinates in px)'),
    ('P1', 'NodeSocketVector', (960.0, 540.0, 0.0), None, None, 'px: point / line start / rect x, y / circle centre'),
    ('P2', 'NodeSocketVector', (0.0, 0.0, 0.0), None, None, 'px: line end / rect w, h'),
    ('Radius', 'NodeSocketFloat', 100.0, 0.0, None, 'px: circle / ring radius'),
    ('Speed', 'NodeSocketFloat', 5.0, None, None, 'px / frame'),
    ('Speed Jitter', 'NodeSocketFloat', 0.0, 0.0, None, 'px / frame, uniform +-'),
    ('Direction', 'NodeSocketFloat', -90.0, None, None, 'degrees, 0 = right, 90 = down (clockwise on screen)'),
    ('Spread', 'NodeSocketFloat', 0.0, 0.0, 360.0, 'degrees, full cone width'),
    ('Radial', 'NodeSocketBool', False, None, None, 'aim away from the emitter centre (Spread still applies)'),
    ('Gravity', 'NodeSocketVector', (0.0, 0.0, 0.0), None, None, 'px / frame^2 (y down)'),
    ('Drag', 'NodeSocketFloat', 0.0, 0.0, 0.999, 'fraction of speed lost per frame'),
    ('Life', 'NodeSocketFloat', 30.0, 0.001, None, 'frames'),
    ('Life Jitter', 'NodeSocketFloat', 0.0, 0.0, None, 'frames, uniform +-'),
    ('Size Start', 'NodeSocketFloat', 4.0, 0.0, None, 'px at birth (diameter / side / sprite width)'),
    ('Size End', 'NodeSocketFloat', 4.0, 0.0, None, 'px at the end of the life (linear in between)'),
    ('Size Jitter', 'NodeSocketFloat', 0.0, 0.0, 1.0, 'relative, uniform +-'),
    ('Alpha', 'NodeSocketFloat', 1.0, 0.0, 1.0, 'particle opacity'),
    ('Fade In', 'NodeSocketFloat', 0.0, 0.0, 1.0, 'life fraction of a linear fade in'),
    ('Fade Out', 'NodeSocketFloat', 0.0, 0.0, 1.0, 'life fraction of a linear fade out'),
    ('Color 1', 'NodeSocketColor', (1.0, 1.0, 1.0, 1.0), None, None, 'CSS code values (written as is, not linear)'),
    ('Color 2', 'NodeSocketColor', (1.0, 1.0, 1.0, 1.0), None, None, 'CSS code values'),
    ('Color 3', 'NodeSocketColor', (1.0, 1.0, 1.0, 1.0), None, None, 'CSS code values'),
    ('Color 4', 'NodeSocketColor', (1.0, 1.0, 1.0, 1.0), None, None, 'CSS code values'),
    ('Color Count', 'NodeSocketInt', 1, 1, 4, 'colours 1..n, one picked per particle'),
    ('Color Over Life', 'NodeSocketBool', False, None, None, 'Color 1 -> Color 2 over the life instead'),
    ('Shape', 'NodeSocketMenu', None, None, None, 'particle shape'),
    ('Stretch', 'NodeSocketFloat', 1.0, 0.0, None, 'frames: streak length = size + speed x stretch'),
    ('Sprite Aspect', 'NodeSocketFloat', 1.0, 0.001, None, 'sprite height / width'),
    ('Tint', 'NodeSocketBool', False, None, None, 'multiply the sprite by the colour'),
    ('Rotation', 'NodeSocketFloat', 0.0, None, None, 'degrees clockwise'),
    ('Rotation Jitter', 'NodeSocketFloat', 0.0, 0.0, None, 'degrees, uniform +-'),
    ('Spin', 'NodeSocketFloat', 0.0, None, None, 'degrees / frame'),
    ('Spin Jitter', 'NodeSocketFloat', 0.0, 0.0, None, 'degrees / frame, uniform +-'),
    ('Align', 'NodeSocketBool', False, None, None, 'add the velocity angle to the rotation'),
    ('Flip', 'NodeSocketFloat', 0.0, None, None, 'degrees / frame of a tumble (height x |cos|), confetti'),
    ('Flip Jitter', 'NodeSocketFloat', 0.0, 0.0, None, 'degrees / frame, uniform +-'),
    ('FPS', 'NodeSocketFloat', 30.0, 1.0, None, 'scene fps (Delta Time is in seconds); set by emitter_layer'),
    ('Softness', 'NodeSocketFloat', 0.0, 0.0, 1.0, 'circle shape: soft edge, the fraction of the radius the edge fades over (0 = a hard 1 px rim)'),
    ('Color Stops', 'NodeSocketBool', False, None, None, 'Color Over Life through ALL Color Count colours (2..4, equally spaced) instead of 1 -> 2'),
    ('Tint Mode', 'NodeSocketInt', 0, 0, 3, 'how Tint applies the colour to a sprite: 0 multiply, 1 screen, 2 add, 3 flat colour (sprite alpha only)'),
]
MENUS = {'Emitter': ['Point', 'Line', 'Rect', 'Circle', 'Ring', 'Path'],
         'Shape': ['Circle', 'Square', 'Streak', 'Sprite']}
_ST = {'pos_a': 1, 'pos_b': 2, 'speed': 3, 'angle': 4, 'life': 5, 'size': 6, 'rotation': 7, 'spin': 8, 'color': 9,
       'flip_phase': 10, 'flip': 11}          # Random Value seed = Seed * 16 + stream


# ================================================================== node building helpers

class _B:
    def __init__(self, tree):
        self.t = tree

    def n(self, kind, **props):
        node = self.t.nodes.new(kind)
        for k, v in props.items():
            setattr(node, k, v)
        return node

    @staticmethod
    def sock(socks, key):
        if isinstance(key, int):
            return socks[key]
        for s in socks:
            if (s.name == key or s.identifier == key) and s.enabled:
                return s
        for s in socks:
            if s.name == key or s.identifier == key:
                return s
        raise KeyError(key)

    def link(self, value, dst):
        if isinstance(value, bpy.types.NodeSocket):
            self.t.links.new(value, dst)
        elif value is not None:
            dst.default_value = value
        return dst

    def node(self, kind, ins=None, out=0, **props):
        node = self.n(kind, **props)
        for k, v in (ins or {}).items():
            self.link(v, self.sock(node.inputs, k))
        return self.sock(node.outputs, out) if out is not None else node

    def m(self, op, a, b=None, c=None, clamp=False):
        node = self.n('ShaderNodeMath', operation=op, use_clamp=clamp)
        for i, v in enumerate((a, b, c)):
            if v is not None:
                self.link(v, node.inputs[i])
        return node.outputs[0]

    def v(self, op, a, b=None, scale=None):
        node = self.n('ShaderNodeVectorMath', operation=op)
        if a is not None:
            self.link(a, node.inputs[0])
        if b is not None:
            self.link(b, node.inputs[1])
        if scale is not None:
            self.link(scale, self.sock(node.inputs, 'Scale'))
        return node.outputs['Value' if op in ('LENGTH', 'DOT_PRODUCT', 'DISTANCE') else 'Vector']

    def xyz(self, x=0.0, y=0.0, z=0.0):
        node = self.n('ShaderNodeCombineXYZ')
        for i, val in enumerate((x, y, z)):
            self.link(val, node.inputs[i])
        return node.outputs[0]

    def sep(self, vec):
        node = self.n('ShaderNodeSeparateXYZ')
        self.link(vec, node.inputs[0])
        return node.outputs[0], node.outputs[1], node.outputs[2]

    def sw(self, kind, cond, false, true):
        node = self.n('GeometryNodeSwitch', input_type=kind)
        self.link(cond, self.sock(node.inputs, 'Switch'))
        self.link(false, self.sock(node.inputs, 'False'))
        self.link(true, self.sock(node.inputs, 'True'))
        return node.outputs[0]

    def cmp(self, op, a, b, kind='FLOAT'):
        node = self.n('FunctionNodeCompare', data_type=kind, operation=op)
        ins = [s for s in node.inputs if s.enabled]
        self.link(a, ins[0])
        self.link(b, ins[1])
        return node.outputs[0]

    def bor(self, a, b):
        node = self.n('FunctionNodeBooleanMath', operation='OR')
        self.link(a, node.inputs[0])
        self.link(b, node.inputs[1])
        return node.outputs[0]

    def rand(self, ident, seed, stream, lo=0.0, hi=1.0):
        node = self.n('FunctionNodeRandomValue', data_type='FLOAT')
        self.link(lo, self.sock(node.inputs, 'Min'))
        self.link(hi, self.sock(node.inputs, 'Max'))
        self.link(ident, self.sock(node.inputs, 'ID'))
        self.link(self.m('MULTIPLY_ADD', seed, 16.0, float(_ST[stream])), self.sock(node.inputs, 'Seed'))
        return self.sock(node.outputs, 'Value')

    def jit(self, ident, seed, stream, base, jitter):
        """base + jitter * (2u - 1)"""
        return self.m('MULTIPLY_ADD', jitter, self.rand(ident, seed, stream, -1.0, 1.0), base)

    def named(self, name, kind='FLOAT'):
        node = self.n('GeometryNodeInputNamedAttribute', data_type=kind)
        self.sock(node.inputs, 'Name').default_value = name
        return self.sock(node.outputs, 'Attribute')

    def store(self, geo, name, value, kind='FLOAT', domain='POINT'):
        node = self.n('GeometryNodeStoreNamedAttribute', data_type=kind, domain=domain)
        self.link(geo, self.sock(node.inputs, 'Geometry'))
        self.sock(node.inputs, 'Name').default_value = name
        self.link(value, self.sock(node.inputs, 'Value'))
        return node.outputs[0]


def _advance(b, p, v, t, g, drag):
    """Exact position / velocity after `t` frames under dv/dt = g - k v, k = -ln(1 - drag); ballistic when drag = 0."""
    k = b.m('MAXIMUM', b.m('MULTIPLY', b.m('LOGARITHM', b.m('SUBTRACT', 1.0, drag), math.e), -1.0), 1e-9)
    e = b.m('EXPONENT', b.m('MULTIPLY', b.m('MULTIPLY', k, -1.0), t))
    vt = b.v('SCALE', g, scale=b.m('DIVIDE', 1.0, k))                       # terminal velocity g / k
    dv = b.v('SUBTRACT', v, vt)
    v_drag = b.v('ADD', vt, b.v('SCALE', dv, scale=e))
    p_drag = b.v('ADD', b.v('ADD', p, b.v('SCALE', vt, scale=t)),
                 b.v('SCALE', dv, scale=b.m('DIVIDE', b.m('SUBTRACT', 1.0, e), k)))
    v_bal = b.v('ADD', v, b.v('SCALE', g, scale=t))
    p_bal = b.v('ADD', b.v('ADD', p, b.v('SCALE', v, scale=t)),
                b.v('SCALE', g, scale=b.m('MULTIPLY', b.m('MULTIPLY', t, t), 0.5)))
    has = b.cmp('GREATER_THAN', drag, 0.0)
    return b.sw('VECTOR', has, p_bal, p_drag), b.sw('VECTOR', has, v_bal, v_drag)


def _menu_int(b, src, name):
    """Menu input -> int index through a Menu Switch (INT items), so the modifier shows a drop-down."""
    node = b.n('GeometryNodeMenuSwitch', data_type='INT')
    node.name = f'k2d_menu_{name}'
    node.enum_items.clear()
    for item in MENUS[name]:
        node.enum_items.new(item)
    b.t.links.new(src, b.sock(node.inputs, 'Menu'))
    for i, item in enumerate(MENUS[name]):
        b.sock(node.inputs, item).default_value = i
    return node.outputs[0]


def ensure_particles_group():
    """The shared Geometry Nodes group `blender2dkits.particles` (every parameter a group input). Created once; rebuilt in
    place when it was made by another version (`k2d_version`)."""
    ng = bpy.data.node_groups.get(GROUP)
    if ng is not None and ng.get('k2d_version') == GROUP_VERSION:
        return ng
    if ng is None:
        ng = bpy.data.node_groups.new(GROUP, 'GeometryNodeTree')
    ng.nodes.clear()
    ng.interface.clear()
    ng.interface.new_socket('Geometry', in_out='INPUT', socket_type='NodeSocketGeometry')
    ng.interface.new_socket('Geometry', in_out='OUTPUT', socket_type='NodeSocketGeometry')
    for name, kind, default, lo, hi, desc in INPUTS:
        it = ng.interface.new_socket(name, in_out='INPUT', socket_type=kind)
        it.description = desc
        if default is not None:
            it.default_value = default
        if lo is not None:
            it.min_value = lo
        if hi is not None:
            it.max_value = hi
    _build(ng)
    ng['k2d_version'] = GROUP_VERSION
    return ng


def _build(ng):
    b = _B(ng)
    gi = b.n('NodeGroupInput')
    go = b.n('NodeGroupOutput')
    I = {s.name: s for s in gi.outputs if s.name}
    emitter = _menu_int(b, I['Emitter'], 'Emitter')
    shape = _menu_int(b, I['Shape'], 'Shape')
    seed = I['Seed']
    si = b.n('GeometryNodeSimulationInput')
    so = b.n('GeometryNodeSimulationOutput')
    si.pair_with_output(so)
    dt = b.m('MULTIPLY', b.sock(si.outputs, 'Delta Time'), I['FPS'])
    frame = b.node('GeometryNodeInputSceneTime', out='Frame')

    # ---- existing points: advance over the step, age
    g0 = b.sock(si.outputs, 'Geometry')
    p1, v1 = _advance(b, b.node('GeometryNodeInputPosition'), b.named('k2d_vel', 'FLOAT_VECTOR'), dt, I['Gravity'], I['Drag'])
    g = b.node('GeometryNodeSetPosition', {'Geometry': g0, 'Position': p1})
    g = b.store(g, 'k2d_vel', v1, 'FLOAT_VECTOR')
    g_old = b.store(g, 'k2d_age', b.m('ADD', b.named('k2d_age'), dt))

    # ---- emission: births t_i = e0 + i / rate for i < floor((e1 + 1 - e0) * rate); a burst: Count at e0
    e0, e1, rate = I['Emit Start'], I['Emit End'], I['Rate']
    n_max = b.m('FLOOR', b.m('MULTIPLY_ADD', b.m('SUBTRACT', b.m('ADD', e1, 1.0), e0), rate, 1e-6))

    def born_by(f):
        c_rate = b.m('MINIMUM', b.m('MAXIMUM', b.m('ADD', b.m('FLOOR', b.m('MULTIPLY_ADD', b.m('SUBTRACT', f, e0), rate, 1e-6)),
                                                   1.0), 0.0), n_max)
        c_burst = b.sw('FLOAT', b.cmp('GREATER_EQUAL', f, e0), 0.0, I['Count'])
        return b.sw('FLOAT', I['Burst'], c_rate, c_burst)
    c_prev = b.sw('FLOAT', b.cmp('GREATER_THAN', dt, 0.0), 0.0, born_by(b.m('SUBTRACT', frame, dt)))
    new = b.m('MAXIMUM', b.m('SUBTRACT', born_by(frame), c_prev), 0.0)

    pts = b.node('GeometryNodePoints', {'Count': new}, out='Points')
    ident = b.m('ADD', c_prev, b.node('GeometryNodeInputIndex'))
    birth = b.sw('FLOAT', I['Burst'], b.m('ADD', e0, b.m('DIVIDE', ident, rate)), e0)
    age0 = b.m('SUBTRACT', frame, birth)
    ua, ub = b.rand(ident, seed, 'pos_a'), b.rand(ident, seed, 'pos_b')
    P1, P2, R = I['P1'], I['P2'], I['Radius']
    th = b.m('MULTIPLY', ua, 2 * math.pi)
    unit = b.xyz(b.m('COSINE', th), b.m('SINE', th), 0.0)
    p_line = b.v('ADD', P1, b.v('SCALE', b.v('SUBTRACT', P2, P1), scale=ua))
    p_rect = b.v('ADD', P1, b.v('MULTIPLY', P2, b.xyz(ua, ub, 0.0)))
    p_circle = b.v('ADD', P1, b.v('SCALE', unit, scale=b.m('MULTIPLY', R, b.m('SQRT', ub))))
    p_ring = b.v('ADD', P1, b.v('SCALE', unit, scale=R))
    oi = b.node('GeometryNodeObjectInfo', {'Object': I['Emitter Object']}, out=None, transform_space='ORIGINAL')
    curve = b.sock(oi.outputs, 'Geometry')
    smp = b.n('GeometryNodeSampleCurve', mode='FACTOR', use_all_curves=True)
    b.link(curve, b.sock(smp.inputs, 'Curves'))
    b.link(ua, b.sock(smp.inputs, 'Factor'))
    p_path = b.sock(smp.outputs, 'Position')
    bbox = b.node('GeometryNodeBoundBox', {'Geometry': curve}, out=None)
    c_path = b.v('SCALE', b.v('ADD', b.sock(bbox.outputs, 'Min'), b.sock(bbox.outputs, 'Max')), scale=0.5)

    def by_emitter(vals):
        out = vals[0]
        for i, val in enumerate(vals[1:], 1):
            out = b.sw('VECTOR', b.cmp('EQUAL', emitter, i, 'INT'), out, val)
        return out
    p0 = by_emitter([P1, p_line, p_rect, p_circle, p_ring, p_path])
    centre = by_emitter([P1, b.v('SCALE', b.v('ADD', P1, P2), scale=0.5), b.v('ADD', P1, b.v('SCALE', P2, scale=0.5)),
                         P1, P1, c_path])
    dx, dy, _ = b.sep(b.v('SUBTRACT', p0, centre))
    base = b.sw('FLOAT', I['Radial'], I['Direction'], b.m('DEGREES', b.m('ARCTAN2', dy, dx)))
    ang = b.m('RADIANS', b.m('MULTIPLY_ADD', I['Spread'], b.m('SUBTRACT', b.rand(ident, seed, 'angle'), 0.5), base))
    spd = b.jit(ident, seed, 'speed', I['Speed'], I['Speed Jitter'])
    v0 = b.v('SCALE', b.xyz(b.m('COSINE', ang), b.m('SINE', ang), 0.0), scale=spd)
    pn, vn = _advance(b, p0, v0, age0, I['Gravity'], I['Drag'])
    gn = b.node('GeometryNodeSetPosition', {'Geometry': pts, 'Position': pn})
    gn = b.store(gn, 'k2d_vel', vn, 'FLOAT_VECTOR')
    gn = b.store(gn, 'k2d_age', age0)
    gn = b.node('GeometryNodeSetID', {'Geometry': gn, 'ID': b.m('ROUND', ident)})

    # ---- join (old first, so newer particles draw on top), drop the dead
    join = b.n('GeometryNodeJoinGeometry')
    b.t.links.new(gn, join.inputs[0])
    b.t.links.new(g_old, join.inputs[0])
    pid = b.node('GeometryNodeInputID')
    life = b.m('MAXIMUM', b.jit(pid, seed, 'life', I['Life'], I['Life Jitter']), 1e-3)
    dead = b.cmp('GREATER_EQUAL', b.named('k2d_age'), life)
    gk = b.node('GeometryNodeDeleteGeometry', {'Geometry': join.outputs[0], 'Selection': dead}, domain='POINT')
    b.t.links.new(gk, b.sock(so.inputs, 'Geometry'))

    # ---- after the zone: appearance over the life
    G = b.sock(so.outputs, 'Geometry')
    pid = b.node('GeometryNodeInputID')
    age = b.named('k2d_age')
    vel = b.named('k2d_vel', 'FLOAT_VECTOR')
    life = b.m('MAXIMUM', b.jit(pid, seed, 'life', I['Life'], I['Life Jitter']), 1e-3)
    t = b.m('DIVIDE', age, life, clamp=True)
    size = b.m('MULTIPLY', b.m('MULTIPLY_ADD', b.m('SUBTRACT', I['Size End'], I['Size Start']), t, I['Size Start']),
               b.m('MAXIMUM', b.jit(pid, seed, 'size', 1.0, I['Size Jitter']), 0.0))
    fin = b.sw('FLOAT', b.cmp('GREATER_THAN', I['Fade In'], 0.0), 1.0, b.m('DIVIDE', t, I['Fade In'], clamp=True))
    fout = b.sw('FLOAT', b.cmp('GREATER_THAN', I['Fade Out'], 0.0), 1.0,
                b.m('DIVIDE', b.m('SUBTRACT', 1.0, t), I['Fade Out'], clamp=True))
    alpha = b.m('MULTIPLY', b.m('MULTIPLY', I['Alpha'], fin), fout, clamp=True)
    cidx = b.m('MINIMUM', b.m('FLOOR', b.m('MULTIPLY', b.rand(pid, seed, 'color'), I['Color Count'])),
               b.m('SUBTRACT', I['Color Count'], 1.0))
    col = I['Color 1']
    for i, nm in enumerate(('Color 2', 'Color 3', 'Color 4'), 1):
        col = b.sw('RGBA', b.cmp('EQUAL', cidx, float(i)), col, I[nm])
    mixn = b.n('ShaderNodeMix', data_type='RGBA')
    b.link(t, mixn.inputs[0])
    b.link(I['Color 1'], mixn.inputs[6])
    b.link(I['Color 2'], mixn.inputs[7])
    stop = b.sw('RGBA', I['Color Over Life'], col, mixn.outputs[2])
    # Color Stops: Color 1 -> 2 -> 3 -> 4 over the life, `Color Count` colours equally spaced (chained mixes, the clamps keep later stops out until reached)
    pos = b.m('MULTIPLY', t, b.m('MAXIMUM', b.m('SUBTRACT', I['Color Count'], 1.0), 0.0))
    stops = I['Color 1']
    for k, nm in enumerate(('Color 2', 'Color 3', 'Color 4')):
        mk = b.n('ShaderNodeMix', data_type='RGBA')
        b.link(b.m('SUBTRACT', pos, float(k), clamp=True), mk.inputs[0])
        b.link(stops, mk.inputs[6])
        b.link(I[nm], mk.inputs[7])
        stops = mk.outputs[2]
    col = b.sw('RGBA', b.bor(I['Color Over Life'], I['Color Stops']), col,
               b.sw('RGBA', I['Color Stops'], stop, stops))
    vx, vy, _ = b.sep(vel)
    vel_ang = b.m('DEGREES', b.m('ARCTAN2', vy, vx))
    rot = b.m('MULTIPLY_ADD', b.jit(pid, seed, 'spin', I['Spin'], I['Spin Jitter']), age,
              b.jit(pid, seed, 'rotation', I['Rotation'], I['Rotation Jitter']))
    rot = b.sw('FLOAT', I['Align'], rot, b.m('ADD', rot, vel_ang))
    is_streak = b.cmp('EQUAL', shape, 2, 'INT')
    is_sprite = b.cmp('EQUAL', shape, 3, 'INT')
    rot = b.sw('FLOAT', is_streak, rot, vel_ang)
    flipping = b.bor(b.cmp('NOT_EQUAL', I['Flip'], 0.0), b.cmp('NOT_EQUAL', I['Flip Jitter'], 0.0))
    flip_ang = b.m('MULTIPLY_ADD', b.jit(pid, seed, 'flip', I['Flip'], I['Flip Jitter']), age,
                   b.m('MULTIPLY', b.rand(pid, seed, 'flip_phase'), 360.0))
    flip = b.sw('FLOAT', flipping, 1.0, b.m('ABSOLUTE', b.m('COSINE', b.m('RADIANS', flip_ang))))
    w = b.sw('FLOAT', is_streak, size, b.m('MULTIPLY_ADD', b.v('LENGTH', vel), I['Stretch'], size))
    h = b.m('MULTIPLY', size, b.sw('FLOAT', b.bor(b.cmp('EQUAL', shape, 1, 'INT'), is_sprite), 1.0, flip))
    h = b.m('MULTIPLY', h, b.sw('FLOAT', is_sprite, 1.0, I['Sprite Aspect']))
    pos = b.node('GeometryNodeInputPosition')
    centre_px = b.sw('VECTOR', is_streak, pos,
                     b.v('SUBTRACT', pos, b.v('SCALE', vel, scale=b.m('MULTIPLY', I['Stretch'], 0.5))))
    rr = b.m('RADIANS', rot)
    e = b.m('MULTIPLY', b.m('ADD', b.m('ABSOLUTE', b.m('COSINE', rr)), b.m('ABSOLUTE', b.m('SINE', rr))), 0.5)
    G = b.store(G, 'k2d_px', centre_px, 'FLOAT_VECTOR')
    for name, val in (('k2d_id', pid), ('k2d_w', w), ('k2d_h', h), ('k2d_e', e), ('k2d_alpha', alpha), ('k2d_rot', rot), ('k2d_t', t),
                      ('k2d_shape', shape), ('k2d_tint', b.sw('FLOAT', I['Tint'], 0.0, 1.0)), ('k2d_tint_mode', b.m('MAXIMUM', I['Tint Mode'], 0.0)),
                      ('k2d_soft', I['Softness'])):
        G = b.store(G, name, val)
    G = b.store(G, 'k2d_color', col, 'FLOAT_COLOR')
    cx, cy, _ = b.sep(centre_px)
    G = b.node('GeometryNodeSetPosition', {'Geometry': G, 'Position': b.xyz(b.m('MULTIPLY', cx, S), b.m('MULTIPLY', cy, -S), 0.0)})
    # one quad per particle: corners at +-0.5 (kept as k2d_q), scaled to the drawn size + PAD, turned clockwise on screen
    quad = b.node('GeometryNodeMeshGrid', {'Size X': 1.0, 'Size Y': 1.0, 'Vertices X': 2, 'Vertices Y': 2}, out='Mesh')
    quad = b.store(quad, 'k2d_q', b.node('GeometryNodeInputPosition'), 'FLOAT_VECTOR')
    inst = b.node('GeometryNodeInstanceOnPoints', {
        'Points': G, 'Instance': quad,
        'Rotation': b.xyz(0.0, 0.0, b.m('MULTIPLY', rr, -1.0)),
        'Scale': b.xyz(b.m('MULTIPLY', b.m('ADD', w, PAD), S), b.m('MULTIPLY', b.m('ADD', h, PAD), S), 1.0)})
    real = b.node('GeometryNodeRealizeInstances', {'Geometry': inst})
    out = b.node('GeometryNodeSetMaterial', {'Geometry': real, 'Material': I['Material']})
    b.t.links.new(out, go.inputs[0])


# ================================================================== material

def _material(name, sprite=None, effects=None, clip=None):
    """Layer material reading the per-particle attributes: coverage of a disc / box / streak at the pixel centre, or the
    sprite; colour x alpha. `clip` = (x, y, w, h) frame px: nothing is drawn outside."""
    g = core.LayerMaterial(name)

    def attr(nm, out='Fac'):
        n = g.node('ShaderNodeAttribute')
        n.attribute_type = 'GEOMETRY'
        n.attribute_name = nm
        return n.outputs[out]
    q = g.node('ShaderNodeSeparateXYZ')
    g.tree.links.new(attr('k2d_q', 'Vector'), q.inputs[0])
    w, h, e = attr('k2d_w'), attr('k2d_h'), attr('k2d_e')
    lx = g.op('MULTIPLY', q.outputs[0], g.op('ADD', w, PAD))                              # px in the particle frame
    ly = g.op('MULTIPLY', q.outputs[1], g.op('MULTIPLY', g.op('ADD', h, PAD), -1.0))     # y down

    def ov(u, half):        # clip(min(u + e, half) - max(u - e, -half), 0, 2e) / 2e
        hi = g.op('MINIMUM', g.op('ADD', u, e), half)
        lo = g.op('MAXIMUM', g.op('SUBTRACT', u, e), g.op('MULTIPLY', half, -1.0))
        return g.op('DIVIDE', g.op('MAXIMUM', g.op('SUBTRACT', hi, lo), 0.0), g.op('MULTIPLY', e, 2.0))
    box = g.op('MULTIPLY', ov(lx, g.op('MULTIPLY', w, 0.5)), ov(ly, g.op('MULTIPLY', h, 0.5)))
    d = g.op('SQRT', g.op('ADD', g.op('MULTIPLY', lx, lx), g.op('MULTIPLY', ly, ly)))
    soft = attr('k2d_soft')
    # hard rim: clamp(r + 0.5 - d); soft: the same ramp stretched over soft * r extra px, smoothstepped
    ramp = g.op('MINIMUM', g.op('MAXIMUM', g.op('DIVIDE', g.op('SUBTRACT', g.op('ADD', g.op('MULTIPLY', w, 0.5), 0.5), d),
                                                    g.op('ADD', 1.0, g.op('MULTIPLY', soft, g.op('MULTIPLY', w, 0.5)))), 0.0), 1.0)
    smooth = g.op('MULTIPLY', g.op('MULTIPLY', ramp, ramp), g.op('SUBTRACT', 3.0, g.op('MULTIPLY', ramp, 2.0)))
    disc = g.op('ADD', ramp, g.op('MULTIPLY', g.op('SUBTRACT', smooth, ramp), g.op('GREATER_THAN', soft, 1e-6)))
    shape = attr('k2d_shape')
    is_circle = g.op('LESS_THAN', shape, 0.5)
    cov = g.op('ADD', g.op('MULTIPLY', is_circle, disc), g.op('MULTIPLY', g.op('SUBTRACT', 1.0, is_circle), box))
    col = attr('k2d_color', 'Color')
    alpha = g.op('MULTIPLY', attr('k2d_alpha'), attr('k2d_color', 'Alpha'))
    if sprite is not None:
        u = g.op('ADD', g.op('DIVIDE', lx, w), 0.5)
        v = g.op('SUBTRACT', 0.5, g.op('DIVIDE', ly, h))
        sc, sa = g.tex(sprite, uv=g._xyz(u, v), extend='CLIP', interp='Linear')
        is_sprite = g.op('GREATER_THAN', shape, 2.5)
        mode = attr('k2d_tint_mode')
        painted = g.mix(sc, col, 1.0, 'MULTIPLY')
        painted = g.mix(painted, g.mix(sc, col, 1.0, 'SCREEN'), g.op('COMPARE', mode, 1.0))
        painted = g.mix(painted, g.mix(sc, col, 1.0, 'ADD'), g.op('COMPARE', mode, 2.0))
        painted = g.mix(painted, col, g.op('COMPARE', mode, 3.0))
        tinted = g.mix(sc, painted, attr('k2d_tint'))
        col = g.mix(col, tinted, is_sprite)
        cov = g.op('ADD', g.op('MULTIPLY', is_sprite, sa), g.op('MULTIPLY', g.op('SUBTRACT', 1.0, is_sprite), cov))
    a = g.op('MULTIPLY', cov, alpha)
    if clip is not None:
        x, y, cw, ch = clip
        sp = g.node('ShaderNodeSeparateXYZ')
        g.tree.links.new(g.node('ShaderNodeNewGeometry').outputs['Position'], sp.inputs[0])
        px = g.op('DIVIDE', sp.outputs[0], S)
        py = g.op('DIVIDE', sp.outputs[1], -S)
        inside = g.op('MULTIPLY', g.op('MULTIPLY', g.op('GREATER_THAN', px, float(x)), g.op('LESS_THAN', px, float(x + cw))),
                      g.op('MULTIPLY', g.op('GREATER_THAN', py, float(y)), g.op('LESS_THAN', py, float(y + ch))))
        a = g.op('MULTIPLY', a, inside)
    g.color, g.alpha = col, a
    core._effects(g, effects)
    return g


# ================================================================== modifier inputs

def _mod(target):
    o = getattr(target, 'obj', target)
    if isinstance(o, str):
        o = bpy.data.objects[o]
    md = o.modifiers.get(MODIFIER)
    if md is None or md.node_group is None or md.node_group.name != GROUP:
        raise ValueError(f'particles: {o.name!r} is not a particle layer')
    return o, md


def _item(md, name):
    it = md.node_group.interface.items_tree.get(name)
    if it is None or getattr(it, 'in_out', None) != 'INPUT':
        raise KeyError(f'particles: no input {name!r} (see particles.INPUTS)')
    return it


def _path(md, name):
    return f'modifiers["{md.name}"].properties.inputs["{_item(md, name).identifier}"]["value"]'


def _menu_codes(md, name):
    """{item name: stored int} of a menu input (the Menu Switch item identifiers Item_<n>)."""
    node = md.node_group.nodes[f'k2d_menu_{name}']
    return {s.name: int(s.identifier.split('_')[1]) for s in node.inputs if s.identifier.startswith('Item_')}


def set_input(target, name, value):
    """Set modifier input `name` (see INPUTS): numbers, bools, (x, y) px for P1 / P2 / Gravity, CSS colours for Color 1..4,
    item names ('Point', 'Circle', ...) for Emitter / Shape, datablocks for Material / Emitter Object. Bake again before
    rendering (`bake()`)."""
    o, md = _mod(target)
    it = _item(md, name)
    kind = it.socket_type
    if kind == 'NodeSocketColor':
        value = list(core.rgba(value))
    elif kind == 'NodeSocketVector':
        value = [float(value[0]), float(value[1]), float(value[2]) if len(value) > 2 else 0.0]
    elif kind == 'NodeSocketMenu':
        codes = _menu_codes(md, name)
        cap = {k.lower(): k for k in codes}
        if str(value).lower() not in cap:
            raise ValueError(f'particles: {name} must be one of {list(codes)}')
        value = codes[cap[str(value).lower()]]
    elif kind == 'NodeSocketBool':
        value = bool(value)
    elif kind == 'NodeSocketInt':
        value = int(value)
    elif kind == 'NodeSocketFloat':
        value = float(value)
    md.properties.inputs[it.identifier]['value'] = value
    o.update_tag()
    return value


def get_input(target, name):
    """Current value of modifier input `name` (menus by item name, datablocks as datablocks, vectors / colours as lists)."""
    o, md = _mod(target)
    it = _item(md, name)
    v = md.properties.inputs[it.identifier]['value']
    if it.socket_type == 'NodeSocketMenu':
        inv = {c: k for k, c in _menu_codes(md, name).items()}
        return inv.get(v, v) if isinstance(v, int) else v
    if it.socket_type in ('NodeSocketObject', 'NodeSocketMaterial'):
        return v
    if hasattr(v, '__len__') and not isinstance(v, str):
        return [round(float(c), 6) for c in v]
    if it.socket_type == 'NodeSocketFloat':
        return round(float(v), 6)
    return bool(v) if it.socket_type == 'NodeSocketBool' else v


def inputs(target):
    """{input name: current value} of every modifier input (datablocks by name)."""
    out = {}
    for name, kind, *_ in INPUTS:
        v = get_input(target, name)
        if kind in ('NodeSocketObject', 'NodeSocketMaterial'):
            v = v.name if v is not None else None
        out[name] = v
    return out


def key_input(target, name, value, frame, curve=None):
    """Key modifier input `name` at `frame` (toolkit convention: hard cut unless `curve=` = CSS easing of the segment that
    starts at this key). Float / int / bool inputs, and P1 / P2 / Gravity as (x, y). Bake again afterwards."""
    o, md = _mod(target)
    interp, c = core._resolve_interp('key_input', None, curve)
    set_input(o, name, value)
    path = _path(md, name)
    o.keyframe_insert(data_path=path, frame=frame)
    for fc in core._fcurves(o.animation_data.action):
        if fc.data_path == path:
            for kp in fc.keyframe_points:
                if abs(kp.co[0] - frame) < 1e-4:
                    kp.interpolation = interp
    core._curve_record(o, path, frame, c)


# ================================================================== bake / evaluate

def _view_layer_of(o, sc):
    for vl in sc.view_layers:
        if o.name in vl.objects:
            return vl
    return sc.view_layers[0]


def _state_hash(o, md, sc):
    keys = []
    ad = o.animation_data
    if ad and ad.action:
        for fc in core._fcurves(ad.action):
            if fc.data_path.startswith(f'modifiers["{md.name}"]'):
                keys.append([fc.data_path, fc.array_index, [list(k.co) + [k.interpolation] for k in fc.keyframe_points]])
    emitter_obj = get_input(o, 'Emitter Object')
    shape_src = None
    if emitter_obj is not None and emitter_obj.type == 'CURVE':
        shape_src = [[list(p.co) for p in s.points] for s in emitter_obj.data.splines]
    payload = json.dumps([inputs(o), keys, shape_src, [sc.frame_start, sc.frame_end, sc.render.fps], GROUP_VERSION],
                         sort_keys=True, default=str)
    return hashlib.blake2b(payload.encode(), digest_size=8).hexdigest()


def is_baked(target, scene=None):
    """True when the layer's simulation is baked for its current inputs, keys and the scene's frame range."""
    o, md = _mod(target)
    return o.get('k2d_baked') == _state_hash(o, md, scene or bpy.context.scene)


def bake(target=None, scene=None, force=False):
    """Bake the Simulation Zone of one particle layer (or of every particle layer of the scene) over the scene's frame range,
    packed into the .blend. A layer already baked for its current inputs and keys is skipped unless `force`. Returns the
    names baked."""
    sc = scene or bpy.context.scene
    objs = [getattr(target, 'obj', target)] if target is not None else \
        [o for o in sc.objects if o.get('k2d_kind') == 'particles']
    done = []
    for o in objs:
        o, md = _mod(o)
        hsh = _state_hash(o, md, sc)
        if not force and o.get('k2d_baked') == hsh:
            continue
        md.bake_target = 'PACKED'
        bk = md.bakes[0]
        with bpy.context.temp_override(scene=sc, view_layer=_view_layer_of(o, sc), object=o, active_object=o,
                                       selected_objects=[o]):
            bpy.ops.object.geometry_node_bake_delete_single(session_uid=o.session_uid, modifier_name=md.name,
                                                            bake_id=bk.bake_id)
            r = bpy.ops.object.geometry_node_bake_single(session_uid=o.session_uid, modifier_name=md.name,
                                                         bake_id=bk.bake_id)
        if 'FINISHED' not in r:
            raise RuntimeError(f'particles: baking {o.name!r} failed ({r})')
        o['k2d_baked'] = hsh
        done.append(o.name)
    return done


def evaluate(target, frame, scene=None):
    """The particles of a layer at `frame` as Blender evaluates them (depsgraph-evaluated geometry; the baked data when
    baked). Dict of lists, one entry per particle in draw order: id, x, y (centre, frame px), w, h (drawn size, px),
    rotation (deg clockwise), alpha, t (life fraction), color ([r, g, b, a] code values)."""
    import numpy as np
    o, md = _mod(target)
    sc = scene or bpy.context.scene
    sc.frame_set(frame)
    dg = _view_layer_of(o, sc).depsgraph
    dg.update()
    me = o.evaluated_get(dg).data
    n = len(me.vertices) // 4

    def get(name, width):
        a = me.attributes.get(name)
        if a is None or n == 0:
            return np.zeros((n, width))
        prop = 'vector' if a.data_type == 'FLOAT_VECTOR' else 'color' if a.data_type == 'FLOAT_COLOR' else 'value'
        buf = np.empty(len(a.data) * width, np.float32)
        a.data.foreach_get(prop, buf)
        buf = buf.reshape(len(a.data), width)
        if a.domain == 'POINT':
            buf = buf[::4]
        return buf[:n].astype(np.float64)
    px = get('k2d_px', 3)
    out = {'id': [int(round(i)) for i in get('k2d_id', 1)[:, 0]], 'x': px[:, 0].tolist(), 'y': px[:, 1].tolist()}
    for key, nm in (('w', 'k2d_w'), ('h', 'k2d_h'), ('rotation', 'k2d_rot'), ('alpha', 'k2d_alpha'), ('t', 'k2d_t')):
        out[key] = get(nm, 1)[:, 0].tolist()
    out['color'] = get('k2d_color', 4).tolist()
    return out


# ================================================================== the layer

def _color_list(color):
    if isinstance(color, str) or (isinstance(color, (list, tuple)) and color and isinstance(color[0], (int, float))):
        color = [color]
    color = list(color)
    if not 1 <= len(color) <= 4:
        raise ValueError('particles: color takes 1 to 4 colours')
    return [list(core.rgba(c)) for c in color]


def _path_object(name, d, sc):
    """A POLY curve object holding SVG path `d` flattened, coordinates in frame px (read by the Path emitter, not rendered)."""
    from . import shape
    cu = bpy.data.curves.new(name, 'CURVE')
    cu.dimensions = '3D'
    for sp in shape._flatten(shape.parse_path(d)):
        pts = list(sp['P'])
        if len(pts) < 2:
            continue
        spl = cu.splines.new('POLY')
        spl.points.add(len(pts) - 1)
        for p, (x, y) in zip(spl.points, pts):
            p.co = (x, y, 0.0, 1.0)
        spl.use_cyclic_u = bool(sp['closed'])
    if not cu.splines:
        raise ValueError('particles: emitter path has no segments')
    ob = bpy.data.objects.new(name, cu)
    ob.hide_render = True
    ob.hide_viewport = True
    sc.collection.objects.link(ob)
    return ob


def emitter_layer(name, rect=None, frames=None, rate=None, count=None, seed=0, emitter=None, emit=None,
                  speed=5.0, speed_jitter=0.0, direction=-90.0, spread=0.0, gravity=0.0, drag=0.0,
                  life=30.0, life_jitter=0.0, size=4.0, size_jitter=0.0, alpha=1.0, fade_in=0.0, fade_out=0.0,
                  color='#ffffff', color_life=False, shape='circle', stretch=1.0, sprite=None, tint=False,
                  rotation=0.0, rotation_jitter=0.0, spin=0.0, spin_jitter=0.0, align=False, flip=0.0, flip_jitter=0.0,
                  z=1, opacity=1.0, blend='normal', effects=None, collection=None, scene=None, bake_now=True,
                  softness=0.0, tint_mode=None):
    """A particle emitter layer: a Geometry Nodes Simulation Zone, every parameter a modifier input.

    rect    : (x, y, w, h) frame px clip box (nothing drawn outside), or None (the whole frame).
    frames  : (first, last): the layer is shown only on these frames; also the default emission window.
    rate    : particles per frame over `emit` = (e0, e1) (default `frames`, else the scene range); or
    count   : one burst at `emit` (a frame, default the first frame). Emission may start before the scene (pre-warm).
    emitter : ('point', x, y) | ('line', x1, y1, x2, y2) or ('line', (x1,y1), (x2,y2)) | ('rect', x, y, w, h) | ('circle', cx, cy, r) (area) |
              ('ring', cx, cy, r) (outline) | ('path', d) or an SVG path string (along the outline); frame px. Default
              the centre of `rect` (or of the frame).
    speed, speed_jitter : px / frame. direction : degrees, 0 right, 90 down, default -90 (up), or 'radial'.
    spread : degrees (full cone). gravity : px / frame^2, a number (down) or (gx, gy). drag : speed fraction lost per frame.
    life, life_jitter : frames. size : px, or (start, end) over the life; size_jitter : relative.
    alpha, fade_in, fade_out : particle opacity; linear fades over these life fractions.
    color   : CSS colour or a list of up to 4 (one picked per particle); color_life=True: colour 1 -> colour 2 over life;
              color_life='stops': through all the colours given (2..4, equally spaced) over the life.
    softness: 0..1, circle particles only: the edge fades over this fraction of the radius (0 = the default hard 1 px rim, 1 = a soft
              blob from the centre out). Squares, streaks and sprites keep their edges.
    tint_mode: how a sprite takes the colour ('multiply' | 'screen' | 'add' | 'flat'); giving it implies tint=True. Default None =
              the old behaviour (tint=True multiplies). 'flat' paints the whole sprite shape in the colour (a silhouette / mask sprite).
    shape   : 'circle' | 'square' | 'streak' (box along the velocity, length size + speed x stretch) | 'sprite' (implied by
              sprite=path; drawn `size` px wide; tint=True multiplies it by the colour).
    rotation, rotation_jitter : degrees clockwise; spin, spin_jitter : deg / frame; align adds the velocity angle;
    flip, flip_jitter : deg / frame tumble (confetti).
    z, opacity, blend, effects, collection : as every layer.
    bake_now : bake the simulation now (default), so `core.render` can render any frame list.
    Returns a `core.Layer` (``k2d_kind = 'particles'``, the call parameters under ``k2d_source``)."""
    sc = scene or bpy.context.scene
    if (rate is None) == (count is None):
        raise ValueError('particles: give exactly one of rate= (particles per frame) or count= (one burst)')
    if frames is not None:
        frames = (int(frames), int(frames)) if isinstance(frames, int) else (int(frames[0]), int(frames[1]))
    window = frames or (sc.frame_start, sc.frame_end)
    if emit is None:
        emit = window if rate is not None else window[0]
    e0, e1 = (float(emit), float(emit)) if isinstance(emit, (int, float)) else (float(emit[0]), float(emit[1]))
    if e1 < e0:
        raise ValueError('particles: emit=(first, last) with last >= first')
    rx, ry, rw, rh = rect if rect is not None else (0, 0, sc.render.resolution_x, sc.render.resolution_y)
    if emitter is None:
        emitter = ('point', rx + rw / 2.0, ry + rh / 2.0)
    if isinstance(emitter, str):
        emitter = ('path', emitter)
    emitter = tuple(emitter)
    if len(emitter) == 2 and not isinstance(emitter[0], str):
        emitter = ('point',) + emitter
    if not emitter or emitter[0] not in EMITTERS:
        raise ValueError(f'particles: emitter must be one of {EMITTERS} as (kind, ...) (got {emitter!r})')
    if emitter[0] == 'line':
        coords = emitter[1] if len(emitter) == 2 else emitter[1:]
        p1, p2 = core._two_points(coords)
        emitter = ('line', *p1, *p2)
    need = {'point': 2, 'line': 4, 'rect': 4, 'circle': 3, 'ring': 3, 'path': 1}[emitter[0]]
    if len(emitter) != need + 1:
        raise ValueError(f'particles: emitter {emitter[0]!r} takes {need} values')
    if not 0.0 <= float(drag) < 1.0:
        raise ValueError('particles: drag is the fraction of speed lost per frame, 0 <= drag < 1')
    if sprite is not None:
        shape = 'sprite'
        if not Path(sprite).is_file():
            raise ValueError(f'particles: sprite file not found: {sprite}')
    if shape not in SHAPES:
        raise ValueError(f'particles: shape must be one of {SHAPES} (got {shape!r})')
    if shape == 'sprite' and sprite is None:
        raise ValueError("particles: shape='sprite' needs sprite=path")
    colors = _color_list(color)
    stops = isinstance(color_life, str) and color_life.lower() in ('stops', 'gradient')
    if isinstance(color_life, str) and not stops:
        raise ValueError("particles: color_life is True / False or 'stops'")
    if stops and len(colors) < 2:
        raise ValueError("particles: color_life='stops' needs 2 to 4 colours in color=")
    if not 0.0 <= float(softness) <= 1.0:
        raise ValueError('particles: softness is 0..1')
    tint_codes = {'multiply': 0, 'screen': 1, 'add': 2, 'flat': 3}
    if tint_mode is not None:
        if str(tint_mode).lower() not in tint_codes:
            raise ValueError(f'particles: tint_mode must be one of {list(tint_codes)}')
        tint = True
    s0, s1 = (float(size), float(size)) if isinstance(size, (int, float)) else (float(size[0]), float(size[1]))
    gx, gy = (0.0, float(gravity)) if isinstance(gravity, (int, float)) else (float(gravity[0]), float(gravity[1]))

    ng = ensure_particles_group()
    mesh = bpy.data.meshes.new(name)
    x0, y0, x1, y1 = rx * S, -ry * S, (rx + rw) * S, -(ry + rh) * S
    mesh.from_pydata([(x0, y1, 0), (x1, y1, 0), (x1, y0, 0), (x0, y0, 0)], [], [])    # the rect's corners (readback rect)
    obj = bpy.data.objects.new(name, mesh)
    obj.location = (0.0, 0.0, z * core.LAYER_DZ)
    m = _material(name, sprite=sprite, effects=effects, clip=tuple(rect) if rect is not None else None)
    layer = core._finish_layer(obj, m, z, opacity, blend, collection, kind='particles')
    md = obj.modifiers.new(MODIFIER, 'NODES')
    md.node_group = ng
    path_obj = _path_object(f'{name}.emitter', emitter[1], sc) if emitter[0] == 'path' else None
    aspect = 1.0
    if sprite is not None:
        img = core.load_image(str(sprite))
        aspect = img.size[1] / max(img.size[0], 1)
    e = emitter
    vals = {
        'Material': m.mat, 'Seed': int(seed), 'Burst': count is not None, 'Rate': float(rate or 0.0),
        'Count': int(count or 0), 'Emit Start': e0, 'Emit End': e1, 'Emitter': e[0], 'Emitter Object': path_obj,
        'P1': (e[1], e[2]) if e[0] != 'path' else (0.0, 0.0),
        'P2': (e[3], e[4]) if e[0] in ('line', 'rect') else (0.0, 0.0),
        'Radius': float(e[3]) if e[0] in ('circle', 'ring') else 0.0,
        'Speed': float(speed), 'Speed Jitter': float(speed_jitter),
        'Direction': 0.0 if direction == 'radial' else float(direction), 'Spread': float(spread),
        'Radial': direction == 'radial', 'Gravity': (gx, gy), 'Drag': float(drag), 'Life': float(life),
        'Life Jitter': float(life_jitter), 'Size Start': s0, 'Size End': s1, 'Size Jitter': float(size_jitter),
        'Alpha': float(alpha), 'Fade In': float(fade_in), 'Fade Out': float(fade_out),
        'Color Count': len(colors), 'Color Over Life': bool(color_life) and not stops, 'Color Stops': stops, 'Shape': shape, 'Stretch': float(stretch),
        'Sprite Aspect': aspect, 'Tint': bool(tint), 'Rotation': float(rotation), 'Rotation Jitter': float(rotation_jitter),
        'Spin': float(spin), 'Spin Jitter': float(spin_jitter), 'Align': bool(align), 'Flip': float(flip),
        'Flip Jitter': float(flip_jitter), 'FPS': sc.render.fps / (sc.render.fps_base or 1.0),
        'Softness': float(softness), 'Tint Mode': tint_codes[str(tint_mode).lower()] if tint_mode is not None else 0,
    }
    for i in range(4):
        vals[f'Color {i + 1}'] = colors[min(i, len(colors) - 1)]
    for k, v in vals.items():
        if v is not None:
            set_input(obj, k, v)
    if frames is not None:
        core.visible(layer, frames[0], frames[1], scene=sc)
    src = {'rect': list(rect) if rect is not None else None, 'frames': list(frames) if frames else None, 'rate': rate,
           'count': count, 'seed': int(seed), 'emitter': list(emitter), 'emit': [e0, e1], 'speed': speed,
           'speed_jitter': speed_jitter, 'direction': direction, 'spread': spread, 'gravity': [gx, gy], 'drag': drag,
           'life': life, 'life_jitter': life_jitter, 'size': [s0, s1], 'size_jitter': size_jitter, 'alpha': alpha,
           'fade_in': fade_in, 'fade_out': fade_out,
           'color': [c if isinstance(c, str) else list(c) for c in ([color] if isinstance(color, str) else color)],
           'color_life': 'stops' if stops else bool(color_life), 'shape': shape, 'stretch': stretch,
           'softness': float(softness), 'tint_mode': tint_mode,
           'sprite': str(Path(sprite).resolve()) if sprite else None, 'tint': bool(tint), 'rotation': rotation,
           'rotation_jitter': rotation_jitter, 'spin': spin, 'spin_jitter': spin_jitter, 'align': bool(align),
           'flip': flip, 'flip_jitter': flip_jitter, 'opacity': opacity, 'modifier': MODIFIER, 'group': GROUP,
           'live': 'the modifier inputs are the live values: particles.inputs(layer)'}
    obj['k2d_source'] = json.dumps(src)
    if bake_now:
        bake(obj, sc)
    return layer


def params_of(target):
    """The keyword arguments the layer was made with (from ``k2d_source``, plus name / z / blend), so
    ``emitter_layer(**params_of(o))`` rebuilds it. Inputs changed later in the UI are in `inputs(target)`."""
    o, md = _mod(target)
    src = json.loads(o['k2d_source'])
    kw = {k: v for k, v in src.items() if k not in ('modifier', 'group', 'live')}
    kw.update(name=o.name, z=o['k2d_z'], blend=o['k2d_blend'])
    if kw['shape'] == 'sprite':
        kw['shape'] = 'circle'          # implied again by sprite=
    for k in ('emitter', 'emit', 'frames', 'rect', 'gravity', 'size'):
        if kw.get(k) is not None:
            kw[k] = tuple(kw[k])
    return kw


def _prebake(scene):
    # Simulation Zones need a sequential bake before arbitrary frame access.
    bake(scene=scene)


def _register_prebake():
    from .bake import register_prebake
    register_prebake('particles', _prebake)


_register_prebake()
