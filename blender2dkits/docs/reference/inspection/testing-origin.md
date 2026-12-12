> Developer test commands require the separate development checkout.
> 涉及 `tests/` 或 `tools/run_all.py` 的命令仅适用于开发仓。

# Test the intended checkout

Use a worktree with the path `<isolated parent>/blender2dkits`. Supply the expected
path independently, before starting the test. For example, from that checkout in
PowerShell:

```powershell
$env:B2D_EXPECTED_ROOT = (Get-Location).Path
$env:BL_LAB_ROOT = Split-Path -Parent $env:B2D_EXPECTED_ROOT
$env:BLENDER2DKITS_HOME = Join-Path $env:BL_LAB_ROOT 'test-home'
$env:BLENDER2DKITS_PLUGIN_PATH = ''
python -m unittest discover -s tests/import_origin
python tools/run.py tests/import_origin/run.py
```

Use an empty, disposable home. Set `BLENDER` to an executable if auto-detection
cannot find it. Tests use temporary folders for the decoy package and scene.
A checkout without Git metadata cannot supply the required commit evidence.

With `B2D_EXPECTED_ROOT` set, the launcher rejects a mismatched launcher, package
parent or script before starting Blender. Unset it for external project scripts.
The probe additionally checks the actual package and loaded submodules in
system Python, Blender, and the fresh Blender process that reopens a tagged
scene. No render is required. Each process prints a local `B2D_ORIGIN` record
with its PID, role, paths, commit and working tree changes. Compare that commit
with the assigned revision. Keep absolute paths in local test logs only.

Expected failures are marked `REJECT`. A wrong Python package or a reopen script
from another checkout must exit nonzero before any scene assertions. Both
commands must succeed and all three roles must appear before accepting the run.
