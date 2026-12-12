# 离线分享一个插件

收到含多个独立插件的 ZIP 时，先看[频道安装、更新与退版](channels.md)。同一个安装命令会识别两种格式。

## 作者导出

先在复盘里选出能独立复用的做法。新建独立目录，准备[声明](plugin-spec.md)、入口、说明和一个可运行的例子。用 `pack-files.txt` 每行列一个要分享的相对文件，使用正斜线。`plugin.json` 自动带入。选择文件不接受通配符，未列出的私稿留在原项目。作者仍需确认内容、素材许可和适用条件。

用仓库里的[最小示例插件](../templates/minimal-plugin/)演练，输出目录要已存在，输出文件必须是新文件。

```text
python tools/b2d.py pack templates/minimal-plugin --dry-run
python tools/b2d.py pack templates/minimal-plugin --output ../example.zip
```

ZIP 只有一个与包名相同的根目录。检查显式清单、入口、说明和资源，拒绝链接、路径冲突及常见私密或生成文件，最多 4096 项、单文件 128 MiB、总计解压后 512 MiB。打包不联网，不发送文件。目录直接安装若没有选择清单，则把它当作完整发布目录。

## 接收者先检查

```text
python tools/b2d.py install ../example.zip --dry-run
python tools/b2d.py install ../example.zip --json
python tools/b2d.py show example/minimal-plugin
python tools/b2d.py doc example/minimal-plugin
```

查看包 ID、来源、入口、版本、文件列表、依赖和摘要，独立核对作者和代码。`origin_id` 标记本机的这份来源，摘要用来核对文件内容。两者都不能证明作者身份。含代码的新包默认禁用且未授权。纯说明包可以直接检索。授权的 Python 拥有运行进程的文件访问权限，Kit 不提供沙箱。

仅当确实同意运行这份代码时才替换下列占位符。每个可执行依赖独立授权。

```text
python tools/b2d.py trust example/minimal-plugin --source <origin_id> --digest <digest>
python tools/b2d.py enable example/minimal-plugin
python tools/b2d.py search "渐退色彩"
```


## 维护本机副本

```text
python tools/b2d.py list
python tools/b2d.py disable example/minimal-plugin
python tools/b2d.py update example/minimal-plugin --from ../new-example.zip --dry-run
python tools/b2d.py remove example/minimal-plugin --dry-run
python tools/b2d.py remove example/minimal-plugin
```

- `disable` 保留文件和授权。`untrust <id> --source <origin_id>` 单独撤销许可。更换 ZIP 后要重新核对授权。`update` 保留禁用选择，旧版可以用原 ZIP 再次显式安装更新。
- 查看预检列出的依赖者。重新授权前受影响的包可能暂时不可用。若操作会破坏依赖，只有明确接受影响后才使用 `--allow-breaking`，不会级联删除。
- `remove` 仅删除与安装摘要匹配的受管副本和对应本机状态。原 ZIP、开发目录、作品和运行记录都保留。中断后使用 `recover` 回退未完成的事务。若另有人改过配置或文件，先保留双方的内容，核对后再恢复。
- `dev-add <dir>` 登记本地源目录，`select <id> --source <origin_id>` 消解同名冲突。登记和选择都不授予执行权。开发目录自行维护，不能通过 `remove` 删除。

