> Developer test commands require the separate development checkout.
> 涉及 `tests/` 或 `tools/run_all.py` 的命令仅适用于开发仓。

# 外部手法包与时间表

从[《All These Nights》逐镜拆解](../../studies/all-these-nights.md)可以按帧找手法、对象角色、子手法和验收方法。机器直接读取同源 JSON。普通 Python 可以规划，Blender 可以加载实施代码。要把手法交给另一个项目，可按 [Editorial Motion 离线试点](../../pilots/editorial-motion.md)导出、检查与安装 ZIP。从[2D 动效频道](../../channels.md)安装动态编排，前三项在该插件目录内，后两项仅在开发测试目录提供。

| 文件 | 引擎读取什么 |
| --- | --- |
| `techniques.json` | 可复用的手法、叶操作、输入、产物、参数单位、实施入口和检查方式 |
| `studies/all-these-nights/timeline.json` | 原片版本、时间基准、镜头实例、有效帧区间、对象绑定和实测证据 |
| `schema.json` | 两种 JSON 文档的 v1 格式，使用 JSON Schema Draft 2020-12 |
| reading-handoff.json | 第二部原创短片以 60 fps 实例化相同的 `quote` 手法 |
| reading.py | 把规划结果绑定到三行新文字，生成可重新打开的 Blender 工程 |

## 外部引擎如何接入

用 Git 把 2D 动效频道拉到核心旁的 `kit-2d-motion`，然后在核心目录执行以下命令。

```sh
python src/authoring/techniques.py ../kit-2d-motion/plugins/pandluto/editorial-motion/techniques.json ../kit-2d-motion/plugins/pandluto/editorial-motion/studies/all-these-nights/timeline.json --frame 76
```

输出是 JSON 数组。省略 `--frame` 可以编译整条时间表。库的 Python 入口是 `blender2dkits.techniques.plan(library, study, frame=None)`，两个位置参数是已解码的字典。其他语言可直接读 JSON 并遵循下列规则。

1. 检查 `schema_version` 与 `study.library == library.id`。计时以 `source.fps` 为准，`frames: [a,b]` 表示零基半开区间。在从第 1 帧开始的 Blender 场景中对应第 a+1 至 b 帧。多个镜头实例可以同时有效。
2. 通过 `cue.method → methods[id].steps → primitives[op]` 展开，保留步骤顺序。两个实例可复用同一手法，同一实例的字行也可以复用同一叶操作。实例内的步骤 ID 唯一。以 `(cue, step)` 作实例键。
3. 默认展开全部步骤。实例可用 `include` 选择要迁移的子集，需同时包含它引用的上游。60 fps 对照只选三行揭字。默认帧范围继承镜头。参数按“叶操作默认值 → 手法步骤 settings → 镜头步骤 parameters”依次覆盖，类型和单位由叶操作声明。步骤的 `role` 可由镜头覆盖。调用者将角色名绑定到自己的字、蒙版、卡片、路径或相机。
4. `inputs` 列出所需的具名输入，`output` 描述产物。步骤可用 `bind` 将一个输入接到本实例内较早步骤的产物。例如 `rest.camera_keys ← page`。规划记录把来源展开成 `[cue_id, step_id]`。单帧查询返回活跃步骤；需要上游产物时，用完整规划建立索引并保存产物。无绑定的输入由宿主提供。
5. `backend.kind` 为 `kit` 时，`target` 指向工具包公开接口；`native` 描述 Blender 实施机制，需要宿主实现；`adapter` 标识外部包的具体函数。参数是手法参数，调用时由适配器转换成目标函数的形参。数据解析阶段不执行目标字符串。渲染器只调用它已实现的适配器，可以在建场前报告未支持的操作与缺少的角色。
6. `evidence` 将原片测量绑定到对应的镜头和步骤。读取数据时同时读取 `unit`、`canvas` 和 `scope`。384 像素分析图中的位移与 1920 像素原图中的位移有五倍比例。镜头观察区间、参考片测量和制作建议分别记录。

例如 F76 的 `first-quote.travel3` 产出 `linear_box_keys`，输入为第三行的 `box_samples`，参数为 0.35 px。该行左边缘在 F76 和 F79 分别为 1358 和 1224 px。相同时间里前两行移动 38 和 70 px。外部引擎可以独立改第三行的字形及轨迹，同时保持页面停顿。

## 发现、安装与验证

**整画幅测量口径。** 面积样本先按面积平均缩到 384 × 216，使用 8 位 RGB。亮度为
`0.2126 R + 0.7152 G + 0.0722 B`，dark 和 light 的阈值分别为小于 70 和大于 215。
orange 要求 R > 170、55 < G < 195、R − G > 45、G − B > 40。blue 要求 B > 125、
B − R > 60、B − G > 40。changed 要求相邻帧的三通道平均绝对变化大于 15。
百分比的分母为整幅分析图；这些样本给出构图背景，不等于某个对象蒙版的面积。

将 `packs/editorial-motion` 加入 `BLENDER2DKITS_PLUGIN_PATH`，或在使用本 PR 版本工具包的环境中安装 `packs/editorial-motion`。它提供标准 `blender2dkits.plugins` entry point。Blender 中运行：

```python
from blender2dkits import plugins
from pathlib import Path
import json

pack = next(p for p in plugins.discover() if p['id'] == 'editorial_motion')
library = json.loads(Path(pack['techniques']).read_text(encoding='utf8'))
```

受管包用 `plugin.json` 声明能力，用 `pack-files.txt` 列出要分享的代码与数据。旧入口保留 `PLUGIN` 中的 `'techniques': 'techniques.json'` 字段。纯数据消费者可按文件路径读取 JSON，将同一库用于其他作品的时间表。

以下两条开发命令从源码检出目录运行。

```sh
python tests/framing/technique_cases.py
python packs/editorial-motion/build_guide.py
```

第一条命令验证全片每一帧的解析结果、第二份时间表和错误输入；第二条用数据重新生成逐镜文档。三行显现实验的建场、渲染和逐帧检查命令见[构图实验](../motion/framing.md#let-the-camera-settle-while-the-next-line-forms)。
