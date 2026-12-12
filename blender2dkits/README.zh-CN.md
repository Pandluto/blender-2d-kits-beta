<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/banner-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="assets/banner-light.svg">
  <img alt="Blender 2D Kits for Agent" src="assets/banner-light.svg" width="100%">
</picture>

<br/>

<p>
  <a href="./README.md"><strong>English</strong></a> ·
  <a href="./docs/agent-plugins.zh-CN.md"><strong>安装到 Codex 或 Claude Code</strong></a> ·
  <a href="./AGENTS.md"><strong>Agent 统一规则</strong></a> ·
  <a href="docs/creation-guide.md">Agent 创作指南</a> ·
  <a href="./docs/README.md">按任务查文档</a> ·
  <a href="./ARCHITECTURE.md">架构总览</a> ·
  <a href="#三大核心能力">三大核心能力</a> ·
  <a href="./docs/cli.md">自写算法与离线插件</a> ·
  <a href="./docs/modules.md">按用途找文件</a> ·
  <a href="./docs/API.md">API 文档</a> ·
  <a href="docs/reference/authoring/techniques.md">可解析的手法与逐镜拆解</a> ·
  <a href="docs/reference/authoring/remotion.md">Remotion 对照表</a> ·
  <a href="./docs/translate.md">244 条转写表</a> ·
  <a href="./docs/install.md">安装指南</a>
</p>

<p>
  <img src="https://img.shields.io/badge/Blender-5.3-111113?style=flat-square&logo=blender&logoColor=FF4D1A" alt="Blender 5.3">
  <img src="https://img.shields.io/badge/Python-3.13%20Headless-334155?style=flat-square&logo=python&logoColor=white" alt="Python 3.13 Headless">
  <img src="https://img.shields.io/badge/Remotion%20Port-0.24%20MAE%20%2F%20255-FF4D1A?style=flat-square" alt="Remotion Port 0.24 MAE">
  <img src="https://img.shields.io/badge/Baseline-62%20Suites-111113?style=flat-square" alt="Historical 62-suite baseline">
  <img src="https://img.shields.io/badge/FX%20table-244%20rows%20%7C%20195%20kit%20%7C%2030%20native%20%7C%2019%20custom-334155?style=flat-square" alt="244 rows: 195 kit, 30 native, 19 custom">
  <img src="https://img.shields.io/badge/License-GPL--3.0--or--later-64748B?style=flat-square" alt="GPL-3.0-or-later">
</p>

</div>

---

## 安装到 Codex 或 Claude Code

装一次，各项目都能用。先准备 Git、Node.js 18+、Python 3.13+，在终端里**任选一组**命令。插件自带 Kit 和 MCP 服务，无需另外克隆仓库或手填配置。建场、渲染时再准备 Blender 5.3。

**Codex**

```sh
codex plugin marketplace add https://github.com/Pandluto/blender-2d-kits.git
codex plugin add blender2dkits@pandluto-kits
```

**Claude Code**

```sh
claude plugin marketplace add https://github.com/Pandluto/blender-2d-kits.git
claude plugin install blender2dkits@pandluto-kits
```

装好后新开一个对话，发这句话就能验收，无需启动 Blender。

> 请调用 blender2dkits 的 MCP 工具 `show`，传入 `ref=compute.evaluate`，只返回函数签名，不启动 Blender。

看到 `compute.evaluate(fn, rgba, params, *, frame, frame_start, fps, precision)` 即连接成功。授权 `run` 前请先核对要执行的本地脚本。[桌面端、验证、升级与排错](docs/agent-plugins.zh-CN.md) · [手动接入 MCP](docs/mcp.md)

## 按创作任务找代码

| 要做什么 | 从哪里看 |
|---|---|
| 让文字逐词入场，调整节奏 | [2D 动效](src/motion) · [文字入场包](docs/channels.md#2d-motion) |
| 从镜头 A 切到 B | [划像与溶解](src/transitions) · [镜头转场包](docs/channels.md#transitions) |
| 给画面加纸张、渗墨或发光 | [2D 图像特效](src/effects_2d) · [纸张与墨迹](docs/channels.md#2d-effects) |
| 画仪表、扫描窗或搭摄影棚 | [界面与 HUD](docs/channels.md#ui-hud) · [场景与布光](docs/channels.md#scene-lighting) |
| 找完整风格或学习原片 | [REION 风格套装](docs/channels.md#style-acid-editorial) · [《All These Nights》逐镜拆解](docs/studies/all-these-nights.md) |

[全部源码目录](src/README.md) · [示例脚本](examples/README.md) · [频道选用与旧包迁移](docs/channels.md) · [按任务查文档](docs/README.md)

## 为什么做这个项目？

用 Python 设计镜头，让 Blender 在后台渲染指定帧，再把可编辑的 `.blend` 交给设计师。Kit 处理图层、时间与渲染。Agent 可以[用 NumPy 先验证自创算法](docs/reference/procedural/compute.md)、[查找可复用的能力](docs/reference/extensions/discovery.md)，也可以把两者放进同一镜头。复盘后由作者决定哪些经验值得[封成插件离线分享](docs/packages.md)，或[按中文频道成组安装与退版](docs/channels.md)。

[当前能力与试点](docs/architecture/CURRENT.md) · [命令行](docs/cli.md) · [接入 MCP](docs/mcp.md) · [编写插件](docs/authoring-plugins.md)

| 从哪里开始 | 可以怎样在 Blender 中实现 |
|---|---|
| Remotion / Web | 把缓动、图层时序、渐变以及已支持的 CSS、SVG 效果换成工具包调用。 |
| After Effects / Resolve / Fusion | 按手法或效果名查表，找到对应的工具包函数、Blender 原生做法或自定义实现步骤。 |
| Blender Python | 把原生场景或自定义节点效果接入 2D 图层栈。 |

```mermaid
flowchart LR
    A["镜头意图"] --> B["自创算法或素材"]
    A --> C["已有插件或手法"]
    B --> D["Kit 图层与时间轴"]
    C --> D
    D --> E["Blender 渲染与可编辑 .blend"]
    E --> F["复盘作品与运行记录"]
    F -->|修改| A
    F -->|作者同意分享| G["离线插件 ZIP"]
```

## 三大核心能力

### 1. 在 Blender 里用代码做 2D 动效

在像素坐标系里叠放文字、图片、渐变与 SVG 路径，使用 17 种混合模式。给图层变换、蒙版和效果参数打关键帧，用 `readback.describe` 读回效果栈，再用 `check` 测量渲染像素。

做故障效果时，用 `fx.band_tear` 按帧表移动条带或矩形，用 `fx.pixel_sort` 按每行亮度排序，用 `fx.pixel_stretch` 扫出拖影。[像素拉伸与条带效果](docs/reference/effects_2d/stretch.md)

### 2. 按名称转写效果

转写表收录 **244** 条 After Effects、Resolve 和 Fusion 效果与手法，其中 **195** 条有工具包调用，**30** 条用 Blender 原生机制，**19** 条需要自写代码。可用 `translate.explain("Ink reveal")` 查看带时序的组合做法，也可以把逐帧 NumPy 算法注册到烘焙阶段。[转写表](docs/translate.md) · [移植指南](docs/reference/authoring/porting.md)

### 3. 把 Remotion 和 Three.js 的动效搬进 Blender

按 Remotion 对照表移植缓动、弹簧、序列和颜色插值。用 `gltf.gltf_layer` 导入 glTF 场景，用 `glsl.convert` 转换支持的着色器。[Remotion 对照表](docs/reference/authoring/remotion.md) · [glTF 图层](docs/reference/scene_3d/gltf.md)

镜头需要透视时，用 `layer3d.scene_layer` 将独立 3D 场景渲成 RGBA 序列层。内置体积云、玻璃、Ocean 水面和受光图片，支持景深和 `camera_dolly_zoom` 推拉变焦。[3D 图层指南](docs/reference/scene_3d/layer3d.md)

## 快速开始

在名为 `blender2dkits` 的源码目录里用 Python 3.13+ 查看创作接口。这一步无需 Blender。已安装[本地 npm 包](docs/install.md#本地-npm-包)时，可以用 `b2d` 入口代替 `python tools/b2d.py`。

```sh
python tools/b2d.py show compute.evaluate
```

要建场和渲染，请[安装 Blender 5.3](docs/install.md)，参照[渲染自测](docs/reference/rendering/render.md#first-use)。开发时可运行 `python tools/run.py examples/01_minimal.py`。下面的贴图文字示例还需要 Node.js、sharp 和本机字体。

将示例保存为 `demo.py`，运行 `python tools/run.py demo.py`。把字体换成本机已安装的字体。

```python
import os
import sys

sys.path.insert(0, os.environ["BL_LAB_ROOT"])
from blender2dkits import core, text, anim, fx

sc = core.new_scene("demo", frame_start=1, frame_end=30, width=1920, height=1080, fps=30)

core.gradient_layer(
    "bg", (0, 0, 1920, 1080),
    stops=[(0, "#1E1B4B", 1.0), (1, "#0F172A", 1.0)],
    endpoints=(0, 0, 1920, 1080), z=1,
)
title = text.text_layer(
    "title", "BLENDER 2D KITS",
    font="Segoe UI Bold", size_px=96, x=960, y=540,
    color="#F8FAFC", anchor="ink-center", z=10,
    effects=[fx.drop_shadow(dx=0, dy=8, blur=12, color="#00000088")],
)

anim.key_scale(title, 0.92, 0.92, frame=1, anchor=(960, 540), curve="ease-out")
anim.key_scale(title, 1.00, 1.00, frame=18, anchor=(960, 540))
core.key_opacity(title, 0.0, 1, curve="linear")
core.key_opacity(title, 1.0, 12)

core.render(sc, [1, 12, 18], out_dir="out")
core.save("demo.blend")
```

## 复刻参考镜头

1. 搭建前运行 `review.breakdown`，查看基于运动补偿等编码线索选出的关键帧、4K 分块图、计算机视觉诊断和 `hints.txt`。按 1:1 查看每个必看帧和图块，用 `review.mark_viewed` 记录，并通过 `breakdown PACKET --check`。
2. 合成前对每份生成或抠像素材运行 `review.asset_check`。
3. 用 `review.review` 对原分辨率全帧做 A/B 对照，每段指定干净底图。修复问题或提交有依据的豁免。门槛通过并完成人工看帧后再交付，列明实测分辨率、帧覆盖、门槛结果和豁免项。
4. 门禁拦截交付：`review.review` 在 FAIL、INCOMPLETE 或 ESCALATE 时抛出 `review.ReviewFailed`（只做诊断时传 `explore=True`）。只有拿到 `PASS.json` 凭证才能交付。返修满 20 分钟，或同一处连续两次审查没有改进，门禁返回 ESCALATE：把 `ESCALATION.md` 和其中的关键帧交给用户，然后停下。
5. 先看图再下结论：按门禁指定的帧，对原片和复刻分别回答主体个数、刺尖数、是否规整或对称、内部颜色、笔触数。然后走两轮盲审：独立审阅者先只看图出标注报告；主 agent 用 `python -m blender2dkits.review subjects A.png B.png --out DIR` 实测，挑出矛盾；同一审阅者再基于掩膜重测每条几何结论。只有与实测一致的第二轮才算数。

[镜头复刻流程](docs/recreation-workflow.md) · [自审命令与输出](docs/reference/inspection/review.md)

## 验收与实测精度

以下为 Blender 5.3 的历史基线，Windows 覆盖 62 个套件，macOS 跳过需要字体或私有数据的 6 个套件。完整回归测试在开发仓运行。本轮插件试点的验证范围见[实现现状](docs/architecture/CURRENT.md)。[详细状态与完整验收表](docs/STATUS.md)

| 测试样例 | 实测结果 |
|---|---|
| 两段序列与无损 Remotion 渲染对比 | 在 0–255 范围内，平均像素差分别为 0.66 和 0.24 |
| 高斯模糊标定 | 目标 σ = 49 px，实测 σ = 49.006 px |
| SVG 湍流与 librsvg 对比 | sRGB 平均差 0.26–0.34 色阶 |
| 六种转场 | 像素差 ≤ 0.62 色阶 |

<details>
<summary>历史基线中的 62 个测试套件</summary>

`anim`, `anim_more`, `audio`, `bake`, `bars_color`, `blend_modes`, `blur`, `catalog`, `check`, `clear_keys`, `comp`, `core`, `core_helpers`, `curves`, `dash_morph`, `dissolvefx`, `distortfx`, `easing`, `fx`, `fx_light`, `fx_more`, `genfx`, `glsl`, `gltf`, `gradefx`, `grain`, `groups`, `halftone`, `interop`, `keys_api`, `layer3d`, `lookfx`, `marks`, `mask`, `mask_ops`, `motionfx`, `parallax`, `particles`, `pathops`, `pingpong`, `pixelate`, `platform`, `platform_api`, `plugins`, `readback`, `readback_diff`, `readback_more`, `review`, `sequence`, `shape`, `similarity`, `stretch`, `stretchfx`, `stylefx`, `svg`, `text`, `text2`, `text_glyphs`, `translate`, `translate_data`, `video`, `wipes`

部分检查需要额外的字体、参考数据或工具。 [测试依赖](docs/install.md)

</details>

## 架构与文档

先看[运行时的职责划分](ARCHITECTURE.md)和[可用的接口](docs/architecture/CURRENT.md)。`catalog.TIERS` 按主题组织 Python 模块。[API 文档](docs/API.md) · [共同约定](CONTRACT.md) · [详细状态](docs/STATUS.md)

许可证为 [GPL-3.0-or-later](LICENSE)。
