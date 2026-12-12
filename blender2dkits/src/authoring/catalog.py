"""blender2dkits.catalog - a machine-readable catalogue of the whole public API, built by introspection (nothing is hand-written).

    from blender2dkits import catalog
    data = catalog.catalog()                 # dict: modules -> functions / classes, plus the fx effects; JSON-serialisable
    print(catalog.catalog_text())            # the same as markdown (this is what docs/API.md holds)
    catalog.write_api_md()                   # regenerate docs/API.md
    catalog.catalog(["core", "mask"])        # only some modules

Every module's public functions (names without a leading underscore, defined in that module, plus anything the module lists in
``__all__``) are read with `inspect`: name, signature with defaults, first doc line, the module's doc file. Private names are
left out (their count is reported per module). Modules that cannot be imported are listed under ``errors``. Details and the
schema: ``docs/reference/authoring/catalog.md``.
"""
from __future__ import annotations

import importlib
import importlib.util
import inspect
import json
from pathlib import Path

__all__ = ['MODULES', 'TIERS', 'catalog', 'catalog_text', 'catalog_json', 'write_api_md']

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = (__package__ or 'blender2dkits').split('.')[0]
MODULES = ['core', 'text', 'blur', 'mask', 'anim', 'sequence', 'fx', 'readback', 'grain', 'shape', 'check', 'video', 'audio',
           'glsl', 'gltf', 'bake', 'easing', 'halftone', 'stretch', 'comp', 'plugins', 'forge', 'particles', 'translate', 'translate_data', 'wipes', 'motionfx', 'distortfx', 'lookfx',
           'gradefx', 'genfx', 'stylefx', 'pathops', 'curves']
MODULES.append('review')
MODULES.append('dissolvefx')
MODULES.append('layer3d')
MODULES.append('framing')
MODULES.append('techniques')
MODULES.append('layout')
# Listing the core API must not load optional code from a user's plugin home.
if (ROOT / 'pilots/trace-paper/__init__.py').is_file():
    from .discovery import has_local_provider as _has_provider
    if not _has_provider({'pandluto/trace-paper'}):
        MODULES.append('tracefx')
MODULES.append('canvas')
MODULES.append('dim')
MODULES.append('devices')
MODULES.append('keyframe_check')
MODULES.append('shared_motion')
MODULES.extend(('compute', 'primitives', 'report'))

# Logical packaging only. Keep MODULES in its original catalogue / provider import order.
TIERS = {
    'core': ('core', 'devices', 'blur', 'mask', 'anim', 'framing', 'techniques', 'curves', 'easing', 'sequence', 'fx', 'bake', 'plugins', 'forge', 'readback', 'check', 'keyframe_check', 'shared_motion', 'compute', 'primitives', 'report'),
    'effects': ('comp', 'shape', 'grain', 'halftone', 'stretch', 'particles', 'wipes', 'motionfx', 'distortfx',
                'lookfx', 'gradefx', 'genfx', 'stylefx', 'pathops', 'dissolvefx', 'layout', 'canvas')
               + (('tracefx',) if 'tracefx' in MODULES else ()),
    'text': ('text',),
    'media': ('video', 'audio', 'glsl', 'gltf', 'layer3d', 'dim'),
    'review': ('review', 'catalog', 'translate', 'translate_data'),
}


def _first_line(obj):
    doc = inspect.getdoc(obj) or ''
    for line in doc.splitlines():
        if line.strip():
            return line.strip()
    return ''


def _signature(fn):
    try:
        return str(inspect.signature(fn))
    except (TypeError, ValueError):
        return '(...)'


def _doc_file(name):
    name = {'devices': 'render', 'keyframe_check': 'check'}.get(name, name)
    direct = ROOT / 'docs' / f'{name}.md'
    if direct.is_file():
        return direct.relative_to(ROOT).as_posix()
    refs = list((ROOT / 'docs/reference').glob(f'*/{name}.md'))
    if len(refs) > 1:
        raise ValueError(f'Ambiguous module documentation for {name}')
    return refs[0].relative_to(ROOT).as_posix() if refs else None


def _public(mod, pred):
    """Public members of `mod` that satisfy `pred`: defined in the module, or listed in its ``__all__``."""
    allowed = set(getattr(mod, '__all__', ()) or ())
    out, private = [], 0
    for n, obj in inspect.getmembers(mod, pred):
        local = getattr(obj, '__module__', None) == mod.__name__
        if n.startswith('_'):
            private += local
            continue
        if local or n in allowed:
            out.append((n, obj))
    return out, private


def _function(modname, n, fn):
    return {'name': n, 'qualname': f'{modname}.{n}', 'kind': 'function', 'signature': _signature(fn), 'doc': _first_line(fn)}


def _class(modname, n, cls):
    methods = []
    for mn, m in inspect.getmembers(cls, inspect.isfunction):
        if not mn.startswith('_') and m.__qualname__.startswith(cls.__name__ + '.'):
            methods.append({'name': mn, 'signature': _signature(m), 'doc': _first_line(m)})
    return {'name': n, 'qualname': f'{modname}.{n}', 'kind': 'class', 'signature': _signature(cls), 'doc': _first_line(cls),
            'methods': methods}


def _module(name):
    mod = importlib.import_module(f'{PACKAGE}.{name}')
    funcs, priv = _public(mod, inspect.isfunction)
    classes, priv_c = _public(mod, inspect.isclass)
    return {'name': name, 'doc_file': _doc_file(name), 'summary': _first_line(mod),
            'functions': [_function(name, n, f) for n, f in funcs],
            'classes': [_class(name, n, c) for n, c in classes],
            'private_excluded': priv + priv_c}


def catalog(modules=None):
    """The public API as plain data (JSON-serialisable)::

        {"package": "blender2dkits", "version": "...",
         "modules": [{"name", "doc_file" (relative to the package, or None), "summary", "private_excluded",
                      "functions": [{"name", "qualname", "kind": "function", "signature", "doc"}],
                      "classes":   [{"name", "qualname", "kind": "class", "signature", "doc", "methods": [...]}]}],
         "effects": fx.catalog(),            # only when fx is among the modules
         "errors": {module: message}}        # modules that could not be imported

    `modules`: a list of module names (default `MODULES`; a name whose file does not exist, such as ``easing`` before it was
    added, is skipped silently). Functions are in definition order."""
    names = list(modules) if modules is not None else list(MODULES)
    out, errors = [], {}
    names = [n for n in names if modules is not None or importlib.util.find_spec(f'{PACKAGE}.{n}') is not None]
    for n in names:                     # import all first: a module may register effects (fx.<id> constructors) into another
        try:
            importlib.import_module(f'{PACKAGE}.{n}')
        except Exception:                                        # noqa: BLE001 - reported below by _module
            pass
    for n in names:
        try:
            out.append(_module(n))
        except Exception as e:                                   # noqa: BLE001 - reported, not raised
            errors[n] = f'{type(e).__name__}: {e}'
    pkg = importlib.import_module(PACKAGE)
    res = {'package': PACKAGE, 'version': getattr(pkg, '__version__', ''), 'modules': out}
    if any(m['name'] == 'fx' for m in out):
        res['effects'] = importlib.import_module(f'{PACKAGE}.fx').catalog()
    res['errors'] = errors
    return res


def catalog_json(modules=None, indent=1):
    """`catalog` as JSON text."""
    return json.dumps(catalog(modules), indent=indent, ensure_ascii=False)


def _g(v):
    return f'{v:g}' if isinstance(v, float) else str(v)


def catalog_text(modules=None):
    """`catalog` as markdown: one section per module (doc file, summary), one line per function with its signature and first doc
    line, classes with their methods, then the fx effects with their parameters."""
    data = catalog(modules)
    L = [f"# {data['package']} API (version {data['version']})", '',
         'Generated by `catalog.write_api_md()` from the code (introspection): do not edit by hand. Private names (leading underscore) '
         'are left out. Each module section names its doc file.', '']
    for m in data['modules']:
        L.append(f"## {m['name']}" + (f" ({m['doc_file']})" if m['doc_file'] else ' (no doc file)'))
        if m['summary']:
            L += ['', m['summary']]
        L.append('')
        for f in m['functions']:
            L.append(f"- `{m['name']}.{f['name']}{f['signature']}`" + (f" - {f['doc']}" if f['doc'] else ''))
        for c in m['classes']:
            L.append(f"- class `{m['name']}.{c['name']}{c['signature']}`" + (f" - {c['doc']}" if c['doc'] else ''))
            for me in c['methods']:
                L.append(f"  - `.{me['name']}{me['signature']}`" + (f" - {me['doc']}" if me['doc'] else ''))
        L.append('')
    if data.get('effects'):
        L += ['## fx effects (docs/reference/effects_2d/fx.md)', '', '| id | stage | parameters (name = default, range) | doc |', '|---|---|---|---|']
        for e in data['effects']:
            ps = ', '.join(f"{p['name']}={_g(p['default'])}" + (f" [{p['range'][0]},{p['range'][1]}]" if any(
                x is not None for x in p['range']) else '') for p in e['params'])
            L.append(f"| {e['id']} | {e['stage']} | {ps} | {e['doc']} |".replace('\n', ' '))
        L.append('')
    if data['errors']:
        L += ['## Modules that could not be imported', ''] + [f'- {k}: {v}' for k, v in data['errors'].items()] + ['']
    return '\n'.join(L)


def write_api_md(path=None, modules=None):
    """Write `catalog_text` to `docs/API.md` (or `path`) and return the path."""
    p = Path(path) if path else ROOT / 'docs' / 'API.md'
    p.write_text(catalog_text(modules), encoding='utf-8')
    return p
