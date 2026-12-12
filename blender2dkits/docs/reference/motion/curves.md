# 动效曲线：先选用途，再选曲线

普通 Python 装有 NumPy 时，可以直接调用 `curves.value`、`speed_profile` 和 `preview_png`，无需 Blender、`easing` 或 `check`。预览返回写出的 PNG 路径（`pathlib.Path`），图中保留曲线名和刻度。

曲线写在**起点关键帧**上，时长是两个关键帧的帧差。下面的帧数都按 **60 fps** 给；30 fps 减半。

```python
from blender2dkits import anim, curves
anim.ease(badge, 'scale', [(1, (.75, .75, 1)), (15, (1, 1, 1))], 'pop')   # 一段
curves.preview_png(['pop', 'settle', 'ease-out-expo'], 'badge-curves.png')  # 看形状和速度
```

**CSS 的 `ease` / `ease-in` / `ease-out` / `ease-in-out` 四种都偏软**（`ease-out` 起步速度只有平均速度的 1.7 倍，落地拖得很长），
做 PV 进场不够利落。进场优先 `ease-out-expo` / `ease-out-quint` / `cinema`；它们是本库里的现成名字，不用自己写贝塞尔。
默认值不变：`core.key` 默认硬切，`anim.key_scale/rotation/position` 默认 `linear`，不写 `curve=` 就不缓动。

## 一、先选用途

| 用途 | 推荐曲线 | 帧数（60 fps） | 说明 |
|---|---|---|---|
| 进场（元素从屏外或缩小状态到位） | `ease-out-expo` | 14–24 | 第一帧就跑出去，落地干净。标题、色块、卡片的默认选择 |
| 进场，要稳一点 | `ease-out-quint` / `ease-out-quart` | 16–30 | 比 expo 少一点冲劲，落地拖得更长 |
| 进场，大面积或重物 | `ease-out-cubic` / `glide` | 18–32 | 慢而稳；`glide` 先走大半程再滑行 |
| 出场 | `ease-in-cubic` | 10–16 | 起步慢、离场快。要更急用 `ease-in-quint` / `ease-in-expo`（8–14）或 `whip` |
| 停留时的慢漂 | `drift` | 60–240 | 几乎匀速，速度只比平均高 16%。不要用 `ease-in-out` 做漂移，中间会有明显的快慢 |
| 强调弹出（徽章、通知、数字） | `pop` | 14–24 | 冲过终点 7.4% 再回来，用在 scale 或 position 上 |
| 强调，小幅回弹 | `settle` | 18–30 | 只冲过 0.7%，拖拽的卡片落位用 |
| 蓄势再走 | `anticipate` | 20–32 | 先反向退一点 |
| 急刹 | `brake` | 14–24 | 起步即极快、立刻收住，接住滑动的东西 |
| 掉落、反复弹 | `bounce-out`（原生） | 32–56 | 落地多次小回弹 |
| 3D 运镜（推、拉、摇、换视角） | `cinema` / `cinema-push` / `cinema-long` | 56–120 | 非对称 S 曲线，见第二节 |
| 3D 镜头变焦 | `anim.ease_lens`（对 1/lens 走曲线） | 同运镜 | 见第三节 |
| 变速（快进—慢展—快出） | `curves.ramp(...)` | 整段 90–240 | 见第四节 |
| 循环 | 转圈用 `linear`；呼吸用 `ease-in-out-sine` 来回 | 每程 48–120 | |

过冲（`pop`、`back`、`elastic`）适合 scale 和 position；透明度到 0 和 1 会被截住，看不到过冲。

进场、停留、出场在一个属性上连着做，用 `anim.in_hold_out`（见 `docs/reference/motion/anim.md`）：

```python
anim.in_hold_out(title, 'location', frames=(1, 20, 150, 166),
                 values=((-6, 0, 0), (0, 0, 0), (.4, 0, 0), (7, 0, 0)),
                 curves=('ease-out-expo', 'drift', 'ease-in-cubic'))
```

## 二、实测速度表

数字来自 `speed_profile` 在 1001 个采样点上的结果。「峰值」是最快瞬间的速度，单位是平均速度的倍数；「位置」是峰值出现在整段时间的哪个比例；
「到 90%」是走完 90% 变化用了整段时间的多少。

| 曲线 | 速度峰值 | 峰值位置 t | 起步速度 | 到 90% 用时 |
|---|---|---|---|---|
| `ease-out`（CSS） | 1.71× | 0 | 1.71× | 0.74 |
| `ease-in-out`（CSS） | 1.72× | 0.50 | 0 | 0.78 |
| `ease-out-cubic` | 3.03× | 0 | 3.03× | 0.54 |
| `ease-out-quart` | 3.99× | 0 | 3.99× | 0.44 |
| `ease-out-quint` | 4.54× | 0 | 4.54× | 0.37 |
| `ease-out-expo` | 6.24× | 0 | 6.24× | 0.33 |
| `ease-in-cubic` | 3.03× | 1 | 0 | 0.97 |
| `ease-in-expo` | 6.24× | 1 | 0 | 0.98 |
| `pop` | 7.38× | 0 | 7.38× | 0.20（冲过 7.4%） |
| `settle` | 5.26× | 0 | 5.26× | 0.33（冲过 0.7%） |
| `drift` | 1.16× | 0.50 | 0.74× | 0.88 |
| **`cinema`** | 3.76× | **0.375** | 0 | 0.63 |
| **`cinema-push`** | 3.38× | **0.334** | 0 | 0.62 |
| **`cinema-long`** | 3.66× | **0.411** | 0 | 0.65 |

### cinema：电影运镜曲线

`cinema` = `cubic-bezier(.58, 0, .14, 1)`。非对称 S：前 10% 的时间温和起势（起步速度 0），速度峰值落在整段的 **t = 0.30–0.44**，
之后是很长的丝绒收尾。对称的 `ease-in-out` 峰值在正中间，收得太早；`ease-out` 起步就是最大速度，3D 换视角会被「猛扯一下」。

| 名字 | 控制点 | 峰值位置 | 用在 |
|---|---|---|---|
| `cinema` | (.58, 0, .14, 1) | 0.375 | 默认。主推拉、换视角、主转场，56–90 帧 |
| `cinema-push` | (.5, 0, .14, 1) | 0.334 | 起势更早，推近、快一点的运镜，40–70 帧 |
| `cinema-long` | (.62, 0, .18, 1) | 0.411 | 起势更慢，大幅拉远，70–120 帧 |

3D 镜头用 `cinema` 的例子（`anim.ease` 可以直接给 Blender 3D 物体和数据打关键帧）：

```python
from blender2dkits import anim
anim.ease(cam, 'location', [(1, (0, -10, 2)), (73, (0, -4, 2))], 'cinema')   # 相机位置
anim.ease_lens(cam, [(1, 24), (73, 50)], 'cinema')                           # 焦距，按 1/lens 走曲线
```

`layer3d` 的相机也一样：`layer3d.camera_dolly_zoom(..., curve='cinema')`、`layer3d.camera_zoom(...)`，见 `docs/reference/scene_3d/layer3d.md`。

## 三、变焦用 1/lens，不要直接插值焦距

直接在 `lens`（毫米）上插值，推近会前重后轻：24 mm 推到 50 mm（36 mm 传感器），按线性时间走，前 25% 的时间已经吃掉 37% 的视场角变化，按 1/lens 插值是 22%。
按 `cinema` 走到一半时间，直接插值的焦距是 43.8 mm，按 1/lens 是 39.8 mm。
`curves.optical_zoom(keys, curve, step)` 返回按 1/lens 采样的焦距关键帧（每 `step` 帧一个，线性插值），
`anim.ease_lens(camera, keys, curve='cinema', optical=True)` 直接打到相机上。`optical=False` 才是普通的焦距 F 曲线（要手调手柄时用）。
带位置推拉的「希区柯克变焦」（dolly zoom）不需要这个：位置和焦距按同一条曲线走，比例始终守恒。

## 四、变速：快进—慢展—快出

`curves.ramp` 用「时间份额、进度份额、曲线」描述每一段，返回一个 时间→进度 的函数。份额各自按总和归一，写 `(1, 6, ...)` 和 `(2, 12, ...)` 一样。

```python
from blender2dkits import curves, anim
r = curves.ramp([(1, 6, 'ease-out-expo'),     # 前 20% 的时间走 60% 的路：快进
                 (3, 1, 'linear'),            # 中间 60% 的时间走 10%：慢慢展开
                 (1, 3, 'ease-in-cubic')])    # 最后 20% 的时间走 30%：快出
r(0.5)                                        # 时间走到一半，进度 0.65
keys, per = r.keys(1, 181, 0, 12)             # 181 帧里从 0 到 12，带三段曲线
anim.ease(layer.obj, 'location', [(f, (v, 0, 0)) for f, v in keys], per)
```

一维属性直接 `anim.ease(target, prop, *r.keys(f0, f1, v0, v1))`。`r.speed()` 给出各处速度（1 = 匀速）：这个例子慢展段 0.17 倍，进段峰值 18.6 倍，出段峰值 4.5 倍。
各段在接缝处的速度不一定相等（上例中慢展段起步 0.17 倍，前一段结束时速度是 0）。要接缝无顿挫，用 `r.speed()` 看接缝两侧，再换曲线或调份额。

## 五、numpy 手法怎么接曲线

numpy 手法（`kits/*.py` 里的 `reveal`、`phase`、`scroll_px`、`progress`）只收 0 到 1 的数，不会替你缓动。直接传帧号除以总帧数就是匀速。先过曲线再传：

```python
from blender2dkits import curves
reveal = curves.remap(f, 10, 28, 'ease-out-expo')            # f<10 为 0，f>28 为 1
scroll_px = curves.remap(f, 0, 120, 'cinema', 0, 480)         # 120 帧里从 0 滚到 480 px
phase = curves.value('ease-in-out-cubic', (f % 60) / 60)     # 已经是 0 到 1 的进度时用 value
```

- `curves.value(curve, t)`：`t` 是 0 到 1 的进度，可以是数或 numpy 数组，超出范围会截到 0..1。纯 Python，不需要 bpy。
- `curves.remap(frame, f0, f1, curve, v0=0, v1=1, clamp=True)`：直接给帧号。`clamp=False` 时区间外按曲线端点的速度继续直线延伸。
- 支持：`PRESETS` 里所有名字、`'linear'`/`'ease'` 等 CSS 名字、Blender 原生名（`'back-out'`、`'elastic-out'`、`'bounce-in-out'` 等）、4 元组、
  `'cubic-bezier(...)'`、`('elastic-out', {'amplitude': 1.2, 'period': 6})`。
- 与 Blender 自己的 F 曲线对拍（2 个关键帧、30 帧、单位变化量）：47 条贝塞尔曲线最大误差 5.2e-5，32 条原生曲线最大误差 9.2e-7（`tests/curves`）。
- 原生 `elastic` / `bounce` 按「单位变化量、30 帧」计算，和 `preview_png` 一致；周期的单位是帧，换了总帧数周期不会跟着变。

## 六、预设名与原生关键帧

24 个 Penner 风格贝塞尔预设用 easings.net 的 CSS 控制点：`ease-in-` / `ease-out-` / `ease-in-out-` 加
`sine`、`quad`、`cubic`、`quart`、`quint`、`expo`、`circ`、`back`。驼峰写法也行，回读时统一成 `ease-out-cubic`。
其他预设：`pop`、`settle`、`snappy`、`gentle`、`anticipate`、`whip`、`drift`、`glide`、`lift`、`brake`、`easy-ease` 三个，以及 `cinema`、`cinema-push`、`cinema-long`。

要用 Blender 自带的公式，写族名在前：8 个族加 `bounce`、`elastic` 都支持 `-in`、`-out`、`-in-out`，
例如 `back-out` 在起点关键帧上选 **Back / Ease Out**。每段只要两个关键帧，原生参数在图表编辑器里可以改。

| `curve=` 的写法 | 效果 |
|---|---|
| `'elastic-out'` | 阻尼振荡 |
| `('elastic-out', {'amplitude': 1.2, 'period': 6})` | 振幅（属性单位）、周期（帧） |
| `{'name': 'back-out', 'back': 2.2}` | 无量纲过冲系数，越大冲得越远；输入里的 `amplitude` 也会设成 `back` |

### AE 速度和影响

| AE 命令 | 要写的曲线段 |
|---|---|
| 缓动（F9） | 两个已缓动关键帧之间用 `easy-ease` |
| 缓入（Shift+F9） | 到所选关键帧的那一段用 `easy-ease-in` |
| 缓出（Ctrl+Shift+F9） | 离开所选关键帧的那一段用 `easy-ease-out` |

AE 里「缓入 70%」是入手柄伸过整段的 70%：在前一个关键帧上用 `curves.ae_ease(out_influence=0, in_influence=70)`。
要 CSS 那样从静止开始加速，选 `ease-in` 一族。

标量变化量 D、时长 T = duration_frames / fps 秒，a = out_influence / 100，b = in_influence / 100，手柄为
`(a, a * out_speed * T / D)` 和 `(1-b, 1 - b * in_speed * T / D)`。速度是带符号的「属性单位每秒」，下降的值速度为负。
速度不为零时要给 D、duration_frames 和 fps；端点速度为零只要影响值。

## 七、读图和调整

`preview_png` 的数值图是完成的比例，高于 1 是过冲；速度图是带符号的速度除以平均速度，2 表示比平均快一倍，低于 0 表示倒退。两张图都从头画到尾。
`speed_profile(curve, n)` 给 n 个等间隔的有限差分斜率（含两端）；`describe(curve)` 报采样出的速度峰值，贝塞尔曲线另给 AE 手柄等价值。
三者在纯 Python + NumPy 下运行。原生 elastic 的预览按单位变化量、30 帧算，实际振幅和周期取决于关键帧的值和帧数。

在 Blender 里：选中动画物体（锚点变换选它的枢轴空物体），打开图表编辑器，选通道和起点关键帧，按 **T** 选插值。贝塞尔曲线拖起点的右手柄或终点的左手柄；
原生曲线打开侧栏（**N**）改当前关键帧的缓动和参数。之后脚本在该通道上再插关键帧会按记录重建曲线，手改的结果要同步改脚本。

## 实战避坑标记

- 一条轨迹过好几个关键帧，每段都写 `curve='smooth'`：关键帧两侧速度相同，段内不掉速（`docs/reference/motion/anim.md`）。多层共用一股动势、跨切点接着走，用 `shared_motion.drive`（`docs/reference/motion/shared_motion.md`）。`curves.value('smooth', t)` 单独一段等于匀速，它的形状要靠前后关键帧才定。
- 高速滑入接非零巡航（`v_cruise != 0`）须用单条 C² 连续减速曲线。用接缝两侧的逐帧位置检查速度与加速度；先 ease-out 刹停归零再接二次加速会出现顿挫。
- 静帧角色卡保持姿态稳定，去掉没有叙事依据的程序化呼吸缩放和上下晃动。
- 不要在 3D 大角度甩镜或主视觉退镜上用 `1-(1-t)^5` 这类第 1 帧就跳走大半程的曲线，也不要用 36 帧左右的短弹簧；用 `cinema` 一族，给足 56 帧以上。
