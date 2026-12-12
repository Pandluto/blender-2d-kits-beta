# Blender 2D Kits 的运行架构

**从一个镜头开始。** 若想让招牌在雨水里的倒影晃动，可以在 NumPy 里直接写采样公式，也可以找已安装的效果。两条路可以在同一个镜头中组合。Kit 负责把结果接到图层、时间和渲染流程，保留可编辑的 Blender 工程。

![当前版本从创作输入到工程交付的两条路径](docs/architecture/assets/05_runtime.svg)

## 按任务选择入口

| 任务 | 最小环境 | 从这里开始 |
|---|---|---|
| 看有哪些接口、核对别人发来的 ZIP | 系统 Python 3.13+ | [静态检索](docs/reference/extensions/discovery.md) · [离线分享](docs/packages.md) |
| 先算一帧，比较公式、输入或参数 | 系统 Python 与 NumPy | [浮点计算](docs/reference/procedural/compute.md) · [反射案例](docs/pilots/reflection.md) |
| 搭建镜头、做关键帧、渲染或读回 | Blender 5.3 与所用模块的依赖 | [画面约定](CONTRACT.md) · [烘焙](docs/reference/procedural/bake.md) · [读回](docs/reference/inspection/readback.md) |
| 从选中的产物查回脚本和运行环境 | 项目中保留的运行目录 | [运行记录](docs/reference/rendering/run_record.md) · [工程锁](docs/reference/extensions/lockfile.md) |
| 工作结束后提炼一项可复用能力 | 创作复盘、可分享文件与人审决定 | [协作和复盘](docs/architecture/implementation/CREATION.md) · [作者指南](docs/authoring-plugins.md) |

## 系统边界

- **Agent 接入**　[agent/](agent/README.md) 集中提供共享技能和 MCP 服务。两者共用 [AGENTS.md](AGENTS.md) 的规则。客户端清单只负责安装、发现技能和启动服务。
- **安装与调用**　npm 提供本地 `b2d` 启动入口。MCP 经 CLI 复用检索和运行逻辑。同一用户目录下的客户端共享插件，项目各自保留产物和运行记录。
- **检索与执行**　静态目录读取核心索引及插件声明。含 Python 入口的受管包由用户核对来源与内容后单独授权、启用。安装、阅读说明和同意执行是不同操作。
- **宿主与扩展**　正在迁移的旧包保留兼容入口。当前版本仍携带一部分具体效果和工具，移走所有扩展后的完整渲染流程尚未验收。

[当前模块和数据归属](docs/architecture/CURRENT.md) · [用户文档](docs/README.md) · [Agent 入口](docs/creation-guide.md)

源码仓库的[架构目录](docs/architecture/)汇总目标架构、决策依据、任务和验收记录。原有 2D 图层设计保存在 `docs/architecture/LAYER_MODEL.md`。本地安装包保留使用说明和当前运行图，开发路线请查阅对应源码版本。
