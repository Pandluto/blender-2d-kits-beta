#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Offline kit CLI. Only the run command delegates a script to Blender."""
from __future__ import annotations

import argparse
from collections import deque
from contextlib import nullcontext
from dataclasses import replace
import json
import os
import shutil
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if not __package__:
    sys.path.insert(0, str(ROOT.parent))

from blender2dkits import __version__, contracts as c, discovery, env
from blender2dkits.tools import packages, run

if Path(c.__file__).resolve().parent != ROOT / "src/extensions":
    raise SystemExit('wrong kit checkout: use a package folder named blender2dkits')


def catalog(paths):
    """Create a static catalog from an isolated HOME and its configured roots."""
    cfg = env.load_config(paths)
    roots = env.package_dirs(paths)
    registries, stamp, issues = discovery.load_registry_snapshots(Path(paths.cache_dir))
    bundled = env.bundled_digests(ROOT) if (ROOT / 'bundled-digests.json').exists() else {}
    data = discovery.build_catalog(
        core_index=discovery.load_static_core_index(), core_version=__version__,
        plugin_dirs=roots, origins=env.package_origins(roots, paths),
        disabled_ids=set(cfg.disabled), selected_sources=cfg.selected_sources,
        trusted_digests=cfg.trusted_digests, bundled_digests=bundled,
        snapshots=registries, snapshot_time=stamp)
    data['diagnostics'].extend(issues)
    return data


def _permission(paths, args):
    with env.package_access(paths, write=True):
        if (Path(paths.home) / '.transaction.json').exists():
            raise env.PackageInUse('run b2d recover before changing permissions')
        cfg = env.load_config(paths)
        key = c.trust_key(args.id, args.source)
        trusted = dict(cfg.trusted_digests)
        selected = dict(cfg.selected_sources)
        if args.command != 'select' and args.source.startswith('bundled:'):
            raise ValueError('bundled trust follows the release digest, use disable to stop execution')
        if args.command == 'untrust':
            trusted.pop(key, None)
        else:
            matches = [r for r in catalog(paths)['plugins']
                       if r['id'] == args.id and r['origin_id'] == args.source and r['digest']]
            if len(matches) != 1:
                raise discovery.DiscoveryError('SOURCE_CONFLICT', 'choose exactly one current origin')
            row = matches[0]
            if args.command == 'select':
                selected[args.id] = args.source
            elif not row['selected'] or args.digest != row['digest']:
                raise discovery.DiscoveryError('PLUGIN_UNTRUSTED', 'check the selected origin and current digest')
            else:
                trusted[key] = row['digest']
        env.save_config(replace(cfg, trusted_digests=trusted, selected_sources=selected), paths)
        return dict(plugin_id=args.id, origin_id=args.source, trusted=key in trusted)


def _parse(argv):
    parser = argparse.ArgumentParser(prog='b2d', description=__doc__, allow_abbrev=False)
    parser.add_argument('--version', action='version', version=__version__)
    sub = parser.add_subparsers(dest='command', required=True)
    for name in ('list', 'show', 'doc', 'search', 'doctor', 'log', 'setup', 'dev-add', 'refresh',
                 'install', 'pack', 'pack-bundle', 'update-bundle', 'update', 'remove', 'enable', 'disable', 'recover',
                 'select', 'trust', 'untrust', 'trust-legacy', 'run', 'inspect'):
        p = sub.add_parser(name, allow_abbrev=False)
        p.add_argument('--json', action='store_true')
        if name in ('show', 'doc', 'enable', 'disable', 'remove', 'update', 'update-bundle', 'select', 'trust', 'untrust'):
            p.add_argument('id')
        if name in ('trust', 'select', 'untrust'):
            p.add_argument('--source', required=True)
        if name == 'trust-legacy':
            p.add_argument('id')
            p.add_argument('path', type=Path)
            action = p.add_mutually_exclusive_group(required=True)
            action.add_argument('--dry-run', action='store_true')
            action.add_argument('--digest')
        if name == 'trust':
            p.add_argument('--digest', required=True)
        if name in ('pack', 'pack-bundle', 'install', 'dev-add', 'run', 'inspect'):
            p.add_argument('path', type=Path)
        if name in ('pack', 'pack-bundle'):
            p.add_argument('--output', type=Path)
        if name in ('update', 'update-bundle'):
            p.add_argument('--from', dest='path', required=True, type=Path)
        if name in ('pack', 'pack-bundle', 'install', 'update', 'update-bundle', 'remove', 'disable'):
            p.add_argument('--dry-run', action='store_true')
        if name in ('update', 'remove', 'disable'):
            p.add_argument('--allow-breaking', action='store_true')
        if name == 'search':
            p.add_argument('query', nargs='?', default='')
            p.add_argument('--type', choices=list(c.CapabilityType))
            p.add_argument('--limit', type=int, default=5)
            p.add_argument('--offset', type=int, default=0)
            filters = p.add_mutually_exclusive_group()
            filters.add_argument('--all', action='store_true')
            filters.add_argument('--status', choices=list(c.CapabilityStatus))
        if name == 'run':
            mode = p.add_mutually_exclusive_group()
            mode.add_argument('--direct', action='store_true')
            mode.add_argument('--farm', action='store_true')
            p.add_argument('--blend', type=Path)
        if name == 'log':
            p.add_argument('--lines', type=int, default=50)
            p.add_argument('--run')
            p.add_argument('--project', type=Path, help='entry script directory for --run (default: cwd)')
        if name == 'setup':
            p.add_argument('--client', choices=('generic', 'claude', 'codex'), default='generic')
    return parser.parse_args(argv)


def _dispatch(a, paths, extra):
    op = a.command
    if extra and op != 'run':
        raise ValueError('only run accepts script arguments')
    if op == 'trust-legacy':
        c.parse_legacy_id(a.id)
        if a.dry_run:
            origin, digest = env.legacy_identity(a.path)
        else:
            origin, digest = env.trust_legacy(a.id, a.path, a.digest, paths), a.digest
        return dict(plugin_id=a.id, origin_id=origin, digest=digest, dry_run=a.dry_run)
    if op == 'pack-bundle':
        return packages.pack_bundle(a.path, output=a.output, dry_run=a.dry_run)
    if op == 'update-bundle':
        return packages.update_bundle(paths, a.id, a.path, dry_run=a.dry_run)
    if op == 'pack':
        return packages.pack(a.path, output=a.output, dry_run=a.dry_run)
    if op == 'refresh':
        from blender2dkits.tools._registry import refresh
        return refresh(paths)
    if op == 'install':
        return packages.install(paths, a.path, dry_run=a.dry_run)
    if op == 'recover':
        return packages.recover(paths)
    if op in ('update', 'remove', 'enable', 'disable'):
        kw = dict(dry_run=getattr(a, 'dry_run', False), allow_breaking=getattr(a, 'allow_breaking', False))
        if op == 'update':
            return packages.update(paths, a.id, a.path, **kw)
        if op == 'remove':
            return packages.remove(paths, a.id, **kw)
        return packages.set_enabled(paths, a.id, op == 'enable', **kw)
    if op == 'dev-add':
        return dict(origin_id=env.register_dev_root(a.path, paths))
    if op in ('trust', 'untrust', 'select'):
        return _permission(paths, a)
    if op == 'setup':
        spec = {'command': sys.executable, 'args': ['-B', '-X', 'utf8', str(ROOT / 'agent' / 'mcp' / 'server.py')]}
        servers = 'mcp_servers' if a.client == 'codex' else 'mcpServers'
        return {servers: {'blender2dkits': spec}}
    if op == 'log' and a.run is None:
        if a.project is not None:
            raise ValueError('--project requires --run')
        if not 1 <= a.lines <= 1000:
            raise ValueError('lines must be in 1..1000')
        log = Path(paths.logs_file)
        if not log.is_file():
            return {'lines': []}
        if not log.resolve().is_relative_to(Path(paths.home)):
            raise ValueError('log outside home')
        with log.open(encoding='utf-8') as stream:
            return {'lines': [line.strip() for line in deque(stream, maxlen=a.lines)]}
    if op in ('run', 'inspect', 'log'):
        from blender2dkits import run_record
        if op == 'run':
            return run_record.execute(paths, a.path, extra, direct=a.direct or bool(a.blend and not a.farm), blend=a.blend)
        if op == 'log':
            return run_record.read_run(a.project or Path.cwd(), a.run)
        return run_record.inspect(paths, a.path)
    if (Path(paths.home) / '.transaction.json').exists():
        raise env.PackageInUse('run b2d recover first')
    lock = env.package_access(paths) if (Path(paths.home) / '.packages.lock').exists() else nullcontext()
    with lock:
        data = catalog(paths)
        if op == 'search':
            result = discovery.search(data, a.query, cap_type=a.type, limit=a.limit, offset=a.offset,
                                      include_all=a.all, status=a.status)
            result['scope'] = 'local_and_snapshot' if data['snapshot_time'] else 'local_only'
            return c.CommandResult(True, op, 0, f"{result['total']} matches", result,
                                   truncated=result['total'] > a.offset + a.limit,
                                   next_offset=a.offset + a.limit if result['total'] > a.offset + a.limit else None)
        if op == 'show':
            return discovery.show(data, a.id)
        if op == 'doc':
            return discovery.read_doc(data, a.id)
        if op == 'list':
            cfg = env.load_config(paths)
            items = []
            for row in data['plugins']:
                item = {k: v for k, v in row.items() if k not in ('root_dir', 'manifest')}
                item['managed'] = cfg.installed_origins.get(row['id']) == (row['source'], row['origin_id'])
                items.append(item)
            return {'plugins': items, 'diagnostics': data['diagnostics']}
        try:
            exe = run.find_blender().name
        except SystemExit:
            exe = None
        fonts = [Path(d) for d in os.environ.get('BLENDER2DKITS_FONT_DIRS', '').split(';') if d]
        sharp = os.environ.get('SHARP_MODULE') or os.environ.get('BLENDER2DKITS_SHARP')
        dirs = [Path(sharp)] if sharp else [Path(paths.home) / 'node_modules/sharp', ROOT.parent / 'node_modules/sharp']
        parent = Path(paths.home)
        while not parent.exists() and parent != parent.parent:
            parent = parent.parent
        from blender2dkits.tools import _selftest
        test, _ = _selftest.status(paths)
        return dict(blender=exe, core_version=__version__, plugin_count=len(data['plugins']),
                    ready_count=sum(r['status'] == 'ready' for r in data['plugins']),
                    node=bool(shutil.which('node')), sharp_directory_found=any(p.is_dir() for p in dirs),
                    font_dirs_found=sum(d.is_dir() for d in fonts), font_dirs_configured=len(fonts),
                    home_writable=parent.is_dir() and os.access(parent, os.W_OK), gpu_live_probe=False,
                    selftest_available=bool(test), diagnostics=data['diagnostics'])


def main(argv=None):
    """Dispatch a single request and return its exit code."""
    args = list(sys.argv[1:] if argv is None else argv)
    split = args.index('--') if '--' in args else len(args)
    op = args[0] if args else ''
    structured = '--json' in args[:split]
    try:
        try:
            a = _parse(args[:split])
        except SystemExit as exc:
            if not structured or exc.code == 0:
                raise
            raise ValueError('invalid b2d arguments') from None
        paths = env.resolve_home()
        if (op == 'run' and (ROOT / 'bundled-digests.json').is_file()
                and not env.load_config(paths).bundled_initialized):
            from blender2dkits.tools.install_home import init_user_home
            init_user_home(ROOT, paths)
        result = _dispatch(a, paths, args[split+1:])
        if not isinstance(result, c.CommandResult):
            result = c.CommandResult(True, op, 0, op, result)
    except (ValueError, OSError, env.PackageInUse) as exc:
        code = getattr(exc, 'code', 'INVALID_ARGUMENT' if isinstance(exc, ValueError) else 'IO_ERROR')
        issues = getattr(exc, 'diagnostics', (c.Diagnostic(code, 'error', str(exc)),))
        result = c.CommandResult(False, op, c.ERROR_CODES.get(issues[0].code, 1), str(exc), diagnostics=issues)
    if result.command != op:
        result = replace(result, command=op)
    payload = c.to_plain_dict(result)
    if structured:
        print(json.dumps(payload, ensure_ascii=False))
    else:
        print(result.summary)
        if result.data:
            print(json.dumps(payload['data'], ensure_ascii=False, indent=2))
    return result.exit_code


if __name__ == '__main__':
    raise SystemExit(main())
