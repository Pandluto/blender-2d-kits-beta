> Developer test commands require the separate development checkout.
> 涉及 `tests/` 或 `tools/run_all.py` 的命令仅适用于开发仓。

# Editorial Motion · 旧名迁移

[2D 动效频道](../channels.md)的动态编排插件保留原来的 `editorial_motion` 入口、12 种手法、22 个基础操作和时间线数据。插件的 `plugin.json`通过 `legacy_ids` 接管旧名，提供 `pandluto/editorial-motion#reveal_word`、`#plan` 和 `#resolve_ink`。旧时间线内的引用保持原样。

## 离线交接

在 Kit 根目录运行，目标 ZIP 必须尚不存在。导出只包含声明、说明、Python 入口和三份 JSON 数据。接收方只需要 ZIP 和 Kit。

```text
python tools/b2d.py pack packs/editorial-motion/editorial_motion --output ../editorial-motion.zip
python tools/b2d.py install ../editorial-motion.zip --dry-run
python tools/b2d.py install ../editorial-motion.zip --json
python tools/b2d.py show editorial_motion --json
python tools/b2d.py doc pandluto/editorial-motion#reveal_word
```

`show` 支持旧名。授权、启停与移除均用正式 ID。根据[离线插件指南](../packages.md)核对代码、来源和内容摘要，同意后再进行授权。启用后可用 `b2d search "单词擦入"` 查找。只需要手法规划时，可以用[静态目录和时间线](../reference/authoring/techniques.md)直接查询，无需激活 Python 入口。

## 从旧路径升级

原先只带 `PLUGIN` 的目录或旧版 Python 入口仍按历史路径处理。第一次自动重开前，要按[旧包授权说明](../reference/extensions/plugins.md)核对来源和文件摘要。原来的 Python 包元数据只选择历史三份 JSON，避免将新声明夹带进旧入口。

若 `BLENDER2DKITS_PLUGIN_PATH` 指向当前源码的 `packs/editorial-motion`，`plugins.discover()` 仍能静态读取旧名称和目录。新的 `plugin.json` 与入口同目录，`plugins.load("editorial_motion")` 和旧工程自动重开都会走受管检查，原目录的授权不会转移给新来源。建议切换到上面的 ZIP 流程，移除同包的旧搜索路径，避免同时选中环境目录和 ZIP。

## 工程重开

- 旧工程在新 Blender 进程里调用 `plugins.ensure(scene)` 时，只有版本相符且授权有效的唯一候选才能接管。新记录保留旧 ID，增加 `migrated_to` 并标明来源历史不完整。
- 新脚本用 `plugins.load("editorial_motion")` 或 `plugins.load("pandluto/editorial-motion")` 得到同一份已激活的受管包。`reveal_word` 改动普通图层的遮罩，作者需调用 `plugins.require(scene, plugin)` 记录依赖。新存工程可保留来源和摘要。
- 禁用、未授权和两个作者争用同一旧名时，重开拒绝执行。包内新旧声明的身份或版本不一致会触发 `MANIFEST_LEGACY_MISMATCH`。已记录的旧工程版本与受管包不一致时会触发 `PROJECT_ENV_DRIFT`。移除后重新安装同一 ZIP 也要重新核对授权。

## 复测

从 Git 工作树运行以下命令。第三项使用临时用户目录和独立 Blender 进程，无需渲染。

```text
python -B -m unittest discover -s tests/editorial_motion -v
python -B tests/framing/technique_cases.py
python -B tests/editorial_motion/managed.py
```

本次 Blender 5.3 回归核对了第 1、3、5 帧的遮罩宽度，重开前后均为 0、80、160 像素。另存迁移副本、移除和重装后，原工程散列值不变。该项验证身份、加载与关键帧，未作渲染像素对照。


旧发行方式另用本地 setuptools 80.9.0 离线构建 wheel 检查内容。它保留 `blender2dkits.plugins` 下的 `editorial_motion` 入口及三份数据文件，不携带 `plugin.json`。接收受管版本时使用上面的独立 ZIP。
