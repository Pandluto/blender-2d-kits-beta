#!/usr/bin/env node
'use strict';
// No shell, auto-update or dependency installation. Resolve the physical
// checkout even when called through an npm bin link in a different project.
const {spawnSync} = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');
const args = process.argv.slice(2);
const mcp = args.length === 1 && args[0] === '--mcp';
const cli = path.resolve(__dirname, '..', mcp ? 'agent/mcp/server.py' : 'tools/b2d.py');
const env = {...process.env, PYTHONDONTWRITEBYTECODE: '1', PYTHONIOENCODING: 'utf-8'};

function *interpreters() {
  if (env.B2D_PYTHON) {
    yield [env.B2D_PYTHON];
    return;
  }
  const blender = env.BLENDER || env.BLENDER_EXE;
  if (blender && path.isAbsolute(blender) && fs.existsSync(blender)) {
    const parent = path.dirname(blender);
    const root = process.platform === 'darwin' ? path.resolve(parent, '../Resources') : parent;
    for (const version of fs.readdirSync(root).sort().reverse()) {
      if (!/^\d+\.\d+$/.test(version)) continue;
      const bin = path.join(root, version, 'python', 'bin');
      if (!fs.existsSync(bin)) continue;
      for (const name of fs.readdirSync(bin)) {
        if (/^python(?:3(?:\.\d+)?)?(?:\.exe)?$/.test(name)) yield [path.join(bin, name)];
      }
    }
  }
  if (process.platform === 'win32') yield ['py', '-3.13'];
  yield ['python3'];
  yield ['python'];
}

for (const [executable, ...pre] of interpreters()) {
  const probe = spawnSync(executable, [...pre, '-I', '-B', '-c',
    'import sys; sys.exit(sys.version_info < (3, 13))'],
    {env, stdio: 'ignore', windowsHide: true, timeout: 10000});
  if (probe.status !== 0) continue;
  const result = spawnSync(executable, [...pre, '-B', '-X', 'utf8', cli, ...(mcp ? [] : args)],
    {env, stdio: 'inherit', windowsHide: true});
  if (result.error) console.error(result.error.message);
  process.exit(result.status ?? 1);
}
console.error('Set B2D_PYTHON to a Python 3.13+ executable or BLENDER to the Blender executable.');
process.exit(1);
