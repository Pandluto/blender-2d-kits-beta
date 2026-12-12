# SPDX-License-Identifier: GPL-3.0-or-later
"""Per-invocation provenance for b2d. Never commit or change the project's Git state."""
from contextlib import nullcontext
from dataclasses import replace
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
from uuid import uuid4

from . import __version__, contracts as c, env, lockfile
from .tools import run

_ROOT = Path(__file__).resolve().parents[2]


def _hash(path):
    with path.open('rb') as f:
        return 'sha256:' + hashlib.file_digest(f, 'sha256').hexdigest()


def _git(root):
    def git(*args):
        return subprocess.run(['git', '--no-optional-locks', '-C', str(root), *args],
                              capture_output=True, timeout=5, check=True).stdout
    try:
        commit = git('rev-parse', '--verify', 'HEAD').decode('ascii').strip()
        dirty = bool(git('status', '--porcelain', '--untracked-files=normal'))
        inputs_dirty = bool(git('status', '--porcelain', '--untracked-files=normal', '--',
                                '.', ':(exclude)runs/'))
        return dict(git_commit=commit, git_dirty=dirty, project_inputs_dirty=inputs_dirty)
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return dict(git_commit=None, git_dirty=None, project_inputs_dirty=None,
                    git_reason='No readable Git revision or working tree')


def _core_git():
    # Git walks up into an npm consumer's repository. Only query an actual Kit
    # checkout, including linked worktrees where .git is a file.
    if (_ROOT / '.git').exists():
        return _git(_ROOT)
    return dict(git_commit=None, git_dirty=None)


def _atomic(path, value):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode='w', encoding='utf-8') as f:
        tmp = Path(f.name)
        json.dump(value, f, ensure_ascii=False, indent=2, allow_nan=False)
    tmp.replace(path)


def _folder(root):
    path = root.resolve() / 'runs'
    if path.is_symlink() or path.is_junction():
        raise ValueError('runs must be an unlinked project directory')
    return path


def read_run(root, run_id):
    """Read one local run by UUID, never a caller-supplied filesystem path."""
    if not re.fullmatch('[0-9a-f]{32}', run_id):
        raise ValueError('invalid run ID')
    path = _folder(root) / (run_id + '.json')
    if path.is_symlink() or path.is_junction():
        raise ValueError('linked record')
    record = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(record, dict) or record.get('run_id') != run_id:
        raise ValueError('invalid run record')
    if record.get('status') == 'running':
        record['incomplete'] = True
    return record


def _version(exe):
    result = subprocess.run([str(exe), '--version'], capture_output=True, timeout=20)
    match = re.search(rb'Blender (\d+\.\d+\.\d+)', result.stdout)
    return match.group(1).decode() if match else ''


def _plugins(out):
    rows = {}
    for path in out.glob('.plugins-*.json'):
        if path.is_symlink() or path.is_junction():
            raise ValueError('linked plugin report')
        for item in json.loads(path.read_text(encoding='utf-8')):
            row = c.RecordedPlugin(**item)
            c.parse_plugin_id(row.id)
            prior = rows.get(row.id)
            if prior is not None:
                keys = ('id', 'version', 'source', 'origin_id', 'digest', 'revision')
                if any(prior.get(k) != item.get(k) for k in keys):
                    raise ValueError('inconsistent plugin records across workers')
                item['capabilities'] = sorted(set(prior.get('capabilities', ())) | set(row.capabilities))
            rows[row.id] = item
    return [rows[k] for k in sorted(rows)]


def _public(data):
    """Keep explicitly supplied public settings portable, even on the failure path."""
    if isinstance(data, dict):
        return {key: _public(value) for key, value in data.items()
                if isinstance(key, str) and re.fullmatch(r'[\w.-]+', key)
                and not re.search(r'password|token|passwd|secret|credential|authorization|api[_-]?key|username',
                                  key, flags=re.I)}
    if isinstance(data, (list, tuple)):
        return [_public(value) for value in data]
    if isinstance(data, str) and (re.search(r'[:\\/=@]', data) or len(data) > 256):
        return '[redacted]'
    return data


def measure(*, parameters=None, assets=(), render_settings=None, cache=None):
    """Attach public parameters, inputs and bake statistics to the current run.

    Call once at the end of a script. Do not pass secrets or raw command lines.
    """
    root = Path(os.environ['B2D_RUN_DIR']).resolve(strict=True)
    sources = []
    for path in assets:
        path = Path(path).resolve(strict=True)
        sources.append(dict(path=path.relative_to(root.parent.parent).as_posix(), digest=_hash(path)))
    stats = {key: value for key, value in (cache or {}).items()
             if key in ('hits', 'built', 'tap_s', 'build_s', 'link_s') and type(value) in (int, float)}
    _atomic(root / '.measure.json', dict(parameters=_public(parameters or {}), render_settings=_public(render_settings or {}),
                                         assets=sources, cache=stats))


def _finish(record, out, status):
    metrics = out / '.measure.json'
    if metrics.is_file() and not metrics.is_symlink():
        meta = json.loads(metrics.read_text(encoding='utf-8'))
        record.update(parameters=_public(meta['parameters']), render_settings=_public(meta['render_settings']),
                      cache=meta['cache'], cache_hits=meta['cache'].get('hits'))
        record['assets'].extend(meta['assets'])
    used = _plugins(out)
    record['plugins'] = used
    if status == 'success':
        lock = out / 'b2d.lock.json'
        project = lockfile.build_project_record(
            blender_version=record['blender_version'], core_version=__version__,
            core_revision=record['core_revision'] or '', plugins=tuple(used),
            render_settings=record['render_settings'], assets=tuple(record['assets']))
        lockfile.write_lockfile(project, lock)
        record['lock'] = dict(path=lock.relative_to(out.parent.parent).as_posix(), digest=_hash(lock))
    outputs = []
    for p in sorted(out.rglob('*')):
        if (not p.is_file() or p.is_symlink() or not p.resolve().is_relative_to(out)
                or p.name.startswith('.') or p.name in ('b2d.lock.json', 'farm_report.json', 'launcher.log')):
            continue
        outputs.append(dict(path=p.relative_to(out.parent.parent).as_posix(), digest=_hash(p)))
    record['outputs'] = outputs


def execute(paths, script, args=(), *, direct=False, blend=None):
    """Run one user-selected script with a unique output root and auditable completion state."""
    script = Path(script).resolve(strict=True)
    if script.is_relative_to(Path(paths.plugins_dir).resolve()):
        raise ValueError('copy the sample script to a project before running it from an installed package')
    if script.suffix.lower() != '.py' or not script.is_file():
        raise ValueError('run expects a Python script')
    if blend and not direct:
        raise ValueError('--blend requires --direct')
    run_id = uuid4().hex
    root = script.parent
    folder = _folder(root)
    out = folder / run_id
    path = folder / (run_id + '.json')
    core_git = _core_git()
    record = dict(schema_version=1, run_id=run_id, status='running', script=script.name,
                  script_digest=_hash(script), started_at=datetime.now(timezone.utc).isoformat(),
                  core_revision=core_git['git_commit'], core_dirty=core_git['git_dirty'], core_version=__version__,
                  backend='direct' if direct else 'farm', duration_seconds=None, exit_code=None,
                  assets=[], render_settings={}, cache_hits=None, parameters={}, plugins=[], outputs=[], **_git(root))
    if blend:
        blend = blend.resolve(strict=True)
        label = blend.relative_to(root).as_posix() if blend.is_relative_to(root) else blend.name
        record['assets'].append(dict(path=label, digest=_hash(blend)))
    folder.mkdir(exist_ok=True)
    out.mkdir()
    with path.open('x', encoding='utf-8') as stream:
        json.dump(record, stream)
    start = time.monotonic()
    code, status = 1, 'failed'
    try:
        exe = run.find_blender()
        record['blender_version'] = _version(exe)
        child = dict(os.environ, B2D_RUN_DIR=str(out), B2D_RUN_ID=run_id,
                     B2D_CORE_REVISION=record['core_revision'] or '',
                     BLENDER2DKITS_HOME=paths.home, BL_LAB_ROOT=str(_ROOT.parent))
        if direct:
            cmd = [sys.executable, str(_ROOT / 'tools/run.py'), str(script), '--log', str(out / 'launcher.log')]
            if blend:
                cmd.extend(['--blend', str(blend)])
        else:
            cmd = [sys.executable, str(_ROOT / 'tools/farm.py'), 'run', str(script)]
        if args:
            cmd.extend(['--', *args])
        # The subprocess may echo parameters or absolute paths. Keep them out of shared records.
        with (out / '.process.log').open('xb') as stream:
            code = subprocess.run(cmd, env=child, stdout=stream, stderr=subprocess.STDOUT).returncode
        status = 'success' if code == 0 else ('interrupted' if code in (-2, 130, 3221225786) else 'failed')
        _finish(record, out, status)
    except KeyboardInterrupt:
        status, code = 'interrupted', 130
    except (SystemExit, OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError) as exc:
        status, code = 'failed', 1
        record['diagnostic'] = 'BLENDER_NOT_FOUND' if isinstance(exc, SystemExit) else type(exc).__name__
    finally:
        record.update(status=status, exit_code=code, duration_seconds=round(time.monotonic()-start, 6))
        _atomic(path, record)
        env.append_log(f'run {run_id}: {status} ({code})', paths=paths)
    return c.CommandResult(code == 0, 'run', int(code != 0), f'{run_id}: {status}',
                           dict(run_id=run_id, output=str(out), status=status, exit_code=code,
                                diagnostic=record.get('diagnostic', '')))


def _load_lock(path):
    if path.suffix.lower() != '.blend':
        return json.loads(path.read_text(encoding='utf-8'))
    try:
        exe = run.find_blender()
    except SystemExit as exc:
        raise ValueError('Blender is required to inspect a .blend file') from exc
    with tempfile.TemporaryDirectory() as tmp:
        result = Path(tmp) / 'requirements.json'
        args = [str(exe), '-b', '--factory-startup', '--disable-autoexec', '--python-exit-code', '1',
                str(path.resolve(strict=True)), '-P', str(_ROOT / 'tools/_inspect.py'), '--', str(result)]
        job = subprocess.run(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if job.returncode or not result.is_file():
            raise ValueError('unable to read stored scene requirements')
        return json.loads(result.read_text(encoding='utf-8'))


def inspect(paths, path):
    """Compare an existing run lock with the current installation, without importing its code."""
    document = _load_lock(path)
    if not isinstance(document, dict) or document.get('schema_version') != 1 or not isinstance(document.get('plugins'), list):
        raise ValueError('expected a version 1 b2d.lock.json')
    from .tools.b2d import catalog
    home = Path(paths.home)
    with (env.package_access(paths) if (home / '.packages.lock').exists() else nullcontext()):
        if (home / '.transaction.json').exists():
            raise env.PackageInUse('run b2d recover before comparing packages')
        local = {r['id']: r for r in catalog(paths)['plugins'] if r['selected']}
    recorded = lockfile.project_record_from_dict(document)
    versions = []
    inactive = []
    for dep in recorded.plugins:
        row = local.get(dep.id)
        if not row:
            continue
        versions.append({key: row[key] for key in ('id', 'version', 'source', 'origin_id', 'digest')})
        if row['status'] != c.CapabilityStatus.READY:
            inactive.append(f"{dep.id}: {row['status']}")
    try:
        version = _version(run.find_blender())
    except (SystemExit, OSError, subprocess.SubprocessError):
        version = ''
    # Only read project-relative regular files. Never follow a link supplied by a project.
    base = path.resolve().parent
    if base.parent.name == 'runs' and re.fullmatch('[0-9a-f]{32}', base.name):
        base = base.parent.parent
    files = []
    for item in recorded.assets:
        entry = base / item['path']
        if (entry.is_file() and entry.resolve() == entry and entry.is_relative_to(base)
                and entry.stat().st_nlink == 1):
            files.append(entry)
    current = lockfile.build_project_record(
        blender_version=version, core_version=__version__, core_revision=_core_git()['git_commit'] or '',
        plugins=tuple(versions), assets=tuple(files), project_root=base,
        render_settings=document.get('current_render_settings', {}) if path.suffix.lower() == '.blend' else {})
    # A standalone lock contains no live scene. Explicitly report fields we cannot check.
    unchecked = sorted(set(recorded.render_settings) - set(current.render_settings))
    known = {k: v for k, v in recorded.render_settings.items() if k not in unchecked}
    report = lockfile.compare_environment(replace(recorded, render_settings=known), current)
    differences = report['differences']
    differences.extend(inactive)
    if document.get('incomplete'):
        differences.append('historical environment incomplete')
    report.update(ok=not differences, status='PROJECT_ENV_DRIFT' if differences else 'match',
                  unchecked_settings=unchecked, incomplete=bool(document.get('incomplete') or unchecked))
    if path.suffix.lower() == '.blend':
        report['scene'] = document.get('scene_summary', {})
    report.pop('diagnostics')
    issues = tuple(c.Diagnostic('PROJECT_ENV_DRIFT', 'error', d) for d in differences)
    return c.CommandResult(not differences, 'inspect', 4 if differences else 0,
                           'environment drift' if differences else 'checked dependencies match',
                           report, diagnostics=issues)
