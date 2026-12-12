# Blender 5.x 接口变化和坑

照旧教程、旧插件或模型记忆写 bpy 代码时，下面这些地方最容易错。每一条都在 5.3.0 后台模式里遇到过。

## 合成器

| 旧写法 | 5.3 | 说明 |
|---|---|---|
| `scene.use_nodes = True` + `scene.node_tree` | `scene.compositing_node_group = 一个合成节点组` | 5.3 里这个属性也已标为弃用，计划在 6.0 移除；替代入口是 `scene.compositor_effects`（场景级效果列表） |
| `CompositorNodeComposite` 输出节点 | 组里放 `NodeGroupOutput`，接好第一个输出 | 输出没接好，或合成组是空的，渲染会**不写文件**，也不报错 |
| 节点属性，如 `glare.glare_type = 'BLOOM'` | 节点选项变成了输入插座（菜单型 `NodeSocketMenu`）：`glare.inputs['Type'].default_value = 'Bloom'` | 菜单值用界面上显示的名字（`'Bloom'`、`'Fog Glow'`），不是旧的大写枚举 |
| `CompositorNodeMixRGB`、`CompositorNodeGamma`、`CompositorNodeMapRange` | 合成器里没有了；改用 `ShaderNodeMix`（`data_type='RGBA'`）、`ShaderNodeGamma`、`ShaderNodeMapRange` | 合成器能用的着色器节点：Mix、MixRGB、Math、VectorMath、MapRange、Clamp、ValToRGB、RGBCurve、Gamma |
| | 合成器里**不能**用 `ShaderNodeSeparateColor`、`CombineColor`、`HueSaturation`、`BrightContrast`、`Invert`、`TexImage` | 拆通道用 `CompositorNodeSeparateColor` / `CompositorNodeCombineColor` |
| | `scene.render.compositor_device` = `'CPU'` / `'GPU'` | 除 Bloom（两者相差约 14%）外结果一致；测试时固定设备 |

工具包里只有 `_compat.comp_tree(scene, tree=None)` 读写 `compositing_node_group`（`core.comp_tree` 是同一个函数），升级到 6.0 时只改这一处（2026-12-02 收拢）。

## 材质

- `Material.use_nodes` 已弃用，6.0 移除。现在设它会打出弃用警告。 工具包新建材质走 `_compat.new_material`，5.0 起不再设它。
- `ShaderNodeMix` 当颜色混合用时，颜色输入是 `inputs[6]`（A）和 `inputs[7]`（B），不是 `inputs[1]`、`inputs[2]`。按名字取会取到同名的浮点插座。

## 动画

- `action.fcurves` 没有了。动作分成槽（slot）和通道袋（channelbag）：
  ```python
  from bpy_extras import anim_utils
  bag = anim_utils.action_get_channelbag_for_slot(action, obj.animation_data.action_slot)
  for fc in bag.fcurves: ...
  ```
- `keyframe_insert` 照旧能用。

## 几何节点修改器

- 修改器输入不在 `md["Socket_2"]` 了，在 `md.properties.inputs["Socket_2"]["value"]`。
- 直接给 `md.properties.inputs["Socket_2"]` 赋一个数字，会把整个输入替换掉，不是改值。
- 关键帧路径：`modifiers["名字"].properties.inputs["Socket_2"]["value"]`。
- 改值后要 `scene.frame_set(...)` 才会重新求值。

## 序列编辑器和输出

- `scene.sequence_editor.sequences` 改名为 `strips`：`se.strips.new_sound(...)`、`se.strips.new_movie(...)`。
- 出视频：先设 `scene.render.image_settings.media_type = 'VIDEO'`，再设 `file_format = 'FFMPEG'`。不先设 `media_type`，就选不到 FFMPEG。
- 5.2 起条带修改器可以挂合成节点组（`strip.modifiers.new(name, 'COMPOSITOR')`），5.3 起有场景级的 `scene.compositor_effects`。节点组的接口约定见 [compositor_nodes.md](compositor_nodes.md#节点组的接口约定)。

## gpu 模块（后台跑 GLSL）

- 后台模式下要先 `gpu.init()`（约 278 ms），然后才能建 `GPUOffScreen`、调 `gpu.platform.*`。
- 着色器用 `gpu.shader.create_from_info`。编译失败时只抛 `Shader Compile Error, see console`，错误细节在控制台输出里。
- 贴图采样器固定是 LINEAR + REPEAT，没有接口可改。细节见 [threejs.md](threejs.md)。

## 后台模式本身

- `--factory-startup` 不读用户的 `scripts/modules`。脚本要自己把工具包所在目录加进 `sys.path`（`tools/run.py` 启动的脚本都这么做）。
- 带界面的算子（如 `graph.sound_to_samples`）要伪造上下文：找一个区域，改成需要的编辑器类型，用 `context.temp_override(window=..., screen=..., area=..., region=...)` 调用。例子见 [audio_video.md](audio_video.md)。
- `io_curve_svg`、`io_scene_gltf2` 在 `--factory-startup` 下默认启用。
