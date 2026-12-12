# SPDX-License-Identifier: GPL-3.0-or-later
"""Per-user storage, installation provenance and process locks. No Blender import."""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import uuid
import warnings
from contextlib import contextmanager
from dataclasses import asdict, replace
from datetime import datetime, timezone
from pathlib import Path

from .contracts import EnvironmentPaths, PluginConfig, trust_key

HOME_ENV = "BLENDER2DKITS_HOME"


class EnvironmentConfigError(ValueError):
    """Invalid user configuration. The original file is left intact."""


class PackageInUse(RuntimeError):
    """A package operation conflicts with a running task or pending recovery."""
    code = "PACKAGE_IN_USE"


def resolve_home(home: str | Path | None = None) -> EnvironmentPaths:
    """Resolve an explicit, environment or default home, without touching disk."""
    base = Path(home or os.environ.get(HOME_ENV) or Path.home() / ".blender2dkits").expanduser().resolve()
    return EnvironmentPaths(home=str(base), plugins_dir=str(base / "plugins"),
                            config_file=str(base / "config.json"), cache_dir=str(base / "cache"),
                            benchmarks_dir=str(base / "benchmarks"), logs_file=str(base / "logs" / "b2d.log"))


def _inside(path, paths):
    path = Path(path)
    if not path.resolve().is_relative_to(Path(paths.home)) or path.is_symlink() or path.is_junction():
        raise EnvironmentConfigError(f"Expected an unlinked path in the selected home: {path}")
    return path


def ensure_home(paths: EnvironmentPaths | None = None) -> EnvironmentPaths:
    """Create storage folders, preserving all existing user settings and packages."""
    paths = paths or resolve_home()
    # Create the common parent first. Resolving a nonexistent Windows path
    # while a second process creates its parent can produce a partial path.
    Path(paths.home).mkdir(parents=True, exist_ok=True)
    for path in (paths.plugins_dir, paths.cache_dir, paths.benchmarks_dir, Path(paths.logs_file).parent):
        _inside(path, paths).mkdir(parents=True, exist_ok=True)
    return paths


def _config(data):
    if not isinstance(data, dict):
        raise ValueError("expected a JSON object")
    cfg = PluginConfig(**data)
    if type(cfg.schema_version) is not int or cfg.schema_version != 1:
        raise ValueError("unsupported schema_version")
    if not isinstance(cfg.blender_exe, str) or type(cfg.bundled_initialized) is not bool:
        raise ValueError("invalid blender_exe or bundled_initialized")
    for values in (cfg.disabled, cfg.dev_paths):
        if not isinstance(values, (list, tuple)) or not all(isinstance(v, str) and v for v in values):
            raise ValueError("expected a list of nonempty strings")
    if not isinstance(cfg.registries, (list, tuple)):
        raise ValueError("expected a list of registries")
    for table in (*cfg.registries, cfg.dev_origins, cfg.selected_sources, cfg.trusted_digests, cfg.installed_digests):
        if not isinstance(table, dict) or not all(isinstance(v, str) for v in table.values()):
            raise ValueError("expected a string mapping")
    if not isinstance(cfg.installed_origins, dict):
        raise ValueError("expected an installed_origins mapping")
    origins = {}
    for key, pair in cfg.installed_origins.items():
        if (not isinstance(pair, (tuple, list)) or len(pair) != 2
                or not all(isinstance(s, str) and s for s in pair)):
            raise ValueError("expected [source, origin_id]")
        origins[key] = tuple(pair)
    return replace(cfg, disabled=tuple(cfg.disabled), dev_paths=tuple(cfg.dev_paths),
                   registries=tuple(cfg.registries), installed_origins=origins)


def load_config(paths: EnvironmentPaths | None = None) -> PluginConfig:
    """Read the selected config, returning defaults only when the file is absent."""
    paths = paths or resolve_home()
    path = _inside(paths.config_file, paths)
    try:
        return _config(json.loads(path.read_text(encoding="utf-8-sig")))
    except FileNotFoundError:
        return PluginConfig()
    except (TypeError, ValueError) as exc:
        raise EnvironmentConfigError(f"Invalid config at {path}. Repair the JSON or restore a backup.") from exc


def config_bytes(cfg: PluginConfig) -> bytes:
    """The exact UTF-8 payload used for atomic saves and crash recovery."""
    return (json.dumps(asdict(_config(asdict(cfg))), ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode('utf-8')


def save_config(cfg: PluginConfig, paths: EnvironmentPaths | None = None) -> Path:
    """Atomically publish one configuration. Hold package_access(write=True) across read/modify/write."""
    paths = ensure_home(paths)
    path = _inside(paths.config_file, paths)
    load_config(paths)  # refuse to overwrite malformed or future-format settings
    data = config_bytes(cfg)
    fd, name = tempfile.mkstemp(prefix=".config-", suffix=".tmp", dir=paths.home)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)
    return path


def plugin_search_roots(paths=None, *, extra_env_paths=None, local_roots=None) -> list[dict]:
    """List ordered channels and absolute paths. Explicit env paths replace the inherited search path."""
    paths = paths or resolve_home()
    if extra_env_paths is None:
        extra_env_paths = os.environ.get("BLENDER2DKITS_PLUGIN_PATH", "").split(os.pathsep)
    roots = {}
    for channel, entries in (("home", [paths.plugins_dir]), ("dev", load_config(paths).dev_paths),
                             ("env", extra_env_paths), ("local", local_roots or ())):
        for entry in entries:
            if entry:
                path = Path(entry).expanduser().resolve()
                roots.setdefault(path, {"channel": channel, "path": path})
    return list(roots.values())


def package_dirs(paths=None) -> list[Path]:
    """Find v1 package directories at the root, name or author/name level, without importing them."""
    def children(path):
        return [p for p in sorted(path.iterdir()) if not p.is_symlink() and not p.is_junction() and p.is_dir()]

    found = {}
    for entry in plugin_search_roots(paths):
        folder = entry["path"]
        if not folder.is_dir() or folder.is_symlink() or folder.is_junction():
            continue
        managed = entry["channel"] == "home"
        if not managed and (folder / "plugin.json").is_file():
            found[folder] = None
            continue
        for author in children(folder):
            if not managed and (author / "plugin.json").is_file():
                found[author] = None
                continue
            for package in children(author):
                if (package / "plugin.json").is_file():
                    found[package] = None
    return list(found)


def legacy_identity(entry):
    """Return a local key and tree digest for an explicit pre-manifest Python entry."""
    from .contracts import compute_package_digest
    path = Path(entry).absolute()
    if path.is_dir():
        path /= '__init__.py'
    if path.suffix != '.py' or path.resolve(strict=True) != path or not path.is_file():
        raise ValueError('expected a regular legacy .py file or Python package')
    root = path
    while (root.parent / '__init__.py').is_file() and root.parent != root:
        root = root.parent
    if any((d / 'plugin.json').is_file() for d in path.parents):
        raise ValueError('use the managed package commands for plugin.json')
    origin = 'legacy:' + hashlib.sha256(os.path.normcase(str(path)).encode('utf-8')).hexdigest()
    return origin, compute_package_digest(root)


def trust_legacy(plugin_id, entry, digest, paths=None):
    """Permit automatic reopening with a reviewed legacy source and its exact current bytes."""
    from .contracts import parse_legacy_id
    parse_legacy_id(plugin_id)
    paths = paths or resolve_home()
    with package_access(paths, write=True):
        if (Path(paths.home) / '.transaction.json').exists():
            raise PackageInUse('run b2d recover before changing permissions')
        origin, current = legacy_identity(entry)
        if digest != current or Path(entry).resolve().is_relative_to(paths.plugins_dir):
            raise ValueError('legacy source changed or is inside managed storage')
        cfg = load_config(paths)
        permits = {**cfg.trusted_digests, trust_key(plugin_id, origin): current}
        save_config(replace(cfg, trusted_digests=permits), paths)
    return origin


def register_dev_root(root, paths=None) -> str:
    """Record a developer directory explicitly, returning its local ID without granting execution."""
    paths = paths or resolve_home()
    root = Path(root).expanduser().resolve(strict=True)
    if not root.is_dir() or root.is_relative_to(paths.plugins_dir):
        raise ValueError("expected a developer directory outside managed plugins")
    with package_access(paths, write=True):
        if (Path(paths.home) / ".transaction.json").exists():
            raise PackageInUse("Unfinished package transaction. Run b2d recover.")
        cfg = load_config(paths)
        key = os.path.normcase(str(root))
        origins = dict(cfg.dev_origins)
        origin = origins.setdefault(key, "local:" + str(uuid.uuid4()))
        dev = tuple(dict.fromkeys((*cfg.dev_paths, str(root))))
        save_config(replace(cfg, dev_paths=dev, dev_origins=origins), paths)
        return origin


def package_origins(plugin_dirs, paths=None) -> dict[Path, tuple[str, str]]:
    """Map existing package roots to installed or explicitly registered origins, never plugin claims."""
    paths = paths or resolve_home()
    cfg = load_config(paths)
    managed = _inside(paths.plugins_dir, paths)
    result = {}
    for raw in plugin_dirs:
        raw = Path(raw).absolute()
        root = raw.resolve()
        if not root.exists() or root != raw:
            continue
        if root.is_relative_to(managed):
            parts = root.relative_to(managed).parts
            if len(parts) == 2 and root.is_dir():
                pair = cfg.installed_origins.get("/".join(parts))
                if pair:
                    result[root] = pair
            continue
        for candidate in (root, *root.parents):
            origin = cfg.dev_origins.get(os.path.normcase(str(candidate)))
            if origin:
                result[root] = ("local", origin)
                break
    return result


def bundled_digests(install_root) -> dict[str, str]:
    """Read publisher digests only from the trusted installation directory."""
    path = Path(install_root) / "bundled-digests.json"
    try:
        if path.is_symlink() or path.is_junction():
            raise ValueError("linked manifest")
        table = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(table, dict):
            raise ValueError("expected an object")
        for key, digest in table.items():
            name, origin = json.loads(key)
            if (not isinstance(origin, str) or not origin.startswith("bundled:") or not isinstance(name, str)
                    or key != trust_key(name, origin) or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest)):
                raise ValueError("invalid bundled manifest entry")
        return table
    except (ValueError, TypeError, OSError) as exc:
        warnings.warn(f"No valid bundled manifest at {path}: {exc}", RuntimeWarning, stacklevel=2)
        return {}


def _lock_file(stream, write):
    # The OS releases the lock on close, including after process termination.
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes as w
        import msvcrt

        class Overlapped(ctypes.Structure):
            _fields_ = [("internal", ctypes.c_size_t), ("high", ctypes.c_size_t),
                        ("offset", w.DWORD), ("upper", w.DWORD), ("event", w.HANDLE)]

        lock = ctypes.WinDLL("kernel32", use_last_error=True).LockFileEx
        lock.argtypes = [w.HANDLE, w.DWORD, w.DWORD, w.DWORD, w.DWORD, ctypes.POINTER(Overlapped)]
        lock.restype = w.BOOL
        # FAIL_IMMEDIATELY | EXCLUSIVE_LOCK (only for writers)
        if not lock(msvcrt.get_osfhandle(stream.fileno()), 3 if write else 1, 0, 1, 0, ctypes.byref(Overlapped())):
            error = ctypes.get_last_error()
            if error == 33:  # ERROR_LOCK_VIOLATION
                raise PackageInUse("Package store busy. Retry after active tasks exit.")
            raise ctypes.WinError(error)
    else:
        import fcntl
        try:
            fcntl.flock(stream, (fcntl.LOCK_EX if write else fcntl.LOCK_SH) | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise PackageInUse("Package store busy. Retry after active tasks exit.") from exc


@contextmanager
def package_access(paths=None, *, write=False):
    """Hold shared read access or nonblocking exclusive write access for one home."""
    paths = paths or resolve_home()
    home = Path(paths.home)
    home.mkdir(parents=True, exist_ok=True)
    with _inside(home / ".packages.lock", paths).open("a+b") as stream:
        _lock_file(stream, write)
        if not write and (home / ".transaction.json").exists():
            raise PackageInUse("Unfinished package transaction. Run b2d recover.")
        yield


def append_log(message: str, *, level: str = "INFO", paths=None) -> Path:
    """Append a JSON line to the private diagnostic log. Pass only redacted messages."""
    paths = ensure_home(paths)
    path = _inside(paths.logs_file, paths)
    row = {"timestamp": datetime.now(timezone.utc).isoformat(), "level": level, "message": message}
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(row, ensure_ascii=False) + "\n")
    return path


def selftest_paths(paths=None) -> tuple[Path, Path]:
    """Return the Markdown and JSON self-test targets under the selected home."""
    base = Path((paths or resolve_home()).benchmarks_dir)
    return base / "RENDER_SELFTEST.md", base / "render_selftest.json"


def baselines_path(paths=None) -> Path:
    """Return the performance baseline target under the selected home."""
    return Path((paths or resolve_home()).benchmarks_dir) / "baselines.json"
