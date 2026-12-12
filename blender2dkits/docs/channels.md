# 按创作任务选扩展包

先看插件改变了什么。调整一个对象的运动用动效，改变单层像素用 2D 图像特效，在切点交接前后两个镜头用转场。界面组件、布光、整套艺术风格各有入口。复刻研究单独按作品名归档。

| 我要做什么 | 分支 | 插件与示例 |
|---|---|---|
| 做仪表、引线、数据切片、扫描窗 | [`packs/ui-hud`](#ui-hud) · [拉取说明](https://github.com/Pandluto/blender-2d-kits/tree/packs/ui-hud) | 测绘网格、工业切片、局部观察窗 |
| 做文字入场、错峰动画和版式节奏 | [`packs/2d-motion`](#2d-motion) · [拉取说明](https://github.com/Pandluto/blender-2d-kits/tree/packs/2d-motion) | 动态版式 |
| 处理 2D 图层的纸面、墨迹、边缘和印刷质感 | [`packs/2d-effects`](#2d-effects) · [拉取说明](https://github.com/Pandluto/blender-2d-kits/tree/packs/2d-effects) | 硫酸纸与墨迹，六项效果 |
| 让镜头 A 经折射闪切接入 B | [`packs/transitions`](#transitions) · [拉取说明](https://github.com/Pandluto/blender-2d-kits/tree/packs/transitions) | 玻璃折射闪切 |
| 搭高调摄影棚、焦散和光谱布景 | [`packs/scene-lighting`](#scene-lighting) · [拉取说明](https://github.com/Pandluto/blender-2d-kits/tree/packs/scene-lighting) | 光谱摄影棚 |
| 采用完整的酸性编辑设计语言 | [`packs/style-acid-editorial`](#style-acid-editorial) · [拉取说明](https://github.com/Pandluto/blender-2d-kits/tree/packs/style-acid-editorial) | REION 风格套装 |
| 查某个参考片的镜头拆解 | [案例研究](studies/all-these-nights.md) | 《All These Nights》的帧号、构图和操作记录 |

## ui-hud

使用 [测绘网格](packs/hud-grid.md)、[数据切片](packs/hud-data-slices.md)或[扫描观察窗](packs/hud-scan-windows.md)给画面叠加信息。这里的 UI 是画面内的视觉组件。工业切片也有辅助布光函数，主用途仍是数据切片。

## 2d-motion

`pandluto/editorial-motion` 的 `reveal_word` 用遮罩逐词揭字，`plan` 负责镜头编排。文字在同一镜头里擦入属于动效。按帧学习时再打开随包的 `studies/all-these-nights/timeline.json`。

## 2d-effects

**2D 图像特效按处理对象归类。** 纸张透光、墨迹和发光处理的是图层或合成图像。即使输入来自三维渲染，或强度随时间变化，它们仍属于 2D 图像特效。

直接改变三维几何、材质或体积的效果归入 3D 特效。当前尚未发布独立的 `packs/3d-effects`。搭建摄影棚和灯光请选 `packs/scene-lighting`，已有模型接入请看[三维场景](../src/scene_3d)。

`pandluto/trace-paper` 下有[硫酸纸、渗墨、提线、毛边、印刷调色和纸张裁切](reference/compatibility/tracefx.md)。即使参数随时间变化，处理对象仍然是一个图层。

## transitions

`pandluto/glass-flash` 的 `ionization_transition(A, B, frame=10, duration=15, cut_at=0.45)` 负责两个镜头的显隐与切点。默认示例第 17 帧切镜，第 25 帧结束。只需遮罩基础方法时，核心自带[划像](reference/transitions/wipes.md)和[溶解](reference/transitions/dissolvefx.md)。REION 的单层 `ionization_flash` 只做一次冲击，不负责换镜。

## scene-lighting

`pandluto/chromatic-studio` 提供[高调棚景和焦散布光](packs/scene-lighting.md)。同一摄影棚可以用于海报、产品动画或其他镜头。

## style-acid-editorial

[REION](packs/style-acid-editorial.md) 将国际主义网格、酸性符号、程序化星云、双语章卡和 CRT 暗场串成一个完整序列。原有 `reion.ionization_transition` 继续可用。只取转场时无需整套 REION。

## 用 Git 选取一个频道

在 `blender2dkits` 核心目录执行。每个频道使用独立目录。以下以转场为例，第一次核对来源后登记目录，以后在没有任务使用该包时更新。

```sh
git clone --depth 1 --single-branch --no-tags -b packs/transitions https://github.com/Pandluto/blender-2d-kits.git ../kit-transitions
python tools/b2d.py dev-add ../kit-transitions/plugins
python tools/b2d.py show pandluto/glass-flash --json
```

审阅源码后按[授权步骤](packages.md)允许需要的插件。更新用 `git -C ../kit-transitions pull --ff-only`，内容变化后需重新核对摘要，在新进程中加载。

## 从 1.0.1 迁移

旧分支保留原始成员，新分支单独选取。已有工程可继续使用原目录与锁定的摘要。不要把包含相同插件 ID 的新旧来源同时登记到同一用户配置里。先在独立的 `BLENDER2DKITS_HOME` 验证新来源与工程重开，再决定是否迁移。只改分支名或执行 `pull` 不会把一个老套装拆成多个新套装。

| 旧分支 | 按需要换到 | 保留的成员 ID |
|---|---|---|
| `packs/instrument` | `packs/ui-hud` | `pandluto/analytical-grid`、`pandluto/industrial-slice`、`pandluto/inspection-boxes` |
| `packs/titles` | `packs/2d-motion`、`packs/scene-lighting`、`packs/style-acid-editorial` | `pandluto/editorial-motion`、`pandluto/chromatic-studio`、`pandluto/reion` |
| `packs/paper` | `packs/2d-effects` | `pandluto/trace-paper` |

旧 ZIP 频道的 ID 或成员集合发生变化时，`update-bundle` 不支持跨频道替换。新建隔离配置按需安装。Reion 旧色板试点的还原方法见[迁移说明](pilots/managed-migration.md)。

## 收到 ZIP

在核心目录运行。命令中的路径指向收到的文件，`--dry-run` 不创建用户目录，也不执行插件代码。

```text
python tools/b2d.py install ../ui-hud-1.1.0.zip --dry-run
python tools/b2d.py install ../ui-hud-1.1.0.zip --json
python tools/b2d.py list
python tools/b2d.py show pandluto/analytical-grid
python tools/b2d.py doc pandluto/analytical-grid
python tools/b2d.py search "界面与 HUD" --all
```

检查 `bundle.name`、`bundle.version` 和 `members` 中每项的显示名、最低核心版本、依赖、入口与文件清单。把 ZIP 的 SHA-256 与作者从可信渠道提供的值对照。包内摘要能发现内容不一致，不能证明作者身份。

新装的代码默认停用。按[单插件授权步骤](packages.md)核对每个要用的成员。授权后用 `enable` 启用。只想临时关掉一个效果包就用 `disable`。想清理时先用 `remove <id> --dry-run` 看依赖，确认后再移除。其他成员和原 ZIP 都会保留。

## 更新、退版和恢复

保留每版的 ZIP、发行清单和校验值。要更新，选择目标版本的 ZIP。要退回上一版，选择原来的 ZIP。两种操作都先预检。

```text
python tools/b2d.py update-bundle pandluto/ui-hud --from ../ui-hud-1.1.0.zip --dry-run
python tools/b2d.py update-bundle pandluto/ui-hud --from ../ui-hud-1.1.0.zip
```

- 整组替换只接受同一频道和同一组在管成员。已删掉成员、单独换过来源或有本地改动时，先检查差异。可用原始单插件 ZIP 逐个维护，整组命令不会暗中装回已删项。
- 若有依赖会受影响，请查看预检的 `affected`。整组命令不强制破坏依赖。它保留原停用选择，替换后要重新审查来源和授权。
- 替换过程异常退出时运行 `python tools/b2d.py recover`。它恢复未提交的文件和配置。若配置或目标又被改动，应先保留现有内容。已经成功安装的版本请用上面的退版命令。
- 安装器只管理本机受管副本。旧工程记录的来源与摘要变化时，重开仍可能提示差异。

## 作者如何组包

准备一个目录，根部放 `bundle.json`。成员放到 `plugins/<作者>/<插件名>/`。每个成员都有独立的 [plugin.json](plugin-spec.md)、说明和 [pack-files.txt](packages.md)。例如下方两个目录分别是 `plugins/studio/grid/` 和 `plugins/studio/scan/`。

```json
{
  "schema_version": 1,
  "id": "studio/ui-hud",
  "name": "界面与 HUD",
  "summary": "把网格和扫描窗叠在画面局部。",
  "version": "1.1.0",
  "plugins": ["studio/grid", "studio/scan"]
}
```

```text
python tools/b2d.py pack-bundle ../ui-hud --dry-run
python tools/b2d.py pack-bundle ../ui-hud --output ../ui-hud-1.1.0.zip
```

清单列出 1 到 128 个互不重复的 ID。打包器填写各成员的 `digests`，不会导入插件。套装根目录可放 `INSTALL.md` 和 `CHANGELOG.md`，随 ZIP 分发。两者不参与插件授权，不会复制进成员目录。整个 ZIP 共享单包的文件数和体积限制，拒绝同名覆盖和未声明的成员。频道版本只描述本次分发，成员继续使用自己的版本。
