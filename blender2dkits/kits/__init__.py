# SPDX-License-Identifier: GPL-3.0-or-later
"""Compatibility for the five former style modules.

Distributions contain forwarding modules only. Install the corresponding
channel, review the source, trust and enable its member before importing it.
Listing installed kits does not import bpy or execute plugin code.
"""
from __future__ import annotations

import ast
from pathlib import Path

from .. import discovery

__all__ = ['KITS', 'discover', 'list_kits', 'load_kit']

_HERE = Path(__file__).resolve().parent
_LEGACY = _HERE / '_legacy'
_NAMES = ('analytical_grid', 'chromatic_studio', 'industrial_slice', 'inspection_boxes', 'reion')
_IDS = {name: 'pandluto/' + name.replace('_', '-') for name in _NAMES}

# Only source checkouts contain the original regression fixtures. Preserve their
# old module names so existing source tests and saved origins remain comparable.
# Managed sources take precedence even when disabled or awaiting approval.
_CHECKOUT = _LEGACY.is_dir() and not discovery.has_local_provider(_IDS.values())
if _CHECKOUT:
    __path__.insert(0, str(_LEGACY))


def _managed_id(name):
    return None if _CHECKOUT else _IDS.get(name)


def _implementation(name):
    from importlib import import_module
    from .. import plugins
    return import_module(plugins.activate(_IDS[name]).module)


def _installed():
    from .. import env
    names = {pid: name for name, pid in _IDS.items()}
    out = {}
    for row in discovery.local_inventory(env.resolve_home()):
        if not row['selected'] or row['id'] not in names:
            continue
        m = row['manifest']
        name = names[m.id]
        out[name] = dict(id=name, plugin_id=m.id, version=m.version, module=f'{__name__}.{name}',
                         doc=m.display_name, status=str(row['status']),
                         effects=[c.id for c in m.capabilities if c.type == 'effect'],
                         layers=[c.id for c in m.capabilities if c.type == 'layer'])
    return out


def _static_meta(file: Path):
    """Read PLUGIN dict statically without importing the module (safe with or without bpy)."""
    try:
        from .. import plugins
        return plugins._static_meta(file)
    except ImportError:
        pass
    try:
        tree = ast.parse(file.read_text(encoding='utf-8'))
    except Exception:
        return None
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for tgt in node.targets:
                if isinstance(tgt, ast.Name) and tgt.id == 'PLUGIN':
                    try:
                        val = ast.literal_eval(node.value)
                        return val if isinstance(val, dict) else None
                    except Exception:
                        return None
    return None


def _scan():
    if not _CHECKOUT:
        return _installed()
    out = {}
    for child in sorted(_LEGACY.iterdir()):
        if child.name.startswith('_'):
            continue
        if child.is_dir() and (child / '__init__.py').is_file():
            file, mod = child / '__init__.py', f'{__name__}.{child.name}'
        elif child.is_file() and child.suffix == '.py':
            file, mod = child, f'{__name__}.{child.stem}'
        else:
            continue
        meta = _static_meta(file)
        if meta and isinstance(meta.get('id'), str):
            out[meta['id']] = {
                'id': meta['id'],
                'version': str(meta.get('version', '')),
                'module': mod,
                'doc': str(meta.get('doc', '')),
                'effects': list(meta.get('effects', []) or []),
                'layers': list(meta.get('layers', []) or []),
            }
    return out


KITS = tuple(sorted(_scan()))


def discover():
    """Return metadata dicts for every kit found under ``blender2dkits.kits`` without importing them."""
    table = _scan()
    return [table[k] for k in sorted(table)]


def list_kits():
    """Return sorted kit identifiers available under ``blender2dkits.kits``."""
    return sorted(_scan())


def load_kit(name):
    """Load a kit by id or module short name (e.g. ``'reion'``, ``'inspection_boxes'``) through ``blender2dkits.plugins``."""
    from .. import plugins
    key = str(name)
    target = _managed_id(key)
    if target:
        return plugins.activate(target)
    table = _scan()
    if key in table:
        return plugins.load(table[key]['module'])
    for meta in table.values():
        if meta['module'].rsplit('.', 1)[-1] == key:
            return plugins.load(meta['module'])
    return plugins.load(key)
