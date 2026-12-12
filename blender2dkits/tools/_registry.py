# SPDX-License-Identifier: GPL-3.0-or-later
"""Explicit, metadata-only refresh of configured directory snapshots."""
from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import re
import tempfile
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, Request

from .. import discovery, env

_LIMIT = 4 * 1024 * 1024


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def _fetch(source):
    if 'path' in source:
        path = Path(source['path'])
        if not path.is_absolute() or not path.is_file():
            raise ValueError('expected a configured absolute registry path')
        with path.open('rb') as f:
            return f.read(_LIMIT + 1)
    url = source.get('url', '')
    parts = urlsplit(url)
    if parts.scheme != 'https' or not parts.hostname or parts.username is not None or parts.fragment:
        raise ValueError('expected a configured HTTPS registry')
    try:
        with build_opener(_NoRedirect()).open(Request(url, headers={'Accept': 'application/json'}),
                                               timeout=12) as result:
            return result.read(_LIMIT + 1)
    except (URLError, OSError) as exc:
        raise ValueError('registry request failed, retained the previous snapshot') from exc


def refresh(paths):
    """Only callers of refresh may contact the configured metadata endpoint."""
    sources = env.load_config(paths).registries
    seen = set()
    staged = []
    for source in sources:
        name = source.get('name', '')
        if not re.fullmatch('[a-z][a-z0-9-]{0,62}', name) or name in seen:
            raise ValueError('invalid or duplicate registry name')
        seen.add(name)
        raw = _fetch(source)
        if len(raw) > _LIMIT:
            raise ValueError('registry exceeds 4 MiB')
        try:
            data = json.loads(raw.decode('utf-8-sig'))
            if not isinstance(data, dict) or not isinstance(data.get('plugins'), list):
                raise ValueError()
            stamp = datetime.now(timezone.utc).isoformat()
            rows = data['plugins']
            if not all(isinstance(row, dict) for row in rows):
                raise ValueError()
            checked = discovery.build_catalog(core_index=[], snapshots=rows,
                                               snapshot_time=stamp)
            if any(issue.code == 'MANIFEST_INVALID_JSON' for issue in checked['diagnostics']):
                raise ValueError()
            text = json.dumps(dict(plugins=rows, snapshot_time=stamp), ensure_ascii=False, allow_nan=False)
        except (ValueError, RecursionError, TypeError, KeyError, AttributeError) as exc:
            raise ValueError('invalid registry, retained the previous snapshot') from exc
        staged.append((name, text, len(rows)))
    if staged:
        with env.package_access(paths, write=True):
            for name, text, _ in staged:
                directory = Path(paths.cache_dir) / name
                if directory.is_symlink() or directory.is_junction():
                    raise ValueError('linked registry cache')
                directory.mkdir(exist_ok=True)
                with tempfile.TemporaryDirectory(dir=directory) as work:
                    path = Path(work) / 'snapshot'
                    path.write_text(text, encoding='utf-8')
                    path.replace(directory / 'registry.json')
    return dict(updated={name: count for name, _, count in staged})
