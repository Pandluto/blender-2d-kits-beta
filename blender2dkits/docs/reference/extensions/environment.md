> Developer test commands require the separate development checkout.
> 涉及 `tests/` 或 `tools/run_all.py` 的命令仅适用于开发仓。

# User storage and package access

`blender2dkits.env` only uses the standard library and the shared contracts.
`resolve_home(home)` prefers an explicit path, then `BLENDER2DKITS_HOME`, then
`~/.blender2dkits`. Set this variable to a disposable directory for tests.

```python
from blender2dkits import env

paths = env.resolve_home()
config = env.load_config(paths)
for root in env.plugin_search_roots(paths):
    print(root["channel"], root["path"])
```

- `ensure_home` initializes `plugins/`, `cache/`, `benchmarks/` and `logs/`.
  The existing `node_modules/sharp` installation stays in the same profile.
  `selftest_paths` and `baselines_path` return targets under `benchmarks/`.
  The [render self-test](../rendering/render.md#first-use) writes `RENDER_SELFTEST.md` and
  `render_selftest.json` there. The farm updates `baselines.json` only with
  `--update-baseline`. Keep this directory separate from the installation.
  `b2d doctor` checks for a local report with the current scene version.
  The launcher compares its hardware fingerprint at render time.
  `append_log` accepts redacted diagnostics and writes one JSON line per call.
- Missing `config.json` returns defaults. Corrupt or incompatible files produce
  `EnvironmentConfigError`. Repair or restore the original before retrying.
  `save_config` atomically replaces one file. Hold a write lock for the entire
  read-modify-write sequence.
- Search order is managed packages, developer directories, paths in
  `BLENDER2DKITS_PLUGIN_PATH`, then local roots. Searching never authorizes code.
  `register_dev_root` uses its own write lock and allocates a persistent local
  identity. `package_origins` omits unknown roots. The installer records managed
  identities, while `bundled_digests(install_root)` reads the trusted release's
  `bundled-digests.json`, a mapping of canonical trust keys to SHA-256 digests.
- Hold `package_access(paths)` through the lifetime of active packages.
  `package_access(paths, write=True)` requires exclusive access. Contention raises
  `PackageInUse` immediately. A pending `.transaction.json` blocks readers until
  the installer recovers under the write lock. The OS releases the lock when
  the process exits. Do not remove the lock file.

Run `python -m unittest discover -s tests/environment` from the checkout.
