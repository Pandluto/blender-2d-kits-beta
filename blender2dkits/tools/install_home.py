"""Initialise shared state from a local release without importing add-ons."""
from __future__ import annotations

from dataclasses import replace
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
if not __package__:
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(ROOT.parent))

from blender2dkits import env
from blender2dkits.contracts import EnvironmentPaths, parse_plugin_id, portable_path
from blender2dkits.manifest import ManifestError, read_manifest
from blender2dkits.tools import packages
from blender2dkits.tools._archive import prepare


def _personal_ids(paths, cfg):
    """Honour user choices even when the package lives outside managed storage."""
    ids = set(cfg.disabled) | set(cfg.installed_origins) | set(cfg.selected_sources)
    for root in env.package_dirs(paths):
        try:
            ids.add(read_manifest(root).id)
        except (ManifestError, OSError):
            # A broken directory at the target is separately protected below.
            continue
    return ids


def init_user_home(install_root: Path, paths: EnvironmentPaths | None = None) -> dict:
    """Apply the bundled allow-list once. A core upgrade never restores removed packages."""
    root = Path(install_root).resolve(strict=True)
    paths = paths or env.resolve_home()
    if Path(paths.home).resolve().is_relative_to(root):
        raise ValueError('the shared home must be outside the installation')
    env.ensure_home(paths)
    cfg = env.load_config(paths)
    report = dict(installed=[], preserved=[], already_initialized=cfg.bundled_initialized)
    if cfg.bundled_initialized:
        return report

    table = {}
    if os.path.lexists(root / 'bundled-digests.json'):
        table = env.bundled_digests(root)
        if not table:
            raise ValueError('invalid or empty bundled allow-list')
    protected = _personal_ids(paths, cfg) if table else set()
    # Validate a private snapshot before installing any defaults. No rescan of
    # mutable publisher files between digest verification and managed install.
    with TemporaryDirectory(dir=paths.home) as staging:
        verified = {}
        for key, digest in sorted(table.items()):
            pid, origin_id = json.loads(key)
            author, package = parse_plugin_id(portable_path(pid))
            if pid in verified or not origin_id.removeprefix('bundled:').strip():
                raise ValueError('ambiguous bundled origin')
            if pid in protected or os.path.lexists(Path(paths.plugins_dir) / pid):
                report['preserved'].append(pid)
                continue
            source = root / 'bundled_extensions' / author / package
            if source.resolve(strict=True) != source or not source.is_dir():
                raise ValueError(f'invalid bundled package directory: {pid}')
            snapshot = Path(staging) / str(len(verified))
            manifest, release = prepare(source, snapshot)
            if manifest.id != pid or release['digest'] != digest:
                raise ValueError(f'bundled package identity or digest mismatch: {pid}')
            verified[pid] = snapshot, origin_id

        for pid, (snapshot, origin_id) in verified.items():
            result = packages.install(paths, snapshot, origin=('bundled', origin_id))
            if not result.ok:
                raise ValueError(result.summary)
            report['installed'].append(pid)

    with env.package_access(paths, write=True):
        current = env.load_config(paths)
        if not current.bundled_initialized:
            env.save_config(replace(current, bundled_initialized=True), paths)
    return report


if __name__ == '__main__':
    if Path(env.__file__).resolve().parent != ROOT / "src/extensions":
        raise SystemExit('expected a checkout named blender2dkits')
    print(json.dumps(init_user_home(ROOT), ensure_ascii=False))
