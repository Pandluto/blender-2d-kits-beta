"""blender2dkits.forge - make your own effects out of the toolkit's effects: derive, chain, reuse a part, keep them in the project.

    from blender2dkits import fx, forge

    forge.use(PROJECT_DIR)                           # <PROJECT_DIR>/k2d_local/*.py are the project's own effect packs (loaded now)

    # inside k2d_local/ink_glitch.py (PLUGIN = {...} on top, see docs/reference/extensions/forge.md):
    fx.chain('ink_glitch',                           # -> id 'local.ink_glitch', fx.local.ink_glitch(...)
             [fx.ink_bleed(bleed_radius=6), fx.scan_jitter(amount=8, chromatic=0)],
             expose={'radius': '0.bleed_radius', 'shake': '1.amount'})        # two keyable knobs
    fx.derive('ink_bleed', 'soft_ink', defaults={'bleed_opacity': 0.2}, lock={'wicking': 0.0})   # other defaults, frozen parameters
    fx.part('roughen_edges', border=3)(g, img, ctx)  # a registered effect as a building block inside your own builder

    python -m blender2dkits.forge new ink_glitch --from photomosh    # scaffold a pack that starts as a copy of a built-in effect

What it adds to `fx.register` / `plugins`
-----------------------------------------
* **Namespaced effect ids** ``'local.<name>'``: never clash with a built-in effect id; ``fx.local.<name>(...)``. `derive`, `chain`
  and `effect` put new effects under ``local.`` unless told otherwise.
* **`derive(base, new_id, defaults=, lock=, add=, wrap=)`**: the base effect with other defaults, some parameters frozen (hidden),
  extra parameters, and a wrapper that can run the base on another picture, mix it, or replace parts of it.
* **`chain(new_id, steps, expose=)`**: several effects (node stages and numpy ones alike, as long as they are not mixed) as ONE
  effect: one row in the stack, one set of keyable parameters, whose names you choose.
* **`part(effect_or_id, ...)`**: the stable way to call another effect's builder from your own builder (no private `_xxx_fx`
  functions, no hand-written full parameter dicts).
* **`comp_group(name, params, build)`**: a project-local compositor node group whose version follows the source of `build`, so editing
  the formula rebuilds the group instead of reusing a stale copy in an old .blend.
* **Project folder** ``<project>/k2d_local/``: each ``.py`` is a plugin (`docs/reference/extensions/plugins.md`); `use(project)` loads them, a saved .blend
  finds the folder again from where the .blend lies (no environment variable, the project may be moved), `requires` in ``PLUGIN`` orders
  packs that derive from each other.
* **Scaffold** (`new`, command line without Blender): a pack file plus a smoke test, as a blank stage template, as a ``derive`` / ``chain``
  stub, or as a copy of an existing effect's registration and builder with the helpers it needs imported.
* **`smoke(effect_id)`**: the standard checks of a project effect: it registers under a namespace and has an owner, renders twice
  identically, keyed = unkeyed at the same values, readback sees it, and a fresh Blender restores it from the saved .blend.

Everything here is plain Python over `fx` and `plugins`; the module imports nothing from Blender until a function needs it, so
``python -m blender2dkits.forge new|list|show`` works with any system Python.
"""
from __future__ import annotations

import ast
import builtins
import dataclasses
import inspect
import keyword
import os
import re
import sys
import textwrap
import warnings
from pathlib import Path

NS = 'local'
FOLDER = 'k2d_local'
NL = chr(10)
PKG_DIR = Path(__file__).resolve().parents[2]

__all__ = ['NS', 'FOLDER', 'use', 'roots', 'load_all', 'effect', 'derive', 'chain', 'part', 'Part', 'comp_group', 'use_group',
           'source', 'new', 'smoke']


# ---------------------------------------------------------------- the project folder

_ROOTS: list = []


def _registered_roots():
    return [r for r in _ROOTS if r.is_dir()]


def _install_composition():
    """Bind the optional implementation only when the Blender runtime requests it."""
    from . import fx
    return fx.register_composition(derive=derive, chain=chain, part=part)


def use(project=None, folder=FOLDER, load=True):
    """Register ``<project>/k2d_local`` (made when missing) as this session's local effect folder and, with `load`, load every pack in it.

    `project`: the project folder (default the current directory); a folder that is itself called ``k2d_local`` is taken as is.
    Returns the folder. Call it at the top of a script (or the first line of a test). A saved .blend does not need it: the scene
    records its packs and `plugins.ensure` can locate them again. Automatic loading also needs source and digest approval."""
    p = Path(project or os.getcwd()).expanduser().resolve()
    root = p if p.name == folder else p / folder
    root.mkdir(parents=True, exist_ok=True)
    if load or 'bpy' in sys.modules:
        from . import plugins
        plugins.register_search_path_provider(_registered_roots)
        added = False

        def commit():
            nonlocal added
            if root not in _ROOTS:
                _ROOTS.append(root)
                added = True

        def rollback():
            if added:
                _ROOTS.remove(root)

        plugins.stage_registration(commit, rollback)
    elif root not in _ROOTS:
        _ROOTS.append(root)
    if load:
        load_all(root)
    return root


def roots():
    """The local effect folders in effect now: those registered with `use`, then ``k2d_local`` next to the open .blend file (the
    folder the file lies in, or one of its 4 nearest parents; a .blend inside ``k2d_local`` itself counts too). Only folders that
    exist. `plugins.search_path` appends these to ``$BLENDER2DKITS_PLUGIN_PATH``, so a reopened scene finds its packs wherever
    the project folder has been moved to."""
    out = _registered_roots()
    if 'bpy' in sys.modules:
        from . import plugins
        out.extend(p for p in plugins._blend_roots() if p not in out)
    return out


def _pack_files(root):
    """Pack modules in a folder: ``*.py`` and ``*/__init__.py`` that have a literal PLUGIN dict (test_*.py, helpers and folders
    without one are left alone)."""
    from . import plugins
    out = []
    for child in sorted(Path(root).iterdir()):
        if child.is_dir() and (child / '__init__.py').is_file():
            f = child / '__init__.py'
        elif child.is_file() and child.suffix == '.py' and not child.stem.startswith(('_', 'test_')):
            f = child
        else:
            continue
        meta = plugins._static_meta(f)
        if isinstance(meta, dict) and isinstance(meta.get('id'), str):
            out.append((child, meta))
    return out


def load_all(root=None):
    """Load every pack of the folder `root` (default: every folder of `roots()`); returns the `plugins.Plugin` list. A pack
    that fails raises `plugins.PluginError` naming it; packs listed in ``PLUGIN['requires']`` load first."""
    from . import plugins
    out = []
    for r in ([Path(root)] if root else roots()):
        for child, meta in _pack_files(r):
            out.append(plugins.load(child))
    return out


# ---------------------------------------------------------------- registering with an owner

def full_id(name, ns=NS):
    """``'ink_glitch'`` -> ``'local.ink_glitch'``; an id with a dot is kept; ``ns=''`` keeps a bare id."""
    name = str(name)
    return name if ('.' in name or not ns) else f'{ns}.{name}'


def _register(eid, stage, params, doc, factory, builder, frame_dependent, version, plugin, globs):
    from . import fx, plugins
    p = plugins._plugin_of(plugin, globs)
    if p is None:
        warnings.warn(f'forge: effect {eid!r} is not defined inside a plugin pack (a module with a PLUGIN dict, e.g. '
                      f'k2d_local/<name>.py), so a saved .blend cannot restore it: move the definition into a pack '
                      f'(python -m blender2dkits.forge new <name>)', plugins.PluginWarning, stacklevel=4)
        fx.register(eid, stage, params, doc, factory, frame_dependent=frame_dependent, version=version)(builder)
    else:
        plugins.register_effect(eid, stage, params, doc, factory, plugin=p, frame_dependent=frame_dependent, version=version)(builder)


def _ctor(eid):
    from . import fx
    if '.' not in eid:
        return getattr(fx, eid)
    ns, _, short = eid.partition('.')
    return getattr(getattr(fx, ns), short)


def effect(name, stage, params=(), doc='', factory=None, *, ns=NS, frame_dependent=True, version=0, plugin=None):
    """Decorator: `fx.register` for an effect of this project, id ``'<ns>.<name>'`` (default ``local.``), attributed to the
    plugin pack it is written in (so the scene records it and a reopened .blend loads the pack again). Same builder signatures and
    arguments as `fx.register` (docs/reference/effects_2d/fx.md). Outside a pack it still registers but warns that a saved .blend cannot restore it."""
    eid = full_id(name, ns)

    def deco(fn):
        _register(eid, stage, params, doc, factory, fn, frame_dependent, version, plugin, getattr(fn, '__globals__', {}))
        return fn
    return deco


# ---------------------------------------------------------------- part: a registered effect as a building block

def _is_socket(v):
    import bpy
    return isinstance(v, bpy.types.NodeSocket)


class Part:
    """A registry effect with some parameters fixed, callable inside another effect's builder. Made by `part`.

    comp effect   ``part(g, img[, ctx], **override)``  -> output socket (premultiplied RGBA, like a stack effect)
    shader effect ``part(m, px, **override)``          -> the new ``(r, g, b, a)``  (`m` = the builder's math helper or a Graph)
    bake effect   ``part(frame_rgba[, ctx], **override)`` -> the result array
    `override`: parameters by name, a number (checked against the range) or a float socket; any parameter not given is the value
    fixed in `part(...)`, else the effect's default. ``.params`` lists the values now fixed."""

    def __init__(self, eff):
        from . import fx
        self.effect = eff
        self.spec = fx.spec(eff.id)

    @property
    def id(self):
        return self.spec.id

    @property
    def stage(self):
        return self.spec.stage

    @property
    def params(self):
        return dict(self.effect.params)

    def _merge(self, over):
        q = dict(self.effect.params)
        for k, v in over.items():
            if k not in q:
                raise ValueError(f'fx.{self.id} has no parameter {k!r} (parameters: {list(q)})')
            q[k] = v if _is_socket(v) else self.spec.check(k, v)
        return q

    def __call__(self, *args, **over):
        from . import fx
        s, q = self.spec, self._merge(over)
        if s.stage == 'comp':
            if len(args) not in (2, 3):
                raise TypeError(f'part {s.id!r} (comp): call it as part(g, img[, ctx], **params)')
            g, img = args[:2]
            ctx = args[2] if len(args) == 3 else _scene_ctx(g)
            return s.builder(g, img, q, ctx)
        if s.stage == 'shader':
            if len(args) != 2:
                raise TypeError(f'part {s.id!r} (shader): call it as part(m, px, **params)')
            m, px = args
            if hasattr(m, 'op') and not callable(m):             # a core.Graph: wrap it as the math helper
                m = fx._M(m)
            return s.builder(m, px, q)
        if len(args) not in (1, 2):
            raise TypeError(f'part {s.id!r} (bake): call it as part(frame_rgba[, ctx], **params)')
        from . import bake
        frame = args[0]
        ctx = args[1] if len(args) == 2 else bake.BakeContext(1, frame.shape[1], frame.shape[0])
        return s.builder(frame, q, ctx)

    def __repr__(self):
        return f'<forge.Part {self.id} ({self.stage}) {self.effect.params}>'


def _scene_ctx(g):
    import bpy
    from . import fx
    r = bpy.context.scene.render
    return fx._Ctx(r.resolution_x, r.resolution_y, g)


def part(effect, *args, **kw):
    """A registry effect as a building block. `effect`: an id (``'ink_bleed'``) or an `fx.Effect`; `args` / `kw` are the arguments of
    its constructor (``part('scan_jitter', amount=8, chromatic=0)``, validated now). Returns a `Part`:

        def build(g, img, p, ctx):
            fringe = part('chromatic_aberration', angle=0)(g, img, ctx, amount=p['spread'])   # `p['spread']` may be a keyed socket
            return part('glow', blur=6, mode='add')(g, fringe, ctx)

    Everything the effect's own constructor does (names for menus, presets) applies to `args` / `kw`; per-call overrides are raw
    parameter values."""
    from . import fx
    if isinstance(effect, fx.Effect):
        if args or kw:
            raise ValueError('part(Effect) takes no further arguments')
        return Part(effect)
    return Part(fx.make(effect, *args, **kw))


# ---------------------------------------------------------------- derive

def _caller_globals(depth=2):
    return sys._getframe(depth).f_globals


def _derived_factory(eid, bspec, new_names, add_names, lock_vals, def_vals):
    """The constructor of a derived effect: the base effect's own constructor (menus, presets, aliases) when it has one, with the
    new defaults forwarded to it, frozen parameters refused, and the result cut down to the derived parameters."""
    bf = bspec.factory
    own_order = [n for n in new_names if n not in add_names]
    explicit = set()
    if bf is not None:
        explicit = {n for n, q in inspect.signature(bf).parameters.items()
                    if q.kind in (inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.KEYWORD_ONLY)}

    def factory(*args, **kw):
        own = {k: kw.pop(k) for k in list(kw) if k in add_names}
        for k in kw:
            if k in lock_vals:
                raise ValueError(f'fx.{eid}: {k} is frozen at {lock_vals[k]!r} (derived from fx.{bspec.id}); '
                                 f'unfreeze it in the derive() call to change it')
            if k not in new_names and k not in explicit:
                raise ValueError(f'fx.{eid} has no parameter {k!r} (parameters: {list(new_names)})')
        if bf is None:
            if len(args) > len(own_order):
                raise ValueError(f'fx.{eid} takes at most {len(own_order)} arguments ({own_order})')
            vals = dict(zip(own_order, args))
            for k, v in kw.items():
                if k in vals:
                    raise ValueError(f'fx.{eid}: {k} given twice')
                vals[k] = v
        else:
            pre = {k: v for k, v in def_vals.items() if k not in kw and k in explicit}      # new defaults the factory takes by name
            vals = dict(bf(*args, **{**pre, **kw}))
            rest = [k for k in def_vals if k not in pre and k not in kw]                    # ... and the ones it fills in itself
            if rest:
                try:
                    ref = dict(bf())
                except Exception:                                                           # noqa: BLE001 - needs arguments
                    ref = {}
                for k in rest:
                    if k in vals and k in ref and vals[k] == ref[k]:
                        vals[k] = def_vals[k]
            vals = {k: v for k, v in vals.items() if k in new_names}
        vals.update(own)
        return vals
    return factory


def derive(base, new_id, *, defaults=None, lock=None, add=(), wrap=None, doc=None, ns=NS, frame_dependent=None, version=None,
           plugin=None, _globals=None):
    """A new effect made from the registry effect `base` (also exposed as `fx.derive`). Returns the new constructor
    (``fx.local.<name>``); its id is ``'<ns>.<new_id>'`` unless `new_id` already has a dot.

    defaults  {param: value}  other defaults (validated like a call; the base effect's presets lose to them).
    lock      {param: value}  parameters frozen at a value and removed from the new effect (it no longer takes or keys them).
    add       [fx.Param(...)] extra parameters; the builder sees them in `p`, the base builder never does.
    wrap      fn(base, *args)  a wrapper round the base builder, with the same arguments as the stage's builder after `base`:
                comp ``wrap(base, g, img, p, ctx)``, shader ``wrap(base, m, px, p)``, bake ``wrap(base, frame_rgba, p, ctx)``.
                ``base()`` runs the base effect on the same input with the derived parameters; ``base(other_input)`` runs it on
                another picture; ``base(other_input, name=value, ...)`` replaces base parameters (numbers or sockets; a derived
                `add` parameter feeds one that way). Without `wrap` the new effect is the base effect as it stands.
    doc, frame_dependent, version  as `fx.register`; the defaults are the base effect's (frame_dependent True when `wrap` is given).

    The stage, the parameter types, ranges and keyability are the base effect's. A bake effect's cache key includes the base builder,
    the frozen values and the source of `wrap`, so a change to any of them rebuilds the baked frames; state a `wrap` uses but cannot be
    seen in its source (a constant it reads from another module) in a parameter, or raise `version`.

    Call it at the top level of a pack module (a file with ``PLUGIN = {...}``), so the scene records the pack and a reopened .blend
    loads it again; elsewhere it works for this session and warns."""
    from . import fx
    bspec = fx.spec(base)
    eid = full_id(new_id, ns)
    names = [p.name for p in bspec.params]
    defaults, lock = dict(defaults or {}), dict(lock or {})
    for what, d in (('defaults', defaults), ('lock', lock)):
        for k in d:
            if k not in names:
                raise ValueError(f'derive({base!r}): {what} names {k!r}, which is not a parameter of fx.{base} (parameters: {names})')
    clash = sorted(set(defaults) & set(lock))
    if clash:
        raise ValueError(f'derive({base!r}): {clash} are both in defaults and lock; a frozen parameter has no default')
    lock_vals = {k: bspec.check(k, v) for k, v in lock.items()}
    def_vals = {k: bspec.check(k, v) for k, v in defaults.items()}
    extra = [p if isinstance(p, fx.Param) else fx.Param(*p) for p in add]
    for p in extra:
        if p.name in names:
            raise ValueError(f'derive({base!r}): add= parameter {p.name!r} already exists in fx.{base}; use defaults= to change its default')
    new_params = []
    for p in bspec.params:
        if p.name in lock_vals:
            continue
        new_params.append(dataclasses.replace(p, default=def_vals[p.name], default_fn=None) if p.name in def_vals
                          else dataclasses.replace(p))
    new_params += [dataclasses.replace(p) for p in extra]
    new_names = [p.name for p in new_params]
    base_builder, stage = bspec.builder, bspec.stage

    def base_p(p, over):
        q = {n: p[n] for n in names if n in p}
        q.update(lock_vals)
        q.update(over)
        return q

    if stage == 'comp':
        def builder(g, img, p, ctx):
            def run(src=None, **over):
                return base_builder(g, img if src is None else src, base_p(p, over), ctx)
            return run() if wrap is None else wrap(run, g, img, p, ctx)
    elif stage == 'shader':
        def builder(m, px, p):
            def run(src=None, **over):
                return base_builder(m, px if src is None else src, base_p(p, over))
            return run() if wrap is None else wrap(run, m, px, p)
    else:
        def builder(frame_rgba, p, ctx):
            def run(src=None, **over):
                return base_builder(frame_rgba if src is None else src, base_p(p, over), ctx)
            return run() if wrap is None else wrap(run, frame_rgba, p, ctx)
    builder.__name__ = f'_derived_{eid.replace(".", "_")}'
    builder.k2d_code_parts = (base_builder, repr(sorted(lock_vals.items())), wrap if wrap is not None else '')
    notes = []
    if lock_vals:
        notes.append('frozen: ' + ', '.join(f'{k}={v!r}' for k, v in lock_vals.items()))
    if def_vals:
        notes.append('new defaults: ' + ', '.join(f'{k}={v!r}' for k, v in def_vals.items()))
    text = doc or (f'{bspec.doc}  [derived from fx.{bspec.id}' + (f' ({"; ".join(notes)})' if notes else '') + ']')
    factory = _derived_factory(eid, bspec, new_names, {p.name for p in extra}, lock_vals, def_vals)
    fd = bspec.frame_dependent or wrap is not None if frame_dependent is None else frame_dependent
    _register(eid, stage, new_params, text, factory, builder, fd, bspec.version if version is None else version, plugin,
              _globals if _globals is not None else _caller_globals())
    return _ctor(eid)


# ---------------------------------------------------------------- chain

def _parse_target(t, effs, new_id):
    """'N.param' / 'effect_id.param' / (N, 'param') -> (step index, param name)."""
    if isinstance(t, (tuple, list)) and len(t) == 2:
        key, pn = t
    elif isinstance(t, str) and '.' in t:
        key, _, pn = t.rpartition('.')
    else:
        raise ValueError(f'chain({new_id!r}): an expose target is "<step>.<param>" (step = its position or its effect id), got {t!r}')
    if isinstance(key, int) or (isinstance(key, str) and key.isdigit()):
        j = int(key)
        if not 0 <= j < len(effs):
            raise ValueError(f'chain({new_id!r}): there is no step {j} (steps: {[e.id for e in effs]})')
    else:
        hits = [i for i, e in enumerate(effs) if e.id == key]
        if len(hits) != 1:
            raise ValueError(f'chain({new_id!r}): step {key!r} matches {len(hits)} steps; use the position (0, 1, ...) instead')
        j = hits[0]
    return j, pn


def chain(new_id, steps, *, expose=None, doc=None, ns=NS, version=0, plugin=None, _globals=None):
    """Several effects as one new effect (also exposed as `fx.chain`). Returns the new constructor (``fx.local.<name>``); its
    id is ``'<ns>.<new_id>'`` unless `new_id` already has a dot.

    steps   a list of `fx.Effect`, in execution order, e.g. ``[fx.ink_bleed(bleed_radius=6), fx.scan_jitter(amount=8, chromatic=0)]``.
            Every parameter you do not expose stays at the value the step has (the step's own defaults filled in).
    expose  {new name: target} the new effect's parameters; each is one knob of a step parameter (or several steps at once):
              {'radius': '0.bleed_radius',                      # step 0's bleed_radius; "<position>.<param>" or "<effect id>.<param>"
               'amount': ['1.amount', '0.bleed_opacity'],        # one knob drives both (the default comes from the first)
               'shake': {'to': '1.amount', 'default': 12, 'range': (0, 40), 'doc': 'band shift, px'}}   # overrides
            Unit, range, keyable and type come from the first target; a knob is keyable only if every target is. Its default is the
            first target's current value; while the knob is in use it replaces the step's own value for all its targets.
            Without `expose` the new effect has no parameters (a fixed composite).

    Stages. Node effects only (shader and comp, in any order): one comp effect (shader runs inside it get the straight-colour
    wrapper a stack gives them, `fx.shader_run`); all shader: a shader effect; all bake (numpy): one bake effect that runs the
    steps frame by frame (each step's result is rounded to 8 bits, as in a stack). Node and bake steps in one chain are refused: put
    them in the layer's stack in order (``effects=[fx.local.node_chain(), fx.my_numpy_fx(), ...]``), which handles the switch.

    The new effect is one row in the layer's stack (`fx.of(layer)[0].key('radius', ...)`, readback, save and reopen like any effect).
    Call it at the top level of a pack module so a reopened .blend loads the pack (see `derive`)."""
    from . import fx
    effs = list(steps)
    if not effs or not all(isinstance(e, fx.Effect) for e in effs):
        raise ValueError(f'chain({new_id!r}): steps must be a non-empty list of fx.Effect (e.g. fx.ink_bleed(bleed_radius=6)), got {steps!r}')
    specs = [fx.spec(e.id) for e in effs]
    stages = {s.stage for s in specs}
    if 'bake' in stages and stages != {'bake'}:
        raise ValueError(f'chain({new_id!r}): steps mix bake (numpy) and node effects ({[(s.id, s.stage) for s in specs]}); a chain is one '
                         f'stage. Put the node steps in one chain and list it next to the bake effect in the stack, in order')
    stage = 'bake' if stages == {'bake'} else 'comp' if 'comp' in stages else 'shader'
    eid = full_id(new_id, ns)
    new_params, targets = [], {}
    for name, spec_ in (expose or {}).items():
        opts = dict(spec_) if isinstance(spec_, dict) else {'to': spec_}
        unknown = set(opts) - {'to', 'default', 'range', 'unit', 'doc'}
        if unknown:
            raise ValueError(f'chain({new_id!r}): expose[{name!r}] has unknown keys {sorted(unknown)} (to, default, range, unit, doc)')
        to = opts.get('to')
        if to is None:
            raise ValueError(f'chain({new_id!r}): expose[{name!r}] needs a target ("to")')
        pair = isinstance(to, (tuple, list)) and len(to) == 2 and isinstance(to[1], str) and '.' not in to[1]             and not isinstance(to[0], (tuple, list))
        tl = [to] if isinstance(to, str) or pair else list(to)
        tl = [_parse_target(t, effs, new_id) for t in tl]
        for j, pn in tl:
            if pn not in effs[j].params:
                raise ValueError(f'chain({new_id!r}): step {j} ({effs[j].id}) has no parameter {pn!r} (parameters: {list(effs[j].params)})')
        bps = [next(p for p in specs[j].params if p.name == pn) for j, pn in tl]
        if len({p.type for p in bps}) != 1:
            raise ValueError(f'chain({new_id!r}): expose[{name!r}] joins parameters of different types ({[p.type for p in bps]})')
        j0, pn0 = tl[0]
        default = specs[j0].check(pn0, opts['default']) if 'default' in opts else effs[j0].params[pn0]
        for j, pn in tl[1:]:
            specs[j].check(pn, default)                       # the knob's value must be valid for every target
        changes = dict(name=name, default=default, default_fn=None, keyable=all(p.keyable for p in bps))
        if 'range' in opts:
            changes['range'] = tuple(opts['range'])
        for k in ('unit', 'doc'):
            if k in opts:
                changes[k] = opts[k]
        new_params.append(dataclasses.replace(bps[0], **changes))
        targets[name] = tl
    fixed = [dict(e.params) for e in effs]
    builders = [s.builder for s in specs]

    def step_params(i, p):
        q = dict(fixed[i])
        for name, tl in targets.items():
            for j, pn in tl:
                if j == i:
                    q[pn] = p[name]
        return q

    if stage == 'comp':
        def builder(g, img, p, ctx):
            run = []
            for i, s in enumerate(specs):
                if s.stage == 'shader':
                    run.append((builders[i], step_params(i, p)))
                    continue
                if run:
                    img, run = fx.shader_run(g, img, run), []
                img = builders[i](g, img, step_params(i, p), ctx)
            return fx.shader_run(g, img, run) if run else img
    elif stage == 'shader':
        def builder(m, px, p):
            for i in range(len(specs)):
                px = builders[i](m, px, step_params(i, p))
            return px
    else:
        def builder(frame_rgba, p, ctx):
            from . import bake
            cur = frame_rgba
            for i in range(len(specs)):
                out = builders[i](cur, step_params(i, p), ctx)
                cur = bake._to_rgba8(out, frame_rgba.shape[1], frame_rgba.shape[0], f'fx.{eid} step {i} ({specs[i].id})')
                cur = cur.astype('float32') / 255.0
            return cur
    builder.__name__ = f'_chain_{eid.replace(".", "_")}'
    builder.k2d_code_parts = (*builders, repr([(e.id, sorted(e.params.items())) for e in effs]), repr(sorted(targets.items())))
    text = doc or ('Chain: ' + ' > '.join(e.id for e in effs) + '.')
    fd = any(s.frame_dependent for s in specs) if stage == 'bake' else True
    _register(eid, stage, new_params, text, None, builder, fd, version, plugin, _globals if _globals is not None else _caller_globals())
    return _ctor(eid)


# ---------------------------------------------------------------- node groups of your own

def comp_group(name, params, build, *, version=None, ns=NS):
    """A compositor node group ``blender2dkits.<ns>.<name>`` (Image in, Image out, float parameters as group inputs, flagged
    like the toolkit's own so it also works as a strip modifier). Returns the group; add it to a compositor graph with
    `use_group`.

    params  ``[(socket name, default, min or None, max or None), ...]``
    build   ``build(g, img, inputs) -> output socket``: `g` a `core.Graph` on the group's tree, `img` the group's Image input socket,
            `inputs` the group input node's outputs (``inputs['Radius']``). The same builder signature as the toolkit's own groups.
    version the group is rebuilt (the old one renamed ``.old``) when this differs from the stored one. Default: a hash of
            `build`'s source text and the parameter list, so editing the formula rebuilds the group; the toolkit's groups use a
            hand-set integer, which a hand-edited copy forgets to bump.

    Use it for the part of a variant that has to differ INSIDE a toolkit effect's node group (their ``ensure_*_group`` build
    a fixed group): copy that group's build function (`forge.source`), change it, give it a new name here."""
    import hashlib
    from . import distortfx
    if ns and not _ID_PART.match(ns) or not _ID_PART.match(name):
        raise ValueError(f'comp_group: ns and name are letters, digits and "_" (got {ns!r}, {name!r})')
    if version is None:
        try:
            src = inspect.getsource(build)
        except (OSError, TypeError):
            src = repr(build.__code__.co_code)
        version = hashlib.blake2b((src + repr(list(params))).encode(), digest_size=6).hexdigest()
    return distortfx._comp_group(f'blender2dkits.{ns}.{name}' if ns else f'blender2dkits.{name}', version, list(params), build)


_ID_PART = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*$')


def use_group(g, group, img, **values):
    """Add a Group node for `group` (from `comp_group`) to the compositor graph `g`, link `img` into Image, put each keyword in the
    socket of that name (a number or a float socket; ``fx`` parameters work here directly) and return the output socket."""
    from . import core
    n = g.node('CompositorNodeGroup', group.name.split('.')[-1])
    n.node_tree = group
    core.put(g.tree, n.inputs['Image'], img)
    for k, v in values.items():
        if k not in n.inputs:
            raise ValueError(f'use_group: {group.name!r} has no input {k!r} (inputs: {[s.name for s in n.inputs]})')
        core.put(g.tree, n.inputs[k], v)
    return n.outputs['Image']


# ---------------------------------------------------------------- where is the source of an effect

def source(effect_id):
    """Where an effect is written, to copy or read: ``{'id', 'stage', 'file', 'line', 'module', 'builder', 'factory', 'params':
    [name], 'derived': bool}`` (needs the effect registered; `python -m blender2dkits.forge show <id>` does it without Blender)."""
    from . import fx
    s = fx.spec(effect_id)
    fn = inspect.unwrap(s.builder)
    try:
        file, line = inspect.getsourcefile(fn), inspect.getsourcelines(fn)[1]
    except (OSError, TypeError):
        file, line = None, None
    return {'id': s.id, 'stage': s.stage, 'file': file, 'line': line, 'module': getattr(fn, '__module__', ''),
            'builder': getattr(fn, '__name__', ''), 'factory': getattr(s.factory, '__name__', None) if s.factory else None,
            'params': [p.name for p in s.params], 'derived': hasattr(fn, 'k2d_code_parts')}


# ================================================================ scaffolding (static: nothing is imported from Blender)

_RESERVED = set(getattr(sys, 'stdlib_module_names', ())) | {'bpy', 'numpy', 'mathutils', 'bmesh', 'gpu', 'blender2dkits', 'bl_ext',
                                                                 'idprop', 'imbuf', 'aud', 'test', 'tests'}


def _toolkit_version():
    m = re.search(r"""__version__\s*=\s*['"]([^'"]+)""", (PKG_DIR / '__init__.py').read_text(encoding='utf-8'))
    return m.group(1) if m else '0.1.0'


def _check_name(name):
    if not _ID_PART.match(name) or keyword.iskeyword(name) or name in _RESERVED:
        raise ValueError(f'forge new: {name!r} cannot be a pack name (letters, digits, "_", not a Python keyword and not the name of a '
                         f'module Python, Blender or blender2dkits already has: the pack folder goes on sys.path)')


def _callee(node):
    return node.attr if isinstance(node, ast.Attribute) else node.id if isinstance(node, ast.Name) else ''


class _Found:
    def __init__(self, path, src, tree, fn, deco, enclosing, public_path):
        self.path, self.src, self.tree, self.fn, self.deco, self.enclosing = path, src, tree, fn, deco, enclosing
        self.public_path = public_path


def _scan_files(extra=()):
    files = sorted((PKG_DIR / 'src').glob('*/*.py')) + sorted((PKG_DIR / 'kits').glob('*.py'))
    for d in extra:
        files += sorted(Path(d).glob('*.py'))
    return files


def _shipped_effect(eid):
    """Resolve only declared effects in shipped pilot entries, never code from user installations."""
    from .manifest import inspect_manifest

    package, _, key = eid.rpartition('#')
    matches = []
    for declaration in sorted((PKG_DIR / 'pilots').glob('*/plugin.json')):
        root = declaration.parent
        if root.resolve() != root:
            continue
        meta, _ = inspect_manifest(root)
        if not meta or not meta.entry or (package and package != meta.id):
            continue
        if not any(cap.type == 'effect' and cap.id == key for cap in meta.capabilities):
            continue
        # Hyphenated package names and loader-generated module names cannot be
        # used in a stable import statement. Require a real compatibility module.
        aliases = [folder / (name + '.py') for name in meta.legacy_ids
                   if name.isidentifier() and not keyword.iskeyword(name)
                   for folder in (*(PKG_DIR / 'src').iterdir(), PKG_DIR / 'kits')]
        aliases = [p for p in aliases if p.is_file() and p.resolve() == p]
        matches.append((meta.id, root / meta.entry, aliases))
    if not matches:
        return None
    if len(matches) > 1:
        return f'ambiguous effect {eid!r}: ' + ', '.join(f'{pid}#{key}' for pid, _, _ in matches)
    pid, entry, aliases = matches[0]
    if len(aliases) != 1:
        return f'{pid}#{key} has no unique importable compatibility module; use forge.derive or forge.part'
    return entry, aliases[0]


def _find_effect(eid, extra=()):
    """The decorated builder of effect `eid` found by reading the package's source (ast): _Found, or a reason string."""
    reason = None
    short = eid.split('.', 1)[1] if eid.startswith(NS + '.') else None
    shipped = _shipped_effect(eid)
    if isinstance(shipped, str):
        return shipped
    sources = [(f, f) for f in _scan_files(extra)] if '#' not in eid else []
    if shipped:
        sources.append(shipped)
    for f, public_path in sources:
        key = eid.rpartition('#')[-1] if public_path != f else eid
        try:
            src = f.read_text(encoding='utf-8')
            tree = ast.parse(src)
        except (OSError, SyntaxError, UnicodeDecodeError):
            continue
        stack = []

        def walk(node):
            nonlocal reason
            for ch in ast.iter_child_nodes(node):
                if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    for d in ch.decorator_list:
                        if isinstance(d, ast.Call) and _callee(d.func) in ('register', 'register_effect', 'effect') and d.args \
                                and isinstance(d.args[0], ast.Constant) and d.args[0].value in (key, short):
                            return _Found(f, src, tree, ch, d, list(stack), public_path)
                    stack.append(ch)
                    got = walk(ch)
                    stack.pop()
                    if got:
                        return got
                elif isinstance(ch, ast.Call) and _callee(ch.func) in ('register', 'register_effect') and ch.args \
                        and isinstance(ch.args[0], ast.Constant) and ch.args[0].value == key:
                    reason = f'{f.name}:{ch.lineno}: registered by a plain call, not a decorator; use forge.derive / forge.part instead of a copy'
                    got = walk(ch)
                    if got:
                        return got
                else:
                    got = walk(ch)
                    if got:
                        return got
            return None
        hit = walk(tree)
        if hit:
            return hit
    return reason or (f'no effect {eid!r} registered with a decorator in the blender2dkits sources (registered by a loop or a helper, or not at all);'
                      f' use forge.derive({eid!r}, ...) or forge.part({eid!r}) instead of a copy')


def _bound_names(nodes):
    """(loaded names, names bound anywhere inside `nodes`): an approximation of the free names of a piece of code."""
    loads, stores = set(), set()
    for root in nodes:
        for n in ast.walk(root):
            if isinstance(n, ast.Name):
                (loads if isinstance(n.ctx, ast.Load) else stores).add(n.id)
            elif isinstance(n, ast.arg):
                stores.add(n.arg)
            elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                stores.add(n.name)
            elif isinstance(n, ast.ExceptHandler) and n.name:
                stores.add(n.name)
            elif isinstance(n, (ast.Import, ast.ImportFrom)):
                for a in n.names:
                    stores.add((a.asname or a.name).split('.')[0])
            elif isinstance(n, (ast.Global, ast.Nonlocal)):
                stores.update(n.names)
    return loads, stores


def _module_table(tree):
    """(imports {bound name: (ast node, alias)}, top-level names defined in the module)."""
    imports, defs = {}, set()
    for n in tree.body:
        if isinstance(n, (ast.Import, ast.ImportFrom)):
            for a in n.names:
                imports[(a.asname or a.name).split('.')[0]] = (n, a)
        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            defs.add(n.name)
        elif isinstance(n, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            for t in (n.targets if isinstance(n, ast.Assign) else [n.target]):
                for x in ast.walk(t):
                    if isinstance(x, ast.Name):
                        defs.add(x.id)
        elif isinstance(n, (ast.For, ast.With, ast.If, ast.Try)):
            for x in ast.walk(n):
                if isinstance(x, ast.Name) and isinstance(x.ctx, ast.Store):
                    defs.add(x.id)
    return imports, defs


def _import_line(node, alias, pkg):
    """The import statement for one alias of `node` with relative imports made absolute (`pkg` = package of the source file)."""
    asname = f' as {alias.asname}' if alias.asname else ''
    if isinstance(node, ast.Import):
        return f'import {alias.name}{asname}'
    if node.level:
        base = pkg.split('.')
        base = base[:len(base) - (node.level - 1)]
        mod = '.'.join(base + ([node.module] if node.module else []))
    else:
        mod = node.module
    return f'from {mod} import {alias.name}{asname}'


def _scaffold_from(found, name, ns, doc_note):
    """Source text of a pack whose effect is a copy of the found one. Returns (text, unresolved names)."""
    src, tree, fn, deco = found.src, found.tree, found.fn, found.deco
    imports, defs = _module_table(tree)
    if PKG_DIR in found.public_path.parents:
        rel = found.public_path.relative_to(PKG_DIR)
        if rel.parts[0] == 'src':
            rel = Path(rel.name)  # the public import is blender2dkits.<module>
        pkg = '.'.join(['blender2dkits', *rel.parts[:-1]])
        modname = '.'.join(['blender2dkits', *rel.parts[:-1], rel.stem])
    else:                                                          # a pack of the project: a plain module on the folder's path
        pkg, modname = '', found.path.stem
    body_nodes = [*deco.args[1:], *[k.value for k in deco.keywords], *fn.body, fn.args]
    loads, stores = _bound_names(body_nodes)
    # names bound in the functions that enclose the registration (an alias like `param = fx.Param`, a helper def, an import done there)
    l_imports, l_assign, l_def, l_aug = {}, {}, {}, {}
    for outer in found.enclosing:
        for st in outer.body:
            if isinstance(st, (ast.Import, ast.ImportFrom)):
                for a in st.names:
                    l_imports[(a.asname or a.name).split('.')[0]] = (st, a)
            elif isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and st is not fn:
                l_def[st.name] = st
            elif isinstance(st, ast.Assign) and len(st.targets) == 1 and isinstance(st.targets[0], ast.Name):
                l_assign[st.targets[0].id] = st
            elif isinstance(st, ast.AugAssign) and isinstance(st.target, ast.Name):
                l_aug.setdefault(st.target.id, []).append(st)
    queue = sorted(n for n in loads - stores if not hasattr(builtins, n))
    lines, unresolved, extra, done = [], [], [], set()
    while queue:
        n = queue.pop(0)
        if n in done:
            continue
        done.add(n)
        if n in l_imports:
            lines.append(_import_line(*l_imports[n], pkg))
        elif n in l_assign or n in l_def:
            sts = [l_assign.get(n) or l_def[n], *l_aug.get(n, [])]       # `controls = [...]` and its later `controls += [...]`
            extra.extend(sts)
            ld, stt = _bound_names(sts)
            queue += sorted(x for x in ld - stt if not hasattr(builtins, x) and x != n)
        elif n in imports:
            lines.append(_import_line(*imports[n], pkg))
        elif n in defs and n != fn.name:
            lines.append(f'from {modname} import {n}')
        elif n == 'forge':
            continue
        elif n == 'fx' and any(n in [a.arg for a in outer.args.args] for outer in found.enclosing):
            lines.append('from blender2dkits import fx')              # a registration function that receives the fx module as its argument
        else:
            unresolved.append(n)
    seen, imps = set(), []
    for ln in lines:
        if ln not in seen:
            seen.add(ln)
            imps.append(ln)
    src_lines = src.splitlines()
    for st in sorted(extra, key=lambda x: x.lineno):
        imps.append(NL + textwrap.dedent(NL.join(src_lines[st.lineno - 1:st.end_lineno])) + NL)
    pad = ' ' * 15

    def seg(node, prefix=''):
        """Source of an argument with its continuation lines moved from their original column to the decorator's."""
        lns = (prefix + ast.get_source_segment(src, node)).split('\n')
        out = [lns[0]]
        for ln in lns[1:]:
            lead = len(ln) - len(ln.lstrip(' '))
            out.append(pad + ' ' * max(0, lead - node.col_offset) + ln.lstrip(' '))
        return '\n'.join(out)
    args = [seg(a) for a in deco.args[1:]]
    args += [seg(k.value, f'{k.arg}=') if k.arg else seg(k.value, '**') for k in deco.keywords]
    head = f"@forge.effect({name!r}" + (f", ns={ns!r}" if ns != NS else '') + (',\n' + pad + (',\n' + pad).join(args) if args else '') + ')'
    lines_ = src.splitlines()
    first = fn.lineno - 1
    func_src = textwrap.dedent('\n'.join(lines_[first:fn.end_lineno]))
    func_src = re.sub(r'^(async\s+)?def\s+\w+', lambda m: (m.group(1) or '') + 'def _build', func_src, count=1)
    return imps, head, func_src, unresolved, modname


_PACK_HEAD = '''"""{doc}"""
PLUGIN = {{"id": "{pid}", "version": "0.1.0", "min_toolkit": "{tk}", "effects": ["{pid}"],{requires}
          "doc": "{short}"}}

from blender2dkits import forge{more_imports}
'''


def _write_pack(path, text, force):
    path = Path(path)
    if path.exists() and not force:
        raise FileExistsError(f'{path} already exists (pass force=True / --force to overwrite)')
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')
    return path


_TEST = '''"""Smoke test of {eid}: registers under its namespace, renders twice identically, keyed == unkeyed, readback sees it, a fresh
Blender restores it from the saved .blend. Run:  python <blender2dkits>/tools/run.py {rel}
Edit `params=` / `key=` to match what the effect does, and add checks of your own on the rendered pixels."""
import os
import sys
from pathlib import Path

sys.path.insert(0, os.environ["BL_LAB_ROOT"])
from tempfile import TemporaryDirectory
from blender2dkits import env, forge

HERE = Path(__file__).resolve().parent
# This author-run test permits its own entry only inside a disposable test home.
# Never grant a persistent permission when opening an ordinary .blend.
with TemporaryDirectory() as home:
    os.environ[env.HOME_ENV] = home
    entry = HERE.parent / "{name}.py"
    _, digest = env.legacy_identity(entry)
    forge.use(HERE.parent.parent)
    env.trust_legacy("{eid}", entry, digest)
    report = forge.smoke("{eid}", out=HERE / "out")
    report.exit()
'''


def new(name, *, from_=None, derive=None, chain=None, stage=None, dir=None, project=None, ns=NS, force=False, doc=None, test=True):
    """Write a new local effect pack ``<project>/k2d_local/<name>.py`` (plus ``k2d_local/tests/test_<name>.py``) and return
    ``{'pack': Path, 'test': Path or None, 'unresolved': [names], 'effect': id}``. Pure text work: no Blender needed.
    `project` default: the current directory; `dir` overrides the folder itself.

    from_   an effect id (``'photomosh'``): the pack starts as a copy of that effect's registration (parameters, doc, factory) and
            builder, read from the source with `ast`. Names the builder uses (helpers, constants, imports) are imported from the module
            it lives in; private ones (leading underscore) can change upstream, copy them into the pack when you change them.
    derive  an effect id: a `forge.derive` stub with the arguments laid out.
    chain   a list of effect ids (or 'a,b'): a `forge.chain` stub.
    stage   'shader' | 'comp' | 'bake': a small working template of that stage (also the fallback).
    The effect's id is ``<ns>.<name>`` and the pack's plugin id the same."""
    __version__ = _toolkit_version()
    _check_name(name)
    folder = Path(dir) if dir else (Path(project or os.getcwd()).resolve() / FOLDER)
    eid = full_id(name, ns)
    pid = eid
    modes = [m for m in (from_, derive, chain, stage) if m]
    if len(modes) > 1:
        raise ValueError('forge new: pick one of from_ / derive / chain / stage')
    unresolved, requires = [], ''
    local_ids = {p.stem for p in folder.glob('*.py')} if folder.is_dir() else set()

    def needs(eid_):
        nonlocal requires
        if eid_.startswith(NS + '.') and eid_.split('.', 1)[1] in local_ids:
            requires = f' "requires": ["{eid_}"],'

    if from_:
        found = _find_effect(from_, extra=[folder] if folder.is_dir() else ())
        if isinstance(found, str):
            raise ValueError(f'forge new --from {from_}: {found}')
        imps, head, func, unresolved, modname = _scaffold_from(found, name, ns, '')
        note = f'Starts as a copy of fx.{from_} ({found.path.name}:{found.fn.lineno}). Change the Param list (defaults, ranges), the doc and the builder below.'
        text = _PACK_HEAD.format(doc=doc or f'{eid}: {note}', pid=pid, tk=__version__, requires=requires,
                                 short=(doc or f'{eid}, a copy of fx.{from_}').replace('"', "'"),
                                 more_imports=''.join('\n' + i for i in imps))
        text += '\n\n' + head + '\n' + func + '\n'
        if unresolved:
            text += ('\n# FIXME names the builder uses that are not module-level in its source file (a local of an enclosing function?): '
                     + ', '.join(unresolved) + '\n')
    elif derive:
        needs(derive)
        text = _PACK_HEAD.format(doc=doc or f'{eid}: fx.{derive} with other defaults.', pid=pid, tk=__version__, requires=requires,
                                 short=f'{eid}, derived from fx.{derive}', more_imports=', fx') + f'''

def _wrap(base, g, img, p, ctx):             # optional: run the base on another picture, mix, add a step (comp stage; shader: (base, m, px, p), bake: (base, frame_rgba, p, ctx))
    return base()


fx.derive({derive!r}, {name!r},
          defaults={{}},                       # {{'param': new default}}
          lock={{}},                           # {{'param': value}} frozen and hidden
          add=[],                              # [fx.Param('mix', 1.0, '', (0.0, 1.0), 'what it does')] visible to _wrap as p['mix']
          # wrap=_wrap,
          )
'''
    elif chain:
        ids = [c.strip() for c in (chain.split(',') if isinstance(chain, str) else chain) if c.strip()]
        for i in ids:
            needs(i)
        text = _PACK_HEAD.format(doc=doc or f'{eid}: {" > ".join(ids)} as one effect.', pid=pid, tk=__version__, requires=requires,
                                 short=f'{eid}: {" > ".join(ids)}', more_imports=', fx') + f'''

fx.chain({name!r},
         [{", ".join(f"fx.make({i!r})" for i in ids)}],        # give each step the values you want: fx.ink_bleed(bleed_radius=6)
         expose={{}})                          # {{'radius': '0.bleed_radius', 'both': ['0.x', '1.y']}}  <position or effect id>.<param>
'''
    else:
        st = stage or 'comp'
        if st not in ('shader', 'comp', 'bake'):
            raise ValueError("forge new: stage is 'shader', 'comp' or 'bake'")
        body = {
            'shader': ('''def _build(m, px, p):                 # m(...) makes a Math node (numbers fold); px = (r, g, b, a) straight floats
    r, g, b, a = px
    k = m('SUBTRACT', 1.0, p['amount'])
    return (m('MULTIPLY', r, k, clamp=True), g, b, a)''', "[fx.Param('amount', 0.5, '', (0.0, 1.0), 'how much red is taken out')]"),
            'comp': ('''def _build(g, img, p, ctx):             # g: core.Graph on the compositor tree; img: premultiplied RGBA socket
    # another effect as a building block: fx.part(id, ...) returns a callable that fills the other parameters with defaults
    return fx.part('blur')(g, img, ctx, sigma_x=p['radius'], sigma_y=p['radius'])''',
                     "[fx.Param('radius', 4.0, 'px', (0.0, None), 'blur sigma')]"),
            'bake': ('''def _build(frame_rgba, p, ctx):          # float32 (H, W, 4), straight colour; return (H, W, 4) / (H, W, 3) / (H, W) floats 0..1
    out = frame_rgba.copy()
    out[..., :3] *= p['gain']
    return out''', "[fx.Param('gain', 0.5, '', (0.0, 1.0), 'colour multiplier')]")}[st]
        text = _PACK_HEAD.format(doc=doc or f'{eid}: a {st} effect.', pid=pid, tk=__version__, requires='',
                                 short=f'{eid}, a {st} effect', more_imports=', fx')
        text += f'\n\n@forge.effect({name!r}, {st!r}, {body[1]},\n               {(doc or eid + ": what it does and what it changes, in one sentence.")!r}' + \
                (', frame_dependent=False' if st == 'bake' else '') + ')\n' + body[0] + '\n'
    ast.parse(text)
    pack = _write_pack(folder / f'{name}.py', text, force)
    tpath = None
    if test:
        tpath = _write_pack(folder / 'tests' / f'test_{name}.py', _TEST.format(eid=eid, name=name, rel=f'{FOLDER}/tests/test_{name}.py'), force)
    return {'pack': pack, 'test': tpath, 'unresolved': unresolved, 'effect': eid}


# ---------------------------------------------------------------- smoke test of a project effect

def smoke(effect_id, *, size=(96, 64), params=None, key=None, out=None, reopen=True, backdrop='#c08040', name=None):
    """The standard checks of a project (or any) effect, in Blender. Returns the `check.Report` (call ``.exit()`` on it in a test).

    1 registry: the id is registered with a stage and a doc; a namespaced id has an owner (its pack) and is in `fx.catalog()`.
    2 render: the effect on a layer (a gradient-free `backdrop` colour block on black, 3 frames) renders without error and twice
      gives identical pixels.
    3 keys: the first keyable parameter keyed at the values it already has gives the unkeyed picture (key=(param, value) picks
      another and a value to key to; the picture of that value is compared with a static render of it).
    4 readback: `readback.describe` lists the effect with its id, stage and parameters; `save` and `fx.of` agree.
    5 reopen: a fresh Blender on the saved .blend can restore approved plugins and render the same pixels.
    `params`: constructor keywords used in every build (``{'bleed_radius': 6}``)."""
    from . import bake, check, core, fx, plugins, readback
    import numpy as np
    W, H = size
    out = Path(out or Path(os.getcwd()) / 'k2d_smoke_out')
    out.mkdir(parents=True, exist_ok=True)
    r = check.Report(name or f'forge smoke {effect_id}', json=str(out / 'report.json'))
    params = dict(params or {})
    s = None
    try:
        s = fx.spec(effect_id)
    except ValueError as e:
        r.expect('registered', False, got=str(e)[:120], want='a registered effect')
        return r
    r.expect('registered', True, got=f'{s.stage}, {len(s.params)} params')
    r.expect('has a doc', bool(s.doc.strip()), got=len(s.doc))
    if '.' in effect_id:
        r.expect('owned by a pack (a saved .blend can restore it)', plugins.owner(effect_id) is not None,
                 got=plugins.owner(effect_id), want='a plugin id')
    r.expect('in fx.catalog()', effect_id in [e['id'] for e in fx.catalog()])

    def scene(tag, effects, f1=3):
        sc = core.new_scene(tag, 1, f1, width=W, height=H)
        core.color_layer('bg', (0, 0, W, H), '#101418', z=1)
        L = core.color_layer('A', (W // 8, H // 8, W * 3 // 4, H * 3 // 4), backdrop, z=2, effects=effects)
        return sc, L

    def render(sc, tag, frames):
        paths = core.render(sc, frames, out / tag)
        return [core.pixels(p) for p in paths]

    def build():
        return fx.make(effect_id, **params)

    try:
        sc, L = scene('smoke_a', [build()])
        a = render(sc, 'a', [1, 2, 3])
        b = render(sc, 'a2', [1, 2, 3])
    except Exception as e:                                                       # noqa: BLE001
        r.expect('renders', False, got=f'{type(e).__name__}: {str(e)[:200]}', want='no error')
        return r
    r.expect('renders', True, got=f'{len(a)} frames, {W}x{H}')
    r.expect('deterministic: two renders are identical', all(np.array_equal(x, y) for x, y in zip(a, b)),
             got=int(max(np.abs(x.astype(int) - y.astype(int)).max() for x, y in zip(a, b))), want=0)
    # keys
    kp = key[0] if key else next((p.name for p in s.params if p.keyable and p.type in ('float', 'int')), None)
    if kp is None:
        r.note('no keyable parameter: key checks skipped')
    else:
        base_val = fx.stack(L)[0]['params'][kp]
        want_val = key[1] if key else base_val
        sc2, L2 = scene('smoke_k', [build()])
        h = fx.of(L2)[0]
        h.key(kp, base_val, 1)
        h.key(kp, want_val, 3)
        got = render(sc2, 'k', [1, 3])
        ref_params = dict(params, **{kp: want_val})
        sc3, _ = scene('smoke_s', [fx.make(effect_id, **ref_params)])
        ref = render(sc3, 's', [1])
        r.expect(f'keys: {kp} keyed to {want_val!r} at frame 3 equals the static render',
                 np.array_equal(got[1], ref[0]) or int(np.abs(got[1].astype(int) - ref[0].astype(int)).max()) <= 1,
                 got=int(np.abs(got[1].astype(int) - ref[0].astype(int)).max()), want='<= 1')
    # readback
    sc, L = scene('smoke_r', [build()])
    d = readback.describe(sc)
    eff = next((e for e in d if e['name'] == 'A'), {}).get('effects', [])
    r.expect('readback lists the effect', len(eff) == 1 and eff[0]['id'] == effect_id and eff[0]['stage'] == s.stage,
             got=[(e['id'], e['stage']) for e in eff], want=[(effect_id, s.stage)])
    blend = out / 'smoke.blend'
    ref_px = render(sc, 'r', [1, 2, 3])
    core.save(str(blend))
    if reopen:
        import json
        import shutil
        import subprocess
        from .tools.run import python_exe
        script = out / '_smoke_reopen.py'
        script.write_text(
            'import os, sys, json\n'
            'sys.path.insert(0, os.environ["BL_LAB_ROOT"])\n'
            'import bpy\n'
            'from blender2dkits import core\n'
            'sc = bpy.context.scene\n'
            f'core.render(sc, [1, 2, 3], {str(out / "reopen")!r})\n'
            'from blender2dkits import plugins\n'
            f'json.dump({{"plugins": sorted(plugins.loaded())}}, open({str(out / "reopen.json")!r}, "w"))\n', encoding='utf-8')
        env = dict(os.environ)
        env.pop(plugins.ENV, None)
        env.setdefault('BL_LAB_ROOT', str(PKG_DIR.parent))
        shutil.rmtree(out / 'reopen', ignore_errors=True)
        (out / 'reopen.json').unlink(missing_ok=True)
        cmd = [python_exe(), str(PKG_DIR / 'tools' / 'run.py'), '--blend', str(blend), str(script), '--quiet', '--log', str(out / 'reopen.log')]
        res = subprocess.run(cmd, capture_output=True, text=True, env=env, cwd=str(PKG_DIR.parent))
        ok = res.returncode == 0 and (out / 'reopen.json').is_file()
        r.expect('reopen: a fresh Blender renders the saved .blend', ok, got=f'exit {res.returncode}' + ('' if ok else ' ' + (res.stdout or '')[-300:]), want='exit 0')
        if ok:
            back = [core.pixels(out / 'reopen' / f'F{f:04d}.png') for f in (1, 2, 3)]
            r.expect('reopen: the pixels equal the original render', all(np.array_equal(x, y) for x, y in zip(ref_px, back)),
                     got=int(max(np.abs(x.astype(int) - y.astype(int)).max() for x, y in zip(ref_px, back))), want=0)
    return r


# ================================================================ command line (no Blender needed)

def _cli(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog='python -m blender2dkits.forge', description=__doc__.split('\n\n')[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    n = sub.add_parser('new', help='write a pack (and its smoke test) into <project>/k2d_local/')
    n.add_argument('name')
    g = n.add_mutually_exclusive_group()
    g.add_argument('--from', dest='from_', metavar='EFFECT', help='start as a copy of this effect (registration + builder)')
    g.add_argument('--derive', metavar='EFFECT', help='a forge.derive stub for this effect')
    g.add_argument('--chain', metavar='A,B,...', help='a forge.chain stub for these effects')
    g.add_argument('--stage', choices=['shader', 'comp', 'bake'], help='a blank working template of this stage')
    n.add_argument('--project', default=None, help='project folder (default: current directory)')
    n.add_argument('--dir', default=None, help='the k2d_local folder itself (overrides --project)')
    n.add_argument('--ns', default=NS, help='namespace of the effect id (default local)')
    n.add_argument('--force', action='store_true')
    n.add_argument('--no-test', action='store_true')
    ls = sub.add_parser('list', help='list the packs of a project folder')
    ls.add_argument('--project', default=None)
    ls.add_argument('--dir', default=None)
    sh = sub.add_parser('show', help='where an effect is written and what a copy of it would import')
    sh.add_argument('effect')
    sh.add_argument('--project', default=None)
    a = ap.parse_args(argv)
    if a.cmd == 'new':
        try:
            res = new(a.name, from_=a.from_, derive=a.derive, chain=a.chain, stage=a.stage, project=a.project, dir=a.dir, ns=a.ns,
                      force=a.force, test=not a.no_test)
        except (ValueError, FileExistsError) as e:
            print(f'error: {e}', file=sys.stderr)
            return 2
        print(f"pack:   {res['pack']}\ntest:   {res['test'] or '(none)'}\neffect: fx.{res['effect']}")
        if res['unresolved']:
            print('warning: names not found at module level of the source (see the FIXME in the pack): ' + ', '.join(res['unresolved']))
        print('next:   edit the pack; forge.use(<project>) loads it; run the test with tools/run.py')
        return 0
    if a.cmd == 'list':
        folder = Path(a.dir) if a.dir else Path(a.project or os.getcwd()).resolve() / FOLDER
        if not folder.is_dir():
            print(f'no folder {folder}')
            return 1
        rows = _pack_files_static(folder)
        for child, meta in rows:
            print(f"{child.name}: plugin {meta.get('id')} {meta.get('version')}  effects {meta.get('effects', [])}"
                  + (f"  requires {meta['requires']}" if meta.get('requires') else ''))
        if not rows:
            print(f'no packs in {folder}')
        return 0
    found = _find_effect(a.effect, extra=[Path(a.project or os.getcwd()) / FOLDER])
    if isinstance(found, str):
        print(f'error: {found}', file=sys.stderr)
        return 2
    imps, head, func, unresolved, modname = _scaffold_from(found, 'x', NS, '')
    print(f'{a.effect}: {found.path}:{found.fn.lineno}  (module {modname})')
    if found.public_path != found.path:
        print(f'public entry: {found.public_path}')
    print('a copy would import:\n  ' + '\n  '.join(imps))
    if unresolved:
        print('unresolved (not module-level): ' + ', '.join(unresolved))
    print('\nregistration:\n' + head)
    return 0


def _pack_files_static(root):
    """`_pack_files` without importing plugins (so the command line works without Blender): same rule, ast only."""
    out = []
    for child in sorted(Path(root).iterdir()):
        if child.is_dir() and (child / '__init__.py').is_file():
            f = child / '__init__.py'
        elif child.is_file() and child.suffix == '.py' and not child.stem.startswith(('_', 'test_')):
            f = child
        else:
            continue
        try:
            tree = ast.parse(f.read_text(encoding='utf-8'))
        except (OSError, SyntaxError, UnicodeDecodeError):
            continue
        for node in tree.body:
            if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'PLUGIN' for t in node.targets):
                try:
                    meta = ast.literal_eval(node.value)
                except (ValueError, SyntaxError):
                    meta = None
                if isinstance(meta, dict):
                    out.append((child, meta))
    return out


if __name__ == '__main__':
    raise SystemExit(_cli())
