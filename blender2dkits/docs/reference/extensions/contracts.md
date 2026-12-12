> Developer test commands require the separate development checkout.
> 涉及 `tests/` 或 `tools/run_all.py` 的命令仅适用于开发仓。

# 核心数据契约（开发版）

`blender2dkits.contracts` 只使用 Python 标准库。`to_plain_dict` 递归展开数据类、元组和字符串枚举，输出可以交给 JSON 编码器的字典、数组和标量。当前字段与错误码见[数据类型定义](../../../src/extensions/contracts.py)。Kit 在 `PluginConfig.installed_digests` 保存受管安装时的发布摘要，以便更新或移除前检测本地改动。

| 类型 | 用法 |
|---|---|
| `PluginIdentity`、`CapabilityRef` | 区分安装身份与脚本使用的稳定能力引用 |
| `Manifest`、`Capability` | 静态读取声明，定义见[插件规范](../../plugin-spec.md) |
| `SearchHit`、`CapabilityStatus`、`CapabilityType` | [能力检索](discovery.md)的结果与过滤条件 |
| `EnvironmentPaths`、`PluginConfig` | 本机目录、启用状态、来源与执行许可 |
| `RecordedPlugin`、`ProjectRecord` | [工程锁](lockfile.md)及场景的历史输入 |
| `Diagnostic`、`CommandResult`、`ERROR_CODES` | 命令的诊断、结果及进程退出码 |

## 身份与版本

`parse_plugin_id("studio/ink")` 返回作者和包名。`parse_capability_ref("studio/ink#brush")` 返回结构化引用，其 `.ref` 是完整名称。历史 ID 由 `parse_legacy_id` 保留原值。`match_version_spec` 支持精确版本和半开区间，如 `>=1.2.0,<2.0.0`。组件按数值比较。

`trust_key("studio/ink", "zip:example")` 返回 `["studio/ink","zip:example"]` 这一紧凑 JSON 字符串。受管安装登记的来源可以区分两份内容相同的包。`installed_digests` 用来核对安装后是否变化，`trusted_digests` 用来核对特定来源的执行授权。用户禁用选择独立保存。工程锁和插件声明都不能授予执行权限。

## 文件摘要

`compute_package_digest(Path(...))` 接受发布目录或旧式独立 Python 文件。路径采用 NFC 规范化的 UTF-8 相对文件名，以正斜杠分隔，按字节排序。每个文件依次写入 8 字节大端路径长度、路径字节、文件内容的 SHA-256 原始摘要。把整个序列再做 SHA-256 并加 `sha256:` 前缀。时间戳不参与计算。没有指向其他文件的链接，且不能存在规范化或大小写折叠后的重名项。排除 `__pycache__` 与 `.pyc`。

使用 `python -B -m unittest discover -s tests/contracts` 验证固定摘要、错误码、版本与序列化。`tests/contracts/fixtures/` 包含静态示例和多来源记录，供其他模块共享。
