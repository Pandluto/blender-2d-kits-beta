# Blender 2D Kits 文档

[源码导航](../src/README.md) · [按任务选包](channels.md) · [示例脚本](../examples/README.md) · [逐镜研究](studies/all-these-nights.md)

[安装到 Codex 或 Claude Code](agent-plugins.zh-CN.md) · [Install for Codex or Claude Code](agent-plugins.md)

[架构总览](../ARCHITECTURE.md) · [当前实现与试点边界](architecture/CURRENT.md) · [Agent 统一规则](../AGENTS.md) · [技能和 MCP 接入](../agent/README.md) · [创作指南](creation-guide.md)

创作者先确定画面和运动。可以直接写公式，也可以查可用插件。工程 Agent 接入图层和时间轴，保存可编辑工程。复盘后由人决定是否将某个步骤分享给其他项目。

| 想做什么 | 从这里开始 |
|---|---|
| 新镜头需要自定义图形算法 | [先算一帧](reference/procedural/compute.md) · [公共数学与颜色](reference/procedural/primitives.md) · [接入 Blender](reference/procedural/bake.md) |
| 安装、连接 Agent | [本机安装](install.md) · [CLI](cli.md) · [MCP](mcp.md) · [共享环境](reference/extensions/environment.md) |
| 按意图找已有能力 | [能力检索](reference/extensions/discovery.md) · [按用途找文件](modules.md) · [技术速查](quick-reference.md) · [API](API.md) |
| 收到群里分享的包 | [安装、启停、换版与卸载](packages.md) · [插件执行与重开](reference/extensions/plugins.md) |
| 追溯选中的作品 | [运行记录](reference/rendering/run_record.md) · [工程锁](reference/extensions/lockfile.md) · [工程读回](reference/inspection/readback.md) |
| 提炼自己的做法 | [创作与复盘](architecture/implementation/CREATION.md) · [外部作者指南](authoring-plugins.md) · [声明格式](plugin-spec.md) · [数据契约](reference/extensions/contracts.md) |
| 看一个跨项目验证 | [反射与缓存](pilots/reflection.md) · [雨夜街道](pilots/reuse.md) · [硫酸纸与 Reion 迁移](pilots/managed-migration.md) · [Editorial Motion 离线试点](pilots/editorial-motion.md) |

只需要一个新场景时，可以直接运行[最小示例](../examples/01_minimal.py)。有现成公式时，可以先在普通 Python 中验证算法。
