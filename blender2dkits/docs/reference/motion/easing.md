# blender2dkits.easing

Remotion 的 `Easing`、`interpolate`、`spring`、`measureSpring`、`interpolateColors`，逐行从 `remotion` 4.0.547 的源码抄成 Python
（`dist/cjs/easing.js`、`bezier.js`、`interpolate.js`、`interpolate-colors.js`、`spring/index.js`、`spring/measure-spring.js`、`spring/spring-utils.js`），
再加几个把它们逐帧烘成关键帧的写入函数。数学部分不依赖 Blender（任何 Python 3 能跑）；`core` 只在写入函数里才导入。

```python
from blender2dkits import easing as E
E.interpolate(frame, [10, 40], [60, 0], easing=E.Easing.out(E.Easing.cubic), extrapolate_right='clamp')
E.spring(frame, 30, {'damping': 12, 'stiffness': 120})
E.key_spring(layer, 'opacity', (0, 40), config={'damping': 200})            # fps 取场景的
E.key_interpolate(layer, 'position', (0, 30), [0, 30], [(40, 40), (200, 80)], easing=E.Easing.out(E.Easing.cubic))
E.key_color(socket, 'default_value', (0, 40), [0, 10, 30], ['#ff0000', 'rgba(0,128,255,.5)', 'rebeccapurple'])
```

## 数学部分
| 函数 | 说明 |
|---|---|
| `Easing.linear ease quad cubic sin circle exp bounce` | 可调用对象 `t -> y`。`Easing.ease` 是 `bezier(.42, 0, 1, 1)`（和 CSS 的 `ease` 不同） |
| `Easing.poly(n) elastic(bounciness=1) back(s=1.70158) bezier(x1,y1,x2,y2)` | 返回 `t -> y`。`bezier` 连 Float32 采样表都照抄 |
| `Easing.in_(e) out(e) in_out(e)` | 和 Remotion 的 `in / out / inOut` 一样（`in` 在 Python 里是关键字，所以带下划线） |
| `Easing.spring(allow_tail=False, duration_rest_threshold=None, **config)` `step0` `step1` | 弹簧缓动（30 fps 虚拟时钟），`allow_tail` 时会让 `interpolate` 在 clamp 右端继续延长 |
| `interpolate(frame, input_range, output_range, easing=None, extrapolate_left='extend', extrapolate_right='extend', posterize=None, output='linear')` | 数值版 `interpolate`。多段、每段一个缓动（`easing` 可以是列表）、`extend / clamp / identity / wrap`、`posterize`、`output='perceptual-scale'` 都有。输出范围只收数；向量要逐分量算（写入函数帮你做） |
| `spring(frame, fps, config=None, from_=0, to=1, duration_in_frames=None, duration_rest_threshold=None, delay=0, reverse=False)` | `config` 键：`damping`(10) `mass`(1) `stiffness`(100) `overshootClamping`(False)。积分步骤和 Remotion 一样（逐帧推进，单步 `deltaTime` 上限 64 ms，阻尼比大于等于 1 用临界阻尼公式） |
| `measure_spring(fps, config=None, threshold=0.005)` | 弹簧稳定下来要几帧 |
| `interpolate_colors(frame, input_range, colors, easing=None, posterize=None)` | **在 sRGB 8 位 RGBA 空间逐通道线性插值**（不是感知空间），两端都 clamp。返回 `(r, g, b, a)`：r g b 取整成 0..255 的整数，a 保留 3 位小数，就是 Remotion 输出字符串 `rgba(r, g, b, a)` 里的数；`rgba_string(...)` 转成字符串。颜色写法：hex（3/4/6/8 位）、`rgb()`、`rgba()`、`hsl()`、`hsla()`、颜色名、`oklch / oklab / lab / lch / hwb` |
| `parse_color(color)` | Remotion 的 `normalizeColor`，返回 8 位 `(r, g, b, a)` |

## 和 `curves.value` 怎么分工
本模块是 Remotion 的移植，逐帧对拍 Remotion，适合要「和 Remotion 渲染一模一样」的场合。要按名字取一条动效曲线的值（`ease-out-expo`、`cinema`、`pop`、Blender 原生 `back-out`……），
给 numpy 手法或 3D 脚本用：`curves.value(name, t)` / `curves.remap(frame, f0, f1, name)`，纯 Python 不依赖 bpy，名字和 `anim.ease(curve=)` 完全一致，见 `docs/reference/motion/curves.md`。

## 写入函数（烘成逐帧 CONSTANT 关键帧）
每帧一个 CONSTANT 关键帧，每一帧都精确等于 Remotion 渲染出的值。`target, prop` 和 `core.key_table` 一样：节点插口（`prop='default_value'`）、`'opacity'`、`'position'`、`'blur'`、遮罩 / 圆环 / 线条的输入名、任意 RNA 属性（`'location'`、`'scale'`、`'color'`，值可以是元组）。
`origin`：Blender 帧号减去它得到 Remotion 的帧号（默认 0，场景从 0 开始时两边帧号一致；`<Sequence from={F}>` 写 `origin=F`）。

| 函数 | 说明 |
|---|---|
| `key(target, prop, frames, fn, origin=0)` | 对 `frames` 里每个整数帧写 `fn(frame - origin)`。其余写入函数都靠它 |
| `key_interpolate(target, prop, frame_range, input_range, output_range, easing=None, extrapolate_left=, extrapolate_right=, posterize=None, output='linear', origin=0)` | `frame_range=(首帧, 末帧)` 含两端。输出可以是数，也可以是等长元组（`'position'` 写 `(x, y)`）。范围外 Blender 保持首 / 末帧的值，所以 `extend` 只在 `frame_range` 里起作用，要延长就把 `frame_range` 放大 |
| `key_spring(target, prop, frame_range=None, config=None, from_=0, to=1, fps=None, duration_in_frames=None, duration_rest_threshold=None, delay=0, reverse=False, origin=0)` | `fps` 默认取场景的；`frame_range` 默认是 `origin` 到弹簧稳定的那一帧（`measure_spring`，或 `duration_in_frames`，再加 `delay`）。`from_ / to` 可以是元组 |
| `key_color(target, prop, frame_range, input_range, colors, easing=None, posterize=None, origin=0)` | 把 `interpolate_colors` 烘到颜色插口 / 颜色属性上，写 `(r/255, g/255, b/255, a)`，3 通道属性不写 alpha。`color_layer` 的颜色是写死的值，没有插口，要动画就用有颜色插口的节点，或者改用 `fx` 的颜色参数 |

## 什么时候不要烘表
Remotion 里这几个**本身就是三次贝塞尔**，直接用 `anim.ease(..., curve=)` 或 `anim.key_*(..., curve=)`，两个关键帧就够，也不必烘：
`Easing.linear` = `'linear'`；`Easing.ease` = `curve=(.42, 0, 1, 1)`（CSS 的 `ease-in`）；`Easing.bezier(a, b, c, d)` = `curve=(a, b, c, d)`。
`E.BEZIER_CURVES` 里有前两个。多项式、三角、`exp`、`circle`、`elastic`、`bounce`、`back`、`spring` 不是三次贝塞尔，必须烘表。
`Easing.out(Easing.cubic)` 之类**近似**成贝塞尔（比如 `(.33, 1, .68, 1)`）会有误差；要和 Remotion 逐帧一致就烘表。

## 和 Remotion 对得上的程度
`tests/easing/run.py` 用 node 直接加载真的 `remotion` npm 包（4.0.547，只读）导出参考值，再和 Python 比。包按这个顺序找：`REMOTION_CJS` 环境变量（指向包的 `dist/cjs`）、仓库里的 `node_modules`、仓库上一级的 `node_modules`、`~/.blender2dkits/node_modules`、全局 npm。没有 node 或找不到包时，这一段报 SKIP，下面 Blender 那段照跑。结果：
- 52 个缓动 x 79 个 t：最大绝对误差 2.2e-16；
- `interpolate` 568 种组合 x 69 帧（多段、缓动列表、四种外推、posterize、perceptual-scale、弹簧尾巴）：4.3e-14；
- `spring` 56 种配置（fps 30 / 60 / 24 / 12，from / to、durationInFrames、delay、reverse、overshootClamping、小数帧、负帧）共 7168 个值：3.6e-15；
- `measure_spring` 56 个配置：整数完全相等；
- `interpolate_colors` 456 个输出字符串：和 Remotion 的 `rgba(...)` 完全一致；
- Blender：关键帧曲线在每一帧等于 Python 值（误差 3e-8，那是 Blender 把关键帧值存成 float32），一次小渲染里弹簧不透明度最多差 0.42 级、位置边缘 0 px。

注意：Remotion 的 `spring` 在 fps 低于约 15.6 时单步被限成 64 ms，已照抄（fps 12 的配置在测试里）。
