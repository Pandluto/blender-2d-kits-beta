# OneShot Cutin 工作流（公共开源版）

`blender2dkits.workflows.oneshot_cutin` 提供面向纯 2D 风格化切入的轻量规划、弹性图层清单契约与工程缺陷检视流程。

## 核心入口

- `from blender2dkits.workflows.oneshot_cutin import plan_cutin_spec, validate_spec`：生成并校验规划结构。默认自动入口（`plan_version=3`, `paradigm='shot_led'`）不再强制固定装饰层或固定手法池；显式指定旧范式或历史轮换参数时保持向下兼容。
- `from blender2dkits.workflows.oneshot_cutin.spec import validate_layer_manifest, validate_plan_facts`：校验 `manifest_version: 2` 弹性图层清单（支持 `srgb8_straight_over`、`srgb8_layered` 逐层混合模式与 `blender_native` 原生光学路径，并兼容旧版 v1 字典清单）与 `plan.json` 原片识别事实。

## 文件说明

- `SKILL.md`：共享公共制作流程（快速识别与两张高野心概念稿 → 按设计选工程路径做实并等尺寸对照选稿 → 错峰共享时间轨动效 → 灵活快扫 QA 与交用户审图）。
- `AGENTS.template.md`：极简代理入口模板。
- `references/craft_pitfalls.md`：按症状查阅的排障手册（起稿前不强制通读）。
- `spec.py`：规划、清单契约与校验实现。
