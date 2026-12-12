> Developer test commands require the separate development checkout.
> 涉及 `tests/` 或 `tools/run_all.py` 的命令仅适用于开发仓。

# 工程锁和环境差异

`b2d.lock.json` 描述一次成功运行使用的环境。`runs/<run_id>/` 内保留独立锁和产物，`runs/<run_id>.json` 保存运行记录及其关联。需要定位某个已采用的输出时，在项目根查看 `b2d log --run <run_id> --json`，再对相应锁执行 `b2d inspect runs/<run_id>/b2d.lock.json --json`。工程锁不携带插件执行授权，也不能从摘要还原未保存的输入。

## 纯 Python 接口

```python
from pathlib import Path
from blender2dkits import lockfile

root = Path("project")
record = lockfile.build_project_record(
    blender_version="5.3.0", core_version="0.1.0",
    render_settings={"fps": 60, "resolution": [1920, 1080]},
    assets=(Path("art/dawn.png"),), project_root=root,
)
path = lockfile.write_lockfile(record, root / "test-run" / "b2d.lock.json")
saved = lockfile.read_lockfile(path)
```

只在新运行目录中写锁。已存在的锁不会被覆盖。`project_record_from_dict` 可读取同结构的场景数据，不会访问其中声明的文件。`read_legacy_k2d_plugins` 保留历史 ID 和已记录的受管身份，缺少的版本、摘要或来源不会用当前机器的值补齐。旧名到当前插件的解析仍需核对显式别名。

- `plugins` 接收本次实际用到的包和依赖记录。字段包括 `id`、`version`、`source`、`origin_id`、`revision`、`digest` 和 `capabilities`。传入 `root_dir` 时重新计算包摘要并核对，目录本身不写入锁。
- `assets` 和 `fonts` 可传文件路径，或运行时已采集的 `{path,digest}` 与 `{name,digest}`。项目内素材保存相对路径，外部素材及字体仅保留文件名。外部文件仍需自行提供。对外分享前检查文件名和相对路径是否适合公开。
- `render_settings` 仅保留约定的渲染字段，例如引擎、帧率、分辨率、起止帧、设备、后端和种子。请传入公开设置。锁不复制账户信息、完整命令、原始仓库 URL 或环境变量。

`compare_environment(saved, current)` 返回 `ok`、`status`、分组差异、诊断和处理建议。检查已记录的插件及其来源、内容、版本、核心、Blender、素材、字体和渲染设置。存在未解析的历史身份或差异时，状态为 `PROJECT_ENV_DRIFT`。先恢复原环境，或另存迁移副本。静态锁无法核对正在使用的场景设置，查看 `inspect` 的 `unchecked_settings`。即使已核对的项目相同，仍需检查本机授权及关键帧。

运行 `python -B -m unittest discover -s tests/lockfile` 可验证纯 Python 读写和漂移诊断。实机渲染与旧工程重开需另行验证。
