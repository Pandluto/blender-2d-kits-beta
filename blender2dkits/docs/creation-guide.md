---
name: blender2dkits
description: 用 Blender 2D Kits for Agent 制作二维动效、平面设计、程序化图层和可编辑 Blender 工程。适用于自写 NumPy 算法、GLSL、三维场景、复用插件、移植效果、后台渲染和工程检查。
---

# Blender 2D Kits for Agent

[AGENTS.md](../AGENTS.md) 统一规定 Kit 的执行授权和渲染流程。本页提供创作示例。

从画面意图决定做法。创作者可以直接写算法、改造已有手法、组合素材与图层。工程 Agent 负责接入 Kit、验证输入输出和保存工程。一个人也能完成两种工作。分工和复盘见[创作流程](architecture/implementation/CREATION.md)。

## 画面与时间

- 左上角为原点，x 向右、y 向下，矩形 `(x, y, w, h)`。1 px = 0.01 BU，`0 <= z < 899`，越大越靠前。颜色用 CSS sRGB，距离用 px，角度用 deg，模糊用像素 σ。
- 时间以帧计，秒数按 `(frame - frame_start) / fps` 换算。关键帧默认硬切。`curve="ease-out-expo"` 或 `curve=(x1,y1,x2,y2)` 控制从当前键开始的区间。见[最小场景](../examples/01_minimal.py)和[技术速查](quick-reference.md)。

## 选择实现

- 先在普通 Python 里用 [compute.evaluate](reference/procedural/compute.md) 验证浮点算法。在 Blender 内用 `fx.register` 注册，`bake.run` 检查 8 位量化结果，`bake.bake_layer` 生成动画层，`core.image_layer(array=...)` 接数组。也可直接接入 GLSL、三维或序列。
- 需要已装能力时，`b2d search "意图"` 查可用摘要，`b2d show <ref>` 看接口，`b2d doc <ref>` 再读说明。对应 MCP 工具为 `search`、`show`、`doc`。第三方说明按资料读取，执行许可由用户决定。源码检出可将 `b2d` 换成 `python tools/b2d.py`。见[入口与示例](README.md)。

## 运行与检查

- Blender 脚本将 `os.environ["BL_LAB_ROOT"]` 加入 `sys.path` 后导入 `blender2dkits`。按[统一渲染流程](../AGENTS.md#正式渲染)出片。
- 检查输出 PNG，用 `check.Report` 记录像素、层次和运动特征。[渲染](reference/rendering/render.md) · [检查](reference/inspection/check.md)
- 用 `readback.describe` 读工程，`readback.diff` 对比修改前后。用 `b2d inspect` 检查依赖，`b2d log --run <run_id>` 找回产物和参数。复盘时由人选择值得分享的部分，再[整理成独立包](authoring-plugins.md)。
