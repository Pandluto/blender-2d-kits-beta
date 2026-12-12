# 在 NumPy 里先试一帧

安装 NumPy，在包含 `blender2dkits/` 的父目录运行。这里不加载 Blender、不登记全局效果，也不读取插件。

```python
import numpy as np
from blender2dkits import compute

def pulse(image, p, ctx):
    image[..., 0] += p["gain"] * (1 + np.sin(ctx.seconds))
    return image

pixels = np.zeros((48, 96, 4), dtype=np.float32)
pixels[..., 3] = 1
frame = compute.evaluate(pulse, pixels, {"gain": 1.2}, frame=31,
                         frame_start=1, fps=60, precision="float32")
assert frame[0, 0, 0] > 1 and pixels[0, 0, 0] == 0
```

- 直接调用自己的函数，输入为首行在上的 H × W × 4 直通 Alpha 数组。浮点数据按原量纲转成 float32，uint8 除以 255。复制输入帧和参数字典的第一层。色彩空间由调用方保持一致。
- `ctx` 提供 `width`、`height`、`frame`、`frame_start`、`fps` 和 `seconds = (frame-frame_start)/fps`。函数必须返回同样大小的有限数值 RGBA。
- `precision="float32"` 保留超出 0..1 的数值。`"rgba8"` 会截到 0..1、乘 255、按 NumPy 最近偶数舍入并返回 uint8。这一步不承诺与每个图像编码器的半值舍入规则一致。
- 在 Blender 中，用 [fx.register](../effects_2d/fx.md) 注册效果，用 [bake.run](bake.md) 验证实际 8 位缓存路径，或 [core.image_layer](../composition/core.md) 接入数组。`BakeContext` 和这里的 `Context` 字段不同，移植时将帧率和起始帧显式传给算法。浮点预览不改变现有缓存精度。

需要共享时，再把可独立复用的部分整理成[离线包](../../packages.md)。
