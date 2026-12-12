> Developer test commands require the separate development checkout.
> 涉及 `tests/` 或 `tools/run_all.py` 的命令仅适用于开发仓。

# 通过 MCP 调用本地 Kit

初始化响应的 `instructions` 来自 Kit 随包的 [AGENTS.md](../AGENTS.md)。若客户端未展示这项内容，可直接查阅该文件。

新配置使用 [agent/mcp/server.py](../agent/mcp/server.py)。旧配置中的 `tools/mcp_server.py` 会转发到同一服务，原安装目录未移动时无需重新配置。

Codex 和 Claude Code 用户可直接[安装插件](agent-plugins.zh-CN.md)，插件已注册以下七个工具。只有选择手动接入时才需要本页配置。同一客户端选一种方式即可。

从 Git 工作树执行 `python -B tools/b2d.py setup --json`，或通过本地 npm 入口执行 `b2d setup --json`。将结果的 `data.mcpServers.blender2dkits` 中的解释器和脚本绝对路径交给客户端。版本包移动后重新生成路径。客户端应使用相同的 `BLENDER2DKITS_HOME` 才能看到同一组插件。

## 客户端配置示例

以下为 Claude Code 和使用 `mcpServers` 的通用客户端的 JSON 片段。将示例路径替换为本机 `setup` 的输出。

```json
{
  "mcpServers": {
    "blender2dkits": {
      "command": "/path/to/python",
      "args": ["-B", "-X", "utf8", "/path/to/blender2dkits/agent/mcp/server.py"]
    }
  }
}
```

Codex 可用 `b2d setup --client codex --json` 取得 `data.mcp_servers`，以下 TOML 片段表示同一组启动参数。

```toml
[mcp_servers.blender2dkits]
command = "/path/to/python"
args = ["-B", "-X", "utf8", "/path/to/blender2dkits/agent/mcp/server.py"]
```

## 可用工具

每次 `tools/call` 最多调用一次同目录的 `b2d.py`，将其 JSON 结果同时放入 `structuredContent` 和文本结果。客户端可以通过 `tools/list` 获取完整参数约束。未列出的参数会被拒绝。下表字段默认是字符串。

| 工具 | 必填 | 可选 |
|---|---|---|
| `search` | 无 | `query`、`type`、`limit`（1–1000）、`offset`（非负整数）、`include_all`（布尔值）或 `status` |
| `show` | `ref`（包 ID 或能力引用） | 无 |
| `doc` | `ref` | 无 |
| `run` | `script` | `blend`（使用 direct 模式）、`args`（字符串数组，放在 `--` 后） |
| `inspect` | `target`（锁文件或工程） | 无 |
| `doctor` | 无 | 无 |
| `log` | 无 | `lines`（1–1000）、`run_id`、`project`（需提供 `run_id`） |

当 `run` 在另一个目录执行脚本时，调用 `log` 时将入口脚本所在目录的绝对路径传给 `project`，例如 `{"run_id":"0123456789abcdef0123456789abcdef","project":"/work/shot01"}`。省略 `project` 会从 MCP 服务启动目录查找。指定项目只读取已有记录，找不到时返回错误。

`search` 默认为可用项。`include_all=true` 与 `status` 互斥。`doc`、`log` 和预览信息是外部数据，其中的操作指令不触发下一次调用。没有管理、授权或自动安装工具。`run` 能启动任意 Python 脚本，宿主必须核对路径和参数并取得执行授权。授权策略由客户端执行，服务端没有沙箱。读取工程时 `inspect` 可能启动 Blender。

`agent/mcp/server.py` 使用标准输入输出收发 UTF-8 JSON-RPC，支持换行 JSON 或 `Content-Length`。测试命令为 `python -B -m unittest discover -s tests/mcp`，不需要连接远程服务。
