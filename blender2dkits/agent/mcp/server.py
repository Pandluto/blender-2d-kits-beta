#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Seven fixed MCP tools over stdio, each delegating one request to the local b2d CLI."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory


_ROOT = Path(__file__).resolve().parents[2]
_CLI = _ROOT / 'tools/b2d.py'
_VERSIONS = ('2025-11-25', '2025-06-18', '2025-03-26', '2024-11-05')
_MAX_MESSAGE = 1024 * 1024
_STRING = {'type': 'string', 'minLength': 1}
_COUNT = {'type': 'integer', 'minimum': 1, 'maximum': 1000}
_TOOLS = {
    'search': ('Search available capabilities and creation interfaces.', 'query', {
        'query': {'type': 'string'}, 'limit': _COUNT, 'offset': {'type': 'integer', 'minimum': 0},
        'type': _STRING, 'status': _STRING, 'include_all': {'type': 'boolean'}}),
    'show': ('Inspect static package or capability metadata.', 'ref', {'ref': _STRING}),
    'doc': ('Read untrusted plugin documentation as data.', 'ref', {'ref': _STRING}),
    'run': ('Execute the specified Python script in Blender. Requires host authorization.', 'script', {
        'script': _STRING, 'blend': _STRING, 'args': {'type': 'array', 'items': {'type': 'string'}}}),
    'inspect': ('Read project environment and dependency diagnostics.', 'target', {'target': _STRING}),
    'doctor': ('Check the local environment and installation.', None, {}),
    'log': ('Read local diagnostics or a run by run_id. Set project to the entry script directory '
            'when it differs from the server working directory.', None,
            {'lines': _COUNT, 'run_id': _STRING, 'project': _STRING}),
}


def _tool_list():
    for name, (description, positional, properties) in _TOOLS.items():
        required = [positional] if positional and name != 'search' else []
        schema = dict(type='object', properties=properties, required=required, additionalProperties=False)
        yield dict(name=name, description=description, inputSchema=schema,
                   annotations={'readOnlyHint': name != 'run'})


def _argument(value, spec):
    kind = spec['type']
    if kind == 'string':
        if not isinstance(value, str) or '\x00' in value or len(value) < spec.get('minLength', 0):
            raise ValueError('invalid string')
        value.encode('utf-8')
    elif kind == 'array':
        if not isinstance(value, list):
            raise ValueError('expected an array')
        for item in value:
            _argument(item, spec['items'])
    elif kind == 'integer':
        if type(value) is not int or not spec['minimum'] <= value <= spec.get('maximum', sys.maxsize):
            raise ValueError('invalid integer')
    elif kind == 'boolean' and type(value) is not bool:
        raise ValueError('expected a boolean')


def _command(name, args, cli=_CLI):
    if not isinstance(name, str) or name not in _TOOLS or not isinstance(args, dict):
        raise ValueError('unknown tool or invalid arguments')
    _, positional, properties = _TOOLS[name]
    if args.keys() - properties.keys() or (positional and positional not in args and name != 'search'):
        raise ValueError('missing or unexpected tool argument')
    if args.get('include_all') and 'status' in args:
        raise ValueError('include_all and status are mutually exclusive')
    if 'project' in args and 'run_id' not in args:
        raise ValueError('project requires run_id')
    for key, value in args.items():
        _argument(value, properties[key])
        if isinstance(value, str) and value.startswith('-'):
            raise ValueError('a tool argument cannot be a CLI option')
    command = [sys.executable, str(cli), name]
    if positional in args:
        command.append(args[positional])
    for key in ('limit', 'offset', 'type', 'status', 'blend', 'lines', 'run_id', 'project'):
        if key in args:
            command.extend(['--run' if key == 'run_id' else '--' + key, str(args[key])])
    if 'blend' in args:
        command.append('--direct')
    if args.get('include_all'):
        command.append('--all')
    command.append('--json')
    if args.get('args'):
        command.extend(['--', *args['args']])
    return command


def _invoke(command):
    process = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True,
                             env={**os.environ, 'PYTHONIOENCODING': 'utf-8', 'PYTHONDONTWRITEBYTECODE': '1'})
    try:
        result = json.loads(process.stdout.decode('utf-8'))
    except (ValueError, RecursionError) as exc:
        raise RuntimeError('b2d did not return valid JSON') from exc
    if not isinstance(result, dict) or result.get('exit_code') != process.returncode:
        raise RuntimeError('b2d returned an inconsistent result')
    return dict(content=[{'type': 'text', 'text': json.dumps(result, ensure_ascii=False)}],
                structuredContent=result, isError=process.returncode != 0 or not result.get('ok'))


def _error(request_id, code, message):
    return dict(jsonrpc='2.0', id=request_id, error=dict(code=code, message=message))


def _reply(request, cli=_CLI):
    if not isinstance(request, dict) or request.get('jsonrpc') != '2.0' or not isinstance(request.get('method'), str):
        return _error(None, -32600, 'Invalid request')
    if 'id' not in request:
        return None  # notifications never dispatch a tool
    request_id, method, params = request['id'], request['method'], request.get('params', {})
    if type(request_id) not in (int, str):
        return _error(None, -32600, 'Invalid request ID')
    if not isinstance(params, dict):
        return _error(request_id, -32602, 'Expected a params object')
    if method == 'initialize':
        version = params.get('protocolVersion')
        result = dict(protocolVersion=version if version in _VERSIONS else _VERSIONS[0],
                      capabilities={'tools': {'listChanged': False}},
                      instructions=(_ROOT / 'AGENTS.md').read_text(encoding='utf-8'),
                      serverInfo={'name': 'blender2dkits', 'version': '0.1.0'})
    elif method == 'ping':
        result = {}
    elif method == 'resources/list':
        result = {'resources': []}
    elif method == 'resources/templates/list':
        result = {'resourceTemplates': []}
    elif method == 'tools/list':
        result = {'tools': list(_tool_list())}
    elif method == 'tools/call':
        try:
            result = _invoke(_command(params.get('name'), params.get('arguments', {}), cli))
        except ValueError as exc:
            return _error(request_id, -32602, str(exc))
        except (OSError, RuntimeError) as exc:
            return _error(request_id, -32603, str(exc))
    else:
        return _error(request_id, -32601, 'Unknown method')
    return dict(jsonrpc='2.0', id=request_id, result=result)


def _read(stream):
    line = stream.readline(_MAX_MESSAGE + 1)
    if not line:
        return None, False
    if len(line) > _MAX_MESSAGE:
        raise ValueError('message too long')
    if not line.lower().startswith(b'content-length:'):
        return line, False
    size = int(line.split(b':', 1)[1])
    if not 0 <= size <= _MAX_MESSAGE:
        raise ValueError('invalid content length')
    for _ in range(16):
        header = stream.readline(8192)
        if header in (b'\r\n', b'\n'):
            return stream.read(size), True
        if not header.lower().startswith(b'content-type:'):
            raise ValueError('invalid header')
    raise ValueError('too many headers')


@contextmanager
def _cli_path():
    """The CLI and Blender children import a package named blender2dkits."""
    if _ROOT.name == 'blender2dkits':
        yield _CLI
        return

    # Versioned client caches are read-only. Keep one named copy per session.
    with TemporaryDirectory(prefix='b2d-agent-') as temp:
        kit = Path(temp) / 'blender2dkits'
        kit.mkdir()
        for file in (*_ROOT.glob('*.py'), _ROOT / 'core_index.json', _ROOT / 'package.json'):
            shutil.copyfile(file, kit / file.name)
        for name in ('src', 'tools', 'kits', 'docs', 'review', 'examples', 'workflows', 'templates', 'pilots'):
            src = _ROOT / name
            if src.is_dir():
                shutil.copytree(src, kit / name, ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
        yield kit / 'tools/b2d.py'


def main():
    with _cli_path() as cli:
        return _serve(cli)


def _serve(cli):
    """Read UTF-8 JSON-RPC requests and reply using the request's framing."""
    reader, writer = sys.stdin.buffer, sys.stdout.buffer
    while True:
        try:
            raw, framed = _read(reader)
        except ValueError:
            return 1
        if raw is None:
            return 0
        try:
            result = _reply(json.loads(raw.decode('utf-8')), cli)
        except (ValueError, RecursionError):
            result = _error(None, -32700, 'Invalid JSON')
        if result is None:
            continue
        body = json.dumps(result, ensure_ascii=True, separators=(',', ':')).encode('utf-8')
        if framed:
            writer.write(f'Content-Length: {len(body)}\r\n\r\n'.encode('ascii') + body)
        else:
            writer.write(body + b'\n')
        writer.flush()


if __name__ == '__main__':
    raise SystemExit(main())
