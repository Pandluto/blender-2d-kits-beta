> Developer test commands require the separate development checkout.
> 涉及 `tests/` 或 `tools/run_all.py` 的命令仅适用于开发仓。

# 收到一份旧工程和一个新插件

本文记录源码仓库中的迁移试点。使用 npm 核心时请按[频道安装说明](../channels.md)获取成品。频道里的再电离版式可以独立使用，与下面需要测试色板的同名试点来源不同。

| 想验证什么 | 包和旧入口 | 需要另外提供什么 |
|---|---|---|
| 让背景透过一张纸，保留墨线 | [硫酸纸](../reference/compatibility/tracefx.md) · `blender2dkits.tracefx` | 无额外插件 |
| 用同一套动效换色板 | [Reion](../packs/style-acid-editorial.md) · `blender2dkits.kits.reion` | 独立测试色板（仅源码仓库 `tests/kits_reion/reion-presets/`） `>=0.1.0,<0.2.0` |

## 从源码导出

在仓库根目录执行，输出文件必须尚不存在。测试色板只用于验证组合包的依赖行为，未作为正式默认包分发。

```text
python tools/b2d.py pack pilots/trace-paper --output ../trace-paper.zip
python tools/b2d.py pack tests/kits_reion/reion-presets --output ../reion-presets.zip
python tools/b2d.py pack pilots/reion --output ../reion.zip
```

接收者按[离线分享流程](../packages.md)逐包查看文件、来源和摘要。只有同意运行时才授权并启用。对 Reion 先处置色板，再处置组合包。用 `b2d show pandluto/reion --json` 查看依赖状态。每次换包后用新的 Blender 进程核验。

## 兼容边界

- 这版保留随源码和 npm 安装的旧实现入口。未选用受管版本的旧脚本可继续使用它们。选用受管版本后，入口要经过授权和依赖检查。重开已记录来源的工程会检查版本和摘要。
- 旧效果栈可能只写了 `trace_paper`。加载后按内置转发模块确定作者，另存时记录完整引用 `pandluto/trace-paper#trace_paper`，保留原来的效果名和关键帧。若旧工程本来就没有来源记录，无法据此追认原始作者或历史版本。
- 受管 Reion 缺失色板时，八项图层均报告 `missing_dependency`。恢复正确版本并重新核对授权后，原脚本可继续运行。旧工程用旧模块重开的测试显式载入了已审阅的代码。
- [Forge](../reference/extensions/forge.md) 创建的项目本地脚本仍走旧包路径。自动重开需要来源与内容授权，工程移动后请复核新位置。

## 本地验证

使用系统 Python 和 Blender。以下命令在仓库根目录执行，实渲会使用本机算力。每组的旧入口和受管入口分进程运行。

```text
python -B tests/tracefx/legacy.py
python tools/run.py tests/tracefx/run.py
python tools/run.py tests/tracefx/managed.py
python -B tests/forge/run.py --static-only
python tools/run.py tests/forge/run.py
python tools/run.py tests/kits_reion/run.py
python -B tests/kits_reion/managed.py
```

本次 Blender 5.3 本地回归中，硫酸纸旧测试 87 项通过，受管包三帧重开前后像素一致。Reion 旧测试 80 项通过，四组对照各六帧的 RGB 差异为零。换色板后开场纸色跟随变化。源码仓库中的 `pilots/reion/tests/REPORT.md`列出了采样与限制。以上检查不包含社区采用、作者授权或 GPU 性能结论。
