# 音频和视频

三件事都实测可用：按音频卡点打关键帧、渲出带声音的视频、把视频素材当图层。实测脚本没有随仓库发布。

## 音频卡点

两种做法都能用，推荐自己用 numpy 检测起音。

### 推荐：Python `wave` + numpy 检测起音，写常量关键帧

- 读 WAV 用标准库 `wave`，转成 numpy 数组。
- 算 2 ms 的**因果**窗口 RMS 包络：每个点只用它之前的采样。用居中窗口（`np.convolve(mode="same")`）会让起音提前约 0.95 ms，正好卡在帧边界上的点击会被算到前一帧。
- 判定起音：包络超过 0.05，并且是前 60 ms 内最小值的 6 倍以上；两次起音至少间隔 80 ms。
- 帧号 = `frame_start + floor(t × fps)`，写常量关键帧（工具包默认的硬切）。
- 实测：起音时间误差 +0.02 至 +0.05 ms，4 个点击的帧号全对；加噪声后仍然 4/4。5 秒音频 60 ms 算完。

### 也能用：内置的"把声音烘成曲线"

- 5.3 里算子叫 `bpy.ops.graph.sound_to_samples`，要在图形编辑器的上下文里调用。后台模式下这样伪造：
  1. 把任意一个区域的类型改成 `GRAPH_EDITOR`；
  2. `space.dopesheet.show_only_selected = False`；
  3. 只选中目标 F 曲线；
  4. `with context.temp_override(window=w, screen=s, area=a, region=r): bpy.ops.graph.sound_to_samples(filepath=...)`。
- 结果写在 `fc.sampled_points` 里，不是关键帧。
- 从 `scene.frame_current` 开始烘，所以先 `frame_set` 到起始帧。
- 值是每帧时刻的包络，起音帧 = 峰值帧 − 1，整体晚一帧。
- 要烘的属性必须挂在场景里的物体上，否则什么都烘不出来。
- 不推荐的原因：要伪造界面上下文，结果晚一帧，阈值不好控。

## 渲出带声音的视频

```python
se = scene.sequence_editor_create()
se.strips.new_sound("bgm", filepath=wav, channel=1, frame_start=1)   # 5.x 是 strips，不是 sequences
r = scene.render
r.image_settings.media_type = 'VIDEO'          # 先设这个
r.image_settings.file_format = 'FFMPEG'        # 再设这个
r.ffmpeg.format = 'MPEG4'; r.ffmpeg.codec = 'H264'; r.ffmpeg.audio_codec = 'AAC'
```

- 实测出的 mp4 带 AAC 音轨，起音时间正确。
- 工具包平时出 PNG 序列。这种情况下用 `bpy.ops.sound.mixdown(filepath=...)`（后台可用）单独导出音频，再用 ffmpeg 把图片序列和音频合成视频。
- 没测：声音条的偏移、立体声、多条声音混音。

## 视频当图层

- 做法和图片层一样：平面加 `ShaderNodeTexImage`，图像 `source = 'MOVIE'`，`interpolation = 'Closest'`，颜色空间 Non-Color 加 Raw（工具包图片层的约定）。
- 取哪一帧：片内序号 = 场景帧 − `image_user.frame_start` + `image_user.frame_offset`，超出片长时夹到首尾。`image_user.frame_duration` 要覆盖整个场景范围。
- `frame_offset` 能打常量关键帧，用来做变速、跳转、倒回。路径：`nodes["Image Texture"].image_user.frame_offset`。
- 24 fps 的视频放进 30 fps 的场景是**逐帧对应**，不按时间换算。要按时间对应，得自己算 `frame_offset` 的关键帧。
- 实测：顺序播放、随机跳帧、改起始帧、改偏移、关键帧偏移，一共 44 帧全部取对；颜色和源视频差 ≤ 2 个码值；1080p 约 85 ms/帧，和静态 PNG 图层一样快。

## 工具包要做的事（2026-12-03 已做完）

下面三条都已写进接口并有测试，用法以接口文档为准：[video.md](../reference/media/video.md)、[audio.md](../reference/media/audio.md)。

- ~~`audio.onsets(wav, ...)`：返回起音时间列表；`audio.key_on_beats(obj_or_socket, path, onsets, values)`：在起音帧写常量关键帧。~~ 已有：`audio.onsets(wav, method='energy'|'flux', ...)`、`audio.beats_to_frames(...)`、`audio.key_on_beats(target, prop, beats, values, mode='cut'|'pulse', ...)`（`tests/audio`）。
- ~~`audio.attach(wav, frame_start)`：挂声音条；出 PNG 序列时提供混音导出和 ffmpeg 合流的函数。~~ 已有：`audio.attach(scene, wav, frame_start=1, ...)`、`audio.mixdown(scene, out_wav)`、`audio.mux(frames, wav, out_mp4, fps=30, ...)`。
- ~~`video_layer(name, path, rect, z, start=..., offset=..., fps_mode="frames"|"time")`：写法和现有 `sequence_source` 一致。~~ 已有：`video.video_layer(name, path, rect=None, z=1, *, start=1, offset=0, hold='last', fps_mode='frames', speed=1.0, ...)`，另有 `fit`、`alpha`，存工程用 `video.save`（`tests/video`）。

和上面实测的差别：接口的视频源帧从 0 数；按时间对应（`fps_mode='time'`）由工具包算好 `frame_offset` 的关键帧，不用自己算。

## 没测

- 视频：可变帧率、带 alpha 的 VP9 或 ProRes、10 位视频、长 GOP 大文件随机跳帧的耗时、Mac 上的表现。
