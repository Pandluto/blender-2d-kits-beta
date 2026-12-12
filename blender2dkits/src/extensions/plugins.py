"""blender2dkits.plugins - third-party technique packs: effects and layer builders that a scene remembers and reloads.

    # my_pack/__init__.py  (a folder on BLENDER2DKITS_PLUGIN_PATH, or a pip package with a 'blender2dkits.plugins' entry point)
    PLUGIN = {'id': 'my_pack', 'version': '1.0.0', 'min_toolkit': '0.1.0',
              'effects': ['my_tint'], 'layers': ['badge'], 'doc': 'what it is'}
    from blender2dkits import core, fx, plugins

    def register():                                  # called once by plugins.load
        @plugins.register_effect('my_tint', 'shader', [fx.Param('amount', 0.5, '', (0.0, 1.0))])
        def _tint(m, px, p): ...

    @plugins.layer(kind='badge')                     # objects made inside are tagged k2d_plugin = 'my_pack@1.0.0'
    def badge(name, rect, color, z=1): ...

    # a user script
    from blender2dkits import plugins
    plugins.load('my_pack')                          # by id (discovery), by module name, or by a folder / .py path
    L = core.color_layer('A', rect, '#c08040', effects=[fx.my_tint(0.3)])
    core.save('x.blend')                             # the scene records {'my_pack': {'version': '1.0.0', ...}} in k2d_plugins
    # later, a fresh Blender: core.render / core.save / bake.ensure call plugins.ensure(scene), which imports my_pack again

Contract (details in docs/reference/extensions/plugins.md)
-------------------------------------
A plugin is an importable Python module or package with a module-level ``PLUGIN`` dict: ``id`` (letters, digits, ``_ . -``),
``version`` ('1.2.0'), optional ``min_toolkit`` (oldest blender2dkits version it works with), ``effects`` (ids it registers),
``layers`` (names of its layer builders), ``doc``. ``PLUGIN`` must be a literal dict (discovery reads it without importing).
An optional ``register()`` is called once by `load`; registering at import time with plain ``fx.register`` works too (the
effects that appear while the plugin loads are attributed to it).

Provenance: effect ids belong to the plugin that registered them (`owner`); objects built inside `building` / a `layer`
builder get ``k2d_plugin = 'id@version'`` and ``"plugin": "id@version"`` in their ``k2d_source`` JSON (readback shows it).
`record(scene)` writes the scene property ``k2d_plugins`` = JSON ``{id: {version, module, path, effects, layers}}``;
`ensure(scene)` re-imports every plugin listed there (or tagged on an object) and is called by `bake.ensure`, so by
`core.render` and `core.save`.

Legacy sources must have explicit local permission for the exact entry and package digest before automatic loading.
Where `ensure` looks for a plugin that is not loaded, in order: the folders of ``$BLENDER2DKITS_PLUGIN_PATH`` (os.pathsep
list; each folder holds plugin packages / modules, or is one), Python entry points of group ``blender2dkits.plugins``
(name = plugin id, value = module), the recorded module name on ``sys.path``, the folder recorded when the scene was saved.
"""
from __future__ import annotations

import ast
import atexit
import importlib.machinery
import uuid
import contextlib
import functools
import importlib
import importlib.util
import json
import os
import re
import sys
import warnings
from dataclasses import dataclass, field
from pathlib import Path

import bpy

from . import __version__ as TOOLKIT_VERSION
from . import fx

ENV = 'BLENDER2DKITS_PLUGIN_PATH'
GROUP = 'blender2dkits.plugins'
ENV_PROP = 'k2d_env_record'   # portable project record, with no execution authority
SCENE_PROP = 'k2d_plugins'     # scene custom property: JSON {plugin id: {version, module, path, effects, layers[, manual]}}
OBJ_PROP = 'k2d_plugin'        # object custom property: 'id@version' of the plugin whose builder made the object
SOURCE_PROP = 'k2d_source'     # the readback hook (JSON dict); a tagged object gets "plugin": "id@version" in it

__all__ = ['activate', 'stage_registration', 'build_load_plan', 'Plugin', 'PluginError', 'PluginWarning', 'load', 'loaded', 'get', 'discover', 'search_path', 'register_effect',
           'register_search_path_provider', 'owner', 'building', 'layer', 'tag', 'require', 'record', 'needed', 'ensure', 'last_warnings']

_ID = re.compile(r'^[A-Za-z_][A-Za-z0-9_.\-]*$')

last_warnings: list = []
"""Messages of the latest `ensure` (version mismatches); each is also issued as a `PluginWarning`."""


class PluginError(ValueError):
    """A plugin cannot be found, imported or used (a ValueError, like every other blender2dkits error)."""


class PluginWarning(UserWarning):
    """A loaded plugin's version differs from the one the scene was made with, or a declared effect was not registered."""


@dataclass
class Plugin:
    """A loaded plugin. effects: the effect ids it owns (registered while it loaded, through `register_effect`, or declared in
    PLUGIN['effects']); layers: PLUGIN['layers'] (names of its builders); origin: how it was found ('path' = a
    $BLENDER2DKITS_PLUGIN_PATH folder or a path given to `load`, 'entry_point', 'name' = a module on sys.path, 'recorded' =
    the folder stored in the scene, 'import' = the user imported the module and it used `register_effect` / `layer`)."""
    id: str
    version: str
    module: str
    path: str = ''
    origin: str = ''
    min_toolkit: str = ''
    doc: str = ''
    effects: list = field(default_factory=list)
    layers: list = field(default_factory=list)

    @property
    def tag(self):
        return f'{self.id}@{self.version}'

    def as_dict(self):
        return {'id': self.id, 'version': self.version, 'module': self.module, 'path': self.path, 'origin': self.origin,
                'min_toolkit': self.min_toolkit, 'doc': self.doc, 'effects': list(self.effects), 'layers': list(self.layers)}


_LOADED: dict = {}         # plugin id -> Plugin
_OWNER: dict = {}          # effect id -> plugin id
_LOADING = None            # the Plugin whose module / register() is running inside `load`


# ---------------------------------------------------------------- versions, metadata

def _vt(v):
    """'1.2.0' / 'v1.2' / '1.2.0rc1' -> (1, 2, 0); None when there is no leading number."""
    m = re.match(r'\s*v?(\d+(?:\.\d+)*)', str(v))
    if not m:
        return None
    t = tuple(int(x) for x in m.group(1).split('.'))
    return t + (0,) * max(0, 3 - len(t))


def _validate(meta, where):
    """PLUGIN dict -> normalised copy; PluginError naming `where` when something is wrong."""
    if not isinstance(meta, dict):
        raise PluginError(f'{where}: a plugin needs a module-level PLUGIN dict (id, version, ...), found {type(meta).__name__}')
    pid, ver = meta.get('id'), meta.get('version')
    if not isinstance(pid, str) or not _ID.match(pid):
        raise PluginError(f'{where}: PLUGIN["id"] must be a name of letters, digits, "_", ".", "-" (got {pid!r})')
    if not isinstance(ver, str) or _vt(ver) is None:
        raise PluginError(f'{where}: PLUGIN["version"] must be a version string such as "1.0.0" (got {ver!r})')
    mt = meta.get('min_toolkit', '') or ''
    if mt and (not isinstance(mt, str) or _vt(mt) is None):
        raise PluginError(f'{where}: PLUGIN["min_toolkit"] must be a version string such as "0.1.0" (got {mt!r})')
    out = {'id': pid, 'version': ver, 'min_toolkit': mt, 'doc': str(meta.get('doc', '') or '')}
    for k in ('effects', 'layers', 'requires'):
        v = meta.get(k, []) or []
        if isinstance(v, str) or not all(isinstance(x, str) for x in v):
            raise PluginError(f'{where}: PLUGIN[{k!r}] must be a list of names (got {v!r})')
        out[k] = list(v)
    return out


def _check_toolkit(meta, where):
    mt = meta.get('min_toolkit')
    if mt and _vt(TOOLKIT_VERSION) < _vt(mt):
        raise PluginError(f'plugin {meta["id"]!r} {meta["version"]} ({where}) needs blender2dkits >= {mt}; this is '
                          f'{TOOLKIT_VERSION}: update blender2dkits or use an older version of the plugin')


def _static_meta(file):
    """The PLUGIN dict of a module file read with `ast` (nothing is imported); None when there is no literal PLUGIN."""
    try:
        tree = ast.parse(Path(file).read_text(encoding='utf-8'))
    except (OSError, SyntaxError, UnicodeDecodeError, ValueError):
        return None
    for node in tree.body:
        targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else []
        if any(isinstance(t, ast.Name) and t.id == 'PLUGIN' for t in targets) and node.value is not None:
            try:
                v = ast.literal_eval(node.value)
            except (ValueError, SyntaxError, TypeError):
                return None
            return v if isinstance(v, dict) else None
    return None


def _module_file(mod, folder=None):
    """Source file of module `mod` (in `folder`, or found on sys.path), without importing it; None when not found."""
    if folder is not None:
        parts = mod.split('.')
        rel = Path(folder).joinpath(*parts)
        for cand in (rel / '__init__.py', rel.parent / f'{parts[-1]}.py'):
            if cand.is_file():
                return cand
        return None
    try:
        if '.' in mod:
            # find_spec("parent.child") would otherwise import parent merely to locate a file.
            path = None
            parts = mod.split('.')
            for i in range(1, len(parts) + 1):
                spec = importlib.machinery.PathFinder.find_spec('.'.join(parts[:i]), path)
                if not spec:
                    return None
                path = spec.submodule_search_locations
                if i < len(parts) and not path:
                    return None
        else:
            spec = importlib.util.find_spec(mod)
    except (ImportError, ValueError, AttributeError):
        return None
    if spec is None or not spec.origin or spec.origin in ('built-in', 'frozen'):
        return None
    return Path(spec.origin)


# ---------------------------------------------------------------- discovery

def _env_path():
    return [Path(p.strip()) for p in os.environ.get(ENV, '').split(os.pathsep) if p.strip()]


_PATH_PROVIDERS = []


def register_search_path_provider(fn):
    """Add a zero-argument source of local directories, once per callable, at activation commit."""
    if not callable(fn):
        raise TypeError('expected a callable search path provider')
    added = False

    def commit():
        nonlocal added
        if fn not in _PATH_PROVIDERS:
            _PATH_PROVIDERS.append(fn)
            added = True

    def rollback():
        if added:
            _PATH_PROVIDERS.remove(fn)

    stage_registration(commit, rollback)


def _blend_roots():
    """Reopen moved projects even when no extension has registered a search path."""
    if bpy.data.filepath:
        folder = Path(bpy.data.filepath).resolve().parent
        for parent in (folder, *folder.parents[:4]):
            path = parent if parent.name == 'k2d_local' else parent / 'k2d_local'
            if path.is_dir():
                yield path


def _local_roots():
    paths = [Path(path) for provider in _PATH_PROVIDERS for path in provider()]
    return list(dict.fromkeys([*paths, *_blend_roots()]))


def search_path():
    """Legacy discovery in configured development, environment and project directories."""
    from . import env
    # HOME contains only managed author/package trees and must never be searched for legacy imports.
    return [row['path'] for row in env.plugin_search_roots(extra_env_paths=_env_path(), local_roots=_local_roots())
            if row['channel'] != 'home']


def _cand(meta, mod, folder, origin):
    candidate = {'id': meta.get('id'), 'version': str(meta.get('version', '')), 'module': mod, 'path': str(folder),
            'origin': origin, 'effects': [e for e in meta.get('effects', []) or [] if isinstance(e, str)],
            'layers': [e for e in meta.get('layers', []) or [] if isinstance(e, str)]}
    manifest = meta.get('techniques')
    if isinstance(manifest, str) and manifest.endswith('.json') and Path(manifest).name == manifest:
        source = _module_file(mod, folder or None)
        if source:
            candidate['techniques'] = str(source.parent / manifest)
    return candidate


def _path_candidates():
    out = []
    for folder in search_path():
        if not folder.is_dir() or (folder / 'plugin.json').is_file():
            continue
        init = folder / '__init__.py'
        if init.is_file():                                   # the entry is a plugin package itself
            meta = _static_meta(init)
            if meta and isinstance(meta.get('id'), str) and folder.name.isidentifier():
                out.append(_cand(meta, folder.name, folder.parent.resolve(), 'path'))
            continue
        for child in sorted(folder.iterdir()):
            if child.is_dir() and (child / '__init__.py').is_file() and not (child / 'plugin.json').is_file():
                file, mod = child / '__init__.py', child.name
            elif child.is_file() and child.suffix == '.py' and child.stem != '__init__':
                file, mod = child, child.stem
            else:
                continue
            if not mod.isidentifier():
                continue
            meta = _static_meta(file)
            if meta and isinstance(meta.get('id'), str):
                out.append(_cand(meta, mod, folder.resolve(), 'path'))
    return out


def _entry_point_candidates():
    try:
        from importlib.metadata import entry_points
        eps = list(entry_points(group=GROUP))
    except Exception:                                        # noqa: BLE001 - broken metadata must not break rendering
        return []
    out = []
    for ep in eps:
        mod = ep.value.split(':')[0].strip()
        meta = {}
        if '.' not in mod:                                   # a dotted name would import its parents to be found
            f = _module_file(mod)
            meta = (_static_meta(f) if f else None) or {}
        c = _cand(dict(meta, id=ep.name), mod, '', 'entry_point')
        out.append(c)
    return out


def discover():
    """Plugins that can be loaded, WITHOUT importing them: ``[{'id', 'version', 'module', 'path', 'origin', 'effects',
    'layers'}]``, first the $BLENDER2DKITS_PLUGIN_PATH folders (in order), then the 'blender2dkits.plugins' entry points.
    The metadata is the module's literal PLUGIN dict read as text."""
    return _path_candidates() + _entry_point_candidates()


# ---------------------------------------------------------------- managed packages

# Managed packages register on the Blender task thread. Keep their read lease
# through the last use of their builders, including lazy relative imports.
_LEASE = contextlib.ExitStack()
_ACTIVE = {}        # canonical ID -> version/source/content used by this process
_ACTIVE_HOME = None
_DEPENDENCIES = {}  # plugin ID -> pinned identities of transitive dependencies
_LEGACY_IDS = {}    # resolved old ID -> canonical plugin ID
_PENDING = None     # additional commit/rollback pairs during activation
atexit.register(_LEASE.close)


def _failure(code, detail):
    exc = PluginError(f'{code}: {detail}')
    exc.code = code
    raise exc


def stage_registration(commit, rollback):
    """Defer a framework registration until the current activation commits, or commit immediately."""
    if _PENDING is None:
        commit()
    else:
        _PENDING.append((commit, rollback))


def _inventory(paths):
    from .discovery import local_inventory
    return local_inventory(paths)


def _plan(plugin_ids, manifests, rows=None):
    from .contracts import match_version_spec, parse_semver
    chain, order = [], []
    indexed = {row['id']: row for row in rows or () if row['selected']}

    def visit(pid):
        if pid in chain:
            _failure('DEPENDENCY_CYCLE', ' -> '.join(chain[chain.index(pid):] + [pid]))
        if pid in order:
            return
        if pid not in manifests:
            code = 'SOURCE_CONFLICT' if any(r['id'] == pid for r in rows or ()) else 'DEPENDENCY_MISSING'
            _failure(code, ' -> '.join(chain + [pid]))
        m = manifests[pid]
        if rows is not None:
            row = indexed[pid]
            if not row['enabled']:
                _failure('PLUGIN_DISABLED', pid)
            if m.entry and not row['trusted']:
                _failure('PLUGIN_UNTRUSTED', pid)
            # Only opaque source IDs belong in shared scene and run records.
            if (row['source'] in ('local', 'zip') and row['origin_id']
                    and not re.fullmatch(r'(local|zip):[A-Za-z0-9_.-]+', row['origin_id'])):
                _failure('PLUGIN_UNTRUSTED', f'{pid} needs a public origin ID')
            if m.entry:
                root = Path(m.root_dir).resolve()
                source = (root / m.entry).resolve()
                if not source.is_relative_to(root) or any(
                        part.casefold() == '__pycache__' for part in source.relative_to(root).parts):
                    _failure('PLUGIN_UNTRUSTED', f'{pid} entry outside verified source tree')
        if m.min_core and parse_semver(m.min_core) > parse_semver(TOOLKIT_VERSION):
            _failure('CORE_INCOMPATIBLE', f'{pid} needs {m.min_core}')
        chain.append(pid)
        for dep, spec in m.requires.items():
            if dep not in manifests and not any(r['id'] == dep for r in rows or ()):
                _failure('DEPENDENCY_MISSING', f'{pid} requires {dep} {spec}')
            if dep in manifests and not match_version_spec(manifests[dep].version, spec):
                _failure('DEPENDENCY_MISSING', f'{pid} requires {dep} {spec}')
            visit(dep)
        chain.pop()
        order.append(pid)

    for pid in plugin_ids:
        visit(pid)
        if not manifests[pid].entry:
            _failure('INVALID_ARGUMENT', f'{pid} is data only and has no entry')
    return order


def build_load_plan(plugin_ids, *, manifests=None):
    """Topologically order dependencies. A supplied manifest mapping is a static, non-executable preview."""
    if manifests is not None:
        return _plan(plugin_ids, manifests)
    from . import env
    paths = env.resolve_home()
    with env.package_access(paths):
        rows = _inventory(paths)
        resolved = _resolve_ids(plugin_ids, rows, allow_legacy=False)
        return _plan(resolved.values(), {r['id']: r['manifest'] for r in rows if r['selected']}, rows)


class _Source(importlib.machinery.SourceFileLoader):
    """Ignore unverified bytecode caches, including in relative imports."""
    def get_code(self, fullname):
        return self.source_to_code(self.get_data(self.path), self.path)


class _PackageImports:
    def __init__(self, name, root):
        self.name, self.root = name, root

    def find_spec(self, fullname, path, target=None):
        if not fullname.startswith(self.name + '.'):
            return None
        parts = fullname.split('.')[1:]
        if not all(p.isidentifier() and p.casefold() != '__pycache__' for p in parts):
            raise ImportError(fullname)
        stem = self.root.joinpath(*parts)
        file = stem / '__init__.py' if stem.is_dir() else stem.with_suffix('.py')
        if not file.is_file() or not file.resolve().is_relative_to(self.root):
            raise ImportError(fullname)
        return importlib.util.spec_from_file_location(fullname, file, loader=_Source(fullname, str(file)))


def _execute(row, staged, cleanups):
    global _LOADING
    from .contracts import compute_package_digest
    m = row['manifest']
    root = Path(m.root_dir)
    if compute_package_digest(root) != row['digest']:
        _failure('PLUGIN_UNTRUSTED', f'{m.id} changed while preparing activation')
    file = root / m.entry
    name = '_b2d_pkg_' + uuid.uuid4().hex
    spec = importlib.util.spec_from_file_location(name, file, loader=_Source(name, str(file)),
                                                  submodule_search_locations=[str(root)])
    module = importlib.util.module_from_spec(spec)
    imports = _PackageImports(name, root)
    sys.meta_path.insert(0, imports)
    sys.modules[name] = module

    def discard():
        sys.meta_path.remove(imports)
        for mod in list(sys.modules):
            if mod == name or mod.startswith(name + '.'):
                sys.modules.pop(mod, None)
    cleanups.callback(discard)

    plugin = Plugin(m.id, m.version, name, origin=row['source'], min_toolkit=m.min_core)
    previous = _LOADING
    _LOADING = plugin
    prefix = m.id + '#'
    fx._STAGING = (prefix, staged)
    try:
        spec.loader.exec_module(module)
        if callable(module.__dict__.get('register')):
            module.register()
    finally:
        _LOADING = previous
        fx._STAGING = None
    plugin.effects = sorted(key for key in staged if key.startswith(prefix))
    expected = sorted(prefix + cap.id for cap in m.capabilities if cap.type == 'effect')
    if expected != plugin.effects:
        raise ValueError(f'{m.id} declares {expected} but registered {plugin.effects}')
    plugin.layers = [cap.id for cap in m.capabilities if cap.type == 'layer']
    for layer_id in plugin.layers:
        if not callable(vars(module).get(layer_id)):
            raise ValueError(f'{m.id} has no declared layer builder {layer_id}')
    return plugin


def _publish_usage(receipts):
    if folder := os.environ.get('B2D_RUN_DIR'):
        path = Path(folder) / f'.plugins-{os.getpid()}.json'
        tmp = path.with_suffix('.tmp')
        tmp.write_text(json.dumps(list(receipts.values()), sort_keys=True), encoding='utf-8')
        tmp.replace(path)


def _used(ref):
    """A successful constructor records its own capability, only once per process."""
    pid, _, _ = ref.partition('#')
    if pid in _ACTIVE and ref not in _ACTIVE[pid]['capabilities']:
        _ACTIVE[pid]['capabilities'].append(ref)
        _publish_usage(_ACTIVE)


def _cache_inputs(ref):
    """Content hashes for the implementation and its complete activated dependency graph."""
    pid = ref.partition('#')[0]
    if pid not in _ACTIVE:
        return ()
    return tuple(sorted((key, row['digest']) for key, row in
                        {pid: _ACTIVE[pid], **_DEPENDENCIES.get(pid, {})}.items()))


def _identity(receipt):
    return {key: receipt[key] for key in ('id', 'version', 'source', 'origin_id', 'digest')}


def _check_binding(name, ref, prior=None):
    previous = prior or fx._bound_ref(name)
    if previous and previous != ref:
        _failure('SHORT_NAME_AMBIGUOUS', f'{name} matches {previous}, {ref}')


def _register_plan(order, selected, receipts, bindings):
    global _PENDING
    staged, loaded, rollback = {}, {}, []
    _PENDING = []
    try:
        with contextlib.ExitStack() as cleanup:
            for pid in order:
                if pid not in _LOADED and selected[pid]['manifest'].entry:
                    loaded[pid] = _execute(selected[pid], staged, cleanup)
            for commit, undo in _PENDING:
                rollback.append(undo)
                commit()
            # A dependency's staged provider map can change a preflighted
            # alias. Reject the entire plan before publishing any effects.
            for name, ref in bindings.items():
                _check_binding(name, ref)
            _publish_usage({**_ACTIVE, **receipts})
            fx._REG.update(staged)
            _OWNER.update({key: key.split('#', 1)[0] for key in staged})
            _LOADED.update(loaded)
            _ACTIVE.update(receipts)
            cleanup.pop_all()
    except BaseException as exc:
        for undo in reversed(rollback):
            try:
                undo()
            except Exception as error:
                warnings.warn(f'rollback failed: {error}', PluginWarning)
        if isinstance(exc, (PluginError, SystemExit, KeyboardInterrupt)):
            raise
        _failure('LOAD_ROLLBACK', f'{exc}. Discard this task process before retrying.')
    finally:
        _PENDING = None


def activate(plugin_id):
    """Validate and activate an installed author/package and its full dependency closure."""
    return _activate([plugin_id])[plugin_id]


def _resolve_ids(ids, rows, *, allow_legacy):
    from .discovery import _alias_map
    aliases = _alias_map(rows)
    resolved = {}
    for name in ids:
        if '/' in name:
            resolved[name] = name
            continue
        candidates = aliases.get(name, ())
        if len(candidates) > 1:
            _failure('SHORT_NAME_AMBIGUOUS', f'{name} matches {sorted(candidates)}')
        if candidates:
            resolved[name] = next(iter(candidates))
        elif not allow_legacy or name in _LEGACY_IDS:
            _failure('DEPENDENCY_MISSING', name)
    return resolved


def _activate(ids, records=None, *, allow_legacy=False, pinned=None):
    global _ACTIVE_HOME
    from . import env, lockfile
    from .contracts import to_plain_dict
    if _PENDING is not None:
        _failure('LOAD_ROLLBACK', 'declare dependencies in plugin.json instead of nested activation')
    paths = env.resolve_home()
    if _ACTIVE_HOME and _ACTIVE_HOME != paths.home:
        _failure('PROJECT_ENV_DRIFT', 'use a fresh process for a different plugin home')
    if (allow_legacy and not pinned and not Path(paths.home).exists() and not _env_path()
            and all('/' not in i and not set((records or {}).get(i, {})) & {'managed', 'migrated_to'} for i in ids)):
        return {}
    with contextlib.ExitStack() as lease:
        lease.enter_context(env.package_access(paths))
        rows = _inventory(paths)
        resolved = _resolve_ids(ids, rows, allow_legacy=allow_legacy)
        for pid, saved in (records or {}).items():
            if saved.get('migrated_to') and saved['migrated_to'] != resolved.get(pid):
                _failure('PROJECT_ENV_DRIFT', f'{pid} no longer maps to the same managed package')
            if saved.get('managed') and pid not in resolved:
                _failure('PROJECT_ENV_DRIFT', f'{pid} no longer has a matching managed installation')
        if not resolved:
            if pinned:
                _failure('PROJECT_ENV_DRIFT', 'scene is missing its managed plugin requirements')
            return {}
        selected = {row['id']: row for row in rows if row['selected']}
        manifests = {k: row['manifest'] for k, row in selected.items()}
        order = _plan(resolved.values(), manifests, rows)
        # Verify local trust on the exact origin. Only then map non-public origins
        # to the same opaque identifiers used by the project lock.
        portable = lockfile.build_project_record(
            **_versions(), plugins=tuple(_identity(selected[pid]) for pid in order))
        public = {p.id: _identity(to_plain_dict(p)) for p in portable.plugins}
        identities = {pid: public[pid] for pid in order}
        for pid, identity in (pinned or {}).items():
            if identities.get(pid) != identity:
                _failure('PROJECT_ENV_DRIFT', f'{pid} differs from the saved environment')
        dependencies, bindings, aliases = {}, {}, {}
        for pid in order:
            if pid in _ACTIVE and _identity(_ACTIVE[pid]) != identities[pid]:
                _failure('PROJECT_ENV_DRIFT', f'{pid} already active from a different installation')
            dependencies[pid] = {}
            for dep in manifests[pid].requires:
                dependencies[pid].update(dependencies[dep])
                dependencies[pid][dep] = identities[dep]
        for name, pid in resolved.items():
            old = (records or {}).get(name, {})
            if old.get('managed') and old['managed'] != identities[pid]:
                _failure('PROJECT_ENV_DRIFT', f'{pid} does not match the saved scene')
            if 'dependencies' in old and old['dependencies'] != dependencies[pid]:
                _failure('PROJECT_ENV_DRIFT', f'{pid} dependencies changed')
            # A legacy alias identifies the provider. It cannot waive the scene's version pin.
            if old.get('version') and old['version'] != identities[pid]['version']:
                _failure('PROJECT_ENV_DRIFT', f"{name} requires {old['version']}, found {pid} {identities[pid]['version']}")
            if name != pid:
                if name in _LOADED or _LEGACY_IDS.get(name, pid) != pid:
                    _failure('PROJECT_ENV_DRIFT', f'{name} already bound to a different plugin')
                aliases[name] = pid
                for cap in manifests[pid].capabilities:
                    if cap.type == 'effect' and cap.id not in fx.BUILTIN_PROVIDERS:
                        ref = f'{pid}#{cap.id}'
                        _check_binding(cap.id, ref, bindings.get(cap.id))
                        bindings[cap.id] = ref
        receipts = {pid: _ACTIVE.get(pid, dict(identity, capabilities=[])) for pid, identity in identities.items()}
        _register_plan(order, selected, receipts, bindings)
        fx._LEGACY_REFS.update(bindings)
        _LEGACY_IDS.update(aliases)
        _DEPENDENCIES.update(dependencies)
        if not _ACTIVE_HOME:
            _LEASE.enter_context(lease.pop_all())
            _ACTIVE_HOME = paths.home
    return {name: _LOADED[pid] for name, pid in resolved.items()}


# ---------------------------------------------------------------- loading

def _resolve_path(p):
    p = Path(p).expanduser().resolve()
    if p.is_dir() and (p / '__init__.py').is_file():
        return p.parent, p.name
    if p.is_file() and p.suffix == '.py':
        return (p.parent.parent, p.parent.name) if p.name == '__init__.py' else (p.parent, p.stem)
    raise PluginError(f'plugins.load: {p} is not a plugin package folder (with __init__.py) or a .py module file')


def _is_path(s):
    return isinstance(s, Path) or ('/' in s or '\\' in s or s.endswith('.py') or os.path.isabs(s))


def load(name_or_path):
    """Import a plugin and register what it provides; returns its `Plugin` (the same object again if already loaded).

    name_or_path: a folder of a plugin package, a ``.py`` file, a plugin id found by `discover`, or an importable module
    name. Canonical `author/package` strings always mean IDs. Use a `Path` or `./author/package` for a local folder.
    The folder that contains the module is put on ``sys.path``. ``PLUGIN['min_toolkit']`` newer than this
    blender2dkits raises `PluginError` before anything is imported; so does an import error inside the plugin (chained)."""
    if isinstance(name_or_path, str) and '/' in name_or_path:
        from .contracts import parse_plugin_id
        try:
            parse_plugin_id(name_or_path)
        except ValueError:
            pass
        else:
            return activate(name_or_path)
    if _is_path(name_or_path):
        folder, mod = _resolve_path(name_or_path)
        return _load_module(mod, folder, 'path')
    name = str(name_or_path)
    # Direct legacy imports and load("blender2dkits.kits.<name>") must return
    # the same verified provider, never adopt the forwarding module as a plugin.
    if name.startswith(f'{__package__}.kits.'):
        from . import kits
        target = kits._managed_id(name.removeprefix(f'{__package__}.kits.'))
        if target:
            return activate(target)
    activated = _activate([name], allow_legacy=True)
    if activated:
        return activated[name]
    if name in _LOADED:
        return _LOADED[name]
    for c in discover():
        if c['id'] == name:
            return _load_module(c['module'], c['path'] or None, c['origin'], want_id=name)
    if name.isidentifier() or all(p.isidentifier() for p in name.split('.')):
        if name in sys.modules or _module_file(name) is not None:
            return _load_module(name, None, 'name')
    raise PluginError(f'plugins.load: no plugin or module {name!r}.\n' + _looked_in({}))


def _load_module(mod, folder, origin, want_id=None):
    global _LOADING
    for p in _LOADED.values():
        if p.module == mod and (want_id is None or p.id == want_id):
            return p
    file = _module_file(mod, folder)
    if file:
        from .env import resolve_home
        root = file.resolve().parent
        if root.is_relative_to(resolve_home().plugins_dir) or any(
                (p / 'plugin.json').is_file() for p in file.resolve().parents):
            _failure('PLUGIN_UNTRUSTED', 'Use plugins.activate with a registered author/package ID')
    if folder is not None:
        s = str(Path(folder).resolve())
        if s not in sys.path:
            sys.path.insert(0, s)
    where = f'module {mod!r}' + (f' in {folder}' if folder else '')
    # An earlier import does not give the legacy module precedence over a managed alias.
    if mod in sys.modules:
        meta = _static_meta(file) if file else None
        if not meta:
            meta = vars(sys.modules[mod]).get('PLUGIN')
        if isinstance(meta, dict) and meta.get('id'):
            claimed = _activate([meta['id']], allow_legacy=True)
            if claimed:
                return claimed[meta['id']]
    if mod not in sys.modules:                               # check the version needs before running any of its code
        f = _module_file(mod, folder) or _module_file(mod)
        meta = _static_meta(f) if f else None
        if meta is not None:
            meta = _validate(meta, where)
            claimed = _activate([meta['id']], allow_legacy=True)
            if claimed:
                return claimed[meta['id']]
            _check_toolkit(meta, where)
            for need in meta['requires']:                    # packs this one derives from, loaded first
                if need not in _LOADED:
                    load(need)
    elif folder is not None:
        have = getattr(sys.modules[mod], '__file__', '') or ''
        if have and Path(folder).resolve() not in Path(have).resolve().parents:
            warnings.warn(f'plugins.load: module {mod!r} is already imported from {have}; {folder} is not used',
                          PluginWarning, stacklevel=3)
    before = set(fx._REG)
    prev, plugin = _LOADING, None
    try:
        module = sys.modules.get(mod) or importlib.import_module(mod)
        meta = _validate(module.__dict__.get('PLUGIN'), where)
        if want_id is not None and meta['id'] != want_id:
            raise PluginError(f'{where}: PLUGIN["id"] is {meta["id"]!r}, expected {want_id!r}')
        _check_toolkit(meta, where)
        other = _LOADED.get(meta['id'])
        if other is not None and other.module != mod:
            raise PluginError(f'{where}: plugin id {meta["id"]!r} is already loaded from module {other.module!r} ({other.path})')
        if other is not None:                    # adopted while its module ran (register_effect / layer at import time)
            plugin = other
            plugin.origin = origin
        else:
            plugin = Plugin(meta['id'], meta['version'], mod, _top_folder(module), origin, meta['min_toolkit'], meta['doc'],
                            [], meta['layers'])
            _LOADED[plugin.id] = plugin
        _LOADING = plugin
        reg = module.__dict__.get('register')
        if callable(reg) and not module.__dict__.get('_k2d_registered'):
            module._k2d_registered = True
            reg()
    except PluginError:
        if plugin is not None:
            _LOADED.pop(plugin.id, None)
        raise
    except Exception as e:                                   # noqa: BLE001
        if plugin is not None:
            _LOADED.pop(plugin.id, None)
        raise PluginError(f'plugin {where} failed to load: {type(e).__name__}: {e}') from e
    finally:
        _LOADING = prev
    for eid in fx._REG:
        if eid not in before:
            _OWNER.setdefault(eid, plugin.id)
    for eid in meta['effects']:
        if eid in fx._REG:
            _OWNER.setdefault(eid, plugin.id)
        else:
            warnings.warn(f'plugin {plugin.id!r} declares effect {eid!r} in PLUGIN["effects"] but did not register it',
                          PluginWarning, stacklevel=3)
    plugin.effects = [eid for eid in fx._REG if _OWNER.get(eid) == plugin.id]
    return plugin


def _top_folder(module):
    """The sys.path folder that holds a module's top-level package ('' when unknown)."""
    top = sys.modules.get(module.__name__.split('.')[0], module)
    f = getattr(top, '__file__', None)
    if not f:
        return ''
    f = Path(f).resolve()
    return str(f.parent.parent if f.name == '__init__.py' else f.parent)


def loaded():
    """{plugin id: Plugin} of every plugin loaded in this session."""
    return dict(_LOADED)


def get(plugin_id):
    """The loaded `Plugin` with this id; PluginError when it is not loaded."""
    plugin_id = _LEGACY_IDS.get(plugin_id, plugin_id)
    if plugin_id not in _LOADED:
        raise PluginError(f'plugin {plugin_id!r} is not loaded (loaded: {sorted(_LOADED)}); call plugins.load({plugin_id!r})')
    return _LOADED[plugin_id]


def owner(effect_id):
    """Id of the plugin that owns effect `effect_id`, or None (built-in, or registered with plain `fx.register` outside a plugin)."""
    ref = effect_id if effect_id in fx._REG else fx._bound_ref(effect_id) or effect_id
    return _OWNER.get(ref)


# ---------------------------------------------------------------- attribution

def _adopt(globs):
    """The Plugin of a module that the user imported directly (its globals have PLUGIN): made a loaded plugin, origin 'import'."""
    name = globs.get('__name__', '')
    meta = globs.get('PLUGIN')
    top = sys.modules.get(name.split('.')[0])
    if meta is None and top is not None:
        meta = top.__dict__.get('PLUGIN')
    if meta is None:
        return None
    meta = _validate(meta, f'module {name!r}')
    if meta['id'] in _LOADED:
        return _LOADED[meta['id']]
    _check_toolkit(meta, f'module {name!r}')
    mod = name if globs.get('PLUGIN') is not None else name.split('.')[0]
    mod_obj = sys.modules.get(mod, top)
    p = Plugin(meta['id'], meta['version'], mod, _top_folder(mod_obj) if mod_obj is not None else '', 'import',
               meta['min_toolkit'], meta['doc'], [], meta['layers'])
    _LOADED[p.id] = p
    return p


def _plugin_of(plugin, globs=None):
    """Plugin from a Plugin / id / PLUGIN dict; None -> the plugin being loaded, else the PLUGIN of `globs`' module."""
    if isinstance(plugin, Plugin):
        return plugin
    if isinstance(plugin, dict):
        pid = plugin.get('id')
        if pid in _LOADED:
            return _LOADED[pid]
        if globs is not None and globs.get('PLUGIN') is plugin:
            return _adopt(globs)
        raise PluginError(f'plugin {pid!r} is not loaded: call plugins.load(...) first')
    if isinstance(plugin, str):
        return get(plugin)
    if plugin is not None:
        raise PluginError(f'expected a plugin id, Plugin or PLUGIN dict, got {plugin!r}')
    if _LOADING is not None:
        return _LOADING
    return _adopt(globs) if globs is not None else None


def register_effect(id, stage, params=(), doc='', factory=None, *, plugin=None, frame_dependent=True, version=0):
    """`fx.register` that also records the owner. Same arguments, plus `plugin` (id, `Plugin` or PLUGIN dict); default: the
    plugin being loaded by `load`, else the PLUGIN dict of the module that defines the builder (a plugin the user imported
    directly is then adopted as loaded, origin 'import'). With no plugin found the effect is registered unattributed."""
    reg = fx.register(id, stage, params, doc, factory, frame_dependent=frame_dependent, version=version)

    def deco(fn):
        p = _LOADING if fx._STAGING is not None else _plugin_of(plugin, getattr(fn, '__globals__', None))
        reg(fn)
        if fx._STAGING is not None:
            return fn
        if p is not None:
            _OWNER[id] = p.id
            if id not in p.effects:
                p.effects.append(id)
        return fn
    return deco


def tag(target, plugin):
    """Mark a layer / group / object as made by `plugin`: ``k2d_plugin = 'id@version'`` and ``"plugin": "id@version"`` in its
    ``k2d_source`` JSON (created when missing). An object that already has a ``k2d_plugin`` is left alone."""
    p = _plugin_of(plugin)
    o = getattr(target, 'obj', target)
    if OBJ_PROP in o:
        return o
    o[OBJ_PROP] = p.tag
    src = {}
    raw = o.get(SOURCE_PROP)
    if raw:
        try:
            src = json.loads(raw)
        except (TypeError, ValueError):
            src = {'value': str(raw)}
        if not isinstance(src, dict):
            src = {'value': src}
    src['plugin'] = p.tag
    o[SOURCE_PROP] = json.dumps(src)
    return o


@contextlib.contextmanager
def building(plugin=None, scene=None):
    """Context manager: every object created inside is tagged as made by `plugin` (see `tag`) and the scene's record is
    updated. `plugin`: id, `Plugin`, PLUGIN dict, or None for the plugin being loaded. Yields the Plugin. Nested blocks: the
    innermost plugin wins. Objects are only tagged when the block finishes without an exception."""
    p = _plugin_of(plugin)
    if p is None:
        raise PluginError('plugins.building(): no plugin given and none is loading; pass the plugin id')
    sc = scene or bpy.context.scene
    before = {o.as_pointer() for o in bpy.data.objects}
    yield p
    for o in bpy.data.objects:
        if o.as_pointer() not in before:
            tag(o, p)
    record(sc)


def layer(fn=None, *, plugin=None, kind=None):
    """Decorator for a plugin's layer builder: every call runs inside `building`, so the objects it makes carry the plugin.
    `kind`: written as ``k2d_kind`` on the returned layer's object (readback then reports it as the row's kind, as
    `bake.bake_layer` does with 'bake'); a group keeps ``'group'`` (core needs it). `plugin`: default the PLUGIN of the
    builder's module. A ``scene=`` keyword of the call is used for the record."""
    def deco(f):
        provider = _LOADING if fx._STAGING is not None else plugin
        @functools.wraps(f)
        def wrapper(*a, **kw):
            with building(_plugin_of(provider, f.__globals__), scene=kw.get('scene')):
                out = f(*a, **kw)
                o = getattr(out, 'obj', out)
                if kind and isinstance(o, bpy.types.ID) and o.get('k2d_kind') != 'group':
                    o['k2d_kind'] = kind
            if isinstance(provider, Plugin) and f.__name__ in provider.layers:
                _used(f'{provider.id}#{f.__name__}')
            return out
        wrapper.k2d_plugin_layer = kind or f.__name__
        return wrapper
    return deco(fn) if fn is not None else deco


# ---------------------------------------------------------------- the scene record

def _read(sc):
    raw = sc.get(SCENE_PROP)
    if not raw:
        return {}
    try:
        d = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def _split_tag(v):
    pid, at, ver = str(v).rpartition('@')
    return (pid, ver) if at else (str(v), '')


def require(scene, plugin):
    """Declare that `scene` needs `plugin` (loaded: id, `Plugin` or PLUGIN dict) even when nothing in it is attributed to the
    plugin yet (e.g. it only adds keys or drivers). `record` keeps such an entry (``"manual": true``) until it is deleted
    from ``scene['k2d_plugins']``."""
    p = _plugin_of(plugin)
    d = _read(scene)
    e = d.setdefault(p.id, {'effects': [], 'layers': []})
    e.update(version=p.version, module=p.module, path=p.path, manual=True)
    scene[SCENE_PROP] = json.dumps(d, sort_keys=True)
    return record(scene)


def _versions():
    revision = os.environ.get('B2D_CORE_REVISION', '')
    return dict(blender_version='.'.join(map(str, bpy.app.version)), core_version=TOOLKIT_VERSION,
                core_revision=revision if re.fullmatch('[0-9a-f]{7,64}', revision) else '')


def _saved_environment(sc):
    if ENV_PROP not in sc:
        return {}
    from .contracts import to_plain_dict
    from .lockfile import project_record_from_dict
    try:
        return to_plain_dict(project_record_from_dict(json.loads(sc[ENV_PROP])))
    except (KeyError, TypeError, ValueError):
        _failure('PROJECT_ENV_DRIFT', 'invalid scene environment record')


def _pinned_environment(sc):
    record = _saved_environment(sc)
    pinned = {p['id']: _identity(p) for p in record.get('plugins', ()) if '/' in p['id']}
    if pinned:
        for key, current in _versions().items():
            if current and record.get(key) and record[key] != current:
                _failure('PROJECT_ENV_DRIFT', f'{key} changed since the scene was saved')
    return pinned


def _scene_environment(sc, new, old):
    """Serialize an allowlist, never the legacy module path, user config or environment."""
    from .contracts import to_plain_dict
    from .lockfile import build_project_record
    history = _saved_environment(sc)
    previous = {p['id']: p for p in history.get('plugins', ())}
    records = {}
    incomplete = False
    for pid, entry in new.items():
        managed = entry.get('managed')
        if not managed:
            # Legacy history is incomplete. Never stamp today's installation onto an old record.
            incomplete = True
            if _ID.fullmatch(pid):
                version = previous.get(pid, old.get(pid, entry)).get('version', '')
                if not isinstance(version, str) or not re.fullmatch(r'[vV]?\d+(?:\.\d+){0,3}', version):
                    version = ''
                records[pid] = dict(id=pid, version=version, source='legacy')
            continue
        for name in (*entry.get('dependencies', {}), managed['id']):
            active = _ACTIVE.get(name)
            if not active:
                # A script can call record() on a reopened scene before ensure().
                # Preserve its existing evidence until the real installation is verified.
                return
            last = previous.get(name, {})
            if last and _identity(last) != _identity(active):
                _failure('PROJECT_ENV_DRIFT', f'{name} changed since the scene was saved')
            refs = set(active['capabilities'])
            # Rebuilding an old stack invokes no constructor. Pin its resolved
            # capabilities without claiming the script constructed them again.
            for eid in entry.get('effects', ()):
                ref = fx._bound_ref(eid) or eid
                if ref.startswith(name + '#') and _OWNER.get(ref) == name:
                    refs.add(ref)
            for ref in last.get('capabilities', ()):
                if isinstance(ref, str) and re.fullmatch(re.escape(name) + r'#[a-z][a-z0-9_]*', ref):
                    refs.add(ref)
            records[name] = dict(_identity(active), capabilities=sorted(refs))
            if not active['origin_id']:
                incomplete = True
    render = sc.render
    settings = {key: getattr(render, key) for key in
                ('engine', 'resolution_x', 'resolution_y', 'resolution_percentage', 'fps', 'fps_base')}
    versions = _versions()
    previous_revision = history.get('core_revision', '')
    if not versions['core_revision'] and re.fullmatch('[0-9a-f]{7,64}', previous_revision):
        versions['core_revision'] = previous_revision
    data = to_plain_dict(build_project_record(**versions, plugins=tuple(records.values()), render_settings=settings))
    if incomplete:
        data['incomplete'] = True
    sc[ENV_PROP] = json.dumps(data, sort_keys=True)


def record(scene=None):
    """Rewrite the scene's ``k2d_plugins`` from what is in it: plugins owning an effect in some stack, plugins tagged on an
    object, and `require`-d ones. Version / module / path come from the loaded plugin (the old entry when it is not loaded).
    Returns the dict. `ensure` calls it; call it yourself before saving with ``bpy.ops.wm.save_mainfile``."""
    sc = scene or bpy.context.scene
    old = _read(sc)
    old_owner = {eid: pid for pid, e in old.items() for eid in e.get('effects', [])}
    new = {}

    def entry(pid, ver=''):
        if pid not in new:
            canonical = _LEGACY_IDS.get(pid, pid)
            p, o = _LOADED.get(canonical), old.get(pid, {})
            new[pid] = {'version': p.version if p else o.get('version', ver), 'module': p.module if p else o.get('module', ''),
                        'path': p.path if p else o.get('path', ''), 'effects': [], 'layers': []}
            if pid in _LEGACY_IDS and o and not o.get('managed'):
                new[pid].update(version=o.get('version', ''), module=o.get('module', ''),
                                path=o.get('path', ''), migrated_to=canonical)
            elif o.get('migrated_to'):
                new[pid]['migrated_to'] = o['migrated_to']
            elif canonical in _ACTIVE or o.get('managed'):
                identity = _identity(_ACTIVE[canonical]) if canonical in _ACTIVE else o['managed']
                new[pid].update(managed=identity, module='', path='')
                if canonical in _DEPENDENCIES or 'dependencies' in o:
                    new[pid]['dependencies'] = _DEPENDENCIES.get(canonical, o.get('dependencies'))
            if o.get('manual'):
                new[pid]['manual'] = True
        return new[pid]
    for pid, e in old.items():
        if e.get('manual'):
            entry(pid)
    for o in sc.objects:
        t = o.get(OBJ_PROP)
        if t:
            pid, ver = _split_tag(t)
            entry(pid, ver)['layers'].append(o.name)
        raw = o.get(fx.PROP)
        if raw:
            for r in json.loads(raw):
                pid = owner(r['id'])
                if r['id'] not in fx._REG:
                    pid = old_owner.get(r['id']) or pid
                if pid:
                    e = entry(pid)
                    if r['id'] not in e['effects']:
                        e['effects'].append(r['id'])
    for e in new.values():
        e['effects'].sort()
        e['layers'].sort()
    _scene_environment(sc, new, old)
    if new:
        sc[SCENE_PROP] = json.dumps(new, sort_keys=True)
    elif SCENE_PROP in sc:
        del sc[SCENE_PROP]
    return new


def needed(scene=None):
    """{plugin id: recorded entry} the scene needs: its ``k2d_plugins`` plus plugins tagged on objects but not listed."""
    sc = scene or bpy.context.scene
    d = _read(sc)
    for o in sc.objects:
        t = o.get(OBJ_PROP)
        if t:
            pid, ver = _split_tag(t)
            e = d.setdefault(pid, {'version': ver, 'module': '', 'path': '', 'effects': [], 'layers': []})
            if o.name not in e.setdefault('layers', []):
                e['layers'].append(o.name)
    return d


class _NotFound(Exception):
    pass


def _auto_legacy(pid, mod, folder, origin):
    """Reopening a scene never grants permission to execute a recorded Python path."""
    from . import env
    from .contracts import trust_key
    if not mod or not all(part.isidentifier() for part in mod.split('.')):
        raise _NotFound(pid)
    entry = _module_file(mod, folder)
    if not entry:
        raise _NotFound(pid)
    paths = env.resolve_home()
    with env.package_access(paths):
        cfg = env.load_config(paths)
        try:
            source, digest = env.legacy_identity(entry)
            key = trust_key(pid, source)
        except (ValueError, OSError) as exc:
            _failure('PLUGIN_UNTRUSTED', f'{pid}: {exc}')
        if pid in cfg.disabled or cfg.trusted_digests.get(key) != digest:
            _failure('PLUGIN_UNTRUSTED', f'{pid}: review the legacy source and use b2d trust-legacy')
        meta = _static_meta(entry)
        if not meta or meta.get('id') != pid:
            _failure('PLUGIN_UNTRUSTED', f'{pid}: entry identity mismatch')
        if any(dep not in _LOADED for dep in meta.get('requires', ())):
            _failure('PLUGIN_UNTRUSTED', f'{pid}: explicitly load reviewed legacy dependencies first')
        # Never let an earlier sys.path entry or an imported parent redirect the verified source.
        if folder is not None:
            location = str(Path(folder).resolve())
            sys.path.insert(0, location)
        else:
            location = None
        try:
            actual = _module_file(mod)
            if not actual or actual.resolve() != entry.resolve():
                _failure('SOURCE_CONFLICT', f'{pid}: import does not match approved entry')
            for n in range(1, len(mod.split('.')) + 1):
                name = '.'.join(mod.split('.')[:n])
                if name in sys.modules:
                    existing = getattr(sys.modules[name], '__file__', None)
                    wanted = _module_file(name, folder)
                    if not existing or not wanted or Path(existing).resolve() != wanted.resolve():
                        _failure('SOURCE_CONFLICT', f'{pid}: another version is already imported')
            return _load_module(mod, folder, origin, want_id=pid)
        finally:
            if location is not None and location in sys.path:
                sys.path.remove(location)


def _find_and_load(pid, e):
    cands = [c for c in _path_candidates() if c['id'] == pid]
    cands.sort(key=lambda c: c['version'] != e.get('version'))     # an exact version first, else the first folder
    cands += [c for c in _entry_point_candidates() if c['id'] == pid]
    if cands:
        c = cands[0]
        return _auto_legacy(pid, c['module'], c['path'] or None, c['origin'])
    mod = e.get('module') or ''
    if mod and (mod in sys.modules or _module_file(mod) is not None):
        return _auto_legacy(pid, mod, None, 'name')
    folder = e.get('path') or ''
    if mod and folder and _module_file(mod, folder) is not None:
        return _auto_legacy(pid, mod, folder, 'recorded')
    raise _NotFound(pid)


def _looked_in(missing):
    sp = _env_path()
    local = _local_roots()
    eps = _entry_point_candidates()
    lines = ['looked in:',
             f'  - ${ENV}: ' + (', '.join(f'{p}' + ('' if p.is_dir() else ' (not a folder)') for p in sp) if sp else 'not set'),
             '  - project k2d_local folders (forge.use(...), or next to the .blend): ' + (', '.join(str(p) for p in local) if local else 'none found'),
             f'  - Python entry points of group {GROUP!r}: ' + (', '.join(c['id'] for c in eps) if eps else 'none installed'),
             '  - sys.path, for the recorded module name']
    for pid, e in missing.items():
        if e.get('path'):
            f = Path(e['path'])
            state = 'missing' if not f.is_dir() else f'no module {e.get("module")!r} in it'
            lines.append(f'  - {pid}: the folder recorded when the scene was saved: {f} ({state})')
    lines.append(f'fix: put the folder that holds the plugin on ${ENV} (os.pathsep separated), install it with a '
                 f'{GROUP!r} entry point, or call plugins.load(path) before rendering')
    return '\n'.join(lines)


def _missing_text(missing, sc):
    n = len(missing)
    out = [f'scene {sc.name!r} needs {n} plugin{"s" if n > 1 else ""} that cannot be found:']
    for pid, e in sorted(missing.items()):
        out.append(f'  - {pid} {e.get("version") or "?"} (module {e.get("module") or "?"!r}; effects: '
                   f'{", ".join(e.get("effects") or []) or "none"}; layers: {", ".join(e.get("layers") or []) or "none"})')
    return '\n'.join(out) + '\n' + _looked_in(missing)


def ensure(scene=None):
    """Make sure every plugin the scene needs is loaded, then refresh its record. Called by `bake.ensure` (so by `core.render`
    and `core.save`); call it yourself after opening a .blend when you edit the stack before rendering.

    1. Each plugin in ``k2d_plugins`` / tagged on an object that is not loaded is searched for (module docstring order)
       and loaded with local permission. Missing ones raise one `PluginError` listing them (version, module, effects, layers) and every place
       looked in.
    2. Effect ids in a stack that nobody registered and no record names (a scene from before plugins) are looked up in the
       PLUGIN['effects'] of discovered plugins, which are loaded. What is still unknown is left to fx (its usual error).
    3. For managed plugins, including legacy aliases, a different saved version fails before import.
       Unmanaged legacy plugins retain their `PluginWarning` in `last_warnings` on version changes.
    4. `record(scene)`. Returns {id: Plugin} of the plugins the scene uses."""
    global last_warnings
    sc = scene or bpy.context.scene
    need = needed(sc)
    pinned = _pinned_environment(sc)
    activated = _activate(list(need), need, allow_legacy=True, pinned=pinned) if need or pinned else {}
    missing = {}
    for pid, e in need.items():
        if pid in _LOADED or pid in activated:
            continue
        try:
            _find_and_load(pid, e)
        except _NotFound:
            missing[pid] = e
    if missing:
        raise PluginError(_missing_text(missing, sc))
    unknown = set()
    for o in sc.objects:
        raw = o.get(fx.PROP)
        if raw:
            unknown |= {r['id'] for r in json.loads(raw) if r['id'] not in fx._REG and r['id'] not in fx._LEGACY_REFS}
    unknown -= fx.load_builtin(unknown)     # built-in modules such as comp first
    if unknown:
        for c in _path_candidates() + _entry_point_candidates():
            if c['id'] not in _LOADED and unknown & set(c['effects']):
                _auto_legacy(c['id'], c['module'], c['path'] or None, c['origin'])
                unknown -= set(fx._REG)
    msgs = []
    for pid, e in sorted(need.items()):
        p, want = get(pid), str(e.get('version') or '')
        if want and want != p.version:
            a, b = _vt(want), _vt(p.version)
            how = ('the major version differs: the picture may change' if a and b and a[0] != b[0]
                   else 'the picture should be the same; check it')
            msgs.append(f'scene {sc.name!r} was made with plugin {pid} {want}; loaded {p.version} (from {p.path or p.module}): {how}')
    last_warnings = msgs
    for m in msgs:
        warnings.warn(m, PluginWarning, stacklevel=2)
    rec = record(sc)
    return {pid: get(pid) for pid in rec if pid in _LOADED or pid in activated}
