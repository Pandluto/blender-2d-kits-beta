# 安装

**在 Codex 或 Claude Code 对话里使用**，从[安装 Agent 插件](agent-plugins.zh-CN.md)开始。下文适合直接运行 Python 脚本或从源码开发。只使用插件时可以跳过克隆和 `sys.path` 设置。

这份文档讲怎么在 Windows 和 macOS 上把 Blender 2D Kits for Agent 跑起来。许可证是 GPL-3.0-or-later，全文见仓库根目录的 `LICENSE`。

## 需要什么

先按任务选择环境。安装方式和可用能力见[架构总览](../ARCHITECTURE.md)和[当前实现](architecture/CURRENT.md)。

| 想做什么 | 需要什么 | 从哪里开始 |
|---|---|---|
| 查询接口、检查插件、生成 MCP 配置 | Python 3.13+，无需 Blender 或 NumPy | [Agent 命令行](#agent-命令行和共享插件目录开发版) |
| 单独试算自创公式 | 普通 Python 3.13+ 和 NumPy，无需 `bpy` | [先算一帧](reference/procedural/compute.md) |
| 从本地 npm 包启动 | Node.js、npm 和 Python 3.13+，运行镜头另需 Blender | [本地 npm 包](#本地-npm-包) |
| 创建图层、接入 `bake.run`、保存工程或渲染 | Blender 5.3，内含 Python 和 NumPy。模糊校正表只在 5.3.0 上测过 | 第 2 节和[渲染自测](reference/rendering/render.md#first-use) |
| 贴图文字、墨迹对齐、按帧换字 | 默认 `engine="raster"` 需要 Node.js、sharp 和本机字体。原生文字 `engine="native"` 可省去 Node.js 和 sharp | 第 3、4 节 |

工具包不分发字体。

## 1. 放好代码

如果已有本地压缩包，可以直接走[离线安装](#本地-npm-包)。从 Git 获取源码时，将检出目录命名为 `blender2dkits`，让 Python 能按包名导入。

```
git clone --branch main https://github.com/Pandluto/blender-2d-kits-beta.git kit-beta
cd kit-beta
```

下面把 `blender2dkits` 的上一级文件夹叫"父目录"。例如克隆到 `D:\work\blender2dkits`，父目录就是 `D:\work`。

## 2. 让 Blender 找到它

有两种办法，推荐第一种。

### 推荐：脚本里加 `sys.path`

用 `--factory-startup` 后台跑 Blender：

```
blender -b --factory-startup --python-exit-code 1 --python 你的脚本.py
```

`--factory-startup` 不读用户目录，所以 Blender 看不到用户的 `scripts/modules`。脚本第一行把父目录加进 `sys.path`：

```python
import sys
sys.path.insert(0, r"D:\work")        # 包含 blender2dkits/ 的那个文件夹
from blender2dkits import core
```

为什么推荐它：结果可复现（不受用户插件和偏好影响），不动 Blender 的安装和用户目录，换机器只改一行路径。仓库里的 `examples/` 和大部分测试就是这么写的：它们按文件位置往上找父目录，不用你改。

### 备选：放进 Blender 的 `scripts/modules`

把 `blender2dkits` 文件夹复制或做符号链接到下面的位置，之后脚本里直接 `import blender2dkits`：

- Windows：`%APPDATA%\Blender Foundation\Blender\5.3\scripts\modules\`
- macOS：`~/Library/Application Support/Blender/5.3/scripts/modules/`

这时不能带 `--factory-startup`，否则又读不到了。代价是用户的插件和偏好也会被加载，结果可能受它们影响。

## 3. 贴图文字：Node 和 sharp

先装 Node.js。sharp 0.34 要求 Node 18.17 或更新。Windows 到 nodejs.org 下载，macOS 可以用 `brew install node`。

再把 sharp 装到 `~/.blender2dkits`（Windows 是 `C:\Users\你\.blender2dkits`）：

```
mkdir ~/.blender2dkits
cd ~/.blender2dkits
npm install --save-exact sharp@0.34.5
```

工具包测过的是 0.34.5。别的版本代码里没有写死限制，但没测过。

工具包怎么找它们：

- **Node**：先看环境变量 `BLENDER2DKITS_NODE`（node 可执行文件的完整路径），再看 PATH 里的 `node`，再试 `C:/Program Files/nodejs/node.exe`、`/opt/homebrew/bin/node`、`/usr/local/bin/node`。都没有就报错，提示设置 `BLENDER2DKITS_NODE`。
- **sharp**：按下面的顺序找，用第一个存在的（文件夹会原样传给 `require()`）：
  1. 环境变量 `SHARP_MODULE`（显式覆盖，设了就只看它）；
  2. 环境变量 `BLENDER2DKITS_SHARP`（同样是已装好的 `node_modules/sharp` 文件夹，设了就只看它）；
  3. `<BLENDER2DKITS_HOME>/node_modules/sharp`（`BLENDER2DKITS_HOME` 默认 `~/.blender2dkits`，也可用同名环境变量改）；
  4. 仓库的父目录里的 `node_modules/sharp`（就是包含 `blender2dkits/` 的那个文件夹）；
  5. 全局 npm 目录（`npm install -g sharp` 装的，或 `npm root -g` 指出的位置）。

  都找不到会报错，列出找过的位置，提示怎么装或设置 `BLENDER2DKITS_SHARP`。工具包不再带任何机器上的默认路径。

已经渲过的文字 PNG 带缓存（按全部输入的哈希），缓存还在时重渲不需要 Node 和 sharp。

### macOS 的字体后端

macOS 上 pango 默认用 CoreText，它会忽略我们给的字体配置，选系统字体。所以工具包在 macOS 上自动设置 `PANGOCAIRO_BACKEND=fc`（只在你没设过的时候），让两个系统都从同样的字体文件里取字。你不用自己设。

## 4. 字体

工具包**不带字体**。它按下面的顺序找字体文件：

1. 环境变量 `BLENDER2DKITS_FONT_DIRS` 里的文件夹，用分号 `;` 分隔（macOS 上也是分号）；
2. 系统字体文件夹（没有别的默认目录，也没有随仓库发的字体）：Windows 是 `C:\Windows\Fonts` 和 `%LOCALAPPDATA%\Microsoft\Windows\Fonts`；macOS 是 `~/Library/Fonts`、`/Library/Fonts`、`/System/Library/Fonts`、`/System/Library/Fonts/Supplemental`，也包括 `~/.fonts` 和 `/usr/share/fonts`。

`font=` 可以写文件名（`"segoeui.ttf"`、`"Helvetica.ttc"`）、绝对路径，或者内置的几个别名。别名对应的是具体的文件名，只有文件真的在上面的文件夹里才找得到：`Segoe UI`、`Times New Roman`、`Microsoft YaHei` 这几个在 Windows 上自带；`Barlow`、`DINish`、`IBM Plex Mono` 不是系统字体，需要你自己准备字体文件，放进某个文件夹，再用 `BLENDER2DKITS_FONT_DIRS` 指过去。macOS 上请直接写文件名或绝对路径。

找不到字体会报 `font ... not found`，并列出找过的文件夹。

想借别的软件里的字体，把它的字体文件夹加进去即可：

```
# Windows（PowerShell）
$env:BLENDER2DKITS_FONT_DIRS = "D:\SomeApp\fonts;D:\more\fonts"
# macOS
export BLENDER2DKITS_FONT_DIRS="/Applications/SomeApp/fonts;/Users/你/more-fonts"   # 分隔符是分号，不是冒号
```

字体的授权由你自己负责，工具包不分发任何字体。

## 5. 跑示例

在仓库根目录（`blender2dkits/` 里面）执行：

```
blender -b --factory-startup --python-exit-code 1 --python examples/01_minimal.py
blender -b --factory-startup --python-exit-code 1 --python examples/02_motion.py
blender -b --factory-startup --python-exit-code 1 --python examples/03_parallax.py
```

`blender` 要换成 Blender 可执行文件的完整路径，除非它已经在 PATH 里（Windows 通常是 `blender.exe` 所在的安装目录，macOS 是 `/Applications/Blender.app/Contents/MacOS/Blender`）。

每个例子最后打印 PASS 或 FAIL，失败时退出码不是 0。渲出的 PNG 在 `examples/out/` 下。例 01 和 03 不用文字，不需要 Node。例 02 有文字，需要第 3 节的 sharp，字体用的是 Windows 的 `Segoe UI Bold` 或 macOS 的 `Helvetica.ttc`。示例怎么一步步读，见 `docs/creation-guide.md`。

## 6. 验证安装

运行上节的 `examples/01_minimal.py` 查看结果。完整回归套件保留在开发仓。

## Agent 命令行和共享插件目录（开发版）

从名为 `blender2dkits` 的 Git 工作树根目录运行以下命令。静态查询使用 Python 3.13 或更高版本，无需安装 bpy。进入渲染阶段再按上文准备 Blender。

```sh
python -B tools/install_home.py
python -B tools/b2d.py doctor --json
python -B tools/b2d.py search "反射" --type interface --json
python -B tools/b2d.py setup --json
```

`doctor` 可用于检查环境。它不会渲染测试图。配置完成后，首次运行自己已审阅的脚本可用 `python -B tools/b2d.py run ./scene.py --direct --json`。检查本次运行目录中的日志和输出，另用实际工程验证渲染结果。脚本可以执行任意 Python，只运行自己明确授权的代码。

### 本地 npm 包

从源码导出时，在仓库根执行 `npm pack --offline --ignore-scripts`。收到可信的压缩包后，在目标项目目录执行以下命令，把第一行的路径替换为实际文件路径。

```sh
npm install --offline --ignore-scripts --no-save /path/to/blender2dkits-0.1.0.tgz
node node_modules/blender2dkits/bin/b2d.cjs --version
node node_modules/blender2dkits/bin/b2d.cjs show compute.evaluate
```

npm 在 `node_modules/.bin` 生成 `b2d` 启动器。若项目终端没有将它加到 PATH，可用上面的 `node node_modules/blender2dkits/bin/b2d.cjs` 代替文档里的 `b2d`。包内含[当前架构](../ARCHITECTURE.md)、[使用指南](README.md)、本地示例和旧 `kits` 兼容入口。开发版未发布到 npm。

如需固定解释器，把 `B2D_PYTHON` 设为 Python 可执行文件的路径，不带参数。否则启动器先检查 `BLENDER` 或 `BLENDER_EXE` 指定的 Blender 安装下的 Python，再检查系统解释器。启动器按原样传递参数，没有自动更新或下载步骤。使用 Git 的用户可自行拉取已审阅的版本，使用 npm 的用户可替换本地版本包。

### 初次启用和升级

机器上的多个项目和 Agent 默认共用 `~/.blender2dkits/`。设置 `BLENDER2DKITS_HOME` 可切换到独立目录。请将它放在安装目录之外。初始化可重复执行，不会恢复已删除的扩展、清除个人修改或重新启用已禁用的包。默认目录、来源及授权见[环境说明](reference/extensions/environment.md)。

首次出片前，在显卡空闲时从项目根运行 `python node_modules/blender2dkits/tools/farm.py selftest`。自测报告位于 `<BLENDER2DKITS_HOME>/benchmarks/RENDER_SELFTEST.md`。从旧版辉光场景升级后需[重新自测](reference/rendering/render.md#first-use)，安装目录可以保持只读。

开发版 npm 核心和 Python wheel 不含七个频道插件的实现，按需[安装频道 ZIP](channels.md)。使用旧入口前也需要授权并启用对应插件。

当前仓库没有默认随附扩展。支持随附包的发行版须同时提供 `bundled_extensions/<author>/<package>/` 的完整发布目录和根目录下的 `bundled-digests.json`。清单用 `contracts.trust_key(id, "bundled:发行来源")` 作键，值为发布内容摘要。初始化先在私有临时目录校验清单与实际文件，再逐包调用受管安装。用户已有同名包时保留个人版本。安装失败后可修正发行包再重试。升级如撤回该摘要，原随附代码不再自动获得执行许可。

接入方式见 [MCP](mcp.md)。
