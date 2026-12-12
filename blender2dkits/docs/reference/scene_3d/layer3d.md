# blender2dkits.layer3d

Use a perspective scene when depth changes the pixels. Examples include foreground and background separating during a dolly, refraction shifting artwork behind a thick pane, foam following wave crests, light scattering through a cloud, and a highlight moving across lit paper. For a flat recolor, fixed blur or painted glow, the ordinary effect stack costs less. For an existing glTF asset, use [gltf_layer](gltf.md).

```python
from blender2dkits import core, layer3d

sc = core.new_scene('Example', 1, 24, width=640, height=360)
water = layer3d.scene_layer(
    'Water', (80, 60, 480, 240), 'water_surface',
    params={'wind': 14, 'ripple': {'center': [180, 120], 'start': 3}},
    camera={'position': [240, 400, 550], 'target': [240, 120, 0], 'lens': 45},
    frames=[1, 12, 24], samples=8, z=2,
)
core.render(sc, [1, 12, 24], 'out')
```

## Scene and camera

```python
scene_layer(name, rect, build, *, params=None, frames=None, engine='EEVEE',
            samples=None, camera=None, film_transparent=True, cache=True,
            cache_dir=None, cache_token=None, z=1, opacity=1, blend='normal',
            effects=None, collection=None, blur=None, soft=None)
register_builder(name, build, *, version=1)
camera_dolly_zoom(frames, distances, *, target, lens=50, curve=None)
camera_zoom(frames, lenses, *, position, target, curve='cinema', optical=True, step=1)
```

The bake happens during the call. The private scene uses the main timeline and fps. The result is a normal sequence on a plane, with a `core.Layer` handle for masks, groups and animation. The main orthographic camera stays in place. `rect=(left, top, width, height)` positions the layer in frame pixels. The sequence resolution is the rounded width and height, at least four pixels per dimension. Transparent film preserves coverage in the RGBA PNGs. Set `film_transparent=False` for an opaque background.

`frames=None` selects the main scene range. An integer selects one frame, a two-item **tuple** selects an inclusive interval, and a list or range selects individual frames. Select frames within the main timeline. Gaps and frames outside the selection display transparent, including gaps later filled in the cache by another layer.

A builder receives `build(ctx, **params)`. Use `ctx.scene` for the private scene, `ctx.add(name, data=None)` to create and link an object, and `ctx.world(x, y, z=0)` to convert a rect-local point to Blender coordinates. The origin in pixels is the rect's top left, y increases downward, and positive z extends toward the default camera. Each axis uses the kit's 0.01 Blender units per pixel. The world origin is the rect centre at z=0. Moving or rotating the camera changes the projection. The context also exposes `rect`, `width` and `height`. Create temporary data inside the callback and keep animation evaluable at arbitrary frames. A simulation that needs warm-up should supply its own precomputed simulation cache.

Pass a callable directly, or register one and pass its name. Named builders can be reconstructed from readback in another process after loading their registration. Pass JSON data in `params`. Object keys, including frame numbers, are strings when the callback receives them.

| Camera field | Meaning |
|---|---|
| `position`, `target` | Rect-local pixel triples. By default the camera faces the centre of the artwork from a distance of `width * 50 / 36` px. With default optics the z=0 plane fills the rect at 1:1. |
| `lens`, `sensor` | Focal length and horizontal sensor width in mm. Defaults are 50 and 36. |
| `focus_distance`, `f_stop` | Supplying focus distance in px enables depth of field. Default aperture is f/2.8. |

Every field accepts a constant or a map such as `{"1": 30, "24": 55}`. Camera and builder tracks use linear interpolation, holding the end values outside the keys. A camera dict also takes `curve`, which replaces linear with an easing curve on every keyed camera field; see "Camera curves" below. The target is a tracked object, so aim follows a moving target between keys. For a dolly zoom, pass `camera_dolly_zoom([1, 24], [400, 800], target=[240, 120, 0], lens=36)` as the camera. It returns editable position and lens keys, starting at 36 mm and ending at 72 mm. Their ratio holds subject size throughout the move. Objects on other depth planes change scale.

## Camera curves（运镜曲线）

3D 镜头别手写 smoothstep 逐帧打关键帧，也别只用匀速。相机字典里加 `curve`，`position`、`target`、`lens` 等所有打了关键帧的字段都走这条曲线：

```python
cam = layer3d.camera_dolly_zoom([1, 73], [400, 800], target=[240, 120, 0], lens=36, curve='cinema')
layer = layer3d.scene_layer('Move', rect, 'cards', camera=cam, frames=(1, 73))
```

- `curve` 写 `curves.PRESETS` 里的名字、Blender 原生名、4 元组、`cubic-bezier(...)`。运镜推荐 `cinema`（速度峰在 t = 0.375，起步速度 0，长收尾）、`cinema-push`（峰 0.334）、`cinema-long`（峰 0.411），56–120 帧（60 fps），数字见 `docs/reference/motion/curves.md`。
- 多个关键帧时 `curve` 可以是一个列表，每段一个；要只给部分字段加曲线，写成 `{'position': 'cinema', 'lens': None}` 这样的字典（没列出的字段保持线性）。
- 默认（不写 `curve`）仍是线性关键帧，已有渲染和缓存不变。`curve` 进入输入哈希，换曲线会重新烘。
- 希区柯克变焦（`camera_dolly_zoom`）在任何曲线下主体大小都守恒：位置和焦距在每段里是同一条曲线的仿射函数，`lens / 距离` 的比值不变。
- 只变焦不动机位用 `camera_zoom(frames, lenses, position=, target=, curve='cinema')`：默认 `optical=True`，让 `1/lens` 走曲线，逐帧写线性关键帧（`step` 控制间隔）。
  24 mm 推到 50 mm 时，直接插值 `lens` 在前 25% 时间里已经走完 37% 的视场角变化，按 1/lens 是 22%。`optical=False` 才是 `lens` 本身走曲线，此时返回的字典里带 `curve`。
- 在自己的 3D 场景里（不经 `scene_layer`），用 `anim.ease(camera_object, 'location', keys, 'cinema')` 和 `anim.ease_lens(camera, keys, 'cinema')`，见 `docs/reference/motion/anim.md`。

## Custom light materials

Blender 5.3 EEVEE Next defaults to `DITHERED` transparency, which can make a semi-transparent glow look grainy. For additive light, set `mat.surface_render_method = 'BLENDED'` and combine Transparent BSDF and Emission with Add Shader. Alternatively render the light over opaque black and composite that layer with `blend='screen'`.

For a UV-centred radial gradient, feed UV into Vector Math **Subtract** with `(0.5, 0.5, 0)`, then **Scale** by `2.0` and take **Length**. The centre has radius zero and each edge midpoint has radius one. A Point-mode Mapping node applies scale before translation.

## Registered builders

Supply the builder name as `build` and the following options in `params`. RGB triples below are scene-linear values.

| Builder | Parameters |
|---|---|
| `volume_cloud` | `anchors` is a list of centre triples or keyed centres (default one at rect centre). Each adds an ellipsoid with horizontal `radius=40` px. `noise_scale=4` controls the noise frequency across the volume. `density=2` scales the noise-shaped density and accepts frame keys for a fade. `scattering=(.9,.95,1)` and `absorption=(.65,.75,.85)` color the two volume shaders. Includes a point light. |
| `glass_panel` | Required `image` fills a UV plane. A solidified, tilted pane covers its centre. `size=[width,height]` in px defaults to 70% of each rect dimension. `thickness=6` px, `tilt=8` degrees, `ior=1.5`, `roughness=.06`. Use artwork with contrast to see the shift. |
| `water_surface` | `resolution=5` sets Ocean render and viewport resolution. `wave_scale=1`, `wind=12` (Ocean wind velocity), and `foam_coverage=0` drive the surface. Its generated `Foam` attribute mixes the linear `color=(.025,.15,.22)` with near-white. A private sky with linear RGB `world_color=(.32,.48,.68)` supplies reflections, and an angled sun lights the wave slopes. The square ocean patch spans the longer rect dimension. Ocean time advances one second per timeline second. Optional `ripple={}` adds a radial Wave modifier with `center=[x,y]` (default rect centre), `height=2`, `width=16` px, `speed=1` px/frame and `start` (default scene start). |
| `light_over_art` | Required `image` textures a lit UV plane. An image that fails to decode raises an error with its path. `lights` is a list of dicts with `position` (triple or frame map), `power` in watts, optional RGB `color` and `radius=10` px. The image drives a diffuse shader, with image alpha controlling coverage. The world is black. A white point light sweeps from 20% to 80% of rect width, at a height of 20% of rect width above the artwork. Its radius is one tenth of that height and its power in watts is 100 times the squared height in Blender units. The builder checks the evaluated lamp against the face normal on each baked frame. The standalone builder fits camera clipping to the artwork depth for local lighting. Supplying `lights` replaces the default rig with your point lights. `glare='streaks'` or `'ghosts'` composites highlights above scene-linear `threshold=1`. Set `glare_only=True` for the isolated glare output, suitable for a layer with `blend='add'`. |

For `water_surface` and `light_over_art`, the default `check_framing=True` checks the evaluated water mesh or artwork plane against the keyed camera before each missing frame renders. Partial coverage is valid. A fully offscreen, clipped or edge-on surface raises an error naming the frame. Set `check_framing=False` for an intentional pan away from the surface. Transparent film still hides the sky from the camera while allowing its reflection on the water.

## Cost, caching and reopening

EEVEE defaults to 16 samples. Use it for quick previews, animated light and Ocean surfaces. EEVEE glass uses ray tracing and depends on the visible background. Cycles defaults to 32 samples and traces paths through glass and participating media. Refraction, low-light volumes and wide-aperture DOF can need more samples to suppress noise. Increase Ocean resolution separately for more geometry. Each missing frame renders once at the layer resolution. Cache hits skip both building and rendering the private scene. The kit's pre-render hook is checked before each auxiliary render, using the command, wait and timeout rules in `tools/run_all.py`.

`layer.bake` reports `folder`, `frames`, `rendered` and `cached`. Cache location precedence is `cache_dir`, `BLENDER2DKITS_LAYER3D_CACHE`, then a system temporary folder. For a saved project, choose a durable folder beside the blend. The blend references external PNGs, so move them with it. `cache=False` creates a fresh sequence in its own folder, which also needs to stay with the blend.

The input hash covers builder identity, code and registered version, parameters, rect, camera, engine, samples, film, Blender version, timeline and fps. Built-in artwork builders also hash the image bytes. Frame files are published individually after successful renders. A later overlapping request reuses finished frames. Layer opacity, blend, masks and effects operate on the result and cost no new auxiliary renders. For custom callbacks, include external file hashes, seeds or helper-code revisions in `cache_token` or registered `version`. JSON-serializable closure values and defaults participate in the automatic key. A callable with opaque captured state gets a fresh bake unless a token is supplied.

`readback.describe(sc)` reports `kind='layer3d'` and a `source` dictionary with the builder, params, camera, engine and exact frame list. Normal save/open/render reads the baked sequence directly. To rebuild a named source or change a parameter, use its recipe when constructing a layer:

```python
s = next(row['source'] for row in readback.describe(sc) if row['kind'] == 'layer3d')
layer = layer3d.scene_layer(
    'Rebuilt', s['rect'], s['builder'], params=s['params'], frames=s['frames'],
    camera=s['camera'], engine=s['engine'], samples=s['samples'],
    film_transparent=s['film_transparent'], cache_token=s['cache_token'],
)
```

Import `readback` from `blender2dkits` for this example. Use the same cache root for reuse. Editing the stored JSON alone does not trigger rendering. A direct callable appears by its diagnostic name and needs its original Python callable to regenerate missing files. The saved PNGs play independently of that code.

For a custom 3D builder, `core.Graph(tree).glare(image, "Bloom", Quality="High", Strength=0.5)` returns
a configured compositor node. Its `Image` output includes the source and its `Glare` output isolates the effect.
See [core helpers](../composition/core.md#working-with-native-blender-data) for socket and animation examples.
