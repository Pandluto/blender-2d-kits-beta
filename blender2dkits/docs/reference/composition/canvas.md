# 在 NumPy 画布上画标尺和线框

只想调整线宽、位置或透明度时，可以在普通 Python 里先算一张图。用 `float32` 的 RGB 数组作为底图，维度按高、宽、通道排列，值域为 0 到 1。线段、圆和文字直接画在传入的数组上。

```python
from blender2dkits import canvas

def paint(rgb):
    canvas.draw_line_aa(rgb, (20, 70), (280, 70), (38, 177, 210), width=3)
    canvas.draw_circle_outline(rgb, 150, 70, 42, (1.0, 1.0, 1.0))
    canvas.draw_text_mono(rgb, 24, 78, "A-03", (1, 1, 1), scale=2)
    return rgb

rgba = canvas.paint_to_layer(paint, 140, 300, 'layer')
alpha = canvas.paint_to_layer(paint, 140, 300, 'mask')
assert rgba.shape == (140, 300, 4) and alpha.shape == (140, 300)
```

`paint_to_layer` 分别在黑底和白底上调用一次绘制函数，通过两张图的差异计算透明度。两次调用必须画出相同的几何与颜色。先固定随机数和动画时间，在绘制函数外算好参数。需要正片叠底、滤色等效果时，把混合留到合成阶段。

- `layer` 默认给出直通 Alpha 的 8 位 RGBA，可以传给 `core.image_layer(name, array=rgba)`。传入 `as_u8=False` 可取 0 到 1 的浮点结果。
- `mask` 返回高 × 宽的浮点透明度。空白处为 0。
- `color_f32` 接受三个颜色分量。只要最大分量大于 1，就将整组三个分量除以 255。`clamp_alpha` 把单个透明度限制到 0 至 1。
- `stroke_polyline` 接受两组等长的横纵坐标。相连线段共用一次遮罩，同一次调用的连接处不会重复加深。
- `draw_text_mono` 使用内置 5×7 点阵字形。先用 `unsupported_chars` 检查字符。中文标题请用[文字模块](text.md)。

接口和默认参数见 [API 清单](../../API.md)。
