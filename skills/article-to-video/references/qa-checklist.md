# QA 清单（人工抽查）

在项目目录下执行（脚本和 `script_data.py` 放在一起）。默认 WinGet 路径不存在时，先设 `FFMPEG`。

> **v38 定位**：自动门禁用 `python check_all.py --all`（见 [gates.md](gates.md)），这份只列**门禁管不到、
> 必须人眼看**的那几项。文中的「阶段 N / 规则 N」在新布局里分别对应
> [workflow.md](workflow.md)（0–1）、[structure.md](structure.md)（0.8/0.9）、[audio.md](audio.md)（2–4）、
> [visual.md](visual.md)（5）、[rules.md](rules.md)（1–113）。

## 先做三件“不报错但一眼错”的确认

```bash
# 1) 环境变量真的进了 Windows python？（否则品牌名/结尾卡是示例文案，见规则 33）
"$PY" -c "import os;print(os.environ.get('VIDEO_BRAND'), os.environ.get('VIDEO_END_2'))"

# 2) 切点有没有 0.45 秒的鬼镜头？（出现 40+ 字/秒就是对齐坏了，见阶段 4 第 11 条）
grep -o "c/s [0-9. ]*" <对齐日志>

# 3) 纯色底还剩几个镜头？（没有原片时应该只剩 data 卡）
python -c "import script_data as d; bs=d.flatten(); print(sum(1 for b in bs if b['layout']=='data'), '/', len(bs))"
```

## 交界处（最容易“突然换话题”的地方）

自动：

```bash
python check_structure.py     # 交接句覆盖率：handoff 必须在本章末拍 / 下章首拍的口播里（≥60%）
python check_cuts.py          # 切点：既要在静音后，也不能落在“句中词间停顿”上（晚半句）
```

人工（每章交界抽 3 处）：

- 听交界前后各 1 句：上一章最后一句 → 下一章第一句，**能不能用“所以 / 而 / 也一样”连起来**；
- 看交界处两帧：`+0.02s` 应是黑场（`SCENE_FADE`），`+0.3s` 应是正常画面；
- 字幕：交界处的字幕必须**跟着声音换**，不能提前或晚 1 秒（晚半句看 `check_cuts` 的告警）。

## 自动检查

```bash
# 设置一次
export FFMPEG="C:/Users/<user>/AppData/Local/Microsoft/WinGet/Packages/Gyan.FFmpeg_Microsoft.Winget.Source_8wekyb3d8bbwe/ffmpeg-9.0.2-full_build/bin/ffmpeg.exe"
export FFPROBE="$(dirname "$FFMPEG")/ffprobe.exe"

# 规格、CFR、解码、冻结窗口、响度
python qa_video.py out/final.mp4 --times 9.5,49,175
```

通过标准：

| 检查项 | 通过条件 |
|---|---|
| 时长 | 与 `out/timeline.json` 相差 ±0.1 秒 |
| 视频 | 1080×1920（或 1920×1080），H.264，`r_frame_rate=30/1` |
| PTS | 每个 `dt=0.0333`，无重复时间戳 |
| 解码 | `ffmpeg -v error -i final.mp4 -f null -` 无输出 |
| 冻结窗口 | `zero_runs=0`；没有连续 ≥3 帧完全相同（帧差归一化后 diff = 0） |
| 响度 | I = −17.5…−14.5 LUFS；真峰值 ≤ −1.0dB |
| 音频 | AAC 48kHz 立体声 |

人工抽查（抽帧）：

```bash
for t in 2.5 9.3 9.7 75 178; do
  "$FFMPEG" -y -i out/final.mp4 -ss "$t" -frames:v 1 "out/still/f_$t.png"
done
```

- [ ] 钩子帧有前提 + 运动，不是静止标题。
- [ ] 切点处上一句字幕保留到下一句开口；没有丢句。
- [ ] 下划线在字形下方，不穿过笔画（找一个大的中文字看）；小标签（eyebrow）的下划线也要和字分开 12px 以上，缩到 480 宽看一遍。
- [ ] 最亮图片上的文字仍然可读（有 scrim）。
- [ ] 结尾卡有来源、署名、互动引导。
- [ ] 转场没有双字幕/双画面。
- [ ] 没有两行大字重叠的帧。

## 主题与开头

- [ ] `script_data.py` 顶部有一句写下来的**突破点**（反常识 + 有代价 + 观众会改变一个判断，25 字内）。
- [ ] 前 20 秒内能听到突破点；不是 30 秒背景铺垫。
- [ ] 前 15 秒是否抛出了一个原文里的真实悬念？后文有没有一句明确回收？（v41）
- [ ] 五章第一句是不是“你以为 / 段子里的他 / 他亲口说 / 就是你”？如果读起来像简历，重写入口，别改事实。
- [ ] 三个小标题能用“所以 / 但是”串成一条因果链；换题测试不成立。
- [ ] 章节标题连起来是一条叙事线，不是并列素材。
- [ ] 每一章都能回答“它证明了突破点的哪一半”。
- [ ] 删掉任何一章，突破点仍成立 → 这章是支线，已砍掉或压成一个镜头。
- [ ] 主题词/比喻在开头、转折、结尾各出现一次（例：“账单”）。
- [ ] 只看前 20 秒，能说出“要论证什么、接下来讲哪三件事”。

## 音色检查（`python check_voice.py`）

```bash
python check_voice.py                       # 参考音 ±8%、段间 ≤18Hz、MFCC ≥0.985
python check_voice.py --baseline ../上一条/audio   # 与上一版比：MFCC ≥0.99（硬）、Δf0 ≤15Hz（参考）
```

| 检查 | 通过标准 |
|---|---|
| 音区 | 每段基频在参考音 ±8%（q1 约 220–258Hz） |
| 段间 | 极差 ≤18Hz |
| 说话人 | 与参考音 MFCC 相似度 ≥0.985 |
| LTAS | 与参考音相关 ≥0.90 |
| 语速 | 4.5–6.5 字/秒 |
| atempo | 每段只做一次，且 ≥0.80（<0.80 会 WARN：声音发闷） |
| 系列一致 | `--baseline`：MFCC ≥0.99；Δf0 >15Hz 只 WARN（不同文稿语调不同） |

实测失败案例：一条片子的 4 段是 262 / 251 / 250 / 239Hz，段间极差 23Hz —— 旧门禁
（±18%、≤30Hz）判 PASS，但用户一耳朵听出“开头换了个人”。换成逐段挑种子 + `TEMPO_MAP`
一次 atempo 后收到 233–243Hz 才通过。

## 音频边界检查

选一个切点，看混音能量：

```bash
"$FFMPEG" -hide_banner -nostats -ss 7.5 -t 2.5 -i out/audio_mix.wav \
  -af volumedetect -f null -
```

更直接的做法：用 Python 打印边界附近每 100ms 的 RMS。应该是“上一句结束 → 停顿 → 下一句在画面切点处开口”。如果切点落在语音中间，说明 ASR 时间不对；先跑 `fix_boundaries.py --dry` 看它会不会改、改到哪儿，再 `fix_boundaries.py` 写回、重跑 `build_audio_cont.py`。

中文数字（六千零七 / 五千五百八十九）会被 Whisper 转成 6007 / 5589，是切点落进句中最常见的原因；
这类句子要单独看一遍 0.1s 能量包络。

## 交付

- [ ] `out/*.mp4` 能在手机系统相册和浏览器里播放。
- [ ] `out/subtitles.srt` 能打开，时间戳对得上。
- [ ] `out/解说稿.md` 每个 beat 都有 `mm:ss`。
- [ ] `README.md` 写了重跑命令和音色/画幅决策。
- [ ] 旧版本还在（单独目录或 `out/vN/`）。
- [ ] 文件名可读，且不包含旧版本的标题。

## 声音门禁（`python check_audio.py`）

| 检查 | 通过标准 |
|---|---|
| 开头瞬态 | 开口前最大样本跳变 ≤0.2，20ms 最大跳升 ≤12dB（音乐淡入期不能有音效） |
| 爆音 | 全片相邻样本跳变 >0.6 的个数 = 0 |
| 句间停顿 | 正文（不含章节边界）最长静音 ≤0.65s（在 `narration.wav` 上量，音乐会把静音填满） |
| 切点 | 每个章节 start 与最近开口的偏差 ≤0.15s |
| 响度 | −17.5…−14.5 LUFS，真峰值 ≤ −1.0dB |

实测一次失败案例：切点比开口早 0.22–0.52s（`scene.start` 被接成上一节 end，跨过了长段空白），
以及 1.0s 的句内长停顿没被清掉（停顿被 60ms 气口切成两段，阈值 −45dB 检测不到）。

## 动态 B-roll 检查（项目里有 `clips/` 时）

自动：

```bash
# 片段内“真的在动”：同一条片段相隔 0.5–1 秒取两帧，平均绝对差应 >0.005
ffmpeg -v error -ss 18.2 -i out/final.mp4 -frames:v 1 out/still/c1.png
ffmpeg -v error -ss 18.8 -i out/final.mp4 -frames:v 1 out/still/c2.png
python -c "from PIL import Image; import numpy as np; \
a=np.asarray(Image.open('out/still/c1.png'),float); b=np.asarray(Image.open('out/still/c2.png'),float); \
print(np.abs(a-b).mean()/255)"
```

- [ ] 每个片段都抽帧看过：内容对得上这句字幕（不是“研究员对镜头说话”被当成“贴标签”）。
- [ ] 片段没有跨原片剪辑点（没有中途跳镜）。
- [ ] 片段内没有循环跳帧、没有停在末帧；短素材是整体放慢，不是硬撑。
- [ ] 片段边缘没有裁掉水印、手指或关键画面（片段镜头不套整帧推近）。
- [ ] 原片人声没有混进音轨；听的仍是中文旁白 + 垫乐。
- [ ] 白底/高亮图铺底后不发灰；标题、字幕对比正常。
- [ ] 数据卡数字在镜头结束前到达目标值（`0.5 克` 不能停在 `0.3 克`）。
- [ ] 标题装饰数字没有贴边被裁。
- [ ] 结尾卡在旁白结束后出现，来源和互动引导完整。
- [ ] 版式轮换：≥6 种版式、同版式不连续、`text` ≤20%、每 15–20 秒换一次类型（数一遍 `Counter(b["layout"])`）。
- [ ] 结构版式逐镜看过：`chat` 气泡没有压住标题条、`quote` 没有孤字成行、`terminal`/`kpi`/`bars` 面板高度贴合内容、`flow` 步骤在镜头时长内能亮完。
- [ ] 结构版式的字没有被截成半句（`…`）或顶出安全区；中英混排没有把 `Agent` 拆成 `A / gent`。
- [ ] 一个需要“生长”的版式（`bars`/`list`/`flow`）口播时长 ≥4 秒；1 秒的镜头换成 `hook`/`text`。
- [ ] 短标题过字符白名单：`python check_title.py --file out/发布文案.md` → 3/3 PASS（逗号换空格、`@` 换“叫/点名”、不写小数点、不用顿号/感叹号/括号）。

## 动作类镜头（v10）

- [ ] 动作帧体检跑过：`python action_scan.py --video <素材> --roi x:y:w:h --sheet out/scan`；
      README 里记下了那一对相邻帧号（例：`1.23→1.27`）。
- [ ] 峰值表里的第一名**不是**剪辑点（对照 `select=gt(scene,0.2)` 的列表）、
      **不是**画中画/放大镜淡入（峰值超过第二名 2 倍时尤其可疑，抽帧看过）。
- [ ] 开场动作是**三段式**：原速（0.4–0.5s）→ 慢放回放（2–4×）→ 收势（5–6×）；
      没有把整段做成 4× 慢放，也没有整段倒放当成“原速实拍”。
- [ ] 冲击字/白闪压在**回放段末尾**（动作落地那一刻），没压在原速段。
- [ ] 段 2→段 3 的机位差被白闪盖住；逐帧看过拼接处没有可见跳帧。
- [ ] 竖屏低码率素材：放大倍数 ≤2.7×，整幅进 `phone` 卡，没有裁进放大镜内部。
- [ ] 手机上（390px 宽）实际看一遍：3 秒内能“感到”那一下，而不只是“读到”字幕。
- [ ] 交付说明里写了素材上限，并给了替代版（原速+回放 / 放大镜回放 / 插画 / 建议补 240fps 素材）。
