> Developer test commands require the separate development checkout.
> 涉及 `tests/` 或 `tools/run_all.py` 的命令仅适用于开发仓。

# blender2dkits.shared_motion：一股动势带多层

一条运动曲线（动势）同时带动多个图层、相机或属性。每层乘自己的系数，系数可以为负。关键帧两侧的速度相同，跨切点也能接着走。

```python
from blender2dkits import core, shared_motion

m = shared_motion.by_speed([(1, (-30, 20)), (4, (-2, 1.3)), (120, (-2, 1.3))])   # 第 1 帧冲击，3 帧内收成匀速漂移（px/帧）
shared_motion.drive([(far, 0.3), (shards, 1.0), (streaks, -0.6)], m)              # 远层慢、近层快、反向层往回走
shared_motion.drive([(next_shot_shards, 0.5)], m)                                 # 下一镜的层挂同一条：方向不变，速度减半
shared_motion.key(cam, 'location', m, axes=[(0, 0, .004), (2, 1, -.004)])       # 另渲的 3D 镜头跟同一条运动走
print(m.describe())                                                        # 每段的起止速度和段内最快、最慢速度
```

## 为什么要它

`anim.key_*` 和 `anim.parallax` 的曲线是「从这一帧开始的那一段」的 CSS 缓动，每段各算各的，只保证位置接得上。
`ease-out` 一族每段结尾速度降到 0，连着摆几个关键帧，图层就在每个关键帧上刹停再起步。
PV 里常见的做法是一股动势带多层：
- 各层快慢不同，有的层反着走；
- 切进来的层直接带着速度，不从 0 起步；
- 切点前后方向延续，速度可以变。

`motion` 把这股动势做成一份数据，各层按系数订阅。

## 造一条动势

| 写法 | 用在哪 |
|---|---|
| `shared_motion.track(keys)` | 给位置关键帧 `[(帧, 值), ...]`，值是数或元组（`drive` 里是画面像素，y 向下）。 |
| `shared_motion.by_speed(keys, origin=0)` | 给速度关键帧 `[(帧, 速度), ...]`，单位 px/帧。两帧之间速度线性变化，位置精确积分。冲击接匀速漂移，用这个最直接。 |

**值的含义。** 动势的值是系数为 1 的图层在画面上的位移（像素，y 向下）。可以加第三个分量做缩放，静止时为 1。

**关键帧上的速度（`track(..., smooth=)`）：**
- `'steady'`（默认）：
  - 同向时，关键帧取两侧较慢那段的平均速度；转向时取 0。
  - 保证：段内速度不会掉到两端较慢者以下，不会冲过关键帧。
  - 效果：慢的漂移段保持匀速；夹在慢段之间的快段，把推力吃在段内（先快后收）。
- `'monotone'`：Steffen（1990）单调三次。
  - 多个关键帧的加减速更顺，适合镜头路径。
  - 短快段接长慢段时，慢段会先减速再回升。

**两端（`enter=` / `exit=`）：**
- `'auto'`（默认）：端段速度线性变化，像一次冲击慢慢收住，或自然停稳。
- `'keep'`：按端段的平均速度继续走。
- `'rest'`：从 0 起步，或停到 0。
- 也可以直接给速度，数或元组都行。

关键帧以外默认按端点速度直线外推，动势一直在走（`extrapolate='linear'`）；改成 `'constant'` 就停住。

**单个关键帧上的选项（第三项）：**
- `(帧, 值, {'v': 速度})`：钉住这一帧的速度。速度可以写数、元组、`'next'`（后一段的平均速度）或 `'prev'`。
- `{'v_in': ..., 'v_out': ...}`：故意让速度在这一帧跳变，比如切点上换节奏。
- `by_speed` 里用 `(帧, 速度, {'v_out': 新速度})` 做跳变。

## 挂上去

**`shared_motion.drive([(图层或组, 系数), ...], m, center=None)`**
- 系数可以是一个数，也可以是 `(gx, gy[, gz])`。
- 落点公式：`p' = center + s (p - center) + g · M(t)`；有缩放分量时 `s = 1 + (Z(t) - 1) · gz`，否则 `s = 1`。
- 和 `anim.parallax` 用同一个外层空物体 `<名>.parallax`。对同一个目标再调用 `drive` 或 `parallax`，会替换掉之前的设置。
- 图层自己的关键帧（`anim.key_*`、透明度等）不受影响，叠在上面。
- 返回驱动用的空物体列表。`shared_motion.info(layer)` 读回 `{'motion', 'gain', 'center'}`；`readback.describe` 的行里有 `motion` 一项。

**`shared_motion.key(目标, data_path, m, axes=[(分量, 动势轴, 系数), ...], rest=None)`**
- 给任意属性打同一条动势：3D 相机的 `location`、`camera.data` 的 `lens`、灯光、节点参数都行。
- `rest` 默认是属性的当前值。
- 两个分开渲染的镜头用同一条动势，切点上的速度就接得上。

**曲线怎么写进 Blender。** 每段写成一对贝塞尔关键帧，手柄放在段长的 1/3 和 2/3、斜率等于该点速度。这样 Blender 算出来的就是同一条三次曲线，没有烘焙。图表编辑器和 `keyframe_check` 看到的都是真曲线，人可以直接在界面里改手柄。

## 普通关键帧也能速度连续：`curve='smooth'`

所有接受 `curve=` 的地方都认 `'smooth'`，包括 `anim.key_*`、`anim.ease`、`core.key`、`fx` 参数关键帧。
这一段按 `'steady'` 规则取两端速度，所以连着摆的关键帧速度连续。
一条轨迹上的每一段都写 `'smooth'` 才能保证全程连续。只有一段时，等于匀速。

```python
for f, x, y in [(1, 100, 180), (6, 250, 180), (11, 340, 180), (16, 400, 180)]:
    anim.key_position(L, x, y, f, curve='smooth')      # 同样四个关键帧用 'ease-out-cubic'，会刹停再起步两次
```

## 渲染前的检查

`core.render` 出片前默认跑一遍 `keyframe_check.pre_render`：读场景里真实的 F-Curve，查关键帧之间刹停再加速。
只报这次要渲的那段帧里的问题；段外的只计数，不列出来。

- 结果打印成以 `[blender2dkits] keyframe_check` 开头的行；用 `tools/farm.py run` 出片时，也写进 `farm_report.md`。
- 环境变量 `BLENDER2DKITS_KEYFRAME_CHECK` 控制它：
  - `warn`（默认）：只提示，照常渲染；
  - `strict`：有问题就不渲染；
  - `off`：不跑。
- `BLENDER2DKITS_KEYFRAME_CHECK_JSON=路径`：把完整结果写成 JSON。

这项检查只在少数几个文件上回测过，见 `docs/reference/inspection/check.md`，所以默认不拦。它只看曲线有没有刹停，不判断好不好看。

## 测试

`python tools/run.py tests/shared_motion/run.py`。数学部分不装 Blender 也能跑，用纯 Python 加 NumPy。覆盖：

- **随机性质测试（600 条随机轨迹）：**
  - 关键帧精确命中；
  - `velocity()` 是 `at()` 的导数；
  - 关键帧两侧速度相同；
  - `'steady'` 段内不掉速、不冲过关键帧；
  - `'monotone'` 不冲过关键帧。
- **`drive`：**
  - 三层，系数 1、-0.6、(0.4, -0.3)，带缩放；
  - 求值几何对公式，帧间和关键帧以外都查，误差 ≤ 0.001 px；
  - 实渲质心误差 ≤ 0.6 px。
- **跨切点：**
  - 切点上的速度等于系数乘动势速度，方向不变；
  - `keyframe_check` 0 处问题。
- **对照：**
  - 同样四个关键帧用 `ease-out-cubic`，`keyframe_check` 查出 2 处；
  - 用 `'smooth'`，0 处，关键帧两侧速度相同。
- **其他：**
  - 3D 相机的 `location` 和 `lens`；
  - `drive` 替换 `parallax`；
  - `pre_render` 三种模式。
