# SPDX-License-Identifier: GPL-3.0-or-later
"""A single portable release tree, built without importing the author's code."""
from __future__ import annotations

import json
import os
from pathlib import Path
import stat
import unicodedata
import zipfile

from ..contracts import compute_package_digest, portable_path
from ..manifest import read_manifest

MAX_ENTRIES = 4096
MAX_FILE = 128 * 1024**2
MAX_TOTAL = 512 * 1024**2
_RESERVED = {'.git', '.hg', '.svn', '.env', 'runs', 'logs', 'b2d.lock.json',
             '__pycache__', 'pack-files.txt', '.ssh', '.aws', '.venv'}


def local_file(path: Path, base: Path):
    """Reject symlinks and junctions in every component, including on Windows."""
    here = base
    for part in ('', *path.relative_to(base).parts):
        here /= part
        info = here.lstat()
        if getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError(f'reparse point: {here.name}')
        if not (stat.S_ISREG(info.st_mode) if here == path else stat.S_ISDIR(info.st_mode)):
            raise ValueError(f'not a regular file tree: {here.name}')
    if info.st_nlink != 1:
        raise ValueError('hard linked source')
    return info.st_size


def _check_name(name, seen, *, directory=False):
    """Check aliases at each level, including file/directory shadowing."""
    parts = portable_path(name).split('/')
    if len(parts) > 64 or len(name.encode('utf-8')) > 2048:
        raise ValueError('excessive path length')
    for i, component in enumerate(parts):
        key = unicodedata.normalize('NFC', component).casefold()
        if (key in _RESERVED or key.startswith('.env.') or
                key.endswith(('.pyc', '.pyo', '.pem', '.key', '.log'))):
            raise ValueError(f'private or generated path: {component}')
        path = '/'.join(parts[:i+1])
        folded = unicodedata.normalize('NFC', path).casefold()
        is_dir = directory or i < len(parts)-1
        if folded in seen and (not is_dir or seen[folded] != (path, True)):
            raise ValueError(f'ambiguous path: {path}')
        seen[folded] = path, is_dir


def _selected(root: Path, require_list: bool):
    listing = root / 'pack-files.txt'
    if require_list or os.path.lexists(listing):
        if local_file(listing, root) > 1024**2:
            raise ValueError('pack-files.txt too large')
        yield 'plugin.json'
        for name in listing.read_text('utf-8-sig').splitlines():
            if name and name != 'plugin.json':
                yield name
        return
    # An already published directory may have no author-side selection file.
    def walk(folder):
        for child in folder.iterdir():
            if child.is_symlink() or child.is_junction():
                raise ValueError('linked package entry')
            if child.is_dir():
                if len(child.relative_to(root).parts) >= 64:
                    raise ValueError('directory nesting exceeds limit')
                yield from walk(child)
            else:
                yield child.relative_to(root).as_posix()
    yield from walk(root)


def _zip_files(archive):
    root = None
    seen = {}
    explicit = set()
    if len(archive.filelist) > MAX_ENTRIES:
        raise ValueError('too many archive entries')
    for entry in archive.infolist():
        name = entry.orig_filename
        if name != entry.filename or name in explicit:
            raise ValueError('non-portable or duplicate archive entry')
        explicit.add(name)
        is_dir = entry.is_dir()
        outer, slash, inner = name.partition('/')
        if root is None:
            root = outer
        if root != outer or not slash:
            raise ValueError('expected one top-level package folder')
        portable_path(outer)
        if inner:
            _check_name(inner[:-1] if is_dir else inner, seen, directory=is_dir)
        kind = stat.S_IFMT(entry.external_attr >> 16)
        if (kind not in (0, stat.S_IFDIR if is_dir else stat.S_IFREG)
                or entry.flag_bits & 1 or entry.external_attr & stat.FILE_ATTRIBUTE_REPARSE_POINT
                or entry.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)):
            raise ValueError('unsupported archive entry')
        if is_dir:
            if entry.file_size:
                raise ValueError('unexpected directory data')
            continue
        yield inner, entry.file_size, entry


def _copy(items, dest: Path, opener):
    files = {}
    total = 0
    for name, size, item in items:
        if len(files) >= MAX_ENTRIES or size > MAX_FILE or total + size > MAX_TOTAL:
            raise ValueError('package exceeds size or file count limit')
        path = dest / name
        path.parent.mkdir(parents=True, exist_ok=True)
        written = 0
        with opener(item) as src, path.open('xb') as out:
            while chunk := src.read(1024**2):
                written += len(chunk)
                total += len(chunk)
                if written > size or total > MAX_TOTAL:
                    raise ValueError('unexpected decompressed size')
                out.write(chunk)
        if written != size:
            raise ValueError('truncated package member')
        files[name] = size
    return files


def prepare(source: Path, dest: Path, *, export=False):
    """Copy only selected files into a fresh staging tree, then validate it."""
    if dest.resolve().is_relative_to(source.resolve()):
        raise ValueError('staging directory inside source')
    if source.is_symlink() or source.is_junction():
        raise ValueError('linked source')
    dest.mkdir()
    folder = None
    if not export and source.is_file():
        with zipfile.ZipFile(source) as archive:
            files = _copy(_zip_files(archive), dest, archive.open)
            if archive.filelist:
                folder = archive.filelist[0].filename.partition('/')[0]
    else:
        def items():
            seen = {}
            for name in _selected(source, export):
                _check_name(name, seen)
                path = source / name
                yield name, local_file(path, source), path
        files = _copy(items(), dest, lambda p: p.open('rb'))
    return validate_staged(dest, files, folder)


def validate_staged(dest, files, folder=None):
    if 'plugin.json' not in files:
        raise ValueError('plugin.json missing at package root')
    manifest = read_manifest(dest)
    portable_path(manifest.id)
    slug = manifest.id.split('/')[1]
    if folder is not None and folder != slug:
        raise ValueError('ZIP root must match the package name')
    raw = json.loads((dest / "plugin.json").read_text("utf-8-sig"))
    for name in (raw.get('entry'), raw.get('docs')):
        if name and name not in files:
            raise ValueError(f'not included with exact spelling: {name}')
    for cap in raw["capabilities"]:
        for name in (cap.get(k) for k in ("docs", "asset", "preview", "example")):
            if name and name not in files:
                raise ValueError(f'not included in release: {name}')
    return manifest, dict(plugin_id=manifest.id, display_name=manifest.display_name or manifest.id,
                          category=manifest.category, min_core=manifest.min_core,
                          version=manifest.version, files=files,
                          size=sum(files.values()), digest=compute_package_digest(dest),
                          entry=manifest.entry, requires=manifest.requires)


def write_zip(dest, tree, slug, names):
    """Publish a complete archive without replacing a previously shared file."""
    import tempfile
    with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as stream:
        tmp = Path(stream.name)
    try:
        with zipfile.ZipFile(tmp, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
            for name in sorted(names):
                # Rebuilding an unchanged release must preserve its ZIP checksum.
                info = zipfile.ZipInfo(f'{slug}/{name}')
                info.create_system = 3
                info.external_attr = 0o100644 << 16
                info.compress_type = zipfile.ZIP_DEFLATED
                with (tree / name).open('rb') as src, archive.open(info, 'w') as dst:
                    while block := src.read(1024**2):
                        dst.write(block)
        if os.name == 'nt':
            # Windows rename is atomic and never overwrites an existing path.
            tmp.rename(dest)
        else:
            os.link(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)
