# SPDX-License-Identifier: GPL-3.0-or-later
"""Portable project records. A lock describes inputs and never grants execution."""
from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

from . import contracts as c

_CHANNELS = {'', 'core', 'bundled', 'local', 'zip', 'git', 'registry', 'legacy'}
_SETTINGS = {
    'engine', 'resolution', 'resolution_x', 'resolution_y', 'resolution_percentage',
    'fps', 'fps_base', 'width', 'height', 'frame_start', 'frame_end', 'frame_step',
    'device', 'backend', 'seed', 'samples', 'color_mode', 'color_depth', 'file_format',
    'view_transform', 'look', 'exposure', 'gamma', 'film_transparent',
}
_STEPS = [
    'Restore the recorded core, Blender, packages, inputs and settings, then inspect again.',
    'Check local permissions separately and compare representative frames before rendering.',
    'For an intentional migration, work on a copy and save its outputs under a new run ID.',
]


def _sequence(values):
    if not isinstance(values, (list, tuple)):
        raise ValueError('expected a list in the project record')
    return values


def _token(value):
    # Only public identifiers, never a path, URL, shell argument or command line.
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_.+-]*', value):
        raise ValueError('invalid project identifier')
    return value


def _origin(value):
    if not isinstance(value, str):
        raise ValueError('invalid origin')
    if value and not re.fullmatch(r'[A-Za-z0-9_]+:[A-Za-z0-9_.-]+', value):
        # Opaque comparison for non-local provider identifiers. Never export
        # a repository URL, a user's checkout path or a credential.
        return 'redacted:' + hashlib.sha256(value.encode('utf-8')).hexdigest()
    return value


def _digest(value):
    if not isinstance(value, str) or not re.fullmatch(r'sha256:[0-9a-f]{64}', value):
        raise ValueError('invalid project digest')
    return value


def _settings(raw):
    if not isinstance(raw, dict):
        raise ValueError('expected render settings')
    result = {}
    for key in sorted(_SETTINGS.intersection(raw)):
        value = raw[key]
        if key == 'resolution' and isinstance(value, (list, tuple)):
            if len(value) != 2 or not all(type(n) is int for n in value):
                raise ValueError('expected a resolution pair')
            value = list(value)
        elif isinstance(value, str):
            if not re.fullmatch(r'[\w .+-]{1,128}', value):
                raise ValueError('expected a public render setting')
        elif value is not None and type(value) not in (int, bool):
            if not isinstance(value, float) or not math.isfinite(value):
                raise ValueError('invalid render setting')
        result[key] = value
    return result


def _plugin(row, *, from_disk=False):
    if isinstance(row, c.RecordedPlugin):
        row = c.to_plain_dict(row)
    if not isinstance(row, dict):
        raise ValueError('expected a plugin record')
    pid = row.get('id')
    if isinstance(pid, str) and '/' in pid:
        c.parse_plugin_id(pid)
    else:
        c.parse_legacy_id(pid)
    version = _token(row.get('version', ''))
    if '/' in pid and version:
        c.parse_semver(version)
    source = _token(row.get('source', ''))
    if source not in _CHANNELS:
        raise ValueError('unknown plugin source')
    digest = row.get('digest', '')
    if from_disk and row.get('root_dir'):
        actual = c.compute_package_digest(Path(row['root_dir']))
        if digest and digest != actual:
            raise ValueError('plugin changed while collecting the project record')
        digest = actual
    if digest != '':
        _digest(digest)
    refs = _sequence(row.get('capabilities', ()))
    for ref in refs:
        if c.parse_capability_ref(ref).plugin_id != pid:
            raise ValueError('capability does not belong to this plugin')
    return c.RecordedPlugin(pid, version, source, _origin(row.get('origin_id', '')),
                            _token(row.get('revision', '')), digest, tuple(sorted(set(refs))))


def _resources(values, label, *, root=None, from_disk=False):
    items = {}
    for row in _sequence(values):
        if isinstance(row, dict):
            name, digest = c.portable_path(row.get(label)), _digest(row.get('digest'))
        elif from_disk and isinstance(row, (str, Path)):
            file = Path(row)
            if not file.is_absolute() and root is not None:
                file = root / file
            file = file.resolve(strict=True)
            name = file.name
            if label == 'path' and root is not None and file.is_relative_to(root):
                name = file.relative_to(root).as_posix()
            name = c.portable_path(name)
            with file.open('rb') as stream:
                digest = 'sha256:' + hashlib.file_digest(stream, 'sha256').hexdigest()
        else:
            raise ValueError('expected a resource digest')
        if label == 'name' and '/' in name:
            raise ValueError('expected a font filename')
        if name in items and items[name] != digest:
            raise ValueError('ambiguous project resource')
        items[name] = digest
    return tuple({label: name, 'digest': items[name]} for name in sorted(items))


def _record(data, *, root=None, from_disk=False):
    if not isinstance(data, dict) or type(data.get('schema_version')) is not int or data['schema_version'] != 1:
        raise ValueError('expected a version 1 project record')
    rows = tuple(_plugin(p, from_disk=from_disk) for p in _sequence(data.get('plugins')))
    if len({p.id for p in rows}) != len(rows):
        raise ValueError('duplicate plugin ID')
    return c.ProjectRecord(
        1, _token(data.get('blender_version', '')), _token(data.get('core_version', '')),
        _token(data.get('core_revision', '')), tuple(sorted(rows, key=lambda p: p.id)),
        _settings(data.get('render_settings', {})),
        _resources(data.get('assets', ()), 'path', root=root, from_disk=from_disk),
        _resources(data.get('fonts', ()), 'name', root=root, from_disk=from_disk))


def build_project_record(*, blender_version: str, core_version: str, core_revision: str = '',
                         plugins: tuple[dict, ...] = (), render_settings: dict | None = None,
                         assets: tuple[Path | dict, ...] = (), fonts: tuple[Path | dict, ...] = (),
                         project_root: Path | None = None) -> c.ProjectRecord:
    """Hash supplied files or use digests captured during the run."""
    root = Path(project_root).resolve(strict=True) if project_root is not None else None
    return _record(dict(schema_version=1, blender_version=blender_version, core_version=core_version,
                        core_revision=core_revision, plugins=plugins, render_settings=render_settings or {},
                        assets=assets, fonts=fonts), root=root, from_disk=True)


def project_record_from_dict(data: dict) -> c.ProjectRecord:
    """Decode a scene or lock without resolving any paths stored in its data."""
    return _record(data)


def write_lockfile(record: c.ProjectRecord, path: Path) -> Path:
    """Publish a complete lock at a new path, preserving any existing lock."""
    payload = c.to_plain_dict(project_record_from_dict(c.to_plain_dict(record)))
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False, mode='w', encoding='utf-8', newline='\n') as tmp:
        staged = Path(tmp.name)
        json.dump(payload, tmp, sort_keys=True, indent=2, ensure_ascii=False, allow_nan=False)
        tmp.write('\n')
    try:
        if os.name == 'nt':
            staged.rename(path)  # Windows rename cannot replace an existing file
        else:
            os.link(staged, path)
    finally:
        staged.unlink(missing_ok=True)
    return path


def read_lockfile(path: Path) -> c.ProjectRecord:
    """Read a saved v1 document without importing code or changing the project."""
    return project_record_from_dict(json.loads(Path(path).read_text(encoding='utf-8')))


def read_legacy_k2d_plugins(raw_json: str) -> tuple[c.ProjectRecord, list[c.Diagnostic]]:
    """Preserve historical IDs and managed identities without inventing missing evidence."""
    raw = json.loads(raw_json)
    if not isinstance(raw, dict):
        raise ValueError('expected a k2d_plugins mapping')
    records, warnings = [], []
    for pid, row in raw.items():
        if not isinstance(row, dict):
            raise ValueError('invalid legacy plugin record')
        item = row.get('managed')
        if isinstance(item, dict) and item.get('id') == pid:
            records.append(_plugin(item))
        else:
            records.append(_plugin(dict(id=pid, version=row.get('version', ''), source='legacy')))
            warnings.append(c.Diagnostic('PROJECT_ENV_DRIFT', 'warning',
                                        'Missing historical origin and digest', plugin_id=pid))
    warnings.append(c.Diagnostic('PROJECT_ENV_DRIFT', 'warning', 'Legacy scene lacks the full environment'))
    return _record(dict(schema_version=1, plugins=records)), warnings


def compare_environment(recorded: c.ProjectRecord, current: c.ProjectRecord) -> dict:
    """Compare actual dependencies. Unrelated installed packages do not affect a run."""
    groups = {name: [] for name in ('missing', 'versions', 'digests', 'sources', 'core',
                                     'render_settings', 'assets', 'fonts')}
    local = {p.id: p for p in current.plugins}
    for old in recorded.plugins:
        new = local.get(old.id)
        if new is None:
            groups['missing'].append(old.id)
            continue
        if not old.version or old.version != new.version or (old.revision and old.revision != new.revision):
            groups['versions'].append(old.id)
        if not old.digest or old.digest != new.digest:
            groups['digests'].append(old.id)
        if not old.source or not old.origin_id or (old.source, old.origin_id) != (new.source, new.origin_id):
            groups['sources'].append(old.id)
    for field in ('core_version', 'blender_version', 'core_revision'):
        old = getattr(recorded, field)
        if not old and field == 'core_revision':
            continue
        if not old or old != getattr(current, field):
            groups['core'].append(field)
    for key in recorded.render_settings:
        if key not in current.render_settings or recorded.render_settings[key] != current.render_settings[key]:
            groups['render_settings'].append(key)
    for group, field in (('assets', 'path'), ('fonts', 'name')):
        actual = {row[field]: row['digest'] for row in getattr(current, group)}
        for row in getattr(recorded, group):
            if actual.get(row[field]) != row['digest']:
                groups[group].append(row[field])
    changes = [f'{key}: {name}' for key, values in groups.items() for name in values]
    diagnostics = [c.Diagnostic('PROJECT_ENV_DRIFT', 'error', item) for item in changes]
    return dict(ok=not changes, status='PROJECT_ENV_DRIFT' if changes else 'match', **groups,
                differences=changes, diagnostics=diagnostics, steps=list(_STEPS) if changes else [])
