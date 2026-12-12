# SPDX-License-Identifier: GPL-3.0-or-later
"""blender2dkits.translate - look up how to rebuild an After Effects / Fusion / DaVinci Resolve effect in Blender.

The transcription workflow (docs/translate.md): when a job asks for an effect from another tool, look it up here first.
The answer says whether a Blender-native mechanism does it ('native'), a toolkit call already does it ('kit'), or it
needs custom code ('custom'), with the recipe, the parameter formulas and how far the result can be trusted.

    from blender2dkits import translate
    print(translate.explain('Gaussian Blur'))          # a card: route, call, parameter mapping, fidelity, how to check
    e = translate.best('高斯模糊')                        # the entry dict (aliases include the Chinese UI names)
    translate.find('directional blr')                  # ranked fuzzy matches [(score, entry), ...]
    translate.entries(route='custom', priority=1)      # filters

    python -m blender2dkits.translate "Turbulent Displace"   # same card from a shell (no Blender needed)

Pure Python (no ``bpy``). The data is ``translate_data.ENTRIES``; this module only searches and formats it.
"""
from __future__ import annotations

import difflib
import re
import sys

from . import translate_data as _data

__all__ = ['WORKFLOW', 'find', 'best', 'explain', 'entries', 'summary', 'normalize']

WORKFLOW = """\
1. Measure the reference first (frames, colours, sizes, timing, edge profiles): never build from a word.
2. Look the effect up: translate.explain(name). Take the route it gives:
   - kit: call the toolkit function with the parameter formulas;
   - native: wire the Blender nodes / F-curve modifiers / constraints it names (inside fx.register(id, 'comp', ...) for
     compositor work), so a person can still tweak it in Blender;
   - custom: only when neither gets close: fx.register(id, 'bake', ...), glsl.glsl_layer, a Geometry Nodes graph, or a
     plugin (docs/reference/extensions/plugins.md) for anything you will reuse.
3. Parameters marked "k is NOT known": measure k once from the reference (blur.step_sigma on an edge profile) instead of
   guessing.
4. Check: check.similarity(reference, render, align=2, min_score=95) on the key frames, AND look at
   check.compare_sheet(...) (reference left, render right). The score is a screen, the eye check is the verdict.
5. fidelity in the table is an estimate unless fidelity_basis says 'measured'; your own check result is what counts."""

_ROUTE_TEXT = {'native': 'native Blender mechanism (wire it yourself; tweakable in Blender)',
               'kit': 'toolkit call (built on native nodes)',
               'custom': 'custom code (no native or toolkit route gets close)'}
_SRC_TEXT = {'ae': 'After Effects', 'fusion': 'Fusion', 'resolve': 'DaVinci Resolve'}


def normalize(text):
    """Lower case, '&' -> 'and', every run of non-alphanumeric characters removed (CJK characters are kept)."""
    t = str(text).strip().lower().replace('&', 'and')
    return re.sub(r'[\W_]+', '', t)


def _names(e):
    return [e['name'], *e['aliases']]


def _score(q, qn, e):
    """0..100: exact name 100, exact alias 98, normalized match 95, prefix / containment 80-90, else difflib ratio * 75."""
    best = 0.0
    for i, n in enumerate(_names(e)):
        nl, nn = n.lower(), normalize(n)
        if q == nl:
            best = max(best, 100.0 if i == 0 else 98.0)
        elif qn and qn == nn:
            best = max(best, 95.0)
        elif qn and len(qn) >= 3 and nn.startswith(qn):
            best = max(best, 90.0 - min(10.0, len(nn) - len(qn)) * 0.5)
        elif qn and len(qn) >= 3 and qn in nn:
            best = max(best, 82.0)
        elif qn and len(nn) >= 4 and nn in qn:
            best = max(best, 80.0)
        else:
            best = max(best, 75.0 * difflib.SequenceMatcher(None, qn, nn).ratio())
    return best


def entries(source=None, route=None, priority=None, category=None, pending=None):
    """Entries filtered by any of: source ('ae' | 'fusion' | 'resolve'), route ('native' | 'kit' | 'custom'),
    priority (1 | 2 | 3, or a max with priority=(None, 2)), category (case-insensitive substring), pending (bool)."""
    out = []
    for e in _data.ENTRIES:
        if source is not None and e['source'] != source:
            continue
        if route is not None and e['route'] != route:
            continue
        if priority is not None:
            if isinstance(priority, tuple):
                if e['priority'] > priority[1]:
                    continue
            elif e['priority'] != priority:
                continue
        if category is not None and category.lower() not in e['category'].lower():
            continue
        if pending is not None and bool(e['pending']) != pending:
            continue
        out.append(e)
    return out


_SRC_WORDS = [('after effects', 'ae'), ('davinci resolve', 'resolve'), ('davinci', 'resolve'), ('resolve', 'resolve'),
              ('fusion', 'fusion'), ('ae', 'ae')]


def _split_source(query, source):
    """'fusion glow' -> ('glow', 'fusion'): a leading / trailing tool name picks the source (when none was given)."""
    q = str(query).strip()
    if source is None:
        low = q.lower()
        for word, src in _SRC_WORDS:
            for rest in ((low[len(word):] if low.startswith(word + ' ') else None),
                         (low[:-len(word)] if low.endswith(' ' + word) else None)):
                if rest is not None and rest.strip():
                    n = len(word)
                    return (q[n:] if low.startswith(word + ' ') else q[:-n]).strip(), src
    return q, source


def find(query, source=None, limit=5, min_score=40.0):
    """Ranked matches ``[(score 0..100, entry), ...]`` for a name, alias (incl. Chinese UI names) or a misspelling.
    A leading or trailing tool name ('fusion glow', 'Glow AE') picks the source. Ties prefer priority 1 rows, then AE."""
    query, source = _split_source(query, source)
    q, qn = str(query).strip().lower(), normalize(query)
    pool = entries(source=source)
    scored = [(_score(q, qn, e), e) for e in pool]
    scored = [s for s in scored if s[0] >= min_score]
    order = {'ae': 0, 'fusion': 1, 'resolve': 2}
    scored.sort(key=lambda s: (-s[0], s[1]['priority'], order.get(s[1]['source'], 9), s[1]['name']))
    return scored[:limit]


def best(query, source=None):
    """The single best entry; LookupError (with the nearest names) when nothing scores 70 or more."""
    query, source = _split_source(query, source)
    hits = find(query, source=source, limit=5)
    if hits and hits[0][0] >= 70:
        return hits[0][1]
    near = ', '.join(f"{e['name']} ({e['source']})" for _, e in hits) or 'nothing close'
    raise LookupError(f'no translation entry for {query!r}; nearest: {near}. translate.entries(...) lists them all')


def _fmt_entry(e):
    lines = [f"## {e['name']}  [{_SRC_TEXT.get(e['source'], e['source'])} / {e['category']}]"]
    if e['aliases']:
        lines.append('aliases: ' + ', '.join(e['aliases']))
    lines.append(f"route: {e['route']} = {_ROUTE_TEXT.get(e['route'], e['route'])}" + ('   (PENDING API)' if e['pending'] else ''))
    if e.get('kit'):
        lines.append(f"call: {e['kit']}")
    lines.append(f"blender: {e['blender']}")
    if e['recipe']:
        lines.append('recipe:')
        lines.extend(f'  {i}. {step}' for i, step in enumerate(e['recipe'], 1))
    if e['bl_idnames']:
        lines.append('native types: ' + ', '.join(e['bl_idnames']))
    if e['params']:
        lines.append('parameters:')
        for k, v in e['params'].items():
            lines.append(f'  - {k}: {v}')
    basis = e.get('fidelity_basis', 'estimate')
    lines.append(f"fidelity: {e['fidelity']} ({basis}" + (': nobody rendered both and compared; check it yourself' if basis == 'estimate' else '') + ')')
    if e.get('notes'):
        lines.append(f"notes: {e['notes']}")
    if e.get('custom_hint'):
        lines.append(f"how to build: {e['custom_hint']}")
    lines.append(f"priority: {e['priority']}")
    return '\n'.join(lines)


def explain(query, source=None, workflow=True, others=True):
    """A plain-text card for the best match: route, toolkit call, native recipe, parameter formulas, fidelity and its basis,
    notes; then the same effect in the other tools (when the table has it) and the transcription workflow."""
    e = best(query, source=source)
    parts = [_fmt_entry(e)]
    if others:
        same = [x for x in _data.ENTRIES if x is not e and x['source'] != e['source']
                and (normalize(x['name']) == normalize(e['name']) or e['name'] in x['aliases'] or x['name'] in e['aliases'])]
        if same:
            parts.append('also in: ' + ', '.join(f"{x['name']} ({x['source']}, {x['route']})" for x in same))
        near = [x for s, x in find(query, source=source, limit=4) if x is not e and s >= 70
                and not any(x is y for y in same)]
        if near:
            parts.append('other matches: ' + ', '.join(f"{x['name']} ({x['source']})" for x in near))
    if workflow:
        parts.append('workflow:\n' + WORKFLOW)
    return '\n\n'.join(parts)


def summary():
    """Counts by source / route / priority (``translate_data.counts()``) as one line of text."""
    c = _data.counts()
    return (f"{sum(c['by_source'].values())} entries; " + ', '.join(f'{k} {v}' for k, v in c['by_source'].items()) + '; routes '
            + ', '.join(f'{k} {v}' for k, v in c['by_route'].items()) + '; priority '
            + ', '.join(f'P{k} {v}' for k, v in sorted(c['by_priority'].items())))


def _main(argv):
    if not argv or argv[0] in ('-h', '--help'):
        print('usage: python -m blender2dkits.translate <effect name> [--source ae|fusion|resolve] [--list]')
        print(summary())
        return 0
    src = None
    if '--source' in argv:
        i = argv.index('--source')
        src = argv[i + 1]
        argv = argv[:i] + argv[i + 2:]
    if argv[0] == '--list':
        for e in entries(source=src):
            print(f"{e['source']:8s} P{e['priority']} {e['route']:7s} {e['name']}")
        return 0
    try:
        print(explain(' '.join(argv), source=src))
    except LookupError as err:
        print(err)
        return 1
    return 0


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    raise SystemExit(_main(sys.argv[1:]))
