# 实测笔记

给以后扩展 blender2dkits 的人和 agent 看的。这里的每一条都在 Blender 5.3.0 里实际跑过：后台模式（`-b --factory-startup`），Windows Vulkan，RTX 5060 Ti。另有注明的条目在 Mac M5（Metal）上也跑过。这些笔记记的是 Blender 本身的行为，还没写进工具包的接口。接口文档在上一级 `docs/*.md`。

测试日期 2026-12-02。实测脚本、日志和渲染图没有随仓库发布，各篇笔记里写了方法和数字。

| 笔记 | 讲什么 | 一句话结论 |
|---|---|---|
| [blender53_api.md](blender53_api.md) | 5.x 改掉的接口和坑 | 写任何新封装之前先读 |
| [blend_modes.md](blend_modes.md) | CSS 的 16 种混合模式怎么用节点做 | 16 种都能精确做出来：10 种直接用 Mix 节点，6 种要用数学节点搭 |
| [compositor_nodes.md](compositor_nodes.md) | 辉光、色差、置换、调色、投影、像素化等合成器节点 | 后台全都能跑；记下了单位、方向和每个坑。Pixelate 节点是精确方块平均、格子从左下起；合成器里 Math 的 MODULO 在整倍数处会算错 |
| [svg_import.md](svg_import.md) | SVG 进 Blender 的两条路 | 填充能精确导入；描边、渐变、不透明度要换路线或自己补 |
| [threejs.md](threejs.md) | glTF 场景导入，three.js 着色器搬运 | 都能用；着色器搬运要做 9 处固定替换 |
| [audio_video.md](audio_video.md) | 音频卡点、出带声音的视频、视频当图层 | 都能用；卡点推荐自己用 numpy 检测起音 |
| [gn_text.md](gn_text.md) | 几何节点逐字文字 | 能逐字动；边缘有锯齿，要 4 倍超采样 |
| [prior_art.md](prior_art.md) | 别的开源项目里有什么值得借 | 只借设计和数据格式，不拷代码 |

## 怎么用这些笔记

- 要加某项功能时，先看对应笔记里写的"工具包要做的事"和"没测"两部分。
- 笔记里的数字是当天的实测值。升级 Blender 后，涉及数值的结论（比如 Bloom、模糊系数、导入缩放）要重测。
- 发现笔记写错了，改笔记，并在改动处写上日期和新证据。
