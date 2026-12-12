# 几何节点逐字文字

结论：几何节点能把一行字拆成单个字，每个字单独错位、单独设透明度，中文和带孔的字都正常。问题是边缘：在工具包的渲染设置下（1 次采样、过滤 0）边缘全是硬边，要单独放一个渲染层，用 4 倍分辨率渲染再缩小。实测脚本没有随仓库发布。

逐字动画在路线上是"等镜头需要再做"，这里先记下可行的做法和代价。

## 节点链

```
FunctionNodeInputString
  → GeometryNodeStringToCurves         （输出用 Curve Instances，每个字一个实例）
  → GeometryNodeTranslateInstances     （偏移 = GeometryNodeInputIndex × 步长，或按字读关键帧数据）
  → GeometryNodeStoreNamedAttribute    （domain = 'INSTANCE'，名字 opacity）
  → GeometryNodeFillCurve              （Mode = 'Triangles'）
  → GeometryNodeSetMaterial
```

材质：`ShaderNodeAttribute`（`attribute_type = 'INSTANCER'`，名字 opacity）作为系数，混合 Transparent 和 Emission；材质 `surface_render_method = 'BLENDED'`。

实测：逐字透明度 51、102、153、204、255 精确；逐字错位正确。

## 坑

- Fill Curve 必须直接作用在 `Curve Instances` 上。如果先 Realize Instances 再填充，实例上的属性会丢，整行变透明。
- 描边用 `GeometryNodeCurveToMesh`，同样直接作用在实例上。
- 空格也占一个序号。按序号算偏移时，要么把空格算进去，要么先过滤掉。
- 字号：`Size = 1.0 BU` 等于 0.75 em，和 `text.py` 里的 `NATIVE_EM` 一致。
- 修改器输入、关键帧路径的 5.3 写法见 [blender53_api.md](blender53_api.md#几何节点修改器)。

## 边缘质量

约 140 px 高的字，对照 8 倍超采样得到的真实覆盖率：

| 设置 | 边缘像素平均误差（/255） |
|---|---|
| 1 次采样，过滤 0（工具包设置） | 66.9，纯硬边 |
| 16 次采样，过滤 0 | 66.9。过滤为 0 时采样全落在像素中心，加采样没用 |
| 16 次采样，过滤 1.5 | 13.6，但整体偏糊；而且过滤是整个场景共用的，会把别的层也弄糊 |
| 4 倍分辨率渲染再缩小（1 次采样，过滤 0） | 11.1，不糊 |

做法：文字放进单独的渲染层（或子场景），按 4 倍分辨率渲，缩小后再合回主画面。缩小目前只用 numpy 验证过，用合成器的 Scale 节点做还没验证。

## 两条路线对比

| | A. sharp 字形图拆成单字 | B. 几何节点矢量轮廓（本笔记） |
|---|---|---|
| 画质 | 和现有贴图文字一样，边缘好 | 要 4 倍超采样才接近 |
| 能做的动画 | 逐字位移、缩放、旋转、透明度 | 以上加轮廓变形、描边粗细、沿路径排 |
| 和现有文字的一致性 | 字形完全一致 | 用 Blender 的字体渲染，和 sharp 的字形略有差别 |
| 代价 | 每个字一张图，字多时贴图多（Eevee 有贴图数量上限） | 渲染层多一个，4 倍分辨率渲染 |

建议：要的是常见的逐字出现、逐字弹跳，走 A；要轮廓变形，再走 B。

## 没测

- 合成器 Scale 节点做缩小的质量。
- 长段落（上百个字）的求值和渲染耗时。
- 竖排、字距调整（kerning）是否和 sharp 一致。
