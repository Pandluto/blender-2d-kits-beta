"""blender2dkits.fx - the per-layer effect stack and the CSS colour filters.

    from blender2dkits import core, fx
    L = core.image_layer("hero", path, rect, z=2, effects=[fx.saturate(1.2), fx.hue_rotate(20), fx.blur(6)])
    g = core.group("g", [a, b], effects=[fx.grayscale(1.0)])
    fx.add(L, fx.contrast(1.3))                  # append to the stack
    fx.set(L, [fx.sepia(0.5)])                   # replace the stack
    h = fx.of(L)[0]                              # handles in order: h.id, h.stage, h.params
    h.key("amount", 0.0, 1, curve="ease-out"); h.key("amount", 1.0, 20)
    fx.catalog()                                 # registry rows (id, stage, params, doc)

An effect is plain data (`fx.Effect(id, params)`); the registry (`register`) is the one place that knows an effect's id,
stage, parameters (default, unit, range, doc) and builder, and feeds validation, `catalog()`, `docs/reference/effects_2d/fx.md` and
`readback.describe`. List order is execution order (like CSS ``filter``).

Stages
------
``'shader'``  per pixel, no neighbours. The leading run of shader effects of a layer is built in the layer's material
              (between the source and the ``Opacity`` node). From the first ``'comp'`` effect on, everything runs in
              the layer's own compositor pass (un-premultiply before a run of shader effects, premultiply after). On a
              group every effect runs in the compositor on the group's composite.
``'comp'``    needs neighbouring pixels; runs in the compositor on the layer's premultiplied RGBA pass.
``'bake'``    an algorithm written as a numpy function ``build(frame_rgba, p, ctx) -> array`` (the port interface, see
              ``blender2dkits.bake`` and ``docs/reference/procedural/bake.md``). It runs per frame in Python on the layer's picture after the
              effects before it; the results are cached on disk and shown in place of the layer's pass, and the effects
              after it go on from there.

After the stack come the legacy shorthands (``blur=``, ``soft=``, ``pixelate=``), then matte, opacity and blend.

Storage: ``k2d_fx`` on the object (layer, or the group's empty) = JSON ``[{"id": ..., "params": {...}}]`` (the authored
values); every parameter also lives on the object as the custom property ``k2d_fx_<index>_<param>``, which is the single
source of truth. Material and compositor inputs are driven from it by Single Property drivers (no Python expressions), so
keys on the property survive every `finalize` rebuild. See ``docs/reference/effects_2d/fx.md``.
"""
from __future__ import annotations

import json
import math
import os
import re
import sys
from dataclasses import dataclass, field

import bpy

from . import core

PROP = 'k2d_fx'
STAGES = ('shader', 'comp', 'bake')
_ROLE = 'k2d_fx_role'         # node custom prop in a material: 'in_c' / 'in_a' / 'out_c' / 'out_a' scaffold, or 'fx'
_IDX = 'k2d_fx_idx'           # node custom prop: index of the effect a material node belongs to

__all__ = ['Effect', 'Param', 'scene_default', 'channel_pair', 'CHANNEL_PAIRS', 'edge_mode', 'edge_param', 'set_edge', 'EDGE_MODES',
           'GLOW_MODES', 'parse_color', 'Handle', 'register', 'add', 'set', 'of', 'stack', 'catalog', 'registry', 'spec',
           'ensure_material', 'source_sockets', 'has_comp', 'make', 'derive', 'chain', 'part', 'shader_run',
           'register_provider_map', 'register_composition']


# ---------------------------------------------------------------- data

@dataclass
class Effect:
    """An effect in a stack: registry id + the full parameter dict (defaults filled in, validated)."""
    id: str
    params: dict = field(default_factory=dict)


@dataclass
class Param:
    """One parameter of an effect. `range` = (low, high), either may be None (open). `keyable` = animatable by keys
    (a driver feeds it); False = static, applied on the next `finalize`. `type` 'float', 'int' or 'color' (a static
    straight sRGB RGBA, see `parse_color`; stored as a 4-float custom property; must have keyable=False)."""
    name: str
    default: float
    unit: str = ''
    range: tuple = (None, None)
    doc: str = ''
    keyable: bool = True
    type: str = 'float'
    normalize: object = None      # type 'data' only: callable(value) -> validated, JSON-able value (nested tuples); raise ValueError
    default_fn: object = None     # optional callable() -> float: a default that follows the current scene (see `scene_default`)

    def initial(self):
        """The default to use now: `default_fn()` (e.g. the live frame size) when set, else `default`."""
        return self.default_fn() if self.default_fn is not None else self.default


def scene_default(axis, fraction=1.0):
    """A `Param(default_fn=...)` default that follows the current scene's frame size: ``scene_default('w', .5)`` = half the
    width (a centre x), ``scene_default('h')`` = the full height. `Param.default` stays the nominal 1920 x 1080 number."""
    if axis not in ('w', 'h'):
        raise ValueError("axis must be 'w' or 'h'")

    def follow():
        try:
            r = bpy.context.scene.render
            size = r.resolution_x if axis == 'w' else r.resolution_y
        except AttributeError:                    # restricted context (no scene yet): the nominal 1920 x 1080
            size = 1920 if axis == 'w' else 1080
        return float(size) * fraction
    return follow


def _tup(v):
    """Lists -> tuples, recursively (a decoded JSON value in canonical form)."""
    return tuple(_tup(x) for x in v) if isinstance(v, (list, tuple)) else v


def _data_of(o, prop, fallback):
    """A 'data' parameter: the JSON string stored in the custom property `prop`, else `fallback` (a Python value)."""
    raw = o.get(prop)
    return _tup(json.loads(raw)) if isinstance(raw, str) else _tup(fallback)


def _listify(v):
    return [_listify(x) for x in v] if isinstance(v, (list, tuple)) else v


def parse_color(value):
    """A colour -> (r, g, b, a) floats, sRGB code values 0..1, straight (not premultiplied). Accepts everything `core.rgba`
    accepts (CSS names, '#rgb', '#rgba', '#rrggbb', '#rrggbbaa', 'rgb()' / 'rgba()' with numbers or percentages, 'hsl()' / 'hsla()',
    'transparent', 'color(xyz-d65 ...)'; out-of-range CSS channels are clamped, as in CSS) and a tuple / list (r, g, b[, a]) of
    0..1 (anything outside 0..1 raises ValueError)."""
    if isinstance(value, str):
        try:
            v = list(core.rgba(value))
        except (ValueError, TypeError, IndexError):
            raise ValueError(f'unrecognised colour {value!r} (anything core.rgba takes: a CSS name, #rgb[a], #rrggbb[aa], '
                             f'rgb()/rgba(), hsl()/hsla(), or an (r, g, b[, a]) tuple)') from None
    else:
        try:
            v = [float(x) for x in value]
        except (TypeError, ValueError):
            raise ValueError(f'unrecognised colour {value!r}') from None
        if len(v) not in (3, 4):
            raise ValueError(f'a colour tuple has 3 or 4 numbers (got {value!r})')
    v = v + [1.0] * (4 - len(v))
    if any(not math.isfinite(x) or x < -1e-9 or x > 1 + 1e-9 for x in v):
        raise ValueError(f'colour components must be within 0..1 (got {value!r})')
    return tuple(min(1.0, max(0.0, x)) for x in v)


@dataclass
class _Spec:
    id: str
    stage: str
    params: list
    doc: str
    builder: object
    factory: object = None
    frame_dependent: bool = True      # 'bake' only: the result may depend on ctx.frame (cache key includes the frame)
    version: int = 0                  # 'bake' only: bump to invalidate cached frames

    def check(self, name, value):
        p = next((p for p in self.params if p.name == name), None)
        if p is None:
            raise ValueError(f'fx.{self.id} has no parameter {name!r} (parameters: {[q.name for q in self.params]})')
        if p.type == 'color':
            try:
                return parse_color(value)
            except ValueError as e:
                raise ValueError(f'fx.{self.id}: {name}: {e}') from None
        if p.type == 'data':
            try:
                return _tup(p.normalize(value))
            except ValueError as e:
                raise ValueError(f'fx.{self.id}: {name}: {e}') from None
        try:
            v = float(value)
        except (TypeError, ValueError):
            raise ValueError(f'fx.{self.id}: {name} must be a number (got {value!r})') from None
        if not math.isfinite(v):
            raise ValueError(f'fx.{self.id}: {name} must be finite')
        lo, hi = p.range
        if (lo is not None and v < lo) or (hi is not None and v > hi):
            raise ValueError(f'fx.{self.id}: {name} must be within {p.range} (got {value!r})')
        if p.type == 'int':
            if v != int(v):
                raise ValueError(f'fx.{self.id}: {name} must be a whole number (got {value!r})')
            return int(v)
        return v

    def make(self, *args, **kw):
        names = [p.name for p in self.params]
        if self.factory is not None:
            vals = dict(self.factory(*args, **kw))
        else:
            if len(args) > len(names):
                raise ValueError(f'fx.{self.id} takes at most {len(names)} arguments ({names})')
            vals = dict(zip(names, args))
            for k, v in kw.items():
                if k in vals:
                    raise ValueError(f'fx.{self.id}: {k} given twice')
                vals[k] = v
        for k in vals:
            if k not in names:
                raise ValueError(f'fx.{self.id} has no parameter {k!r} (parameters: {names})')
        effect = self.from_params(vals)
        if '#' in self.id:
            from . import plugins
            plugins._used(self.id)
        return effect

    def from_params(self, vals):
        """Effect from a full or partial {param: value} dict (validated, defaults filled in)."""
        for k in vals:
            if k not in [p.name for p in self.params]:
                raise ValueError(f'fx.{self.id} has no parameter {k!r} (parameters: {[p.name for p in self.params]})')
        return Effect(self.id, {p.name: self.check(p.name, vals.get(p.name, p.initial())) for p in self.params})


_REG: dict = {}
# Set by plugins.activate only while a verified entry is being registered.
_STAGING = None
_LEGACY_REFS = {}
_PROVIDER_MAP = {}
_COMPOSITION = {}


def _register_extensions(target, entries, validate=None):
    """Recheck collisions at commit, and undo only entries owned by this registration."""
    from . import plugins
    added = {}

    def commit():
        for name, value in entries.items():
            if name in target and target[name] != value:
                raise ValueError(f'fx provider {name!r} is already registered')
            if validate:
                validate(name, value)
        added.update((name, value) for name, value in entries.items() if name not in target)
        target.update(added)

    def rollback():
        for name in added:
            target.pop(name, None)

    plugins.stage_registration(commit, rollback)


def register_provider_map(mapping):
    """Map short names to managed author/package#effect references. No module names or implicit trust."""
    from .contracts import parse_capability_ref
    entries = dict(mapping)
    for name, ref in entries.items():
        if not isinstance(name, str) or not name.isidentifier() or name.startswith('_'):
            raise ValueError(f'invalid effect alias {name!r}')
        parse_capability_ref(ref)
        if _STAGING is not None and not ref.startswith(_STAGING[0]):
            raise ValueError('a managed entry may only register its own effects')

    def validate(name, ref):
        if (name in globals() or name in BUILTIN_PROVIDERS or name in _REG or _LEGACY_REFS.get(name, ref) != ref
                or any(key.endswith('#' + name) and key != ref for key in _REG)):
            raise ValueError(f'fx provider {name!r} is already registered')

    _register_extensions(_PROVIDER_MAP, entries, validate)


def register_composition(*, derive, chain, part):
    """Install an atomic set of composition callbacks, including during a staged activation."""
    handlers = dict(derive=derive, chain=chain, part=part)
    if not all(callable(fn) for fn in handlers.values()):
        raise TypeError('expected callable derive, chain and part handlers')
    _register_extensions(_COMPOSITION, handlers)
    return handlers


def _bound_ref(name):
    """Explicit bindings used by constructors, scene receipts and ownership lookups."""
    return _PROVIDER_MAP.get(name) or _LEGACY_REFS.get(name)


def _managed_ref(name):
    if ref := _bound_ref(name):
        return ref
    refs = [key for key in _REG if key.endswith('#' + name)]
    if len(refs) > 1:
        raise ValueError(f"SHORT_NAME_AMBIGUOUS: {name} matches {sorted(refs)}")
    return refs[0] if refs else None

# effects registered by other built-in modules: a reopened .blend that uses one imports its module on first lookup
BUILTIN_PROVIDERS = {'adjustment_in': 'comp', 'adjustment_mix': 'comp'}
BUILTIN_PROVIDERS.update({i: 'wipes' for i in ('linear_wipe', 'radial_wipe', 'venetian_blinds', 'iris_wipe',
                                               'block_dissolve', 'gradient_wipe', 'gradient_wipe_matte')})
BUILTIN_PROVIDERS.update({i: 'motionfx' for i in ('directional_blur', 'radial_blur', 'motion_blur')})
BUILTIN_PROVIDERS.update({i: 'distortfx' for i in ('turbulent_displace', 'corner_pin', 'optics_compensation',
                                                   'lens_distortion', 'wave_warp', 'bulge', 'scan_jitter', 'polar_coordinates',
                                                   'mirror', 'ripple', 'spherize', 'magnify')})
BUILTIN_PROVIDERS.update({i: 'lookfx' for i in ('ae_glow', 'hue_saturation', 'curves', 'film_grain')})
BUILTIN_PROVIDERS.update({i: 'gradefx' for i in ('color_balance', 'lumetri', 'color_corrector', 'hue_curves',
                                           'unsharp_mask', 'halation', 'exposure', 'leave_color', 'change_to_color',
                                           'vibrance')})
BUILTIN_PROVIDERS.update({i: 'genfx' for i in ('noise', 'light_rays', 'lens_flare')})
BUILTIN_PROVIDERS.update({i: 'stylefx' for i in ('find_edges', 'roughen_edges', 'simple_choker', 'bevel_alpha', 'inner_shadow',
                                           'twirl', 'offset', 'lens_blur', 'tilt_shift', 'scanlines', 'edge_hollow',
                                           'ionization', 'photomosh', 'motion_tile', 'kaleida', 'emboss')})
BUILTIN_PROVIDERS.update({i: 'dissolvefx' for i in ('dissolve',)})
BUILTIN_PROVIDERS.update({i: 'stretch' for i in ('band_tear', 'pixel_sort', 'pixel_stretch')})
BUILTIN_PROVIDERS.update({i: 'tracefx' for i in ('trace_paper', 'ink_bleed', 'ink_extract',
                                           'paper_edge', 'homogenize', 'sheet_clip')})


def load_builtin(ids):
    """Import the built-in modules (`BUILTIN_PROVIDERS`) that register any of the effect ids `ids`. Returns the ids now known."""
    import importlib
    ids = tuple(ids)
    for name in ids:
        ref = _PROVIDER_MAP.get(name)
        if ref and ref not in _REG:
            from . import plugins
            provider = plugins.activate(ref.partition('#')[0])
            if ref not in provider.effects or ref not in _REG:
                raise ValueError(f'{provider.id} does not provide required effect {ref!r}')
    for mod in sorted({BUILTIN_PROVIDERS[i] for i in ids if i not in _REG and i in BUILTIN_PROVIDERS}):
        module = importlib.import_module(f'{__package__}.{mod}')
        # Only a built-in forwarding module can nominate a verified replacement.
        # An unrelated active plugin with the same short name must never win.
        provider = vars(module).get('MANAGED_EFFECT_PROVIDER')
        if provider is not None:
            for name in ids:
                if BUILTIN_PROVIDERS.get(name) == mod and name not in _REG:
                    ref = f'{provider.id}#{name}'
                    if ref not in provider.effects or ref not in _REG:
                        raise ValueError(f'{provider.id} does not provide required effect {name!r}')
                    _LEGACY_REFS[name] = ref
    return {i for i in ids if i in _REG or i in _LEGACY_REFS or i in _PROVIDER_MAP}


def __getattr__(name):
    """``fx.<id>`` for an effect another built-in module registers (``fx.linear_wipe(...)``): import that module on first use."""
    if name in BUILTIN_PROVIDERS or name in _PROVIDER_MAP:
        load_builtin([name])
        if name in globals():
            return globals()[name]
    ref = _managed_ref(name)
    if ref:
        return _REG[ref].make
    raise AttributeError(f'module {__name__!r} has no attribute {name!r}')


class _Namespace:
    """``fx.<ns>``: holds the constructors of the effects registered as ``'<ns>.<name>'`` (``fx.local.ink_glitch(...)``)."""

    def __init__(self, name):
        object.__setattr__(self, '_name', name)

    def __repr__(self):
        return f'<fx namespace {self._name!r}: {", ".join(sorted(k for k in vars(self) if not k.startswith("_")))}>'


_ID_PART = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*$')


def _namespaced_ctor(id, ctor):
    """Hang the constructor of the effect ``'ns.name'`` on ``fx.ns.name``. Raises ValueError for a malformed id or a
    namespace that is already a different attribute of this module (``'core.x'`` would hide ``fx.core``)."""
    ns, dot, short = id.partition('.')
    if not (dot and _ID_PART.match(ns) and _ID_PART.match(short)):
        raise ValueError(f'effect id {id!r}: a namespaced id is "<namespace>.<name>", both letters, digits and "_" (e.g. "local.ink_glitch")')
    holder = globals().get(ns)
    if holder is None:
        holder = globals()[ns] = _Namespace(ns)
    elif not isinstance(holder, _Namespace):
        raise ValueError(f'effect id {id!r}: the namespace {ns!r} is already used by fx.{ns}; pick another prefix')
    setattr(holder, short, ctor)


def register(id, stage, params=(), doc='', factory=None, *, frame_dependent=True, version=0):
    """Decorator: register an effect builder under `id` and expose ``fx.<id>(...)`` (returns an `Effect`).
    An id with one dot, ``'local.ink_glitch'``, is namespaced: it is exposed as ``fx.local.ink_glitch(...)`` and cannot clash
    with a built-in effect (see `blender2dkits.forge` for project-local effects, `derive` and `chain`).

    stage 'shader': ``build(m, px, p)``. `m` is a math helper (``m('MULTIPLY_ADD', a, b, c, clamp=True)`` makes a Math node,
    folds numbers), `px` = ``(r, g, b, a)`` straight float sockets, `p` = dict parameter name -> socket or number;
    return the new ``(r, g, b, a)``. Clamp what you change to 0..1 (CSS clamps after every filter). The same builder runs
    in a material tree and in the compositor, so use only Math-style nodes.
    stage 'comp': ``build(g, img, p, ctx)``. `g` a `core.Graph` on the compositor tree, `img` the premultiplied RGBA socket,
    `p` as above (a number unless the parameter is keyed), `ctx.width` / `ctx.height` the frame; return the new socket.
    stage 'bake': ``build(frame_rgba, p, ctx)`` -> ndarray, the port interface (docs/reference/procedural/bake.md). `frame_rgba` is the layer's
    full frame, float32 (H, W, 4), STRAIGHT (not premultiplied) sRGB code values 0..1, row 0 at the top; `p` the parameters
    at that frame (float / int / colour tuple, keys evaluated); `ctx` a `bake.BakeContext` (frame, width, height, ...).
    Return (H, W, 4) / (H, W, 3) / (H, W) floats 0..1 (or uint8 0..255) of the same size; it replaces the layer's picture.
    Results are cached by (effect id, params at the frame, source pixels, the builder's source text, `version`, and the
    frame number unless `frame_dependent=False`). Keep the function free of global state (it may be skipped on a cache hit).
    `factory(*args, **kw) -> {param: value}` maps the user-facing call to parameters (default: positional / keyword by
    parameter name). Parameters are `Param` objects (or tuples for `Param(*t)`)."""
    if stage not in STAGES:
        raise ValueError(f'stage must be one of {STAGES}')

    def deco(fn):
        staging = _STAGING if not fn.__module__.startswith(__package__ + '.') else None
        ref = id
        if staging is not None:
            prefix, pending = staging
            ref = id if id.startswith(prefix) else prefix + id
            if ref in pending:
                raise ValueError(f'effect {ref!r} is already registered')
        if ref in _REG or ref in _PROVIDER_MAP:
            raise ValueError(f'effect {ref!r} is already registered')
        ps = [p if isinstance(p, Param) else Param(*p) for p in params]
        for p in ps:
            if p.type == 'color':
                if p.keyable:
                    raise ValueError(f'fx.{id}.{p.name}: a colour parameter cannot be keyable')
                p.default = parse_color(p.default)
            elif p.type == 'data':
                if p.keyable or p.normalize is None:
                    raise ValueError(f'fx.{id}.{p.name}: a data parameter is static (keyable=False) and needs normalize=')
                p.default = _tup(p.normalize(p.default))
        s = _Spec(ref, stage, ps, doc or (fn.__doc__ or '').strip(), fn, factory, bool(frame_dependent), int(version))
        if staging is not None:
            pending[ref] = s
            return fn
        _REG[id] = s

        def ctor(*args, **kw):
            return s.make(*args, **kw)
        ctor.__name__ = id
        ctor.__doc__ = f'{s.doc}\n\nParameters: ' + ', '.join(f'{p.name}={p.default}{(" " + p.unit) if p.unit else ""}' for p in ps)
        ctor.id = id
        if '.' in id:
            try:
                _namespaced_ctor(id, ctor)
            except ValueError:
                del _REG[id]                  # a failed registration leaves nothing behind
                raise
        else:
            globals()[id] = ctor
            if id not in __all__:
                __all__.append(id)
        return fn
    return deco


def make(id, *args, **kw):
    """``fx.<id>(...)`` for an id in a variable (also for namespaced ids): the `Effect` of registry effect `id`, same arguments
    as its constructor. ``fx.make('local.ink_glitch', radius=3)`` equals ``fx.local.ink_glitch(radius=3)``."""
    return spec(id).make(*args, **kw)


def registry():
    """name -> spec (internal objects; use `catalog()` for plain data)."""
    return dict(_REG)


def spec(id):
    """Look up the exact effect, a built-in compatibility name or a unique active short name."""
    if id not in _REG:
        load_builtin([id])
    if id not in _REG:
        id = _managed_ref(id) or id
    if id not in _REG:
        raise ValueError(f'unknown effect {id!r}; registered: {sorted(_REG)}')
    return _REG[id]


def catalog():
    """The registry as plain data: ``[{'id', 'stage', 'doc', 'params': [{'name', 'default', 'unit', 'range', 'doc',
    'keyable', 'type'}]}]`` in registration order."""
    return [{'id': s.id, 'stage': s.stage, 'doc': s.doc,
             'params': [{'name': p.name, 'default': _listify(p.default) if p.type in ('color', 'data') else p.initial(), 'unit': p.unit,
                         'range': list(p.range), 'doc': p.doc,
                         'keyable': p.keyable, 'type': p.type} for p in s.params]} for s in _REG.values()]


# ---------------------------------------------------------------- math helper (works in material and compositor trees)

_PY = {'ADD': lambda a, b: a + b, 'SUBTRACT': lambda a, b: a - b, 'MULTIPLY': lambda a, b: a * b,
       'MULTIPLY_ADD': lambda a, b, c: a * b + c, 'SINE': math.sin, 'COSINE': math.cos,
       'MAXIMUM': max, 'MINIMUM': min, 'DIVIDE': lambda a, b: a / b if b else 0.0}


class _M:
    """Math-node builder over a Graph. Numbers fold in Python; `clamp=True` clamps the result to 0..1."""

    def __init__(self, g, idx=None):
        self.g, self.idx = g, idx

    def __call__(self, kind, *args, clamp=False):
        if kind in _PY and all(isinstance(a, (int, float)) for a in args):
            v = _PY[kind](*args)
            return min(1.0, max(0.0, v)) if clamp else v
        n = self.g.node('ShaderNodeMath')
        n.operation = kind
        n.use_clamp = clamp
        for i, a in enumerate(args):
            core.put(self.g.tree, n.inputs[i], a)
        return n.outputs[0]


# ---------------------------------------------------------------- shader-stage effects (W3C Filter Effects Level 1)

_AMOUNT = Param('amount', 1.0, '', (0.0, None), '1 = 100 %')
_AMOUNT_CLAMPED = Param('amount', 1.0, '', (0.0, None), '1 = 100 %; values above 1 count as 1')


def _rows(m, rgb, table):
    """Out channels of a 3x3 matrix whose entries are numbers or sockets (clamped)."""
    out = []
    for row in table:
        t = m('MULTIPLY', rgb[2], row[2])
        t = m('MULTIPLY_ADD', rgb[1], row[1], t)
        out.append(m('MULTIPLY_ADD', rgb[0], row[0], t, clamp=True))
    return out


@register('brightness', 'shader', [Param('amount', 1.0, '', (0.0, None), '1 = unchanged; c * amount')],
          'CSS brightness(): c * amount, clamped.')
def _brightness(m, px, p):
    r, g, b, a = px
    return tuple(m('MULTIPLY', c, p['amount'], clamp=True) for c in (r, g, b)) + (a,)


@register('contrast', 'shader', [Param('amount', 1.0, '', (0.0, None), '1 = unchanged; (c - 0.5) * amount + 0.5')],
          'CSS contrast(): (c - 0.5) * amount + 0.5, clamped.')
def _contrast(m, px, p):
    r, g, b, a = px
    return tuple(m('MULTIPLY_ADD', m('SUBTRACT', c, 0.5), p['amount'], 0.5, clamp=True) for c in (r, g, b)) + (a,)


@register('saturate', 'shader', [Param('amount', 1.0, '', (0.0, None), '1 = unchanged, 0 = grey, above 1 = oversaturated')],
          'CSS saturate(): the W3C saturate matrix (lum + s * (c - lum) with lum = .213 R + .715 G + .072 B), clamped.')
def _saturate(m, px, p):
    r, g, b, a = px
    lum = m('MULTIPLY_ADD', r, .213, m('MULTIPLY_ADD', g, .715, m('MULTIPLY', b, .072)))
    return tuple(m('MULTIPLY_ADD', p['amount'], m('SUBTRACT', c, lum), lum, clamp=True) for c in (r, g, b)) + (a,)


# (constant, cos coefficient, sin coefficient) of each matrix entry of the W3C hue-rotate matrix
_HUE = (((.213, .787, -.213), (.715, -.715, -.715), (.072, -.072, .928)),
        ((.213, -.213, .143), (.715, .285, .140), (.072, -.072, -.283)),
        ((.213, -.213, -.787), (.715, -.715, .715), (.072, .928, .072)))


@register('hue_rotate', 'shader', [Param('angle', 0.0, 'deg', (None, None), 'hue rotation, degrees (360 = unchanged)')],
          'CSS hue-rotate(): the W3C hue-rotate colour matrix (not an HSV hue shift), clamped.')
def _hue_rotate(m, px, p):
    r, g, b, a = px
    rad = m('MULTIPLY', p['angle'], math.pi / 180)
    c, s = m('COSINE', rad), m('SINE', rad)
    table = [[m('MULTIPLY_ADD', c, cc, m('MULTIPLY_ADD', s, ss, base)) for base, cc, ss in row] for row in _HUE]
    return tuple(_rows(m, (r, g, b), table)) + (a,)


@register('grayscale', 'shader', [_AMOUNT_CLAMPED], 'CSS grayscale(): the W3C matrix (Rec.709 luma weights), amount clamped to 0..1.')
def _grayscale(m, px, p):
    r, g, b, a = px
    k = m('ADD', p['amount'], 0.0, clamp=True)
    lum = m('MULTIPLY_ADD', r, .2126, m('MULTIPLY_ADD', g, .7152, m('MULTIPLY', b, .0722)))
    return tuple(m('MULTIPLY_ADD', k, m('SUBTRACT', lum, c), c, clamp=True) for c in (r, g, b)) + (a,)


_SEPIA = ((.393, .769, .189), (.349, .686, .168), (.272, .534, .131))


@register('sepia', 'shader', [_AMOUNT_CLAMPED], 'CSS sepia(): the W3C matrix interpolated with the identity, amount clamped to 0..1.')
def _sepia(m, px, p):
    r, g, b, a = px
    k = m('ADD', p['amount'], 0.0, clamp=True)
    out = []
    for c, row in zip((r, g, b), _SEPIA):
        t = m('MULTIPLY', b, row[2])
        t = m('MULTIPLY_ADD', g, row[1], t)
        full = m('MULTIPLY_ADD', r, row[0], t)
        out.append(m('MULTIPLY_ADD', k, m('SUBTRACT', full, c), c, clamp=True))
    return tuple(out) + (a,)


@register('invert', 'shader', [_AMOUNT_CLAMPED], 'CSS invert(): c * (1 - amount) + (1 - c) * amount, amount clamped to 0..1.')
def _invert(m, px, p):
    r, g, b, a = px
    k = m('ADD', p['amount'], 0.0, clamp=True)
    return tuple(m('MULTIPLY_ADD', k, m('MULTIPLY_ADD', c, -2.0, 1.0), c, clamp=True) for c in (r, g, b)) + (a,)


@register('opacity', 'shader', [_AMOUNT_CLAMPED], 'CSS opacity(): alpha * amount, amount clamped to 0..1 (colour unchanged).')
def _opacity(m, px, p):
    r, g, b, a = px
    return (r, g, b, m('MULTIPLY', a, m('ADD', p['amount'], 0.0, clamp=True), clamp=True))

# ---------------------------------------------------------------- more shader-stage effects (levels, maps, matrices ...)
# All of them work on the STRAIGHT sRGB code values 0..1 like the CSS filters above, clamp every channel they change, and run in
# the material or (after the first comp effect, or on a group) in the compositor. Static data parameters (stops, functions) and
# colours reach the builder as plain numbers; keyable parameters are sockets in the material.

_LUMA = (.2126, .7152, .0722)           # Rec.709 luma weights on sRGB code values (the same as grayscale())


def _luma(m, r, g, b):
    return m('MULTIPLY_ADD', r, _LUMA[0], m('MULTIPLY_ADD', g, _LUMA[1], m('MULTIPLY', b, _LUMA[2])))


def _num_or(m, v):
    """Clamp a number to 0..1 or a socket through a clamping Math node."""
    return min(1.0, max(0.0, v)) if _is_num(v) else m('ADD', v, 0.0, clamp=True)


@register('levels', 'shader',
          [Param('in_black', 0.0, '', (0.0, 1.0), 'input black point'),
           Param('in_white', 1.0, '', (0.0, 1.0), 'input white point (a value <= in_black acts as in_black + 1e-6)'),
           Param('gamma', 1.0, '', (0.01, None), 'midtone gamma: > 1 brightens, < 1 darkens (exponent 1 / gamma, Photoshop / AE)'),
           Param('out_black', 0.0, '', (0.0, 1.0), 'output black'),
           Param('out_white', 1.0, '', (0.0, 1.0), 'output white'),
           Param('r', 1.0, '', (0.0, 1.0), 'share of the red channel the levels act on (0 = untouched)'),
           Param('g', 1.0, '', (0.0, 1.0), 'share of the green channel the levels act on'),
           Param('b', 1.0, '', (0.0, 1.0), 'share of the blue channel the levels act on')],
          'Levels (Photoshop / After Effects): x = clamp((c - in_black) / (in_white - in_black)), y = x ^ (1 / gamma), '
          'out = out_black + y * (out_white - out_black). r, g, b = 0 / 1 pick the channels (stack three for different values per channel).')
def _levels(m, px, p):
    r, g, b, a = px
    inv_span = m('DIVIDE', 1.0, m('MAXIMUM', m('SUBTRACT', p['in_white'], p['in_black']), 1e-6))
    inv_gamma = m('DIVIDE', 1.0, p['gamma'])
    out_span = m('SUBTRACT', p['out_white'], p['out_black'])
    out = []
    for c, w in zip((r, g, b), (p['r'], p['g'], p['b'])):
        if _is_num(w) and w == 0:
            out.append(c)
            continue
        x = m('MULTIPLY', m('SUBTRACT', c, p['in_black']), inv_span, clamp=True)
        lv = m('MULTIPLY_ADD', m('POWER', x, inv_gamma), out_span, p['out_black'], clamp=True)
        if not (_is_num(w) and w == 1):
            lv = m('MULTIPLY_ADD', m('SUBTRACT', lv, c), w, c, clamp=True)
        out.append(lv)
    return (*out, a)


def _norm_stops(value):
    """[(position, colour[, alpha]), ...] -> ((position, (r, g, b, a)), ...), positions non-decreasing."""
    if not isinstance(value, (list, tuple)) or not value:
        raise ValueError('stops must be a non-empty list of (position, colour[, alpha])')
    out = []
    for st in value:
        if not isinstance(st, (list, tuple)) or len(st) not in (2, 3):
            raise ValueError(f'a stop is (position, colour) or (position, colour, alpha), got {st!r}')
        try:
            pos = float(st[0])
        except (TypeError, ValueError):
            raise ValueError(f'stop position must be a number (got {st[0]!r})') from None
        if not math.isfinite(pos):
            raise ValueError('stop position must be finite')
        try:
            col = core.rgba(st[1], float(st[2]) if len(st) == 3 else 1.0)
        except (ValueError, TypeError, IndexError):
            raise ValueError(f'unrecognised stop colour {st[1]!r}') from None
        out.append((pos, parse_color(col)))
    if any(b[0] < a[0] for a, b in zip(out, out[1:])):
        raise ValueError('stop positions must not decrease')
    return tuple(out)


def _ramp_terms(m, t, pos, inv):
    """clamp((t - pos) * inv) as a Math chain (subtract first: no cancellation)."""
    return m('MULTIPLY', m('SUBTRACT', t, pos), inv, clamp=True)


@register('gradient_map', 'shader',
          [Param('stops', ((0.0, (0.0, 0.0, 0.0, 1.0)), (1.0, (1.0, 1.0, 1.0, 1.0))), '', (None, None),
                 'colour ramp [(position, colour[, alpha]), ...] on luma 0..1; colour = anything core.rgba takes',
                 keyable=False, type='data', normalize=_norm_stops)],
          'Gradient map: luma t = .2126 R + .7152 G + .0722 B of the straight colour -> a colour ramp (stops as in core.gradient_layer, '
          'linear interpolation of sRGB code values, held beyond the first / last stop, equal positions = a hard step at t > position). '
          'A stop alpha multiplies the layer alpha.')
def _gradient_map(m, px, p):
    r, g, b, a = px
    stops = p['stops']
    t = _luma(m, r, g, b)
    segs = []
    for (p0, c0), (p1, c1) in zip(stops, stops[1:]):
        inv = 1.0 / max(p1 - p0, 1e-6)
        segs.append((p0, inv, [y - x for x, y in zip(c0, c1)]))
    ramps = [_ramp_terms(m, t, p0, inv) for p0, inv, _ in segs]
    out = []
    for k in range(4):
        acc = stops[0][1][k]
        live = [(w, d[k]) for w, (_, _, d) in zip(ramps, segs) if d[k] != 0]
        for j, (w, d) in enumerate(live):
            acc = m('MULTIPLY_ADD', w, d, acc, clamp=(j == len(live) - 1))
        out.append(acc)
    if _is_num(out[3]) and out[3] == 1.0:
        return (out[0], out[1], out[2], a)
    return (out[0], out[1], out[2], m('MULTIPLY', a, out[3], clamp=True))


@register('duotone', 'shader',
          [Param('dark', (0.0, 0.0, 0.0, 1.0), '', (None, None), 'colour at luma 0', keyable=False, type='color'),
           Param('light', (1.0, 1.0, 1.0, 1.0), '', (None, None), 'colour at luma 1', keyable=False, type='color')],
          'Duotone = gradient_map([(0, dark), (1, light)]): luma t = .2126 R + .7152 G + .0722 B, colour = dark + t * (light - dark). '
          'A colour alpha multiplies the layer alpha.')
def _duotone(m, px, p):
    r, g, b, a = px
    t = _luma(m, r, g, b)
    d, lt = p['dark'], p['light']
    out = [m('MULTIPLY_ADD', t, lt[k] - d[k], d[k], clamp=True) for k in range(4)]
    if d[3] == 1.0 and lt[3] == 1.0:
        return (out[0], out[1], out[2], a)
    return (out[0], out[1], out[2], m('MULTIPLY', a, out[3], clamp=True))


@register('threshold', 'shader',
          [Param('level', 0.5, '', (0.0, 1.0), 'luma level'),
           Param('softness', 0.0, '', (0.0, None), 'width of the transition, centred on the level (0 = hard)')],
          'Threshold: v = clamp((L - level) / softness + 0.5) with L = .2126 R + .7152 G + .0722 B of the straight colour; '
          'colour = (v, v, v), alpha unchanged. softness 0: v = 1 above the level, 0 below, 0.5 exactly at it.')
def _threshold_fx(m, px, p):
    r, g, b, a = px
    L = _luma(m, r, g, b)
    inv = m('DIVIDE', 1.0, m('MAXIMUM', p['softness'], 1e-6))
    v = m('MULTIPLY_ADD', m('SUBTRACT', L, p['level']), inv, 0.5, clamp=True)
    return (v, v, v, a)


@register('posterize', 'shader',
          [Param('levels', 4, '', (2, 256), 'number of output levels per channel', keyable=False, type='int')],
          'Posterize (Photoshop / After Effects): c = floor(c * N) / (N - 1), clamped to 1, per colour channel, N evenly spaced levels. '
          'Values within half-float noise of a bin edge (c * N whole) may fall either way.')
def _posterize_fx(m, px, p):
    r, g, b, a = px
    n = p['levels']
    return tuple(m('DIVIDE', m('FLOOR', m('MULTIPLY', c, n)), m('SUBTRACT', n, 1.0), clamp=True) for c in (r, g, b)) + (a,)


_CM_NAMES = [f'm{i}{j}' for i in range(4) for j in range(5)]
_CM_DOC = ('R', 'G', 'B', 'A')


def _cm_factory(matrix=None, **kw):
    vals = dict(kw)
    if matrix is not None:
        rows = list(matrix)
        flat = [x for row in rows for x in row] if rows and hasattr(rows[0], '__len__') else rows
        if len(flat) != 20:
            raise ValueError('fx.color_matrix takes 20 numbers (4 rows of 5) or a 4 x 5 nested list')
        for k, v in zip(_CM_NAMES, flat):
            if k in vals:
                raise ValueError(f'fx.color_matrix: {k} given twice')
            vals[k] = v
    return vals


@register('color_matrix', 'shader',
          [Param(f'm{i}{j}', 1.0 if i == j else 0.0, '', (None, None),
                 f'row {i} ({_CM_DOC[i]} out), column {j} ({("R", "G", "B", "A", "1")[j]} in)') for i in range(4) for j in range(5)],
          'SVG feColorMatrix type="matrix" on the STRAIGHT sRGB code values: [R G B A]\' = M [R G B A 1], M = 4 x 5 row-major '
          '(fx.color_matrix(matrix) takes 20 numbers or 4 x 5 rows), results clamped to 0..1. This is the sRGB (CSS filter) '
          'reading; an SVG filter primitive defaults to linearRGB and would differ (docs/reference/effects_2d/fx.md).',
          factory=_cm_factory)
def _color_matrix(m, px, p):
    r, g, b, a = px
    out = []
    for i in range(4):
        t = p[f'm{i}4']
        terms = [(x, p[f'm{i}{j}']) for j, x in enumerate((r, g, b, a))]
        live = [(x, w) for x, w in terms if not (_is_num(w) and w == 0)]
        for j, (x, w) in enumerate(reversed(live)):
            t = m('MULTIPLY_ADD', x, w, t, clamp=(j == len(live) - 1))
        if not live:                                     # all weights 0: a constant
            t = m('MULTIPLY_ADD', r, 0.0, _num_or(m, t))
        out.append(t)
    return tuple(out)


def _norm_func(v):
    """An feComponentTransfer function -> ('identity',) | ('linear', slope, intercept) | ('gamma', amplitude, exponent, offset)
    | ('table', values) | ('discrete', values). Accepts None, 'identity', a tuple like ('linear', slope[, intercept]),
    ('gamma', amplitude[, exponent[, offset]]), ('table', values), ('discrete', values) or an SVG-style dict
    {'type': 'linear', 'slope': ..., 'intercept': ..., 'amplitude', 'exponent', 'offset', 'tableValues'}."""
    def num(x, what):
        try:
            f = float(x)
        except (TypeError, ValueError):
            raise ValueError(f'{what} must be a number (got {x!r})') from None
        if not math.isfinite(f):
            raise ValueError(f'{what} must be finite')
        return f
    if v is None or v == 'identity' or v == ('identity',) or v == ['identity']:
        return ('identity',)
    if isinstance(v, dict):
        d, kind = dict(v), v.get('type')
        if kind == 'linear':
            v = (kind, d.get('slope', 1.0), d.get('intercept', 0.0))
        elif kind == 'gamma':
            v = (kind, d.get('amplitude', 1.0), d.get('exponent', 1.0), d.get('offset', 0.0))
        elif kind in ('table', 'discrete'):
            v = (kind, d.get('tableValues', ()))
        else:
            v = (kind,)
    if not isinstance(v, (tuple, list)) or not v:
        raise ValueError(f'unrecognised transfer function {v!r}')
    kind, args = v[0], list(v[1:])
    if kind == 'identity':
        return ('identity',)
    if kind == 'linear':
        if len(args) > 2:
            raise ValueError("'linear' takes slope[, intercept]")
        slope, icpt = (args + [1.0, 0.0][len(args):])[:2]
        return ('linear', num(slope, 'slope'), num(icpt, 'intercept'))
    if kind == 'gamma':
        if len(args) > 3:
            raise ValueError("'gamma' takes amplitude[, exponent[, offset]]")
        amp, exp, off = (args + [1.0, 1.0, 0.0][len(args):])[:3]
        return ('gamma', num(amp, 'amplitude'), num(exp, 'exponent'), num(off, 'offset'))
    if kind in ('table', 'discrete'):
        if len(args) != 1 or not isinstance(args[0], (list, tuple)):
            raise ValueError(f"'{kind}' takes one list of values")
        vals = tuple(num(x, 'table value') for x in args[0])
        return ('identity',) if not vals else (kind, vals)
    raise ValueError(f"unknown transfer function type {kind!r} (identity, linear, gamma, table, discrete)")


def _transfer(m, c, f):
    kind = f[0]
    if kind == 'identity':
        return c
    if kind == 'linear':
        return m('MULTIPLY_ADD', c, f[1], f[2], clamp=True)
    if kind == 'gamma':
        return m('MULTIPLY_ADD', m('POWER', c, f[2]), f[1], f[3], clamp=True)
    vals = f[1]
    if kind == 'table':                                       # v_k + (C - k/n) n (v_{k+1} - v_k), k = floor(C n) (k = n: v_n)
        n = len(vals) - 1
        if n == 0:
            return m('MULTIPLY_ADD', c, 0.0, min(1.0, max(0.0, vals[0])))
        x = m('MULTIPLY', c, float(n))
        acc, live = vals[0], [k for k in range(n) if vals[k + 1] != vals[k]]
        for j, k in enumerate(live):
            acc = m('MULTIPLY_ADD', m('SUBTRACT', x, float(k), clamp=True), vals[k + 1] - vals[k], acc, clamp=(j == len(live) - 1))
    else:                                                     # discrete: v_k, k = min(floor(C n), n - 1)
        n = len(vals)
        x = m('MULTIPLY', c, float(n))
        acc, live = vals[-1], [k for k in range(1, n) if vals[k] != vals[k - 1]]
        for j, k in enumerate(live):
            acc = m('MULTIPLY_ADD', m('LESS_THAN', x, float(k)), -(vals[k] - vals[k - 1]), acc, clamp=(j == len(live) - 1))
    if _is_num(acc):
        return m('MULTIPLY_ADD', c, 0.0, min(1.0, max(0.0, acc)))
    return acc


def _func_param(name, doc):
    return Param(name, ('identity',), '', (None, None), doc, keyable=False, type='data', normalize=_norm_func)


@register('component_transfer', 'shader',
          [_func_param('r', 'red function'), _func_param('g', 'green function'), _func_param('b', 'blue function'),
           _func_param('a', 'alpha function')],
          'SVG feComponentTransfer on the STRAIGHT sRGB code values, one function per channel (None = identity): '
          "('linear', slope, intercept): slope * C + intercept; ('gamma', amplitude, exponent, offset): amplitude * C ^ exponent + offset; "
          "('table', v0..vn): piecewise linear through n + 1 equally spaced values; ('discrete', v0..v(n-1)): v[floor(C n)]. Results clamped. "
          "fx.component_transfer(a=('linear', 0.5)) halves the alpha (an feFuncA slope of 0.5, as in a paper-grain filter). Static (keyable: use color_matrix for linear).")
def _component_transfer(m, px, p):
    return tuple(_transfer(m, c, p[k]) for c, k in zip(px, 'rgba'))


# ---------------------------------------------------------------- comp-stage wrappers

def _blur_factory(sigma=0.0, sigma_y=None):
    if isinstance(sigma, (tuple, list)):
        if len(sigma) != 2 or sigma_y is not None:
            raise ValueError('fx.blur takes sigma or (sigma_x, sigma_y)')
        sigma, sigma_y = sigma
    return {'sigma_x': sigma, 'sigma_y': sigma if sigma_y is None else sigma_y}


@register('blur', 'comp', [Param('sigma_x', 0.0, 'px', (0.0, None), 'Gaussian sigma along x'),
                           Param('sigma_y', 0.0, 'px', (0.0, None), 'Gaussian sigma along y')],
          'Gaussian blur, sigma in output px (the calibrated `blender2dkits.blur`), on the premultiplied pass. '
          'fx.blur(6) or fx.blur((sx, sy)); keyed values use the calibration table at every frame.',
          factory=_blur_factory)
def _blur_fx(g, img, p, ctx):
    from . import blur
    sx, sy = p['sigma_x'], p['sigma_y']
    if isinstance(sx, (int, float)) and isinstance(sy, (int, float)):
        if sx == 0 and sy == 0:
            return img
        return blur.gaussian(g.tree, img, sx, sy)
    return blur.gaussian_calibrated(g.tree, img, sx, sy)


@register('soft', 'comp', [Param('sigma', 0.0, 'px', (0.0, None), 'sigma of the blurred copy', keyable=False),
                           Param('mix', 1.0, '', (0.0, 1.0), 'share of the blurred copy (0 = sharp, 1 = plain Gaussian)')],
          'A sharp/blurred mix (measured on a production shot): mix(source, gaussian(source, sigma), mix); step width sigma * sqrt(mix).')
def _soft_fx(g, img, p, ctx):
    from . import blur
    sigma, mix = p['sigma'], p['mix']
    if sigma == 0 or (isinstance(mix, (int, float)) and mix == 0):
        return img
    return blur.soft(g.tree, img, sigma, mix)


def _pixelate_factory(cell=1, cell_y=None):
    if isinstance(cell, (tuple, list)):
        if len(cell) != 2 or cell_y is not None:
            raise ValueError('fx.pixelate takes a cell size or (cx, cy)')
        cell, cell_y = cell
    return {'cx': cell, 'cy': cell if cell_y is None else cell_y}


@register('pixelate', 'comp', [Param('cx', 1, 'px', (1, None), 'cell width, whole px', keyable=False, type='int'),
                               Param('cy', 1, 'px', (1, None), 'cell height, whole px', keyable=False, type='int')],
          'Mean of the premultiplied RGBA over cx x cy cells, grid anchored at the frame top-left (see docs/reference/composition/core.md).',
          factory=_pixelate_factory)
def _pixelate_fx(g, img, p, ctx):
    if p['cx'] == 1 and p['cy'] == 1:
        return img
    return core._pixelate(g, img, p['cx'], p['cy'], ctx.width, ctx.height)


# ---------------------------------------------------------------- shared effect and layer builders

def _straight(g, img, label='To straight'):
    n = g.node('CompositorNodePremulKey', label)
    n.inputs['Type'].default_value = 'To Straight'
    core.put(g.tree, n.inputs[0], img)
    return n.outputs[0]


def _premul(g, img, label='To premultiplied'):
    n = g.node('CompositorNodePremulKey', label)
    n.inputs['Type'].default_value = 'To Premultiplied'
    core.put(g.tree, n.inputs[0], img)
    return n.outputs[0]


def _hsl(g, img, separate=True):
    n = g.node('CompositorNodeSeparateColor' if separate else 'CompositorNodeCombineColor', 'HSL')
    n.mode = 'HSL'
    if separate:
        core.put(g.tree, n.inputs[0], img)
        return tuple(n.outputs[i] for i in range(4))
    return n


def _pixel_coords(g, img):
    co = g.node('CompositorNodeImageCoordinates', 'Pixel coordinates')
    core.put(g.tree, co.inputs[0], img)
    return co.outputs['Pixel']


def _screen_xy(g, img, H):
    """(x, y) float sockets of the pixel centre in frame px, y DOWN (the compositor's Pixel output is y up)."""
    pixels = _pixel_coords(g, img)
    xyz = g.node('ShaderNodeSeparateXYZ')
    g.tree.links.new(pixels, xyz.inputs[0])
    return g.op('ADD', xyz.outputs[0], 0.5), g.op('SUBTRACT', H - 0.5, xyz.outputs[1])


def _shader_group(name, version):
    """Return the versioned shader group and whether its nodes need building."""
    ng = bpy.data.node_groups.get(name)
    if ng is not None and ng.get('k2d_version') == version:
        return ng, False
    if ng is not None:
        ng.name = name + '.old'
    ng = bpy.data.node_groups.new(name, 'ShaderNodeTree')
    ng['k2d_version'] = version
    return ng, True


def _input_socket(ng, name, typ, default, doc):
    sock = ng.interface.new_socket(name, in_out='INPUT', socket_type=typ)
    sock.default_value = default
    sock.description = doc


def _key_group_inputs(layer, node, socks, frame, interpolation, curve, opacity):
    for sock, value in socks.items():
        core.key(node.inputs[sock], 'default_value', float(value), frame, interpolation, curve)
    if opacity is not None:
        core.key_opacity(layer, opacity, frame, interpolation, curve)
    return layer


def _group_node(layer, name, what):
    o = core._obj(layer)
    mat = o.active_material
    node = mat.node_tree.nodes.get(name) if mat else None
    if node is None:
        raise ValueError(f'{o.name} is not a {what}')
    return node


def _choice(name, options, aliases=None, strip_ampersand=False):
    def norm(v):
        s = str(v).strip().lower().replace('-', '_').replace(' ', '_')
        if strip_ampersand:
            s = s.replace('&', '')
        s = (aliases or {}).get(s, s)
        if s not in options:
            raise ValueError(f'{name} must be one of {options} (got {v!r})')
        return s
    return norm


def _noise_w(g, p, offset=0.0):
    w = 1000.0 * p['seed'] + offset
    if p['animated']:
        t = g.node('CompositorNodeSceneTime', 'Frame')
        return g.op('ADD', t.outputs['Frame'], w)
    return w


def _fbm_node(g, label):
    n = g.node('ShaderNodeTexNoise', label)
    n.noise_dimensions = '4D'
    n.noise_type = 'FBM'
    n.normalize = True
    n.inputs['Scale'].default_value = 1.0
    n.inputs['Roughness'].default_value = 0.5
    return n


def _curve_points(points, name, axis, units):
    """Sort normalised control points, allowing only rounding error at the ends."""
    result = []
    for pt in points:
        if not isinstance(pt, (list, tuple)) or len(pt) != 2:
            raise ValueError(f'a {name} point is ({axis}, y), got {pt!r}')
        try:
            x, y = float(pt[0]), float(pt[1])
        except (TypeError, ValueError):
            raise ValueError(f'{name} point coordinates must be numbers (got {pt!r})') from None
        if not (-1e-9 <= x <= 1 + 1e-9 and -1e-9 <= y <= 1 + 1e-9):
            raise ValueError(f'{name} points are 0..1 ({units}), got {pt!r}')
        result.append((min(1.0, max(0.0, x)), min(1.0, max(0.0, y))))
    result.sort(key=lambda q: q[0])
    if any(b[0] - a[0] < 1e-6 for a, b in zip(result, result[1:])):
        raise ValueError(f'{name} points need distinct {axis} values')
    return result


def _set_curve_points(cv, points, handle_type):
    while len(cv.points) > 2:
        cv.points.remove(cv.points[-1])
    cv.points[0].location = points[0]
    cv.points[1].location = points[-1]
    for x, y in points[1:-1]:
        cv.points.new(x, y)
    for q in cv.points:
        q.handle_type = handle_type


def _is_num(v):
    return isinstance(v, (int, float))


# ---------------------------------------------------------------- drop shadow, glow, chromatic aberration

DROP_SHADOW_SIGMA_PER_BLUR = 1.0
"""Gaussian sigma (px) per CSS px of the `blur` length of `drop-shadow()`. 1.0 = what Chromium does (see docs/reference/effects_2d/fx.md,
"drop_shadow: the blur length"); `box-shadow` / `text-shadow` would be 0.5. `glow` uses the same constant."""

_BLACK = (0.0, 0.0, 0.0, 1.0)


def _mulp(g, a, b):
    """a * b for numbers or float sockets (folds numbers)."""
    if _is_num(a) and _is_num(b):
        return a * b
    return g.op('MULTIPLY', a, b)


def _realize(g, zero, ch):
    """Resample a float channel of a Translate output onto the frame's own pixel grid.

    The Translate node does not resample: it moves the image's domain, and the next node that combines it with something
    else resamples it (bilinear for a fractional shift) onto the domain of ITS FIRST input. Adding the channel to `zero` (0 * the
    layer's alpha, an untranslated float) makes that first input the frame itself, so the translated channel lands on the
    frame's pixels and nothing else in the pass is resampled."""
    return g.op('ADD', zero, ch)


GLOW_MODES = ('under', 'over', 'add', 'screen')


def _shadow_under(g, img, dx, dy, blur_len, color, gain, source_alpha=None, mode=0, only=0):
    """`img` (premultiplied RGBA) with a coloured, blurred, offset copy of its alpha composited UNDER it.

    mask = alpha(img) shifted by (dx, dy) (CSS: +y down), blurred with sigma = blur_len * DROP_SHADOW_SIGMA_PER_BLUR;
    shadow alpha = min(1, mask * gain * color.a), shadow colour = color.rgb (straight); result = img OVER shadow.
    mode (GLOW_MODES index): 0 'under' (the default, above), 1 'over' (shadow OVER img), 2 'add' / 3 'screen' (shadow light added to /
    screened with the premultiplied colour; alpha = union of the two, colour clamped to the alpha). only=1: the shadow alone."""
    from . import blur
    cr, cg, cb, ca = color
    a = g.split_color(img)[3]
    zero = g.op('MULTIPLY', a, 0.0)                       # a float in the frame's own domain, see _realize
    if source_alpha is not None:                          # glow threshold: the blurred mask is a different alpha
        a = source_alpha
    m = g.join_color(a, a, a, a)
    sigma = _mulp(g, blur_len, DROP_SHADOW_SIGMA_PER_BLUR)
    m = blur.gaussian(g.tree, m, sigma) if _is_num(sigma) else blur.gaussian_calibrated(g.tree, m, sigma)
    if not (_is_num(dx) and _is_num(dy) and dx == 0 and dy == 0):
        n = g.node('CompositorNodeTranslate', 'Shadow offset')
        core.put(g.tree, n.inputs[0], m)
        core.put(g.tree, n.inputs['X'], dx)
        core.put(g.tree, n.inputs['Y'], g.op('MULTIPLY', dy, -1.0) if not _is_num(dy) else -float(dy))   # +Y is up
        n.inputs['Interpolation'].default_value = 'Bilinear'
        m = n.outputs[0]
        ba = _realize(g, zero, g.split_color(m)[0])
    else:
        ba = g.split_color(m)[0]
    alpha = g.clamp01(_mulp(g, ba, _mulp(g, gain, ca)))
    sh = g.join_color(*(_mulp(g, alpha, c) for c in (cr, cg, cb)), alpha)
    if only:
        return sh
    if mode in (0, 1):
        n = g.node('CompositorNodeAlphaOver', 'Under shadow' if mode == 0 else 'Over shadow')
        for i, v in enumerate((sh, img, 1) if mode == 0 else (img, sh, 1)):
            core.put(g.tree, n.inputs[i], v)
        return n.outputs[0]
    ci, cs = g.split_color(img), g.split_color(sh)
    union = g.clamp01(g.op('SUBTRACT', g.op('ADD', ci[3], cs[3]), g.op('MULTIPLY', ci[3], cs[3])))
    out = []
    for a, b in zip(ci[:3], cs[:3]):
        v = g.op('ADD', a, b)
        if mode == 3:
            v = g.op('SUBTRACT', v, g.op('MULTIPLY', a, b))
        out.append(g.op('MINIMUM', v, union))
    return g.join_color(*out, union)


@register('drop_shadow', 'comp',
          [Param('dx', 0.0, 'px', (None, None), 'shadow offset to the right (CSS +x)'),
           Param('dy', 0.0, 'px', (None, None), 'shadow offset downwards (CSS +y is down)'),
           Param('blur', 0.0, 'px', (0.0, None), 'CSS blur length; Gaussian sigma = blur * DROP_SHADOW_SIGMA_PER_BLUR (1.0)'),
           Param('color', _BLACK, '', (None, None), 'shadow colour, straight sRGB RGBA; its alpha is the shadow opacity',
                 keyable=False, type='color'),
           Param('only', 0, '', (0, 1), '1 = output only the shadow (no layer on top): a shadow-only transparent layer to composite yourself',
                 keyable=False, type='int')],
          'DEFAULT: a BLACK, offset (dx, dy) copy of the layer alpha, composited UNDER the layer (CSS filter: drop-shadow(dx dy blur color)): '
          'it darkens whatever lies below the layer and shows only where the layer is not opaque. Pass color for any other tint; only=1 '
          'returns the shadow alone. The layer alpha, coloured, blurred (sigma = blur), offset, under the layer. '
          'color is #rrggbb[aa], rgb()/rgba() or an (r, g, b[, a]) tuple, static.')
def _drop_shadow_fx(g, img, p, ctx):
    return _shadow_under(g, img, p['dx'], p['dy'], p['blur'], p['color'], 1.0, only=p['only'])


_norm_glow_mode = _choice('mode', GLOW_MODES)


def _glow_factory(blur=0.0, color=_BLACK, strength=1.0, threshold=None, knee=0.0, mode='under', only=False):
    m = mode if isinstance(mode, (int, float)) and not isinstance(mode, bool) else GLOW_MODES.index(_norm_glow_mode(mode))
    return {'blur': blur, 'color': color, 'strength': strength, 'threshold': 0.0 if threshold is None else threshold, 'knee': knee,
            'mode': m, 'only': int(bool(only))}


@register('glow', 'comp',
          [Param('blur', 0.0, 'px', (0.0, None), 'blur length, same meaning as drop_shadow.blur (sigma = blur * 1.0)'),
           Param('color', _BLACK, '', (None, None), 'glow colour, straight sRGB RGBA', keyable=False, type='color'),
           Param('strength', 1.0, '', (0.0, None), 'gain on the blurred alpha; 1 = exactly drop_shadow(0, 0, blur, color)'),
           Param('threshold', 0.0, '', (0.0, 1.0), 'only parts with luma >= threshold glow (luma of the straight colour); 0 = off, the plain glow'),
           Param('knee', 0.0, '', (0.0, None), 'width of the soft edge BELOW the threshold (0 = hard)'),
           Param('mode', 0, '', (0, 3), "how the glow meets the layer: 0 'under' (default, behind the layer), 1 'over', 2 'add' (light added "
                 "to the layer), 3 'screen'; fx.glow also takes the names", keyable=False, type='int'),
           Param('only', 0, '', (0, 1), '1 = output only the glow (no layer): a glow-only transparent layer', keyable=False, type='int')],
          'DEFAULT IS A BLACK GLOW UNDER THE LAYER: fx.glow(blur=12) draws a dark halo, not a light one. For a light halo pass a bright '
          "color and mode='add' (or 'screen'), or use lookfx.ae_glow. "
          'Outer glow: glow alpha = min(1, strength * color.a * gaussian(alpha * s, blur)), colour = color, under the layer. '
          's = 1 without threshold; with threshold s = clamp(1 + (L - threshold) / knee), L = .2126 R + .7152 G + .0722 B of the straight '
          'colour (knee 0: s = 1 where L >= threshold, else 0). strength 1, threshold 0 is identical to drop_shadow(0, 0, blur, color). '
          'fx.glow(..., threshold=None) is the same as 0. mode picks the composite (under / over / add / screen), only=True returns the '
          'glow alone. It works on any layer or group, the halo follows the layer alpha.',
          factory=_glow_factory)
def _glow_fx(g, img, p, ctx):
    t, knee = p['threshold'], p['knee']
    src = None
    if not (_is_num(t) and t == 0):
        r, gg, b, a = g.split_color(img)
        lp = _luma(_M(g), r, gg, b)
        lum = g.op('DIVIDE', lp, g.op('MAXIMUM', a, 1e-6))
        inv = _op(g, 'DIVIDE', 1.0, _op(g, 'MAXIMUM', knee, 1e-6))
        s = g.clamp01(g.op('ADD', g.op('MULTIPLY', g.op('SUBTRACT', lum, t), inv), 1.0))
        src = g.op('MULTIPLY', a, s)
    return _shadow_under(g, img, 0.0, 0.0, p['blur'], p['color'], p['strength'], src, p['mode'], p['only'])


CHANNEL_PAIRS = ('rb', 'br', 'rg', 'gr', 'gb', 'bg')
"""Channel pairs of `chromatic_aberration`, `distortfx.optics_compensation` and `distortfx.scan_jitter` (`channels=`): the FIRST
letter's channel moves one way (red: -amount, 'outward'), the SECOND letter's the other way (blue: +amount), the third
channel stays. 'rb' (index 0) is the classic red / blue fringe with green fixed."""


def channel_pair(value):
    """`channels=` name ('rb', 'BR', 'r-b' ...) or CHANNEL_PAIRS index -> the index (ValueError otherwise)."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if int(value) != value or not 0 <= int(value) < len(CHANNEL_PAIRS):
            raise ValueError(f'channels index must be 0..{len(CHANNEL_PAIRS) - 1} (got {value!r})')
        return int(value)
    k = ''.join(c for c in str(value).lower() if c in 'rgb')
    if k not in CHANNEL_PAIRS:
        raise ValueError(f'channels must be one of {CHANNEL_PAIRS}: the first moves -amount, the second +amount, the third stays (got {value!r})')
    return CHANNEL_PAIRS.index(k)


def _chromatic_factory(amount=0.0, angle=0.0, channels='rb', **kw):
    return dict(amount=amount, angle=angle, channels=channel_pair(channels), **kw)


@register('chromatic_aberration', 'comp',
          [Param('amount', 0.0, 'px', (None, None), 'channel shift in px: red moves -amount, blue +amount along the angle'),
           Param('angle', 0.0, 'deg', (None, None), 'direction of the split, degrees clockwise from +x (CSS: y is down); 0 = red left, blue right'),
           Param('channels', 0, '', (0, 5), "which two channels split: 0 'rb' (default: red -amount, blue +amount, green fixed), 1 'br', 2 'rg', "
                 "3 'gr', 4 'gb', 5 'bg' (first letter -amount, second +amount, the third stays); fx.chromatic_aberration also takes the names",
                 keyable=False, type='int')],
          'RGB split by per-channel translation of the premultiplied pass: by default red by -amount * (cos a, sin a), green fixed, blue by '
          '+amount * (cos a, sin a) (channels="rb"; other pairs via channels=); alpha = max of the shifted alphas. Fractional shifts are bilinear. '
          'Default amount 0 = off; it fringes red/blue only, so on a coloured palette check that the fringe colours suit it.',
          factory=_chromatic_factory)
def _chromatic_aberration_fx(g, img, p, ctx):
    amount, angle = p['amount'], p['angle']
    if _is_num(amount) and amount == 0:
        return img
    first, second = ('rgb'.index(c) for c in CHANNEL_PAIRS[p['channels']])
    m = _M(g)
    rad = m('MULTIPLY', angle, math.pi / 180)
    ox = m('MULTIPLY', amount, m('COSINE', rad))          # the second channel's shift in CSS coordinates (x right, y down)
    oy = m('MULTIPLY', amount, m('SINE', rad))

    def shifted(sx, sy, label):
        n = g.node('CompositorNodeTranslate', label)
        core.put(g.tree, n.inputs[0], img)
        core.put(g.tree, n.inputs['X'], sx)
        core.put(g.tree, n.inputs['Y'], sy)
        n.inputs['Interpolation'].default_value = 'Bilinear'
        return n.outputs[0]
    neg = lambda v: -v if _is_num(v) else m('MULTIPLY', v, -1.0)
    # Translate: +X right, +Y up. CSS +y is down, so the translate Y is the negated CSS y.
    names = 'Red', 'Green', 'Blue'
    lo = shifted(neg(ox), oy, f'{names[first]} shift')    # css shift (-ox, -oy)  ->  translate (-ox, +oy)
    hi = shifted(ox, neg(oy), f'{names[second]} shift')   # css shift (+ox, +oy)  ->  translate (+ox, -oy)
    r = g.split_color(lo)
    gg = g.split_color(img)
    b = g.split_color(hi)
    zero = g.op('MULTIPLY', gg[3], 0.0)
    lo_c, hi_c, lo_a, hi_a = (_realize(g, zero, c) for c in (r[first], b[second], r[3], b[3]))
    alpha = g.op('MAXIMUM', g.op('MAXIMUM', lo_a, gg[3]), hi_a)
    out = list(gg[:3])
    out[first], out[second] = lo_c, hi_c
    return g.join_color(*out, alpha)


# ---------------------------------------------------------------- vignette, displace (comp stage)

def _op(g, kind, a, b):
    """Math node over numbers or sockets, folded when both are numbers."""
    if _is_num(a) and _is_num(b):
        return _PY[kind](a, b)
    return g.op(kind, a, b)


@register('vignette', 'comp',
          [Param('amount', 0.0, '', (0.0, None), 'strength 0..1 (values above 1 count as 1); 0 = off'),
           Param('radius', 0.5, '', (0.0, None), 'normalised distance where the falloff starts; 1 = the ellipse that touches the frame edges'),
           Param('softness', 0.5, '', (0.0, None), 'width of the falloff in the same units (full strength at radius + softness)'),
           Param('color', _BLACK, '', (None, None), 'vignette colour, straight sRGB RGBA; its alpha scales the amount',
                 keyable=False, type='color'),
           Param('center_x', 0.5, '', (None, None), 'centre, fraction of the frame width from the left'),
           Param('center_y', 0.5, '', (None, None), 'centre, fraction of the frame height from the top')],
          'Vignette on the layer, in frame coordinates: d = sqrt(((x - cx W) / (W / 2))^2 + ((y - cy H) / (H / 2))^2) at the pixel centre '
          '(an ellipse by the frame aspect, d = 1 at the frame edge midpoints, sqrt(2) in the corners), t = clamp((d - radius) / softness), '
          'w = clamp(amount * color.a * t^2 (3 - 2t)), colour = lerp(colour, color.rgb, w); alpha unchanged. '
          "fx.vignette(amount, radius, softness, color, center=(cx, cy)).",
          factory=lambda amount=0.0, radius=0.5, softness=0.5, color=_BLACK, center=(0.5, 0.5), **kw: dict(
              amount=amount, radius=radius, softness=softness, color=color, center_x=center[0], center_y=center[1], **kw))
def _vignette_fx(g, img, p, ctx):
    amount = p['amount']
    if _is_num(amount) and amount == 0:
        return img
    W, H = ctx.width, ctx.height
    pixels = _pixel_coords(g, img)
    xyz = g.node('ShaderNodeSeparateXYZ')
    g.tree.links.new(pixels, xyz.inputs[0])
    x, y = xyz.outputs[0], xyz.outputs[1]                 # integer pixel index, x right, y UP from the bottom row
    cx, cy = p['center_x'], p['center_y']
    # u = (x + 0.5 - cx W) * 2 / W ;  v = ((H - y - 0.5) - cy H) * 2 / H  (CSS y: down)
    u = g.op('MULTIPLY', g.op('ADD', x, _op(g, 'SUBTRACT', 0.5, _op(g, 'MULTIPLY', cx, float(W)))), 2.0 / W)
    v = g.op('MULTIPLY', g.op('SUBTRACT', _op(g, 'SUBTRACT', H - 0.5, _op(g, 'MULTIPLY', cy, float(H))), y), 2.0 / H)
    d = g.op('SQRT', g.op('ADD', g.op('MULTIPLY', u, u), g.op('MULTIPLY', v, v)))
    inv = _op(g, 'DIVIDE', 1.0, _op(g, 'MAXIMUM', p['softness'], 1e-6))
    t = g.clamp01(_op(g, 'MULTIPLY', g.op('SUBTRACT', d, p['radius']), inv))
    ss = g.op('MULTIPLY', g.op('MULTIPLY', t, t), g.op('SUBTRACT', 3.0, g.op('MULTIPLY', t, 2.0)))
    cr, cg, cb, ca = p['color']
    w = g.clamp01(g.op('MULTIPLY', ss, _mulp(g, amount, ca)))
    r, gg, b, a = g.split_color(img)
    out = []
    for c, col in zip((r, gg, b), (cr, cg, cb)):          # premultiplied lerp toward alpha * colour
        out.append(g.op('ADD', c, g.op('MULTIPLY', w, g.op('SUBTRACT', _mulp(g, a, col), c))))
    return g.join_color(*out, a)


_MAPS = {}

EDGE_MODES = ('clip', 'extend', 'repeat')
_EDGE_NODE = {'clip': 'Clip', 'extend': 'Extend', 'repeat': 'Repeat'}


def edge_mode(value):
    """`edge=` name ('clip', 'extend', 'repeat') or EDGE_MODES index -> the index (ValueError otherwise)."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if int(value) != value or not 0 <= int(value) < len(EDGE_MODES):
            raise ValueError(f'edge index must be 0..{len(EDGE_MODES) - 1} (got {value!r})')
        return int(value)
    k = str(value).strip().lower()
    if k not in EDGE_MODES:
        raise ValueError(f'edge must be one of {EDGE_MODES} (got {value!r})')
    return EDGE_MODES.index(k)


def edge_param(default=0):
    """The shared `edge` Param of the warp effects: what a pixel samples when the warp reaches past the frame. 'clip' (0) =
    transparent black (shows the layer's backdrop), 'extend' (1) = the nearest edge pixel is repeated, 'repeat' (2) = the frame tiles."""
    return Param('edge', default, '', (0, 2), "sampling outside the frame: 0 'clip' (transparent), 1 'extend' (edge pixels repeat), "
                 "2 'repeat' (the frame tiles); the effect also takes the names", keyable=False, type='int')


def set_edge(node, edge):
    """Set a warp node's Extension X / Y from an `edge` index."""
    for nm in ('Extension X', 'Extension Y'):
        if nm in node.inputs:
            node.inputs[nm].default_value = _EDGE_NODE[EDGE_MODES[int(edge)]]


def _map_factory(map=None, scale_x=0.0, scale_y=None, channel_x='R', channel_y='G', edge='clip', **kw):
    if map is None:
        raise ValueError('fx.displace needs map= (an image name, a PNG path or a numpy array)')
    if isinstance(map, (str, bytes, os.PathLike)):
        s = os.fspath(map)
        if not isinstance(s, str):
            raise ValueError('map must be a str path or an image name')
        name = s
    elif hasattr(map, 'dtype') and hasattr(map, 'shape'):       # a numpy array -> a packed data image named by its content
        import hashlib
        import numpy as np
        a = np.ascontiguousarray(map, dtype=np.float32)
        name = 'k2d_fxmap_' + hashlib.sha1(a.tobytes() + str(a.shape).encode()).hexdigest()[:16]
        _MAPS[name] = a                                         # kept so finalize can remake the image (core.new_scene clears bpy data)
        core.data_image(name, a)
    elif hasattr(map, 'name') and isinstance(getattr(map, 'name'), str) and hasattr(map, 'size') and hasattr(map, 'pixels'):
        name = map.name                                         # a bpy.types.Image
    else:
        raise ValueError('fx.displace: map must be an image name, a PNG path, a numpy array or a bpy Image '
                         '(a layer as the map is not supported: render it to a PNG or array first)')

    def ch(v):
        i = {'R': 0, 'G': 1, 'B': 2, 'A': 3}.get(v.upper() if isinstance(v, str) else v, v)
        return i
    return dict(map=name, scale_x=scale_x, scale_y=scale_x if scale_y is None else scale_y,
                channel_x=ch(channel_x), channel_y=ch(channel_y), edge=edge_mode(edge), **kw)


def _norm_map(v):
    if not isinstance(v, str) or not v:
        raise ValueError('map must be a non-empty image name or file path')
    return v


def _resolve_map(name):
    img = bpy.data.images.get(name)
    if img is not None:
        return img.name
    if name in _MAPS:
        return core.data_image(name, _MAPS[name]).name
    if os.path.isfile(name):
        return core.load_image(name).name
    raise ValueError(f'fx.displace: map {name!r} is neither an image in this .blend nor a file')


@register('displace', 'comp',
          [Param('map', 'map', '', (None, None), 'displacement map: the name of an image in the .blend (core.data_image), a PNG path, '
                 'or (in fx.displace) a numpy array (H, W[, C]) of float values, row 0 on top', keyable=False, type='data', normalize=_norm_map),
           Param('scale_x', 0.0, 'px', (None, None), 'SVG scale for x: a channel value of 1 moves the sampling point by scale / 2'),
           Param('scale_y', 0.0, 'px', (None, None), 'SVG scale for y (CSS: y down)'),
           Param('channel_x', 0, '', (0, 3), 'map channel for x: 0 R, 1 G, 2 B, 3 A (fx.displace also takes "R" "G" "B" "A")',
                 keyable=False, type='int'),
           Param('channel_y', 1, '', (0, 3), 'map channel for y', keyable=False, type='int'),
           edge_param()],
          'SVG feDisplacementMap on the premultiplied pass: P\'(x, y) = P(x + scale_x (XC(x, y) - 0.5), y + scale_y (YC(x, y) - 0.5)), '
          'y down, XC / YC the chosen channels of the map (raw values, sRGB code values for a PNG = color-interpolation-filters="sRGB"), '
          'bilinear sampling, transparent black outside the frame (edge="extend" / "repeat" for the other two). The map is stretched (nearest) to the frame when its size differs.',
          factory=_map_factory)
def _displace_fx(g, img, p, ctx):
    sx, sy = p['scale_x'], p['scale_y']
    if _is_num(sx) and _is_num(sy) and sx == 0 and sy == 0:
        return img
    ch = ctx.image(_resolve_map(p['map']), frame=True)
    sp = g.split_color(ch)
    xc, yc = sp[p['channel_x']], sp[p['channel_y']]
    # content moves by (-dx, +dy) in the compositor's y-up frame: dx = sx (XC - .5), dy_css = sy (YC - .5)
    dx = g.op('ADD', g.op('MULTIPLY', xc, _mulp(g, sx, -1.0)), _mulp(g, sx, 0.5))
    dy = g.op('SUBTRACT', g.op('MULTIPLY', yc, sy), _mulp(g, sy, 0.5))
    n = g.node('CompositorNodeDisplace', 'Displacement map')
    core.put(g.tree, n.inputs[0], img)
    core.put(g.tree, n.inputs['Displacement'], g._xyz(dx, dy))
    n.inputs['Interpolation'].default_value = 'Bilinear'
    set_edge(n, p['edge'])
    return n.outputs[0]


# ---------------------------------------------------------------- morphology (SVG feMorphology, comp stage)

def _morph_factory(radius=0.0, operator='erode', radius_y=None, **kw):
    if isinstance(radius, (tuple, list)):
        if len(radius) != 2 or radius_y is not None:
            raise ValueError('fx.morphology takes radius or (radius_x, radius_y)')
        radius, radius_y = radius
    return dict(radius_x=radius, radius_y=radius if radius_y is None else radius_y, operator=operator, **kw)


def _norm_operator(v):
    if v not in ('erode', 'dilate'):
        raise ValueError(f"operator must be 'erode' or 'dilate' (got {v!r})")
    return v


def _keyed_max(g, sock):
    """Largest value a keyed parameter socket (from `core._prop_socket`) takes: its property's F-curve sampled at every frame
    between its first and last key (CSS easing can overshoot). None when it cannot be found."""
    try:
        node = sock.node
        ad = g.tree.animation_data
        path = f'nodes["{node.name}"].inputs[0].default_value'
        fc = next(f for f in ad.drivers if f.data_path == path)
        tgt = fc.driver.variables[0].targets[0]
        obj, prop = tgt.id, tgt.data_path
        curves = [c for c in core._fcurves(obj.animation_data.action) if c.data_path == prop]
        ks = [kp.co[0] for c in curves for kp in c.keyframe_points]
        lo, hi = int(math.floor(min(ks))), int(math.ceil(max(ks)))
        return max(c.evaluate(f) for c in curves for f in range(lo, hi + 1))
    except Exception:                                    # noqa: BLE001 - fall back to the frame size
        return None


def _shift(g, img, dx, dy):
    """Premultiplied RGBA moved by (dx, dy) whole px, CSS axes (y down), resampled onto the frame grid; the border pixels
    repeat where nothing moves in (like the Dilate/Erode node). dx / dy numbers or float sockets."""
    n = g.node('CompositorNodeTranslate', 'Morphology shift')
    core.put(g.tree, n.inputs[0], img)
    core.put(g.tree, n.inputs['X'], dx)
    core.put(g.tree, n.inputs['Y'], -dy if _is_num(dy) else g.op('MULTIPLY', dy, -1.0))
    n.inputs['Interpolation'].default_value = 'Nearest'
    n.inputs['Extension X'].default_value = 'Extend'
    n.inputs['Extension Y'].default_value = 'Extend'
    return n.outputs[0]


def _morph_line(g, img, e, axis, kind, bits):
    """1-D min / max over [-e, e] whole px along `axis` ('x' | 'y'). e = sum of b_k 2^k, and a window [-e, e] is the
    Minkowski sum of the windows [-b_k 2^k, b_k 2^k], so each bit is one max(img, img << 2^k, img >> 2^k) step. A static e
    builds only its set bits; a keyed e (socket) builds `bits` steps whose shift is 2^k * bit_k(e) (0 = no change)."""
    for k in range(bits):
        if _is_num(e):
            if not (int(e) >> k) & 1:
                continue
            amt = float(1 << k)
        else:
            bit = g.op('FLOORED_MODULO', g.op('FLOOR', g.op('DIVIDE', e, float(1 << k))), 2.0)
            amt = g.op('MULTIPLY', bit, float(1 << k))
        neg = -amt if _is_num(amt) else g.op('MULTIPLY', amt, -1.0)
        base = g.split_color(img)
        zero = g.op('MULTIPLY', base[3], 0.0)            # a float on the frame's own grid (see _realize)
        outs = list(base)
        for d in (amt, neg):
            sh = _shift(g, img, d, 0.0) if axis == 'x' else _shift(g, img, 0.0, d)
            for c, ch in enumerate(g.split_color(sh)):
                outs[c] = g.op(kind, outs[c], _realize(g, zero, ch))
        img = g.join_color(*outs)
    return img


@register('morphology', 'comp',
          [Param('radius_x', 0.0, 'px', (None, None), 'horizontal radius; the kernel is 2 rx + 1 px wide (whole px, rounded down)'),
           Param('radius_y', 0.0, 'px', (None, None), 'vertical radius (whole px, rounded down)'),
           Param('operator', 'erode', '', (None, None), "'erode' (min, thins) or 'dilate' (max, fattens); SVG default erode",
                 keyable=False, type='data', normalize=_norm_operator)],
          'SVG feMorphology on the premultiplied RGBA pass: every channel (R, G, B, A separately) becomes the min (erode) or max '
          '(dilate) over the (2 rx + 1) x (2 ry + 1) px rectangle centred on the pixel, built on the compositor Dilate/Erode node '
          '(Steps mode, Size = the keyable radius) plus whole-px Translate steps for the longer side of a non-square kernel. '
          'At the frame border the window is cut to the frame (Blender repeats the border pixel; the spec reads transparent black '
          'there, so erode differs within r px of the frame edge). '
          'Radii are whole px (rounded down, as Chromium); a radius of 0 or less on either axis disables the effect (the spec rule). '
          'fx.morphology(radius, operator="erode") or fx.morphology((rx, ry), "dilate"); radii keyable.',
          factory=_morph_factory)
def _morphology_fx(g, img, p, ctx):
    rx, ry, op = p['radius_x'], p['radius_y'], p['operator']
    kind = 'MINIMUM' if op == 'erode' else 'MAXIMUM'
    sign = -1.0 if op == 'erode' else 1.0
    if _is_num(rx) and _is_num(ry):
        ix, iy = int(math.floor(rx)), int(math.floor(ry))
        if ix <= 0 or iy <= 0:
            return img
        s = min(ix, iy)
        ex, ey, bx, by = ix - s, iy - s, max(ix - s, 0).bit_length(), max(iy - s, 0).bit_length()
        size = int(sign * s)
    else:
        fx_ = rx if _is_num(rx) else g.op('FLOOR', rx)
        fy_ = ry if _is_num(ry) else g.op('FLOOR', ry)
        s = g.op('MAXIMUM', g.op('MINIMUM', fx_, fy_), 0.0)
        on = g.op('GREATER_THAN', s, 0.5)                # either radius <= 0: no effect at all
        ex = g.op('MULTIPLY', g.op('SUBTRACT', fx_, s), on)
        ey = g.op('MULTIPLY', g.op('SUBTRACT', fy_, s), on)
        frame = max(ctx.width, ctx.height)

        def nbits(v):
            mx = _keyed_max(g, v) if not _is_num(v) else v
            mx = frame if mx is None else min(max(mx, 0.0), frame)
            return int(math.floor(mx)).bit_length()
        bx, by = max(nbits(rx), nbits(ry)), max(nbits(rx), nbits(ry))
        size = g.op('MULTIPLY', s, sign)
    # the square part: Blender's Dilate/Erode node in Steps mode, per channel (a (2s + 1)^2 min / max)
    chans = g.split_color(img)
    outs = []
    for c in chans:
        n = g.node('CompositorNodeDilateErode', 'Morphology square')
        n.inputs['Type'].default_value = 'Steps'
        core.put(g.tree, n.inputs['Mask'], c)
        core.put(g.tree, n.inputs['Size'], size)
        outs.append(n.outputs[0])
    img = g.join_color(*outs)
    # the rest of the longer side: a 1-D min / max (exact whole-px shifts)
    img = _morph_line(g, img, ex, 'x', kind, bx)
    img = _morph_line(g, img, ey, 'y', kind, by)
    return img


# ---------------------------------------------------------------- storage

def _pname(i, name):
    return f'{PROP}_{i}_{name}'


def _obj(target):
    return core._obj(target)


def _rows_of(obj):
    raw = obj.get(PROP)
    return json.loads(raw) if raw else []


def stack(target):
    """The stack as plain rows ``[{'id', 'stage', 'params': {name: current value}}]`` (values read from the object's
    custom properties, i.e. at the current frame when keyed)."""
    o = _obj(target)
    out = []
    for i, r in enumerate(_rows_of(o)):
        s = spec(r['id'])
        params = {}
        for p in s.params:
            if p.type == 'data':
                params[p.name] = _data_of(o, _pname(i, p.name), r['params'].get(p.name, p.initial()))
                continue
            v = o.get(_pname(i, p.name), r['params'].get(p.name, p.initial()))
            params[p.name] = tuple(float(x) for x in v) if p.type == 'color' else int(v) if p.type == 'int' else float(v)
        out.append({'id': s.id, 'stage': s.stage, 'params': params})
    return out


def _split(rows, group):
    """(leading shader effects built in the material, the rest run in the compositor); each item (index, row)."""
    items = list(enumerate(rows))
    if group:
        return [], items
    n = 0
    while n < len(items) and items[n][1]['stage'] == 'shader':
        n += 1
    return items[:n], items[n:]


def has_comp(target):
    """True when the object's stack needs the compositor (a layer: it contains a comp effect; a group: not empty)."""
    o = _obj(target)
    rows = stack(o)
    return bool(_split(rows, core._is_group(o))[1])


def _clear_props(o, keep_json=False):
    paths = []
    for k in list(o.keys()):
        if k.startswith('k2d_bake_'):         # baked-frame records of the old stack (see blender2dkits.bake)
            del o[k]
        elif k.startswith(PROP + '_'):
            paths.append(f'["{k}"]')
            del o[k]
    if paths:
        core._remove_fcurves(o, paths)
        if 'k2d_anim_curves' in o:
            data = json.loads(o['k2d_anim_curves'])
            for pth in paths:
                data.pop(pth, None)
            o['k2d_anim_curves'] = json.dumps(data)
    if not keep_json and PROP in o:
        del o[PROP]


def _write(o, i, eff):
    types = {p.name: p.type for p in spec(eff.id).params}
    for k, v in eff.params.items():
        if types.get(k) == 'data':
            o[_pname(i, k)] = json.dumps(_listify(v))
        else:
            o[_pname(i, k)] = list(v) if isinstance(v, tuple) else v


def _norm(effects):
    out = []
    for e in effects or ():
        if not isinstance(e, Effect):
            raise ValueError(f'expected an fx.Effect (e.g. fx.saturate(1.2)), got {e!r}')
        s = spec(e.id)
        out.append(s.from_params(e.params))      # validates again (the Effect may have been edited by hand)
    return out


def set(target, effects):                    # noqa: A001 - public API name
    """Replace the whole stack of a layer or group (`[]` clears it); old parameter props and their keys are removed."""
    o = _obj(target)
    effs = _norm(effects)
    _clear_props(o)
    if effs:
        o[PROP] = json.dumps([{'id': e.id, 'params': e.params} for e in effs])
        for i, e in enumerate(effs):
            _write(o, i, e)
    ensure_material(o)
    return of(o)


def add(target, effect):
    """Append one effect (or a list of effects) to the stack; existing effects and their keys are untouched."""
    o = _obj(target)
    new = _norm(effect if isinstance(effect, (list, tuple)) else [effect])
    rows = _rows_of(o)
    for e in new:
        _write(o, len(rows), e)
        rows.append({'id': e.id, 'params': e.params})
    o[PROP] = json.dumps(rows)
    ensure_material(o)
    return of(o)


def of(target):
    """Handles of the stack in order."""
    o = _obj(target)
    return [Handle(o, i) for i in range(len(_rows_of(o)))]


class Handle:
    """One effect of an object's stack: `.id`, `.stage`, `.params` (current values), `.key(...)`, `.ease(...)`."""

    def __init__(self, obj, index):
        self.obj, self.index = obj, index

    @property
    def id(self):
        return _rows_of(self.obj)[self.index]['id']

    @property
    def stage(self):
        return spec(self.id).stage

    @property
    def params(self):
        return stack(self.obj)[self.index]['params']

    def prop(self, param):
        """Name of the custom property that holds `param` (keys live on it)."""
        if param not in self.params:
            raise ValueError(f'fx.{self.id} has no parameter {param!r} (parameters: {list(self.params)})')
        return _pname(self.index, param)

    def key(self, param, value, frame, curve=None):
        """Keyframe `param` (hard cut by default).

        `curve` is the easing of the segment that STARTS at this key, like `anim.key_*` and `Mask.key` (CSS keyframes rule): a
        name, a (x1, y1, x2, y2) tuple or 'cubic-bezier(...)', see `anim.parse_curve`. None = hard cut (this key's value holds
        until the next key). So an eased ramp is ``key("amount", 0, 1, curve="ease-out")`` then ``key("amount", 1, 20)``; the
        curve of the last key has no effect. Curves are stored per segment on the key where it starts (`k2d_anim_curves`)."""
        from . import anim
        s = spec(self.id)
        pm = next((p for p in s.params if p.name == param), None)
        if pm is None:
            raise ValueError(f'fx.{self.id} has no parameter {param!r} (parameters: {[p.name for p in s.params]})')
        if not pm.keyable:
            raise ValueError(f'fx.{self.id}.{param} is static and cannot be keyed (change it with fx.set)')
        v = s.check(param, value)
        c = anim.parse_curve(curve) if curve is not None else None
        o, name = self.obj, self.prop(param)
        path = f'["{name}"]'
        core._key_prop(o, name, v, frame, 'CONSTANT')
        fk = anim._fkey
        rec = dict(anim._stored(o, path))
        if c is not None:
            rec[fk(frame)] = c
        else:
            rec.setdefault(fk(frame), 'step')
        for f in sorted(_key_frames(o, name)):
            rec.setdefault(fk(f), 'step')
        data = json.loads(o.get(anim._STORE, '{}'))
        data[path] = {k: (v2 if isinstance(v2, str) else list(v2)) for k, v2 in rec.items()}
        o[anim._STORE] = json.dumps(data)
        anim._rebuild(o, path)
        return self

    def ease(self, param, keys, curve='ease-out'):
        """Key `param` through ``[(frame, value), ...]`` with one easing per segment (`curve` a single curve or a list
        with one per segment), like `anim.ease`."""
        keys = sorted(keys, key=lambda k: k[0])
        n = len(keys) - 1
        if n < 1:
            raise ValueError('ease needs at least two keys')
        curves = list(curve) if isinstance(curve, list) else [curve] * n
        if len(curves) != n:
            raise ValueError('one curve per segment expected')
        for i, (f, v) in enumerate(keys):
            self.key(param, v, f, curve=curves[i] if i < n else None)
        return self

    def clear_keys(self, param):
        """Remove the keys of `param` (the property keeps its current value)."""
        name = self.prop(param)
        value = self.obj[name]
        core._remove_fcurves(self.obj, (f'["{name}"]',))
        self.obj[name] = value
        if 'k2d_anim_curves' in self.obj:
            data = json.loads(self.obj['k2d_anim_curves'])
            data.pop(f'["{name}"]', None)
            self.obj['k2d_anim_curves'] = json.dumps(data)
        return self

    def __repr__(self):
        return f'<fx {self.id} {self.params}>'


def _key_frames(o, prop):
    ad = o.animation_data
    if not (ad and ad.action):
        return []
    path = f'["{prop}"]'
    return [float(kp.co[0]) for fc in core._fcurves(ad.action) if fc.data_path == path for kp in fc.keyframe_points]


# ---------------------------------------------------------------- material segment (leading shader effects)

def _material(obj):
    mats = getattr(getattr(obj, 'data', None), 'materials', None)
    return mats[0] if mats else None


def _emission(tree):
    return next((n for n in tree.nodes if n.bl_idname == 'ShaderNodeEmission'), None)


def source_sockets(mat):
    """(colour, alpha) INPUT sockets that hold a material's source values: Emission colour and Opacity alpha, or, when an
    fx segment exists, the inputs of its scaffold nodes. Layer modules that edit a material's colour / alpha in place
    (text) must write there."""
    tree = mat.node_tree
    sc = {n.get(_ROLE): n for n in tree.nodes if n.get(_ROLE) in ('in_c', 'in_a')}
    if sc:
        return sc['in_c'].inputs[1], sc['in_a'].inputs[0]
    return _emission(tree).inputs[0], tree.nodes['Opacity'].inputs[0]


def _remove_nodes(tree, nodes):
    ad = tree.animation_data
    if ad:
        names = {n.name for n in nodes}
        for fc in list(ad.drivers):
            if any(fc.data_path.startswith(f'nodes["{nm}"]') for nm in names):
                ad.drivers.remove(fc)
    for n in nodes:
        tree.nodes.remove(n)


def _tagged(tree, role=None):
    return [n for n in tree.nodes if _ROLE in n and (role is None or n[_ROLE] == role)]


def _scaffold(tree):
    return {n[_ROLE]: n for n in tree.nodes if n.get(_ROLE) in ('in_c', 'in_a', 'out_c', 'out_a')}


def _install_scaffold(tree):
    """Pass-through nodes at both ends of the segment: colour (Mix, factor 0) and alpha (Math ADD 0). The input end takes
    over whatever fed the Emission colour / Opacity alpha (a link or a value); the output end feeds them."""
    emit, opa = _emission(tree), tree.nodes['Opacity']
    g = core.Graph(tree)
    for role, sock, is_color in (('c', emit.inputs[0], True), ('a', opa.inputs[0], False)):
        if is_color:
            n_in, n_out = g.node('ShaderNodeMixRGB', 'fx in'), g.node('ShaderNodeMixRGB', 'fx out')
            for n in (n_in, n_out):
                n.blend_type = 'MIX'
                n.inputs[0].default_value = 0.0
            dst_in, src_out, dst_out = n_in.inputs[1], n_in.outputs[0], n_out.inputs[1]
            val_out = n_out.outputs[0]
        else:
            n_in, n_out = g.node('ShaderNodeMath', 'fx in'), g.node('ShaderNodeMath', 'fx out')
            for n in (n_in, n_out):
                n.operation = 'ADD'
                n.inputs[1].default_value = 0.0
            dst_in, src_out, dst_out = n_in.inputs[0], n_in.outputs[0], n_out.inputs[0]
            val_out = n_out.outputs[0]
        if sock.links:
            tree.links.new(sock.links[0].from_socket, dst_in)
        else:
            dst_in.default_value = sock.default_value
        tree.links.new(src_out, dst_out)
        tree.links.new(val_out, sock)
        n_in[_ROLE], n_out[_ROLE] = f'in_{role}', f'out_{role}'


def _remove_scaffold(tree):
    sc = _scaffold(tree)
    if not sc:
        return
    for role, (nin, nout) in {'c': (sc['in_c'], sc['out_c']), 'a': (sc['in_a'], sc['out_a'])}.items():
        src = nin.inputs[1 if role == 'c' else 0]
        for lk in list(nout.outputs[0].links):
            if src.links:
                tree.links.new(src.links[0].from_socket, lk.to_socket)
            else:
                lk.to_socket.default_value = src.default_value
    _remove_nodes(tree, list(sc.values()))


def _mat_param(g, obj, i, eid, p):
    """Float socket carrying the custom property of parameter p, always driven (Single Property driver)."""
    prop = _pname(i, p.name)
    if p.type == 'color':                  # static: baked into the material as numbers (a change goes through fx.set)
        return tuple(float(x) for x in obj.get(prop, p.initial()))
    if p.type == 'data':
        return _data_of(obj, prop, p.initial())
    n = g.node('ShaderNodeMath', f'{eid}.{p.name}')
    n.operation = 'ADD'
    n.inputs[0].default_value = float(obj.get(prop, p.initial()))
    n.inputs[1].default_value = 0.0
    core._drive(n.inputs[0], obj, prop)
    return n.outputs[0]


def ensure_material(target):
    """(Re)build the layer's material segment from its stack: remove the tagged nodes and drivers, then build the
    leading run of shader effects between the source and the Opacity node. Idempotent. Called by `set` / `add`, by the text
    module after an engine switch, and by `finalize` when the material does not match the stack. No-op for groups."""
    o = _obj(target)
    if core._is_group(o):
        return
    rows = stack(o)
    lead, _ = _split(rows, False)
    mat = _material(o)
    if mat is None:
        if lead:
            raise ValueError(f'{o.name!r} has no material to build shader effects in')
        return
    tree = mat.node_tree
    _remove_nodes(tree, [n for n in tree.nodes if n.get(_ROLE) == 'fx'])
    if not lead:
        _remove_scaffold(tree)
        return
    if 'Opacity' not in tree.nodes or _emission(tree) is None:
        raise ValueError(f'{o.name!r}: the material is not a core layer material (needs Emission and an Opacity node)')
    if not _scaffold(tree):
        _install_scaffold(tree)
    sc = _scaffold(tree)
    g = core.Graph(tree)
    px = (*g.split_color(sc['in_c'].outputs[0]), sc['in_a'].outputs[0])
    for i, row in lead:
        s = spec(row['id'])
        before = {*tree.nodes}
        p = {q.name: _mat_param(g, o, i, s.id, q) for q in s.params}
        px = s.builder(_M(g), px, p)
        for n in {*tree.nodes} - before:
            n[_ROLE], n[_IDX] = 'fx', i
    r, gg, b, a = px
    c = g.join_color(r, gg, b)
    c.node[_ROLE], c.node[_IDX] = 'fx', lead[-1][0]
    tree.links.new(c, sc['out_c'].inputs[1])
    tree.links.new(a, sc['out_a'].inputs[0])
    g.arrange()


def material_in_sync(obj):
    """True when the material holds exactly the segment the stack asks for (used by `finalize`)."""
    o = _obj(obj)
    lead, _ = _split(stack(o), False)
    mat = _material(o)
    if mat is None:
        return not lead
    have = {n.get(_IDX) for n in mat.node_tree.nodes if n.get(_ROLE) == 'fx'}
    return have == {i for i, _ in lead}


# ---------------------------------------------------------------- compositor segment

class _Ctx:
    """Passed to comp-stage builders: `ctx.width`, `ctx.height` (frame px) and `ctx.image(name)`."""

    def __init__(self, width, height, g=None):
        self.width, self.height, self._g = width, height, g

    def image(self, name, frame=False):
        """The bpy image `name` (e.g. from `core.data_image`) as an Image node's colour socket in the compositor graph.
        Raw values, nothing is converted; the image is at its own size with its bottom-left pixel at the compositor's
        origin. `frame=True` stretches it (nearest) to the frame size when it is not that size already. A missing image
        raises ValueError naming it. Each call adds a node; call once per image per effect."""
        img = bpy.data.images.get(name)
        if img is None:
            raise ValueError(f'ctx.image: image {name!r} is not in this .blend')
        g = self._g
        n = g.node('CompositorNodeImage', f'Data: {name}')
        n.image = img
        out = n.outputs[0]
        if frame and tuple(img.size) != (self.width, self.height):
            sc = g.node('CompositorNodeScale', 'Data to frame size')
            sc.inputs['Type'].default_value = 'Absolute'
            sc.inputs['X'].default_value, sc.inputs['Y'].default_value = float(self.width), float(self.height)
            sc.inputs['Interpolation'].default_value = 'Nearest'
            core.put(g.tree, sc.inputs[0], out)
            out = sc.outputs[0]
        return out


def _comp_param(g, obj, i, eid, p):
    prop = _pname(i, p.name)
    v = obj.get(prop, p.initial())
    if p.type == 'color':
        return tuple(float(x) for x in v)
    if p.type == 'data':
        return _data_of(obj, prop, p.initial())
    if p.keyable and core._prop_animated(obj, prop):
        return core._prop_socket(g, obj, prop, f'{eid}.{p.name}')
    return int(v) if p.type == 'int' else float(v)


def shader_run(g, img, steps):
    """Run shader-stage builders in the compositor on `img` (premultiplied RGBA socket); returns the new premultiplied socket.
    `steps` = ``[(builder, params), ...]`` (a 'shader' effect's ``spec.builder`` and its parameter dict). The run is wrapped
    in un-premultiply ... premultiply, so the builders see the straight colour and the alpha, exactly as in a material. This is
    what `apply_comp` does for a run of shader effects between comp effects; `forge.chain` uses it for mixed chains."""
    straight = _straight(g, img, 'fx straight')
    m = _M(g)
    px = tuple(m('ADD', c, 0.0, clamp=True) for c in g.split_color(straight))
    for builder, params in steps:
        px = builder(m, px, params)
    return _premul(g, g.join_color(*px), 'fx premultiply')


def apply_comp(g, img, target, width, height, upto=None):
    """Run the compositor part of the object's stack on `img` (premultiplied RGBA socket); returns the new socket.
    Called by `core.finalize` before the legacy blur / soft / pixelate. `upto`: only the effects with an index below it
    (used by `bake` to tap the picture an effect receives). A 'bake' effect becomes the image sequence of its baked frames."""
    o = _obj(target)
    is_group = core._is_group(o)
    _, rest = _split(stack(o), is_group)
    if upto is not None:
        rest = [(i, r) for i, r in rest if i < upto]
    if not rest:
        return img
    ctx = _Ctx(width, height, g)
    run = []

    def flush(img):
        if not run:
            return img
        steps = []
        for i, row in run:
            s = spec(row['id'])
            steps.append((s.builder, {q.name: _comp_param(g, o, i, s.id, q) for q in s.params}))
        run.clear()
        return shader_run(g, img, steps)

    for i, row in rest:
        s = spec(row['id'])
        if s.stage == 'shader':
            run.append((i, row))
            continue
        img = flush(img)
        if s.stage == 'bake':
            from . import bake
            img = bake.baked_socket(g, o, i, s.id)
            continue
        img = s.builder(g, img, {q.name: _comp_param(g, o, i, s.id, q) for q in s.params}, ctx)
    return flush(img)


# ---------------------------------------------------------------- building new effects out of old ones (see forge.py)

def _composition(name):
    if name in _COMPOSITION:
        return _COMPOSITION[name]
    # Only an explicit composition call may load the optional, fixed in-package adapter.
    import importlib
    try:
        adapter = importlib.import_module('.forge', __package__)
    except ModuleNotFoundError as exc:
        if exc.name != f'{__package__}.forge':
            raise
        raise ValueError(f'fx.{name} requires the optional blender2dkits.forge extension. '
                         'Install it or call fx.register_composition first.') from None
    return adapter._install_composition()[name]


def derive(base, new_id, **kw):
    """A new effect made from registry effect `base`: other defaults, some parameters frozen, extra parameters, a wrapper around
    the base builder. Returns the new constructor (``fx.local.<name>``). Arguments and the rules: `blender2dkits.forge.derive`."""
    return _composition('derive')(base, new_id, _globals=sys._getframe(1).f_globals, **kw)


def chain(new_id, steps, **kw):
    """A new effect that runs `steps` (a list of `fx.Effect`, e.g. ``[fx.ink_bleed(bleed_radius=6), fx.scan_jitter(amount=8)]``)
    one after the other, with chosen parameters exposed (and keyable) under new names. Returns the new constructor. Arguments and
    the rules: `blender2dkits.forge.chain`."""
    return _composition('chain')(new_id, steps, _globals=sys._getframe(1).f_globals, **kw)


def part(effect, *args, **kw):
    """A registry effect as a callable building block for your own builder: ``fx.part('ink_bleed', bleed_radius=3)(g, img, ctx)``
    returns the output socket, with every parameter you did not give filled with the default (numbers and sockets both work).
    Arguments and the rules: `blender2dkits.forge.part`."""
    return _composition('part')(effect, *args, **kw)
