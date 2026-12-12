> Developer test commands require the separate development checkout.
> 涉及 `tests/` 或 `tools/run_all.py` 的命令仅适用于开发仓。

# blender2dkits.plugins

技法包（插件）的平台接口。用户把达芬奇、开源效果移植过来，或者写自己的风格，打成一个插件。插件提供效果（`fx` 的效果）和图层函数。

## 在任务中使用已登记的包

有 `plugin.json` 的包使用 `author/package` 标识。下面假设已经安装、启用并许可了一个提供 `ink` 效果的包。把 ID 换成目录中查到的完整名称。

```python
from blender2dkits import fx, plugins

plugins.activate("demo/target")
effect = fx.make("demo/target#ink")
```

- 在 Blender 任务进程内调用 `activate`。Kit 先核验整条依赖链的版本、来源、启用状态和执行许可，再从源码加载。当前进程持有包目录读锁到退出。更换环境、更新或卸载前先结束使用该包的任务。
- 效果注册可继续用 `@plugins.register_effect("ink", "bake")`。注册名必须与声明一致。多个包同名时使用完整名，未绑定的短名有歧义会报 `SHORT_NAME_AMBIGUOUS`。旧包迁移时用 `legacy_ids` 显式声明原 ID，按新包的来源与摘要重新授权。未提供 `entry` 的资料包可供查阅，直接激活会报 `INVALID_ARGUMENT`。
- 重开工程时 `plugins.ensure()` 会再次校验受管包和依赖。缺许可会报 `PLUGIN_UNTRUSTED`，与场景记录的版本、来源或摘要不符会报 `PROJECT_ENV_DRIFT`。场景保存的路径不授予受管包执行权。旧 ID 通过 `legacy_ids` 转给受管包时也会在加载前核对已记录的版本。缺少历史来源或摘要时保留信息不完整的标记。
- 如果任务设置了 `B2D_RUN_DIR`，每个进程把激活的包和依赖写入自己的 `.plugins-<pid>.json`。成功构造效果后才把完整能力名加入 `capabilities`。空数组表示未记录到能力调用。
- 注册异常时 Kit 撤销本批受管注册。可用 `plugins.stage_registration(commit, rollback)` 接入其他注册表。Python 入口可执行任意代码，Kit 无法撤销文件写入等外部操作。失败后应在新进程中重试。

### 查看场景的运行环境

保存前调用 `plugins.record(scene)`，再用 `json.loads(scene["k2d_env_record"])` 只读查看场景记录。调用 `bpy.ops.wm.save_as_mainfile` 的脚本需要自己完成记录。任务记录和场景记录的范围不同。前者覆盖进程激活过的包，后者跟随场景中的对象、效果及 `plugins.require(scene, plugin)` 显式声明的依赖。

场景保存 Blender 和 Kit 版本、已知的核心提交、基础渲染设置以及受管包与依赖的来源和摘要。空的 `assets` 和 `fonts` 表示此接口未采集素材或字体。旧包保留原有的 `k2d_plugins` 兼容记录，新记录只保存已知的旧 ID 和版本，并以 `incomplete: true` 标记缺失信息。旧记录里的模块路径不会复制到新记录，分享旧工程时仍需检查原有的本机路径。

只读检查不调用 `ensure()`。正式重开时 `ensure()` 会先核对受管环境再导入。发现差异后先恢复当时的版本与来源，或另存副本做迁移。场景记录不会下载包或授予许可。

## 兼容原有 PLUGIN 字典的包

以下示例使用原有的 Python 包接口。只对可信的旧包和工程使用这种加载方式。

场景会记录使用过的插件。重新打开后，`core.render`、`core.save` 和 `bake.ensure` 会检查保存的依赖。新声明按受管来源授权。旧版 `PLUGIN` 包需要在本机确认过入口和内容，工程里保存的路径只用于定位。

旧版包在可信脚本中仍可显式 `plugins.load(path)`。需要在后续进程自动恢复时，先核对文件和作者，再用以下命令检查和授权。单个脚本核对文件摘要，包内子模块核对包含它的 Python 包目录。旧包的依赖请在可信脚本里先明确加载。

```text
b2d trust-legacy demo_pack ./k2d_demo_pack --dry-run
b2d trust-legacy demo_pack ./k2d_demo_pack --digest <digest>
b2d untrust demo_pack --source <origin_id>
```

更换目录或修改代码后需再次确认。新版 `plugin.json` 使用 [受管命令](../../packages.md)。一次安装多个独立插件可用[频道 ZIP](../../channels.md)。随附包的信任由发行清单校验，使用 `disable` 阻止执行。

```python
from blender2dkits import core, fx, plugins

plugins.load("my_pack")                    # 按 id 找（发现机制）、按模块名、或给一个文件夹 / .py 路径
L = core.color_layer("A", (0, 0, 400, 300), "#c08040", effects=[fx.my_tint(0.3)])
core.save("shot.blend")                    # 场景里记下 k2d_plugins = {"my_pack": {"version": "1.0.0", ...}}

# 以后，新开的 Blender（blender -b shot.blend -P render.py），脚本里不 import my_pack：
core.render(bpy.context.scene, range(1, 31), "out")   # 内部 bake.ensure -> plugins.ensure：找到 my_pack，导入，再渲染
```

## 1. 写一个插件

插件就是一个普通的 Python 包（或单个 .py 模块），模块顶层有一个 `PLUGIN` 字典，可以有一个 `register()` 函数。

最小例子：一个文件夹 `my_pack/`，里面一个 `__init__.py`。

```python
# my_pack/__init__.py
PLUGIN = {"id": "my_pack", "version": "1.0.0", "min_toolkit": "0.1.0",
          "effects": ["my_tint", "my_rows"], "layers": ["badge"],
          "doc": "去红 + 隔行压暗 + 徽章图层"}

import json
from blender2dkits import core, fx, plugins


def register():                                       # plugins.load 调用一次
    @plugins.register_effect("my_tint", "shader", [fx.Param("amount", 0.0, "", (0.0, 1.0), "红 * (1 - amount)")])
    def _tint(m, px, p):
        r, g, b, a = px
        return (m("MULTIPLY", r, m("SUBTRACT", 1.0, p["amount"]), clamp=True), g, b, a)

    @plugins.register_effect("my_rows", "bake", [fx.Param("gain", 0.5, "", (0.0, 1.0))], frame_dependent=False)
    def _rows(frame_rgba, p, ctx):                    # 烘焙阶段：numpy 整帧进，整帧出（见 bake.md）
        out = frame_rgba.copy()
        out[1::2, :, :3] *= p["gain"]
        return out


@plugins.layer(kind="badge")                          # 函数里新建的物体都记上 k2d_plugin = "my_pack@1.0.0"
def badge(name, rect, color, z=1):
    L = core.color_layer(name, rect, color, z=z)
    L.obj["k2d_source"] = json.dumps({"rect": list(rect), "color": color})   # 调用参数，readback 会显示
    return L
```

用的时候：`plugins.load("my_pack")` 以后，`fx.my_tint(0.3)`、`fx.my_rows(0.5)` 和内置效果一样用（参数校验、关键帧、`fx.catalog()`、readback 都一样）。图层函数从模块里拿：`import my_pack; my_pack.badge("b", rect, "#20a060")`。

完整的可运行例子在 `tests/plugins/packs/k2d_demo_pack/`（一个 shader 效果、一个 bake 效果、一个组图层），老写法的例子在 `tests/plugins/packs/k2d_legacy_pack.py`。

### PLUGIN 字段

| 字段 | 必填 | 说明 |
|---|---|---|
| `id` | 是 | 插件名。字母、数字、`_ . -`，字母或 `_` 开头。场景按它记录插件 |
| `version` | 是 | 版本字符串，如 `"1.2.0"`。只比较开头的数字部分 |
| `min_toolkit` | 否 | 最低的 blender2dkits 版本。比当前版本新就拒绝加载，而且在导入任何代码之前就拒绝 |
| `effects` | 否 | 插件注册的效果 id。用于：没有记录的老场景按效果 id 找插件；声明了却没注册会发 `PluginWarning` |
| `requires` | 否 | 本插件要先加载的别的插件 id 列表（字符串）。加载本插件的代码之前先 `load` 它们；本插件从别的插件的效果派生时用，见 [forge.md](forge.md) |
| `layers` | 否 | 图层函数的名字。只是说明，`Plugin.layers` 里能看到 |
| `doc` | 否 | 一句话说明 |
| `techniques` | 否 | 插件目录中的 JSON 目录文件名。发现结果给出其路径，供[通用手法解析器](../authoring/techniques.md)读取。 |

`PLUGIN` 必须是字面量字典（不能拼出来）。发现插件时只把文件当文本读出这个字典，不执行插件的代码。

### register() 和老写法

| 写法 | 怎么归属 |
|---|---|
| `register()` 里用 `plugins.register_effect(...)` | 推荐。`load` 调用一次 `register()`，效果记在插件名下 |
| 模块顶层用 `plugins.register_effect(...)` | 可以。用户直接 `import my_pack` 也能归属：它读模块的 `PLUGIN`，把插件当作已加载（来源 `import`） |
| 模块顶层用普通的 `fx.register(...)`（老的技法包） | 可以。`load` 期间新出现的效果都归这个插件。但用户直接 `import` 时不归属 |
| 普通的 `fx.register`，不在插件里 | 照旧能用，不归属任何插件，场景也不记录 |

不要自己调用 `register()`，`load` 会调。要支持直接 `import`，就在模块顶层注册，不写 `register()`。

`plugins.register_effect(id, stage, params=(), doc='', factory=None, *, plugin=None, frame_dependent=True, version=0)` 的参数和 `fx.register` 一样，多一个 `plugin`（id、`Plugin` 或 `PLUGIN` 字典）。不给时：正在 `load` 的插件；否则是定义这个函数的模块里的 `PLUGIN`。

### 图层函数

图层不需要插件也能渲染（它就是 Blender 物体和材质），但要记住它是谁做的：方便 readback、重新生成脚本、用插件自己的函数继续改它。

| 方式 | 说明 |
|---|---|
| `@plugins.layer(kind=None, plugin=None)` | 装饰图层函数。每次调用都在 `building` 里跑。`kind` 写到返回图层的物体上（`k2d_kind`，覆盖 `color` 之类的原值，和 `bake.bake_layer` 写 `bake` 一样；组保持 `group`，core 靠它认组）。调用时带 `scene=` 关键字就用它记录 |
| `with plugins.building(plugin, scene=None):` | 块里新建的所有物体都打上插件标记。块里抛异常就不打标记。嵌套时最里层的插件优先 |
| `plugins.tag(target, plugin)` | 手动给一个图层 / 组 / 物体打标记。已经有 `k2d_plugin` 的不改 |

打标记 = 物体属性 `k2d_plugin = "id@version"`，并在它的 `k2d_source` JSON 里加 `"plugin": "id@version"`（没有 `k2d_source` 就新建一个）。

## 2. 发现和加载

`plugins.load(name_or_path)` 返回 `Plugin`。已经加载过就返回同一个对象。形如 `author/package` 的字符串始终按受管 ID 解析，即使当前目录中有同名文件夹。要明确加载旧式本地目录，请传 `Path("author/package")` 或 `"./author/package"`。

| 参数 | 怎么找 |
|---|---|
| 文件夹（里面有 `__init__.py`） | 把它的上一级放进 `sys.path`，按文件夹名导入 |
| `.py` 文件 | 把它所在的文件夹放进 `sys.path`，按文件名导入 |
| 插件 id | 在 `discover()` 的结果里找 |
| 模块名 | `sys.path` 上能导入的模块 |

`plugins.discover()` 列出能加载的插件，不导入：先 `$BLENDER2DKITS_PLUGIN_PATH` 里的文件夹（按顺序），再项目的 `k2d_local` 文件夹（`forge.use(项目)` 登记的，和 .blend 旁边的 `k2d_local`，见 [forge.md](forge.md)），再 Python 入口点。

| 来源 | 写法 |
|---|---|
| `BLENDER2DKITS_PLUGIN_PATH` | 用 `os.pathsep` 分隔的文件夹列表（Windows 是 `;`，其他是 `:`）。每个文件夹里放插件包或 .py 模块；文件夹本身是插件包也行 |
| 入口点 | pip 包在 `pyproject.toml` 里写 `[project.entry-points."blender2dkits.plugins"]`，`my_pack = "my_pack"`（名字 = 插件 id，值 = 模块）。要装进 Blender 自带的 Python 才找得到 |

加载出错都是 `plugins.PluginError`（它是 `ValueError`）：找不到、`PLUGIN` 写错、`min_toolkit` 太新、插件导入时出错（原异常接在后面）。

### API

| 调用 | 说明 |
|---|---|
| `plugins.load(name_or_path)` -> `Plugin` | 见上 |
| `plugins.loaded()` -> `{id: Plugin}` | 本次会话已加载的插件 |
| `plugins.get(id)` -> `Plugin` | 已加载的插件；没加载就报错 |
| `plugins.discover()` -> `[{id, version, module, path, origin, effects, layers}]` | 能加载的插件，不导入 |
| `plugins.search_path()` -> `[Path]` | `$BLENDER2DKITS_PLUGIN_PATH` 的文件夹，后面接 `forge.roots()`（项目的 `k2d_local`） |
| `plugins.owner(effect_id)` -> id 或 `None` | 效果属于哪个插件。内置效果、普通 `fx.register` 的效果是 `None` |
| `plugins.register_effect(...)`、`plugins.layer(...)`、`plugins.building(...)`、`plugins.tag(...)` | 见第 1 节 |
| `plugins.record(scene=None)` -> dict | 按场景内容重写 `k2d_plugins` |
| `plugins.require(scene, plugin)` | 声明场景需要这个插件，即使场景里没有东西归属它 |
| `plugins.needed(scene=None)` -> dict | 场景需要的插件：`k2d_plugins` 加上物体标记里的 |
| `plugins.ensure(scene=None)` -> `{id: Plugin}` | 加载场景需要的插件，检查版本，再 `record` |
| `plugins.last_warnings` | 最近一次 `ensure` 的版本警告 |

`Plugin` 的字段：`id`、`version`、`module`、`path`（放进 `sys.path` 的文件夹）、`origin`（`path` / `entry_point` / `name` / `recorded` / `import`）、`min_toolkit`、`doc`、`effects`（归属它的效果 id）、`layers`；`tag` = `"id@version"`；`as_dict()`。

## 3. 场景怎么记录、怎么重新加载

场景属性 `k2d_plugins`（JSON）：

```json
{"my_pack": {"version": "1.0.0", "module": "my_pack", "path": "D:/packs",
             "effects": ["my_rows", "my_tint"], "layers": ["badge"]}}
```

| 键 | 说明 |
|---|---|
| `version` | 记录时加载的版本 |
| `module` | 模块名 |
| `path` | 记录时插件所在的文件夹（绝对路径） |
| `effects` | 场景里哪些效果栈用了它的效果 |
| `layers` | 带它标记的物体名 |
| `manual` | `require` 声明的，没有东西归属也保留 |

谁写这个记录：`plugins.record(scene)`。`plugins.ensure` 最后会调用它，`bake.ensure` 会调用 `plugins.ensure`，`core.save` 和 `core.render` 会调用 `bake.ensure`。所以用 `core.save` 存盘，记录就是最新的。自己用 `bpy.ops.wm.save_mainfile` 存盘的话，先调一次 `plugins.record(scene)`。

场景里没有插件的东西，就不写这个属性（老场景不变）。

### 重新加载：`plugins.ensure(scene)`

1. 对每个需要但没加载的插件，按下面的顺序找，找到就加载：

   | 顺序 | 位置 |
   |---|---|
   | 1 | `$BLENDER2DKITS_PLUGIN_PATH` 的文件夹，然后是项目的 `k2d_local`（已登记的，和 .blend 旁边的）。同一个 id 有多个版本时，先选和记录版本一样的，否则选第一个文件夹里的 |
   | 2 | 入口点 `blender2dkits.plugins` |
   | 3 | `sys.path` 上能导入的记录模块名 |
   | 4 | 记录里的文件夹（同一台机器上，文件没挪过） |

2. 有找不到的，就抛一个 `PluginError`，列出所有缺的插件和找过的地方。例子：

   ```
   scene 's2' needs 1 plugin that cannot be found:
     - gone_pack 1.0.0 (module 'k2d_gone_pack'; effects: gone_fx; layers: none)
   looked in:
     - $BLENDER2DKITS_PLUGIN_PATH: D:\...\out\empty
     - project k2d_local folders (forge.use(...), or next to the .blend): none found
     - Python entry points of group 'blender2dkits.plugins': none installed
     - sys.path, for the recorded module name
     - gone_pack: the folder recorded when the scene was saved: D:\...\out\direct (missing)
   fix: put the folder that holds the plugin on $BLENDER2DKITS_PLUGIN_PATH (os.pathsep separated), install it with a
   'blender2dkits.plugins' entry point, or call plugins.load(path) before rendering
   ```

3. 没有记录的老场景：效果栈里有没人注册的效果 id 时，在发现到的插件的 `PLUGIN["effects"]` 里找，找到就加载。还找不到就交给 `fx`，报它原来的错（`unknown effect 'xxx'`）。
4. 版本检查：加载的版本和记录的不一样，发一个 `PluginWarning`，同时放进 `plugins.last_warnings`。主版本号不同时说明"画面可能变"，否则说明"画面应该一样，请检查"。不会报错，照样渲染。
5. `record(scene)`：记录更新为当前加载的版本。

新开 Blender 后，如果要在渲染前先改效果栈（`fx.of(L)` 等），先自己调用 `plugins.ensure(bpy.context.scene)`：读效果栈需要效果已注册。

## 4. 版本规则

- 用 `主.次.补丁`。画面会变的改动升主版本号。仅沿用旧加载器的非受管包保留版本警告。受管包及其旧名沿用上方的版本核对规则。
- 烘焙效果改了函数源码，缓存自动失效（见 bake.md）。缓存看不到的改动（读的外部数据变了）就升 `register_effect(..., version=N)`。
- 用了 blender2dkits 新功能，就把 `min_toolkit` 设成那个版本。

## 5. 测试插件

一个插件自带一个测试脚本，按 `tests/<name>/run.py` 的样子写：建一个小场景，渲染，用公式算期望的像素值，比较。`check.Report` 帮你记结果、打印、退出码：

```python
import os, sys
sys.path.insert(0, os.environ["BL_LAB_ROOT"])
from blender2dkits import check, core, fx, plugins

plugins.load(os.path.dirname(__file__) + "/../my_pack")
r = check.Report("my_pack", json="out/report.json")
sc = core.new_scene("t", 1, 1, width=64, height=48)
core.color_layer("bg", (0, 0, 64, 48), "#000000", z=1)
core.color_layer("A", (4, 4, 24, 20), "#c08040", z=2, effects=[fx.my_tint(0.5), fx.my_rows(0.5)])
png = core.render(sc, [1], "out")[0]
r.pixel(png, 10, 8, (96, 128, 64))            # 偶数行：只去红  192 * 0.5
r.pixel(png, 10, 9, (48, 64, 32))             # 奇数行：再乘 0.5
r.expect("owner", plugins.owner("my_tint") == "my_pack", got=plugins.owner("my_tint"), want="my_pack")
r.exit()                                      # 打印 PASS / FAIL 计数，写 JSON，退出码 0 或 1
```

- 烘焙效果不用建场景也能测：`bake.run("my_rows", frame_rgba, {"gain": 0.5})` 直接在 numpy 帧上跑。
- 存盘重开要在新的 Blender 进程里测：`python tools/run.py --blend x.blend reopen.py -- ...`，把 `BLENDER2DKITS_PLUGIN_PATH` 放进子进程的环境变量，脚本里不要 import 插件。参考 `tests/plugins/run.py` 第 8 到 11 节。
- 期望值避开 x.5 这种四舍五入两可的值（例如 255 - 194 = 61，61 * 0.5 = 30.5）。

## 6. readback 里看得到什么

| 位置 | 内容 |
|---|---|
| 行的 `source` | 插件做的物体：`k2d_source` 解析后的字典，含 `"plugin": "id@version"` 和插件写的调用参数 |
| 行的 `kind` | 插件写的 `k2d_kind`（必须同时有 `k2d_source`，打标记时会自动补上）。组的 `kind` 永远是 `group`，用 `source.plugin` 认 |
| 行的 `effects` | 效果 id 和参数，和内置效果一样。插件没加载时 `stage` 显示 `?` |
| 场景级 | readback 不显示 `k2d_plugins`，用 `plugins.needed(scene)` 读 |

## 7. 没做的

- 卸载插件（`unload`）：没有。`fx` 的注册表只增不减，重启 Blender 即可。
- 同一个会话里换一个插件的版本：没有。模块已经导入就用已导入的那个（换文件夹会发 `PluginWarning`）。
- 记录里的文件夹存的是绝对路径；换机器要靠 `BLENDER2DKITS_PLUGIN_PATH` 或入口点。
- 只有 `bake.ensure`（所以 `core.render`、`core.save`）自动调用 `ensure`。直接 `fx.of(...)` 读一个刚打开的场景，要先自己调用 `plugins.ensure`。

## 测试

`tests/plugins/run.py`（65 项）：不导入就发现插件；按路径 / id / 入口点加载和归属；老写法插件；直接 import 的插件被收养；加载出错（`min_toolkit` 太新、`PLUGIN` 写错、导入异常、找不到）；渲染（插件的 shader + bake 效果带关键帧、老插件效果、插件组图层，按公式比像素，最大误差 0）；场景记录和 readback；在新的 Blender 进程里不手动导入就重开渲染（插件路径、记录的文件夹、两个版本都在时选记录的版本、只有新版本时发警告），画面和原来完全一样，烘焙缓存命中；缺插件的报错；没有记录的老场景；`tag` / `require` / `building` / `layer(kind=)`。
