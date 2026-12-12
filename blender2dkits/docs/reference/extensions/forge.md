> Developer test commands require the separate development checkout.
> 涉及 `tests/` 或 `tools/run_all.py` 的命令仅适用于开发仓。

# blender2dkits.forge：拿现有效果做自己的临时效果

场景：代理（或你）想要的效果主包里没有，但主包里有它的零件——换个默认值、把两个效果接成一个、借一个效果里的一步、换掉一个公式。`forge` 让你在**当前项目里**做这样的效果，不改主包，保存、重新打开 .blend、`readback` 都照常。

```python
from blender2dkits import fx, forge

forge.use(PROJECT_DIR)        # 登记并加载 <PROJECT_DIR>/k2d_local/ 里的每个效果包（没有这个文件夹就建一个）
```

## 1. 先判断：用哪一个

| 你要的 | 用 | 不用写的东西 |
|---|---|---|
| 同一个效果，换几个数 | 直接 `fx.ink_bleed(bleed_radius=6)`，不用 forge | |
| 同一个效果，但默认值不同、有的参数固定死、再加一个参数、或者包一层 | `fx.derive(base, new_id, defaults=, lock=, add=, wrap=)` | 构建函数 |
| 把两个以上的效果当成**一个**：栈里一行、一组可打关键帧的参数、名字自己起 | `fx.chain(new_id, steps, expose=)` | 构建函数 |
| 自己写构建函数，里面用到另一个效果的一步 | `fx.part(效果, ...)`，在构建函数里调用 | 私有的 `_xxx_fx`、完整参数字典 |
| 换掉某个效果**节点组内部**的公式 | `forge.source(效果id)` 找到构建函数，复制出来改，用 `forge.comp_group(...)` 另起一个组 | |
| 全新的效果 | `@forge.effect(...)`（或 `python -m blender2dkits.forge new 名字 --stage comp`） | |
| numpy 烘焙效果和节点效果混在一个新效果里 | 不行（一个效果只有一个阶段）。分成两个效果，在图层的效果栈里按顺序放 `[fx.local.node_part(), fx.local.numpy_part()]` | |

所有新效果的 id 都是 `local.<名字>`，用 `fx.local.<名字>(...)` 调用，和内置的 id 不会撞（`fx.derive('ink_bleed', 'ink_bleed')` 得到的是 `local.ink_bleed`）。

## 2. 效果包和项目文件夹

项目里的效果放 `<项目>/k2d_local/<名字>.py`。一个文件是一个包，最前面是字面量的 `PLUGIN` 字典（规则见 [plugins.md](plugins.md)）：

```python
"""local.ink_glitch：说明"""
PLUGIN = {"id": "local.ink_glitch", "version": "1.0.0", "min_toolkit": "0.1.0",
          "effects": ["local.ink_glitch"], "doc": "一句话"}

from blender2dkits import fx

fx.chain("ink_glitch", [...], expose={...})
```

- 包的 id 随便起，约定和它的主效果同名（`local.<名字>`）。`effects` 列出它注册的效果 id。
- 包从别的包的效果派生时，写 `"requires": ["local.别的包"]`，它会先加载。
- `test_*.py`、`_` 开头的文件、没有 `PLUGIN` 的文件不当成包。
- 保存 .blend 时场景记下它用到的包（`k2d_plugins`）。新开 Blender 重新打开：先在 `$BLENDER2DKITS_PLUGIN_PATH`，再在 `forge.roots()`（`forge.use` 登记过的，加上 .blend 所在文件夹和上面四层里的 `k2d_local`）里找，所以**不用设环境变量，整个项目文件夹挪到别处也找得到**。找不到时报一个 `PluginError`，写明缺哪个包、找过哪些地方。
- 效果必须写在包文件里（顶层调用 `fx.derive` / `fx.chain` / `@forge.effect`）。在随手的脚本里调用也能用，但会发 `PluginWarning`：存出去的 .blend 重新打开时没人负责把它注册回来。

## 3. 接口

以下都是 `blender2dkits.forge`；`fx.derive`、`fx.chain`、`fx.part`、`fx.make` 是同样的函数的别名。

| 调用 | 说明 |
|---|---|
| `forge.use(project=None, folder='k2d_local', load=True)` -> `Path` | 登记 `<project>/k2d_local`（默认当前目录），并加载里面的包 |
| `forge.roots()` -> `[Path]` | 现在生效的本地文件夹 |
| `forge.load_all(root=None)` -> `[Plugin]` | 加载一个文件夹（默认全部）里的包 |
| `fx.make(id, *args, **kw)` -> `Effect` | 用 id 字符串造一个效果 |
| `forge.part(effect, *args, **kw)` -> `Part` | 把一个已注册的效果当零件，见 3.3 |
| `forge.derive(base, new_id, *, defaults=None, lock=None, add=(), wrap=None, doc=None, ns='local', frame_dependent=None, version=None, plugin=None)` | 见 3.1 |
| `forge.chain(new_id, steps, *, expose=None, doc=None, ns='local', version=0, plugin=None)` | 见 3.2 |
| `@forge.effect(name, stage, params=(), doc='', factory=None, *, ns='local', frame_dependent=True, version=0, plugin=None)` | 写一个新的构建函数，id 前面自动加 `local.` |
| `forge.comp_group(name, params, build, *, version=None, ns='local')` -> 节点组 | 见 3.4 |
| `forge.use_group(g, group, img, **values)` -> socket | 把 `comp_group` 的组加进合成图 |
| `forge.source(effect_id)` -> dict | 效果写在哪个文件、哪一行、构建函数和工厂的名字、参数名、是不是派生的 |
| `forge.smoke(effect_id, ...)` -> `check.Report` | 一组标准检查，见第 5 节 |
| `forge.new(name, *, from_=, derive=, chain=, stage=, dir=, project=, ns=, force=, doc=, test=)` | 写骨架，见第 4 节 |
| `fx.shader_run(g, img, steps)` -> socket | 在合成图里跑一串 shader 构建函数 `[(builder, params)]`，自动处理预乘 |

### 3.1 `derive`

```python
fx.derive("ink_bleed", "soft_ink",
          defaults={"bleed_radius": 3.0},          # 新的默认值（要在参数的范围内）
          lock={"wicking": 0.0, "fiber_breakup": 0.0},   # 固定死，参数表里看不到，不能再改
          add=[fx.Param("mix", 1.0, "", (0.0, 1.0), "和原图混合")],   # 额外的参数，wrap 里用 p["mix"]
          wrap=_wrap)                              # 可选
```

`wrap` 的签名按阶段：comp `wrap(base, g, img, p, ctx)`，shader `wrap(base, m, px, p)`，bake `wrap(base, frame_rgba, p, ctx)`。`base(src=None, **override)` 在 `src`（默认是传进来的图）上跑原来的效果，`override` 里改参数（数或 socket）。comp 例子：

```python
def _wrap(base, g, img, p, ctx):
    blurred = base()                                   # 原效果在原图上的结果
    return g.mix(img, blurred, p["mix"])               # g 是 core.Graph
```

没写 `wrap` 就是原效果加新默认值。写了名字不对的参数、默认值超范围、`defaults` 和 `lock` 同一个参数、`add` 和已有参数重名，都立刻报 `ValueError`。

派生效果沿用原效果的调用习惯：位置参数交给原效果的工厂（`fx.blur(4)` 这类），所以派生后建议用关键字调用。从派生效果再派生也行。

### 3.2 `chain`

```python
fx.chain("ink_glitch",
         [fx.ink_bleed(bleed_radius=5, wicking=0.0, fiber_breakup=0.0),     # 每一步写你要的值
          fx.scan_jitter(amount=0, band_height=3, chromatic=0, seed=4)],
         expose={"bleed": "0.bleed_radius",           # 新参数 -> "<第几步或效果id>.<参数名>"
                 "shake": "1.amount",
                 "both": ["0.bleed_spread", "1.band_height"],      # 一个旋钮控制几个参数（类型要一样）
                 "evolution": {"to": "1.evolution", "default": 0.0, "range": (0, None), "doc": "带的图案怎么变"}})
```

- 阶段：全是 bake 的链是 bake 效果；有 comp 的是 comp 效果（shader 步骤用 `fx.shader_run` 跑）；全是 shader 的是 shader 效果。bake 和节点效果混在一个链里会报错，原因写在报错里。
- 没有进 `expose` 的参数用各步骤里写的值固定下来。
- 链是一个效果：效果栈里一行，参数打在物体上，关键帧、`readback`、存盘重开都和别的效果一样。
- 步骤数不限，链可以套链。

### 3.3 `part`：构建函数里借一步

```python
@forge.effect("my_glow", "comp", [fx.Param("radius", 4.0, "px", (0.0, None), "模糊")])
def _build(g, img, p, ctx):
    soft = fx.part("blur")(g, img, ctx, sigma_x=p["radius"], sigma_y=p["radius"])   # 没给的参数用默认值
    return g.mix(img, soft, 0.5)
```

`Part` 的调用方式按阶段：comp `(g, img[, ctx], **override)`，shader `(m_or_Graph, px, **override)`，bake `(frame_rgba[, ctx], **override)`。`part.params` 是默认参数字典，`part.id`、`part.stage`。覆盖值要在参数范围内（socket 不检查）。

### 3.4 `comp_group`：换节点组里的公式

主包里有些效果的核心在一个版本号固定的节点组里（例如 `tracefx.ensure_bleed_group`），组里的公式不是参数，派生和链换不了。办法：用 `forge.source('ink_bleed')` 找到它的构建函数，复制出来改，用 `comp_group` 建一个自己的组：

```python
GROUP = [("Gain", 0.5, 0.0, 4.0)]          # (socket 名, 默认值, 最小, 最大)

def build(g, img, i):                      # g: core.Graph，img: 组的 Image 输入，i: 组输入节点的输出
    return g.join_color(*[g.op("MULTIPLY", c, i["Gain"]) for c in g.split_color(img)[:3]], g.split_color(img)[3])

@forge.effect("tone", "comp", [fx.Param("gain", 0.5, "", (0.0, 4.0), "增益")])
def _tone(g, img, p, ctx):
    return forge.use_group(g, forge.comp_group("tone", GROUP, build), img, Gain=p["gain"])
```

组名是 `blender2dkits.local.tone`。版本号默认是 `build` 源码和参数表的哈希：改了公式，组就重建（旧的改名 `.old`），不会在旧 .blend 里复用旧公式。组要在构建效果时创建（像上面这样写在构建函数里），不要在模块里提前建——场景清空后组就没了。

## 4. 脚手架：`python -m blender2dkits.forge`

不需要 Blender，系统 Python 就行（读源码，不执行）：

```
python -m blender2dkits.forge new <名字> --from photomosh      # 复制 photomosh 的注册和构建函数，补上它用到的 import
python -m blender2dkits.forge new <名字> --derive ink_bleed    # derive 的桩
python -m blender2dkits.forge new <名字> --chain local.a,blur  # chain 的桩（local.a 是本项目的包时自动写 requires）
python -m blender2dkits.forge new <名字> --stage comp          # 空白模板：shader / comp / bake
python -m blender2dkits.forge list                             # 本项目的包
python -m blender2dkits.forge show ink_bleed                   # 效果在哪个文件哪一行、复制会 import 什么
python -m blender2dkits.forge show "pandluto/trace-paper#ink_bleed"
python -m blender2dkits.forge new paper_ink --from "pandluto/trace-paper#ink_bleed"
```

对于随 Kit 提供的试点包，`show` 和 `new --from` 静态读取 `pilots/<包目录>/plugin.json`。只查声明为效果的条目，并在声明的入口中定位注册装饰器。检索不会执行入口或读取用户安装目录。多个包有同名效果时请用完整引用。

`show ink_bleed` 会列出构建函数所在的 源码（源码仓库中的 `pilots/trace-paper/__init__.py`） 和复制时导入的 [兼容模块](../../../src/compatibility/tracefx.py)。后者由清单的 `legacy_ids` 对应到唯一的现有模块，避免把含连字符的目录名或加载器临时名称写入 Python 导入语句。缺少唯一兼容模块时可用 `forge.derive` 或 `forge.part`。受管包在运行阶段仍需通过加载检查。

加 `--project <项目文件夹>`（默认当前目录）。写出两个文件：`k2d_local/<名字>.py` 和 `k2d_local/tests/test_<名字>.py`（调用 `forge.smoke`；`--no-test` 不写测试）。已存在的包不覆盖，要覆盖加 `--force`。名字不能是关键字或会盖住 Python 标准库、`bpy`、`numpy`、`blender2dkits` 的模块名。

`--from` 对 79 个内置效果里的 69 个能用；10 个不行（过渡划像、`dissolve`、`adjustment_in`/`adjustment_mix`，它们是循环或普通调用注册的，没有装饰器可复制），一个提示里写明了改用 `derive` 或 `part`。复制出来的包要自己看一遍：复制的是构建函数本身，里面用到的私有帮助函数以 `from blender2dkits.xxx import _helper` 的形式引用（主包升级改了这些私有名字会坏），不确定的名字写在文件末尾的 `# FIXME` 里。

## 5. 检查：`forge.smoke`

`forge new` 生成的测试在一次性用户目录里为自己要测的脚本核对摘要并临时授权。退出测试后不保留这份许可。请先审阅项目源码再执行测试，`forge.use` 会显式导入项目包。

普通脚本调用 `forge.smoke` 或重开工程时，旧包需要单独许可。先执行 `b2d trust-legacy local.ink_glitch proj/k2d_local/ink_glitch.py --dry-run`，核对源码和摘要后把 `--dry-run` 换为 `--digest <摘要>`。移动目录或修改源码后重新核对。

```python
r = forge.smoke("local.ink_glitch", params={"shake": 6.0}, out="smoke_out")   # 返回 check.Report
r.exit()
```

十项：已注册且有阶段（comp / shader / bake）；有说明；有包负责它（存盘后能恢复）；进了 `fx.catalog()`；能渲染；在色块上渲染两次结果一样；打关键帧和不打关键帧在同样的值下结果一样；`readback` 读得到；在新的 Blender 里重开存下来的 .blend（不设环境变量，不手动 import）能渲染，且像素和原来一致。`reopen=False` 跳过最后两项。

## 6. 完整例子：`local.ink_glitch`

目标：墨水洇开（只要 `tracefx.ink_bleed` 的洇开）加上 `distortfx.scan_jitter` 的横向带状错位，合成一个效果，挂到一个形状上，打关键帧，保存，新开 Blender 重新打开，读回。

`proj/k2d_local/ink_glitch.py`：

```python
"""local.ink_glitch：ink_bleed 的洇开 + scan_jitter 的带状错位。"""
PLUGIN = {"id": "local.ink_glitch", "version": "1.0.0", "min_toolkit": "0.1.0",
          "effects": ["local.ink_glitch"], "doc": "ink bleed + scan band shift in one effect"}

from blender2dkits import fx

fx.chain("ink_glitch",
         [fx.ink_bleed(bleed_radius=5, bleed_spread=1.5, bleed_opacity=0.55, wicking=0.0, fiber_breakup=0.0),
          fx.scan_jitter(amount=0, band_height=3, density=0.5, chromatic=0, seed=4)],
         expose={"bleed": "0.bleed_radius", "shake": "1.amount", "evolution": "1.evolution"},
         doc="Ink bleed (bleed, px) with horizontal band jitter (shake, px; evolution moves the band pattern).")
```

`proj/make.py`（在 Blender 里跑：`python tools/run.py proj/make.py`）：

```python
from blender2dkits import core, fx, forge, shape, readback

STAR = "M 48 8 L 56 28 L 78 30 L 61 44 L 66 66 L 48 54 L 30 66 L 35 44 L 18 30 L 40 28 Z"

forge.use("proj")                                               # 加载 proj/k2d_local/ 里的包
sc = core.new_scene("demo", 1, 5, width=120, height=88)
core.color_layer("bg", (0, 0, 120, 88), "#f2eee4", z=1)
S = shape.path_layer("star", STAR, fill="#1c2a44", z=2, effects=[fx.local.ink_glitch()])
h = fx.of(S)[0]
h.key("bleed", 1.0, 1, curve="ease-out"); h.key("bleed", 8.0, 5)
h.key("shake", 0.0, 1); h.key("shake", 10.0, 3); h.key("shake", 0.0, 5)
h.key("evolution", 0.0, 1); h.key("evolution", 120.0, 5)
core.save("proj/scene.blend")                                   # 场景记下 local.ink_glitch 这个包
print(readback.describe_text(sc))
```

完成上述授权后即可在新的 Blender 进程中重开渲染。

```python
# python tools/run.py --blend proj/scene.blend render.py
import bpy
from blender2dkits import core, readback
sc = bpy.context.scene
core.render(sc, [1, 3, 5], "out")          # 渲染前自动按记录找回 local.ink_glitch（在 .blend 旁边的 k2d_local 里）
print(readback.describe(sc)[1]["effects"][0]["id"])     # local.ink_glitch，三个参数的关键帧都在
```

这个例子在 `tests/forge/run.py` 第 9 节里逐步验证：重开后像素和原来一致，三个关键帧参数读得回来，整个项目文件夹挪走后先拒绝执行，核对新来源并授权后仍能找回，删掉 `k2d_local` 后报的错写明了缺哪个包。

## 7. 限制

- 一个新效果只有一个阶段（shader / comp / bake）。bake 和节点效果不能混进同一个链。
- 节点组内部的公式不能从外面改，只能 3.4 的办法（复制构建函数，另起一个组）。
- `derive` 的 `wrap` 如果是闭包，闭包捕获的外部数据看不进 bake 缓存的哈希；bake 效果请把这些值放进参数，或者改 `version=`。
- 链没有工厂：枚举参数的名字（比如 `bleed_mode` 的名称）不能用，要传整数。
- `--from` 复制的是构建函数，不是接口；用到私有帮助函数时，主包改了它们就要重新对一遍。
- 包只在 `$BLENDER2DKITS_PLUGIN_PATH` 和 `k2d_local` 里找，没有做安装、卸载和版本共存。

## 8. 入口

[技术速查](../../quick-reference.md) 第 4 节「能力地图」最后、第 6 节第 8 条、第 9 节第 2 条指到这里。

## 测试

只检查静态查询和复制时，在仓库根目录执行 `python -B tests/forge/run.py --static-only`。这个入口使用临时项目验证短名、完整名、导入路径、同名冲突和未声明效果，不启动 Blender。

`tests/forge/run.py`：命名空间和 id 冲突；`part` 三个阶段；`derive`（comp / shader / bake、再派生、错误）；`chain`（comp / shader / 混合 / 套链、bake 链、错误）；项目文件夹里的包（`requires`、归属、场景记录）；`ink_glitch` 例子（关键帧、存盘、新开 Blender 重开像素一致、读回、项目挪位置、缺 `k2d_local` 的报错）；脚手架（三个阶段的空白模板、17 个内置效果的 `--from` 复制渲染出来和原效果一样、全部 79 个内置效果的 `--from` 复制参数表对照）；`comp_group` 版本跟着源码走；`forge.smoke` 和命令行。

```
python tools/run.py tests/forge/run.py
```
