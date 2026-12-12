# Install Blender 2D Kits for Codex or Claude Code

[简体中文](agent-plugins.zh-CN.md) · [Python scripts](install.md) · [Manual MCP setup](mcp.md)

The plugin bundles the Kit, an on-demand skill and seven local MCP tools. You can look up interfaces from any project without launching Blender. No extra Kit account is required.

Both clients read one marketplace and plugin manifest in `.claude-plugin/`. The [shared skill and MCP server](../agent/README.md) live in `agent/`. The skill points to [AGENTS.md](../AGENTS.md). Direct MCP connections receive that file as server instructions during initialization. Keep Kit instructions there. No additional client configuration is needed.

## 1. Choose your client

Check `git --version`, `node --version` and `python --version` in a terminal. On macOS try `python3 --version`. Use Node.js 18+, Python 3.13+ and a client with plugin support. Tested on Windows with Codex CLI 0.169.1 and Claude Code 2.1.318.

### Codex

Run in PowerShell or a terminal.

```sh
codex plugin marketplace add https://github.com/Pandluto/blender-2d-kits.git
codex plugin add blender2dkits@pandluto-kits
codex plugin list --marketplace pandluto-kits
```

Look for an installed, enabled plugin. If your desktop client shares the same local Codex configuration, restart it and check `pandluto-kits` in the Plugins Directory. If the CLI lacks the install command, install `blender2dkits` from that source after adding the marketplace.

### Claude Code

Run in PowerShell or a terminal. The default user scope makes the plugin available across projects.

```sh
claude plugin marketplace add https://github.com/Pandluto/blender-2d-kits.git
claude plugin install blender2dkits@pandluto-kits
claude mcp list
```

Alternatively, enter these commands one at a time inside Claude Code.

```text
/plugin marketplace add https://github.com/Pandluto/blender-2d-kits.git
/plugin install blender2dkits@pandluto-kits
/reload-plugins
```

In the Claude desktop app, use a local **Code** session. Regular chat connectors have separate settings. Check the connection with `/mcp`.

## 2. Check the connection in a new session

> Call the blender2dkits MCP tool show with {"ref":"compute.evaluate"}. Return only the signature. Do not run scripts or start Blender.

Expand the tool result and look for `compute.evaluate(fn, rgba, params, *, frame, frame_start, fps, precision)`. You can also ask the agent to search for `NumPy`.

## 3. Create a project

Install Blender 5.3 for scene creation and rendering. Use `doctor` to check the environment and follow the [first render guide](reference/rendering/render.md#first-use). Array computation outside Blender needs NumPy. Raster text needs [sharp and fonts](install.md).

The tools run locally. Both clients use `~/.blender2dkits` by default. Set the same `BLENDER2DKITS_HOME` to share installed [visual extension packs](channels.md) in another location. Keep scripts and outputs in your project. **The run tool executes local code.** Review the script, arguments and output paths before granting access. Inspecting a Blender project may also launch Blender.

## Troubleshooting

| Symptom | Try this |
| --- | --- |
| No plugin command | Update the client or choose [manual MCP setup](mcp.md). Use one integration per client. |
| Marketplace already added | Skip the first command. Check the identifier `blender2dkits@pandluto-kits`. |
| Plugin installed but tools unavailable | Restart the session. Check `codex mcp list` or `claude mcp list`. The client process needs Node and Python on its path. |
| Wrong Python version | Set `B2D_PYTHON` to the absolute path of your Python 3.13+ executable and restart the client. |
| Lookup works but rendering fails | Check Blender with `doctor`. Set `BLENDER` to the absolute executable path if needed. |

## Update or remove

Choose your client and restart the session afterwards.

| Client | Update in order | Uninstall |
| --- | --- | --- |
| Codex | `codex plugin marketplace upgrade pandluto-kits` then `codex plugin add blender2dkits@pandluto-kits` | `codex plugin remove blender2dkits@pandluto-kits` |
| Claude Code | `claude plugin marketplace update pandluto-kits` then `claude plugin update blender2dkits@pandluto-kits` | `claude plugin uninstall blender2dkits@pandluto-kits` |

To remove the marketplace after uninstalling, use `codex plugin marketplace remove pandluto-kits` or `claude plugin marketplace remove pandluto-kits`. Keep the shared Kit directory and your own project files.

Official references · [Codex plugin marketplaces](https://developers.openai.com/plugins/build/plugins) · [Claude Code plugins](https://code.claude.com/docs/en/discover-plugins)
