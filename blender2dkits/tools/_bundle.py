# SPDX-License-Identifier: GPL-3.0-or-later
"""One offline channel release. Each member remains an ordinary v1 plugin."""
import json
from pathlib import Path
import zipfile

from ..contracts import parse_plugin_id, parse_semver, portable_path
from . import _archive as archive

_GUIDES = ('INSTALL.md', 'CHANGELOG.md')


def is_bundle(source):
    path = Path(source)
    if not path.is_file() or path.is_symlink():
        return False
    with zipfile.ZipFile(path) as z:
        return any(i.filename.partition('/')[2] == 'bundle.json' for i in z.infolist())


def _metadata(tree, *, published):
    path = tree / 'bundle.json'
    if archive.local_file(path, tree) > 1024**2:
        raise ValueError('bundle.json is too large')
    meta = json.loads(path.read_text('utf-8-sig'))
    fields = {'schema_version', 'id', 'name', 'version', 'summary', 'plugins'}
    if published:
        fields.add('digests')
    if not isinstance(meta, dict) or set(meta) != fields:
        raise ValueError('unexpected bundle.json fields')
    if type(meta['schema_version']) is not int or meta['schema_version'] != 1:
        raise ValueError('unsupported bundle schema')
    parse_plugin_id(meta['id'])
    portable_path(meta['id'])
    parse_semver(meta['version'])
    for field in ('name', 'summary'):
        value = meta[field]
        if not isinstance(value, str) or not value.strip() or not value.isprintable():
            raise ValueError(f'invalid bundle {field}')
    members = meta['plugins']
    if not isinstance(members, list) or not 1 <= len(members) <= 128:
        raise ValueError('expected 1 to 128 plugins')
    for key in members:
        parse_plugin_id(key)
        portable_path(key)
    if len(set(members)) != len(members):
        raise ValueError('duplicate plugin ID in bundle')
    return meta


def _selected(source, meta):
    seen = {}
    for name in _GUIDES:
        path = source / name
        if path.exists():
            yield name, archive.local_file(path, source), path
    for key in meta['plugins']:
        folder = source / 'plugins' / key
        archive.local_file(folder / 'pack-files.txt', source)
        for rel in archive._selected(folder, True):
            name = f'plugins/{key}/{rel}'
            archive._check_name(name, seen)
            yield name, archive.local_file(source / name, source), source / name


def prepare(source, dest, *, export=False):
    """Validate the whole file budget and every member before any install."""
    if source.is_symlink() or source.is_junction() or dest.resolve().is_relative_to(source.resolve()):
        raise ValueError('invalid bundle source')
    dest.mkdir()
    if export:
        meta = _metadata(source, published=False)
        files = archive._copy(_selected(source, meta), dest, lambda p: p.open('rb'))
    else:
        with zipfile.ZipFile(source) as z:
            files = archive._copy(archive._zip_files(z), dest, z.open)
            if 'bundle.json' not in files:
                raise ValueError('missing bundle.json')
            meta = _metadata(dest, published=True)
            if z.infolist()[0].filename.partition('/')[0] != meta['id'].split('/')[1]:
                raise ValueError('wrong bundle ZIP root')
    groups = {key: {} for key in meta['plugins']}
    for name, size in files.items():
        if name == 'bundle.json' or name in _GUIDES:
            continue
        parts = name.split('/', 3)
        if len(parts) != 4 or parts[0] != 'plugins' or '/'.join(parts[1:3]) not in groups:
            raise ValueError(f'undeclared bundle file: {name}')
        groups['/'.join(parts[1:3])][parts[3]] = size
    members = []
    digests = {}
    for key, paths in groups.items():
        folder = dest / 'plugins' / key
        manifest, data = archive.validate_staged(folder, paths)
        if manifest.id != key:
            raise ValueError(f'member ID mismatch: {key}')
        digests[key] = data['digest']
        members.append((manifest, data, folder))
    if export:
        meta['digests'] = digests
        out = dest / 'bundle.json'
        out.write_bytes((json.dumps(meta, ensure_ascii=False, indent=2) + '\n').encode())
        files['bundle.json'] = out.stat().st_size
        if (len(files) > archive.MAX_ENTRIES or files['bundle.json'] > min(1024**2, archive.MAX_FILE)
                or sum(files.values()) > archive.MAX_TOTAL):
            raise ValueError('bundle exceeds size or file count limit')
    elif meta['digests'] != digests:
        raise ValueError('bundle member digest mismatch')
    return meta, files, members
