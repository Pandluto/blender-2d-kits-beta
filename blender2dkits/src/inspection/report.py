# SPDX-License-Identifier: GPL-3.0-or-later
"""JSON records and audit reports shared by the core and optional pixel checks."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

__all__ = ['Rec', 'Result', 'Report']


# ---------------------------------------------------------------------------------------------- plain-data records
def _plain(x):
    """numpy / tuple -> JSON-serialisable python data (floats rounded to 4 decimals)."""
    if isinstance(x, dict):
        return {str(k): _plain(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_plain(v) for v in x]
    if isinstance(x, np.ndarray):
        return _plain(x.tolist())
    if isinstance(x, (np.bool_, bool)):
        return bool(x)
    if isinstance(x, (np.integer, int)):
        return int(x)
    if isinstance(x, (np.floating, float)):
        x = float(x)
        return x if (x != x or abs(x) == float('inf')) else round(x, 4)
    return x


def _fmt(v):
    if v is None:
        return '-'
    if isinstance(v, (list, tuple, np.ndarray)):
        return '(' + ', '.join(_fmt(i) for i in v) + ')'
    if isinstance(v, (bool, np.bool_)):
        return str(bool(v))
    if isinstance(v, (int, np.integer)):
        return str(int(v))
    if isinstance(v, (float, np.floating)):
        return f'{float(v):.3f}'.rstrip('0').rstrip('.') if float(v) == float(v) else 'nan'
    return str(v)


class Rec(dict):
    """A dict with attribute access and a one-line human summary (`str(rec)`); always JSON-serialisable."""

    def __getattr__(self, k):
        try:
            return self[k]
        except KeyError:
            raise AttributeError(k) from None

    def __str__(self):
        return self.get('summary') or dict.__repr__(self)

    __repr__ = __str__


class Result(Rec):
    """One assertion: `ok`, `got`, `want`, `detail`, `kind`, `name`, `skipped`; `str()` is `PASS|FAIL|SKIP name: ...`."""


def _result(kind, name, ok, got=None, want=None, detail='', skipped=False, **extra):
    tag = 'SKIP' if skipped else 'PASS' if ok else 'FAIL'
    line = f'{tag} {name}'
    if skipped:
        line += f': {detail}'
    else:
        line += f': got {_fmt(got)}, want {_fmt(want)}' + (f' ({detail})' if detail else '')
    d = dict(kind=kind, name=name, ok=bool(ok), got=got, want=want, detail=detail, skipped=skipped, **extra)
    d['summary'] = line
    return Result(_plain(d))


def _rec(summary, **fields):
    d = _plain(fields)
    d['summary'] = summary
    return Rec(d)


class Report:
    """Collects checks, prints one line each, writes JSON, exits non-zero on failure.

        r = Report('my scene', json='out/report.json')
        r.expect('layer count', len(rows) == 3, got=len(rows), want=3)
        r.audit_scene(scene)
        r.exit()

    Importing the optional pixel checks (blender2dkits.check) also registers methods such as r.pixel().
    """

    def __init__(self, name='check', json=None, echo=True):
        self.name, self.json_path, self.echo = name, json, echo
        self.results: list = []
        self.info: list = []

    def add(self, res):
        """Record a Result (counted), a list of them, or a plain Rec (printed as INFO, not counted). Returns it."""
        if isinstance(res, list):
            for r in res:
                self.add(r)
            return res
        if isinstance(res, Result):
            self.results.append(res)
            line = str(res)
        else:
            self.info.append(res)
            line = 'INFO ' + str(res)
        if self.echo:
            print(line, flush=True)
        return res

    def expect(self, name, ok, got=None, want=None, detail=''):
        return self.add(_result('expect', name, ok, got, want, detail))

    def note(self, text):
        return self.add(_rec(str(text), kind='note'))

    @property
    def failed(self):
        return [r for r in self.results if not r['ok']]

    @property
    def skipped(self):
        return [r for r in self.results if r['skipped']]

    @property
    def ok(self):
        return not self.failed

    def summary(self):
        n_skip = len(self.skipped)
        n_fail = len(self.failed)
        return f'{self.name}: {len(self.results) - n_fail - n_skip} PASS, {n_fail} FAIL, {n_skip} SKIP'

    def to_dict(self):
        return _plain(dict(name=self.name, ok=self.ok, passed=len(self.results) - len(self.failed) - len(self.skipped),
                           failed=len(self.failed), skipped=len(self.skipped), results=list(self.results),
                           info=[dict(r) for r in self.info]))

    def write_json(self, path=None):
        p = path or self.json_path
        if not p:
            raise ValueError('no JSON path: pass json= to Report or a path here')
        Path(p).parent.mkdir(parents=True, exist_ok=True)
        Path(p).write_text(json.dumps(self.to_dict(), indent=1), encoding='utf-8')
        return str(p)

    def assert_ok(self):
        if self.failed:
            raise AssertionError('\n'.join(str(r) for r in self.failed))

    def exit(self):
        """Print the summary, write the JSON (if a path was given) and `sys.exit(1 if any check failed else 0)`."""
        if self.json_path:
            self.write_json()
        print(self.summary() + (f'  -> {self.json_path}' if self.json_path else ''), flush=True)
        sys.exit(0 if self.ok else 1)

    def audit_scene(self, scene=None, **kwargs):
        """Run `keyframe_check.audit_scene` on a Blender scene and record its Result."""
        from . import keyframe_check
        return self.add(keyframe_check.audit_scene(scene, **kwargs))

    def audit_blend(self, blend_path, **kwargs):
        """Run `keyframe_check.audit_blend` on a `.blend` file and record its Result."""
        from . import keyframe_check
        return self.add(keyframe_check.audit_blend(blend_path, **kwargs))
