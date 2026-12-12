# three.js 搬进 Blender

three.js 的东西分两类，各走一条路：
- 场景（几何、颜色、贴图、动画、相机）：three.js 导出 glTF，Blender 自带导入器读进来。
- 自定义着色器（`ShaderMaterial`、后期 pass）：把 GLSL 做几处固定替换，用 Blender 的 `gpu` 模块在后台跑，结果当一张图层用。

两条路都实测可用。实测脚本没有随仓库发布；其中的着色器运行器和转换器原型（下文叫 `glsl_layer.py`）后来做成了 `glsl` 模块。

## glTF 场景

### 导入

- 算子 `bpy.ops.import_scene.gltf(filepath=...)`，导入一个小场景约 0.04 秒。
- 先设 `scene.render.fps`，再导入。关键帧位置 = 时间（秒）× 导入那一刻的场景帧率。
- 导入器**不**设帧范围，也**不**设 `scene.camera`，要自己设。
- 导入的贴图会打包进 .blend。贴图标记为 sRGB；工具包自己的图层用 Non-Color，两者不要混用。

### 坐标

- glTF 是 Y 向上，导入器换成 Blender 的 Z 向上：`(x, y, z) = (X, -Z, Y)`。
- 要用工具包自己的正交相机 Cam2D 渲，给导入的东西加一个父空物体：`rotation_euler = (-π/2, 0, 0)`，`location = (9.6, -5.4, 0)`。之后 three.js 里 z=0 平面上的点 (X, Y) 落在画面像素 `(960 + 100X, 540 - 100Y)`（1920×1080，three.js 单位 1 = 100 px 时）。实测和导入的相机渲出来最大差 0.0。
- 渲出的方块 IoU 1.00000 / 0.99990 / 1.00000（第 0、15、30 帧），质心偏差 0.00 px。

### 相机

- 正交相机：导入器给 `ortho_scale = 2 × max(xmag, ymag)`、`sensor_fit = 'AUTO'`，只在 16:9 下碰巧对。应强制 `sensor_fit = 'HORIZONTAL'`、`ortho_scale = 2 × xmag`。
- 透视相机：`sensor_fit = 'VERTICAL'`，glTF 的 `yfov` 原样变成 `angle_y`，z=0 平面上 1:1。

### 材质和动画

- `baseColorFactor` 按线性值进 Principled BSDF，渲出来正好是对应的 sRGB 码值。
- `MeshBasicMaterial` 导出为 `KHR_materials_unlit`，导入后是发光加透明的混合（没有 Principled），颜色逐值正确。2D 动效里大多是这种不受光的材质。
- 贴图：sRGB、`Closest` 或 `EXTEND`，不翻转。四象限测试图和灰阶逐值相同。
- 动画：线性插值保留；旋转变成 `rotation_quaternion`。
- three.js r187 的 `GLTFExporter` 在 Node 里补一个 `FileReader` 就能导出（只测了无贴图的情况）。

## GLSL 着色器

### 运行方式

摘自原型 `glsl_layer.py`：

```python
import gpu, numpy as np
from gpu_extras.batch import batch_for_shader

gpu.init()                                          # 后台必须，约 278 ms
iface = gpu.types.GPUStageInterfaceInfo("k2d_iface")
iface.smooth("VEC2", "vUv")
sh = gpu.types.GPUShaderCreateInfo()
sh.vertex_in(0, "VEC2", "pos")
sh.vertex_out(iface)
sh.fragment_out(0, "VEC4", "fragColor")
sh.sampler(0, "FLOAT_2D", "tDiffuse")
sh.push_constant("FLOAT", "uTime")
sh.vertex_source("void main(){ vUv = pos * 0.5 + 0.5; gl_Position = vec4(pos, 0.0, 1.0); }")
sh.fragment_source(converted_fragment)              # 已做过下面 9 项替换的片元着色器
shader = gpu.shader.create_from_info(sh)
batch = batch_for_shader(shader, "TRI_FAN", {"pos": ((-1, -1), (1, -1), (1, 1), (-1, 1))})

tex = gpu.texture.from_image(bpy_image)             # 输入图必须是 Non-Color
off = gpu.types.GPUOffScreen(w, h, format="RGBA32F")
with off.bind():
    fb = gpu.state.active_framebuffer_get()
    fb.clear(color=(0, 0, 0, 0))
    shader.bind()
    shader.uniform_sampler("tDiffuse", tex)
    shader.uniform_float("uTime", t)
    batch.draw(shader)
    buf = fb.read_color(0, 0, w, h, 4, 0, "FLOAT")
pixels = np.array(buf, dtype=np.float32).reshape(h, w, 4)   # 第 0 行是画面底部
```

结果写进 `bpy.data.images.new(..., float_buffer=False)` 再 `save()`，得到 8 位 PNG，读回和计算值差 0。然后用 `core.image_layer` 当普通图层放进场景，1:1 渲出，不透明区差 0。

### 颜色、方向、采样

- 着色器里读到的是场景线性值。Non-Color 图读到原码值（RGBA8，差 1.5e-5/255）；标成 sRGB 的图会先被解码成线性值，所以输入一律用 Non-Color。
- Y 方向不翻转，和 three.js 默认的 `flipY = true` 效果一致，`vUv` 的含义不用改。
- 直通 alpha 原样读到。
- 采样器固定是 LINEAR + REPEAT，没有接口可改。three.js 默认是 CLAMP_TO_EDGE。不处理的话，采样点超出 0..1 时会绕到对边，图边最多差 49/255。要在着色器里自己夹：`texture(s, clamp(uv, h, 1.0 - h))`，`h = 0.5 / textureSize(s, 0)`。要最近邻采样用 `texelFetch`。
- **不要**用 `float_buffer=True` 写回：会存成 16 位 PNG，半透明像素的 RGB 还会被除以 alpha。

### three.js → Blender 的替换清单

转换器要自动做下面 9 件事（原型约 40 行，`glsl_layer.py`）：

| # | three.js 写法 | Blender 里 | 不做会怎样 |
|---|---|---|---|
| 1 | `uniform float/int/vecN x;` | 删掉；在 create-info 里 `push_constant(类型, 名字)`，绑定用 `uniform_float` / `uniform_int` | 重复声明，编译失败 |
| 2 | `uniform sampler2D s;` | 删掉；`sampler(槽, 'FLOAT_2D', 名字)`，绑定用 `uniform_sampler` | 编译失败 |
| 3 | `varying vec2 vUv;` | 删掉；顶点阶段声明 `smooth VEC2 vUv`，顶点着色器写 `vUv = pos * 0.5 + 0.5` | 编译失败 |
| 4 | `gl_FragColor = …` | `fragColor = …`（`fragment_out(0, 'VEC4', 'fragColor')`） | 编译失败 |
| 5 | `texture2D(s, uv)` | `texture(s, uv)` | 编译失败 |
| 6 | three.js 默认 ClampToEdge | `texture2D(` 换成 `k2d_tex(`，`k2d_tex` 内部先夹 uv | 能编译，但图边差到 49/255 |
| 7 | `precision highp float;` | 删掉 | 无影响 |
| 8 | `#version …` 行 | 删掉 | 编译失败 |
| 9 | 输入图 | 用 Non-Color 加载 | 颜色被当成 sRGB 解码一次，整体变暗 |

### 实测：移植 6 个真实着色器

拿一个 Remotion 项目里的 6 个着色器（一个 `ResolveShaders.ts` 文件），全部编译运行。参考是 float32 numpy 重写（ClampToEdge 加双线性）：

| 着色器 | 最大差 | 说明 |
|---|---|---|
| XF_CHROMA（29 次采样） | 0.17/255 | 230400 个像素没有一个超过 1/255 |
| XF_CHROMA，`uSplitX` 分支 | 0.57/255 | 硬件双线性的权重是定点数 |
| XF_CHROMA，只做第 5 项不做第 6 项 | 49.4/255 | 全部在图边，证明第 6 项必须做 |
| XGLOW_THRESHOLD | 1.23/255（线性值） | |

另外 4 个（模糊、合成、网点、万花筒）只验证了能编译、能跑。

在 Mac M5（Metal）上，另跑过一个不带输入贴图的后台 GLSL 探针，结果和 Windows（Vulkan）一致。上面 6 个着色器没在 Mac 上跑。

### 耗时（1920×1080，100 次，毫秒/次）

| 着色器 | 每次读回到 numpy | 中间不读回，最后读一次 | 预分配缓冲 | RGBA8 + UBYTE 读回 |
|---|---|---|---|---|
| 单次采样拷贝 | 6.90 | 0.24 | 3.59 | 1.03 |
| XF_CHROMA | 8.61 | 0.88 | 4.25 | 1.75 |
| MUG_HALFTONE | 8.18 | 0.25 | 4.15 | 1.20 |

单帧含存 PNG 约 142 ms，九成花在 PNG 编码上。多个 pass 串起来时，中间结果留在 GPU，最后读一次。

## 工具包要做的事（都已完成）

- [x] `gltf_layer(name, path, ...)`：先设 fps，导入，套父空物体，强制正交相机参数，设帧范围。导入的东西整体当一层（或渲成子场景再当序列层用）。已做成 `gltf.gltf_layer`，见 [../gltf.md](../reference/scene_3d/gltf.md)。
- [x] `glsl_layer(name, frag_source, rect, uniforms=..., inputs=...)`：转换器加运行器，逐帧算好写成图，按输入和参数缓存，挂到烘焙阶段。uniform 可以按帧给值（关键帧或函数）。已做成 `glsl.glsl_layer`，见 [../glsl.md](../reference/procedural/glsl.md)。
- [x] 转换器把上面 9 项全部自动做，做不了的写法（比如数组 uniform）明确报错。见 `glsl.convert` 和 [../glsl.md](../reference/procedural/glsl.md)。

## 没测

- Mac Metal 下贴图采样的数值和耗时（只测了无贴图的着色器）。
- glTF 的灯光受光、骨骼、形态键、GLB 格式、`KHR_texture_transform`；three.js 导出带贴图的材质。
- 渲染宽高比和 glTF 相机宽高比不同时的情况。
- 数组 uniform。
- 和浏览器里 three.js 真实输出的逐像素对比（参考目前是 numpy 重写，不是浏览器截图）。
