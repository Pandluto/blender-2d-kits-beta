# SPDX-License-Identifier: GPL-3.0-or-later
"""Read JSON v1 and legacy PLUGIN metadata without importing the plugin."""
import ast
from dataclasses import replace
import json
import math
import re
from pathlib import Path

from . import contracts as c


class ManifestError(ValueError):
    """A declaration error with machine-readable diagnostics."""

    def __init__(self, *diagnostics: c.Diagnostic):
        self.diagnostics = diagnostics
        super().__init__('; '.join(f'{d.field}: {d.message}' for d in diagnostics))


def _error(field, message, code='MANIFEST_INVALID_JSON'):
    raise ManifestError(c.Diagnostic(code, 'error', message, field=field))


def _required(data, key, prefix=''):
    if key not in data:
        _error(prefix + key, 'required field missing', 'MANIFEST_MISSING_FIELD')
    return data[key]


def _text(value, field):
    if not isinstance(value, str) or not value.strip():
        _error(field, 'expected a non-empty string')
    try:
        value.encode('utf-8')
    except UnicodeError:
        _error(field, 'invalid Unicode string')
    return value


def _names(values, field, *, legacy=False):
    if not isinstance(values, (list, tuple) if legacy else list):
        _error(field, 'expected a list of strings')
    return tuple(_text(v, field) for v in values)


def _checked(func, value, field, code='MANIFEST_INVALID_ID'):
    try:
        return func(value)
    except ValueError as exc:
        _error(field, str(exc), code)


def _relative(value, field, root, *, optional=False):
    value = _checked(c.portable_path, value, field, 'MANIFEST_PATH_ESCAPE')
    parts = value.split('/')
    if any(part.casefold() == '__pycache__' for part in parts) or parts[-1].lower().endswith('.pyc'):
        _error(field, 'generated file outside the package digest', 'MANIFEST_PATH_ESCAPE')
    if root is None:
        return value
    candidate = root
    try:
        for part in parts:
            parent = candidate
            candidate /= part
            # A Windows 8.3 alias may point at a cache directory whose
            # spelled-out name would have failed the generated-path check.
            if '~' in part and candidate.exists() and part not in {p.name for p in parent.iterdir()}:
                _error(field, 'ambiguous short package path', 'MANIFEST_PATH_ESCAPE')
            if candidate.is_symlink() or candidate.is_junction():
                _error(field, 'link in package path', 'MANIFEST_PATH_ESCAPE')
        if not candidate.resolve().is_relative_to(root):
            _error(field, 'path outside the package', 'MANIFEST_PATH_ESCAPE')
        if not candidate.is_file():
            if optional and not candidate.exists():
                return ''
            _error(field, 'declared file not found', 'MANIFEST_MISSING_FIELD')
        if candidate.stat().st_nlink != 1:
            _error(field, 'hard link in package path', 'MANIFEST_PATH_ESCAPE')
    except OSError:
        _error(field, 'cannot inspect package path', 'MANIFEST_PATH_ESCAPE')
    return value


def _root(directory):
    directory = Path(directory)
    if directory.is_symlink() or directory.is_junction() or not directory.is_dir():
        _error('package_dir', 'expected a package directory without links', 'MANIFEST_PATH_ESCAPE')
    return directory.resolve()


def _capability(raw, prefix, plugin_id, root):
    if not isinstance(raw, dict):
        _error(prefix, 'expected a capability object')
    for key in ('id', 'name', 'type'):
        _text(_required(raw, key, prefix), prefix + key)
    _checked(c.parse_capability_ref, plugin_id + '#' + raw['id'], prefix + 'id')
    kind = _checked(c.CapabilityType, raw['type'], prefix + 'type', 'MANIFEST_INVALID_JSON')
    args = {}
    for key in ('keywords', 'keyable', 'runtime', 'operations', 'depends_on'):
        if key in raw:
            args[key] = _names(raw[key], prefix + key)
    for key in ('input', 'output', 'loader', 'summary', 'preview_mode', 'pixel_format', 'time_base'):
        if key in raw:
            args[key] = _text(raw[key], prefix + key)
    for key, choices in (('preview_mode', ('array', 'scene', 'none')),
                         ('time_base', ('frame', 'seconds', 'static'))):
        if key in args and args[key] not in choices:
            _error(prefix + key, 'expected one of ' + ', '.join(choices))
    if kind == c.CapabilityType.ASSET:
        for key in ('asset', 'loader'):
            _required(raw, key, prefix)
    for key in ('docs', 'example', 'asset', 'preview'):
        if key in raw:
            args[key] = _relative(raw[key], prefix + key, root, optional=key == 'preview')
    if 'fps' in raw:
        fps = raw['fps']
        if type(fps) not in (float, int) or not 0 < fps < math.inf:
            _error(prefix + 'fps', 'expected a finite positive frame rate')
        args['fps'] = fps
    if 'duration_frames' in raw:
        frames = raw['duration_frames']
        if type(frames) is not int or frames <= 0:
            _error(prefix + 'duration_frames', 'expected a positive integer')
        args['duration_frames'] = frames
    return c.Capability(raw['id'], raw['name'], kind, **args)


def validate_manifest(data: dict, *, package_dir: Path | None = None) -> c.Manifest:
    """Validate a v1 JSON object. Supplying the package root also checks declared files."""
    if not isinstance(data, dict):
        _error('plugin.json', 'expected a JSON object')
    schema = _required(data, 'schema_version')
    if type(schema) is not int or schema != 1:
        _error('schema_version', 'expected integer 1', 'MANIFEST_UNKNOWN_SCHEMA')
    for key in ('source', 'origin_id', 'trusted', 'trusted_digests', 'enabled', 'digest'):
        if key in data:
            _error(key, 'installation state cannot be declared by a package')
    pid = _required(data, 'id')
    _checked(c.parse_plugin_id, pid, 'id')
    version = _required(data, 'version')
    for key in ('version', 'min_core'):
        if key in data:
            _checked(c.parse_semver, data[key], key, 'MANIFEST_INVALID_JSON')
    aliases = _names(data.get('legacy_ids', []), 'legacy_ids')
    for alias in aliases:
        _checked(c.parse_legacy_id, alias, 'legacy_ids')
    if len(aliases) != len(set(aliases)):
        _error('legacy_ids', 'duplicate legacy ID', 'MANIFEST_INVALID_ID')
    requires = data.get('requires', {})
    if not isinstance(requires, dict):
        _error('requires', 'expected a dependency ID to version mapping')
    for dep, spec in requires.items():
        _checked(c.parse_plugin_id, dep, 'requires')
        try:
            c.match_version_spec('0.0.0', spec)
        except ValueError as exc:
            _error('requires.' + dep, str(exc))
    root = _root(package_dir) if package_dir is not None else None
    docs = _relative(_required(data, 'docs'), 'docs', root)
    entry = _relative(data['entry'], 'entry', root) if 'entry' in data else ''
    if entry and not entry.endswith('.py'):
        _error('entry', 'expected a Python source file')
    items = _required(data, 'capabilities')
    if not isinstance(items, list) or not items:
        _error('capabilities', 'expected a non-empty list', 'MANIFEST_MISSING_FIELD')
    capabilities = {}
    for index, raw in enumerate(items):
        prefix = f'capabilities[{index}].'
        cap = _capability(raw, prefix, pid, root)
        if cap.id in capabilities:
            _error(prefix + 'id', 'duplicate capability ID', 'MANIFEST_DUPLICATE_CAPABILITY')
        capabilities[cap.id] = cap
    if not entry and any(cap.type in ('effect', 'layer') for cap in capabilities.values()):
        _error('entry', 'effects and layer builders require a Python entry', 'MANIFEST_MISSING_FIELD')
    labels = {k: _text(data[k], k) for k in ('display_name', 'category') if k in data}
    if not all(v.isprintable() for v in labels.values()):
        _error('display_name/category', 'expected printable labels')
    return c.Manifest(schema, pid, version, docs, tuple(capabilities.values()), data.get('min_core', ''),
                      dict(requires), entry, root_dir=str(root) if root else '', legacy_ids=aliases, **labels)


def _legacy_literal(path):
    tree = ast.parse(path.read_text(encoding='utf-8-sig'), filename=path.name)
    result = None
    for node in tree.body:
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets = (node.target,)
        else:
            continue
        if not any(isinstance(t, ast.Name) and t.id == 'PLUGIN' for t in targets):
            continue
        if result is not None:
            _error('PLUGIN', 'ambiguous legacy declarations')
        try:
            result = ast.literal_eval(node.value)
        except (ValueError, SyntaxError, TypeError):
            _error('PLUGIN', 'expected a literal dictionary')
        if not isinstance(result, dict):
            _error('PLUGIN', 'expected a literal dictionary')
    return result


def _legacy(meta, root, entry):
    # Keep the legacy loader's numeric-prefix rule for e.g. "v1.2" and "1.0rc1".
    pid = _checked(c.parse_legacy_id, _required(meta, 'id'), 'id')
    version = _required(meta, 'version')
    minimum = meta.get('min_toolkit') or ''
    for key, value in [('version', version), ('min_toolkit', minimum)]:
        if key == 'min_toolkit' and not value:
            continue
        if not isinstance(value, str) or not re.match(r'\s*v?\d+', value):
            _error(key, 'expected a legacy version with a numeric prefix')
    groups = {}
    types = {'effects': c.CapabilityType.EFFECT, 'layers': c.CapabilityType.LAYER}
    for key in types:
        groups[key] = _names(meta.get(key) or (), key, legacy=True)
    caps = [c.Capability(name, name, kind)
            for key, kind in types.items()
            for name in groups[key]]
    return c.Manifest(1, pid, version, '', tuple(caps), minimum, entry=entry,
                      root_dir=str(root), source_kind='legacy_ast', legacy_doc=str(meta.get('doc') or ''),
                      legacy_requires=_names(meta.get('requires') or (), 'requires', legacy=True),
                      legacy_effects=groups['effects'], legacy_layers=groups['layers'])


def _parse_legacy(path):
    try:
        return _legacy_literal(path)
    except ManifestError:
        raise
    except (SyntaxError, OSError, RecursionError, ValueError):
        _error('PLUGIN', 'could not parse the legacy Python entry')


def read_legacy_manifest(entry_file: Path, *, package_dir: Path | None = None) -> c.Manifest:
    """Extract an old top-level literal PLUGIN without importing its module."""
    path = Path(entry_file).absolute()
    root = _root(package_dir if package_dir is not None else path.parent)
    try:
        entry = path.relative_to(root).as_posix()
    except ValueError:
        _error('entry', 'legacy entry outside package', 'MANIFEST_PATH_ESCAPE')
    _relative(entry, 'entry', root)
    meta = _parse_legacy(path)
    if meta is None:
        _error('PLUGIN', 'no literal legacy declaration', 'MANIFEST_MISSING_FIELD')
    return _legacy(meta, root, entry)


def _unique_dict(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            _error('plugin.json', 'duplicate JSON key')
        result[key] = value
    return result


def _reject_constant(_):
    _error('plugin.json', 'non-finite JSON number')


def read_manifest(package_dir: Path) -> c.Manifest:
    """Read a package or legacy .py file. Existing JSON always takes precedence."""
    path = Path(package_dir)
    if path.suffix == '.py' and path.is_file():
        return read_legacy_manifest(path)
    root = _root(path)
    declaration = root / 'plugin.json'
    if not declaration.exists(follow_symlinks=False):
        return read_legacy_manifest(root / '__init__.py', package_dir=root)
    _relative('plugin.json', 'plugin.json', root)
    try:
        data = json.loads(declaration.read_text(encoding='utf-8'), object_pairs_hook=_unique_dict,
                          parse_constant=_reject_constant)
    except ManifestError:
        raise
    except (OSError, ValueError, RecursionError):
        _error('plugin.json', 'expected valid UTF-8 JSON')
    current = validate_manifest(data, package_dir=root)
    if not current.entry:
        return current
    meta = _parse_legacy(root / current.entry)
    if meta is None:
        return current
    legacy = _legacy(meta, root, current.entry)
    declared = {cap.id: cap.type for cap in current.capabilities}
    if (legacy.id not in current.legacy_ids or legacy.version != current.version
            or any(declared.get(cap.id) != cap.type for cap in legacy.capabilities)):
        _error('legacy_ids', 'legacy identity, version or registration mismatch', 'MANIFEST_LEGACY_MISMATCH')
    return replace(current, legacy_effects=legacy.legacy_effects, legacy_layers=legacy.legacy_layers,
                   legacy_requires=legacy.legacy_requires, legacy_doc=legacy.legacy_doc)


def inspect_manifest(package_dir: Path) -> tuple[c.Manifest | None, tuple[c.Diagnostic, ...]]:
    """Inspect one package and turn failures into diagnostics for a batch scanner."""
    try:
        return read_manifest(package_dir), ()
    except ManifestError as exc:
        return None, exc.diagnostics
    except (OSError, ValueError, RecursionError):
        return None, (c.Diagnostic('PACKAGE_INVALID', 'error', 'cannot read package'),)
