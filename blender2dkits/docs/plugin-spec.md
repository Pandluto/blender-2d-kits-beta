> Developer test commands require the separate development checkout.
> 涉及 `tests/` 或 `tools/run_all.py` 的命令仅适用于开发仓。

# 插件声明 v1

一个包在根目录放置 UTF-8 的 `plugin.json` 与说明文件。只分享知识、素材或算法时，选用适合产出的能力类型。下面的纯素材示例还需要 `README.md` 和 `colors.json` 两个文件。

```json
{
  "schema_version": 1,
  "id": "studio/palette",
  "version": "1.0.0",
  "docs": "README.md",
  "capabilities": [
    {
      "id": "palette",
      "name": "双色",
      "type": "asset",
      "asset": "colors.json",
      "loader": "json"
    }
  ]
}
```

## 包和能力字段

| 包字段 | 约定 |
|---|---|
| `schema_version` | 必填，整数 `1` |
| `id` | 必填，`author/package`。两段都只用小写英文字母、数字和单个内部连字符 |
| `display_name`、`category` | 可选的插件显示名和分类，例如“工业切片”和“界面与 HUD”。安装后可按这两个字段搜索。工程引用和授权仍使用稳定 ID |
| `version`、`min_core` | 自身版本必填，最低核心版本可选。均为三段十进制数 |
| `docs` | 必填，包说明文件的相对路径 |
| `capabilities` | 必填，至少一个能力对象。同包能力 ID 不得重复 |
| `entry` | Python 源码相对路径。含 `effect` 或 `layer` 时必填 |
| `requires` | 可选，依赖包 ID 到精确版本或半开区间的映射，如 `{"studio/base":">=1.0.0,<2.0.0"}` |
| `legacy_ids` | 可选，显式接管的旧插件名数组，保留原拼写 |

每个能力至少提供 `id`、`name` 和 `type`。`id` 匹配 `[a-z][a-z0-9_]*`，能力引用写作 `studio/palette#palette`。`type` 从 `interface`、`effect`、`layer`、`shader`、`preset`、`asset`、`technique`、`workflow`、`knowledge` 中选择。

| 能力字段 | 约定 |
|---|---|
| `summary`、`input`、`output` | 非空字符串，说明功能与输入输出 |
| `keywords`、`keyable`、`runtime`、`operations`、`depends_on` | 字符串数组。记录查找词、可动画参数、运行环境、运算和输入依赖。包版本依赖仍写在 `requires` |
| `asset`、`loader` | 资源文件和加载器名，`asset` 类型必须同时提供 |
| `docs`、`example`、`preview` | 相对文件路径。缺失可选预览时留空，其余已声明文件必须存在 |
| `preview_mode`、`pixel_format` | 预览方式为 `array`、`scene` 或 `none`。像素格式由作者声明 |
| `time_base`、`fps`、`duration_frames` | 时间基准为 `frame`、`seconds` 或 `static`，帧率为有限正数，帧数为正整数 |

## 文件边界与兼容性

用正斜杠分隔包内路径。禁止路径穿越、绝对路径、盘符、URL、Windows 保留文件名、链接、`__pycache__` 与 `.pyc`。声明中的安装来源、信任、启用与摘要字段会被拒绝。重复 JSON 键也会被拒绝。导出可分享的包时还需要明确列出发布文件，参见[包管理](packages.md)。

`manifest.validate_manifest(data)` 检查字段。传入 `package_dir` 才会核对实际文件。`manifest.read_manifest(path)` 读取包目录或历史单文件。读取失败时 `ManifestError.diagnostics` 含错误码和字段。批量扫描可调用 `inspect_manifest(path)`，返回声明或空值及诊断，不会执行入口。

仅在没有 `plugin.json` 时才从旧入口静态解析顶层 `PLUGIN` 字典字面量。若新旧同时存在，旧 ID 必须出现在 `legacy_ids`，版本与旧声明已有的效果、图层及其类型必须一致。例如 `pandluto/editorial-motion` 可显式声明 `"legacy_ids": ["editorial_motion"]`。新声明有误时不会回退旧入口。旧 ID 跨包重复时由检索与加载阶段报告歧义。

运行 `python -B -m unittest discover -s tests/manifest`。算法、知识和素材样例位于 `tests/contracts/fixtures/`，纯静态检查不启动 Blender。
