# SPDX-License-Identifier: GPL-3.0-or-later
"""Offline, explicit package management. Never import a package being managed."""
from contextlib import nullcontext
from dataclasses import replace
from functools import wraps
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory
from uuid import uuid4
import zipfile
import zlib

from .. import env
from ..contracts import (CommandResult, Diagnostic, ERROR_CODES, compute_package_digest,
                         match_version_spec, parse_plugin_id, portable_path, trust_key)
from ..manifest import ManifestError, read_manifest
from . import _bundle
from ._archive import prepare, write_zip


class _Conflict(ValueError):
    code = 'PACKAGE_TARGET_CONFLICT'


def command(fn):
    """Convert expected management failures to structured CLI diagnostics."""
    @wraps(fn)
    def run(*args, **kwargs):
        try:
            data = fn(*args, **kwargs)
            if isinstance(data, CommandResult):
                return data
            return CommandResult(True, fn.__name__, 0, fn.__doc__, data)
        except ManifestError as exc:
            diagnostics = exc.diagnostics
        except (ValueError, OSError, zipfile.BadZipFile, EOFError, zlib.error,
                NotImplementedError, env.PackageInUse) as exc:
            diagnostics = (Diagnostic(getattr(exc, 'code', 'PACKAGE_INVALID'), 'error', str(exc)),)
        d = diagnostics[0]
        return CommandResult(False, fn.__name__, ERROR_CODES.get(d.code, 1), d.message,
                             diagnostics=diagnostics)
    return run


@command
def pack(root, *, output=None, dry_run=False):
    """Export the files explicitly selected in pack-files.txt."""
    source = Path(root).absolute()
    with TemporaryDirectory() as tmp:
        tree = Path(tmp) / 'package'
        manifest, data = prepare(source, tree, export=True)
        slug = manifest.id.split('/')[1]
        out = Path(output).absolute() if output else source.parent / f'{slug}-{manifest.version}.zip'
        if out.resolve().is_relative_to(source.resolve()) or os.path.lexists(out):
            raise _Conflict('choose an unused output outside the source folder')
        if not dry_run:
            write_zip(out, tree, slug, data['files'])
        return dict(data, output=str(out), dry_run=dry_run)


def _target(paths, plugin_id):
    parse_plugin_id(plugin_id)
    portable_path(plugin_id)
    plugins = Path(paths.plugins_dir)
    target = plugins / plugin_id
    for path in (plugins, target.parent, target):
        if path.is_symlink() or path.is_junction():
            raise _Conflict('linked installation path')
    if target.resolve() != Path(paths.home).resolve() / 'plugins' / plugin_id:
        raise _Conflict('outside managed root')
    return target


def _dependents(paths, cfg, plugin_id, version=None):
    """Report the reverse dependency closure, even when a chain contains cycles."""
    deps = {}
    roots = env.package_dirs(paths)
    sources = env.package_origins(roots, paths)
    for path in roots:
        try:
            m = read_manifest(path)
        except (ManifestError, OSError):
            continue
        if m.id == plugin_id:
            continue
        selected = cfg.selected_sources.get(m.id)
        if selected and sources.get(path, (None, None))[1] != selected:
            continue
        # Include discovered development packages, even if their files are not managed.
        deps.setdefault(m.id, []).append(m.requires)
    affected = {name for name, requirements in deps.items() for req in requirements
                if plugin_id in req and (not version or not match_version_spec(version, req[plugin_id]))}
    while more := {name for name, requires in deps.items() for req in requires if affected.intersection(req)} - affected:
        affected.update(more)
    return sorted(affected)


def _config_hash(path):
    if path.is_symlink() or path.is_junction():
        raise _Conflict('linked configuration')
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None


def _recover(paths):
    """Undo every member, including transactions left by the single-package CLI."""
    home = Path(paths.home)
    journal = home / '.transaction.json'
    if not journal.exists():
        return False
    tx = json.loads(journal.read_text('utf-8'))
    if (not isinstance(tx, dict) or not re.fullmatch(r'[a-f0-9]{32}', str(tx.get('token')))
            or type(tx.get('had_config')) is not bool or 'config_before' not in tx or 'config_after' not in tx):
        raise _Conflict('invalid package transaction')
    work = home / ('.swap-' + tx['token'])
    if not work.is_dir() or work.is_symlink() or work.is_junction():
        raise _Conflict('missing transaction directory')
    config = Path(paths.config_file)
    saved = work / 'config'
    present = _config_hash(config)
    if present not in (tx['config_before'], tx['config_after']):
        raise _Conflict('configuration changed since interruption, preserve both versions before recovery')
    if tx['had_config'] and present != tx['config_before'] and _config_hash(saved) != tx['config_before']:
        raise _Conflict('missing or changed configuration backup')
    records = tx.get('members', [tx])
    if not isinstance(records, list) or not records:
        raise _Conflict('invalid transaction members')
    # Check all targets before moving anything. A second interruption can resume these renames.
    moves = []
    seen = set()
    for i, rec in enumerate(records):
        if (not isinstance(rec, dict) or not isinstance(rec.get('id'), str) or rec['id'] in seen
                or type(rec.get('had_old')) is not bool or 'digest' not in rec):
            raise _Conflict('invalid transaction member')
        seen.add(rec['id'])
        target = _target(paths, rec['id'])
        slot = work / str(i) if 'members' in tx else work
        backup, staged = slot / 'previous', slot / 'next'
        for path in (slot, backup, staged):
            if path.is_symlink() or path.is_junction():
                raise _Conflict('linked transaction path')
        if not slot.is_dir():
            raise _Conflict('missing transaction slot')
        if backup.exists() or (not rec['had_old'] and not staged.exists()):
            if target.exists():
                if staged.exists() or compute_package_digest(target) != rec['digest']:
                    raise _Conflict('target changed during recovery')
                moves.append((target, staged))
            if backup.exists():
                moves.append((backup, target))
        elif rec['had_old'] and not target.is_dir():
            raise _Conflict('missing original package')
    for src, dst in moves:
        src.rename(dst)
    if present != tx['config_before']:
        if tx['had_config']:
            saved.replace(config)
        else:
            config.unlink(missing_ok=True)
    journal.unlink()
    shutil.rmtree(work, ignore_errors=True)
    return True


@command
def recover(paths):
    """Restore the previous complete installation and configuration after interruption."""
    with env.package_access(paths, write=True):
        return dict(recovered=_recover(paths))


def _swap_many(paths, cfg, changes):
    home = Path(paths.home)
    config = Path(paths.config_file)
    journal = home / '.transaction.json'
    token = uuid4().hex
    work = home / ('.swap-' + token)
    work.mkdir()
    try:
        if config.exists():
            shutil.copyfile(config, work / 'config')
        records = []
        for i, (key, target, incoming) in enumerate(changes):
            slot = work / str(i)
            slot.mkdir()
            if incoming is not None:
                incoming.rename(slot / 'next')
            records.append(dict(id=key, had_old=target.exists(), digest=cfg.installed_digests.get(key)))
        tx = dict(token=token, members=records, had_config=config.exists(),
                  config_before=_config_hash(work / 'config'),
                  config_after=hashlib.sha256(env.config_bytes(cfg)).hexdigest())
        (work / 'journal').write_text(json.dumps(tx), encoding='utf-8')
        (work / 'journal').replace(journal)
        try:
            for i, (_, target, incoming) in enumerate(changes):
                slot = work / str(i)
                if records[i]['had_old']:
                    target.rename(slot / 'previous')
                if incoming is not None:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    (slot / 'next').rename(target)
            if _config_hash(config) != tx['config_before']:
                raise _Conflict('configuration changed during package installation')
            env.save_config(cfg, paths)
            journal.unlink()
        except BaseException:
            _recover(paths)
            raise
    finally:
        if not journal.exists():
            shutil.rmtree(work, ignore_errors=True)


def _changed(cfg, key, origin, digest, enabled):
    disabled = set(cfg.disabled)
    if enabled:
        disabled.discard(key)
    else:
        disabled.add(key)
    selected = dict(cfg.selected_sources)
    installed = dict(cfg.installed_origins)
    receipts = dict(cfg.installed_digests)
    trusted = dict(cfg.trusted_digests)
    prior = installed.pop(key, None)
    if origin and origin != prior:
        trusted.pop(trust_key(key, origin[1]), None)
    if prior and (prior != origin or receipts.get(key) != digest):
        trusted.pop(trust_key(key, prior[1]), None)
    receipts.pop(key, None)
    if origin:
        installed[key] = origin
        receipts[key] = digest
    if prior and selected.get(key) == prior[1]:
        if origin:
            selected[key] = origin[1]
        else:
            selected.pop(key)
    return replace(cfg, installed_origins=installed, installed_digests=receipts,
                   selected_sources=selected, trusted_digests=trusted, disabled=tuple(sorted(disabled)))


def _other_source(paths, key):
    for folder in env.package_dirs(paths):
        if folder == Path(paths.plugins_dir) / key:
            continue
        try:
            if read_manifest(folder).id == key:
                return True
        except (OSError, ManifestError):
            continue
    return False


def _plan_member(action, paths, cfg, key, source, origin, dry_run, allow_breaking, m, release):
    data = dict(dry_run=dry_run)
    enabled = True
    if source is not None:
        if key is not None and key != m.id:
            raise _Conflict('update must keep the same plugin ID')
        key = m.id
        data.update(release)
        channel = 'zip' if source.is_file() else 'local'
        if not origin:
            origin = channel, channel + ':' + uuid4().hex
        # Availability belongs to the ID, trust to the exact source and digest.
        # Installing an alternate copy must not toggle the selected developer copy.
        enabled = key not in cfg.disabled
        if action == 'install' and key not in cfg.selected_sources and origin[0] != 'bundled':
            enabled = enabled and not m.entry and not any(c.type == 'workflow' for c in m.capabilities)
        data.update(source=origin[0], enabled=enabled)
        if not dry_run:
            data['origin_id'] = origin[1]
    target = _target(paths, key)
    if source is not None and (target.resolve().is_relative_to(source.resolve())
                               or source.resolve().is_relative_to(target.resolve())):
        raise _Conflict('source overlaps managed destination')
    if action == 'install':
        if target.exists() or key in cfg.installed_origins:
            raise _Conflict('already installed, use update')
        affected = []
    else:
        if key not in cfg.installed_origins or not target.is_dir():
            raise _Conflict('not a managed installation')
        previous = read_manifest(target)
        if previous.id != key or compute_package_digest(target) != cfg.installed_digests.get(key):
            raise _Conflict('local changes detected, preserve them before replacing this package')
        data.update(previous_version=previous.version, previous_digest=cfg.installed_digests[key],
                    previous_origin=cfg.installed_origins[key][1])
        other_selected = cfg.selected_sources.get(key) not in (None, data['previous_origin'])
        affected = [] if other_selected else _dependents(paths, cfg, key, data.get('version'))
        if action == 'remove' and (other_selected or _other_source(paths, key)):
            # Do not silently activate a second copy after removing the selected one.
            enabled = other_selected and key not in cfg.disabled
        if action == 'update' and m.entry and enabled and origin[0] != 'bundled':
            paused = [] if other_selected else _dependents(paths, cfg, key)
            data['pending_reauthorization'] = sorted(set(paused) - set(affected))
            affected = sorted(set(affected) | set(paused))
    data.update(plugin_id=key, affected=affected)
    if affected and not allow_breaking and not dry_run:
        raise env.PackageInUse('required by: ' + ', '.join(affected))
    new = _changed(cfg, key, origin, data.get('digest'), enabled)
    return new, target, data


@command
def pack_bundle(root, *, output=None, dry_run=False):
    """Export a channel with independently managed plugin identities."""
    source = Path(root).absolute()
    with TemporaryDirectory() as tmp:
        tree = Path(tmp) / 'release'
        meta, files, _ = _bundle.prepare(source, tree, export=True)
        slug = meta['id'].split('/')[1]
        out = Path(output).absolute() if output else source.parent / f"{slug}-{meta['version']}.zip"
        if out.resolve().is_relative_to(source.resolve()) or os.path.lexists(out):
            raise _Conflict('choose an unused output outside the source folder')
        if not dry_run:
            write_zip(out, tree, slug, files)
        return dict(bundle=meta, output=str(out), files=files, dry_run=dry_run)


@command
def update_bundle(paths, bundle_id, source_path, *, dry_run=False):
    """Replace the same installed set, including an explicit return to an older ZIP."""
    parse_plugin_id(bundle_id)
    return _manage('update', paths, None, source_path, None, dry_run, False, bundle_id=bundle_id)


def _manage_bundle(action, paths, cfg, source, dest, bundle_id, dry_run):
    meta, _, members = _bundle.prepare(source, dest)
    prefix = 'zip:bundle.' + hashlib.sha256(meta['id'].encode()).hexdigest() + '.'
    if action == 'update':
        if meta['id'] != bundle_id:
            raise _Conflict('update must keep the same bundle ID')
        installed = {key for key, (_, origin) in cfg.installed_origins.items() if origin.startswith(prefix)}
        if installed != set(meta['plugins']):
            raise _Conflict('update requires the same installed members; inspect or update individual plugins')
    changes, reports = [], []
    for manifest, release, tree in members:
        key = manifest.id
        origin = ('zip', prefix + uuid4().hex)
        cfg, target, report = _plan_member(action, paths, cfg, key, source, origin, dry_run,
                                           False, manifest, release)
        changes.append((key, target, tree))
        reports.append(report)
    if not dry_run:
        _swap_many(paths, cfg, changes)
    return dict(bundle=meta, members=reports, dry_run=dry_run)


def _manage(action, paths, key, source, origin, dry_run, allow_breaking, *, bundle_id=None):
    if not dry_run:
        env.ensure_home(paths)
    # Inspecting a ZIP must not initialise HOME or acquire a persistent write lock.
    lock = nullcontext() if dry_run and not (Path(paths.home) / '.packages.lock').exists() else env.package_access(
        paths, write=not dry_run)
    with lock, TemporaryDirectory(dir=None if dry_run else paths.home) as work:
        if not dry_run:
            _recover(paths)
        cfg = env.load_config(paths)
        tree = m = release = None
        if source is not None:
            source = Path(source).absolute()
            tree = Path(work) / 'release'
            if bundle_id or (action == 'install' and origin is None and _bundle.is_bundle(source)):
                return _manage_bundle(action, paths, cfg, source, tree, bundle_id, dry_run)
            m, release = prepare(source, tree)
        new, target, data = _plan_member(action, paths, cfg, key, source, origin,
                                         dry_run, allow_breaking, m, release)
        if not dry_run:
            _swap_many(paths, new, [(data['plugin_id'], target, tree)])
        return data


@command
def install(paths, source_path, *, origin=None, dry_run=False):
    """Install a local release without executing its entry point."""
    return _manage('install', paths, None, source_path, origin, dry_run, False)


@command
def update(paths, plugin_id, source_path, *, origin=None, dry_run=False, allow_breaking=False):
    """Replace one installation using a complete release with the same ID."""
    return _manage('update', paths, plugin_id, source_path, origin, dry_run, allow_breaking)


@command
def remove(paths, plugin_id, *, dry_run=False, allow_breaking=False):
    """Remove only a verified, unchanged managed copy."""
    return _manage('remove', paths, plugin_id, None, None, dry_run, allow_breaking)


@command
def set_enabled(paths, plugin_id, enabled, *, dry_run=False, allow_breaking=False):
    """Change availability independently of code trust."""
    with (nullcontext() if dry_run and not (Path(paths.home) / '.packages.lock').exists()
          else env.package_access(paths, write=not dry_run)):
        if not dry_run:
            _recover(paths)
        cfg = env.load_config(paths)
        parse_plugin_id(plugin_id)
        if plugin_id not in cfg.installed_origins and not _other_source(paths, plugin_id):
            raise _Conflict('unknown package')
        affected = [] if enabled else _dependents(paths, cfg, plugin_id)
        if affected and not allow_breaking and not dry_run:
            raise env.PackageInUse('required by: ' + ', '.join(affected))
        if not dry_run:
            disabled = set(cfg.disabled)
            (disabled.discard if enabled else disabled.add)(plugin_id)
            env.save_config(replace(cfg, disabled=tuple(sorted(disabled))), paths)
        return dict(plugin_id=plugin_id, enabled=enabled, affected=affected, dry_run=dry_run)
