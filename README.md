# Blender 2D Kits (Internal Beta) + OneShot Cut-In Studio

这里同时提供 Blender 2D Kits 和小白 OneShot 工作区。Kit 核心版本为 `0.1.0`，Agent 插件版本为 `0.1.2`。本仓库公开可读。

## 目录结构

- [blender2dkits/](blender2dkits/README.zh-CN.md) 提供 2D 动效、图层合成和 Blender 工程工具。[Agent 接入](blender2dkits/agent/README.md) 共用一份 [AGENTS.md](blender2dkits/AGENTS.md)。视觉扩展按需[选择频道](blender2dkits/docs/channels.md)。
- `oneshot-studio/` — 开箱即用的小白 OneShot 风格化切入工作区（`AGENTS.md`、`skills/oneshot-cutin/`、无头 HTML/SVG 分层渲染器 `tools/render_html_layer.py`、共享时间轨动效 `tools/motion_draft_helper.py`、4K AI 精抠桥接 `tools/run_ai_matte.py` 与灵活快扫/全量 QA `tools/run_static_qa_bundle.py`）。

## 试用本仓的 Agent 插件

从本仓根目录运行以下两组命令中的一组。准备 Git、Node.js 18+ 和 Python 3.13+。插件市场在 `blender2dkits/` 子目录。若已安装同名正式版，请使用独立的测试配置，避免混用两个来源。

**Codex**

```sh
codex plugin marketplace add ./blender2dkits
codex plugin add blender2dkits@pandluto-kits
```

**Claude Code**

```sh
claude plugin marketplace add ./blender2dkits
claude plugin install blender2dkits@pandluto-kits
```

重启会话后，用 `show` 查询 `compute.evaluate` 的签名即可验证连接，无需启动 Blender。其他客户端见 [MCP 配置](blender2dkits/docs/mcp.md)。

## 快速开始

1. 准备 **Blender 5.3+**（将 `blender` 加入 `PATH`，或设置环境变量 `BLENDER_EXE`）与 **Python 3.13+**（安装 `numpy`、`pillow`、`opencv-python`、`scipy`），如需 HTML/SVG 分层渲染本机需安装 Edge 或 Chrome。
2. 如需 4K AI 精抠，设置环境变量 `SAM2_PYTHON`、`SAM2_CKPT`、`VITMATTE_PYTHON`、`VITMATTE_DIR` 指向你的本地权重环境。
3. 在 `oneshot-studio/assets/fonts/` 放入自备合规无衬线/展示字体，在 `oneshot-studio/inputs/` 放入素材原帧或片段。
4. 第一次渲染前，在显卡空闲时从 `blender2dkits/` 运行 `python tools/farm.py selftest`。报告默认保存在 `~/.blender2dkits/benchmarks/RENDER_SELFTEST.md`。出片用 `python tools/farm.py run 你的脚本.py`。详见[渲染指南](blender2dkits/docs/reference/rendering/render.md)。
5. 从本仓根目录检查 Kit 接口和 OneShot 时间轨工具。核心的开发测试保留在开发仓。

```powershell
python -B blender2dkits/tools/b2d.py show compute.evaluate --json
Set-Location oneshot-studio
python -B -m unittest tools/test_motion_draft_helper.py -v
```
