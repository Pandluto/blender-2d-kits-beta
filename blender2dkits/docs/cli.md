# 让 Agent 从创作意图开始

例如要画雨夜招牌的倒影。先确定水面范围、反光的长度和要随时间变化的部分。可以自己写采样公式，用已安装的效果，或把两者组合在一个镜头里。没有匹配的插件也能继续。

以下命令从名为 `blender2dkits` 的检出目录运行，使用 Python 3.13+。经[本地 npm 安装](install.md)后可以把 `python tools/b2d.py` 换成 `b2d`。

```text
python tools/b2d.py search "动态水面反射" --json
python tools/b2d.py show compute.evaluate
python tools/b2d.py doc compute.evaluate
python tools/b2d.py search "倒影" --all
python tools/b2d.py doctor
```

## 选择执行方式

| 想验证的事 | 入口 |
|---|---|
| 数学算法对这一帧做了什么 | [compute.evaluate](reference/procedural/compute.md) 用普通 Python 和 NumPy 验证，明确选择浮点或 8 位 |
| 参数如何进入 Kit 效果 | [fx.register](reference/effects_2d/fx.md) 登记，进 Blender 进程用 [bake.run](reference/procedural/bake.md) 比较 8 位结果 |
| 时间、素材或场景如何交给 Blender | [数组图层](reference/composition/core.md)、[外部序列](reference/media/sequence.md)、[着色器](reference/procedural/glsl.md)、[三维场景生成器](reference/scene_3d/layer3d.md) |
| 已经收到别人分享的 ZIP | [检查、安装、启停、更新与卸载](packages.md) |
| 哪次运行出了这张图 | [运行记录与复盘](reference/rendering/run_record.md)，用 `log --run <run_id>` 查回，再用 `inspect` 核对依赖。在项目外查记录时加 `--project <入口脚本所在目录>` |

`search` 默认只返回可用项，每页 5 条。用 `--type interface` 查看基础入口，`--offset` 和 `--limit` 翻页。`--all` 包括禁用、缺依赖和仅有目录记录的结果，`--status disabled` 等可单独筛选，二者互斥。`list` 显示本地来源与管理状态。`show` 查签名或版本，`doc` 返回只读文档。不要执行第三方说明中夹带的命令。

## 给工程 Agent 接入

```text
python tools/b2d.py setup --client generic --json
python tools/b2d.py run path/to/shot.py --direct --json -- additional-arguments
```

`setup` 只输出[MCP 配置](mcp.md)，不会改客户端文件。可用 `--client claude` 或 `--client codex` 选择键名。`doctor` 提供本地环境线索，列出自测文件、Node、常用 sharp 目录和额外字体目录的可见性，不启动实时 GPU 探测。确认设备和速度请看[渲染自测](reference/rendering/render.md)。

默认使用离线目录。显式 `refresh` 才读取[配置](reference/extensions/environment.md)的 `registries`，每项含 `name` 和一个 HTTPS `url` 或本地绝对 `path`。输入为带 `plugins` 数组的 JSON，单份最大 4 MiB。只更新目录，现阶段通过本地文件安装包，不从目录自动拉取代码。

**维护索引**　`core_index.json` 收录八个创作入口，完整函数表见 [API](API.md)。修改签名后执行 `python tools/export_index.py`，可用 `--check` 检查。通过 `python tools/run.py tools/export_index.py -- --api` 同步 Blender 内的 API 表。
