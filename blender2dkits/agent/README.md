# Agent 接入层

[AGENTS.md](../AGENTS.md) 是 Kit 唯一的操作规则。安装插件、直接连接 MCP 和在源码目录中使用 Kit 时都以它为准。

| 入口 | 职责 |
|---|---|
| [共享技能](skills/blender2dkits/SKILL.md) | 让客户端发现 Kit，按技能文件的位置读取根目录规则。 |
| [MCP 服务](mcp/server.py) | 初始化时返回同一份规则。七个工具通过 [b2d CLI](../tools/b2d.py) 查询和执行。 |
| [安装清单](../.claude-plugin/plugin.json) | 向 Codex 和 Claude Code 声明技能目录与启动命令。 |
| [旧配置入口](../tools/mcp_server.py) | 兼容早期手动配置的脚本路径，转交新服务处理。 |

## 接入其他客户端

支持标准输入输出 MCP 的客户端可以从 Kit 目录运行 `python tools/b2d.py setup --json`，使用返回的绝对路径。核对 `show` 对 `compute.evaluate` 返回的函数签名即可验证连接，无需启动 Blender。详见[手动配置](../docs/mcp.md)。

如果客户端支持技能目录，可让它读取 `agent/skills/`。需要专用安装格式时，在客户端清单中指向共享入口，避免在 [src/](../src/README.md) 中加入客户端判断。
