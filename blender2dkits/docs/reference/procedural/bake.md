> Developer test commands require the separate development checkout.
> 涉及 `tests/` 或 `tools/run_all.py` 的命令仅适用于开发仓。

# blender2dkits.bake

The **bake stage** of the effect stack and the **port interface** of the toolkit: an algorithm written as a numpy function of one frame, run per frame in Python,
cached on disk, and shown in place of the layer. This is how an open-source effect (an OFX / DCTL / Fuse / GLSL plugin, a paper's algorithm) becomes a
layer effect; `docs/reference/authoring/porting.md` is the guide for doing the port, this page is the reference for the machinery.

```python
import numpy as np
from blender2dkits import core, fx, bake

@fx.register("my_posterize", "bake",                # a new id: register raises if it is taken (fx.posterize is built in)
             [fx.Param("levels", 4, "", (2, 64), "levels per channel", keyable=False, type="int")],
             "Posterize the colour channels.")
def _my_posterize(frame_rgba, p, ctx):            # frame_rgba: float32 (H, W, 4), STRAIGHT sRGB code values 0..1, row 0 on top
    out = frame_rgba.copy()
    out[..., :3] = np.floor(out[..., :3] * (p["levels"] - 1) + 0.5) / (p["levels"] - 1)
    return out                                    # (H, W, 4) floats 0..1 (or uint8 0..255), same size

L = core.image_layer("hero", path, rect, effects=[fx.saturate(1.2), fx.my_posterize(5), fx.blur(2)])
core.render(scene, range(1, 31), "out")           # bakes what is needed, then renders
```

## API

| call | |
|---|---|
| `fx.register(id, 'bake', params=(), doc='', factory=None, *, frame_dependent=True, version=0)` | decorator; the builder is `build(frame_rgba, p, ctx) -> ndarray`; adds `fx.<id>(...)` like every effect, with the same parameter validation, keys, `catalog()` and `readback` rows |
| `bake.BakeContext` | `frame`, `width`, `height`, `layer`, `effect`, `index`, `frame_start`, `frame_end`, `fps` |
| `bake.ensure(scene=None, frames=None)` -> stats dict | bake every bake effect of the scene for `frames` (iterable of ints, default the scene's frame range); `core.render` / `core.save` call it |
| `bake.bake_layer(name, fn, params=None, frames=None, rect=None, z=1, opacity=1.0, blend='normal', effects=None, collection=None, blur=None, soft=None, version=0, frame_dependent=True, scene=None)` -> `Layer` | a layer made by a numpy function of the frame number, no input picture |
| `bake.run(effect, frame_rgba, params=None, frame=1, layer='')` -> float32 (H, W, 4) | validate a registered effect without a scene. Results are quantized to 8 bits, then divided by 255. For a native float32 algorithm preview see [compute](compute.md) |
| `bake.cache_dir()`, `bake.set_cache_dir(path)`, `bake.clear_cache()`, `bake.last_stats` | the cache |
| `core.write_png(path, array)`, `core.image_layer(..., array=arr)` | numpy -> PNG -> layer (`docs/reference/composition/core.md`) |

### The builder contract

`build(frame_rgba, p, ctx)`:

- `frame_rgba`: the layer's **whole frame**, `float32 (H, W, 4)` with H, W the scene's resolution. **Straight (un-premultiplied)** sRGB code values 0..1 (what `core.pixels(...) / 255` gives, and what a PNG holds); alpha is the layer's coverage. Row 0 is the top row. Outside the layer's rect the frame is transparent (all 0). A fresh array, free to modify. The colour of fully transparent pixels is 0 (the pass is premultiplied, the colour under alpha 0 does not exist).
- `p`: `{name: value}` of the effect's parameters **at that frame**: `float`, `int` for `type='int'`, a 4-tuple for `type='color'`. Keyed values are evaluated from the F-curves (see "Construction" for why) and, like every float, rounded to 7 significant digits (Blender stores key values as float32; an unrounded 0.7 reads 0.699999988 once keyed).
- `ctx`: a `BakeContext`; `ctx.frame` is the scene frame being baked (use it for a seed or a time-dependent effect, and leave `frame_dependent=True`).
- Return `(H, W, 4)` straight RGBA, `(H, W, 3)` (alpha 1) or `(H, W)` (grey, alpha 1); float 0..1 (clipped, `np.rint` to 8 bit) or `uint8` 0..255; the same H, W. A wrong size, NaN / inf or another dtype raises `ValueError` naming the effect, the layer and the frame.
- No global state: the function is **skipped on a cache hit**, so anything it would have changed outside its return value does not happen. It may use `np.random.default_rng(seed)` with a seed from `p` or `ctx.frame` (deterministic).
- `register(..., frame_dependent=False)` says the result never depends on `ctx.frame` (only on the picture and the parameters), so equal pictures at different frames share one baked frame. The default `True` is the safe one.
- `register(..., version=N)` is part of the cache key: bump it when you change something the cache cannot see (see Invalidation).

`fx.<id>(...)` takes parameters exactly as for the other stages; `fx.of(layer)[i].key('param', value, frame)` keys a keyable one; `Param(..., keyable=False)` for a static one.

### `bake.bake_layer`

`fn(None, p, ctx) -> array` of the **rect's** size `(h, w, 4|3)` / `(h, w)` (float 0..1 or uint8). The signature is the same `(frame_rgba, p, ctx)` as a bake effect with `frame_rgba` None, so one function can serve both (an effect that ignores its input, such as a noise generator). `ctx.width`, `ctx.height` are the rect size. `params` values are numbers (or anything JSON-like) or `callable(frame) -> value` evaluated per frame, so a callable is an animation curve. `frames` are the scene frames to bake; the layer is hidden on every other frame (an image sequence with gaps). `rect` is `(x, y, w, h)` with whole `w`, `h` (default the whole frame). The result is a `sequence.sequence_layer` (so z, opacity, blend, blur, soft, `effects`, masks, groups all work), `k2d_kind = 'bake'`, with `fn`, `rect`, `frames`, the static `params` and the sequence folder under `k2d_source` for `readback`. Baking happens in the call (no render needed); `bake.last_stats` has the counts.

## Scene preparation hooks

Use `bake.register_prebake(kind, fn)` for layers that need preparation before an effect reads their pixels.
After restoring scene plugins, `ensure` calls `fn(scene)` once per matching `k2d_kind`, even when several layers
have that kind. The callback decides which cached layers are stale. Registering the same callable again is
safe. A different callable for that kind raises a conflict. Managed registrations commit and roll back with
plugin activation.

Old particle scenes without a plugin record use the bundled particle provider on demand. If it is absent,
`ensure` reports `DEPENDENCY_MISSING`. Other layer names never select a Python module by themselves.

## Construction (what is decided, and why)

**How the source picture gets to numpy.** By rendering. `bake.ensure` takes every layer or group that has a bake effect, in dependency order (members of a group before the group; a layer's earlier bake effects before its later ones), and for each effect and each frame renders the scene **once** with a special compositor (`core._finalize(scene, tap=(object, effect index))`): only the view layers that the tapped image needs are enabled, the output is the layer's **premultiplied pass after the effects before the bake effect**, raw (no sRGB decode, no blur, matte, opacity, blend), written as a 32-bit float OpenEXR (`Non-Color`, read back with `foreach_get`), then un-premultiplied in numpy. So the builder sees exactly what the next stage would have seen: the leading shader effects are in the layer's material, comp effects and later shader effects run in the compositor, an earlier bake effect is its baked sequence. The alternative, baking only the source PNG of an image layer, would make a bake effect impossible after any other effect and impossible on text, shapes, groups and sequences; it is not offered.

**How the result gets back.** The returned frame is written as an 8-bit RGBA PNG (straight alpha) into a content-addressed store, and the frames of one effect are linked (hard links, copies where those fail) as a numbered image sequence `seq/<digest>/<n>.png`, `n = frame - first + 1`. `core.finalize` builds, in place of the layer's pass at that point of its stack, a compositor Image node on that sequence (`frame_start = first`, no offset) followed by *To Premultiplied*; the effects after the bake effect, then the legacy `blur=` / `soft=` / `pixelate=`, matte, opacity and blend continue from there. The record of the sequence is the object property `k2d_bake_<effect index>` (JSON: effect id, folder, first / last frame, count, size); `fx.set` clears them. `core.finalize` without a baked sequence raises `ValueError` ("call bake.ensure(scene, frames)"). The folder name is made from the content, so a changed frame makes a new folder and Blender's image cache can never show a stale file.

**Ordering.** List order is execution order, like the rest of the stack. Shader effects before the bake effect: in the material. Comp effects before it: in the compositor, their output is what the builder gets. After it: shader effects run in the compositor on the straight colour (un-premultiply, filter, premultiply, like after any comp effect), comp effects as usual. Two bake effects in one stack chain (the second taps a render that includes the first's sequence). Tested: `[invert, bake, brightness, bake]` and `[invert, bake, pixelate(4)]`, against numpy.

**Frame lists.** `core.render(scene, frames, ...)` bakes exactly the frames in the list (any order, gaps allowed; the sequence has just those files and the frame record is replaced by the next call), then renders them. `core.save(path)` bakes the scene's whole frame range so the saved .blend is complete. Negative frame numbers are not supported (`ValueError`). Rendering with `bpy.ops.render.render` directly, bypassing `core.render`, shows whatever was baked last.

**Groups.** Supported: `core.group(..., effects=[fx.my_bake()])` taps the composite of the group's members (their own bake effects first). Tested with an inner layer that has its own bake effect.

**Cache.** Key = hash(effect id, hash of the builder's **source text** (`inspect.getsource`, bytecode as a fallback), `version`, parameters at the frame, hash of the source pixels the effect received (the raw float32 tap), frame size, the frame number unless `frame_dependent=False`). Hence:
- changing a parameter, a key, the source (an earlier effect, the layer's image, an animated parameter upstream), the frame size or editing the builder function rebuilds exactly the frames whose key changed; a key at frame 4 rebuilds frames 4 and later only (tested: 3 hits + 3 rebuilt);
- helper functions the builder calls are **not** hashed: after changing one, bump `version=` or call `bake.clear_cache()`;
- a hit skips the builder but **not** the tap render: the source picture is part of the key, so one scene render per frame remains on every call (measured under "Measured cost");
- the folder is `bake.set_cache_dir(path)`, else `$BLENDER2DKITS_BAKE_CACHE`, else `<system temp>/blender2dkits_bake`, the same scheme as the shape cache (`$BLENDER2DKITS_SHAPE_CACHE`, `<temp>/blender2dkits_shape`); it does not depend on whether the .blend is saved, so a reopened file finds its frames. `images/` holds `image_layer(array=)` pictures, `store/` the baked frames, `seq/` the sequences, `tap/<pid>/` the temporary EXRs (removed after each effect). The cache is never evicted automatically; `bake.clear_cache()` deletes it.

**Save and reopen.** The effect's id and parameters (and their keys) are in the .blend; the builder is Python, so the script that opens the file must `import` the module that registers the effect first (an unknown id raises `ValueError` naming it, as for every custom effect). `core.render` then finds its frames in the cache (no builder call) or rebuilds them: identical pixels either way (tested in a fresh Blender). The sequence paths in the records are absolute paths into the cache folder; a .blend moved to another machine rebuilds on its first render.

**Precision and limits (measured or by construction).**
- The tap is Eevee's half-float pass, the baked frame is an 8-bit PNG: a picture that passes through one bake effect is within about 1 code value of the numpy reference of the same chain (tests: 0.5 .. 1.0, three chained stages 1.0); a second bake effect sees the first's 8-bit result.
- Alpha: the pass between stages is premultiplied, so the **colour of alpha-0 pixels is not carried from one stage to the next** (a builder may write colour under alpha 0, it shows only through its own effect on the same frame).
- A builder that selects between near-equal values (an `argmin`, a threshold) can pick the other branch when its input differs by the half-float rounding: the Kuwahara example of `docs/reference/authoring/porting.md` differs from its numpy reference at 0.16 % of the pixels of a noise picture, by more than 2 code values.
- Python and numpy do the work: speed is that of the builder (Kuwahara radius 3 at 1920 x 1080: 0.86 s per frame in numpy, measured).
- Everything runs on the machine that renders; the cache is per machine.
- Not done: baking only the frames where the key changed without the tap render; a GPU (GLSL) path inside this module; non-contiguous negative frame ranges; a bake effect on the source image alone without a render.

## Measured cost

On the development machine (RTX 5060 Ti, Eevee, Windows), one 1920 x 1080 image layer of random noise (an incompressible worst case: each baked PNG is 4.1 MB) with `fx.kuwahara(3)`
from `docs/reference/authoring/porting.md`, frames 1..3, per frame:

| | first `core.render` (nothing cached) | second `core.render` (all frames cached) |
|---|---|---|
| tap render (scene -> EXR -> numpy, includes warm-up on the first call) | 222 ms | 96 ms |
| builder + conversion + PNG write | 1063 ms (the numpy Kuwahara alone: 0.86 s) | 0 (not called) |
| the whole `core.render` call, final render included | 1.61 s | 0.41 s |

At 64 x 48 (the tests) a cache hit costs about 28 ms per frame, almost all of it the tap render. So a cache hit saves the builder and the PNG write, and keeps one tap render per
bake effect per frame (about 0.1 s at 1080p). Not measured: scenes with many layers or many bake effects (each bake effect costs one tap render per frame; only the view layers its image
needs are rendered), non-Windows machines.

## Tests

`python tools/run.py tests/bake/run.py` (60+ checks): numpy equality of `[invert, box_h(keyed gain), pixelate(4)]` on frames rendered from a list with a gap; ordering and chaining; cache hit (builder not called, timing), parameter change, partial invalidation by a key, `frame_dependent`, source change; group; `core.save` + a fresh Blender (module re-imported, identical pixels, builder not called; and without the import a clear error); readback rows; `bake_layer` (numpy equality, hidden frames, cache, errors); the Kuwahara port against its scalar reference. `tests/core_helpers/run.py` covers `write_png`, `image_layer(array=)`, CSS colours and `fit` / `position`.
