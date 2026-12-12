# 渐退色彩

![左边为原图，右边将去色量设为 0.75](preview.svg)

`example/minimal-plugin#fade_color` 把颜色按比例混向灰阶。适合让彩色背景逐渐退到标题后面。**反例**是只靠红绿区分状态的图表。去色后两类可能难以辨认。

| 参数 | 单位与范围 | 示例 |
|---|---|---|
| `amount` | 无单位，0…1，可打关键帧。默认 0.75 | 0 保持原色，1 完全去色 |

输入是整帧非预乘 sRGB RGBA，首行在上。输出宽高、像素位置和 Alpha 保持不变。计算使用 Rec.709 权重混合 sRGB 码值，适合图形调色。线性光测量、HDR 调色需要另选方法。Kit 的 bake 路径会把所有通道量化为 8 位，透明像素也会参与颜色计算。

## 在另一个项目中试一帧

使用 Blender 5.3、带 v1 插件接口的 Blender 2D Kits 和 NumPy。检查来源和代码，安装、明确授权并启用后，将 [示例脚本](examples/basic.py) **复制到项目目录**。在项目里运行，保留安装目录原样。

```text
b2d run basic.py --direct --json -- --amount 0.75
```

本次运行目录里的 `comparison.png` 左边为输入，右边为 bake.run 的实际数组结果。上方预览为手写 SVG 示意，矢量边缘的抗锯齿与数组取样可能不同。脚本不启动场景渲染，不依赖外部美术素材。

把效果放入自己的脚本时，在 Blender 进程中载入。

```python
from blender2dkits import fx, plugins

plugins.activate('example/minimal-plugin')
effect = fx.make('example/minimal-plugin#fade_color', amount=.4)
```

把 `effect` 放入图层的 `effects=[effect]`。要改动画，可用 `fx.of(layer)[0].key('amount', .4, 1, curve='linear')`，再用 `fx.of(layer)[0].key('amount', 1, 24)` 设结束值。

## 归属与维护

此模板的算法、示例和山景图形由 Blender 2D Kits 示例项目提供，按 GPL-3.0-or-later 分发。复制开发时换用自己的作者和包 ID，在脚本中同步完整引用。注明新增素材来源和分享条件。修改算法后更新包版本和注册时的缓存版本，重新核对预览。

原始发布清单 `pack-files.txt` 只用于作者导出，ZIP 里不包含清单本身。
