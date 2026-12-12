# 当前实现与数据归属

[运行架构](../../ARCHITECTURE.md) · [安装](../install.md) · [检索](../reference/extensions/discovery.md) · [使用示例](../README.md)

本页描述开发版实际提供的路径。一个工程可以只用本地创作脚本，也可以同时使用受管插件。下表以在街景中加入倒影为例。

## 一次运行经过哪些模块

| 步骤 | 由谁处理 | 可检查的结果 |
|---|---|---|
| 设计反射、调节粗糙度 | `compute.evaluate` 在普通 Python 中接收数组和参数 | [比较单帧](../reference/procedural/compute.md)。保留浮点结果，单独核对 `bake.run` 的 8 位量化 |
| 需要复用时查询水面能力 | [agent/mcp/server.py](../../agent/mcp/server.py) 转发给 `tools/b2d.py`。`discovery.py` 读取 `core_index.json` 和 `manifest.py` 解析的声明 | `search` 看摘要，`show` 看状态，`doc` 按需读文档。检索不加载插件 Python 入口 |
| 接收和管理分享包 | `tools/packages.py` 与 `env.py` 管理文件、选源、启停和授权状态 | [检查 ZIP](../packages.md)。新包、依赖和变更后的代码分别检查 |
| 进入 Blender | `plugins.py` 解析依赖、验证来源与摘要、加载和登记能力。`fx.py` 负责效果栈，`bake.py` 负责烘焙与缓存 | 接上 `core` 图层和 `comp` 合成。缺包、未授权、同名冲突和版本变化可分别诊断 |
| 输出和复核 | `b2d run` 通过 `run_record.py` 记录这次执行。`lockfile.py` 对比环境。`plugins.ensure` 在工程重开时核验插件 | 改动主体应更新倒影，单改标题可复用水面缓存。[案例与适用范围](../pilots/reflection.md) |

`catalog.py` 负责开发阶段的动态 API 文档，`discovery.py` 负责用户侧的静态查询。维护索引时由开发者运行 `tools/export_index.py`，查询时不靠执行未知包来补全签名。

## 哪份数据说了算

| 位置 | 持有的信息 | 边界 |
|---|---|---|
| Kit 安装目录 | 运行代码、核心索引、兼容入口与使用文档 | 渲染自测与性能基线写入用户目录的 `benchmarks/`。离线只读启动的范围见[安装说明](../install.md) |
| `BLENDER2DKITS_HOME` 指向的用户目录 | 本地安装副本、选中来源、禁用项、执行许可和设备自测 | 许可绑定包、来源与摘要。用户可撤销许可。Python 代码继承进程权限 |
| 当前 Blender 进程 | 已激活的身份、依赖、注册项和短名绑定 | 换包或切换用户目录时使用新的 Blender 进程，避免复用旧注册状态 |
| 工程与 `runs/<run_id>/` | `.blend` 内插件记录、独立工程锁、脚本指定的产物。相邻的 `runs/<run_id>.json` 保存运行信息 | [日志](../reference/rendering/run_record.md)记录已采集的信息。[工程锁](../reference/extensions/lockfile.md)能识别差异，无法还原遗失的文件或授予执行许可 |

## 迁移中的兼容路径

[六个频道](../channels.md)的八个插件在包仓独立构建。npm 核心与 wheel 只带通用画布、旧导入入口和加载器。核心源码保留 `kits/_legacy/`、`pilots/trace-paper/`、`pilots/reion/` 和 `packs/editorial-motion/` 供历史测试。五种旧风格模块共享一个加载模式。检测到其中任一个受管来源时，当前进程改用受管入口，避免混用旧实现与新版插件。启停或换源后请重新启动 Blender。

- **硫酸纸**　旧效果栈可以保留 `trace_paper` 和原有关键帧。在受管模式下，转发模块将其关联到 `pandluto/trace-paper#trace_paper`。同名第三方效果不能接管该旧名。
- **Reion**　频道版可独立使用。源码中的色板试点需要独立预设包，仍使用测试夹具。两者摘要不同。[两个试点的复测说明](../pilots/managed-migration.md)列出旧入口与缺依赖行为。
- **Editorial Motion**　[真实包迁移](../pilots/editorial-motion.md)保留 `editorial_motion`，声明指向 `pandluto/editorial-motion`。已记录的旧版本与受管版本不匹配时，在导入入口前报告差异。
- **原有非受管包**　沿旧加载器重开仍需核对本地来源。已有脚本的版本警告与受管包的版本核对分开处理。[兼容规则](../reference/extensions/plugins.md)说明如何给旧包授权。

## 哪些模块可以移开

- 曲线求值与预览、颜色转换和关键帧报告使用核心实现。`layer3d` 与 GLSL 共用 `core.frame_list`。三维渲染保留调度检查，`scene_layer(render_hook=...)` 可在未命中缓存的每一帧前接收引擎名和帧号。
- `bake.register_prebake` 按场景中的图层类型运行。旧粒子工程按固定映射找回随附实现，缺件时报告 `DEPENDENCY_MISSING`。`plugins.search_path` 可以独立找到工程旁的 `k2d_local`。仅在调用组合接口且没有注册处理器时才尝试载入 Forge。
- `fx.register_provider_map` 将短名指向受管完整引用。指定来源、授权和激活检查保持有效。若旧工程绑定与新映射冲突，加载器拒绝发布注册项并回滚。安装同 ID 的另一份包不能改变已选开发副本的开关或别名。

当前安装包仍带有内联效果、`fx.BUILTIN_PROVIDERS` 和兼容代码。隔离测试移开了指定模块与包，验证二维与三维混排、保存及另一进程重开。完全移走所有扩展还需要迁出具体效果，并逐包验证禁用及重装。
