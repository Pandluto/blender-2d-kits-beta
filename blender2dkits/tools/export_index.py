# SPDX-License-Identifier: GPL-3.0-or-later
"""Refresh signature metadata without importing Blender. Run --api inside Blender for docs/API.md."""
import argparse
import ast
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]


def refresh(*, check=False):
    """Keep editorial search terms, derive every indexed signature from the corresponding source."""
    dest = ROOT / 'core_index.json'
    items = json.loads(dest.read_text(encoding='utf-8'))
    names, refs, functions = set(), set(), {}
    for item in items:
        module, name = item['name'].split('.')
        if (not module.isidentifier() or not name.isidentifier() or name.startswith('_')
                or item['name'] in names or item['ref'] in refs):
            raise ValueError(f"Invalid or duplicate index entry: {item['name']}")
        names.add(item['name'])
        refs.add(item['ref'])
        if module not in functions:
            paths = list((ROOT / 'src').glob(f'*/{module}.py'))
            if len(paths) != 1:
                raise ValueError(f'Expected exactly one source for {module}: {paths}')
            tree = ast.parse(paths[0].read_text(encoding='utf-8-sig'))
            functions[module] = {node.name: node for node in tree.body if isinstance(node, ast.FunctionDef)}
        node = functions[module][name]
        item['signature'] = f"{item['name']}({ast.unparse(node.args)})"
        doc = (ROOT / item['docs']).resolve()
        if not doc.is_relative_to(ROOT / 'docs') or not doc.is_file():
            raise ValueError(f"Missing documentation: {item['docs']}")
    content = json.dumps(items, indent=2, ensure_ascii=False) + '\n'
    if check:
        if dest.read_text(encoding='utf-8') != content:
            raise SystemExit('Stale core signatures. Run python tools/export_index.py')
    else:
        dest.write_text(content, encoding='utf-8', newline='\n')
    print(f'{len(items)} indexed creation interfaces')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--api', action='store_true')
    args = parser.parse_args(sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else None)
    refresh(check=args.check)
    if args.api:
        sys.path.insert(0, str(ROOT.parent))
        from blender2dkits import catalog
        if catalog.ROOT != ROOT or catalog.catalog()['errors']:
            raise RuntimeError('Run this tool through tools/run.py in the correct checkout')
        if args.check:
            if (ROOT / 'docs/API.md').read_text(encoding='utf-8') != catalog.catalog_text():
                raise SystemExit('Stale docs/API.md')
        else:
            catalog.write_api_md()
