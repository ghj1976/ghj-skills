# 配音、音色与对齐（阶段 2–4）

> 本文件是 v38 重构时从 `SKILL.md` 原样拆出的（正文未改，只调整了标题层级）。规则编号只在 [rules.md](rules.md) 里维护，这里不重复条文。

**一句话**：长段生成（不逐句）→ 逐段定 cps → 三个音色门禁 → 连续音频 → ASR 对齐 → 切点三道关。
音色三个门禁（`check_voice` / `check_voice_joint` / `check_voice_drift`）**都 PASS 才能渲整片**，
这是 v34 用 67 分钟换来的规矩。

**v39 的两条窗口修正**：`check_voice_joint` 的 2.5s 接缝窗对“句尾/句首内容”很敏感，2.5s 低但
6s 上下文 ≥0.975 时只判 WARN，不再逼着换种子；`check_voice_drift` 的 10s 曲线丢掉短于 2s 的
章尾残窗（0.77s 残窗被量成 360Hz 的教训）。四条新规则编号见 [rules.md](rules.md) 的 102–105。

**v40 的 atempo 预检**：同一份 `chunk_N_raw.wav` 只改 `TEMPO_MAP`，裁首尾和 10s 窗覆盖到的文字
就会变，量到的成品 f0 能移动几 Hz。v40 实测 chunk_2 在 0.98→1.04 时从 247→253.6Hz，chunk_3
在 1.04→0.95 时从 257.2→252.8Hz，chunk_4 在 0.899→0.92 时从 241.8→247.1Hz。**所以在换种子
（每次 4–5 分钟）之前，先花一分钟跑：**

```bash
python tempo_sweep.py --chunks 2,3,4 --tempos 0.90,0.94,0.98,1.02,1.04
```

它逐行打 `f0 / 与参考偏差 / 与前后段差 / 段内 10s 极差 / cps / 时长`，并标出能同时过
±8%、邻段 ≤10Hz、漂移 ≤40Hz、cps 4.0–7.5 的取值。没有解再换种子。注意：atempo 不改变真实
音高，这里对齐的是门禁读数；听感仍要在成片前复核。选定后改 `project_config.TEMPO_MAP`，
再跑 `clean_audio.py` 与三个音色门禁。**TEMPO_MAP 一改，旧的音色三关结论就作废。**

**v41 的 CPU 抢占总账**：同一台 RTX 5080 Laptop、同一版 VoxCPM2，后台残留一个占满 CPU 的旧
Python（卷积）时，7 段连续生成每段 3–6 分钟、RTF **7–11x**，当时 GPU 利用率只有 10–30%；
杀掉后同参数同文本，单段降到 **25–37 秒、RTF 1.2–1.5x**，6 段合计约 3.5 分钟。
**RTF 不是模型常数，是环境探针。** 开跑前先 `bash scripts/tts_preflight.sh --strict`：
看 CPU 上有没有旧 python / ffmpeg、显存里有没有别的 compute app；有就先清场，再跑 `--probe`。
`nvidia-smi` 只告诉你 GPU 空着，不告诉你 CPU 被谁占了。

**v46 的种子搜索成本账：慢的不是模型，是一条一条抽种子。** 2026-12-18《被锁在1999的AI》
（5 段、2:22.6、16 项门禁全 PASS）实测：全流程约 1h45，其中 **TTS 约 50 分钟**，终版渲染只有
**2.4 分钟**。首轮 5 段（seed 22）共 17 分钟，RTF 7.9–8.2x；之后为了音色又跑了 **9 次完整重生
（每次 3–4 分钟）＋1 次中途取消**，约 33 分钟，外加多次重载模型。最终要动的是 4 段（chunk_1
没动），其余时间花在“试一个种子 → 看结果 → 再试一个”的串行抽签上。

根因不是 `preferred_seed` 选错了，而是 **seed 的影响随文本变**：同一个 q1、同一个 seed 22，
本片五段成品的整段 f0 分别是 **230 / 246 / 262 / 268 / 263Hz**；长段、问句和情绪重音都会把
f0 推上去。`voice.json` 里的 `preferred_seed` 只能当**起点**，不能当五段的统一保证。
（`voices/q1/voice.json` 的 `seed_note` 已补这条。）

还有两个会把“看起来快好了”变成白跑的坑：

1. **首轮不 fail-fast。** chunk_2 在 22:19 已经打 FAIL，`tts_chunks.py` 仍继续生成 chunk_3/4；
   这两段后来都因为 f0 偏高被丢弃，白烧约 7 分钟。v46 后来用 `--stop-on-fail`：第一处整段 f0 不合格
   就停，后面还没生成的段不再烧。它只停“后续新段”，当前不合格段会保留（可能要留作候选/对照）。
   **v52 修正：≤5 段默认不启用（见文末 v52）；模型重载往往比省下的生成更贵。**
2. **用 TTS 刚出来的 f0 选种，而不是 clean 后的 f0。** `clean_audio.py` 会裁首尾、压停顿，量到的
   整段 f0 能移动几 Hz：本片 chunk_0 从 239.0→236.7（atempo 0.92）、chunk_2 从 251.0→254.3、
   chunk_3 从 253.5→255.0。按未清理读数选出的组合，清理后可能从 17.9Hz 变成 18.3Hz 极差，直接
   FAIL。**候选比较必须用 `regen_chunk2.py --post` 或 clean 之后的读数。**

v46 推荐顺序（硬约束只有四个：参考 ±8%、相邻 ≤10Hz、全片段间 ≤18Hz、段内 10s 极差 ≤40Hz）：

```bash
# 1) 首轮先 freeze 文案，再 fail-fast；第一处 FAIL 就停
python tts_chunks.py --stop-on-fail

# 2) 把还没稳的段一次性跑多候选（一个进程只加载一次模型；别每种子开一个进程）
python regen_chunk2.py --chunks 2,3,4 --seeds 24,26,20 --post --target auto
python voice_plan.py --apply

# 3) 以清理后的成品读数收口；三关一起跑
python clean_audio.py
python check_voice.py && python check_voice_joint.py && python check_voice_drift.py --chunks
```

- 本片最终可用组合：chunk 0–4 = seed **24 / 22 / 26 / 24 / 24**，成品 f0 = **238.7 / 245.6 /
  254.3 / 255.0 / 251.4Hz**，全片极差 16.3Hz。chunk_2 的 seed24 虽然 f0 只有 235.9Hz，但段内
  10s 极差 44.9Hz >40Hz，仍不能用；**别只看 f0**。
- 如果每段都已合格、只差 **0.1–0.5Hz** 就极差 FAIL，可以用 `TEMPO_MAP` 做 **0.005–0.01** 的收尾
  微调（本片 chunk_0 用 0.925 把 236.7 抬到 238.7，全片极差 18.3→16.3）；超过 1Hz 的差距走重配，
  不要拿 atempo 硬拉。
- **TTS 开始后不要改口播文案。** 本片在配音进行中给收尾补了 1 拍“可检验的诚实”，chunk_4 的
  文本变了，无论音色如何都必须重配；如果一开始就冻结，能少等一轮。改文案 → 该 chunk 的候选全部
  失效（manifest 的 sha1 会拦住旧候选）。

**v48 的提速账：TTS 首轮 19 分钟、候选 28–32 分钟、ASR 三轮 7.8 分钟。** 2026-12-19《女王跳伞》
（5 段、2:43.7、16 项门禁全 PASS）实测：

| 阶段 | 机器时间 | 说明 |
|---|---|---|
| 首轮 5 段配音 | **19.3 分钟** | seed22；RTF 7.3–8.0×，五段 190/229/206/257/273s |
| 音色候选 | **28–32 分钟** | 2+3+3 = 8 个候选，每个约 3.5–4.5 分钟 |
| ASR 对齐 | **7.8 分钟** | 3 轮 × 156.8s（当时无缓存） |
| 终版渲染 | **2.0 分钟** | 6 并发；不是瓶颈 |
| 其余 | 读文/结构/预览/切点/门禁/交付 | 真正的大头仍是 TTS 返工 |

**根因与修法（都已落地）**

1. **TTS 期间改文案，chunk0 整套候选作废。** 本片在首轮进行中改开场 3 次，最后多跑了 chunk0
   候选并重配。**先定稿、后配音** 仍是第一原则；候选 manifest 的 sha1 会自动拦住旧候选。
2. **追单点 f0，把候选网格铺成三列。** 本片 chunk0 seed20 f0 244.2、漂移 46，本来一个
   `tempo_sweep`（0.90 → 245.6 / 漂移 38.7）就能用，却先补了 seed24；chunk1/2 的 seed20
   也够用。**q1 候选第一列先只出 20**，用 `tempo_sweep` 判断，需要再补 24/26；一次给多个 seed
   时加 `--stop-on-ok --ok-tol 6`。本片若按此走，3 个候选足够（约 12 分钟，省 5 个候选）。
3. **没等 TEMPO_MAP 定稿就做 ASR。** chunk3 在 chunk 级 0.90 时漂移 35.9Hz 能过，
   进时间轴章窗口后变成 40.1Hz FAIL；调成 0.98 后又重跑 ASR/切点。**ASR 前先跑**
   `python check_voice_drift.py --chunks --max-drift 35 --max-chapter 15` 看风险
   （最终门槛仍是 40/18；35/15 只是预检，不是把标准收紧）；有 35–40Hz 的段先扫 atempo。
4. **ASR 每次全量重转。** v48 的 `align_asr2.py` 按 chunk 缓存：全量 156.8s，5/5 命中
   **4.1s**，只改一个 chunk 时 **34.7s**。换 atempo 后只重转变化段，不再为 4 段没动的音频
   重跑 Whisper。
5. **音色 phase 在 ASR 前跑不动。** 没有 narration 时，`check_all --phase tts` 现在自动用
   `check_voice_drift --chunks`；等 narration 生成后再回到章边界口径，不增加门禁数。

**v48 快跑顺序（没有重配需求时）**

```bash
# 1) 文案定稿后生成；首轮保留 fail-fast
python tts_chunks.py --stop-on-fail

# 2) 两步候选：先每段只给 seed20，全局能过就停；不够的段才补 24/26
python regen_chunk2.py --chunks 0,1,2 --seeds 20 --post --target auto
python voice_plan.py                    # 有可行组合 → --apply
# 候选漂移 40–50 先扫 atempo，别急着补种子
python tempo_sweep.py --chunks 0 --tempos 0.88,0.90,0.92,0.94,0.96,0.98
# 仍缺候选的段才补第二列；一次给多个 seed 时加 --stop-on-ok
python regen_chunk2.py --chunks 1,2 --seeds 24,26 --post --target auto \
  --stop-on-ok --ok-tol 6

# 3) 全局选/定稿 TEMPO_MAP 后，才进入 ASR
python voice_plan.py --apply
python clean_audio.py
python check_voice_drift.py --chunks --max-drift 35 --max-chapter 15
python align_asr2.py          # 没改的段直接 cache hit
```

ASR 缓存位置：`audio/asr_cache.json`（含音频 SHA1、模型名、Whisper 词级单元）。`--refresh` 强制
全量重写，`--no-cache` 不读不写；缓存不会跳过“文案改但音频没改”的重新匹配。

## 阶段 2 — 配音

### 当前默认：VoxCPM2 + 内置参考音 q1（GPU 本地克隆，v63 起默认）

`tts_chunks.py` 默认后端是 `voxcpm`（`openbmb/VoxCPM2`，本地 GPU），默认音色 **q1**
（`voices/q1/prompt_ref.wav` + `reference_ref.wav` + `voice.json`，参考音基频中位数 238.6Hz）。
脚手架 `cp scripts/*.py` 会把带 `TTS_BACKEND = "voxcpm"`、`VOICE = "q1"` 的 `project_config.py` 模板一起拷进项目；
即使删掉 `project_config.py`，代码级默认也是 `voxcpm` + `q1`。

`project_config.py` 里常用配置：

```python
TTS_BACKEND = "voxcpm"    # 默认；显式写 "qwen" 才走 Qwen3-TTS
VOICE = "q1"              # 内置参考音；项目里放 audio/prompt_ref.wav 时以项目参考音优先
GROUPS = [(0, 0), (1, 1), (2, 2), (3, 3), (4, 4), (5, 5)]  # 5 场以上建议一场景一段
# TEMPO = 0.92            # 不写则用 voices/q1/voice.json 的 atempo=0.92；tts_chunks 与 clean_audio 同口径
# SEED_MAP = {"chunk_0": 21, "chunk_1": 23}  # 首轮 clean 后按实测把可用种子固定下来
```

**q1 默认链路的音色收敛顺序（规则 151–152）**：

1. `bash tts_preflight.sh --strict` → `python tts_chunks.py --probe`（Vox 默认 `--max-rtf 5`，干净环境约 1.2–2x RTF）。
   同一块 16GB 卡上只跑一个 VoxCPM2 进程。
2. ≤5 段一次跑完 `python tts_chunks.py`（`voice.json` 默认 `preferred_seed=22` 只是起点，seed→f0 随文本变）。
3. `python clean_audio.py`（从 `*_raw.wav` 一次到位 atempo、裁首尾、压停顿）→ 跑音色三关
   `check_voice.py` / `check_voice_joint.py` / `check_voice_drift.py --chunks`（Vox 默认判据：参考 ±8%、
   段间极差 ≤18Hz、相邻 f0 差 ≤10Hz、LTAS ≥0.90、MFCC ≥0.985）。
4. 只对偏离段补种：`python regen_chunk2.py --chunks 1,2 --seeds 20,21,23,24 --post --target 240 --stop-on-pass`
   （`--post` 在候选上先跑 atempo+裁首尾再量 f0，`--target` 贴全片中位或参考音；把通过的种子写回 `SEED_MAP`）。
   章长比 >1.8 时用 `TEMPO_MAP` 微调个别段 atempo（不要为语速重配文案），改完必须重跑 `clean_audio` + 三关。
5. 只剩几 Hz 残差时最后做 `python pitch_tune.py --targets 0=248.8,3=242.0`（rubberband `formant=preserved`，
   单次偏移 ≤4%，且受质心 Δ≤60Hz / 时长 Δ≤0.15s 护栏约束，-1.5% 以内更容易过质心护栏）。
   **注意：`clean_audio.py` 每次重跑都会用 `*_raw.wav` 覆盖 `pitch_tune` 的成品，所以 pitch_tune 之后绝不再跑 clean_audio。**
6. `check_all.py --phase pre_render` 全 PASS 后再渲染。

用户说「使用参考音配音 / 用参考音」时走的就是这条 VoxCPM2 + q1（或用户指定参考音文件）链路。

### 备用链路：Qwen3-TTS 1.7B CustomVoice（GPU，本地；需显式 TTS_BACKEND="qwen"）

在 `project_config.py` 写 `TTS_BACKEND = "qwen"` 时，`tts_chunks.py` 使用
`Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice`（Apache-2.0），Qwen 模式默认音色 **Vivian**（明亮、略带锐气的年轻女声）。模型约 4.5GB，装在
默认音色 **Vivian**（明亮、略带锐气的年轻女声）。模型约 4.5GB，装在
`<工作区>/models/Qwen3-TTS-12Hz-1.7B-CustomVoice/`；`QWEN_MODEL` 或
`project_config.QWEN_MODEL` 可改路径。需要 Windows venv 里装 `qwen-tts`（`pip install -U qwen-tts`）
和 CUDA torch；生成跑在 `cuda:0`、`bfloat16`、`attn_implementation="sdpa"`
（没有 flash-attn 也能跑，RTX 5080 Laptop 实测约 **15x RTF**，5 段片约 40 分钟，属于正常）。

`project_config.py` 里控制音色与风格：

```python
TTS_BACKEND = "qwen"                       # 必须显式写才启用 Qwen（v63 起默认是 voxcpm+q1）
SPEAKER = "Vivian"                         # Qwen 模式默认音色
SPEAKER_MAP = {"chunk_3": "Serena"}        # 按章节内容换音色（优先于 SPEAKER）
INSTRUCT = "纪录片解说风格，语速偏快，吐字清楚，语气克制，带一点悬念感。"
INSTRUCT_MAP = {"chunk_3": "压低声音，制造悬念"}   # 按章调节风格
```

可选音色（`speaker` 名，不区分大小写；每套参考音在 `scripts/voices/qwen_<name>/`）：

| speaker | 音色 | 适合内容 |
|---|---|---|
| **Vivian**（Qwen 模式默认） | 明亮、略带锐气的年轻女声 | 科技、快讯、年轻化内容 |
| Serena | 温暖、柔和的年轻女声 | 故事、情感、悬念叙述 |
| Uncle_Fu | 低沉醇厚的成熟男声 | 历史、解读、权威感内容 |
| Dylan | 清晰自然的北京年轻男声 | 口语化、轻松内容 |
| Eric | 活泼的成都男声 | 轻松、生活化内容 |
| Ryan | 节奏感强的力量型男声 | 强节奏、英文内容 |
| Aiden | 明快的美国年轻男声 | 英文科技内容 |
| Ono_Anna | 俏皮的日本年轻女声 | 日文、轻快内容 |
| Sohee | 温暖、情感丰富的韩国女声 | 韩文、情感内容 |

音色由 `speaker` 固定，没有 VoxCPM 的 seed 抽签；`INSTRUCT` 会影响语速和情绪，改完要实测 cps。
Qwen 模式下 `check_voice.py` 默认拿 `voices/qwen_vivian/prompt_ref.wav`（或 `project_config.VOICE` 指定的目录）作参考；
换音色后设 `VOICE=qwen_serena` 或把用到的音色写进 `project_config.VOICE`。

**Qwen 的实测口径（2026-12-23《阿波罗八号》返工）**：

- 自然语速偏慢：Vivian 实测 4.0–4.7 字/秒，目标仍按原片约 5.9 字/秒；
  用 `TEMPO_MAP` 逐段 atempo（本片 1.26–1.45），不要用统一 TEMPO 硬压。
  当 `TEMPO=1.0` 时 `tts_chunks.py` 只写 `chunk_N.wav`，重清前先把它复制成
  `chunk_N_raw.wav`，否则 `clean_audio.py` 会把 atempo 叠在已处理音频上。
- 同一 speaker 的 f0 仍会随 take 跳 30–50Hz；**短样探针预测不了整段**（前 90 字测 225Hz，
  整段却是 250Hz）。要换 f0 必须在整段生成后量，或用 `audio/cand_qwen/` 存候选、
  按 `clean_audio` 后读数挑（`TORCH` seed 用 `VOX_SEED` 传入，记得同时加进 `WSLENV`）。
  本片 chunk_1 用 seed24（223.3Hz）、chunk_2 用 seed23（236.6Hz）才把章间极差压到 14.3Hz。
- Qwen 预置音色的 f0 门禁比克隆链路宽：`check_voice` 默认 ±16% / 段间 35Hz，
  `check_voice_joint` 相邻 15Hz / 全片 35Hz，`check_voice_drift` 章间 35Hz、单段漂移 45Hz。
  仍然要求 LTAS ≥0.90、MFCC ≥0.985、cps 4.0–7.5；这些门禁在 Qwen 模式下自动生效。
- Qwen 有时把尾音正好收在最后一位；`tts_chunks.py` 已在每段尾部补 0.5s 静音，
  让 `clean_audio.py` 留出 0.25s 段尾余量（否则 `check_audio_tails` 必 FAIL）。

VoxCPM2 核心 API 注意：实际安装的 CLI/API 可能比 GitHub README 旧，先看真实签名再传 `seed`（2.0.3 包不接受 `seed`，用 `torch.manual_seed`）。核心 API：

```python
model.tts_model.build_prompt_cache(...)
model.tts_model.generate_with_prompt_cache(
    target_text=..., prompt_cache=..., inference_timesteps=10)
```

### 默认音色：q1（女声，已内置）

`scripts/voices/q1/` 打包了一套现成音色：prompt 5.7 秒 + reference 14 秒，都是**去掉背景音乐后的干净人声**（prompt 基频中位数约 239Hz，自然语速约 6.6 字/秒）。脚手架把 `voices/` 拷进项目后，`tts_chunks.py` 默认就用它，不必再准备 `audio/prompt_ref.wav`。

- 参数都在 `voices/q1/voice.json`：`prompt_text`（prompt 的准确文本，必需）、`atempo`（0.92，把偏快的语速压到 5.7–6.1 字/秒）、切片区间与来源。
- 项目里放了 `audio/prompt_ref.wav` 时以项目为准（自定义音色优先）；也可用 `VOICE=<name>` 选 `voices/<name>`。
- **换音色**：`python make_voice_ref.py --src ../../02/q1.mp4 --prompt 8.66,14.32 --ref 8.66,22.72 --transcribe` 先打印词级时间戳，挑好边界（落在词的起止，不切在字中间）后去掉 `--transcribe` 重跑，会生成 `voices/<name>/`（含 `voice.json`）。
- **参考音频带 BGM 时必须先去噪**：`make_voice_ref.py` 已内置 ZIP-Enhancer；直接拿带伴奏的原片克隆，会把底噪和音乐一起学走。
- **验收音色**：`python check_voice.py` —— Vox 模式默认判据为每段整段基频在参考 ±8% 内、段间极差 ≤18Hz（`check_voice_joint` 相邻段 f0 差 ≤10Hz）、与参考的 LTAS 相关 ≥0.90、MFCC ≥0.985、语速 4.0–7.5 字/秒且段间 cps 偏离中位 ≤12%（WARN）/18%（FAIL）。实测 q1 早期四段：基频 225–251Hz（参考 239Hz）、LTAS 0.978–0.990、语速 5.7–6.1。
- **开跑第一件事：CPU 和 GPU 都看，`bash scripts/tts_preflight.sh --strict`。**
  GPU 侧看 `nvidia-smi --query-compute-apps=pid,used_memory --format=csv`
  + `ps -eo etime,args | grep tts_chunks`；同一块 16GB 卡上跑两个 VoxCPM2，显存会顶到 15.6GB、
  单段生成从 6 分钟涨到 18 分钟（v15 实测多等 30 分钟）。CPU 侧看有没有旧 python / ffmpeg 在跑；
  一个后台 CPU 进程就足以把 RTF 从 1.2x 拖到 7–11x（v41 实测）。有人就排队，先去做版式预览、
  发布文案这些不占卡的活；自己遗留的测试进程要立刻杀掉。
- **开跑第二件事：先测速度，再决定要不要铺开。** `python tts_chunks.py --probe` 只生成约 10 秒，
  报告 `RTF = 生成耗时 / 音频时长`。干净环境约 1.2–2x，v39 慢环境曾到 7x；默认 `--max-rtf 5`（v50 从 10 收紧），
  超过就退出 2，先重启干净进程/WSL、查 GPU 利用率，不要边慢边跑一整个种子网格。
  正式生成每段也打印 `rtf`，超过阈值会在当前段保留后停下；`--max-rtf 0` 关闭。
  探针不要缩成 3 秒：每次调用的固定开销会把短测 RTF 抬高（本项目 3.2s 探针 10.8x、
  13s 探针 7.5x）。v39 现场：首轮 6 段约 45 秒/段，后续单个候选退化到约 6 分钟/段；
  没有 probe 和熔断，一个接缝误报滚成了 1 小时 47 分的返工。

### 环境

系统 Python 常常是 CPU 版 torch。有 CUDA 时，建一个继承已安装 `voxcpm` 的隔离 venv，只补 CUDA torch：

```bash
python -m venv --system-site-packages .venv-tts
.venv-tts/Scripts/python.exe -m pip install --no-deps \
  torch==2.11.0+cu128 torchaudio==2.11.0+cu128 \
  -f https://mirror.sjtu.edu.cn/pytorch-wheels/cu128/
```

默认 PyTorch 源可能很慢；SJTU 镜像实测约 15MB/s。CPU 推理约 40 倍实时（30 秒音频约 20 分钟），工具调用会超时；CUDA 把 3 分钟脚本压到约 5 分钟生成。

### 最重要的一条：长段生成，不要逐句

逐句克隆会让音色漂移。被否的版本里，45 个独立 beat 的基频中位数在 **71–154Hz**；同一 prompt/reference 生成的 4 个长段是 **100 / 103 / 100 / 98Hz**。不要为了“时间精确”逐句生成；时间精确靠后面的 ASR。

1. 用 **4–8 秒 prompt + 更长的 reference**（同一音色）：文本必须已知，写进 `voice.json` 的 `prompt_text`；prompt + reference 比只用 reference 稳。
2. 生成 **2–7 个长段**，每段约 25–40 秒。开场/收尾各一段，正文**一场景一段**最稳：
   VoxCPM2 单段 `max_len=2000`，两个场景合并常到 300+ 字，长上下文会变慢、还可能截断；
   一场景一段同时便于只重配一章（v41 实测 7 段 20–33 秒，三关全 PASS）。
   同一 prompt cache、`torch.manual_seed(20)`、`cfg_value=2.0`、`inference_timesteps=10`。
3. 不要给每段加风格前缀，除非确有必要；风格提示会改变音高。整体偏快就统一做 `atempo`（`voice.json` 的 `atempo` 会自动应用，原始段存 `*_raw.wav`）。
4. 每段测量：基频中位数（librosa.pyin，60–350Hz）+ 字/秒 + 与参考的 LTAS 相关。**重点是段间稳定、与参考同音区**，不要硬套 85–115Hz（女声的 q1 在 225–251Hz 才是对的）；语速 4.5–6.5 字/秒。
5. 跑 `check_voice.py`，PASS 再往下走；不合格先换参考片段/重生成该段。不要用普通变调硬拉；
   v56 的 `pitch_tune.py` 只允许对 ±4% 以内的残差做保留共振峰微调（见文末）。
6. 长段保留，后面绝不再切。

命令：`scripts/tts_chunks.py`，分别跑 `--part 0 --of 2` 和 `--part 1 --of 2`。生成完先挑种子、再清理、再验音色：

```bash
bash scripts/tts_preflight.sh --strict        # v41：先看 CPU 有没有旧 python/ffmpeg，GPU 有没有占卡
python tts_chunks.py --probe                 # v39 速度预检；RTF >5（v50 起）先处理环境
python tts_chunks.py                         # 生成 2–7 段长配音（可 --part/--of 分段跑）
python tts_probe.py --chunks all --seeds 20,21,22,23   # v56：整段前先跑 10 秒短样，挑 2 个 seed
python regen_chunk2.py --seeds 20,21,22,23   # 每段 4 次；候选落 audio/cand/ + manifest
python voice_plan.py                         # 有候选时按全片 f0/接缝约束选一组；--apply 写回 raw
python clean_audio.py                        # 按 TEMPO_MAP 逐段 atempo（一次到位）+ 去瞬态 + 压停顿
python check_voice.py --baseline ../../work/<上一版>/audio   # 与上一版比 MFCC（硬）/Δf0（参考）
python check_voice_joint.py                     # 相邻段 f0 差 / 交界音色余弦 / atempo 窄带（v27）
python check_voice_drift.py                     # 逐章 f0 + 每段 10s 曲线（v34）；**三个都 PASS 才渲整片**
```

若整段后只差几 Hz，不要立刻再抽 seed：先在 `clean_audio.py` 之后、三关之前用
`python pitch_tune.py --chunks N --target 235`（保留共振峰，≤4%），再跑三关；细节见文末 v56。

`check_voice.py` 的门禁是**整段 f0 落在参考音 ±8%、段间极差 ≤18Hz、MFCC ≥0.985、段内 10s 极差 ≤40Hz**；
v43 起还要**段间语速一致**——每段 cps 相对全片中位偏离 >12% WARN / >18% FAIL。
（实测：音色三关全 PASS，chunk_4 的 atempo=1.0 让结尾 7.0 字/秒，观众只听出“最后 10 秒突然加快”；
cps 一量就现形。**没有重配需求时全片统一 TEMPO**，别为了躲 f0 尾窗去单独改 atempo。）
（v34 改整段口径；旧版是"前 20 秒 f0、±18% / ≤30Hz"）。
实测同一批生成 4 段能拿到 262/251/250/239Hz；262Hz 只比参考高 10%，旧门禁放过，但听感就是
“开头换了个人”。`regen_chunk2.py` 换种子重挑后收到 240/237/246/240Hz —— 同一段文本、同一参考，
只换采样种子，音色就能差这么多，所以**不要省这一步**。
重挑只有一种正确姿势：`regen_chunk2.py --chunks N --seeds 20,21,23 --post --target auto`
（`--post` 量处理后、`--target auto` 贴上一段成品）。v34 那条片子因为"试 2 个种子→看结果→再试 2 个"，
在这上面花了 67 分钟，而且最后还是漏了段内漂移。

### v39：先看 6s，再决定要不要重配；候选用 voice_plan 全局选

- **2.5s 接缝窗 0.922 但 6s 上下文 0.985，不是换人。** `check_voice_joint.py` 仍打 2.5s 数字，
  但 `--min-cos-6s` 默认 0.975：2.5s <0.95 而 6s ≥0.975 时降为 WARN，要求听一遍，不 FAIL。
  实测重配 8 个种子都不解决这种情况；`--min-cos-6s 1.0` 可回到 v38 的严格口径。
- **章尾短窗不参与漂移。** `check_voice_drift.py --min-tail` 默认 2.0s；0.77s 的残窗
  只含句尾升调和章间空拍，曾被 pyin 量成 360Hz、把正常章判成 133Hz 漂移。0.5 可回旧口径。
- **`regen_chunk2.py` 的接缝打分与门禁对齐。** 2.5s 低而 6s ≥0.975 不再重罚；候选落盘时写
  `audio/cand/manifest.json`（文本 sha1），旧文案候选会在 `voice_plan.py` 里被自动忽略。
- **`voice_plan.py` 做全片选择。** 每段候选逐段选会漏掉“相邻差”和“全片极差”的相互作用；
  这个脚本按参考 ±8%、相邻 ≤10Hz、全片极差 ≤18Hz、接缝 2.5s≥0.95（或 6s≥0.975）硬约束，
  搜全局最优；先只打印，`--apply` 才把选中候选写回 `chunk_i_raw.wav`（之后必须重跑 clean_audio）。
  用法：`regen_chunk2.py --chunks 0,1,2,3 --seeds 20,21,23,24 --post` 出候选 → `voice_plan.py`。

`clean_audio.py` 很关键：VoxCPM2 每段开头有 40ms 的 −11dB 瞬态，后面还跟着 0.3–0.4s 静音；
段落拼接点又正好落在章节开头，不清掉就会出现“**每节开头咔一下、停半拍**”。

## 阶段 3 — 连续音频与混音

1. 每段只裁首尾静音（−45dB 阈值，80ms 余量），段间留 **0.45 秒**空白（句内停顿已被 `clean_audio.py` 压到 ≤0.45，这里再长就会显停顿）。**不要按 beat 加空隙，也不要按 beat 切。**
   注意 `trim()` 两端各留 0.08s pad：`CHUNK_GAP=0.65` 实测拼出来是 0.68–0.78 秒，
   正好被 `check_audio.py` 的“最长停顿 ≤0.65s”判 FAIL（v7 起默认 0.45，实测 0.54–0.62s）。
2. 48kHz 生成 `narration.wav`、`music.wav`、`sfx.wav`。
3. 混音：口播 `loudnorm=I=-16:TP=-1.5:LRA=11`；音乐约 −38dBFS RMS；音效峰值约 0.30；`amix` 后加 `alimiter=limit=0.95`。
4. 检查分轨：口播 RMS 约 0.13，音乐约 0.010，音效约 0.005，最终真峰值 ≤ −1.5dB。第一版音效峰值到 1.0 直接削波，限幅器修掉了。
5. 音效：场景起点 whoosh、3–4 个重点 beat 用 impact、数字用 tick、反转前一个 riser。要稀疏；每 3 秒一个 whoosh 就成噪音了。**开头 0–1 秒不要放 impact/whoosh**：音乐还在淡入，噪声冲击叠上去就是一声“刺啦”。

对应脚本：`scripts/build_audio_cont.py` + `scripts/build_audio_utils.py`。

## 阶段 4 — ASR 对齐（修“话没说完就切”）

画面/字幕切换必须落在**下一句开口**，且上一句已经完整播完。

1. 用 faster-whisper（`small`，CPU `int8` 足够）转写每个长段。**先把 48kHz 重采样到 16kHz**；直接喂 48kHz 会让 Whisper 听到 3 倍慢速音频，输出英文幻觉。
2. 取词级时间戳：`word_timestamps=True`、`language="zh"`。
3. 归一化原文和转写（去标点/空格、转小写），用 `difflib.SequenceMatcher` 做字符匹配；记录每个 beat 匹配到的第一个转写字符。
4. 第 *i* 个 beat 的结束边界 = **第 *i+1* 个 beat 第一个匹配词的开始时间**。最后一个 beat 到段尾结束。
5. ASR 失败时，回退到按字数比例的时间，并**偏晚**，绝不偏早。偏晚只是画面多停一拍；偏早就是切掉句子。
6. 写出 `asr_times.json`，用它构建时间轴。抽三个点验证：A 句最后词结束、停顿、B 句第一个词开始；切点必须等于 B 的开口。
7. **ASR 词起点偏早时，往后吸到“停顿结束”。** whisper 的中文词起点常早 0.3–0.9 秒，切点会落进上一句的尾音里。`build_audio_cont.snap_forward_to_pause` 的做法：找到切点之后那段静音（≥0.12s），把切点放到静音结束 +0.03s；**只往后、最多 1 秒**，已经落在开口上的切点不动。实测一条 1.66 秒的镜头，原本在句中切，挪到停顿后变成 2.5 秒，尾音保住了。
8. **章节边界 = 新章节第一句的开口，不要取两段中点。** 长段之间还有 0.65 秒空白，取中点会让章节标签/进度条在开口前 0.3–0.4 秒就跳，`check_audio.py` 的 ±0.15s 会判失败。
9. **中文数字被转写成阿拉伯数字时，切点会落进句中。** “六千零七” → `6007`、“五千五百八十九” → `5589`，
   `difflib` 会跳过这几段，把切点对到后面的英文词（实测对到 `Claude`，晚 1.3 秒，上一句字幕停在画面上）。
   跑 `python fix_boundaries.py`：只问“切点是否落在静音里”，落在语音里就挪到最近的静音结束（≤1.5s）；
   **不要按字数估**——`14 万行 Fortran`、`±10⁻¹⁰ K` 这种英数混排会估歪，实测把正确的切点推后 1.7 秒。
   改完跑 `check_audio.py`，并抽这几个点确认上一句已经完整播完（必要时看 0.1s 能量包络）。

10. **同音字会把切点带偏，改用拼音匹配（`align_asr2.py`）。** 实测 Whisper 把“每俯冲一次”写成“没辅充一次”，
    `difflib` 找不到“每/俯/冲”，把这个 beat 的第一个匹配字落到后面的“一次”上，切点晚 0.8 秒，
    那一镜只剩 1.63 秒（算出来 8 字/秒，物理上不可能）。`align_asr2.py` 把原文和转写都转成
    **不带声调的拼音**（`pypinyin`）再匹配，数字先转中文读法（“0.3”→“零点三”），切点回到 12.28 秒，
    经 `snap_to_onsets` 吸到真实开口 12.62。**新项目默认用它**，`fix_boundaries.py` 只作兜底。

11. **先看“每个 beat 的字/秒”这张表，别急着往下走。** `align_asr2.py` 会打印
    `chunk i: N beats c/s a b c ...`；正常是 **4.0–7.0**。出现 0.45 秒（40+ 字/秒）或 10+ 字/秒，
    就是切点错了，不是语速问题。实测一轮踩到 4 个 beat 被压成 0.45 秒、下一镜吃掉 7–8 秒，三种原因：
    - **只认第一个字**：第一个字落在匹配块边界外（同音字/漏字）就退回 `+0.45s` 等距估计。
      修法：在本 beat 的**字范围内**找第一个真正匹配上的字（`align_asr2.py` v7 已内置）。
    - **整词拼音**：`heard_units()` 对整词取拼音，`Scout` 变成单音节 `"Scout"`，和逐字的 `s/c/o/u/t`
      永远不匹配 → 那一句切点整体后跳 1 秒。修法：逐字取拼音并小写。
    - **中文数字被念成、又被听成另一串**：`80/90` 被 Whisper 写成“80片支8”，`difflib` 整段跳过。
      这类只能**人工按 Whisper 的分段起点**改一个值（`asr_times.json` 里改一处，再重跑 `build_audio_cont.py`），
      改完 `check_audio.py` 的开口对齐必须 ≤0.15s。
    **v42 补：短句单独成 beat 时，cps 会假性超标。** 开场“这条运河，就是广西平陆运河。”
    （14 字）被 TTS 说成 1.75 秒 = 8.0 字/秒，“这条片子，只看五件事。”（11 字）1.39 秒 =
    7.9 字/秒；整段 atempo 调到 0.95/0.90 都救不了。先把短句合并进相邻 beat（合并后 cps
    用更长时长做分母，立刻回到 6 字/秒级），或重配该 chunk；不要靠挪切点“借时间”，
    也不要让每个 2 秒短句单独占一拍。门禁 `check_sync.py` 的 7.2 字/秒上限照旧。
12. **`num_cn()` 递归别传 int。** `n % 100` / `n % 1000` 出来的余数被再次传进去时若还是 int，
   遇到含百/千的数字直接 `TypeError: argument of type 'int' is not iterable`（v7 已修）。
13. **建完时间轴先跑 `check_cuts.py`，再渲。** 前面 11 条都在“挑哪一点”，这一条是“验那一点”：
    对每个 beat 起点，取它**前 80ms 的平均电平**，> −34dB 就是上一句还没说完。实测两处栽这里：
    `02_03` 的切点在 47.50s，而 48.06–48.46 是一整段静音、真正开口在 48.50s（字幕早换 1 秒）；
    `fix_cps` 建议的 `05_00` 新切点 115.32s 实测 −90dB，落在静音里（画面比声音早 0.5s）。
    脚本会把“最近的真正开口”算出来，并按前后两拍 cps 挑最平衡的一个；`--fix` 写回
    timeline/srt/解说稿。**注意：它挪动章边界后，章级 f0 的读数也会变；重渲之前必须跑
    `check_sync.py`，再跑 `check_all.py --phase pre_render`（v40）**，不要拿切点修复前的
    音色 PASS 直接渲。这一步 30 秒，能省掉一次 4 分钟的整片重渲 + 一次观众吐槽。

脚本：`scripts/align_asr2.py`（首选，拼音）→ `scripts/align_asr.py`（原始字符匹配）→ `scripts/fix_boundaries.py`（静音兜底）。实测：“它连轴转了十一天”在 7.5–9.0 秒播完，9.0–9.5 秒停顿，切点 9.54 秒正好是下一句开口。早先逐句切只给了这句 1.08 秒，尾音被切掉。

## 声音像叠在一起：先量句读，再改文案（v20）

**触发**：用户说「某处声音有重叠 / 像两个人同时说话 / 有回音 / 怎么听着卡了一下」。
先跑 `python check_pauses.py`，**不要**先去调音效、音乐、叠化——那些都不是这次的病因。

### 诊断顺序（每一步 1–2 分钟，别跳）

1. **时间 → beat**：`out/timeline.json` 里查 `start ≤ t ≤ end` 的那一拍是谁、文本是什么。
2. **量包络**：`narration.wav` 每 10–20ms 取峰值，看那一拍的**内部缝**有多长。
   判据（实测标定）：真句间停顿 **0.24–0.50s**；0.15–0.24 偏短；**<0.12 就是贴脸**；
   <0.06 就是「上一句尾字 + 下一句头字」连读。
3. **看文本**：把这一拍按 ，。；： 切开，比较**相邻分句的开头**。开头相同 ≥4 字
   （「有人做了…，有人做了…」）＝ 复读机，任何语速、任何种子都救不了。
4. 前两步都正常、还是觉得叠 → 再怀疑音效/限幅器，去看 `sfx.wav` 与 `audio_mix.wav` 的分轨电平
   （本次实测 2:03.7 的 impact 峰值只有 0.185，压不过 −2dB 的人声，不是它）。

### 修法优先级（从便宜到贵）

| 顺序 | 做法 | 实测 |
|---|---|---|
| 1 | **改文案**：去掉重复、换说法、加转折词（「还有人用 AI 来补空格」） | 有效，重录后缝 0.29s |
| 2 | 改标点（逗号 → 句号 / 分号）再生成 | **没用**：模型照样零缝（另一版 7.69 字/秒、248.5Hz，包/还有一个缝都没有） |
| 3 | 后期插静音（在 30ms 静音窗里补 0.2s） | 能修「贴脸」，但修不了「同头复读」，而且要在 `*_raw.wav` 上改，容易被 `clean_audio` 冲掉 |

所以**只要看到「相邻分句同头 ≥4 字」，直接进第 1 步**，别在标点和后期上浪费时间。

### 回归数据（同一条片子的三个版本）

| 版本 | 文案 | 分句间缝 | 听感 |
|---|---|---|---|
| v1 | 有人做了…的包，有人做了…的包 | **0.06s** | 「重叠 / 两个人在说话」 |
| v2 | 有人做了…的包。还有人做了…的包 | **0.00s**（改句号重录） | 还是叠，只是更干脆 |
| v3 | 有人做了只能填棺材符号的包；**还有人用 AI 来补空格** | **0.29s** | 正常 |

代价：v3 重录 chunk_2 6 分钟 + 重新对齐 + 重渲 3 分钟 ≈ 12 分钟；v2 白花了 6 分钟。
**所以写文案时就该跑一次 `check_pauses.py --no-audio`（纯文本检查，不用等配音）**。

## 某个字听起来断了/尾音没了：先查段尾裁切，不是换种子（v49）

**触发**：用户说「1 分 54，彩蛋那里声音很奇怪，感觉断裂了」「某个字像被吃掉」——
先定位到 beat，再看这个 beat 是否正好落在 chunk 末尾。`clean_audio.py` 只改 chunk 首尾，
chunk 内部的字不会被它切；**成片里“断一下”多半是 chunk 末尾的最后一个字被段尾判定切掉了**。

诊断三步（别先重配 TTS）：

1. `audio/asr_cache.json` 看该 chunk 最后几个拼音单元：本片 chunk_3 最后是 `cai`
   而没有 `dan`，说明「彩蛋」的「蛋」已经不在清理后的音频里。
2. 对比 `chunk_3_raw.wav` 与 `chunk_3.wav` 的包络：raw 在 27.9–28.12s 还在说话，clean 停在
   27.45s；换成 raw 时间轴后，`speech_edges()` 把段尾判到了 27.90s。
3. 看 `clean_audio.py` 的段尾逻辑：旧版要求最后 **200ms 连续 > -38dB**；末字尾音常低于 -38dB，
   中间夹一个 20ms 气口就会让整段“不算说话”。

修复：v49 起 `clean_audio.py` 段尾改为 **-50dB 找最后一个有声窗 + 0.25s 余量**（段首仍用
200ms SUSTAIN 排除段首咔哒），从 `*_raw.wav` 重新清理即可，不需要重配 TTS。
清理后跑 `check_audio_tails.py`：每个 chunk 最后 100ms 必须 ≤ -45dBFS；`check_all --phase tts`
已包含它。若 raw 里也缺这个字，才是 TTS 的问题，再走重配。

本次代价：发现到修好约 20 分钟（补尾→重对齐→重渲）；如果首轮就跑了段尾门禁，可以直接
在清理后拦住，重对齐/重渲各一次。→ 规则 127。

## 生成慢/返工多：先冻结文案，再一次一批 + 达标即停（v50）

**触发**：2026-12-19《现金奶牛》（2:31.7、38 拍、16 项门禁全 PASS）全流程约 **2h25**；
其中 TTS 生成约 **55 分钟**，终版渲染只有 **3.5 分钟**（12:56–12:59:51，6 并发）。
慢不在渲染，也不在模型步数，而是**文案在 TTS 后又改、种子分批抽、8x RTF 没熔断、
两次误杀渲染**。

| 阶段 | 时间 | 说明 |
|---|---|---|
| TTS 准备/首轮 | 10:43 起 | 同机 RTF 在 1.3x 与 8x 间跳变；前段候选约 4 分钟/个 |
| chunk_0 三轮选种 | 11:30–12:41 | 首轮 11:30–11:41；`regen0b` 4 seeds 约 13 分钟（8x）；`regen0c` 4 seeds 1 分 54 秒（1.3x）；`regen0d` 6 seeds 18 分钟（8x） |
| 对齐/构建 | 12:41–12:48 | 正常 |
| 两次误杀渲染 | 12:53–12:56 | 把 PowerShell 的 UTF-8 日志乱码当成渲染坏了 |
| 终版渲染 | 12:56–12:59:51 | 约 3.5 分钟（6 并发） |
| 封面/对照图/交付 | 13:04–13:06 | 正常 |

**根因（按损失排序）**

1. **文案没冻结：chunk_0 被同一轮返工改了两次，旧候选全部作废。**
   ① 开场 5 拍实际 17.21s vs 最长章 34.07s，`check_flow` 章长差 **1.98 FAIL**；
   为了过门禁在开场补第 4 拍，chunk_0 文案第一次变。
   ② 新加的短过渡拍带了逗号，TTS 在逗号处停 0.16s，`00_03` 语速 **3.27 字/秒 < 3.4**，
   `check_sync` FAIL；去掉逗号，chunk_0 文案第二次变。两次都让 `manifest` 里旧候选的文本
   sha1 失效，前面的种子搜索白做。
2. **章长预算贴线，没有留余量。** 原预算 19s vs 35s（比值 1.84），修后目标 34.07/20.85≈1.63；
   当时已接近 1.8 红线。**预算比值目标 ≤1.6，至少留 15% 余量**；别等实际时长出来再补拍。
3. **种子分 3 批抽，且最后一批已经合格还继续跑。** chunk_0 分 4+4+6 三批，每次都重载模型；
   `regen0d` 6 个种子里第 2 个（seed 27）已经合格，脚本仍跑完 seed 28–31，约 **12 分钟纯浪费**。
   一批跑齐 + 候选过完整硬门槛就停即可。
4. **8x RTF 漏过 10x 熔断。** `regen0b` 约 13 分钟、`regen0d` 18 分钟都是 8x；原默认
   `--max-rtf 10` 不拦，多个种子白烧。干净环境 1.2–2x，**默认 5x** 留 2.5 倍余量；
   8x 时只应出当前候选就停，清场后再继续。
5. **PowerShell 把 UTF-8 日志显示成乱码，误判渲染失败。** Python 写 UTF-8，PowerShell
   `Get-Content` 默认按本地代码页解；日志文件没坏，却因此杀掉两次正常渲染（12:53–12:56）。
   用 `Get-Content -Encoding UTF8`；判断渲染是否活着看输出文件 mtime/大小/ffmpeg 进程，不看乱码。

**落地（v50）**

- `regen_chunk2.py --stop-on-pass`（默认关，需配 `--post`）：候选同时满足参考 ±8%、
  与现有成品段全片极差 ≤18Hz、段内 10s 极差 ≤40Hz、LTAS ≥0.90、接缝 2.5s≥0.95
  或 6s≥0.975 时，立即选它写 `chunk_<i>_raw.wav` 并停本段后续 seed；已有的
  `--stop-on-ok --ok-tol 6` 保留（目标窗口口径）。
- `tts_chunks.py` / `regen_chunk2.py` / `templates/run_env.sh` 的 `--max-rtf` 默认 10→5。
- 流程顺序：**冻结文案 → 首轮 fail-fast → 先用实际时长对齐并跑 `check_flow` / `check_sync`，
  确认章长/切点/语速不再改 → 才一章一批选种（`--stop-on-pass`）→ `voice_plan` / clean / 三关 → 渲染。**
- 写文案时：**短过渡拍不要用逗号**（会被读成停顿，cps 掉到 3.4 以下）；章长预算目标 ≤1.6；
  首轮后任何文案/标点改动都要重跑受影响段并重新对齐，别急着开种子。

**v50 快跑顺序**

```bash
python tts_chunks.py --stop-on-fail            # 1) 首轮；默认 RTF >5 就停
python align_asr2.py && python check_flow.py && python check_sync.py   # 2) 用实际时长验章长/切点
# 3) 文案/标点冻结后，一章一批；候选过成片硬门槛就停
python regen_chunk2.py --chunks 0 --seeds 27,26,20,21,22,23 --post --target auto --stop-on-pass
python voice_plan.py --apply && python clean_audio.py
```

按本次时间线，`--stop-on-pass` 单独可省掉 `regen0d` 尾部约 12 分钟；5x 熔断会拦住 8x 批次的
后续种子；冻结文案能省掉 chunk_0 后两轮选种。它们把 55 分钟 TTS 里可避免的返工先砍掉，
不是让模型本身变快。→ 规则 128；环境注意见 environment.md「PowerShell 与 UTF-8 日志」。

## 候选目标不要凑相邻链，先执行 tempo_sweep（v51）

**触发**：2026-12-21《退休欢送》（2:36.8、7 段、44 拍）约 2h07 出片；TTS 首轮只 23 分钟，
候选却跑了 57 分钟（16 个返工候选）。同机 RTF 两次 probe 都是 8.2x，是环境事实；
**能省的是候选**。

**这一轮的两个反例**

1. 为了保住 chunk_2=252.4Hz，把 chunk_3 的目标设成 247Hz。参考音只有 238.6Hz，
   而 chunk_3 的 9 个候选落在 213–266Hz 的两头：247±5Hz 一个也没有。seed23=238.6Hz
   和 seed27=234.5Hz 本来都能用，却都被“目标窗口”拒了；最后 chunk_3 靠 atempo 1.00 才进带。
   **目标应该贴参考音或全片中位，而不是贴上一个偏高段。**
2. 18:43 的 `tempo_sweep` 已显示 chunk_4 atempo 1.02→240.0Hz、chunk_5 0.96→240.0Hz，
   但仍给 chunk_4 跑了 2 个种子（约 8 分钟）。**sweep 的结论要当场写进 `TEMPO_MAP` 决策表，
   能靠 atempo 进带的段不要进候选。**

**v51 流程**

```bash
# 1) 首轮 fail-fast（文案已冻结）
python tts_chunks.py --stop-on-fail

# 2) 失败段先分类：先扫 atempo，再决定重配（不是先抽种子）
python tempo_sweep.py --chunks 1,3,4,5
#    → 能进带（参考 ±8% / 相邻 ≤10 / 漂移 ≤40）的写进 project_config.TEMPO_MAP
#    → 只在 atempo 确实救不了的段进候选；目标用参考音（或全片中位），不要手凑相邻链
python clean_audio.py
python check_voice.py && python check_voice_joint.py && python check_voice_drift.py --chunks

# 3) 剩下的段一批一批跑，用成片硬门槛早停
python regen_chunk2.py --chunks 1,3,4 --seeds 20,21,23,24 --post --target 238.6 --stop-on-pass
python voice_plan.py --apply && python clean_audio.py
python check_voice.py            # 必须立刻跑：best-of-batch 可能仍在参考 ±8% 外
```

**每批候选结束后一定看 `check_voice` 的整段 f0。** `regen_chunk2.py` 在没有候选进目标窗口时
会按 score 选一个 best-of-batch 并写 raw；本片 chunk_3 seed24=259.5Hz（参考 +8.8%）就是这样
被写进去的，直到下一轮才被 `check_voice` 拦住。脚本里的 `--stop-on-pass` 才是硬门槛口径；
`--stop-on-ok` 的 `±ok-tol` 只是目标窗口，不等于过门禁。

**别把“候选目标”当整片目标。** 7 段片里，如果某段 ±8% 内但比参考高 6–8%，最优解
通常是**重配那段**，而不是让其余 6 段都去迁就它。先按参考音把大多数段落到 235–245Hz，
再用 `voice_plan` 看全片极差；不要在没有全局视图时逐个相邻凑 ≤10Hz。

**时间账（本片）**：首轮 23 分钟是 RTF 7.8x 下的环境成本；候选 57 分钟里约 8 分钟是
tempo_sweep 结论没用、约 18 分钟是目标设错。按 v51 流程，候选可压到 15–20 分钟，
总时长预计 1h30–1h35。→ 规则 130。

## v52：5 段《Waymo 停车场》跑了 1h45——停跑、章级空白和迟到改稿各吃掉一截

**触发原话**：「这次为啥这么慢，有啥可以优化的点？另外有啥可以前置搞定？」

2026-12-21《Waymo 停车场》（2:40.2、35 拍、5 段）。成片本身很快：渲染 3.1 分钟；
**慢在 TTS 反复停跑 + 对章级 f0 误读的返工**。同机 probe 仍是 7.9x，和 v51 的 8.2x 一样，
是这台机器的基线，不是脏环境。

| 阶段 | 时间 | 说明 |
|---|---|---|
| 读文/结构/脚本/预览 | 21:33–21:43 | 约 10 分钟；写 beat 时漏了 `mock_timeline → check_all pre` |
| first-round TTS（chunk_0–4） | 21:43–22:16 | 约 33 分钟；实际只生成了 5 段，却重启了 4 次模型（含一次中途改稿） |
| 候选/音色返工 | 22:16–22:52 | 约 36 分钟；chunk_3 候选 6 分钟；chunk_4 两轮候选 + 读数往返 |
| 末尾调 tempo / 重对齐 / 渲前锁 | 22:52–23:10 | 约 18 分钟；chunk_2/3/4 的 atempo 与 3 次 rebuild |
| 渲染 | 23:10–23:13 | 3.1 分钟，6 并发 |
| QA/交付 | 23:13–23:19 | 约 6 分钟；17 项全 PASS |

**根因（按损失排序）**

1. **TTS 前没跑满 pre 门禁。** 只跑了 hooks/structure/flow/plain，没跑 `mock_timeline` +
   `check_pauses`；04_01「每一辆都在…，每一辆都在…」到 TTS 中途才发现。为避免 chunk_4 用
   旧文本，只能停掉已跑了 3–4 分钟的生成、重载模型；另外“喇叭有时一响”这句在 TTS 启动后
   才补，chunk_1 虽然还没生成，但那一次模型加载白等。**文案（含“有时/至少/最多”这类限定词）
   必须在 freeze 前定稿。**
2. **5 段却用了 `--stop-on-fail`。** chunk_0 内部报 FAIL（实际是毛刺）、chunk_2 内部漂移
   43Hz、chunk_3 又 FAIL；三次都停下、改天再启动，每次都重载模型约 1.5–2.5 分钟。
   5 段片里 fail-fast 没有省下任何后续段的生成，只多了 3 次加载和 1 次半截作废。
3. **内部 f0 读数和最终门禁不是同一把尺。** `tts_chunks.py` 直接量刚生成的 wav（带 0.35s
   首静音、2.5s 尾静音），chunk_0 报 258.7Hz，`tempo_sweep`/clean 后同一段是 249.9Hz；
   内部用 30Hz 当漂移红线，最终门禁是 40Hz（25–40 只 WARN）。预检把“还没 clean 的读数”
   当结论，就会把正常段当成返工对象。
4. **章级门禁把排版空白算进去了。** `build_audio_cont` 的末拍结束时间跟到了带 TAIL 的
   total，`check_voice_drift` 又对章段原样切 10s 窗：结尾 2.5s 空白被 pyin 量出 338Hz。
   原 seed22 的 chunk_4 本是 f0 233.2Hz / 漂移 22.2Hz，章级却量成 226.6Hz；换 seed23 后
   chunk 级 248.5Hz / 22.2Hz，章级又因尾部空白变成 258.2Hz / 92.8Hz——低和高的两个坏读数
   都不是语音在变。原 seed22 与本片最高的 249.9Hz 极差 16.7Hz，本来就在 18Hz 门内。
   于是又跑了两轮 chunk_4 候选（约 16 分钟），直到把
   **末拍收在 ASR 最后一句结束处 + 章段先裁首尾静音**才回到真读数。
5. **RTF 7.9x 是环境基线。** probe 与每次 launch 都是 7.8–7.9x，preflight 干净；
   这不是“再等一等就快”的变量。能省的是重启次数、候选轮次和改稿作废，不是模型本身。

**落地（v52）**

- 新增 `freeze_script.py`：`check_all --phase pre` 通过后写 `out/script_freeze.json`（按 chunk
  存口播文本 sha1）。`tts_chunks.py` 启动时检查；**运行中按每段口播文本快照比对**，
  一旦在 TTS 期间改 `text`，在下一段生成前退出 4，而不是用旧内存文本把这一段烧完。
  只改 `img/big/sub/layout` 不会打断 TTS（v57 修掉了原先“比对整份文件哈希”造成的误停）。
  确认改稿时：删受影响 chunk 的 wav/raw → 重跑 `freeze_script.py` → 再配。
- `tts_chunks.py`：内部 f0 预检先按 `clean_audio.speech_edges` 口径裁首尾静音再量；漂移
  FAIL 线从 30 改到 **40Hz**（25–40 只提示），比旧版更接近 clean 后的读数，但仍会有
  几 Hz 差异；最终以 `check_voice` / `check_voice_drift` 为准。`--stop-on-fail` 的帮助
  改成“5 段以内不建议开”。
- `build_audio_cont.py`：末拍不是纯听时，末拍/末章收在 **ASR 最后一句的真实结束**，不再跟到
  带 TAIL 的 total；纯听末拍仍保留自己的 hold。
- `check_voice_drift.py`：章级模式先裁掉章节首尾静音（与 `clean_audio` 同口径）再量；提供
  `--no-trim-edges` 仅用于复现旧读数。这样 `check_all --phase pre_render` 量的是说话本身，
  不会被章间空白、结尾卡空白影响。
- 流程：**`mock_timeline → check_all --phase pre → freeze_script → TTS`**。≤5 段默认一次
  全部生成，不启用 `--stop-on-fail`；只有 ≥6 段、或连续多段都命中同一类失败时才考虑
  提前停，且每次重启前先重新确认 `freeze`。

**v52 快跑顺序（5 段片）**

```bash
python mock_timeline.py
python check_all.py --phase pre       # 含 check_pauses --no-audio、check_title；全过再往下
python freeze_script.py
bash tts_preflight.sh --strict
python tts_chunks.py --probe          # RTF 若稳定在本机基线 7–8x，按基线设 --max-rtf，不再反复 probe
python tts_chunks.py                  # 5 段一次跑完；不要边跑边改 text
python clean_audio.py
python check_voice.py && python check_voice_joint.py && python check_voice_drift.py --chunks
# 只对确实不合格的段先 tempo_sweep，再 regen_chunk2 --post --target <参考音/全片中位>
# 首轮后先 ASR + build + check_voice_drift（章级）再开候选，避免章级读数到 pre_render 才暴露
python align_asr2.py && python build_audio_cont.py
python check_voice_drift.py
```

**可省的账（本次估算）**：pre 跑满 + 文本锁少 1 次半截作废/重载（约 5–7 分钟）、5 段不
stop-on-fail 少 2–3 次模型加载（约 4–6 分钟）、章级量说话段少 chunk_4 的两轮候选和
反复对齐（约 15–20 分钟）。首轮 5 段 20 分钟与候选一轮 6 分钟仍是本机 RTF 下的硬成本，
总计有望从 1h45 压到约 1h10。→ 规则 132–135。

## v56：音高不能生成前写死——短样预筛 + 保留共振峰微调

**触发**：用户反馈两件事——「你手机里的阿波罗8号照片」这句不成立；「1 分 36 秒之后的声音
突然变阴沉，2 分 10 秒之后又突然尖了，全片声音要一致」。本轮为了把五段 f0 收进同一音区，
对 chunk 2/3/4 做了普通 `rubberband` 升降调（+4.35% / -3.68% / +5.41%）；三关数字过了，
但用户听出了音色变化，随后整段重配 3 个 chunk、又烧掉约 1 小时。用户接着问：
「配音这里不能提前控制么？只能事后检查，再重配？太耗时了，也耗资源。」

**先把边界说清楚**：VoxCPM2 这条链路生成前能调的只有参考音、seed、文本、CFG/步数，
**没有目标 f0 参数**；seed 与 f0 又不单调、还随文本变。本片同一段 chunk_3，seed 29 / 28 /
30 / 31 的成品 f0 分别是 **253.5 / 243.1 / 260.2 / 235.2Hz**（同一文本、同一参考、同一 atempo）。
因此“生成前写死 235Hz”做不到。能提前做的是把抽签范围从 4 个 seed 缩到 2 个，把“几 Hz
残差”从重配降级为秒级微调。

### 1. 整段前：`tts_probe.py` 筛 seed（不是门禁）

在 `freeze_script.py` 之后、整段候选之前跑。它取每段**开头**（章节切点，也是听众最容易
听出换人的位置）约 60 字生成约 10 秒，按与 `tts_chunks` 相同的参考音、CFG、步数和
`project_config.TEMPO/TEMPO_MAP` 做后处理，量 f0 与段内漂移；同一模型进程内一次筛多个 seed。
建议每段只把**最接近目标 f0 的 2 个 seed**送进整段生成：

```bash
python freeze_script.py --check
python tts_probe.py --chunks all --seeds 20,21,22,23 --pick 2
# 按输出的命令逐组整段生成，例如：
python regen_chunk2.py --chunks 1,3 --seeds 29,31 --post --target 238 --stop-on-pass
```

边界：① 探针只有开头约 10 秒，全文的平均 f0 可能再偏几 Hz，**整段后仍要 clean + 三关**；
② 它是预筛，不改 seed 与整段结果的随机关联，只是把明显偏高/偏低的 seed 提前淘汰；
③ 探针按完整 chunk 文本 sha1 缓存；改稿后旧探针自动作废，所以必须在锁稿后跑；
④ 不靠降 `inference_timesteps` 造“便宜探针”，默认与整段同一步数，只省文本长度。

### 2. 整段后：`pitch_tune.py` 修 ±4% 内的残差（不是门禁）

如果三关只剩几 Hz（例如 228.5 vs 235），**不要再整段抽 seed**。在 `clean_audio.py` 之后、
三关之前：

```bash
python check_voice.py                         # 先看差距
python pitch_tune.py --chunks 4 --target 232 --dry-run   # 先看要偏移多少
python pitch_tune.py --chunks 4 --target 232              # 保留共振峰，只改 f0
python check_voice.py && python check_voice_joint.py && python check_voice_drift.py --chunks
python align_asr2.py && python build_audio_cont.py
```

它用 `rubberband=pitch=...:tempo=1.0:formant=preserved:pitchq=quality` 只改基频、保留共振峰，
保持时长；自动迭代到目标附近。硬边界：只接受 **±4%** 以内；改完 MFCC 余弦 ≥0.99、
频谱质心变化 ≤60Hz、时长变化 ≤0.15s，否则撤销；最终仍要三关 PASS 和复听。
它只改 `audio/chunk_*.wav`（clean 后成品），不改 raw；重跑 `clean_audio.py` 会覆盖这个结果，
所以要重跑 clean 时需重跑 pitch_tune。**不要**用它掩盖 >4% 的偏差或把它当成“变声”工具。

**为什么必须保留共振峰（本片实测）**：chunk 4 的同一段自然声线，用普通变调升 5.4%：
频谱质心 2997 → **3105Hz**（人耳会听成“尖”）；用 `formant=preserved` 升到相近 f0，
频谱质心 2997 → **3000Hz**，MFCC 余弦 0.999 以上。上一轮的发尖/发闷根因就是共振峰跟着
音高一起移动，不是“门禁数字没到”。

### 3. 最便宜的节省仍在文本侧

本轮最大的返工不是选 seed，而是**开场在 TTS 后又改**：`你手机里的…` 改成公开照片后，
chunk 0 整段重配，随后章长差 1.90 又触发一次放慢/重对齐。钩子、条数、报号、限定词要在
`freeze_script.py` 前确认；锁稿后只改 `img/sub/big/layout`，不要改 `text`。把“短样预筛 +
共振峰微调 + 锁稿”连起来，本片这类 2 个 chunk 的音色返工预计可从约 1 小时压到 15 分钟内
（具体取决于 RTF：探针约为整段的 1/3 时长，微调为秒级）。→ 规则 137–138。

## v57：改画面不该打断 TTS；TEMPO_MAP 先定，pitch_tune 最后

**误停**：2026-12-23《AI 学会瞒人了》在 TTS 已经加载模型后，只为修 `bars.max` 改了
`script_data.py` 的画面字段（未改一个字口播），`tts_chunks.py` 的整文件哈希守卫把它当成
中途改稿，退出 4，模型加载时间白费。**根因是锁的粒度错了**：口播锁应该只认口播文本；
`img/big/sub/layout/extras` 等画面字段在 TTS 期间随时可以改。v57 起运行中比较启动时
各 chunk 的口播文本快照（`text_snapshot()` / `changed_chunks()`），只在口播变化时退出 4。
启动前的 `freeze_script.py` 文本锁不变。

**顺序**：本片 clean 后实测开场 21.2s、第三章 39.8s，章长比 1.88；设置
`TEMPO_MAP={"chunk_0":0.88,"chunk_3":0.95}` 后变成 22.2s / 38.6s，比值 1.73。
但这条修改发生在 `pitch_tune` 之后，重跑 `clean_audio.py` 把已调好的 `chunk_0` 覆盖回
223.9Hz，只能重新 pitch。正确的最终顺序：

```bash
python clean_audio.py
python check_voice.py                    # 先看各段时长/语速，定 TEMPO_MAP 的候选
python check_voice_joint.py && python check_voice_drift.py --chunks
python align_asr2.py && python build_audio_cont.py && python check_flow.py   # 看实际章长比
# 若章长比 >1.6：先改 project_config.TEMPO_MAP → 重跑 clean_audio + 三关
python pitch_tune.py --chunks N --target ...   # 最后才做，且只在 ±4% 内
python check_voice.py && python check_voice_joint.py && python check_voice_drift.py --chunks
python align_asr2.py && python build_audio_cont.py
```

pitch_tune 只改 clean 后的 `chunk_*.wav`，不改 raw；所以**任何一次重跑 clean_audio 都会
冲掉它**。不要先把音高调到门内，再去改 tempo。→ 规则 139。

## v58：GPU 没跑满时，优先“多进程分段”，不要把多段塞进一次 batch

2026-12-24《不会编程 8个月赚350万》实测（RTX 5080 Laptop 16G，Qwen3-TTS 1.7B Vivian）：

- **单流单段**：GPU 利用率 14–22%，RTF 约 3.2–4.2x；5 段长段串行约十几分钟。
- **一次 batch 5 段**（`generate_custom_voice(text=[...])`）：整批 RTF 降到 **1.1x**，
  但声音质量明显变差——成品 cps 只有 4.0 左右、f0 漂到 192–259Hz、段内极差 54–66Hz，
  `check_voice` / `check_voice_joint` 全不过。**省下来的时间会花在重配上，不划算。**
- **3 个进程各跑一段（`--part N --of 3`）**：每段仍是独立的单文本生成，音色口径不变；
  GPU 利用率到 **77%**，显存约 15G，墙钟时间约为串行的 **1/2**。这是本片采用的加速方式。
- 并发后每个进程的 RTF 会升高（实测 4.1–6.1x），但总墙钟更短；不要用单段 RTF 判断收益。
- 并发的进程数按显存定：单进程约 3.5–4G（含桌面基础占用），16G 卡可开 3 个；
  4 个以上先看显存，Windows 会转共享内存并变慢。
- `flash-attn is not installed` 的警告来自语音 tokenizer 的 whisper encoder，不是主生成循环；
  主瓶颈是自回归 talker 的小 batch。装 flash-attn 收益有限，先做并发。
- 并发不改变歌词锁/文本锁：每个进程启动时都会检查 `out/script_freeze.json`，并行前先锁稿。
- 同理，`tts_chunks.py --probe` 在 v58 修掉了 `chunk_seed(gi)` 未定义（探针阶段没有 gi）的崩溃。

## v59：Qwen 片的返工账——三个坑，按这个顺序躲

2026-12-24《不会编程 8个月赚350万》一共 4 轮 TTS：无 INSTRUCT 首轮、加 INSTRUCT 重跑、
chunk3 补 3 个 seed、chunk0/chunk4 各补 3 个 seed。时间主要花在**补种**，不是生成。可复用的顺序：

1. **先写 INSTRUCT 再生成**。同一段 chunk 0、同 seed 20：无 INSTRUCT 自然语速 4.11 字/秒、
   有 INSTRUCT 4.78 字/秒；指令用
   `纪录片解说风格，语速偏快，吐字清楚，语气克制，带一点悬念感。`
   不写指令的“先跑一版看看”往往整片要重跑。
2. **一场景一段 + 3 进程并行**。`GROUPS=[(0,0),…,(4,4)]`，`--part 0/1/2 --of 3`；
   16G 卡显存约 15G、GPU 77%。单流时 14–22%。**不要**一次 batch 5 段：
   整批 RTF 1.1x 看着香，但 cps 掉到 4.0、f0 漂 192–259Hz，三关不过。
3. **种子先抄再补**。从上一个 Qwen 片抄 `SEED_MAP`（本片起点：
   `chunk_0=21, chunk_1=24, chunk_2=23, chunk_3=21, chunk_4=21`）。
   `check_voice` 后只对 `LTAS<0.90` 或 `段内极差>40Hz` 的段补；
   补种用 `qwen_regen.py <seed> <chunk>` 并行跑，`score_cand.py "audio/cand/qwen_chunkN_seed*.wav"` 打分。
   挑 LTAS ≥0.90、MFCC ≥0.985、f0 贴近同片其他段、漂移 ≤40Hz 的候选。
4. **Mock 的 5.7 字/秒是“成品目标”，不是 Qwen 自然语速**。Qwen Vivian 自然约 4.0–4.8 字/秒；
   计划用 `TEMPO_MAP` 拉到 5.8（1.2–1.5x 的 atempo），所以文本预算仍按 5.8 算。
   若打算不加速直接用，预算必须按 4.5 重算，否则章长和总时长会超。
5. **chunk 0/4 的 LTAS 最容易掉**。它们短、句尾多；seed20 常只有 0.88–0.898。
   先备 seed 21 候选，能省掉一轮。`check_voice` 的 `音色` 失败就是 LTAS<0.90，
   不要只盯 f0。
6. `check_voice_joint` 的相邻段 f0 差阈值是 15Hz（>15 才 FAIL）。chunk3→4 差 15.0Hz 就是
   压线失败；把后一段换成更接近前一段的 seed，比事后 pitch 更干净。

本轮产出的可复用脚本：`qwen_regen.py`（按 seed 生成单段候选）、`score_cand.py`（候选打分）。

## v60：Qwen 的止损顺序——先定声音，再定文本，最后才补种

2026-12-25《年薪16万美元、暴涨77%：营销工程师到底狠在哪？》实测：成片 2:38.3、33 拍、
17/17 门禁 PASS；全流程约 1 小时 07 分，**约 50 分钟在 Qwen 音色返工**（两轮整片 + 约 20 个
整段候选），渲染只有 0.8 分钟。按下面顺序，能把返工压到一两轮。

1. **首轮用默认 INSTRUCT，不要自创。** 默认是
   `纪录片解说风格，语速偏快，吐字清楚，语气克制，带一点悬念感。`
   本片首轮自创“科技解说/语气笃定/揭秘感”，五段 raw f0 245–277Hz、LTAS 0.78–0.86，
   整片重配；换回默认后 raw f0 242–251Hz、LTAS 0.91–0.98。**INSTRUCT 会同时改语速、f0、LTAS**；
   换指令前生成的候选按旧风格作废，不能混用。`project_config.py` 已默认写入生效值。
2. **先跑一版五段，clean 后三关，只补失败段。** `SEED_MAP` 从上一个 Qwen 片抄只是起点，
   不保证跨文本；`check_voice` / `joint` / `drift` 一起看。只对 `LTAS<0.90`、段内漂移超线、
   或相邻 f0 超 15Hz 的段补候选。
3. **补种前先按三条硬条件筛。** raw LTAS ≥0.90；raw f0 在目标带（记住 atempo 会把它推高）；
   raw 时长能在目标章长内被 atempo 消化。`qwen_regen.py` 三个 seed 并行，`score_cand.py` 打分；
   不要只追单点 f0。**一段连续两批（≤6 个候选）仍不过，就改文本/指令/tempo，停止抽签。**
   本片 chunk1 抽了 4 批 12 个候选，最后是 seed25 + atempo 1.90 才过。
4. **以 clean 后读数为准；atempo 对 Qwen 的 f0/LTAS 非单调。**
   本片 chunk4 seed22 的成品 f0：1.22→266.3、1.24→260.2、1.25→267.8Hz；
   chunk0 的 `tempo_sweep` 预测 1.34→261.7Hz、clean 后实测 271.0Hz（sweep 不裁停顿）。
   所以 sweep 只用来挑区间，最终改 `TEMPO_MAP` → `clean_audio.py` → 三关。
5. **QC 读数只看“能不能过三关”，不要追完美。** `pitch_tune.py` 只处理三关余几 Hz；
   本片几次 0.9%–3% 的微调被频谱质心护栏拒绝（+130–145Hz），应改 tempo 或换候选，不要绕护栏。
6. **`check_sync` 报“章节首拍慢”时先看 ASR 原生边界。**
   本片 chunk3 的 03_01 起音很轻，吸附从 4.78s 推到 5.73s，首拍 cps 2.97、下一拍开头被吃；
   `check_cuts` 看不出、`fix_sync --fix` 也修不动。用
   `python restore_asr_cuts.py --chunks 3 --apply` 恢复 `audio/asr_times.json` 的边界，
   再复跑 `check_cuts → check_sync`；仍有首拍 <3.4，就删首拍的字或提高该 chunk 的 atempo。
   `check_sync` 只数汉字和数字读法，不数标点；短句多的首拍更容易“图赖着”。

**本片终版参数**：`INSTRUCT` 用默认；`SEED_MAP={"chunk_0":30,"chunk_1":25,"chunk_2":24,
"chunk_3":24,"chunk_4":26}`；`TEMPO_MAP={"chunk_0":1.33,"chunk_1":1.90,"chunk_2":1.42,
"chunk_3":1.82,"chunk_4":1.25}`；成品 f0 244.2/240.0/253.5/243.5/245.6Hz，
cps 5.98/5.89/5.92/5.69/6.04，三关 PASS，章间极差 13.5Hz。

## v62：回到 VoxCPM2 时，音色的收敛顺序（2026-12-26 雷阿尔城机场）

本片用回内置参考音 `q1`（`TTS_BACKEND="voxcpm"`、`VOICE="q1"`），5 段一场景一段，
`tts_preflight.sh --strict` + `tts_chunks.py --probe` 探针 RTF 1.9x，首轮约 4 分钟出齐。
首轮 clean 后**段间 f0 差 28Hz、总时长偏短**；用下面四步收敛到极差 9.1Hz，
没有整片重跑、也没有为几 Hz 重配整段（规则 137–139/151）。

1. **先把速度定住，再谈音高。** `TEMPO` 从 0.92 统一到 0.81（q1 的自然语速约 6.6 字/秒，
   0.81 后约 5.3，贴文案 5.8 字/秒预算），`clean_audio.py` 后重新量三关。
   不要在音高没收敛时来回改 atempo——它改变裁首尾与测量窗口，读数会跟着动（规则 139/145）。
2. **三关定位"哪几段"偏离，只补这几段。** `check_voice` / `check_voice_joint` /
   `check_voice_drift --chunks` 一起看，本片是第 1/2/4 段（chunk 0/1/3）离群：
   ```bash
   python regen_chunk2.py --chunks 0,1,3 --seeds 20,21,23,24 --post --target 238 --stop-on-pass
   python regen_chunk2.py --chunks 3 --seeds 25,26 --post --target 238 --stop-on-pass
   ```
   `--target` 贴**全片中位/参考音**，不要为了迁就偏高的段往上抬（规则 130）；
   `--post` 用成品口径打分，`--stop-on-pass` 过一条就停，别把整列种子跑完（v50）。
   第 1、2 段收敛到 237Hz 附近，第 4 段补两颗才下来。
3. **只剩几 Hz 用 `pitch_tune.py` 收口，排在最后。** 三关还差 0.4Hz 的相邻音高差，
   `python pitch_tune.py --chunks 2 --target 242.5` 做保留共振峰的微调即可；
   **`clean_audio.py` 会覆盖它的产物**，所以必须等 TEMPO / 章长 / 补种全部定稿再跑（规则 139）。
   之后重跑 `check_voice` / `joint` / `drift`，段间极差 9.1Hz、cps 5.25–5.76。
4. **对齐、切点、渲前锁定照常。** `align_asr2.py` → `build_audio_cont.py` →
   `check_cuts.py --fix`（本片修了 1 处晚半句的切点）→ `check_sync.py` →
   `check_all.py --phase pre_render` → 才渲。音色和切点会互相影响读数，锁定是最后一道。

**与 v60（Qwen）的区别**：Vox 有 `regen_chunk2 --post --target --stop-on-pass` 这条成熟链路，
不需要 `qwen_regen.py` + `score_cand.py`；也没有 INSTRUCT 这个变量，
首轮参数就是 `VOICE` / `TEMPO` / `SEED_MAP` 三项。共同的是**止损顺序**：
先定速度文本 → clean 后三关 → 只补失败段 → 最后残差微调，护栏不过就换候选，不硬拉。

---

## v67：多段音高互锁——短样没跑、早停被旧段拖死（2026-12-28 支付宝收款码 79 分钟）

《比印钱还难：支付宝十万张收款码的盲打系统》（36 拍、5 段一场景一段、2:30）。总时长约
**79 分钟**，其中 **TTS 44 分钟**（首轮 5 段约 7 分钟、补种 35 个整段候选约 37 分钟），
clean + 对齐 + 切点 2 分钟、6 进程渲染 2 分钟——**慢的八成是补种，不是渲染、不是模型**。

**发生了什么**
- 项目里有 `tts_probe.py`（短样预筛）和 `voice_plan.py`（全片组合），但一个都没用；
  首轮后直接逐段 `regen_chunk2.py --chunks N --seeds 20,21,23,24 --post --stop-on-pass` 抽签。
- 抽签数：chunk 0/1/3 各 4 个，chunk 2 抽了 9 个，chunk 4 抽了 12 个（合计 35，最后只用 5 个）。
  chunk_2 的 raw f0 分布 248.5–276.5Hz（参考 238.6±8% = 219.5–257.7Hz），9 个里只有 seed25
  落在带内；chunk_4 首个候选 seed20 的 raw f0=240.0 已在带内，却因接缝/全片极差与旧段冲突又抽了 11 个。
- `--stop-on-pass` 每批 4–6 个种子**全跑满**。原因：`pass_ok` 含一项"候选与现有 `chunk_*.wav`
  全片极差 ≤18Hz"，而当**其他段还是首轮偏高版本**（260–270Hz）时这个条件永远为 false，
  早停等于没有——先修 chunk 2 时 chunk 1/3/4 还是旧版；先修 chunk 4 时又等别人定稿。
- 开场 6 拍 132 字（含标点）→ 24.9s，超过 20s 建议线（WARN），到 `check_flow` 才看见，
  回头删字并同步 STRUCTURE handoff、结构卡、钩子清单，白改一轮。

**修法**
1. **Vox 首轮后，先短样再整段。** 首轮出齐 → clean → 三关；偏离段**先**跑短样：
   ```bash
   python tts_probe.py --chunks all --seeds 20,21,22,23 --pick 2
   # 只对每段入选的 2 个 seed 做整段（每段开头约 10 秒，成本约整段 1/4）
   python regen_chunk2.py --chunks 1,3 --seeds 29,31 --post --target 238 --stop-on-ok --ok-tol 8
   ```
   它把 9–12 个种子先缩到 2 个；探针只覆盖开头 10 秒，整段后仍要 clean + 三关。
2. **其他段还是旧版时，别用 `--stop-on-pass` 判早停**（会被旧段 f0 拖死）；用
   `--stop-on-ok --post --target <参考音/全片中位> --ok-tol 8`（只看目标窗 + 漂移 + 接缝，不依赖他段），
   或先删掉待重配段的旧 `chunk_<i>.wav`。一批跑完立刻 `check_voice`；**一段一轮（≤4 个种子）
   还不过就停手**，转 `tempo_sweep` / `pitch_tune` / 改文本，不连抽 9 个、12 个。
3. **一批候选落盘后，用 `voice_plan.py` 全局挑**（硬约束：±8%、相邻 ≤10Hz、全片极差 ≤18Hz、接缝），
   别按段逐个相邻凑。
4. **开场预算按字数卡死**：6 拍正文（含标点）≤100 字 ≈ 20 秒；写完开场 6 拍先
   `mock_timeline.py` + `check_flow.py` 看开场时长，再写正文（这次 132 字/24.9s，回来改了一轮）。

**账**：按 1–3 走，35 个整段候选 → 约 5 分钟短样 + 10 个整段 ≈ 15 分钟，省约 20 分钟；
按 4 走再省一次开局回改（约 5 分钟）。→ 规则 160–161。
