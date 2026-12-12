> Developer test commands require the separate development checkout.
> 涉及 `tests/` 或 `tools/run_all.py` 的命令仅适用于开发仓。

# 能力检索

先描述想完成的运算。对于“动态水面反射”，可以先找数组计算或重采样入口，再决定是否用现有手法。`interface` 与效果、图层、知识等类型使用同一目录。搜索不到合适成品时，仍能沿基础接口编写自定义算法。

```sh
python -B tools/b2d.py search "动态水面反射" --type interface --json
python -B tools/b2d.py show bake.run --json
python -B tools/b2d.py doc "kit/core#bake_run" --json
python -B tools/b2d.py search --status untrusted --json
python -B tools/b2d.py list --json
```

`search` 仅列 `ready`，默认每页五项。`--limit` 和 `--offset` 在过滤与排序之后生效。`--all` 与 `--status` 互斥。优先匹配完整引用、短 ID 或名称，再查说明、输入输出、关键词、运算与运行环境。默认搜索无结果时，`interfaces` 给出基础入口。`show` 可查包 ID、能力引用、无歧义的短名或显示名。遇到重名请改用完整引用。同一包的多个安装来源需先选定实际来源。

| 状态 | 含义 |
|---|---|
| `ready` | 静态检查可用，实际执行前仍要再次检查 |
| `disabled` | 本机已禁用 |
| `untrusted` | 代码或其依赖缺少与来源和当前内容匹配的授权 |
| `missing_dependency` | 缺依赖、依赖环、依赖版本不符或依赖不可用 |
| `incompatible_core` | 核心版本低于插件声明 |
| `conflict` | 安装来源有歧义或原选择已失效 |
| `broken_manifest` | 声明或文件树无效。无法生成能力条目的包也会在 `list` 报告 |
| `not_installed` | 仅见于本机缓存的目录快照 |

## 实现边界

`discovery.build_catalog` 从 `core_index.json`、本机插件目录和可选快照建立内存目录。调用方注入 `env.package_origins` 的来源映射、禁用清单、选定来源、用户授权与随附发行摘要。`load_registry_snapshots` 只读缓存目录下的 `registry.json` 和一级来源子目录内同名文件。离线没有快照时仍可查本机能力。`snapshot_time` 标记快照时间，`offline` 表示本次检索不联网。

目录不会导入插件。每次构建重新核对发布树摘要，安装变更后重新构建即可。目录对象仅在本进程内使用，外部调用者只应序列化查询结果。`read_doc` 在读取时再次核对文件位置，结果的 `content_trusted` 始终为 `false`。文档中的操作建议不构成执行授权。

测试命令为 `python -B -m unittest discover -s tests/discovery`。
