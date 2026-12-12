# SVG 导入

结论：Blender 自带两个 SVG 导入器，都能在后台用，各有缺口。纯填充的图形用曲线导入器，能做到逐像素精确；要保留描边和半透明，用 Grease Pencil 导入器；渐变、裁剪、`<use>`、文字两者都不支持，要自己解析 SVG 再补。

## 曲线导入器 `bpy.ops.import_curve.svg`

- 每个 SVG 元素变成一个曲线物体。
- 坐标：1 SVG 像素 = 0.000282222 BU（不是工具包的 0.01），原点在左下角，Y 向上。放进工具包坐标要整体放大 k = 35.43，再平移到位。
- 填充精确：矩形、圆、带洞形状、贝塞尔、带变换的分组，和参考的 IoU 全是 1.0000。
- 贝塞尔精度：导入器给每段 12 个细分，弯曲处会少约 8 px。要把**每个样条**的 `spline.resolution_u` 设成 64。改曲线数据上的 `data.resolution_u` 不起作用。
- 描边被丢掉。开放路径可以用 `bevel_depth = 线宽 / 2` 加 `fill_mode = 'FULL'` 补回来，实测精确；闭合矩形这样做只得到一半线宽，原因没查清。
- 不支持：渐变、`fill-opacity`、`opacity`、`clip-path`、`<use>`、`<text>`、`stroke-dasharray`。
- 颜色按线性值存进材质。要换成工具包的发光材质，颜色按 CSS sRGB 码值重写。

## Grease Pencil 导入器 `bpy.ops.wm.grease_pencil_import_svg`

- 参数 `scale = 96 / 2.54`、`recenter_bounds = False` 时，正好 1 px = 0.01 BU，原点在左上角，和工具包坐标一致。
- 物体在 XZ 平面上，要绕 X 轴转 -90° 才正对工具包的相机。
- 保留：真贝塞尔、描边半宽（点的 `radius`）、描边颜色（`vertex_color`）、填充颜色（`fill_color`）、`fill_opacity`。
- **默认受灯光影响**，场景里没灯时渲出来全黑，而且材质节点树被忽略。要设 `obj.use_grease_pencil_lights = False`，之后颜色和属性值精确一致。
- 自带抗锯齿，渲染过滤设成 0 也有，所以不能拿来做逐像素相等的测试，要用 IoU 或边缘容差。
- 渐变只取一个平均色。

## 怎么选

| 需求 | 用哪个 |
|---|---|
| 图标、Logo、纯色块 | 曲线导入器，逐像素可测 |
| 带描边的线稿、半透明填充 | Grease Pencil 导入器，关灯 |
| 渐变、裁剪、`<use>`、文字 | 自己解析 SVG（Python 标准库 `xml.etree` 就够），渐变转成工具包的渐变层，裁剪转成蒙版，文字转成文字层 |

## 工具包要做的事

`svg_layer(name, path, rect, z, ...)`：
1. 读 SVG，先列出用到了哪些特性。遇到不支持的特性要明确报出来，不能悄悄丢掉。
2. 纯填充走曲线导入器：缩放、平移到 `rect`，每个样条设 `resolution_u = 64`，换成工具包材质。
3. 有描边或不透明度时走 Grease Pencil 导入器并关灯。
4. 渐变、裁剪自己补。
5. 测试：几种 SVG 各渲一张，和 sharp（librsvg）栅格出来的参考比较 IoU 和边缘误差。

## 没测

- 闭合路径描边只得一半宽的原因。
- 大型 SVG（上千个路径）的导入耗时。
- `transform` 嵌套很深、带 `viewBox` 缩放的文件。
