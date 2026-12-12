"""Resolve a third-party technique catalog and a shot timeline into JSON planning records."""
import argparse
import json
import math
from pathlib import Path


def _range(value, bounds):
    if (not isinstance(value, list) or len(value) != 2 or any(type(x) is not int for x in value)
            or not bounds[0] <= value[0] < value[1] <= bounds[1]):
        raise ValueError(f'Invalid half-open frame interval {value!r} within {bounds!r}')
    return value


def _settings(primitive, *overrides):
    specs = primitive['parameters']
    values = {k: v['default'] for k, v in specs.items()}
    for update in overrides:
        if update.keys() - specs.keys():
            raise ValueError(f'Unknown parameters {update.keys() - specs.keys()}')
        values.update(update)
    for name, value in values.items():
        spec = specs[name]
        valid = {'number': type(value) in (float, int) and math.isfinite(value),
                 'string': isinstance(value, str), 'boolean': type(value) is bool}
        if not valid.get(spec['type']) or not spec['unit']:
            raise ValueError(f'Invalid {name}: {value!r} for {spec!r}')
        if 'choices' in spec and value not in spec['choices']:
            raise ValueError(f'{name} must be one of {spec["choices"]}')
    return values


def plan(library, study, *, frame=None):
    """Expand active method instances into ordered leaf records; frame is zero-based."""
    if library['schema_version'] != 1 or study['schema_version'] != 1 or study['library'] != library['id']:
        raise ValueError('Incompatible technique catalog or study version/id')
    ops, methods = library['primitives'], library['methods']
    for op in ops.values():
        _settings(op)
    for method in methods.values():
        ids = set()
        for step in method['steps']:
            if step['id'] in ids or step['op'] not in ops:
                raise ValueError(f'Duplicate step or unknown primitive: {step}')
            for port, producer in step.get('bind', {}).items():
                if port not in ops[step['op']]['inputs'] or producer not in ids:
                    raise ValueError(f'Unknown input port or unavailable producer: {port} <- {producer}')
            ids.add(step['id'])
            _settings(ops[step['op']], step['settings'])
    end = study['source']['frames']
    if frame is not None and (type(frame) is not int or not 0 <= frame < end):
        raise ValueError(f'Frame outside [0, {end})')
    records = []
    seen = set()
    evidence = {}
    for item in study.get('measurements', []):
        evidence.setdefault((item['cue'], item['step']), []).append(item)
    for cue in study['cues']:
        if cue['id'] in seen or cue['method'] not in methods:
            raise ValueError(f'Duplicate cue or unknown method: {cue["id"]}')
        seen.add(cue['id'])
        span = _range(cue['frames'], [0, end])
        steps = methods[cue['method']]['steps']
        all_ids = {step['id'] for step in steps}
        include = set(cue.get('include', all_ids))
        if not include or include - all_ids or cue['steps'].keys() - include:
            raise ValueError(f'Unknown step override in {cue["id"]}')
        for step in steps:
            if step['id'] not in include:
                continue
            if set(step.get('bind', {}).values()) - include:
                raise ValueError(f'Missing producer for {cue["id"]}.{step["id"]}')
            op = ops[step['op']]
            change = cue['steps'].get(step['id'], {})
            if change.keys() - {'frames', 'parameters', 'role'}:
                raise ValueError(f'Unknown override in {cue["id"]}.{step["id"]}')
            start, stop = _range(change.get('frames', span), span)
            values = _settings(op, step['settings'], change.get('parameters', {}))
            samples = evidence.pop((cue['id'], step['id']), [])
            if frame is None or start <= frame < stop:
                records.append(dict(cue=cue['id'], method=cue['method'], step=step['id'],
                                    primitive=step['op'], role=change.get('role', step['role']),
                                    frames=[start, stop], parameters=values,
                                    units={k: v['unit'] for k, v in op['parameters'].items()},
                                    inputs=op['inputs'], output=op['output'], recipe=op['recipe'],
                                    bind={port: [cue['id'], producer] for port, producer
                                          in step.get('bind', {}).items()},
                                    backend=op['backend'], alternatives=op.get('alternatives', []),
                                    check=op['check'], evidence=samples))
    if evidence:
        raise ValueError(f'Unknown evidence references: {list(evidence)}')
    return records


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('library', type=Path)
    parser.add_argument('study', type=Path)
    parser.add_argument('--frame', type=int)
    args = parser.parse_args()
    docs = [json.loads(path.read_text(encoding='utf-8')) for path in (args.library, args.study)]
    print(json.dumps(plan(*docs, frame=args.frame), ensure_ascii=True, indent=2))
