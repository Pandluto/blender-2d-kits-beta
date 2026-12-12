> Developer test commands require the separate development checkout.
> 涉及 `tests/` 或 `tools/run_all.py` 的命令仅适用于开发仓。

# blender2dkits.dim：同一个形状的 2D 和 3D 两种形态

画面里一颗 2D 的四角星，同时也是一个 3D 四角星在 2D 上的投影。`dim` 从**一条轮廓**出发，生成两个东西：

- 2D 形态：`shape.path_layer`（平面图层，白色、描边、渐变都行）；
- 3D 形态：一个 Blender 实体（挤出、倒角、四棱尖锥或枕形），在固定相机下**投影逐像素落在 2D 形状上**；

再给你交接它们的办法（快切 + 白闪，或者连续地「立起来」），和 3D 态下充分用 Blender 的一套打光：玻璃折射、色散、软箱高光、曲线驱动的自转。
3D 结果烘成一个普通序列图层，和 2D 图层栈（z、混合、效果、蒙版、分组、不透明度关键帧）一起合成。

```python
from blender2dkits import anim, core, dim, fx

star = dim.star(960, 540, 240)                                    # 一条轮廓：SVG 路径 d + 多边形 contours
flat = dim.layer2d('star2d', star, fill='#ffffff', z=20)          # 2D 形态
solid = dim.solid_layer('star3d', star, (62, 152), z=21,          # 3D 形态，只在 62..152 帧存在
    rotation=dict(y=[(62, 0), (138, 360)]), rotation_curve=dict(y='cinema'),
    depth=[(62, 1), (138, 1), (152, 0)], mix=[(62, 1), (142, 1), (152, 0)],   # 152 帧落回扁平
    effects=[fx.ae_glow(threshold=0.9, radius=20.0, intensity=0.6)])
dim.cut(flat, solid, 62, flash_args=dict(frames=11, peak=0.92))   # 2D 关、3D 开、白闪
```

完整的 3 秒演示：`examples/08_star_2d_to_3d.py`。测试：`python tools/run_all.py --only dim`。

## 一、原理：投影怎么对齐

`layer3d` 的默认相机在 rect 中心的正前方，距离 `d = rect 宽 × 焦距 / 传感器宽 = 宽 × 50 / 36` 像素，所以 z = 0 的平面刚好 1:1 铺满 rect。

针孔相机把点 `(x, y, z)`（x、y 从光轴量起，z 朝向相机）投影成 `(x, y) · d / (d − z)`。一个有厚度的实体，凡是 z ≠ 0 的点投影都会偏大或偏小，轮廓就对不上 2D 了。

`dim` 的做法是**把几何预先反着扭一次**：设计时每个顶点想让它投影在哪，就放在 `(x, y) · (d − z) / d`、高度 z 的位置。于是在静止姿态下：

- 轮廓（前后两圈边）的每个顶点都精确投影到 2D 轮廓的对应点，不管挤出多厚；
- 侧壁沿视线方向，正对时面积为 0（看不到侧壁）；
- 尖锥的顶点投影在中心，所有刻面投影后恰好铺满 2D 形状；
- 代价：后圈边比前圈边大（演示里厚度 0.19R、距离约 930 px，大约 5%），几何是一个很扁的锥台。转起来看不出来；要更严格就把 `thickness` 取小。

`solid_mesh` 同时给出一份 `flat`：同样的顶点压到 z = 0、不扭。它是 3D 物体的形状键基准，`depth` 键在 0（扁平，逐像素等于 2D）和 1（立体）之间混合，这就是**连续过渡**。

对应的纯 numpy 检查（不用渲染）：`dim.overlap_error(outline, mesh, origin=, distance=)`：`rim_max` 是投影后的边缘顶点和 2D 轮廓顶点的最大距离（实测 1e-14 px），`outside_max` 是顶点之间的弦凸出 2D 形状多少（受 `tol` 限制，默认 0.4 px，实测 0.38 px）。

### 实测（演示用的 Cycles 烘焙帧，`examples/08_star_2d_to_3d.py` 自检）

| 项目 | 结果 |
|---|---|
| 网格边缘顶点到 2D 轮廓顶点 | 3e-14 px |
| 边上弦凸出 2D 形状 | 0.39 px（`tol=0.4`） |
| 静止姿态玻璃态 alpha 和 2D 覆盖率 | IoU 0.995，边缘像素平均差 0.14 个覆盖率（约 0.14 px），0 个像素差超过一半，内部最大差 0.09 |
| 扁平态（`depth=0`）alpha 和 2D 覆盖率 | IoU 0.995，数字同上 |
| 扁平态 3D 层换成 2D 层（152 帧到 153 帧） | 3D 层范围内平均差 0.04 个码值（8 位），最大 34（只出现在边缘像素） |
| EEVEE 草稿（`tests/dim`，R=110 的小星） | IoU 0.987，平均 alpha 差 0.0017：EEVEE 的 1.5 px 重建滤镜把边缘抹软了 |

## 二、轮廓

| 函数 | 说明 |
|---|---|
| `star(cx, cy, r, *, points=4, inner=None, curved=True, rotation=-90)` | 尖角在半径 `r`、第一个尖朝上（y 向下，-90°）。`curved=True`：每条边是一段二次曲线（控制点在两尖之间、半径 `inner·r`，默认 0.2），内凹的四角星；`curved=False`：直边星，内顶点半径 `inner·r`（默认 0.4），做出来是切面分明的宝石星 |
| `polygon(cx, cy, r, sides=6, *, rotation=-90)` | 正多边形 |
| `from_path(d, *, center=None, rule='nonzero', tol=0.1)` | 任意 SVG 路径（M L H V C S Q T A Z），每个闭合子路径是一个 contour；带洞的形状用 `rule='evenodd'` |
| `from_text(body, size, x, y, *, font=None, align='center', resolution=12)` | 文字轮廓，走 Blender 自己的字体引擎（要 bpy；`font` 给字体文件，不给就是 Blender 内置字体，只有拉丁字母）。洞（O 的中间）保留，`rule='evenodd'`；`d` 是直线折线（曲线展平到 0.1 px） |

`Outline` 有 `.d`（给 2D 用的路径）、`.contours`（给 3D 用的多边形）、`.center`（3D 物体的转轴和尖锥的顶点）、`.bounds`、`.to_dict()` / `Outline.from_dict()`（进 JSON，所以参数能记在图层上、readback 能读出来）。

## 三、2D 图层、3D 图层、交接

```python
layer2d(name, outline, fill='#ffffff', *, z=1, stroke=None, stroke_width=2.0, **kw)
solid_layer(name, outline, frames, *, rect=None, margin=None, engine='CYCLES', samples=64, z=1, opacity=1.0,
            blend='normal', effects=None, cache_dir=None, mode='pyramid', thickness=None, bulge=None,
            back_bulge=None, **params)
flash(frame, *, frames=9, peak=1.0, color='#ffffff', curve='ease-out-expo', rise=1, z=850,
      center=None, radius=None, name='Flash')
cut(old, new, frame, *, flash_args=None)
```

- `layer2d` 就是 `shape.path_layer`，多收的参数照传（`effects`、`opacity`、`blend`……），动画用 `anim.rig(layer, anchor=outline.center)` 后给枢轴打关键帧。
- `solid_layer` 把 `frames` 那几帧用 `dim_solid` 烘成透明 PNG 序列，返回普通 `core.Layer`。`rect` 默认是以轮廓中心为中心的正方形，边长约 `2.8 × 尖角半径`，保证偶数宽高、整像素位置（光轴落在整像素上，否则对不齐）；`margin` 再加宽，给光晕和旋转留位置（光晕是图层效果，会被 rect 切掉）。`**params` 就是 `dim_solid` 的全部参数。 `camera=` 传 `layer3d.camera_zoom(...)` 之类的相机字典，3D 态做推拉（默认是固定的 50 mm）；投影只有在默认光学（焦距 50）下才逐像素等于 2D，所以交接那一帧要让焦距回到 50。
- `flash` 是整帧白色层，不透明度先在 `rise` 帧里升到 `peak`（落在 `frame` 上），再沿 `curve` 在 `frames` 帧内衰减到 0。给 `center=(x, y)` 和 `radius` 就是带软边的圆形光爆。
- `cut(old, new, frame)`：硬切，`old` 到 `frame-1` 为止可见、`new` 从 `frame` 起可见（给两个图层的不透明度打硬关键帧，假设两边之前都没打过不透明度）；`flash_args` 非空时顺手加白闪并返回它。
- **连续过渡**：`depth` 和 `mix` 都落到 0，3D 物体就变回逐像素等于 2D 的扁平白色，再用 `cut(solid, flat, 帧)` 换回 2D（不用闪）。两个图层挂**同一份效果栈**（比如同一个 `fx.glow`），换层时画面不跳。

## 四、3D 态的参数（`dim_solid`，经 `solid_layer(..., **params)` 传入）

| 类别 | 参数 | 说明 |
|---|---|---|
| 造型 | `mode` | `'pyramid'`：四棱尖锥式刻面（星形轮廓，棱线伸向每个尖角）；`'pillow'`：内部点 + 约束三角剖分，高度按离边缘的距离（任意轮廓、带洞也行，文字用这个）；`'flat'`：只挤出 |
| | `thickness`、`bulge`、`back_bulge` | 侧壁厚度、前面和后面各鼓起多高（像素）。`solid_layer` 默认按尖角半径取 0.19 和 0.38，`back_bulge` 默认等于 `bulge` |
| | `table` | 金字塔顶的平台大小（0 = 尖顶；0.3 左右像钻石的台面） |
| | `bevel` | 边缘倒角宽度（像素，默认尖角半径的 0.012）。边缘因此多一圈亮线；侧壁高度大于两倍倒角时轮廓不变 |
| | `tol`、`step`、`profile` | 网格边缘精简误差（0.4 px）；pillow 的内部点间距；pillow 高度曲线指数 |
| | `smooth_angle` | 夹角大于它的边保持锐利（棱线），小于它的平滑着色 |
| 运动 | `rotation` | `[(帧, (rx, ry, rz))]`，度；或 `dict(x=[(帧, 度)], y=..., z=...)`，每个轴自己的关键帧。rx 俯仰、ry 绕竖轴自转、rz 在屏幕上顺时针滚转。三个轴是三层枢轴（滚转 > 俯仰 > 自转），各有各的时间 |
| | `rotation_curve` | 一条曲线、每段一条的列表，或 `dict(x=, y=, z=)`。自转大角度用 `'cinema'`，来回摆用 `'ease-in-out-sine'`（摆到最远处速度才为 0，是对的；同一个轴上别把两段 `cinema` 首尾相接，会停一下再加速） |
| | `scale`、`scale_curve` | `[(帧, s)]`，绕星心。例：切入后冲大 10% 再回落 |
| | `depth`、`depth_curve` | `[(帧, 0..1)]`：形状键，0 扁平（等于 2D），1 立体 |
| | `mix`、`mix_curve` | `[(帧, 0..1)]`：0 白色自发光（2D 的填充色），1 玻璃 |
| 外观 | `palette` | 颜色字典，见下 |
| | `material` | `dict(ior=1.55, roughness=0.02, dispersion=3.0, abbe=20, coat=0, specular=0.5)`。`dispersion` 是 Principled BSDF 的 Transmission Dispersion Scale（Cycles），色散的彩边靠它 |
| | `lights`、`light_gain` | 矩形软箱 `[dict(position=(x, y, z), size=(宽, 高), strength=, color=)]`，位置是离星心的像素（y 向上，z 朝相机），`strength` 是面板亮度。`None` = `default_lights`：左上前的大暖光、右侧冷色竖条、顶部细条、下方一个小硬点；`light_gain` 整体乘一个倍数。玻璃上的白色边线和闪点就是它们的反射 |
| | `spots`、`yaw`、`env_strength` | 环境里软圆的亮斑 `[dict(dir=, size=度, soft=度, strength=, color=)]`，`yaw=[(帧, 度)]` 让环境绕竖轴转，让高光扫过刻面 |
| 渲染 | `bounces`、`clamp`、`denoise` | 光线反弹数（默认 16，玻璃需要）、间接光限幅（压萤火虫）、降噪 |

颜色 `palette`（默认值是给亮蓝天底配的）：

| 键 | 默认 | 用在 |
|---|---|---|
| `flat` | `#ffffff` | 扁平态的颜色，**要和 2D 层的填充一致** |
| `tint` | `#bcdcff` | 玻璃底色（透过去的光被它染） |
| `sky_top` / `sky_mid` / `sky_bottom` | `#1a4ca8` / `#74b2ee` / `#b4d6f6` | 环境的竖向渐变。折射看到的是正后方（`sky_mid`），反射看到上下。**取背景的色板：`sky_mid` ≈ 背景在星位置的颜色，`sky_top` 比背景顶部深一档，`sky_bottom` 比背景底部亮** |
| `key` / `rim` / `accent` | `#fff4e0` / `#9fe2ff` / `#ffffff` | 软箱：主光暖白、边缘光冷色、硬点白 |

## 五、怎么接 2D 图层栈

3D 态烘出来就是 `sequence.sequence_layer`（`layer3d.scene_layer` 的返回值），所以：

- 前后层级靠 `z`（2D 星在 20，3D 星在 21，闪光在 850）；
- 混合方式、不透明度（`core.key_opacity`）、蒙版、分组、调整图层都照用；
- `effects=[...]`：整个效果栈在烘好的 RGBA 上算。光晕用 `fx.glow(...)`（按 alpha 外发光）和 `fx.ae_glow(threshold=0.9, ...)`（只有亮部发光，把玻璃上的高光晕开）；`fx.of(layer)[i].key('intensity', ...)` 照常打关键帧（演示里让 `ae_glow` 在落回扁平的过程里收到 0，免得和 2D 层的白色换层时跳变）；
- 3D 层只在你给的 `frames` 里存在，之外是透明。2D 形态的运动（进场、呼吸、退场）全用 `anim.rig` 和 `curve`，规矩同 `docs/reference/motion/curves.md`；
- 3D 层的位置也可以整体用 `anim.key_position` 移动，只要 2D 层同步移动，两者仍然重合。

交接位置（切入帧）要保证 2D 层此刻是**静止姿态**（缩放 1、旋转 0、没有偏移），3D 物体才从同样的姿态出发。演示里 2D 的停留动画（呼吸、轻晃）都在切走前一帧回到整 1.0 / 0。

## 六、渲染引擎、耗时

- **`engine='CYCLES'`（默认）**：玻璃要它。厚玻璃里的多次折射、内部反射、色散，EEVEE 做不出来（EEVEE 的屏幕空间折射只有一层、没有色散）。`dim_solid` 自己选 GPU（OptiX、Metal、CUDA、HIP、oneAPI，找不到才用 CPU；环境变量 `BLENDER2DKITS_CYCLES_DEVICE=CPU` 强制 CPU），固定种子、OpenImageDenoise 降噪，所以逐帧噪点图案不乱跳。
- **`engine='EEVEE'`**：草稿用，只带一层光线追踪折射、没有色散，看姿态和节奏够了。`tests/dim` 全程跑 EEVEE，28 秒。
- 实测（演示：rect 672×672，64 采样加降噪，91 帧）：Mac（M5 Air，Metal）约 1.3 秒一帧，整段 2 分钟；本机主合成（1080p 60 fps 180 帧，EEVEE 加 2D 图层，3D 命中缓存）约 70 秒。
- Cycles 算重活，渲染前先确认显卡空闲（设了 `BLENDER2DKITS_PRE_RENDER_HOOK` 就按它的结果）。需要放到别的机器上烘时，**缓存键不含机器**，把那台机器的缓存文件夹拷回本机同名位置，本机跑整段时就是缓存命中（`layer.bake['rendered'] == 0`）。演示脚本支持 `STAR_BAKE_ONLY=1 STAR_CACHE=目录`。
- 缓存键包含：参数、rect、引擎、采样、Blender 版本、时间线和 `dim.py` 的源码哈希（`solid_layer` 自动传 `cache_token`），所以改了 `dim.py` 就会重烘；Mac 和本机的 `dim.py` 必须是同一份字节。

## 七、常见坑

1. **rect 要偶数宽高。** 光轴（rect 中心）落在半个像素上，投影就整体偏 0.5 px。`solid_layer` 默认已经保证，自己给 `rect=` 时会检查。
2. **只有静止姿态才重合。** 旋转、缩放、`depth` 在 0 和 1 之间的中间值，3D 都不再等于 2D；`depth` 中间值只是线性混合，没有再按透视扭。
3. **白闪盖住交接。** 切入那一帧闪光峰值 0.92，3D 在下面；要在切入帧量重合，直接读烘好的 PNG（见演示自检），别从合成帧量。
4. **效果栈要两个形态一致。** 2D 层挂了投影、3D 层没挂，换层时会跳。有些效果（`ae_glow` 在白色扁平态会晕开）需要像演示那样在交接前把强度键到 0。
5. **玻璃的 alpha 是 1。** 透明胶片下，折射看到的世界只影响颜色，不影响轮廓覆盖率，所以 3D 层的 alpha 等于 2D 形状；想要半透明的玻璃效果，降低图层 `opacity` 或用 `blend`。
6. **背景不进烘焙。** 折射的是 3D 场景里的程序化天空环境，不是 2D 图层里的渐变。把 `palette` 的 `sky_*` 配得接近背景，玻璃才像「放在那片天空前」。
7. **字体。** `from_text` 默认字体只有拉丁字母；中文要给 `font=` 一个字体文件路径（本机字体放在 `BLENDER2DKITS_FONT_DIRS`）。
8. **曲线边的三角面。** `curved=True` 的星边是弧，网格边缘用 Douglas–Peucker 精简成折线，弦最多凸出 `tol`（0.4 px）；要更精确调小 `tol`（面数会变多）。直边星（`curved=False`）没有这个误差。
9. **Cycles 慢在第一次。** Mac 上首次 Cycles 渲染要编译 Metal 内核 1–2 分钟；之后几秒内开始。

## 八、落实「每加一项功能都要做到的事」

- 一个入口：`solid_layer`，底下是注册给 `layer3d` 的构建器 `dim_solid`；
- 参数记在图层上：`k2d_dim` 存轮廓和矩形，`k2d_source` 存全部参数，`readback.describe` 能读出来；
- 一个测试：`tests/dim`；
- 一段文档：本文。[技术速查](../../quick-reference.md) 第 2、4、6 节有入口。

没有做成 `blender2dkits.<名字>` 节点组：材质和环境在烘焙用的私有场景里，不在主合成里，Blender 界面里没有可以拖的节点组。材质、灯光、环境都通过 `material=`、`lights=`、`palette=`、`spots=` 这几个参数调，见第四节。
