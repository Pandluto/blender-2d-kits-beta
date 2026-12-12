# SPDX-License-Identifier: GPL-3.0-or-later
"""Draft data contracts, portable plugin identity and package fingerprints."""
from dataclasses import dataclass, field, fields, is_dataclass
from enum import StrEnum
import hashlib
import json
import ntpath
from pathlib import Path
import re
import stat
from typing import Literal
import unicodedata


class CapabilityType(StrEnum):
    INTERFACE = "interface"
    EFFECT = "effect"
    LAYER = "layer"
    SHADER = "shader"
    PRESET = "preset"
    ASSET = "asset"
    TECHNIQUE = "technique"
    WORKFLOW = "workflow"
    KNOWLEDGE = "knowledge"


class CapabilityStatus(StrEnum):
    UNTRUSTED = "untrusted"
    READY = "ready"
    DISABLED = "disabled"
    MISSING_DEPENDENCY = "missing_dependency"
    INCOMPATIBLE_CORE = "incompatible_core"
    CONFLICT = "conflict"
    BROKEN_MANIFEST = "broken_manifest"
    NOT_INSTALLED = "not_installed"


@dataclass(frozen=True, slots=True)
class PluginIdentity:
    id: str
    author: str
    package: str
    version: str
    source: str
    origin_id: str
    module_key: str = ""
    install_path: str = ""
    revision: str = ""
    digest: str = ""


@dataclass(frozen=True, slots=True)
class CapabilityRef:
    plugin_id: str
    capability_id: str

    @property
    def ref(self) -> str:
        """Full capability reference, independent of the installed version."""
        return f"{self.plugin_id}#{self.capability_id}"


@dataclass(frozen=True, slots=True)
class Capability:
    id: str
    name: str
    type: CapabilityType
    summary: str = ""
    keywords: tuple[str, ...] = ()
    input: str = ""
    output: str = ""
    keyable: tuple[str, ...] = ()
    preview: str = ""
    example: str = ""
    docs: str = ""
    asset: str = ""
    loader: str = ""
    runtime: tuple[str, ...] = ()
    operations: tuple[str, ...] = ()
    preview_mode: str = ""
    pixel_format: str = ""
    time_base: str = ""
    depends_on: tuple[str, ...] = ()
    fps: float | None = None
    duration_frames: int | None = None


@dataclass(frozen=True, slots=True)
class Manifest:
    schema_version: int
    id: str
    version: str
    docs: str
    capabilities: tuple[Capability, ...]
    min_core: str = ""
    requires: dict[str, str] = field(default_factory=dict)
    entry: str = ""
    source_kind: Literal["json", "legacy_ast"] = "json"
    root_dir: str = ""
    legacy_ids: tuple[str, ...] = ()
    legacy_requires: tuple[str, ...] = ()
    legacy_doc: str = ""
    legacy_effects: tuple[str, ...] = ()
    legacy_layers: tuple[str, ...] = ()
    display_name: str = ""
    category: str = ""


@dataclass(frozen=True, slots=True)
class Diagnostic:
    code: str
    severity: Literal["error", "warning", "info"]
    message: str
    plugin_id: str = ""
    capability_ref: str = ""
    path: str = ""
    field: str = ""
    hint: str = ""
    causes: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class SearchHit:
    ref: str
    plugin_id: str
    version: str
    name: str
    type: CapabilityType
    status: CapabilityStatus
    source: str
    origin_id: str
    summary: str = ""
    preview: str = ""
    has_code: bool = False
    requires_attention: tuple[str, ...] = ()
    snapshot_time: str = ""


@dataclass(frozen=True, slots=True)
class EnvironmentPaths:
    home: str
    plugins_dir: str
    config_file: str
    cache_dir: str
    benchmarks_dir: str
    logs_file: str


@dataclass(frozen=True, slots=True)
class PluginConfig:
    schema_version: int = 1
    blender_exe: str = ""
    disabled: tuple[str, ...] = ()
    installed_origins: dict[str, tuple[str, str]] = field(default_factory=dict)
    installed_digests: dict[str, str] = field(default_factory=dict)
    dev_origins: dict[str, str] = field(default_factory=dict)
    selected_sources: dict[str, str] = field(default_factory=dict)
    dev_paths: tuple[str, ...] = ()
    registries: tuple[dict[str, str], ...] = ()
    trusted_digests: dict[str, str] = field(default_factory=dict)
    bundled_initialized: bool = False


@dataclass(frozen=True, slots=True)
class RecordedPlugin:
    id: str
    version: str
    source: str
    origin_id: str = ""
    revision: str = ""
    digest: str = ""
    capabilities: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ProjectRecord:
    schema_version: int
    blender_version: str
    core_version: str
    core_revision: str = ""
    plugins: tuple[RecordedPlugin, ...] = ()
    render_settings: dict[str, object] = field(default_factory=dict)
    assets: tuple[dict[str, str], ...] = ()
    fonts: tuple[dict[str, str], ...] = ()


@dataclass(frozen=True, slots=True)
class CommandResult:
    ok: bool
    command: str
    exit_code: int
    summary: str
    data: dict[str, object] = field(default_factory=dict)
    diagnostics: tuple[Diagnostic, ...] = ()
    truncated: bool = False
    next_offset: int | None = None


ERROR_CODES = {
    "MANIFEST_INVALID_JSON": 3,
    "MANIFEST_UNKNOWN_SCHEMA": 3,
    "MANIFEST_MISSING_FIELD": 3,
    "MANIFEST_INVALID_ID": 3,
    "MANIFEST_PATH_ESCAPE": 3,
    "MANIFEST_DUPLICATE_CAPABILITY": 3,
    "MANIFEST_LEGACY_MISMATCH": 3,
    "DEPENDENCY_MISSING": 3,
    "DEPENDENCY_CYCLE": 3,
    "CORE_INCOMPATIBLE": 3,
    "SOURCE_CONFLICT": 4,
    "SHORT_NAME_AMBIGUOUS": 4,
    "PLUGIN_UNTRUSTED": 3,
    "PACKAGE_INVALID": 3,
    "PACKAGE_IN_USE": 4,
    "PACKAGE_TARGET_CONFLICT": 4,
    "PLUGIN_DISABLED": 3,
    "LOAD_ROLLBACK": 1,
    "PROJECT_ENV_DRIFT": 4,
    "SNAPSHOT_OFFLINE": 0,
    "BLENDER_NOT_FOUND": 3,
    "INVALID_ARGUMENT": 2,
}


_ID = re.compile(r'[a-z0-9]+(?:-[a-z0-9]+)*')
_CAPABILITY = re.compile(r'[a-z][a-z0-9_]*')
_VERSION = re.compile(r'([0-9]+)\.([0-9]+)\.([0-9]+)')
_LEGACY_ID = re.compile(r'[A-Za-z_][A-Za-z0-9_.-]*')


def parse_plugin_id(value: str) -> tuple[str, str]:
    """Split a canonical v1 author/package ID, rejecting ambiguous or partial names."""
    if isinstance(value, str):
        author, _, package = value.partition('/')
        if _ID.fullmatch(author) and _ID.fullmatch(package):
            return author, package
    raise ValueError('expected lowercase author/package with single internal hyphens')


def parse_legacy_id(value: str) -> str:
    """Validate an original PLUGIN name without guessing a namespace."""
    if not isinstance(value, str) or not _LEGACY_ID.fullmatch(value):
        raise ValueError('invalid legacy plugin ID')
    return value


def parse_capability_ref(value: str) -> CapabilityRef:
    """Parse author/package#capability without resolving an installation."""
    if isinstance(value, str):
        plugin, _, name = value.partition('#')
        parse_plugin_id(plugin)
        if _CAPABILITY.fullmatch(name):
            return CapabilityRef(plugin, name)
    raise ValueError('expected author/package#capability')


def parse_semver(value: str) -> tuple[int, int, int]:
    """Parse a three-component numeric version without prerelease suffixes."""
    m = isinstance(value, str) and _VERSION.fullmatch(value)
    if not m:
        raise ValueError('expected a three-part version, e.g. 1.2.0')
    return int(m[1]), int(m[2]), int(m[3])


def match_version_spec(version: str, spec: str) -> bool:
    """Match a version against an exact version or >=lo,<hi. Invalid input raises ValueError."""
    current = parse_semver(version)
    if isinstance(spec, str) and spec.startswith('>='):
        lower, _, upper = spec[2:].partition(',<')
        lo, hi = parse_semver(lower), parse_semver(upper)
        if lo >= hi:
            raise ValueError('the upper version bound must exceed the lower bound')
        return lo <= current < hi
    return current == parse_semver(spec)


def to_plain_dict(obj: object) -> object:
    """Recursively export a contract to JSON primitives without runtime type metadata."""
    if is_dataclass(obj) and not isinstance(obj, type):
        return {f.name: to_plain_dict(getattr(obj, f.name)) for f in fields(obj)}
    if isinstance(obj, (list, tuple)):
        return [to_plain_dict(x) for x in obj]
    if isinstance(obj, dict):
        return {k: to_plain_dict(v) for k, v in obj.items()}
    if isinstance(obj, StrEnum):
        return obj.value
    return obj


def trust_key(plugin_id: str, origin_id: str) -> str:
    """Bind one exact ID and a locally verified source to an unambiguous config key."""
    if isinstance(plugin_id, str) and '/' in plugin_id:
        parse_plugin_id(plugin_id)
    else:
        parse_legacy_id(plugin_id)
    if not isinstance(origin_id, str) or not origin_id.strip():
        raise ValueError('cannot trust an unknown origin')
    return json.dumps([plugin_id, origin_id], ensure_ascii=False, separators=(',', ':'))


def portable_path(value: str) -> str:
    """Validate a package-relative POSIX path without rewriting the name on disk."""
    if not isinstance(value, str) or '\\' in value:
        raise ValueError('expected a relative path with forward slashes')
    for part in value.split('/'):
        if part in ('', '.', '..') or ':' in part or ntpath.isreserved(part):
            raise ValueError('invalid or reserved package path component')
    value.encode('utf-8')  # reject unpaired surrogates, including JSON escape sequences
    return value


def _kind(path):
    info = path.lstat()
    if (stat.S_ISLNK(info.st_mode) or path.is_junction()
            or (stat.S_ISREG(info.st_mode) and info.st_nlink != 1)):
        raise ValueError('links are not allowed in packages')
    if stat.S_ISDIR(info.st_mode):
        return 'directory'
    if stat.S_ISREG(info.st_mode):
        return 'file'
    raise ValueError('expected a regular file or directory')


def _files(folder, prefix=''):
    seen = set()
    for child in folder.iterdir():
        name = unicodedata.normalize('NFC', portable_path(child.name))
        if name.casefold() in seen:
            raise ValueError('ambiguous package path after normalization or case folding')
        seen.add(name.casefold())
        if _kind(child) == 'directory':
            if name != '__pycache__':
                yield from _files(child, prefix + name + '/')
        elif not name.endswith('.pyc'):
            yield (prefix + name).encode('utf-8'), child


def compute_package_digest(package_dir: Path) -> str:
    """Hash the published tree or standalone legacy .py file as sha256:<lowercase hex>."""
    root = Path(package_dir)
    if _kind(root) == 'directory':
        entries = sorted(_files(root))
    elif root.suffix == '.py':
        name = unicodedata.normalize('NFC', portable_path(root.name))
        entries = [(name.encode('utf-8'), root)]
    else:
        raise ValueError('expected a package directory or standalone legacy .py file')
    digest = hashlib.sha256()
    for name, path in entries:
        digest.update(len(name).to_bytes(8, 'big'))
        digest.update(name)
        with path.open('rb') as stream:
            digest.update(hashlib.file_digest(stream, 'sha256').digest())
    return 'sha256:' + digest.hexdigest()
