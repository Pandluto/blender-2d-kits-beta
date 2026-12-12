# SPDX-License-Identifier: GPL-3.0-or-later
"""Offline discovery over local declarations and static indexes. No plugin code runs here."""
from collections import defaultdict
import json
from pathlib import Path
import re

from . import contracts as c
from .manifest import inspect_manifest, validate_manifest

Status = c.CapabilityStatus
_ROOT = Path(__file__).resolve().parents[2]


class DiscoveryError(ValueError):
    """A failed or ambiguous static lookup with diagnostic details."""

    def __init__(self, code, message, candidates=()):
        self.diagnostics = (c.Diagnostic(code, 'error', message, causes=tuple(candidates)),)
        super().__init__(message)


def _records(data, field):
    rows = data.get(field) if isinstance(data, dict) else data
    if not isinstance(rows, list) or not all(isinstance(x, dict) for x in rows):
        raise ValueError('expected an array of index records')
    return rows


def load_static_core_index(path: Path | None = None) -> list[dict]:
    """Read an exported array or {capabilities: [...]} index without introspection."""
    path = Path(path) if path is not None else _ROOT / 'core_index.json'
    if not path.is_file():
        return []
    return _records(json.loads(path.read_text(encoding='utf-8')), 'capabilities')


def load_registry_snapshots(cache_dir: Path) -> tuple[list[dict], str, list[c.Diagnostic]]:
    """Read local registry.json and per-source subdirectories. No network requests."""
    records, diagnostics = [], []
    latest = ''
    cache = Path(cache_dir)
    for p in sorted([cache / 'registry.json', *cache.glob('*/registry.json')]):
        if not p.is_file():
            continue
        try:
            if not p.resolve().is_relative_to(cache.resolve()):
                raise ValueError('registry outside cache')
            data = json.loads(p.read_text(encoding='utf-8'))
            stamp = data.get('snapshot_time', '') if isinstance(data, dict) else ''
            if not isinstance(stamp, str):
                raise ValueError('invalid timestamp')
            rows = _records(data, 'plugins')
            records.extend(dict(row, snapshot_time=stamp) for row in rows)
            latest = max(stamp, latest)
        except (OSError, ValueError, RecursionError):
            diagnostics.append(c.Diagnostic('MANIFEST_INVALID_JSON', 'warning', 'Invalid registry snapshot'))
    return records, latest, diagnostics


def _local(path, reader, origins, disabled, trusted, bundled, diagnostics):
    source, origin_id = origins.get(path, ('local', ''))
    manifest, issues = reader(path)
    diagnostics.extend(issues)
    row = dict(id='', version='', source=source, origin_id=origin_id, digest='', enabled=False,
               trusted=False, selected=False, has_code=False, root_dir=str(path), manifest=manifest,
               status=Status.BROKEN_MANIFEST, requires_attention=tuple(d.message for d in issues))
    if manifest is None:
        return row
    row.update(display_name=manifest.display_name or manifest.id, category=manifest.category,
               id=manifest.id, version=manifest.version, enabled=manifest.id not in disabled,
               has_code=bool(manifest.entry), root_dir=manifest.root_dir or str(path))
    try:
        digest = c.compute_package_digest(path)
        permissions = bundled if source == 'bundled' else trusted
        confirmed = bool(origin_id and permissions.get(c.trust_key(manifest.id, origin_id)) == digest)
    except (ValueError, OSError, RecursionError):
        row['requires_attention'] = ('invalid package tree',)
        diagnostics.append(c.Diagnostic('PACKAGE_INVALID', 'error', 'Cannot fingerprint package', manifest.id))
        return row
    row.update(digest=digest, trusted=confirmed, status=Status.CONFLICT)
    return row


def _legacy_version(version):
    match = re.match(r'\s*v?(\d+(?:\.\d+)*)', version)
    if not match:
        raise ValueError('invalid legacy version')
    parts = tuple(int(x) for x in match[1].split('.'))
    return parts + (0,) * max(0, 3 - len(parts))


def _alias_map(packages, *, include_legacy=False):
    """Use only the chosen manifest per ID, keeping unresolved candidates for conflict diagnostics."""
    selected = {row['id'] for row in packages if row['selected']}
    aliases = defaultdict(set)
    for row in packages:
        m = row['manifest']
        if not m or (m.id in selected and not row['selected']):
            continue
        for alias in m.legacy_ids:
            aliases[alias].add(m.id)
        if include_legacy and m.source_kind == 'legacy_ast':
            aliases[m.id].add(m.id)
    return aliases


def _resolve(packages, selected, core_version, diagnostics):
    """Resolve a single source per ID before evaluating transitive dependency status."""
    groups = defaultdict(list)
    for row in packages:
        if row['manifest']:
            groups[row['id']].append(row)

    chosen = {}
    for pid, group in groups.items():
        candidates = [r for r in group if pid not in selected or r['origin_id'] == selected[pid]]
        if len(candidates) == 1 and candidates[0]['status'] != Status.BROKEN_MANIFEST:
            chosen[pid] = candidates[0]
            candidates[0]['selected'] = True
        elif len(group) > 1 or pid in selected:
            diagnostics.append(c.Diagnostic('SOURCE_CONFLICT', 'error', 'Select a source', pid,
                                            causes=tuple(r['origin_id'] for r in group)))
    aliases = _alias_map(packages, include_legacy=True)
    done, visiting = set(), []

    def status(pid):
        if pid not in chosen:
            return Status.MISSING_DEPENDENCY
        row = chosen[pid]
        if pid in done:
            return row['status']
        if pid in visiting:
            cycle = visiting[visiting.index(pid):] + [pid]
            diagnostics.append(c.Diagnostic('DEPENDENCY_CYCLE', 'error', ' -> '.join(cycle), pid,
                                            causes=tuple(cycle)))
            return Status.MISSING_DEPENDENCY
        m = row['manifest']
        if not row['enabled']:
            return Status.DISABLED
        normalize = _legacy_version if m.source_kind == 'legacy_ast' else c.parse_semver
        if m.min_core and normalize(m.min_core) > normalize(core_version):
            return Status.INCOMPATIBLE_CORE
        visiting.append(pid)
        missing, untrusted = [], []
        deps = list(m.requires.items())
        for name in m.legacy_requires:
            targets = aliases.get(name, set())
            if len(targets) == 1:
                deps.append((next(iter(targets)), ''))
            else:
                missing.append(name)
        for dep, spec in deps:
            reason = f'{dep} {spec}'.strip()
            state = status(dep)
            if state not in (Status.READY, Status.UNTRUSTED):
                missing.append(reason)
            elif spec and not c.match_version_spec(chosen[dep]['version'], spec):
                missing.append(reason)
            elif state == Status.UNTRUSTED:
                untrusted.append(dep)
        visiting.pop()
        if row['has_code'] and not row['trusted']:
            untrusted.append(pid)
        row['requires_attention'] = tuple(missing + untrusted)
        row['status'] = Status.MISSING_DEPENDENCY if missing else Status.UNTRUSTED if untrusted else Status.READY
        done.add(pid)
        return row['status']

    for pid, row in chosen.items():
        row['status'] = status(pid)
    return groups, aliases


def _index_rows(data, *, core):
    """Flatten manifest-shaped snapshots or pre-exported static capabilities."""
    if not isinstance(data, dict):
        raise ValueError('expected a record')
    if not core and 'capabilities' in data:
        m = validate_manifest(data)
        for cap in m.capabilities:
            yield dict(c.to_plain_dict(cap), ref=f'{m.id}#{cap.id}', version=m.version,
                       snapshot_time=data.get('snapshot_time', ''), has_code=bool(m.entry), requires=m.requires)
    else:
        yield data


def has_local_provider(ids):
    """An installed or selected source blocks checkout fallback even if it cannot activate."""
    from . import env
    paths = env.resolve_home()
    cfg = env.load_config(paths)
    ids = set(ids)
    if any(pid in cfg.installed_origins or pid in cfg.selected_sources or pid in cfg.disabled
           or (Path(paths.plugins_dir) / pid).exists() for pid in ids):
        return True
    for root in env.package_dirs(paths):
        declaration, _ = inspect_manifest(root)
        if declaration and declaration.id in ids:
            return True
    return False


def local_inventory(paths):
    """Selected and conflicting installed packages, without importing Blender or plugin code."""
    from . import env, __version__
    cfg = env.load_config(paths)
    roots = env.package_dirs(paths)
    install = Path(__file__).resolve().parents[2]
    bundled = env.bundled_digests(install) if (install / 'bundled-digests.json').exists() else {}
    return build_catalog(core_index=[], core_version=__version__,
                         plugin_dirs=roots, origins=env.package_origins(roots, paths),
                         disabled_ids=set(cfg.disabled), selected_sources=cfg.selected_sources,
                         trusted_digests=cfg.trusted_digests, bundled_digests=bundled)['plugins']


def build_catalog(
    *,
    core_index: list[dict] | None = None,
    plugin_dirs: list[Path] = (),
    origins: dict[Path, tuple[str, str]] | None = None,
    disabled_ids: set[str] = frozenset(),
    selected_sources: dict[str, str] | None = None,
    trusted_digests: dict[str, str] | None = None,
    bundled_digests: dict[str, str] | None = None,
    snapshots: list[dict] | None = None,
    snapshot_time: str = '',
    core_version: str = '1.0.0',
    manifest_reader=None,
) -> dict:
    """Build a local catalog from package roots, optional trusted core metadata and cached offers."""
    diagnostics = []
    if core_index is None:
        core_index = load_static_core_index()
    if not core_index:
        diagnostics.append(c.Diagnostic('MANIFEST_MISSING_FIELD', 'info', 'Core index not available'))
    if not snapshots:
        diagnostics.append(c.Diagnostic('SNAPSHOT_OFFLINE', 'info', 'No registry snapshot. Local results only.'))
    directories = dict.fromkeys(Path(p).absolute() for p in plugin_dirs)
    sources = {Path(k).absolute(): v for k, v in (origins or {}).items()}
    packages = [_local(path, manifest_reader or inspect_manifest, sources, disabled_ids,
                       trusted_digests or {}, bundled_digests or {}, diagnostics) for path in directories]
    groups, aliases = _resolve(packages, selected_sources or {}, core_version, diagnostics)
    entries = []
    for row in packages:
        m = row['manifest']
        if not m or m.source_kind == 'legacy_ast' or row['status'] == Status.BROKEN_MANIFEST:
            continue
        if not row['selected'] and any(r['selected'] for r in groups[m.id]):
            continue
        for cap in m.capabilities:
            hit = c.SearchHit(f'{m.id}#{cap.id}', m.id, m.version, cap.name, cap.type, row['status'],
                              row['source'], row['origin_id'], cap.summary, cap.preview, row['has_code'],
                              row['requires_attention'])
            raw = dict(c.to_plain_dict(cap), display_name=m.display_name, category=m.category)
            entries.append((hit, raw, row))
    for core, records in ((True, core_index), (False, snapshots or [])):
        for record in records:
            try:
                for raw in _index_rows(record, core=core):
                    ref = c.parse_capability_ref(raw['ref'])
                    if not core and ref.plugin_id in groups:
                        continue
                    source = 'core' if core else 'registry'
                    hit = c.SearchHit(ref.ref, ref.plugin_id, str(raw.get('version', core_version if core else '')),
                                      str(raw['name']), c.CapabilityType(raw['type']),
                                      Status.READY if core else Status.NOT_INSTALLED, source,
                                      'core:builtin' if core else '', str(raw.get('summary', '')),
                                      c.portable_path(raw['preview']) if raw.get('preview') else '',
                                      bool(raw.get('has_code')), snapshot_time=str(raw.get('snapshot_time', '')))
                    entries.append((hit, raw, None))
            except (ValueError, TypeError, KeyError):
                diagnostics.append(c.Diagnostic('MANIFEST_INVALID_JSON', 'warning', 'Invalid static catalog item'))
    return dict(capabilities=[item[0] for item in entries], plugins=packages, diagnostics=diagnostics,
                snapshot_time=snapshot_time, offline=True, _entries=entries, _groups=groups, _aliases=aliases)


_DIMENSION = re.compile(r'(?<![a-z0-9])[23]d(?![a-z0-9])|二维|三维')


def _dimensions(text):
    return {{"二维": "2d", "三维": "3d"}.get(tag, tag) for tag in _DIMENSION.findall(text)}


def _score(query, hit, raw):
    if not query:
        return 1
    if query in (hit.ref.casefold(), hit.name.casefold(), hit.ref.split('#')[-1].casefold()):
        return 4
    fields = (hit.name, hit.ref, hit.summary, raw.get('display_name'), raw.get('category'), raw.get('input'), raw.get('output'),
              raw.get('keywords'), raw.get('operations'), raw.get('runtime'))
    text = ' '.join(str(v) for v in fields if v).casefold()
    # A dimension qualifies the task. Matching only 'effects' must not return
    # a 2D image filter for '3D effects', or only '2D' for '2D motion'.
    wanted = _dimensions(query)
    if wanted:
        domain = _dimensions(str(raw.get('category') or '').casefold()) or _dimensions(text)
        if not wanted.intersection(domain):
            return 0
        if query in text:
            return 3
        query = _DIMENSION.sub(' ', query).strip(' -_/')
        if not query:
            return 2
    if query in text:
        return 3
    words = re.findall(r'(?=([\u3400-\u9fff]{2}))', query) + query.split()
    if any(x in text for x in words if len(x) > 1):
        return 2
    return 0


def search(catalog_data: dict, query: str = '', *, limit: int = 5, offset: int = 0,
           cap_type: str | None = None, status: Status | None = None, include_all: bool = False) -> dict:
    """Search ready items by default, filtering before ranking and pagination."""
    if limit <= 0 or offset < 0 or (status is not None and include_all):
        raise ValueError('expected positive limit, nonnegative offset and at most one status selector')
    state = None if include_all else Status(status) if status is not None else Status.READY
    kind = c.CapabilityType(cap_type) if cap_type else None
    query = query.strip().casefold()
    ordered = []
    for hit, raw, _ in catalog_data['_entries']:
        if (state and hit.status != state) or (kind and hit.type != kind):
            continue
        score = _score(query, hit, raw)
        if score:
            ordered.append((-score, hit))
    ordered.sort(key=lambda item: (item[0], item[1].ref, item[1].origin_id))
    result = dict(items=[h for _, h in ordered[offset:offset + limit]], total=len(ordered),
                  offset=offset, limit=limit, snapshot_time=catalog_data['snapshot_time'], offline=True)
    if not ordered and query and state == Status.READY and kind is None:
        result['interfaces'] = [h.ref for h in catalog_data['capabilities']
                                if h.status == Status.READY and h.type == 'interface'][:5]
    return result


def _lookup(data, name):
    groups = data['_groups']
    ids = {name} if name in groups and '/' in name else data['_aliases'].get(name, set())
    if len(ids) > 1:
        raise DiscoveryError('SHORT_NAME_AMBIGUOUS', 'Ambiguous legacy ID', sorted(ids))
    if ids:
        rows = groups[next(iter(ids))]
        active = [r for r in rows if r['selected']] or rows
        if len(active) != 1:
            raise DiscoveryError('SOURCE_CONFLICT', 'Select a source', [r['origin_id'] for r in active])
        return active[0], None, None
    matches = [(row, hit, raw) for hit, raw, row in data['_entries']
               if name == hit.ref or name == hit.ref.split('#')[-1]]
    if not matches:
        # An exact canonical ref or short ID always takes precedence over
        # a translated label or a human-facing name such as bake.run.
        matches = [(row, hit, raw) for hit, raw, row in data['_entries'] if name == hit.name]
    if not matches:
        raise DiscoveryError('INVALID_ARGUMENT', 'Unknown package or capability')
    if len(matches) != 1:
        refs = {h.ref for _, h, _ in matches}
        if len(refs) == 1:
            raise DiscoveryError('SOURCE_CONFLICT', 'Select a source', [h.origin_id for _, h, _ in matches])
        raise DiscoveryError('SHORT_NAME_AMBIGUOUS', 'Ambiguous capability', sorted(refs))
    return matches[0]


def show(catalog_data: dict, ref_or_short: str) -> dict:
    """Show one package or capability of any status, without exposing absolute local paths."""
    if '/' in ref_or_short and '#' not in ref_or_short and ref_or_short not in catalog_data['_groups']:
        # Core and cached packages have no local manifest row, but can still
        # be inspected by package ID without pretending they were installed.
        items = [(hit, raw) for hit, raw, _ in catalog_data['_entries'] if hit.plugin_id == ref_or_short]
        if items:
            hit, raw = items[0]
            if any((other.source, other.version) != (hit.source, hit.version) for other, _ in items):
                raise DiscoveryError('SOURCE_CONFLICT', 'Ambiguous static package', [h.ref for h, _ in items])
            return dict(id=hit.plugin_id, version=hit.version, source=hit.source, origin_id=hit.origin_id,
                        status=hit.status.value, enabled=hit.source == 'core', trusted=hit.source == 'core',
                        has_code=any(item.has_code for item, _ in items), digest='', requires=raw.get('requires', {}),
                        capabilities=[item.ref.split('#')[-1] for item, _ in items])
    row, hit, raw = _lookup(catalog_data, ref_or_short)
    result = {}
    if row:
        result.update({k: v for k, v in row.items() if k not in ('manifest', 'root_dir')})
        result['requires'] = row['manifest'].requires
        result['capabilities'] = [cap.id for cap in row['manifest'].capabilities]
    if hit:
        result.update({k: raw[k] for k in ('signature', 'parameters', 'operations', 'input', 'output',
                       'example', 'docs', 'runtime', 'keywords', 'time_base', 'pixel_format', 'keyable',
                       'asset', 'loader', 'preview_mode', 'depends_on', 'duration_frames', 'fps')
                       if k in raw})
        result.update(c.to_plain_dict(hit))
        result.setdefault('signature', None)
        result['preview_available'] = bool(hit.preview)
        if not row:
            result.update(enabled=hit.source == 'core', trusted=hit.source == 'core',
                          requires=raw.get('requires', {}), digest='')
    return c.to_plain_dict(result)


def read_doc(catalog_data: dict, ref_or_plugin: str) -> dict:
    """Read one local document as untrusted text, checking containment again at read time."""
    row, hit, raw = _lookup(catalog_data, ref_or_plugin)
    if row is None and hit.source != 'core':
        raise DiscoveryError('DEPENDENCY_MISSING', 'Install the package to read its documentation')
    root = Path(row['root_dir']) if row else _ROOT
    value = (raw or {}).get('docs') or (row['manifest'].docs if row else '')
    if not value:
        raise DiscoveryError('MANIFEST_MISSING_FIELD', 'No document declared')
    try:
        path = root
        for part in c.portable_path(value).split('/'):
            path /= part
            if path.is_symlink() or path.is_junction():
                raise ValueError()
        if root.is_symlink() or root.is_junction() or not path.resolve().is_relative_to(root.resolve()):
            raise ValueError()
        if not path.is_file() or path.stat().st_nlink != 1:
            raise FileNotFoundError()
        content = path.read_text(encoding='utf-8')
    except UnicodeError as exc:
        raise DiscoveryError('MANIFEST_INVALID_JSON', 'Document is not UTF-8') from exc
    except ValueError as exc:
        raise DiscoveryError('MANIFEST_PATH_ESCAPE', 'Invalid documentation path') from exc
    except OSError as exc:
        raise DiscoveryError('MANIFEST_MISSING_FIELD', 'Missing document') from exc
    return dict(ref=hit.ref if hit else row['id'], path=value, content=content, content_trusted=False)
