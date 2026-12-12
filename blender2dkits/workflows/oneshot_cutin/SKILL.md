---
name: oneshot-cutin
description: 设计先行、弹性合成与快扫护栏结合的纯 2D 风格化切入工作流。
---

# OneShot 公共制作流程

> **先有真正能打的前沿平面设计稿，再找工程对策落地；工具是创作抓手，不是枷锁；QA 只用来极快拦住烂东西。**
>
> 从原片里找一个值得被放大的动作、形状或空间关系。用最快能出图的方式做两张**真正不同**的概念设计稿——试想拿走说明文字，画面里还剩下什么**只能属于这个镜头**的平面图形语言？缩小看能否一眼抓住视线；放大到 100% 看边缘、体量与细节是否站得住（别拿一块平涂半透明多边形加细线交差）。材质肌理、前后景深、跨层光学、留白剪影或大尺度字标怎么帮助这一帧，由画面本身决定，不套固定配方；但凡用到的维度，就把它做扎实。两稿都只剩「原图加排版」，就推翻重起。
>
> 自己选出更有说服力的一稿，用一句话写清**最值得保住的图形关系与关键局部**。随后按选稿需要选择分层、混合模式或 Blender 原生图形与光学去忠实落地；第一版全尺寸成稿出来后立刻与选稿等尺寸并排核对——选稿里的关系、体量、材质、景深或光感缩水了，先救回它。制作中随时用快扫 QA 秒级拦掉低级硬伤，交付画面与运动预览给用户拍板。

## 输入分流与四题选单

- **按输入决定交付范围**：
  - **单张静态原帧（PNG/JPG）**：交付定格主视觉、弹性分层（`manifest_version: 2`）、三状态分镜及由同一份时间轨渲染的短运动预览；**不伪造慢放原片或假实拍接片**。
  - **连续视频片段（MP4 等）**：交付前后实拍衔接的 60 fps 成片、分层与上原片慢放等待下成品的同步对比片。
- **动 / 静分流**：姿态稳定走 `static_cutin`；动作连续大幅变化走 `moving_burst`（`features['motion_energy'] >= 0.5` 自动推荐动帧）。
- 全托管按输入类型调用 `plan_cutin_spec(mode='auto', route='auto', source_kind='still' 或 'video', features=features)`。用户想参与决定时只问以下四题，未选项沿用默认值：

| 题目 | 怎么选 | 写入 answers（自动默认值） |
| --- | --- | --- |
| Q1 交付形态 | 直接出完整成片，或先看定格主视觉再放行 | `standard`: `full / review`（默认 `full`） |
| Q2 节奏重心 | 按镜头自由组织、多段各设亮点，或只突出主卡片 | `assembly`: `shot_led / four_slots / one_accent`（自动默认 `shot_led`） |
| Q3 视觉探索 | 按镜头起稿、复用库、原创样帧，或搜非模板参考 | `exploration`: `shot_led / library / experiment / search`（自动默认 `shot_led`） |
| Q4 关键帧选取 | 自动选帧，或由用户在编号图里点选主帧与底板帧 | `keyframes`: `auto / pick`（默认 `auto`） |

## 四步主流程（设计先行 → 工程落地 → 动效节拍 → 快扫护栏）

### 第 1 步：快速事实识别 + 两张高野心概念设计稿（先出稿，后做重工程）

1. **轻量识别图（只记客观事实，不提前锁排版）**：
   - 确定主帧与有效净画幅（裁除黑边与平台水印），画出 `bbox_and_layout_plan.jpg` 并写基础 `plan.json`（`source.active_rect_px`、主体锚点、保护区与场景笔记；有武器/长柄道具时再标 `grip / blade_root / blade_tip` 与 `weapon_check`，无武器镜头写 `"has_weapon": false`）：

```json
{
  "source": { "path": "../../inputs/frame_4k.png", "active_rect_px": [0, 120, 3840, 2040] },
  "anchors": { "grip": [0.36, 0.58], "blade_root": [0.43, 0.50], "blade_tip": [0.70, 0.24] },
  "weapon_check": { "layer_id": "weapon", "centerline": ["blade_root", "blade_tip"], "valid_occluders": ["hand_front"] },
  "protection_zones": { "face": [0.48, 0.22, 0.56, 0.34] },
  "scene_notes": { "distractors": ["corner_logo"], "media": ["stone_arch", "cloth"] }
}
```

   - `source.active_rect_px` 为原帧半开裁框 `[left, top, right, bottom]`；`anchors` 点 `[u, v]` 与 `protection_zones` 框 `[u0, v0, u1, v1]` 均相对该裁框归一化到 `[0, 1]`。有护手或手指遮挡时分开标注 `grip` 与 `blade_root`，避免误报断刃。

2. **两张概念设计稿（低成本、高野心，不被后续清单捆住手脚）**：
   - **不必先跑完重型精抠和工程清单才画稿**——用原图裁切、粗遮罩、矢量图形、真实肌理贴图、任意混合模式或拼贴，快速做出 **2 张在取景景别、主次关系、图案发明或阅读方向上截然不同的概念小稿**（只换配色不算两张）。
   - 起稿时可以按画面需要主动调用以下**四项工艺抓手**（它们是打破平涂的创作工具，不是每张必须全塞的清单；纯剪影、极简硬边或无字构图只要成立同样欢迎，绝不照抄历史角色零件，也不走呆板网格海报套路）：
     1. **平面图形深度与放大质感**：建立明确的正负形反差、尺度张力与只属于本镜头的原创图形结构；凡用到肌理、边缘与交界，放大到 100% 必须站得住，不靠一块平涂半透明多边形加细线撑场。
     2. **空间景深与 2D/3D 光学融合**：按镜头纵深需要决定是否拉开远/中/近景深层次，以及是否让原画光源、倒影、辉光或投影跨层与 2D 图形发生光学接触，避免 2D 浮成截图表面的纸片。
     3. **文字作为图形与文案克制**：若画面用字，把字当作有体量的构图部件而非角落标签；**严禁使用任何宋体、楷体、仿宋或系统默认黑体/雅黑/等线/华文系列**；文案只用真实角色或世界观出处，**绝不照抄文件名编号、绝不滥用 AI 味双斜杠 `//`、绝不编造通用占位套话**——没有画面意义的副标直接删掉；无字更强就做无字稿（`"has_text": false`）。
     4. **从动效节拍反推构成**：起稿时预想入场、停留与退场的遮罩显隐、先后错峰与呼吸节奏，避免后续动画只能全层同拍硬横移。
   - **选稿与保底锁定**：把两张小稿缩小看整体力量、靠近看关键接触、想象三拍运动节奏。若两张都偏素或只像「截图+字」，推翻重起。选定更强一稿记入 `plan.json` 的 `chosen_draft`，并用一句话写明**最值得保住的关系与局部**。

### 第 2 步：选工程对策、放大做实与等尺寸并排核对（工具服从设计，严禁阉割选稿）

1. **按选定设计稿的真实需要选创作工具与合成路径**（绝不为迁就某条检查把设计改素）：
   - **前沿纯 2D 排版与矢量图形一等抓手（HTML/SVG 分层）**：凡选稿需要跨界反色排版（`<clipPath>` 正负形切换）、可变字重、精密星盘/标尺/矢量图形或高张力杂志版式，直接写 HTML/SVG 并用无头渲染器导出透明 RGBA 分层，在 `layer_manifest.json` 对应层声明 `"source_html"`（或 `"source_svg"`）。QA 会直接解析源码里的 `@font-face`、`<text>`、纯 2D 样式并复渲核对像素——**无需被迫退回扁平的 Blender `FONT` 对象也能全量过检**；可自由与 自备的纹理素材或 Blender 3D 景深/光学层混编。
   - **`srgb8_straight_over`**：纯 Alpha 叠层即可忠实还原选稿时使用（逐像素 1 码值容差重合成校验）；
   - **`srgb8_layered`**：选稿需要 `screen`、`add`、`multiply`、`overlay`、`soft-light` 等光学与肌理混合时使用（每层声明 `blend_mode` 与可选 `opacity`，与 `blender2dkits.core` 混合语义逐位一致）；
   - **`blender_native`**：选稿需要 `blender2dkits` 原生矢量图形、真 3D 镜头景深或 Blender Compositor 光学辉光/色散/多 pass 合成时使用（需在 `.blend` 中通过对象名或 `layer_id` 属性绑定清单图层，并可指定 `render_frame` 供复渲核对）。
2. **高分辨率精抠与底板**：按选定取景做 4K 无光圈 AI 抠图（预乘缩放，缩放 Alpha 严禁未裁切直接输出，避免 Lanczos 振铃蓝紫边；**人物腋下、衣摆、腿侧与武器外沿都必须打紧负点**，目检 `cutout_100pct_qa.jpg` 全部 5 格含下摆/腿靴）；抠完**立刻快扫** `edge_halo,weapon_bloat`（同时抓半透明白边、实心外沿背景渗入与武器外沿粘连物；若触发缺陷，立刻回原生 4K matte 修净再往下走，不要只在前台遮盖）。凡层间有相对位移，底板必须清除原主体与背景干扰物。
3. **纯 2D 平面做实与弹性清单（`manifest_version: 2`）**：
   - 标题与字标保持锐利纯 2D 原生字体（不用 3D 挤出或金属倒角文字冒充平面设计）；
   - 只登记本片实有层，无固定九层名额；关掉后画面无损失的部件直接删掉；
   - **强制等尺寸并排核对**：第一版全尺寸 `hero.png` 出来后，立刻与 `chosen_draft` 生成**等尺寸 + 1:1 原生像素局部并排对照图**亲自目检——检查放大后中尺度肌理、景深模糊尺度（分辨率翻倍时模糊半径需同步放大）、光学桥接和主字体量有没有缩水。有退化立刻救回，再谈交付。

```json
{
  "manifest_version": 2,
  "canvas": { "width": 1920, "height": 960 },
  "hero": "hero.png",
  "plan": "plan.json",
  "chosen_draft": "draft_b.jpg",
  "composite": "srgb8_layered",
  "blend_file": "scene.blend",
  "render_frame": 1,
  "has_text": true,
  "layers": [
    { "id": "plate", "path": "layers/plate.png", "role": "background", "z_order": 0 },
    { "id": "graphic_plane", "path": "layers/graphic_plane.png", "role": "title", "z_order": 10, "blend_mode": "normal", "source_html": "layers/graphic_plane.html" },
    { "id": "operator", "path": "layers/operator.png", "role": "subject", "z_order": 20 },
    { "id": "weapon", "path": "layers/weapon.png", "role": "weapon", "z_order": 30 },
    { "id": "hand_front", "path": "layers/hand_front.png", "role": "hand_front", "z_order": 40 },
    { "id": "optical_flare", "path": "layers/optical_flare.png", "role": "fg_particles", "z_order": 50, "blend_mode": "screen" }
  ]
}
```

- 必填：`manifest_version: 2`、`canvas`、`hero`、`plan`、`layers`（每层需唯一 `id`、唯一 `z_order`、`path`、`role`）。层内可选：`blend_mode`（`normal / multiply / screen / overlay / soft-light / add`）、`opacity`、`source_html` / `source_svg`（声明渲染该纯 2D 层的源码相对路径供 QA 自动验字体/文案/像素）。
- 顶层可选：`composite`（默认 `srgb8_straight_over`，可选 `srgb8_layered` / `blender_native`）、`chosen_draft`、`blend_file`、`render_frame`、`fonts`、`source_html_files`、`has_text`（无字稿写 `false`）、`display_copy`、`copy_provenance`、`optical_finish`。
- 检查器识别的 `role` 语义值：`background / clean_plate / bg_base`（底板）、`subject / character / operator`（主体）、`weapon`（武器）、`hand_front / front_hand`（遮挡前手）、`text / title / typography / baked_text`（文字）。

### 第 3 步：高张力错峰动效编排与共享时间轴预览

- 拒绝乏味的“全层线性淡入加微移”——在 `plan.json` 的 `motion_draft` 中用时间轨（`tracks`、`fps` 建议 `60`、`duration_frames`、`hold_range`、`groups`）编排真正有 PV 切入张力的节拍，由同一份时间轨同时产出三状态分镜和 `motion_preview.mp4`（`motion_draft.layers` 同样遵循 `z_order`、`blend_mode` 与 `opacity`，枢轴由 `track.pivot` 或关键帧 `pivot` 指定）：
  - **刚体共枢轴**：相互握持或刚性咬合的层（如 `operator` + `weapon` + `hand_front`）写进 `groups`，可用组名写一条共享轨由成员自动继承，防止拆散握持关系；
  - **快切入 + 闪帧/擦除错峰**：背景视窗、平面切块、笔刷墨迹、主体刚体组、主副标题与光学星芒必须按视觉主次错开入场与退场帧号；平面切块与大标题优先用沿武器/斜缝方向的 `wipe` 擦除（`angle` / `left` / `right`）配合利落 `snap_out` 切入，并可在武器到位瞬间加 1–2 帧克制的 `screen` 高光/星芒脉冲增强冲击感；标题在可读时段完整落在画幅内不裁字；
  - **非线性 C² 曲线与停留期持续视差滑行**：选用非对称 S 曲线（`asymmetric_s`）、零加加速度缓停（`ease_out_c2`）或利落切入（`snap_out`），跨段连续巡航使用 `spec.c2_entry_to_cruise`；在 `hold_range` 内让远/中/近景按景深速度比保持持续、克制的单向视差滑行，绝不在停留期死停抽帧或做机械匀速横移。

### 第 4 步：灵活快扫 QA（防出烂东西 + 必返修闭环）与匿名交图

1. **随做随快扫，FAIL 必须返修重扫到 `exit_code: 0`**：
   - 在任意阶段调用静态检查的 `--fast` 或 `--checks <子集>`，秒级拦住当前最怕出错的雷区；**凡报 `defect_found` 严禁跳过，必须立刻定位返修并重跑快扫至 `exit_code: 0`**：
     - 抠图后立扫 `edge_halo,weapon_bloat`（抓半透明白边、实心外沿紫/蓝背景渗入 `solid_rim_bleed` 与武器外沿粘连物）；
     - 出字/合图后立扫 `copy_placeholder,font_fast,highlight_fast,draft_vs_hero`（自动解析 `.blend` 与 `source_html`/`source_svg` 源码，秒级抓宋体/楷体等禁用字体、3D 挤出/伪 3D 样式、双斜杠 `//`、文件名编号与 AI 占位套话，检查高光过曝与图形细节密度，并产出选稿 vs 精作 1:1 对照图供目检是否变素）；
     - 动效后立扫 `motion_guard`（抓标题裁边、刚体脱手、独立层零错峰同拍与机械匀速）。
2. **交付前工程完整性复核**：
   - 静帧交付前跑一次完整静态检查（传入 `--blueprint`、`--motion-eval` / `--motion-video`，有 `.blend` 时另传 `--blend`；纯 HTML/SVG + `srgb8_layered` 管线声明 `source_html` 后无需 `.blend` 亦可全量过检），核对四态缺陷单（退出码 `0` 齐备无缺陷 / `1` 有确认缺陷须先修，按症状查 [排障手册](references/craft_pitfalls.md) / `2` 有必检缺证须如实列出）；
   - 连续视频交付另对解码 MP4 调用 `blender2dkits.check` 检查 `velocity_continuity`、`transition_step_limit`、`steady_layer_flicker`、`parallax_direction_and_bounds` 与 `compare_track_sync`。
3. **交用户拍板审美**：顶层保持 `aesthetic_verdict: "pending_user_review"`，不启自动审美盖章代理。交付先呈现等尺寸整图、选稿对照、关键 100% 局部与运动预览，再附简明说明与机器读数。
