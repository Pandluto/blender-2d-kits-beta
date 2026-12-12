# 把自己的算法做成可离线分享的插件

从[最小模板](../templates/minimal-plugin/)复制一份，先用原 ID 跑通。模板用同一张山景图对比原色和去色后的结果。另一位作者只要拿到 ZIP，便可在自己的两个项目里分别调整去色量。全过程不需要账号、远程目录、原项目或场景渲染。

![左图为输入，右图为去色 75% 的示意](../templates/minimal-plugin/preview.svg)

## 1. 挑一个能独立验证的做法

可以先写自己的算法、改造已有计算，或把几种能力组合起来。把初始参数、改变一个参数后应出现的差异、应保持不变的部分和一个失败案例写进说明。模板选择了三个判据。去色量为 0 时保持原色，1 时三个颜色通道相等，透明度始终不变。靠红绿区分状态的图表是反例。

| 要验证的内容 | 从哪里开始 |
|---|---|
| 数学公式、色域、透明度 | [compute.evaluate](reference/procedural/compute.md) 在普通 Python 中给函数传一帧副本和时间上下文。选 `precision="float32"` 检查中间数值，选 `"rgba8"` 对照 8 位输出。 |
| 已注册的整帧算法 | [bake.run](reference/procedural/bake.md) 在 Blender 内直接计算数组。它会量化到 8 位再返回 float32。没有上游图片的程序化图层可用 `bake.bake_layer`。 |
| 图层位置、效果顺序和参数动画 | 用 [core.image_layer](reference/composition/core.md) 放入图像或数组，在 [fx](reference/effects_2d/fx.md) 效果栈上打关键帧。需要合成器时用 [primitives](reference/procedural/primitives.md) 处理预乘与像素坐标。 |
| 完整工程 | 用 `b2d run shot.py` 走[正式渲染路径](reference/rendering/render.md)。保留运行编号、作品和工程，按[创作交接说明](architecture/implementation/CREATION.md)记录可复用的部分和分享授权。 |

## 2. 改模板

[plugin.json](../templates/minimal-plugin/plugin.json) 给静态检索使用，[README.md](../templates/minimal-plugin/README.md) 讲用法和限制，[pack-files.txt](../templates/minimal-plugin/pack-files.txt) 决定实际交付的文件。改成自己的包时，把 `example/minimal-plugin` 换成自己的 `作者/包名`，同步修改示例中的完整引用。两段使用小写英文字母、数字和内部连字符。能力 ID 如 `fade_color` 只用小写字母、数字、下划线，并以字母开头。包版本写三段数字。声明和文件路径规则见[插件规范](plugin-spec.md)。

### 写一个效果

[effect.py](../templates/minimal-plugin/effect.py) 的 `fade_color(image, params, ctx)` 接收首行在上的 H × W × 4 非预乘 sRGB 浮点数组，返回同形状副本。用 `primitives.luma_weights()` 取 Rec.709 权重，按 `amount` 插值。只写 RGB，保留 Alpha。直接复用这个函数时，输入范围为 0…1。按时间变化的算法可以读取 `ctx.frame`，帧率和起始帧需要显式给定。

入口 [__init__.py](../templates/minimal-plugin/__init__.py) 在 `register()` 中调用 `plugins.register_effect`。它采用 `fx.register` 的参数并记录归属。加载器调用一次注册函数，为局部名补上包 ID。以下代码就是一个完整的入口。

```python
from blender2dkits import fx, plugins
from .effect import fade_color

def register():
    parameter = fx.Param("amount", .75, "", (0., 1.), "Fraction removed", keyable=True)
    plugins.register_effect("fade_color", "bake", [parameter],
                            frame_dependent=False, version=1)(fade_color)
```

`fx.Param` 依次给出名称、默认值、单位、范围、用途。可动画参数也写入声明的 `keyable`。模板的计算只依赖图像和参数，随帧变化的参数仍可打关键帧。读帧号时把 `frame_dependent` 设为真。外部数据或辅助函数改变时提升注册的缓存版本，重新发包时同时更新 `plugin.json` 的版本。每个直接依赖都在 `requires` 中声明，如 `{"studio/base":">=1.0.0,<2.0.0"}`。

### 接图层、做动画

装好并授权后，在 Blender 脚本中使用完整能力名。下面创建 24 帧场景和一个可编辑的效果栈，不调用渲染。

```python
import os, sys
sys.path.insert(0, os.environ["BL_LAB_ROOT"])
from blender2dkits import core, fx, plugins

scene = core.new_scene("Fade", 1, 24, width=320, height=180, fps=24)
plugins.activate("example/minimal-plugin")
effect = fx.make("example/minimal-plugin#fade_color", amount=0.)
layer = core.color_layer("Sky", (0, 0, 320, 180), "#28345d", effects=[effect])
handle = fx.of(layer)[0]
handle.key("amount", 0., 1, curve="linear")
handle.key("amount", 1., 24)
```

若要把图层本身也供别人调用，在入口顶层添加下面的函数，同时往 `capabilities` 数组加入 `{"id":"swatch","name":"色块","type":"layer"}`。函数名与能力 ID 一致。矩形单位为像素，原点在左上方，+y 向下。

```python
from blender2dkits import core, plugins

@plugins.layer(kind="swatch")
def swatch(name, rect, color, z=1):
    return core.color_layer(name, rect, color, z=z)
```

在调用方取回 `package = plugins.activate("example/minimal-plugin")`，再用 `sys.modules[package.module].swatch("Sea", (0, 120, 320, 60), "#236f8a")`。加载器决定 Python 模块名。带斜杠的包 ID 仅用于插件接口。

### 只分享资料或素材

放入 `plugin.json`、`README.md`、`pack-files.txt` 就能分享手法说明。省略 `entry`，清单中列出说明文件。以下是完整的知识包声明。

```json
{
  "schema_version": 1,
  "id": "example/color-notes",
  "version": "1.0.0",
  "docs": "README.md",
  "capabilities": [
    {"id": "color_contrast", "name": "配色反例", "type": "knowledge"}
  ]
}
```

纯资源包可把能力改为 `{"id":"palette","name":"落日色板","type":"asset","asset":"colors.json","loader":"json"}`，把 `["#ffcc64","#28345d"]` 存入 `colors.json`，并把文件加入选择清单。说明色彩空间、加载方式、来源和可分享范围。这两类包可以直接用 `doc` 阅读，无需激活 Python。

## 3. 作者自测并导出

下面的 PowerShell 命令从名为 `blender2dkits` 的 Kit 根目录运行，使用 Python 3.13、NumPy 和 Blender 5.3。已安装命令行入口时可用 `b2d` 代替 `python -B -X utf8 $cli`。在新终端中演练，仅本进程使用临时 HOME。自动查找 Blender 失败时，将 `BLENDER` 环境变量指向本机可执行文件。

```powershell
$kit = (Get-Location).Path
$cli = Join-Path $kit 'tools/b2d.py'
$env:BL_LAB_ROOT = Split-Path -Parent $kit
$env:BLENDER2DKITS_PLUGIN_PATH = ''
$demo = Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $demo | Out-Null
$env:BLENDER2DKITS_HOME = Join-Path $demo 'author-home'
$source = Join-Path $demo 'minimal-plugin'
Copy-Item -LiteralPath 'templates/minimal-plugin' -Destination $source -Recurse
python -B -m unittest discover -s "$source/tests" -v
$zip = Join-Path $demo 'minimal-plugin-1.0.0.zip'
python -B -X utf8 $cli pack $source --output $zip --dry-run
```

单测 静态读取声明，检查可动画参数，覆盖边界、半透明、透明像素和越界输入。自己写测试时保留一个可手算的小数组。预览两侧用同一底图、同一时刻与同一裁切。模板的 SVG 是手写示意，实际数组对照由 [basic.py](../templates/minimal-plugin/examples/basic.py) 写出。发布前核对预览与算法的参数是否一致。

核对预检列出的入口、说明、资源、测试和示例。每行一个相对文件名，使用正斜杠，大小写要与声明一致。打包自动包含 `plugin.json`，不带走选择清单、未列出的草稿或运行目录。只打包有权分享的文件。确认后执行。

```powershell
python -B -X utf8 $cli pack $source --output $zip
```

只交付 ZIP，可另行告诉接收者预期的版本和摘要。若要演练更新，在作者副本中把版本改成 `1.0.1`，再导出到新文件 `$demo/minimal-plugin-1.0.1.zip`。保留原 ZIP 以便回退。

## 4. 接收者断网验包

在同一终端切换到另一个空 HOME。换机器时只需设定自己的 `$cli`、工作目录 `$demo` 和收到的 `$zip` 路径。下面的步骤不再读取作者副本。

```powershell
$env:BLENDER2DKITS_HOME = Join-Path $demo 'receiver-home'
$id = 'example/minimal-plugin'
python -B -X utf8 $cli install $zip --dry-run
$receipt = python -B -X utf8 $cli install $zip --json | ConvertFrom-Json
if (-not $receipt.ok) { throw $receipt.summary }
python -B -X utf8 $cli list
python -B -X utf8 $cli show $id
python -B -X utf8 $cli doc $id
python -B -X utf8 $cli search fade_color --all
```

含代码的新包初始禁用且未授权。先核对作者、入口源码、示例、依赖和摘要。收件标识只区分本机来源。摘要只用于确认文件内容。两者都不能证明作者身份。插件和示例脚本会以运行进程的权限执行，说明文档本身不授予权限。只有在确认允许执行这份代码时才运行以下命令。每个可执行依赖都要单独确认。

```powershell
python -B -X utf8 $cli trust $id --source $receipt.data.origin_id --digest $receipt.data.digest
python -B -X utf8 $cli enable $id
python -B -X utf8 $cli search fade_color
python -B -X utf8 $cli show "example/minimal-plugin#fade_color"
```

`search` 默认只查可用能力。用 `list` 查看本地来源和受管状态，用 `search --all` 排查禁用、缺依赖、同名冲突等情况。检查 `show` 的版本、能力名、授权和启用状态，就能核实静态目录。实际注册与声明的对应关系在激活时检查。查询和查看文档都不需要执行包入口。

## 5. 跨项目复用并查回结果

只复制已检查的示例脚本，两个项目使用同一份安装。`b2d run` 会拒绝直接运行受管安装目录里的脚本，以免运行记录改变包摘要。请将示例放进独立项目，让每个项目单独保存输出。

```powershell
$sample = Join-Path $env:BLENDER2DKITS_HOME "plugins/$id/examples/basic.py"
foreach ($amount in '0.75','0') {
    $project = Join-Path $demo "project-$amount"
    New-Item -ItemType Directory -Path $project | Out-Null
    Copy-Item -LiteralPath $sample -Destination $project
    Push-Location $project
    try {
        $run = python -B -X utf8 $cli run basic.py --direct --json -- --amount $amount | ConvertFrom-Json
        if (-not $run.ok) { throw $run.summary }
        $runId = $run.data.run_id
        python -B -X utf8 $cli log --run $runId
        python -B -X utf8 $cli inspect "runs/$runId/b2d.lock.json"
    } finally {
        Pop-Location
    }
}
```

`--direct` 启动后台 Blender 运行数组示例。脚本使用 `Path(os.environ["B2D_RUN_DIR"])` 作为输出根，通过 `core.write_png` 写入 `comparison.png`，用 `run_record.measure(parameters=effect.params)` 记录实际参数。检查项目里的 `runs/<run_id>/comparison.png`。去色量 0.75 时右半边减淡，0 时左右两边逐像素相同。每次运行都会生成独立目录，详见[运行记录](reference/rendering/run_record.md)。

## 6. 停用、更新与卸载

以下更新步骤使用作者另发的 1.0.1 ZIP。没有新版本时可直接跳到移除命令。

```powershell
python -B -X utf8 $cli disable $id
$next = Join-Path $demo 'minimal-plugin-1.0.1.zip'
if (Test-Path -LiteralPath $next) {
    python -B -X utf8 $cli update $id --from $next --dry-run
    python -B -X utf8 $cli update $id --from $next
    python -B -X utf8 $cli show $id
}
python -B -X utf8 $cli remove $id --dry-run
python -B -X utf8 $cli remove $id
```

停用保留文件。更新保留禁用选择，换来源或改内容需重新核对授权。要继续用新版，依据新一次安装或更新结果的 `origin_id` 和 `digest` 重新确认。移除只处理受管副本，项目、ZIP 和作者源目录仍各自保留。

| 现象 | 检查点 |
|---|---|
| 声明错误、文件缺失 | 查字段名与相对路径，检查大小写和选择清单。使用公开接口及包内相对导入，避免引用其他包的私有函数或作者本机绝对路径。 |
| `LOAD_ROLLBACK` | 对照 `plugin.json` 的效果名与实际注册名、图层名与入口函数名。修复后用新进程运行。 |
| `SOURCE_CONFLICT` | 用 `list` 分辨来源，再用 `select <id> --source <origin_id>` 选择。选择只解决同名问题。 |
| `PLUGIN_UNTRUSTED` | 检查版本、来源、摘要和依赖。若受管目录多了运行文件，先保留自己的改动再恢复干净的发布副本。 |
| `PACKAGE_IN_USE` | 等当前任务结束，检查依赖者和未完成事务。出现中断时按[离线管理说明](packages.md)恢复。 |
