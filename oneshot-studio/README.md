# blender2dkits-oneshot-studio（小白 OneShot 独立工作区）

本目录用于验证和运行开箱即用的 `oneshot-cutin` 纯 2D 风格化切入流程。入口规范见 `AGENTS.md`，共享制作流程见 `../blender2dkits/workflows/oneshot_cutin/SKILL.md`，本地快速入口见 `skills/oneshot-cutin/SKILL.md`。

## 四步流程一览（设计先行 → 工程落地 → 动效节拍 → 快扫护栏）

1. **轻量识别 + 两张高野心概念设计稿**：先标出原片净画幅、主体与关键锚点（有武器时分标 `grip / blade_root / blade_tip`）、保护区与干扰物，不跑完重工程就先快速做出两张构图、图形语言与阅读方向完全不同的概念稿，选出更强的一稿并锁定一句「最值得保住的关系」。
2. **按选稿选工程对策 + 等尺寸并排核对**：按设计需要自由选用 `srgb8_straight_over`、`srgb8_layered`（逐层混合）或 `blender_native`（原生矢量形状、景深与 Compositor 光学）；按选定取景用 `tools/run_ai_matte.py` 做 4K 无光圈抠图并立扫白边/粘连；第一版 `hero.png` 出图后立刻用 `--compare-draft` 与选稿等尺寸并排核对，防放大变素。
3. **错峰动效编排与共享时间轴预览**：在 `plan.json` 的 `motion_draft` 中用时间轨（`tracks`、`groups`、`wipe`、`asymmetric_s`/`ease_out_c2`）同时输出三状态分镜和 `motion_preview.mp4`。
4. **灵活快扫 QA + 匿名交用户审图**：制作中随时用 `tools/run_static_qa_bundle.py --fast` / `--checks` 秒级拦截占位文案、武器粘连、裁字/无错峰与白边；交付前跑一次完整静态缺陷单（退出码 `0` 无缺陷 / `1` 有确认缺陷 / `2` 必检缺证），审美结果统一保持 `pending_user_review`。

## 常用自检与工具命令

```powershell
Set-Location oneshot-studio
$env:PYTHONPATH = ''
.\.venv\Scripts\python.exe -B tools/run_ai_matte.py --help
.\.venv\Scripts\python.exe -B tools/motion_draft_helper.py --help
.\.venv\Scripts\python.exe -B tools/run_static_qa_bundle.py --help
.\.venv\Scripts\python.exe -B ../blender2dkits/tools/b2d.py show compute.evaluate --json
.\.venv\Scripts\python.exe -B -m unittest tools/test_motion_draft_helper.py tools/test_studio_tools.py -v
```
