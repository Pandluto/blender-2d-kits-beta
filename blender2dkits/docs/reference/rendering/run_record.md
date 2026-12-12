# 由产物查回创作过程

项目根是入口脚本所在目录。每次 `b2d run` 在项目下独占新建 `runs/<run_id>/` 并维护同级 `runs/<run_id>.json`。记录开始时间、Git 提交和改动状态、入口脚本摘要、已加载受管包和构造的能力、耗时、退出码及目录中的产物摘要。无 Git 仍可运行，未知状态为 `null`。`project_inputs_dirty` 忽略该项目下的 `runs/`。如果修改未提交，提交号和摘要不足以恢复原始文件。

`git_commit` 取入口脚本所属仓库的提交。只有 Kit 目录本身是 Git 工作树根时，才记录 `core_revision` 和 `core_dirty`。通过 npm 安装的 Kit 按 `core_version` 核对版本，用户提交项目文件不会改变核心版本记录。

```python
import os
from pathlib import Path
from blender2dkits import core, run_record

out = Path(os.environ["B2D_RUN_DIR"])
# 先建立场景。所有要保留的输出都放入 out。
core.save(out / "shot.blend")
run_record.measure(parameters={"seed": 7}, assets=[Path(__file__)],
                   render_settings={"fps": 24, "width": 960, "height": 540})
```

参数和素材由脚本显式传入。仅提供可公开的参数，素材用项目内文件。需要统计缓存时传入实际的 `cache` 字典，包含 `hits`、`built`、`tap_s`、`build_s` 或 `link_s`。没有测量的命中数保持为 `null`。每次运行由主脚本在结束前汇总调用一次。多个进程的插件记录会合并，同一包出现不同身份时拒绝生成成功记录。

## 查找一张选中的图

在项目根使用下面的命令。`b2d` 可替换为 `python /path/to/blender2dkits/tools/b2d.py`。

```text
b2d log --run <run_id> --json
b2d inspect runs/<run_id>/b2d.lock.json --json
b2d inspect runs/<run_id>/shot.blend --json
```

在其他目录查记录时，使用 `b2d log --run <run_id> --project <入口脚本所在目录> --json`。命令只读指定目录下的 `runs/<run_id>.json`。省略 `--project` 时从当前目录读取。

[锁文件](../extensions/lockfile.md)只在任务成功且证据可写时新建。`inspect` 比较本机插件身份、许可状态、核心版本、Blender 版本和声明素材。读取工程时使用无头 Blender，禁用自动运行脚本，检查场景保存的基础渲染设置。只拿到锁无法观测当前场景，会列出 `unchecked_settings`。未采集的字体、工程外素材和未保存的代码都可能影响复现。检查一致后仍要核对实际帧。

`failed`、`interrupted` 或读回时仍是 `running` 的任务不能当成成功结果。项目内的原始进程日志、旧场景属性和工程文件可能含本机路径，请保留在本地。CLI 不记录完整命令行，但脚本可以自行打印参数或写到指定输出目录之外。

## 复盘与分享

一次执行成功只说明程序跑完。人选中作品后，可以在项目的 `review.md` 记一行「运行编号、相对文件名、保留理由、失败条件、允许分享的范围」。工程 Agent 据此提炼一个最小示例，另一个项目用新素材复用。只有作者确认分享范围后才分发[独立包](../../packages.md)，不把整份运行目录交出去。
