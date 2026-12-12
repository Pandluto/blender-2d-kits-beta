> Developer test commands require the separate development checkout.
> 涉及 `tests/` 或 `tools/run_all.py` 的命令仅适用于开发仓。

# blender2dkits.primitives

插件可以从这里导入颜色、参数和节点函数。普通 Python 进程可以直接用标量和 CSS 颜色。数组运算按需加载 NumPy。构造节点时需要 Blender 和 [core.Graph](../composition/core.md)。

## 颜色和静态参数

```python
from blender2dkits import primitives as p

r, g, b, a = p.parse_rgba('rgb(255 65 0 / 50%)')
linear = p.srgb_decode(g)
assert abs(p.srgb_encode(linear) - g) < 1e-6
y = sum(c * k for c, k in zip((r, g, b), p.luma_weights()))
mode = p.choice_normalizer('blend', ('soft_light', 'bw'), {'soft': 'soft_light'}, True)
assert mode('Soft Light') == mode('SOFT') and mode('B&W') == 'bw'
assert p.is_number(.5) and not p.is_number(False)
assert p.all_zero(0, 0.0)
```

| 接口 | 输入和返回值 |
| --- | --- |
| `srgb_encode(v)` | 线性 RGB 标量或 NumPy 数组，裁到 0…1，返回同形状的 sRGB 码值。拐点为 0.0031308。 |
| `srgb_decode(v)` | 0…1 的 sRGB 码值标量或数组，返回线性 RGB。拐点为 0.04045。两种转换都只传 RGB，Alpha 单独保留。 |
| `write_png(path, arr)` | 写入 8 位灰度、灰度加透明度、RGB 或 RGBA。数组第一行在图像顶端，输入码值为 0…255，浮点值取整并裁剪。自动创建父目录，返回路径字符串。 |
| `parse_rgba(value)` | 返回非预乘的 `(r,g,b,a)`，各分量 0…1，默认 Alpha 为 1。支持 `#rgb`、`#rgba`、`#rrggbb`、`#rrggbbaa`、六位裸十六进制数、CSS 命名色、`transparent`、`rgb[a]()`、`hsl[a]()`、`color(xyz-d65 …)` 和三或四分量序列。CSS 通道越界会裁剪。数值序列越界、分量数错误和未知颜色抛出 `ValueError`。 |
| `luma_weights()` | 返回 RGB 顺序的 Rec.709 权重 `(0.2126, 0.7152, 0.0722)`。 |
| `is_number(v)` | 对 `int` 和 `float` 常量返回真，排除布尔值。 |
| `all_zero(*vals)` | 仅当所有输入均为数值常量 0 时返回真。接入可动画的插口时不省略运算。 |
| `choice_normalizer(name, options, aliases=None, strip_ampersand=False)` | 返回单参数函数。去掉首尾空白，转小写，空格和连字符转为下划线，可选去掉 `&`，再查别名字典。返回规范选项，非法值抛出带参数名的 `ValueError`。 |

## 合成器中的像素和颜色

坐标原点在画面左上角，+x 向右，+y 向下，单位为像素。第一个像素中心是 `(0.5, 0.5)`。下面是一个可以交给 [fx.register](../effects_2d/fx.md) 的合成器回调。输出像素读取正下方一行，画面内容因此向上移动 1 px。

```python
from blender2dkits import core, primitives as p

def shift_up(graph, img, params, ctx):
    m = p.MathBuilder(graph)
    x, y = p.screen_xy(graph, img, ctx.height)
    return p.map_uv(graph, img, x, m.add(y, 1), ctx.width, ctx.height, edge=1)

def adjust_lightness(graph, img):
    straight = p.to_straight(graph, img)
    h, s, lightness, a = p.separate_hsl(graph, straight)
    join = p.separate_hsl(graph, None, separate=False)
    m = p.MathBuilder(graph)
    channels = h, s, m.clamp(m.mul(lightness, 1.1)), a
    for i, channel in enumerate(channels):
        core.put(graph.tree, join.inputs[i], channel)
    return p.to_premultiplied(graph, join.outputs[0])
```

| 接口 | 输入和返回值 |
| --- | --- |
| `MathBuilder(graph)` | `m(op,a,b=None)` 接受标量或浮点插口。常量运算返回数值，插口运算返回 Math 节点的输出插口，单位由调用方决定。支持 `m.add(a,b)`、`m.sub(a,b)`、`m.mul(a,b)`、`m.div(a,b)`、`m.clamp(x,lo=0,hi=1)`。加 0、乘 1 会复用输入，乘 0、除 0 返回 0。 |
| `to_straight(graph,img,label='To straight')` | 预乘图像插口转非预乘 RGBA 插口，供 HSL 等颜色操作使用。 |
| `to_premultiplied(graph,img,label='To premultiplied')` | 非预乘图像插口转预乘 RGBA 插口，作为合成器回调的输出。Alpha 为 0 时，预乘 RGB 也为 0。 |
| `separate_hsl(graph,img,separate=True)` | 返回 H、S、L、Alpha 四个插口，H 以一圈为 1。设为假时忽略 img，返回等待接线的 HSL 合并节点。 |
| `screen_xy(graph,img,height)` | 根据图像和帧高返回像素中心的 x、y 浮点插口。 |
| `map_uv(graph,img,sx,sy,width,height,mask=1.0,label='Warp (Map UV)',edge=0)` | 输入是**源像素中心位置**与正的源图宽高，均可传浮点插口。采用 `(sx/width, 1-sy/height)` 双线性取样，返回图像插口。mask 为透明度系数，1 保留，0 透明。边界 0 为透明黑，1 延长最近边缘，2 循环平铺。非法边界或非正的常量尺寸抛出 `ValueError`。 |
| `frame_size()` | 返回当前场景的 `(width,height)` 整数像素值，使用渲染百分比缩放前的尺寸。 |

常量折叠支持一元运算 `SINE COSINE TANGENT ARCTANGENT ARCSINE ABSOLUTE SQRT FRACT SIGN` 和二元运算 `ADD SUBTRACT MULTIPLY DIVIDE MINIMUM MAXIMUM LESS_THAN ARCTAN2`。角度单位为弧度。例如 `m('SINE', 0.0)` 返回 0，`m.sub(x, m.div(width, 2))` 计算相对帧中心的横坐标。未知常量运算或参数数量错误会抛出 `ValueError`。

## 复用节点组

```python
from blender2dkits import core, primitives as p

def darken(graph, image, inputs):
    m = p.MathBuilder(graph)
    r, g, b, a = graph.split_color(image)
    return graph.join_color(*(m.mul(c, inputs['Gain']) for c in (r, g, b)), a)

group = p.comp_group('example.dark', 1, [('Gain', .8, 0, 1)], darken)
width, height = p.frame_size()
ring = core.ring_layer('Ring', width/2, height/2, 64, 3, '#fff')
stroke = p.group_node(ring, 'Stroke', 'ring layer')
```

`comp_group(name, version, params, build)` 返回 Blender 的合成节点树，带 Image 输入和输出。每个额外参数为 `(名称, 默认值, 下限, 上限)`，浮点单位由调用方定义，边界可用 `None` 省略。回调接收 Graph、图像插口和输入插口集合，返回图像插口。同名同版本直接复用，改变实现或参数时应更新版本。新组建成后旧组改名为 `.old`，已有引用仍指向旧组。构造失败会移除半成品并重新抛出异常。同名的其他种类节点树会引发 `ValueError`。

`group_node(layer, name, what)` 从图层或 Blender 物体的活动材质中找指定名称的节点，返回节点对象。找不到时抛出 `ValueError`，消息包含物体名和 `what` 所描述的图层类型。

## 本地验证

```sh
python -m unittest discover -s tests/primitives
python tools/run.py tests/primitives/run.py -- --graph-only
python tools/run.py tests/primitives/run.py
```

第一条检查颜色和数学。第二条仅在 Blender 中建立节点和四个测试场景。第三条还会实渲 64×32 的半透明与零 Alpha 样本及三种边界的取样图，逐像素核对 RGB 码值，容许 1 级的量化误差。
