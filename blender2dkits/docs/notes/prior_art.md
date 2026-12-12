# 别的开源项目里值得借的

2026-12-02 调研了一批 Blender 2D、动效、AE 桥接类插件。方法是读 GitHub 上的源码、manifest 和许可证，没有安装或运行。extensions.blender.org、docs.blender.org、developer.blender.org 当时从本机连不上，涉及它们的说法没在原页核实。详细报告（A、B、C 三份）没有随仓库发布。

总原则：**只借设计和数据格式，自己重写。** 调研时许可证还没定，所以这样定的；之后（2026-12-02）定为 GPL-3.0-or-later，拷 GPL 代码在许可上已经允许（保留署名）。但这些功能大多几十行就能重写，按我们的约定（像素、帧、CSS 颜色、可读回）重写仍然更合适。

## 结论速览

| 项目 | 是什么 | 许可 | 借什么 |
|---|---|---|---|
| Frame By Plane（Cre-Pan） | 2D 图层、效果栈、蒙版、序列插件，5.2–5.4 | GPL-3.0+ | 图层面板、拖拽排序、效果栈界面、蒙版运算、ping-pong、剪贴到下层、像素化、多平面视差（全部借设计） |
| MP_Comp（MomoPTFL） | 100 多个合成节点组的 .blend 资产库 | CC0 | 投影节点组可作参考；其余和我们的缺口对不上 |
| Blender 5.x VSE 合成器 | 条带修改器、场景效果列表 | Blender 本体 | 节点组接口约定（已写进 [compositor_nodes.md](compositor_nodes.md#节点组的接口约定)） |
| after-effects-to-blender-export（adroitwhiz） | AE 脚本导出 JSON，Blender 端导入 | AE 脚本 CPAL-1.0，Blender 端 GPL-3.0+ | JSON 字段和 AE 缓动换算公式；自己写导出脚本 |
| Commotion（mrachinskiy） | 批量错开关键帧 | GPL-3.0+ | `stagger` 的思路 |
| Bezier Curve Editor（IcedDog） | 关键帧手柄的贝塞尔编辑 | GPL-3.0+ | cubic-bezier 和手柄的互相换算（我们缺读回） |
| psd-tools | 读 PSD 的 Python 库 | MIT | 可以直接作为可选依赖，做 PSD 分层导入 |
| COA Tools 2（Aodaruma） | 切片骨骼动画 | GPL-3.0+ | 只参考它的精灵 JSON 格式；骨骼不做 |

## 清单里不实或有误的说法

- **BlendShop、LayerComp 不存在**这样的 Blender 插件。同名项目一个是网店，一个是 Photoshop 脚本。
- Frame By Plane 不是老项目：2026-05 创建，八成提交由 AI 协作完成，9 星，单人维护。
- `ndee85/coa_tools2` 不存在。原作 `ndee85/coa_tools` 只支持 Blender 2.7x；`coa_tools2` 是 Aodaruma 的重写版。COA Tools 2 也不直接导入 PSD，要先用 Photoshop 脚本导出精灵图和 JSON。
- Geo-Mo 2D 是付费的几何节点素材包，不是插件。Commotion 改的是关键帧和 NLA 的时间偏移，不是几何节点工具。
- "Motion Flow"有两个同名的付费商品。
- BlenderAe 主要方向是 Blender→AE，AE→Blender 只带空物体、平面、相机和变换，要开着 AE。
- after-effects-to-blender-export 的许可不是单一 GPL：AE 脚本部分是 CPAL-1.0。
- SPA 2D 依赖 SPA 自己改过的 Blender 分支，停在 3.3，官方不维护。
- 调整条带和整套混合模式在 VSE 里 4.5 就有，不是 5.x 新增。

## 要吸收的，按落点排

### 动画驱动

- **错开 `stagger(layers, key, step, group, seed)`**：按排序键（位置、名字、随机种子）排列图层，每 N 个一组，组间加时间偏移，平移关键帧和手柄。来自 Commotion 的思路，约 100 行，重写。
- **缓动读回**：从 F 曲线相邻两个关键帧的手柄算回 CSS cubic-bezier 的 (x1, y1, x2, y2)，供 `describe` 输出。正向写入 `handle_right = (f0 + x1·df, v0 + y1·dv)`、两端手柄设 FREE，我们已经能写。弹性、弹跳直接用 Blender 原生的 `ELASTIC`、`BOUNCE` 插值。
- **序列 ping-pong 和播完停在末帧**：预先算好帧号表，按 `相对帧 % 总长` 查表。首尾帧是否重复播放要写进契约。

### 图层效果和蒙版

- **像素化**：UV 乘格数、取整、加 0.5、再除回去；按像素格大小定义（不是格数），放在着色器阶段。
- **蒙版运算**：一层上多个蒙版，按加、减、交、差的顺序合成。我们现在一层只能叠一个。
- **剪贴到下层**：一键把下面一层当轨道蒙版。我们已有轨道蒙版，缺的是这个快捷写法。我们用正交像素相机，不需要它那套相机射线求交。
- **烘焙阶段的坑**（Frame By Plane `effect_bake.py` 的文档串）：预乘和直通 alpha、线性和 sRGB 之间转换、贴图 alpha 保持连接以免边缘变暗。

### 合成结构

- **多平面视差**：不引入真透视。做成关键帧生成器：给相机的平移和缩放，按每层的深度系数算出各层的位移关键帧。

### 搬运层

- **AE 项目导入**：用户在 AE 里跑一次我们的导出脚本，得到 JSON，之后全自动。字段在 adroitwhiz 的基础上（层名、父子、入出点、位置、旋转、锚点、缩放、不透明度、关键帧和 speed/influence 缓动、hold）补上混合模式、蒙版（路径、羽化、模式）、文字层（内容、字体、字号、字距）、基础形状、预合成。AE 的像素坐标、左上原点、帧率和我们一致，不用换算 3D 单位。缓动换算：水平手柄 `x ± 帧距 × influence/100`，竖直手柄 `y ± speed × influence/100 × 帧距秒数`。导出脚本自己写，不拷 CPAL 代码。
- **PSD 分层导入**：psd-tools 读出每层的位置、混合模式、不透明度、显隐、组、蒙版，对应 `image_layer` 和 `group`。
- **Lottie JSON 子集导入**：bodymovin 能从 AE 导出形状、蒙版、文字和贝塞尔缓动，格式公开。没有能借的开源导入器（python-lottie 是 AGPL，只能当外部工具），自己解析一个子集，作为 AE 导入的低门槛替代。

### 界面（路线第 4 阶段）

Frame By Plane 的界面做法是现成的参考：
- 图层列表用 UIList，分"固定区域 + 可配置列"（预览、剪贴开关、名字、solo、显隐、锁）。draw 函数只画不改数据；会改集合的操作延后到绘制结束，避免 Blender 通知期间崩溃。行用稳定的 uuid，不用下标。
- 拖拽排序：每行一个 `GRIP_V` 按钮，调一个 modal 算子。拖动时不改底层数据，只换显示用的影子行，松手才提交，撤销只记一步。
- 效果栈：一个注册表声明每种效果（id、类别、阶段、参数、图标），实例带 uuid，同一效果可加多次；每行有勾选、solo、显隐、挂蒙版、拖拽柄。注册表这一份元数据同时驱动界面、参数校验和 `describe`。

## 不吸收的

- Frame By Plane 的代码本身（GPL，耦合重，绑 5.2–5.4 内部行为）、它的 Grease Pencil 工具、Lattice 木偶、几何节点网格效果、六语言翻译。
- Frame By Plane 的 25 次采样螺旋模糊：是近似算法，不按 σ 精确，我们已有可测 σ 的模糊。
- MP_Comp 整库打包：30 MB 二进制，每版换目录名。以后如果要用，做成用户自己放的可选外部库，按名字追加。
- COA Tools 2 的骨骼、自动网格、形态键：我们是图层模型，不做绑定。
- SPA 全部、BlenderAe（付费、闭源、要开 AE）、付费的几何节点素材包。

## 比"给 agent 用"弱在哪

这些项目都是给人点界面用的，这正是我们的差异化所在：
- 没有脚本接口文档，只能调依赖上下文的 `bpy.ops.*` 算子，后台模式下有的模块根本不加载。
- 没有场景读回：数据散在物体属性里，没有 `describe` 这样的东西。
- 单位是 3D 世界单位，没有像素坐标和 CSS 颜色约定。
- 测试偏向生命周期和界面重绘，没看到对效果输出做像素误差对比的测试。

## 许可证提醒（不是法律意见）

- Blender 官方的立场是 `import bpy` 的脚本按 GPL 处理，扩展平台也只收 GPL 兼容的许可证。我们已定为 GPL-3.0-or-later（2026-12-02）。
- CC0（MP_Comp）对我们没有任何义务。
- MIT（psd-tools）可以直接依赖。
- CPAL（AE 导出脚本）有署名展示义务，不拷。
- AGPL（python-lottie）只能当外部工具调用，不内嵌。
