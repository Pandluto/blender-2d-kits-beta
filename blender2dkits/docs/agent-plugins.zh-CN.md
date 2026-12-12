# 把 Blender 2D Kits 装进 Codex 或 Claude Code

[English](agent-plugins.md) · [直接用 Python](install.md) · [手动配置 MCP](mcp.md)

在自己的项目里就能查接口、看说明、运行 Blender 脚本。插件包含 Kit、一个按需加载的技能和七个本地 MCP 工具。第一次验证只查函数签名，不启动 Blender，不需要模型密钥或额外的 Kit 账号。

两个客户端共用 `.claude-plugin/` 里的市场和插件清单，操作规则只维护在 [AGENTS.md](../AGENTS.md)。[共享技能和 MCP 服务](../agent/README.md) 位于 `agent/`。技能指向这份文件，直接接入 MCP 时服务也会在初始化时返回同一份内容。无需在自己的工程里复制规则。

## 1. 选一个客户端

在能运行客户端命令的终端，确认 `git --version`、`node --version` 和 `python --version` 可用。macOS 可用 `python3 --version`。准备 Node.js 18+、Python 3.13+。客户端需要支持 `plugin` 命令。Windows 验证环境为 Codex CLI 0.169.1 和 Claude Code 2.1.318。

### Codex

在 PowerShell 或终端执行。

```sh
codex plugin marketplace add https://github.com/Pandluto/blender-2d-kits.git
codex plugin add blender2dkits@pandluto-kits
codex plugin list --marketplace pandluto-kits
```

列表中应看到 `blender2dkits` 已安装并启用。桌面端使用相同的本地 Codex 配置时，重启应用，在插件目录中选 `pandluto-kits`，检查 `blender2dkits` 已启用。若当前版本没有 CLI 安装命令，可在添加市场后从插件目录安装。

### Claude Code

在 PowerShell 或终端执行。默认安装到当前用户，其他项目也可使用。

```sh
claude plugin marketplace add https://github.com/Pandluto/blender-2d-kits.git
claude plugin install blender2dkits@pandluto-kits
claude mcp list
```

若已在 Claude Code 会话内，可改为逐条输入以下命令。

```text
/plugin marketplace add https://github.com/Pandluto/blender-2d-kits.git
/plugin install blender2dkits@pandluto-kits
/reload-plugins
```

在 Claude 桌面应用里请进入 **Code** 的本地会话。普通聊天的连接器设置是独立入口。使用 `/mcp` 查看连接状态。

## 2. 在新会话里验证

> 请实际调用 blender2dkits 的 show 工具，传入 {"ref":"compute.evaluate"}。只显示签名，不要运行脚本或打开 Blender。

展开工具调用，确认返回 `compute.evaluate(fn, rgba, params, *, frame, frame_start, fps, precision)`。还可以让它用 `search` 查询 `NumPy`。若只能看到插件名，先检查下面的连接问题。

## 3. 准备创作

进入建场或渲染阶段再安装 Blender 5.3。先用 `doctor` 检查环境，参考[首次渲染自测](reference/rendering/render.md#first-use)。使用普通 Python 直接算图需要 NumPy。使用贴图文字还需要 [sharp 和字体](install.md)。

插件用本地进程运行，给两个客户端设置相同的 `BLENDER2DKITS_HOME` 可共享已装的[画面扩展包](channels.md)，默认目录为 `~/.blender2dkits`。创作脚本和输出存放在自己的项目中。**`run` 会执行本机代码**，授权前核对脚本、参数和输出路径。`inspect` 读取工程时也可能启动 Blender。

## 故障排查

| 现象 | 处理 |
| --- | --- |
| 找不到 `plugin` 命令 | 更新对应客户端，或选择[手动 MCP 接入](mcp.md)。同一个客户端只需一种接入方式。 |
| 市场已存在 | 跳过添加市场，直接安装。检查拼写为 `blender2dkits@pandluto-kits`。 |
| 已安装但没工具 | 重开会话。用 `codex mcp list` 或 `claude mcp list` 查状态。确认客户端进程能找到 Node 和 Python。 |
| Python 版本不对 | 将环境变量 `B2D_PYTHON` 设为 Python 3.13+ 可执行文件的绝对路径，重启客户端。 |
| 查接口成功但无法渲染 | 让 `doctor` 检查 Blender。必要时设置 `BLENDER` 为 Blender 可执行文件的绝对路径。 |

## 更新和卸载

只运行对应客户端的一行命令组。完成后重开会话。

| 客户端 | 更新，依次执行 | 卸载插件 |
| --- | --- | --- |
| Codex | `codex plugin marketplace upgrade pandluto-kits`，再运行 `codex plugin add blender2dkits@pandluto-kits` | `codex plugin remove blender2dkits@pandluto-kits` |
| Claude Code | `claude plugin marketplace update pandluto-kits`，再运行 `claude plugin update blender2dkits@pandluto-kits` | `claude plugin uninstall blender2dkits@pandluto-kits` |

若不再需要市场，卸载后可运行 `codex plugin marketplace remove pandluto-kits` 或 `claude plugin marketplace remove pandluto-kits`。保留共享的 Kit 目录和自己的工程文件。

官方参考 · [Codex 插件与市场](https://developers.openai.com/plugins/build/plugins) · [Claude Code 插件](https://code.claude.com/docs/en/discover-plugins)
