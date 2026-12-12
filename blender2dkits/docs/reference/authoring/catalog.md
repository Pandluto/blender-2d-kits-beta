> Developer test commands require the separate development checkout.
> 涉及 `tests/` 或 `tools/run_all.py` 的命令仅适用于开发仓。

# blender2dkits.catalog

A machine-readable catalogue of the whole public API, built by introspection (nothing is written by hand, so it follows the code).
For an agent: read `docs/API.md` (or call `catalog()`) to see every function with its signature, then the module's doc file for details.

```python
from blender2dkits import catalog
data = catalog.catalog()                 # dict, JSON-serialisable
catalog.catalog(["core", "mask"])        # some modules only
print(catalog.catalog_text())            # markdown: what docs/API.md holds
catalog.catalog_json()                   # JSON text
catalog.write_api_md()                   # regenerate docs/API.md (or write_api_md(path))
```

The modules need Blender's `bpy`, so regenerate through the launcher: a one-line script `from blender2dkits import catalog; catalog.write_api_md()`
run with `python tools/run.py that_script.py`.

## Shape

```
{"package": "blender2dkits", "version": "0.1.0",
 "modules": [{"name": "core", "doc_file": "docs/reference/composition/core.md" | null, "summary": "<first line of the module doc>", "private_excluded": 123,
              "functions": [{"name", "qualname": "core.color_layer", "kind": "function", "signature": "(name, rect, color, z=1, ...)", "doc": "<first doc line>"}],
              "classes":   [{"name", "qualname", "kind": "class", "signature", "doc", "methods": [{"name", "signature", "doc"}]}]}],
 "effects": fx.catalog(),                # id, stage, doc, params (name, default, unit, range, doc, keyable, type)
 "errors": {}}                           # module -> message for a module that failed to import
```

- Modules (`catalog.MODULES`): core, text, blur, mask, anim, sequence, fx, readback, grain, shape, check, video, audio, glsl, gltf, bake, easing,
  halftone, stretch. A module whose file does not exist is skipped; a module that fails to import is listed under `errors`.
- Public = no leading underscore and defined in that module (or named in its `__all__`). Private names are not listed; `private_excluded` counts them.
- `signature` is `str(inspect.signature(f))`, defaults included. `doc` is the first non-empty docstring line, so it is only as good as the docstring.
- `doc_file` is relative to the package folder (`docs/<module>.md`) or `null` when the module has none.
- `effects` is present when `fx` is among the modules. Functions come in definition order; classes list their public methods.

Tests: `python tools/run.py tests/catalog/run.py` (every public function listed, signatures equal `inspect.signature`, no private names, doc files
exist, `catalog_text` lists everything).
