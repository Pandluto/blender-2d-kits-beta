# 源码导航

所有模块仍通过 `blender2dkits` 导入。目录服务于源码阅读，写脚本时用 `from blender2dkits import core, anim, fx`。每个模块名在这些目录中只出现一次。新增模块需放入对应目录，新增目录需在[包入口](../__init__.py)声明。

| 工作内容 | 目录 | 用途 | 主要模块 |
|---|---|---|---|
| 场景、图层与版式 | [composition](composition) | 建工程，画文字和形状，叠图层与蒙版 | [core](composition/core.py)、[comp](composition/comp.py)、[mask](composition/mask.py)、[layout](composition/layout.py)、[text](composition/text.py)、[shape](composition/shape.py)、[pathops](composition/pathops.py)、[canvas](composition/canvas.py) |
| 2D 动效 | [motion](motion) | 设置位置、时间曲线、关键帧和多层联动 | [anim](motion/anim.py)、[curves](motion/curves.py)、[easing](motion/easing.py)、[framing](motion/framing.py)、[shared_motion](motion/shared_motion.py) |
| 2D 图像特效 | [effects_2d](effects_2d) | 处理一个画面内部的颜色、光效、模糊、颗粒和变形 | [fx](effects_2d/fx.py)、[blur](effects_2d/blur.py)、[distortfx](effects_2d/distortfx.py)、[genfx](effects_2d/genfx.py)、[gradefx](effects_2d/gradefx.py)、[grain](effects_2d/grain.py)、[halftone](effects_2d/halftone.py)、[lookfx](effects_2d/lookfx.py)、[motionfx](effects_2d/motionfx.py)、[particles](effects_2d/particles.py)、[stretch](effects_2d/stretch.py)、[stylefx](effects_2d/stylefx.py) |
| 转场素材与遮罩 | [transitions](transitions) | 用划像和溶解控制显隐。两镜头交接见转场包 | [wipes](transitions/wipes.py)、[dissolvefx](transitions/dissolvefx.py) |
| 音视频与序列 | [media](media) | 载入素材、对齐节拍和同步画面 | [audio](media/audio.py)、[video](media/video.py)、[sequence](media/sequence.py) |
| 三维场景接入 | [scene_3d](scene_3d) | 把模型、三维布景和轮廓投影接到二维图层 | [dim](scene_3d/dim.py)、[gltf](scene_3d/gltf.py)、[layer3d](scene_3d/layer3d.py) |
| 自定义算法 | [procedural](procedural) | 用数组或 Shader 试算，再烘焙程序化图层 | [bake](procedural/bake.py)、[compute](procedural/compute.py)、[glsl](procedural/glsl.py)、[primitives](procedural/primitives.py) |
| 渲染与运行记录 | [rendering](rendering) | 选设备、交接渲染任务、归档每次运行 | [_render_jobs](rendering/_render_jobs.py)、[devices](rendering/devices.py)、[run_record](rendering/run_record.py) |
| 插件管理 | [extensions](extensions) | 查能力、校验来源、加载插件、锁定工程依赖 | [contracts](extensions/contracts.py)、[discovery](extensions/discovery.py)、[env](extensions/env.py)、[forge](extensions/forge.py)、[lockfile](extensions/lockfile.py)、[manifest](extensions/manifest.py)、[plugins](extensions/plugins.py) |
| 创作工具与手法索引 | [authoring](authoring) | 查函数、拆解手法、查 AE 等软件的效果对应关系 | [catalog](authoring/catalog.py)、[techniques](authoring/techniques.py)、[translate](authoring/translate.py)、[translate_data](authoring/translate_data.py) |
| 工程检查 | [inspection](inspection) | 读回场景、检查关键帧和输出质量 | [check](inspection/check.py)、[keyframe_check](inspection/keyframe_check.py)、[readback](inspection/readback.py)、[report](inspection/report.py) |
| 旧工程兼容 | [compatibility](compatibility) | 保留旧版接口，转到对应的新实现 | [_compat](compatibility/_compat.py)、[tracefx](compatibility/tracefx.py) |

## 其他入口

- [examples](../examples/README.md) 提供最小工程和可运行脚本。[agent](../agent/README.md) 让共享技能和 MCP 服务使用同一份 [AGENTS.md](../AGENTS.md)。
- [tools](../tools) 负责启动、检索、打包和调度。[review](../review) 用于成片对照。[workflows](../workflows) 组织完整流程。
- [kits](../kits) 保留旧风格插件的导入方式。[templates](../templates) 提供插件起点。[pilots](../pilots) 放试点。
- [扩展目录](../docs/channels.md) 按创作任务选包。[案例研究](../docs/studies/all-these-nights.md) 按作品查手法。
