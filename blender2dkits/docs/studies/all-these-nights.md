# 《All These Nights》手法拆解

原作 -Ethfe-，公开版 1920 × 1080、30 fps、497 帧。下文帧号从 0 开始，表中末帧包含在内。[原片](https://www.bilibili.com/video/BV18ZtHzwEFz/)

时间表记录画面中可见的关系。各行给出的 Blender 实施路线供新作品复用；参数里的 `ink` 是原片取值（颜色标签），新作品请用 `editorial_motion.plan(..., palette={...})` 映射到自己的色板，不要照抄。原作者的图层、蒙版和曲线未知。复刻工程采用矢量转绘，画廊透视保存在采样几何里。

参数来自三处：叶操作的默认值、手法步骤的覆盖值、镜头实例的覆盖值。实测值另列在证据栏。未单独量过的子手法使用所在镜头的观察区间。

## 镜头索引

| 视频帧 | 实例 | 手法 | 画面观察 |
| --- | --- | --- | --- |
| F000–019 | `opening` | [裁切海报开场](#poster) | 淡人物竖幅、被窗口切去的字和高对比方块并置，橙条接过标题。 |
| F020–039 | `diamond-wave` | [沿共同边转移阅读方向](#edge_chain) | 菱形、下行小字与波纹顺着共同边缘接到倾斜粗字。 |
| F040–091 | `first-quote` | [旧词让位与分行接读](#quote) | F60–64 橙笔左移 51 个分析像素，F64–68 只移 2 个；三行字的左边缘仍分别运动。 |
| F092–092 | `cut-92` | [音画切点对齐](#beat_cut) | 切入新构图时，与附近音轨瞬态比较；此区间标记切点。 |
| F092–135 | `white-reset` | [留白后重建环形焦点](#orbit) | 换页后只留黑椭圆、淡斜纹与小记号，随后双弧和放大的词重新聚焦。 |
| F136–180 | `phone-link` | [把图形端点连成阅读路线](#link) | 暗块留在上方，两个听筒状端点间的弯线把视线带到下一行。 |
| F181–181 | `cut-181` | [音画切点对齐](#beat_cut) | 切入新构图时，与附近音轨瞬态比较；此区间标记切点。 |
| F181–218 | `gray-fold` | [灰场折页](#fold) | 突然转灰；两侧立边和下方箭头定位页面，线束卷成拱形后偏斜。 |
| F219–272 | `card-gallery` | [透视卡片交接](#gallery) | 前卡越界放大，邻卡接过前景；卡角橙星、细蓝杆和独立灰影给出尺度线索。 |
| F273–273 | `cut-273` | [音画切点对齐](#beat_cut) | 切入新构图时，与附近音轨瞬态比较；此区间标记切点。 |
| F273–348 | `ring-reprise` | [留白后重建环形焦点](#orbit) | 黑椭圆与双橙弧再次框住新词，保留熟悉的阅读方向。 |
| F273–348 | `dot-variation` | [重用构图并替换局部符号](#reprise) | 端点换成实心与空心点，仍有连接线和主次文字。 |
| F349–420 | `portrait-return` | [覆盖上一页并回到开头](#return) | 人物竖幅遮过旧版面，方块、菱形与橙笔陆续返回。 |
| F421–453 | `second-quote` | [旧词让位与分行接读](#quote) | 三行字再次从右侧接入，引语下方出现额外红色折线。 |
| F421–453 | `return-accent` | [在复现的留白处补一笔](#accent_variation) | 第二次引语下方的红折线是相对首遍的差异。此处标整段观察窗口，起笔帧未测。 |
| F454–454 | `cut-454` | [音画切点对齐](#beat_cut) | 切入新构图时，与附近音轨瞬态比较；此区间标记切点。 |
| F454–496 | `black-title` | [黑场微缩标题](#end_title) | 近黑背景中央只留两行小字，收束末段仍有整数框内的灰度变化。 |

<a id="beat_cut"></a>

## 音画切点对齐 · `beat_cut`

让切点与附近瞬态建立可量化的关系，保留有意的提前或滞后。

| 步骤 | 对象角色 | 子手法 | 实施入口 | 输入 → 产物 | 怎样验 |
| --- | --- | --- | --- | --- | --- |
| `transient` | `soundtrack` | 提取声音起音候选 · `onset` | `audio.onsets` | audio_clip → onset_times | 在切点附近听辨瞬态；节拍网格与实测瞬态需要分别记录。 |
| `offset` | `cut` | 比较切点与最近瞬态 · `beat_frame` | `audio.beats_to_frames` | onset_times ← transient, fps → candidate_frames | 用切点时间减去瞬态时间。负数表示画面先到。 |

**cut-92**

- F092–092　`transient`　对外部音轨测量起音，将候选时刻保留在秒时间基上。　`method=flux`
- F092–092　`offset`　把候选时刻换算为画面帧，记录实际切点相对最近瞬态的有符号时差。　`frame_start=0`
  实测 `cut_minus_nearest_onset`，单位 ms，数据 `[[92, -24]]`。

**cut-181**

- F181–181　`transient`　对外部音轨测量起音，将候选时刻保留在秒时间基上。　`method=flux`
- F181–181　`offset`　把候选时刻换算为画面帧，记录实际切点相对最近瞬态的有符号时差。　`frame_start=0`
  实测 `cut_minus_nearest_onset`，单位 ms，数据 `[[181, -58]]`。

**cut-273**

- F273–273　`transient`　对外部音轨测量起音，将候选时刻保留在秒时间基上。　`method=flux`
- F273–273　`offset`　把候选时刻换算为画面帧，记录实际切点相对最近瞬态的有符号时差。　`frame_start=0`
  实测 `cut_minus_nearest_onset`，单位 ms，数据 `[[273, 9]]`。

**cut-454**

- F454–454　`transient`　对外部音轨测量起音，将候选时刻保留在秒时间基上。　`method=flux`
- F454–454　`offset`　把候选时刻换算为画面帧，记录实际切点相对最近瞬态的有符号时差。　`frame_start=0`
  实测 `cut_minus_nearest_onset`，单位 ms，数据 `[[454, 42]]`。

<a id="poster"></a>

## 裁切海报开场 · `poster`

让形状先于文字被识别。

| 步骤 | 对象角色 | 子手法 | 实施入口 | 输入 → 产物 | 怎样验 |
| --- | --- | --- | --- | --- | --- |
| `portrait` | `portrait` | 裁出窄幅窗口 · `crop` | `mask.add_mask` | layer, window_rect_px → masked_layer | 窗口以外的笔画与照片消失，边缘随版面移动。 |
| `pale` | `portrait` | 压低次要图层对比 · `contrast` | `core.key_opacity` | layer ← portrait, opacity_keys → keyed_layer | 采样主体与底色的亮度差，主词应比背景容易辨认。 |
| `blocks` | `blocks` | 以色块建立重心 · `patch` | `core.color_layer` | contour_or_rect, palette → ink_layer | 按色相量面积和质心，比较入画前后重心的变化。 |
| `type` | `oversized_type` | 裁出窄幅窗口 · `crop` | `mask.add_mask` | layer, window_rect_px → masked_layer | 窗口以外的笔画与照片消失，边缘随版面移动。 |
| `ground` | `title_backing` | 以色块建立重心 · `patch` | `core.color_layer` | contour_or_rect, palette → ink_layer | 按色相量面积和质心，比较入画前后重心的变化。 |
| `grid` | `grid` | 压低次要图层对比 · `contrast` | `core.key_opacity` | layer, opacity_keys → keyed_layer | 采样主体与底色的亮度差，主词应比背景容易辨认。 |

**opening**

- F000–019　`portrait`　窗口的位置按图层静止时的画布坐标设置。　`axis=vertical, follow=True`
- F000–019　`pale`　调低底图不透明度，让纸色透出。　`role_contrast=low`
- F000–019　`blocks`　矩形用色块，菱形或星形用多边形。　`ink=yellow/black/blue, shape=tiles`
  实测 `dark_pct`，单位 percent，测量画布 [384, 216]，范围 whole frame，数据 `[[0, 2.772], [12, 8.016], [19, 3.728]]`。
- F000–019　`type`　窗口的位置按图层静止时的画布坐标设置。　`axis=vertical, follow=True`
- F000–019　`ground`　矩形用色块，菱形或星形用多边形。　`ink=orange, shape=bar`
- F000–019　`grid`　调低底图不透明度，让纸色透出。　`role_contrast=low`

<a id="edge_chain"></a>

## 沿共同边转移阅读方向 · `edge_chain`

让几何和文字通过共边交棒。

| 步骤 | 对象角色 | 子手法 | 实施入口 | 输入 → 产物 | 怎样验 |
| --- | --- | --- | --- | --- | --- |
| `diamond` | `marker` | 以色块建立重心 · `patch` | `core.color_layer` | contour_or_rect, palette → ink_layer | 按色相量面积和质心，比较入画前后重心的变化。 |
| `baseline` | `small_type` | 设置视觉分界或导向线 · `rule` | `core.line_layer` | start_px, end_px, width_px → line_layer | 分界两侧分别计量墨色，检查导向是否连续。 |
| `wave` | `wave` | 沿路径显露线条 · `stroke` | `shape.key_trim` | path_layer, trim_keys → trimmed_path | 比较露出长度及笔端位置，检查行进方向。 |
| `weight` | `outline_type` | 压低次要图层对比 · `contrast` | `core.key_opacity` | layer, opacity_keys → keyed_layer | 采样主体与底色的亮度差，主词应比背景容易辨认。 |

**diamond-wave**

- F020–039　`diamond`　矩形用色块，菱形或星形用多边形。　`ink=orange, shape=diamond`
  实测 `orange_pct`，单位 percent，测量画布 [384, 216]，范围 whole frame，数据 `[[20, 6.239], [30, 4.464], [39, 3.002]]`。
- F020–039　`baseline`　指定端点与线宽，另行安排文字边距。　`orientation=down`
- F020–039　`wave`　在已有路径上按帧设置可见区间。　`direction=forward, ink=inherit`
- F020–039　`weight`　调低底图不透明度，让纸色透出。　`role_contrast=accent`

<a id="quote"></a>

## 旧词让位与分行接读 · `quote`

旧词减速时，让后进入的字行继续追上。

| 步骤 | 对象角色 | 子手法 | 实施入口 | 输入 → 产物 | 怎样验 |
| --- | --- | --- | --- | --- | --- |
| `brush` | `old_group` | 调整前后遮挡 · `overlap` | `core.group` | foreground, background, z_order → layer_stack | 在相交处检查前景轮廓，后方笔画应被挡住。 |
| `page` | `page` | 把下一主体引到阅读位置 · `focus` | `framing.focus_keys` | canvas_px, focus_cues → camera_keys | 在构图节拍检查主体框中心和屏幕落位框。 |
| `divider` | `divider` | 设置视觉分界或导向线 · `rule` | `core.line_layer` | start_px, end_px, width_px → line_layer | 分界两侧分别计量墨色，检查导向是否连续。 |
| `row1` | `first_line` | 随字行展开局部窗口 · `wipe` | `editorial_motion.reveal_word` | layer, rect_px, frame_interval → animated_mask | 按行统计深色像素首次达到最终墨量 95% 的帧。 |
| `row2` | `second_line` | 随字行展开局部窗口 · `wipe` | `editorial_motion.reveal_word` | layer, rect_px, frame_interval → animated_mask | 按行统计深色像素首次达到最终墨量 95% 的帧。 |
| `row3` | `third_line` | 随字行展开局部窗口 · `wipe` | `editorial_motion.reveal_word` | layer, rect_px, frame_interval → animated_mask | 按行统计深色像素首次达到最终墨量 95% 的帧。 |
| `travel1` | `first_line` | 按独立行框还原收束 · `track` | `framing.simplify_box_keys` | box_samples → linear_box_keys | 逐帧对照四角位移，取最大欧氏误差。 |
| `travel2` | `second_line` | 按独立行框还原收束 · `track` | `framing.simplify_box_keys` | box_samples → linear_box_keys | 逐帧对照四角位移，取最大欧氏误差。 |
| `travel3` | `third_line` | 按独立行框还原收束 · `track` | `framing.simplify_box_keys` | box_samples → linear_box_keys | 逐帧对照四角位移，取最大欧氏误差。 |
| `rest` | `page` | 保持构图以供阅读 · `hold` | `anim.parallax` | layer_factors, camera_keys ← page → camera_rig | 相邻节拍复用相同相机姿态，局部字行仍能运动。 |

**first-quote**

- F040–091　`brush`　分别设两层的 z 后编组；编组本身不计算遮挡次序。　`front=type, back=ink`
- F040–068　`page`　把主体框、落位框与到达帧转换为相机关键帧。　`pullback=0, tolerance_px=0.5`
  实测 `brush_left_x`，单位 px，测量画布 [384, 216]，数据 `[[60, 131], [64, 80], [68, 78]]`。
- F060–091　`divider`　指定端点与线宽，另行安排文字边距。　`orientation=vertical`
- F061–066　`row1`　矩形随层移动，起始边固定，沿 direction 的尺寸从零增到字框尺寸；默认左边固定、向右展开，曲线默认 ease-out，可改。　`direction=left-to-right, curve=ease-out`
- F062–073　`row2`　矩形随层移动，起始边固定，沿 direction 的尺寸从零增到字框尺寸；默认左边固定、向右展开，曲线默认 ease-out，可改。　`direction=left-to-right, curve=ease-out`
- F065–076　`row3`　矩形随层移动，起始边固定，沿 direction 的尺寸从零增到字框尺寸；默认左边固定、向右展开，曲线默认 ease-out，可改。　`direction=left-to-right, curve=ease-out`
- F066–090　`travel1`　按左上原点与宽高重建每个连续可见区间。　`tolerance_px=0.35`
  实测 `line_left_x`，单位 px，测量画布 [1920, 1080]，数据 `[[76, 1094], [79, 1056]]`。
- F073–090　`travel2`　按左上原点与宽高重建每个连续可见区间。　`tolerance_px=0.35`
  实测 `line_left_x`，单位 px，测量画布 [1920, 1080]，数据 `[[76, 1206], [79, 1136]]`。
- F076–090　`travel3`　按左上原点与宽高重建每个连续可见区间。　`tolerance_px=0.35`
  实测 `line_left_x`，单位 px，测量画布 [1920, 1080]，数据 `[[76, 1358], [79, 1224]]`。
- F076–090　`rest`　同一姿态在两个节拍重复，向组应用相机曲线。　`repeat_pose=True`

**second-quote**

- F421–453　`brush`　分别设两层的 z 后编组；编组本身不计算遮挡次序。　`front=type, back=ink`
- F421–453　`page`　把主体框、落位框与到达帧转换为相机关键帧。　`pullback=0, tolerance_px=0.5`
- F421–453　`divider`　指定端点与线宽，另行安排文字边距。　`orientation=vertical`
- F421–426　`row1`　矩形随层移动，起始边固定，沿 direction 的尺寸从零增到字框尺寸；默认左边固定、向右展开，曲线默认 ease-out，可改。　`direction=left-to-right, curve=ease-out`
- F422–433　`row2`　矩形随层移动，起始边固定，沿 direction 的尺寸从零增到字框尺寸；默认左边固定、向右展开，曲线默认 ease-out，可改。　`direction=left-to-right, curve=ease-out`
- F425–436　`row3`　矩形随层移动，起始边固定，沿 direction 的尺寸从零增到字框尺寸；默认左边固定、向右展开，曲线默认 ease-out，可改。　`direction=left-to-right, curve=ease-out`
- F426–452　`travel1`　按左上原点与宽高重建每个连续可见区间。　`tolerance_px=0.35`
- F433–452　`travel2`　按左上原点与宽高重建每个连续可见区间。　`tolerance_px=0.35`
- F436–452　`travel3`　按左上原点与宽高重建每个连续可见区间。　`tolerance_px=0.35`
- F445–452　`rest`　同一姿态在两个节拍重复，向组应用相机曲线。　`repeat_pose=True`

<a id="orbit"></a>

## 留白后重建环形焦点 · `orbit`

先减少活动面积，再用圆心和弧线引导阅读。

| 步骤 | 对象角色 | 子手法 | 实施入口 | 输入 → 产物 | 怎样验 |
| --- | --- | --- | --- | --- | --- |
| `echo` | `repeated_print` | 压低次要图层对比 · `contrast` | `core.key_opacity` | layer, opacity_keys → keyed_layer | 采样主体与底色的亮度差，主词应比背景容易辨认。 |
| `pupil` | `pupil` | 以点和圆环锚定视线 · `oval` | `core.ring_layer` | center_px, radius_px, stroke_px → ink_layer | 检查圆心、半径和填充关系。 |
| `ring` | `ring` | 以点和圆环锚定视线 · `oval` | `core.ring_layer` | center_px, radius_px, stroke_px → ink_layer | 检查圆心、半径和填充关系。 |
| `brackets` | `arc_pair` | 用断开的弧围住词组 · `arc` | `shape.path_layer` | path_commands, stroke_px → path_layer | 检查两弧之间的空隙及被框文字的留白。 |
| `stretch` | `display_type` | 字形局部碎裂与伸长 · `displace` | `animated contour mesh` | glyph_contours, deformed_contours → animated_glyph | 跟踪笔画边缘，并标注字形恢复可读的时刻。 |

**white-reset**

- F092–135　`echo`　调低底图不透明度，让纸色透出。　`role_contrast=low`
  实测 `light_pct`，单位 percent，测量画布 [384, 216]，范围 whole frame，数据 `[[92, 98.58], [103, 98.478], [135, 89.694]]`。
- F092–135　`pupil`　通过半径与描边宽度选择实心或空心。　`solid=True`
- F092–135　`ring`　通过半径与描边宽度选择实心或空心。　`solid=False`
- F092–135　`brackets`　把上下弧分别定义为开放路径。　`ink=orange`
- F092–135　`stretch`　按变形阶段提供轮廓。　`axis=horizontal`

**ring-reprise**

- F273–348　`echo`　调低底图不透明度，让纸色透出。　`role_contrast=low`
- F273–348　`pupil`　通过半径与描边宽度选择实心或空心。　`solid=True`
- F273–348　`ring`　通过半径与描边宽度选择实心或空心。　`solid=False`
- F273–348　`brackets`　把上下弧分别定义为开放路径。　`ink=orange`
  实测 `orange_pct`，单位 percent，测量画布 [384, 216]，范围 whole frame，数据 `[[273, 0.156], [311, 1.417], [348, 2.771]]`。
- F273–348　`stretch`　按变形阶段提供轮廓。　`axis=horizontal`

<a id="link"></a>

## 把图形端点连成阅读路线 · `link`

细线把两个图标与下一层文字接在一起。

| 步骤 | 对象角色 | 子手法 | 实施入口 | 输入 → 产物 | 怎样验 |
| --- | --- | --- | --- | --- | --- |
| `landmark` | `landmark` | 以色块建立重心 · `patch` | `core.color_layer` | contour_or_rect, palette → ink_layer | 按色相量面积和质心，比较入画前后重心的变化。 |
| `link` | `connector` | 沿路径显露线条 · `stroke` | `shape.key_trim` | path_layer, trim_keys → trimmed_path | 比较露出长度及笔端位置，检查行进方向。 |
| `stop` | `text_boundary` | 设置视觉分界或导向线 · `rule` | `core.line_layer` | start_px, end_px, width_px → line_layer | 分界两侧分别计量墨色，检查导向是否连续。 |
| `hierarchy` | `secondary_copy` | 压低次要图层对比 · `contrast` | `core.key_opacity` | layer, opacity_keys → keyed_layer | 采样主体与底色的亮度差，主词应比背景容易辨认。 |

**phone-link**

- F136–180　`landmark`　矩形用色块，菱形或星形用多边形。　`ink=dark, shape=tile`
  实测 `dark_pct`，单位 percent，测量画布 [384, 216]，范围 whole frame，数据 `[[136, 6.003], [158, 5.201], [180, 2.128]]`。
- F136–180　`link`　在已有路径上按帧设置可见区间。　`direction=forward, ink=inherit`
- F136–180　`stop`　指定端点与线宽，另行安排文字边距。　`orientation=vertical`
- F136–180　`hierarchy`　调低底图不透明度，让纸色透出。　`role_contrast=low`

<a id="fold"></a>

## 灰场折页 · `fold`

降低色彩密度，让曲线承担运动。

| 步骤 | 对象角色 | 子手法 | 实施入口 | 输入 → 产物 | 怎样验 |
| --- | --- | --- | --- | --- | --- |
| `switch` | `page` | 在节拍切换明度 · `cut` | `core.key_opacity` | layer, before_after_opacity → keyed_layer | 检查切点前后两帧的整体亮度与变化面积。 |
| `field` | `backdrop` | 按高度连续求背景灰阶 · `sky` | `world-position emission shader` | world_y, canvas_transform → emission_value | 在无字区逐行测灰阶，检查横向色带。 |
| `diagonal` | `diagonal_plane` | 调整前后遮挡 · `overlap` | `core.group` | foreground, background, z_order → layer_stack | 在相交处检查前景轮廓，后方笔画应被挡住。 |
| `coil` | `wire` | 连续改变曲线的弯曲形状 · `bend` | `curve control-point F-curves` | control_points, poses → animated_curve | 比较两端锚点、拱顶高度与倾斜方向。 |
| `arrow` | `direction_mark` | 设置视觉分界或导向线 · `rule` | `core.line_layer` | start_px, end_px, width_px → line_layer | 分界两侧分别计量墨色，检查导向是否连续。 |

**gray-fold**

- F181–181　`switch`　切点前后写常量不透明度键。　`interpolation=CONSTANT`
- F181–218　`field`　把世界坐标转换为从画面顶部向下的像素 y，再求灰阶并转线性光。　`intercept=164.965, slope=0.045253`
  实测 `gray_at_y`，单位 sRGB8，数据 `{"frame": 182, "intercept": 164.965, "slope_per_px": 0.045253}`。
- F181–218　`diagonal`　分别设两层的 z 后编组；编组本身不计算遮挡次序。　`front=light plane, back=sky`
- F181–218　`coil`　为曲线控制点建立形状姿态。　`shape=arch`
- F181–218　`arrow`　指定端点与线宽，另行安排文字边距。　`orientation=up`

<a id="gallery"></a>

## 透视卡片交接 · `gallery`

用前后关系、投影间距和局部越界表现纵深。

| 步骤 | 对象角色 | 子手法 | 实施入口 | 输入 → 产物 | 怎样验 |
| --- | --- | --- | --- | --- | --- |
| `sky` | `sky` | 按高度连续求背景灰阶 · `sky` | `world-position emission shader` | world_y, canvas_transform → emission_value | 在无字区逐行测灰阶，检查横向色带。 |
| `floor` | `cast_shadow` | 让投影与主体分离 · `shadow` | `core.poly_layer` | shadow_corners, floor → shadow_layer | 测量卡底到投影的间距与投影轮廓。 |
| `camera` | `card_faces` | 通过透视与越界放大交接卡片 · `project` | `perspective plane transforms` | card_planes, camera, poses → projected_cards | 跟踪卡片四角和前后遮挡翻转的帧。 |
| `order` | `card_stack` | 调整前后遮挡 · `overlap` | `core.group` | foreground ← camera, background, z_order → layer_stack | 在相交处检查前景轮廓，后方笔画应被挡住。 |
| `star` | `card_corner` | 以色块建立重心 · `patch` | `core.color_layer` | contour_or_rect, palette → ink_layer | 按色相量面积和质心，比较入画前后重心的变化。 |
| `pins` | `small_accents` | 以色块建立重心 · `patch` | `core.color_layer` | contour_or_rect, palette → ink_layer | 按色相量面积和质心，比较入画前后重心的变化。 |
| `copy` | `printed_caption` | 压低次要图层对比 · `contrast` | `core.key_opacity` | layer, opacity_keys → keyed_layer | 采样主体与底色的亮度差，主词应比背景容易辨认。 |

**card-gallery**

- F219–272　`sky`　把世界坐标转换为从画面顶部向下的像素 y，再求灰阶并转线性光。　`intercept=164.965, slope=0.045253`
- F219–272　`floor`　独立灰多边形，投影与卡面间留缝。　`ink=gray`
- F219–272　`camera`　以可见四角与遮挡校准透视平面。　`allow_crop=True`
- F219–272　`order`　分别设两层的 z 后编组；编组本身不计算遮挡次序。　`front=near card, back=far card`
- F219–272　`star`　矩形用色块，菱形或星形用多边形。　`ink=orange, shape=star`
- F219–272　`pins`　矩形用色块，菱形或星形用多边形。　`ink=blue, shape=dot/rod`
  实测 `blue_pct`，单位 percent，测量画布 [384, 216]，范围 whole frame，数据 `[[219, 0], [240, 0.019], [258, 0.465]]`。
- F219–272　`copy`　调低底图不透明度，让纸色透出。　`role_contrast=high`

<a id="reprise"></a>

## 重用构图并替换局部符号 · `reprise`

观众沿熟悉的路线读到新的词与图形。

| 步骤 | 对象角色 | 子手法 | 实施入口 | 输入 → 产物 | 怎样验 |
| --- | --- | --- | --- | --- | --- |
| `layout` | `layout` | 重复同一母题并替换语义 · `repeat` | `core.group` | motif_layers, replacement_art → layer_group | 配对两个镜头，核对保留的对齐边和被替换的元素。 |
| `dots` | `terminal_marks` | 以点和圆环锚定视线 · `oval` | `core.ring_layer` | center_px, radius_px, stroke_px → ink_layer | 检查圆心、半径和填充关系。 |
| `trace` | `connector` | 沿路径显露线条 · `stroke` | `shape.key_trim` | path_layer, trim_keys → trimmed_path | 比较露出长度及笔端位置，检查行进方向。 |
| `hierarchy` | `support_type` | 压低次要图层对比 · `contrast` | `core.key_opacity` | layer, opacity_keys → keyed_layer | 采样主体与底色的亮度差，主词应比背景容易辨认。 |

**dot-variation**

- F273–348　`layout`　保留组内锚点，替换词或端点图形。　`change=copy`
- F273–348　`dots`　通过半径与描边宽度选择实心或空心。　`solid=False`
- F273–348　`trace`　在已有路径上按帧设置可见区间。　`direction=forward, ink=inherit`
- F273–348　`hierarchy`　调低底图不透明度，让纸色透出。　`role_contrast=low`

<a id="return"></a>

## 覆盖上一页并回到开头 · `return`

复用竖幅与色块，在第二次出现时留下变化。

| 步骤 | 对象角色 | 子手法 | 实施入口 | 输入 → 产物 | 怎样验 |
| --- | --- | --- | --- | --- | --- |
| `cover` | `portrait_edge` | 裁出窄幅窗口 · `crop` | `mask.add_mask` | layer, window_rect_px → masked_layer | 窗口以外的笔画与照片消失，边缘随版面移动。 |
| `motif` | `opening_layout` | 重复同一母题并替换语义 · `repeat` | `core.group` | motif_layers, replacement_art → layer_group | 配对两个镜头，核对保留的对齐边和被替换的元素。 |
| `brush` | `return_brush` | 以色块建立重心 · `patch` | `core.color_layer` | contour_or_rect, palette → ink_layer | 按色相量面积和质心，比较入画前后重心的变化。 |

**portrait-return**

- F349–420　`cover`　窗口的位置按图层静止时的画布坐标设置。　`axis=vertical, follow=True`
- F349–420　`motif`　保留组内锚点，替换词或端点图形。　`change=accent`
  实测 `changed_pct`，单位 percent，测量画布 [384, 216]，范围 whole frame，数据 `[[349, 15.894], [379, 18.392], [420, 3.872]]`。
  实测 `best_repeat_offset`，单位 frame，数据 `{"offset": 360, "comparison_frames": [15, 76], "rgb_mae": 7.247, "canvas": [384, 216]}`。
- F349–420　`brush`　矩形用色块，菱形或星形用多边形。　`ink=orange, shape=zigzag`

<a id="end_title"></a>

## 黑场微缩标题 · `end_title`

用很小的活动区结束高密度画面。

| 步骤 | 对象角色 | 子手法 | 实施入口 | 输入 → 产物 | 怎样验 |
| --- | --- | --- | --- | --- | --- |
| `ground` | `ground` | 以色块建立重心 · `patch` | `core.color_layer` | contour_or_rect, palette → ink_layer | 按色相量面积和质心，比较入画前后重心的变化。 |
| `black` | `ground` | 在节拍切换明度 · `cut` | `core.key_opacity` | layer ← ground, before_after_opacity → keyed_layer | 检查切点前后两帧的整体亮度与变化面积。 |
| `title` | `title` | 按独立行框还原收束 · `track` | `framing.simplify_box_keys` | box_samples → linear_box_keys | 逐帧对照四角位移，取最大欧氏误差。 |
| `credit` | `credit` | 按独立行框还原收束 · `track` | `framing.simplify_box_keys` | box_samples → linear_box_keys | 逐帧对照四角位移，取最大欧氏误差。 |
| `micro1` | `title` | 在静场中细调位置与尺度 · `settle` | `anim.key_scale` | title_layer, subpixel_transform_keys → registered_title | 同时量边界与笔画灰度，整数框相同也可能有运动。 |
| `micro2` | `credit` | 在静场中细调位置与尺度 · `settle` | `anim.key_scale` | title_layer, subpixel_transform_keys → registered_title | 同时量边界与笔画灰度，整数框相同也可能有运动。 |

**black-title**

- F454–496　`ground`　矩形用色块，菱形或星形用多边形。　`ink=near black, shape=full canvas`
  实测 `dark_pct`，单位 percent，测量画布 [384, 216]，范围 whole frame，数据 `[[455, 99.684], [480, 99.53], [496, 99.494]]`。
- F454–454　`black`　切点前后写常量不透明度键。　`interpolation=CONSTANT`
- F456–496　`title`　按左上原点与宽高重建每个连续可见区间。　`tolerance_px=0.35`
- F456–496　`credit`　按左上原点与宽高重建每个连续可见区间。　`tolerance_px=0.35`
- F466–496　`micro1`　分别微调位置与尺度，核对笔画边缘。　`tolerance_px=0.1`
  实测 `end_section_motion_f1`，单位 fraction，范围 entire shot, both lines，数据 `{"observed": 0.8473}`。
- F466–496　`micro2`　分别微调位置与尺度，核对笔画边缘。　`tolerance_px=0.1`

<a id="accent_variation"></a>

## 在复现的留白处补一笔 · `accent_variation`

相同版式中用局部差异提示第二遍。

| 步骤 | 对象角色 | 子手法 | 实施入口 | 输入 → 产物 | 怎样验 |
| --- | --- | --- | --- | --- | --- |
| `accent` | `red_underline` | 沿路径显露线条 · `stroke` | `shape.key_trim` | path_layer, trim_keys → trimmed_path | 比较露出长度及笔端位置，检查行进方向。 |

**return-accent**

- F421–453　`accent`　在已有路径上按帧设置可见区间。　`direction=forward, ink=red`
