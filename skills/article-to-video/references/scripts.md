# 脚本索引

> 本文件是 v38 重构时从 `SKILL.md` 原样拆出的（正文未改，只调整了标题层级）。规则编号只在 [rules.md](rules.md) 里维护，这里不重复条文。

所有脚本都复制到项目目录里跑（`cp "$SKILL"/scripts/*.py "$PROJ"/ && cp "$SKILL"/scripts/*.sh "$PROJ"/`），和 `script_data.py` 放在一起；
`voices/` 也要一起拷（内置 q1 音色）。默认假设 `audio/chunk_0..N.wav`、`out/`、Windows Python/ffmpeg。

**重拷脚本时排除 `project_config.py`**：项目里那份带着本片的 `GROUPS` / `TEMPO_MAP` / `VOICE`，
被模板覆盖后 `check_voice` 的 cps 会翻倍、`check_voice_joint` 的 atempo 全变 1.000，而且**不报错**。
升级脚本时只拷 `check_* / skill_common / build_* / make_* / fix_* / restore_asr_cuts / evidence_compare / render / tts_chunks / regen_chunk2 / voice_plan / tempo_sweep / tts_probe / pitch_tune` 这些；`restore_asr_cuts.py` 属于 v60 的切点修复工具，`evidence_compare.py` 属于 v61 的关键证据对照图工具，`make_crops.py` 属于 v62 的整版信息图局部裁切工具（读项目里的 `crops.json`，别用模板覆盖它）。

## 先看这几个（v38 新增，v39 加 voice_plan，v40 加 tempo_sweep / pre_render，v56 加 tts_probe / pitch_tune）

- `check_all.py` — **门禁总入口**：`--phase pre|tts|audio|visual|pre_render|final|all`，一条命令跑完该阶段的全部门禁；
  `pre_render` 在切点定稿后、渲染前把 pre+tts+audio+visual 一起重跑（含依赖时间轴章边界的音色漂移），
  专治“修完切点、音色漂移结论变了还没发现就渲染”（v40）；
  打一张 `<阶段> <脚本> PASS/FAIL/SKIP` 表，FAIL 时带出它自己的 `[FAIL]` 行；`--json out/gates.json` 可二次消费；
  `--verbose` 打全量输出。缺脚本记 SKIP、超时记 FAIL，有 FAIL 退出码 1。判断以子进程输出里的 `RESULT:` 为准
  （`check_sync` / `check_title` 不打 RESULT，只看退出码）。用法见 [gates.md](gates.md)。
  **v48**：`--phase tts` 在还没有 `out/narration.wav` 时自动把 `check_voice_drift` 切到 `--chunks`，
  配音后可以独立跑三关；narration 生成后仍按章边界。
- `skill_common.py` — **共享库，不是命令行工具**：`load_script` / `load_timeline` / `num_cn` / `speak_units` /
  `f0_*` / `mfcc_*` / `db_track` / `silence_*` / `report`。v38 把 14 个门禁里抄了 2–9 份的口径收在这里：
  **改一次口径，全部门禁同步**（v34 的教训就是改了三个、漏了一个，靠观众听出来）。
  单独 `python skill_common.py` 什么都不做。
- `templates/run_env.sh` — 项目环境模板：`VIDEO_*`、`VOX_MAX_RTF`（v50 起默认 `5`）与 `WSLENV` 已经写好，只改 `<占位符>`。
  它把规则 33（漏登记就静默回落示例文案）和规则 55（路径变量别进 `WSLENV`）固化成了文件。
- `tts_preflight.sh` — **v41 TTS 预检（不是门禁）**：WSL 里跑 `bash scripts/tts_preflight.sh --strict`，
  检查 CPU 上有没有高占用的旧 python/ffmpeg、GPU 上有没有其他 compute app。v41 实测后台一个
  CPU 进程会把 RTF 从 1.2x 拖到 7–11x；有高占用或占卡就退出 2。它不能放进 Windows Python 的
  `check_all`，开 TTS 前手动跑；先清场，再 `tts_chunks.py --probe`。
- `freeze_script.py` — **v52 TTS 文本冻结锁（不是门禁）**：`check_all --phase pre` 通过后运行，
  写 `out/script_freeze.json`；`tts_chunks.py` 启动时按 sha1、运行中按每段口播文本快照核对，
  口播改稿就退出 4。只改画面字段不会触发（v57 修掉整文件哈希误停）；确认改 `text` 后删
  受影响 wav/raw，重跑本脚本再配。
- `legacy/regen_chunk.py` — 旧版单段重生成，**新项目别用**（用 `regen_chunk2.py --post --target auto`）。
  留在 `scripts/legacy/` 是让老项目还能找到它；`cp scripts/*.py` 不会拷它。
- `voice_plan.py` — **v39 候选全局选择（不是门禁）**：读 `audio/cand/`（按 manifest 的文本 sha1 过滤旧候选）、
  计算处理后 f0 和 2.5s/6s 接缝，按参考 ±8%、相邻 ≤10Hz、全片 ≤18Hz、接缝 2.5s≥0.95（或 6s≥0.975）
  搜全局最优；`--apply` 写回 `chunk_i_raw.wav`。它只预测 f0/接缝，MFCC/LTAS/cps 仍以 `check_all` 为准。
  **v46 用法**：先 `regen_chunk2.py --chunks <还没稳的段> --seeds 24,26,20 --post` 一次跑齐
  （一个进程、只加载一次模型），再 `voice_plan.py --apply` 全局选；不要单种子一次次重生。
- `tempo_sweep.py` — **v40 atempo 预检（不是门禁）**：在给某段换种子（4–5 分钟）之前，直接用现有
  `chunk_N_raw.wav` 扫一组 atempo（默认 0.90/0.94/0.98/1.02/1.04），逐行打成品 f0、与参考偏差、
  与前后段差、段内 10s 极差、cps，并标出能同时过门的取值。适合“差几 Hz、不想重配”的场合；
  选定后改 `project_config.TEMPO_MAP`，再 `clean_audio.py` + 三个音色门禁。atempo 不改真实音高，
  只是让裁首尾/窗口覆盖到的文字变了，所以门禁读数会动；它不替代听感检查。
- `tts_probe.py` — **v56 短样音色预筛（不是门禁）**：锁稿后、整段候选前，用每段开头约 60 字
  （约 10 秒）生成多个 seed 的探针，量处理后 f0/漂移，推荐每段 2 个 seed，并把整段生成命令
  拼好打印；结果写 `out/voice_probe.json`，探针和 manifest 落在 `audio/probe/`。同一模型进程
  只加载一次，候选按文本 sha1 缓存。它只是把明显偏高/偏低的 seed 提前淘汰，整段后仍要
  clean + 三关；探针不替代门禁。
- `pitch_tune.py` — **v56 保留共振峰的音高微调（不是门禁）**：在 `clean_audio` 之后、三关之前，
  对 f0 只差几 Hz 的产物用 `rubberband formant=preserved` 做 ±4% 内微调，不改时长、不重配；
  自动迭代到目标附近，并检查 MFCC 余弦 / 频谱质心 / 时长护栏。超过 ±4% 直接拒绝，应回去
  换 seed 或扫 atempo。改完仍要三关 PASS、复听，并重跑 `align_asr2 → build_audio_cont`。
  备份写 `audio/_pitch_backup/`；重跑 `clean_audio` 会覆盖，需再跑一次本工具。

## 脚本

复制到项目里、和 `script_data.py` 放在一起；`voices/` 也要一起拷（内置 q1 音色）。默认假设 `audio/chunk_0..N.wav`、`out/`、Windows Python/ffmpeg；音色优先用 `audio/prompt_ref.wav`，没有就用 `voices/<VOICE>/`。

- `scripts/freeze_script.py` — **TTS 文本冻结锁（v52，新增）**：`check_all --phase pre` 通过后
  写 `out/script_freeze.json`（每段口播文本 sha1）；`tts_chunks.py` 启动时检查，运行中还会
  按每段口播文本快照比对，在下一段生成前拦住中途改稿（v57；不再比对整份
  `script_data.py` 文件哈希）。`--check` 只校验不写；只改 `img/big/sub/layout` 不触发。
  确认改 `text` 后，删受影响 wav/raw → 重跑本脚本。
- `scripts/tts_chunks.py` — 长段配音；**默认 VoxCPM2 + 内置参考音 q1**（`TTS_BACKEND="voxcpm"`、`VOICE="q1"`，默认种子取 `voice.json` 的 `preferred_seed`，可用 `SEED_MAP` 逐段覆盖），`TTS_BACKEND="qwen"` 切 Qwen3-TTS 1.7B CustomVoice 备选链路（Qwen 默认 Vivian，`SPEAKER_MAP`/`INSTRUCT` 可按章切换）；自动按 `voice.json`/`TEMPO`/`TEMPO_MAP` 调速，Qwen 尾部补 0.5s 静音。
- `scripts/qwen_regen.py` — **v59 起 Qwen 单段补配**：`python qwen_regen.py <seed> <chunk>`，写 `audio/cand/qwen_chunkN_seedS.wav`；一次可用 2–3 个进程并行跑不同 seed（16G 卡同时最多 3 个模型）。它只生成 raw 候选；clean / atempo 后的三关读数才是交付依据。
- `scripts/score_cand.py` — **v59 起 Qwen 候选打分**：`python score_cand.py "audio/cand/qwen_chunkN_seed*.wav"` 打 f0、段内漂移、LTAS、MFCC；先筛 LTAS≥0.90、f0 在目标带、raw 时长能进章长，再决定是否 clean 复核。不要只按单个 f0 选。
  **v41：chunk 文本 >300 字会提示拆成“一场景一段”**（VoxCPM2 `max_len=2000`，长上下文慢且会截断）。
  **v34 起每段写完打「整段 f0 / 前 20s / 段内 10s 极差 / 窗曲线」**，并跟已出的段比（>12Hz 直接 FAIL）；
  FAIL 时给出带 `--post --target <上一段 f0>` 的 regen 命令。
  **v39 加 `--probe` 速度预检**：约 10 秒测试句打 RTF；默认超过 `--max-rtf 5` 退出 2（v50 从 10 收紧）。
  正式段也打 `rtf`，超过阈值会在当前段写完后停下（`--max-rtf 0` 关闭）。RTF 异常先查卡/进程，
  别再铺开跑种子网格。v50 起 10x 太松：实测 8x 会漏过、白烧整批种子；干净环境 1.2–2x，5x 留 2.5 倍余量。
  **v46 加 `--stop-on-fail`**：整段 f0 不合格就退出 3，不再生成后面的段。
  **v52 收紧用法**：≤5 段不建议开——每次停下都要重载模型 1.5–2.5 分钟，往往比跑完再补
  失败段更慢；≥6 段或同一类失败连续出现时才用。内部 f0 预检先按 `clean_audio.speech_edges`
  裁首尾静音再量，漂移 FAIL 线 30→40Hz（25–40 只提示）；启动时检查文本冻结锁，运行中
  比对 `script_data.py` 哈希，改稿就退出 4，不再白烧下一段。
- `scripts/clean_audio.py` — 逐段 atempo（`TEMPO_MAP` 优先，其次 `TEMPO`，都没写则取 `voice.json` 的 `atempo`，从 raw 一次到位；没有 raw 时 WARN 会叠加）、去段首瞬态、压缩长停顿（修“每节卡一下”）。**会覆盖 `pitch_tune` 结果，务必最后再做 pitch_tune。**
  **v49**：段尾不再要求“最后 200ms 连续 > -38dB”，改用 **-50dB 找最后一个有声窗 + 0.25s 余量**，
  避免末字尾音里的短气口被误判成静音（本片「彩蛋」的「蛋」曾被整字切掉）。段首仍用 200ms
  SUSTAIN 排除开头的咔哒；改完从 `*_raw.wav` 重清，并用 `check_audio_tails.py` 复核。
- `scripts/regen_chunk2.py` — **音色漂移主力**：每段按 4 个种子生成，候选落 `audio/cand/`。
  v34 新增 `--post`（候选先跑 atempo+裁首尾+压停顿再量 f0——raw 与成品的前 20 秒覆盖的不是同一段文字，
  实测差 15.5Hz）与 `--target auto`（贴**上一段成品**的整段 f0）；打分里加「段内极差 >30Hz 重罚」
  「接缝余弦 <0.965 重罚」。**这是唯一推荐的重挑方式**，不要再"试两个种子→看结果→再试两个"。
  v39：接缝打分改用门禁同口径（2.5s 低但 6s≥0.975 不重罚）；候选写 manifest 文本 sha1；
  每个候选打 `rtf`，超过 `--max-rtf 5`（v50 从 10 收紧）就选完当前候选后停下。
  **v48**：`--stop-on-ok`（默认关）+ `--ok-tol 6`——候选 f0 进入目标窗口、漂移 ≤`--max-drift`、
  接缝通过就立即停，不再烧后面的 seed；候选网格第一列先出 seed20，漂移 40–50 先 `tempo_sweep`。
  **v50**：`--stop-on-pass`（默认关，需配 `--post`）——候选同时过成片硬门槛（参考 ±8%、
  与现有成品段全片极差 ≤18Hz、段内 10s 极差 ≤40Hz、LTAS ≥0.90、接缝 2.5s/6s 规则）就
  立即选它写 `chunk_<i>_raw.wav` 并停本段后续 seed；不再把整批跑完。
- `scripts/regen_chunk.py` — 老版单段重生成（保留兼容，参数写死目标 243Hz）。
- `scripts/make_voice_ref.py` — 从视频/音频抽音色：词级时间戳 → 切片 → 去伴奏 → `voices/<name>/`。
- `scripts/check_voice.py` — 量段基频/LTAS/MFCC/语速；Vox 门禁 ±8%/段间 ≤18Hz，Qwen 预置音色 ±16%/≤35Hz；参考音默认 `audio/prompt_ref.wav` → `voices/<VOICE>/`（`VOICE` 取环境变量 > `project_config.VOICE` > 后端默认：Vox 为 `q1`、Qwen 为 `qwen_vivian`）；`--baseline 上一版/audio` 对比系列音色；TEMPO<0.80 会 WARN。
  **v34 起判据用整段 f0**（10 秒窗逐段取中位再取中位），前 20 秒只打出来做对照；段内极差 >40Hz 判
  「段内漂移」FAIL、>25Hz WARN；`--f0-window N` 可回旧口径对照。
- `scripts/check_voice_joint.py` — **相邻段音色一致性门禁（v27）**：逐段量处理后的 f0/cps/atempo，
  再量「上一段尾 2.5s 到这一段头 2.5s」的 MFCC 余弦。判据：相邻 f0 差 >10Hz、交界余弦 <0.95、
  atempo <0.80 直接 FAIL；>6Hz / <0.965 给 WARN。它抓的正是「每段都像参考音、拼接处却换了个人」——
  旧版那一对是 13.8Hz + 0.944。v39：2.5s 低于 0.95 但 6s 上下文 ≥0.975（`--min-cos-6s`）时
  判为句尾/句首内容边界，降为 WARN；`--min-cos-6s 1.0` 回到旧严格口径。
- `scripts/check_audio_tails.py` — **段尾完整性门禁（v49，新增）**：清理后每个 `audio/chunk_*.wav`
  的最后 100ms 必须 ≤ -45dBFS，否则说明文件停在语音中途、末字/尾音可能被切掉。它不进音色三关，
  专治“音色全 PASS、成片却在某个字上断一下”；`check_all --phase tts` 已包含它。
- `scripts/check_voice_drift.py` — **逐章漂移门禁（v34，新增）**：按成片（`out/narration.wav` +
  `out/timeline.json`）**逐章**量 f0，并给每段 10 秒窗曲线；`--chunks` 可直接量 `audio/chunk_*.wav`。
  判据：章间极差 >18Hz FAIL（>10 WARN）、某章偏离全片中位 >15Hz FAIL（>10 WARN）、
  单段 10s 极差 >40Hz FAIL（>25 WARN）、「整段 vs 前 20s」差 >10Hz WARN。
  它抓的是 `check_voice` / `check_voice_joint` 的盲区——这两个都只看前 20 秒：
  v34 那条片子前 20 秒 242.8Hz 合格、整段 275.3Hz、收尾章 290Hz，两个门禁全 PASS。
  **渲染之前跑它**，别等成片被说"后面变尖了"。
  v39：短于 2s 的尾窗不参与（`--min-tail`，默认 2.0；`0.5` 回旧口径）——0.77s 残窗曾被量成 360Hz。
  **v52**：章级模式先裁掉章节首尾静音（与 `clean_audio` 同口径；`--no-trim-edges` 只作复现旧读数），
  避免章间空白/结尾卡空白把 f0 读数推高或推低 7–20Hz；章段与 chunk 的读数应能互相印证。
- `scripts/align_asr.py` — 16kHz faster-whisper 词级对齐 → `asr_times.json`。
- `scripts/fix_boundaries.py` — 只用静音判据修切点（中文数字被转写错时用），`--dry` 先看会改哪几处。
- `scripts/fix_cps.py` — **切点漂移主修法（v13）**：按“字/秒越界”判据，用音节流 + 听音尾匹配
  把切点挪到 ±2.5s 内让前后两拍 cps 都最接近 5.9 的开口；`--dry` 先看。**优先于 `fix_boundaries`**。
- `scripts/check_cuts.py` — **切点静音体检（v15）**：逐个 beat 量「切点前 80ms 的平均电平」，
  落在语音里（> −34dB）就报出来，并给出 ±tol 内最近的静音结束处（再按前后两拍 cps 挑，同分取最近）；
  `--fix` 写回 timeline/srt/解说稿（音频不动，之后重渲约 3 分钟）。它抓到过 `02_03` 字幕早切 1 秒，
  也验证出 `fix_cps` 把 `05_00` 挪进了静音里。**v18 起还查“晚半句”**：切点落在句中词间停顿上
  （这一拍 cps > 6.8、前面 1.4s 内有一处 ≥0.20s 的句间停顿、切点比它晚 ≥0.35s）时，
  给出真正的句首并一起 `--fix`；`--no-phrase` 可跳过。
  **v28 护栏**：挪过去如果会把上一拍压到 >7.6 字/秒，说明那次停顿是**句中**的，直接跳过——
  旧版没有这条护栏，把 `03_01` 挪进「第三家，Klarna」中间，观众看到的是"图先跳、声音后到"。
- `scripts/check_sync.py` — **图/声对时门禁（v28 / v31）**：数汉字 **+ 数字的中文读法**
  （`num_cn("3525")` = 6 个字，不是 0 个）和英文词（按 2 个字），
  逐拍量「这一拍分到的字/秒」+「切点前 80ms 的电平」。>7.2 字/秒 = 切点被抢（图早于声），
  <3.4 = 上一张图赖着（图晚于声），切点前不是静音 = 切在话中间。末拍用「文件里最后一次开口」
  当结束（不算结尾卡的 2.2 秒），末拍语速偏快只报 info（没有下一刀可挪）。
  **v38 起数字读法统一走 `skill_common.num_cn`**：以前缺 `faster-whisper` 时它退化成
  「每个数字算 1 个字」，数字多的镜头会被低估 cps（v31 那类误报的根）；现在与文档口径一致。
- `scripts/fix_sync.py` — **`check_sync` 的修复端（v31）**：按「这一拍分到的语速」把切点挪回真正的句首，
  只落在「静音之后的开口」上，并带**方向约束**（太快只能往前挪、太慢只能往后挪，
  不许靠"把下一刀往后推"来把 cps 凑好看）。`--fix` 写回 timeline/srt/解说稿，之后重渲。
  `build_audio_cont` 的 `snap_forward_to_pause` 会把切点吸到句中停顿的结束（实测晚 1.3 秒、
  8.2 字/秒），`check_cuts` 判不出来（那点确实在静音里），这个脚本专治这一种。
  它治的是 `check_cuts.py` 看不见的那一类：切点确实落在静音里，但那口静音是**句中的**。
  `--speak 7.2 3.4` 可调阈值。**`check_cuts --fix` 之后必须再跑一次它。**
- `scripts/restore_asr_cuts.py` — **v60 恢复某一章的 ASR 原生边界**：当 `check_sync` 只报
  “章节首拍慢、下一拍切点晚”，而 `fix_sync --fix` 说“没有更早开口”时用。它按 `GROUPS`
  找到每一章的第一拍起点，把整章拍点退回 `audio/asr_times.json` 的 `times`（ASR 边界本来
  就在上一句收尾/下一句开口之间）。默认只预览，`--chunks 3 --apply` 写回 `out/timeline.json`；
  写回后必须复跑 `check_cuts → check_sync → check_all --phase pre_render`。它不重配、不重跑 ASR。
- `scripts/build_audio_utils.py` — 垫乐、音效、混音、SRT、解说稿。
- `scripts/build_audio_cont.py` — 连续音频 + 分轨 + `timeline.json`；切点吸附到开口。
  **v41：全局吸附后再把每组首拍钉回 `offsets[gi]`**（首句轻声起音被漏检时，章节标签不会晚 1.65s）。
  **v52**：末拍不是纯听时，末拍/末章收在 ASR 最后一句的真实结束，不再跟到带 `TAIL` 的 total
  （否则结尾卡空白会被章级音色门禁量成伪漂移）；纯听末拍保留 hold。
- `scripts/patch_timeline.py` — **只改画面不重算时间**：把 `script_data` 的
  `layout/img/big/eyebrow/extras/**clip**` 同步进 `out/timeline.json`（并重写 srt / 解说稿），
  不碰 `build_audio_cont`，`fix_cps.py` 的切点不会被冲掉。**v33 起连 `clip` 一起同步**——
  以前漏了它，把静图改成片段后 timeline 里 `clip=""` 还在，渲染出来还是静图且不报警。
- `scripts/beat_sheet.py` — **逐拍核对表（v33）**：按 `timeline.json` 每拍抽一帧（起点 +0.9s，
  不是中点），帧下面写这一拍的口播，分页输出 `out/逐拍核对_1..N.png`。审"图有没有配错这一拍"用：
  比播放成片快、比扫缩略图准（缩略图看不出"图比话早一拍"）。`--ids 04_00,04_01` 只核改过的那几拍。
- `scripts/make_short_clips.py` — **极短原片专用**：按 `CLIP_SRC` 裁切 + `setpts`/`minterpolate`
  补帧到 beat 时长（`CLIP_SIZE`/`CLIP_CROP` 可逐段覆盖），**多要 15 帧再截断**（minterpolate 会少 2–6 帧），
  帧数严格 = beat×30，不会出现 13fps 抽帧感；`HOOK_BEATS` 里的 beat 交给 `make_hook_clip.py`。
- `scripts/make_hook_clip.py` — **三段式开场（v13）**：原速 → 慢放回放 → 余波，每段多渲 12 帧
  再精确取前 N 帧（`minterpolate` 会少帧）；顶部 CONFIG 改 `STAGES` / `CROP` / `SIZE`。
- `scripts/make_cover.py` — 从成片抽钩子镜头做封面（1080×1920），可加 `--ratios 6:7` 出分享卡比例。
- `scripts/publish_copy_template.md` — 发布文案模板：封面 + 原视频号五项（短标题 / 描述×2 / 话题 / 置顶评论）+ **第六节 X 中文圈**（主推/备选推文、Thread 跟帖与链接位置）+ **第七节 订阅号**（公众号标题×3、分享摘要、视频上下导语与出处、群/朋友圈推荐语）+ **第八节 视频号直接可用版与私域转发** + **第九节 微博**（≤30 字标题表格 1 主推 + 2 备选、前 140 字见反差、正文 ≤400 字、2–4 个 `#话题#`、评论区自评 2 条、主贴不带外链）+ **第十节 抖音**（≤30 字描述首行标题表格 1 主推 + 2 备选、作品描述主推/备选、`#话题` 3–5、置顶评论与自评 2 条、封面 3:4 安全区）+ 五平台自检表（第十一节）。
- `scripts/check_title.py` — 短标题字符门禁：只查第一节「短标题」表；平台只认书名号/引号/冒号/加号/问号/百分号/摄氏度，逗号换空格；超 16 字、含 `@` 等直接 FAIL。
- `scripts/check_publish.py` — **五平台发布文案门禁（v65 起，v66 补微博标题，v69 补抖音）**（在 `check_all --all` 的 final 阶段跑，不卡 `pre` 冻稿）：查 X 推文/跟帖加权字符 ≤280（汉字算 2、URL 按 23 计）与 `#` ≤2 个、订阅号标题 ≤64（主推 >26 提醒）/摘要 ≤54 字/导语与转发语齐全、视频号描述与私域配文、微博标题 ≤30 字（含标点空格，无 `#`/URL，标题与正文分开填）/前 140 字实质 ≥60 字/正文 ≤400（硬上限 2000）/`#话题#` 2–4/主贴无外链/自评 ≥2 条、抖音标题 ≤30 字（无 `#`/URL）/作品描述 ≤1000 硬上限（实用 ≤200）/前 60 字实质 ≥40 字/`#话题` 3–5/置顶评论 + 自评 2 条/无导流词；旧格式 `out/发布文案.md`（无第六节）默认 SKIP 退出 0，v64 三平台格式（无第九节）/v68 四平台格式（无第十节）默认 SKIP，v65 微博节缺标题小节非 strict 只 WARN，`--strict` 强制五节与微博/抖音标题齐全。
- `scripts/image_margins.py` — 量配图空白边（四角色/alpha → 墨迹 bbox），按内容占比建议 `card` / `poster` / 不裁，可 `--crop` 生成 `assets/` 衍生图。
- `scripts/action_scan.py` — **动作体检**：剪辑点检测 + 小 ROI 逐帧差峰值表 + 峰值附近放大拼图（`--sheet`）。
  回答“素材里到底有没有那一下、在哪一帧”，并会把“画中画/转场”这类伪峰值标出来。
- `scripts/make_action_hook.py` — **动作三段式**：原速 → 慢放回放（minterpolate）→ 收势，
  压白闪/抖动/「啪！0.015 秒」冲击字，直接写 `clips/<beat_id>/` 帧序列（改顶部 CONFIG 即可）。
- `scripts/render.py` — 竖屏渲染器（**卡片内配图按全局时间连续机位 `image_card_box(b, t_abs, bw, bh)`：
  1.22 倍底图视口、按图片名固定相位、z=1.04–1.09，同图跨拍不重置（v53；`beat_motion()`/`motion_box()`
  只保留给 `t_abs=None` 的旧路径）；`poster_card` 同样接收 `t_abs`；**整帧位置固定、不做按拍
  `slow_zoom`**，光扫 `light_sweep(frame, (t % 8.0) / 8.0)` 全片 8 秒周期；`card_composite_big()`、
  `bg_for_card()` 浅压暗 + 上下 scrim**；
  **`python render.py parallel 6` 多进程分段渲染**；**场景首拍黑场淡入 `SCENE_FADE=0.22`（章节呼吸，v18）**；固定卡片窗口（整帧不推近）+ 动态 B-roll + 自适应压暗 + 下划线修复 + `poster` 竖卡 + `cover` 整屏 + **`phone` 设备卡（竖屏整帧不裁）** + **`diptych` 前后对照** + 超宽横幅深色卡底 + **文字类版式的满幅视频窗口 `clip_window`** + **图表版式的模糊动态底 `clip_bg_fill`** + `assets/` 回落；9 种结构版式 `chat`/`layers`/`flow`/`compare`/`bars`/`kpi`/`list`/`terminal`/`quote`，数据走 beat 的 `extras`；大字几何由 `layout_text_box()` / `fit_text_in_box()` 统一决定）。
- `scripts/check_structure.py` — **结构卡门禁**：口播承诺条数 vs 章节数（`part` 去重；
  条数词表含「件/个/条/步/种/**笔**」，名词表含「事/问题/…/**账**」，序数「第二笔账」不算承诺）、
  单章时长/拍数上限、每章 `q` 与 `handoff` 是否齐全；**v14 起还查“分组装不装得下章节”**：
  口播说了「两个身份 / 就两层」就必须有 `STRUCTURE['groups']`，每章要写明 `group`，
  且 `groups[].ops` 的字面必须等于该组章节的 `label`（路线图写“采购·分餐·食客”，章名就得是这三个词）。
  v1/v2 那两次“跳跃”与 v14 那一次“就两层、关联不大”都能在写 beat 前拦下。
  **v16 补一条 WARN**：某个分组 ≥3 章且占总章数过半时提醒「路线图那一拍有没有说清为什么这边多」——
  它拦不住“分组名装不下那一章”（那只能人工做容器填空，见阶段 0.9 三点六）。
  **v18 起还查「交接句是不是真念出来了」**：把 `handoff` 与「本章末两拍 + 下章头两拍」的 `text`
  比最长公共子串覆盖率，<60% 判 FAIL，并提示「只写在结构卡里，观众听不到」（见规则 67）。
  **v42 起再查「问题只问一次」**：handoff 带问号、下一章首拍与它的最长公共子串覆盖率 ≥60% 判 FAIL，
  专门拦“章末问一遍、下章首拍又问一遍”的复读机（见规则 115）。
- `scripts/check_text_gap.py` — 大字压没压画面：逐 beat 复算字形 bbox 与卡片顶边，间距 <12px 判 FAIL。
- `scripts/check_facts.py` — **事实口径门禁（v68）**：读项目根目录 `facts.json`，逐条核对
  ① `source` 引文（去空白标点后子串）必须在原文出现；② `forbidden` 词不得出现在口播/字幕/大字/面板/发布文案（命中即打印位置与上下文）；③ `must` 正则至少命中一次；④ 自动数字核对：口播里的「百分之X」「X%」「X万·亿」原文必须有同值写法（中文↔阿拉伯互认）。缺 `facts.json` → PASS 但提醒（老项目不拦）。挂在 `check_all.py --phase pre` 第 1 位。回归：把「分成三组，一组只翻课本笔记」与一句自造的「百分之七十」塞回旧稿 → FAIL 5 项全抓出。
- `scripts/check_plain.py` — **白话门禁（v35 / v44）**：口播里的行话命中（内置 30 条“行话 → 日常说法”对照，命中就打印替换建议）、阿拉伯数字、英文缩写（AI 进白名单）、正文章节数、每章口播字数；**v44 新增典故检查**：`ALLUSION` 词表（一磅肉 / 潘多拉 / 特洛伊…）命中后，同一章 ±1 拍内没有解释字就 FAIL。
  v1（2:46，十个门禁全 PASS）被一句「太深奥了，没有相关背景的根本看不懂」否掉——这个脚本就是那次的判据固化。
  回归：`--script out/v1/script_data.py` FAIL（7 处行话）、当前版 PASS（0 处）。`--level easy` 更严（数字 >4 / 英文 >2 就拦）。
- `scripts/check_flow.py` — **叙事流畅度门禁（v36）**：一条片子的配音/字幕/画面/十个门禁全 PASS，
  观众却说「不熟悉这个人、素材拼接、很跳跃、直接弃看」——这一条管的就是那个盲区。
  四项判据：[A] 开场锚定（第 1 拍不许人称代词开头，必须有观众认识的锚词；`CAST` 首位 ≤第 2 拍）、
  [B] 时间框架（同章里“N年后”之后又“几天后”= 两个时间框架，判 FAIL；明写年份倒退也 FAIL，
  并把每章时间轴打出来）、[C] 报号（part>0 的章首拍要报“第 N 件”）、
  [D] 章长均衡（max/min ≤1.8）、**v42 [E] 开场 >20s WARN / >26s FAIL、[F] 面板版式 extras 不得为空**
  （`kpi/flow/compare/bars/chat/layers/list/terminal` 空了会得到空白舞台）。`--max-ratio` / `--max-cast` 可调。
  回归：v1（2:16，被否）FAIL 6 项，v2（2:03）PASS。
- `scripts/check_hooks.py` — **开场门禁（v37）**：专治「开头不够吸引人、容易划走」，而配音/画面/结构
  门禁全 PASS 的那种。读结构卡的 `dropoff` + `hooks`，七项判据：钩子 ≥3 且含反差 + 冲突、第 1 拍锚词
  （必须在 `check_flow.ANCHOR` 里）、先进词在 `awe_by` 拍内、冲突在 `conflict_by` 拍内、
  **反差对顺序**（`fancy` 必须早于 `plain`）、承诺在 `promise_by` 拍内、
  **梗不许被同拍否定**（同拍出现「不是 + 重启」就 FAIL——v1 就是这么被否的）。
  回归：v1 FAIL 7 项，v2 PASS。`--relaxed` 只报 WARN（老项目兼容）。
- `scripts/check_hook_gap.py` — **钩子梯子门禁（v73）**：专治「开场有钩子、中间隔几十秒没有新钩子、
  推进像念清单、观众弃读」。读 `STRUCTURE["hook_ladder"]`（`{"at": 拍号, "type": 类型, "beat": 提要}`），
  四项判据：[A] 梯子 ≥8 条；[B] 开场 ≥3、正文每章 ≥2、收尾 ≥1；[C] 正文每章前 2 拍有一条（章首接住上一章
  章末钩）、后 2 拍有一条（章末抛出）；[D] 正文相邻钩子最大间隔 >18s FAIL / >12s WARN、中位 >8s WARN
  （收尾章内部只回结论，不计入最大空档）。时间取 `out/timeline.json`，没有就按 5.7 字/秒估；缺
  `hook_ladder` 时退回从 `hooks[].at` 抽拍号（老项目正文 0 条 → FAIL）；`at` 写了不存在的拍号报 WARN。
  实测：某片 v1 开场 16.0s 用完 5 个钩子、下一个 45.4s（空档 29.4s）→ FAIL；v2 24 条梯子、正文最大
  9.5s、中位 4.5s → PASS。`--script out/v1_backup/script_data_v1.py` 回归必须 FAIL。
- `scripts/check_pauses.py` — **句读门禁（v20）**：文本层查「相邻两个分句开头相同 ≥4 字」
  （= TTS 一定读成复读机，改标点没用，只能改文案）；音频层查「带句号/分号的一拍内部必须有 ≥0.15s 静音」
  （实测正常 0.24–0.50s，<0.12s 就是两句话贴脸）。`--no-audio` 在配音前只查文本；`--min-gap` 可调。
- `scripts/make_code_card.py` — **源码/终端卡自绘（v20）**：`--file/--text` + 深色编辑器 + 行号 +
  语法高亮（js/py），按比例（1.421 = `full`、1.776 = `card`）出图；**四边按机位留安全边**
  （平移单边最多切 9.5% 宽、`pan_up` 最多切 12.1% 高，默认留 11%/6%），并打印最长一行是否越界。
- `scripts/check_visual_mix.py` — **画面配比门禁（v12）**：清晰图镜头占比（≥60%）、`text` 占比（≤8%）、
  `list`/`layers` 是否清零、同版式是否连续、`full` 卡的图宽高比是不是 1.42；**v42 起对“用了 `.gif`
  却没有 `clip`”直接 FAIL**（PIL 只会取首帧）；**v51 起对“多格漫画/拼图整张入画、每格任一边
  <300px”直接 FAIL**（按版式算每格实际显示尺寸，`--min-panel` 可调）；**v61 起对 `compare` /
  `kpi` 文字面板复述证据给 WARN**（规则 147，指向 `evidence_compare.py`）；回答"这一版到底有多少画面、动没动"。
- `scripts/crop_panels.py` — **多格漫画裁格（v51）**：检出横竖内部白缝（2×3 / 3×3 等），按格裁切、
  默认 2× LANCZOS + unsharp，输出 `assets/imgXX_p1..pN`；解决“六格整张进 poster 每格只剩
  285×253、手机上脸和动作看不清”。只裁图，不改 `script_data.py`；配 `check_visual_mix.py` 新门禁。
- `scripts/evidence_compare.py` — **关键证据对照图（v61）**：从两张原照（如 AIP 流传版 / IAS 官网版）
  裁出对应局部并排放大 + 红圈标注；局部模式 `--box-a/--box-b` + `--circle-a/--circle-b`，
  全景总览模式 `--overview` + `--marks-a/--marks-b`；固定 1344×756、默认左右留 100px 安全边距
  （避免 `card/hook` 推近裁掉标题首字）。替代 `compare` / `kpi` 文字面板；改画面走 `patch_timeline.py`。
- `scripts/make_crops.py` — **整版信息图按话术裁局部（v62）**：读项目根目录 `crops.json`
  （`--init` 生成模板，样例见 `scripts/templates/crops.json`），`crops` 用审图参考视图
  （默认 1080×608）的绝对坐标按原图等比换算，`prop_crops` 给非 16:9 源图用 0–1 比例坐标；
  每块 2× LANCZOS + UnsharpMask 后写 `assets/<name>.png`。`--only` 只重出指定块、
  `--sheet` 拼一张带名字的缩略图一次目检、`--list` 只打印清单。它**不猜边界**（信息图没有
  格线，`crop_panels.py` 会自动分格的那套不适用），坐标要人看着图逐块定。
  裁完按规则 150 做 preview + 成片双抽帧目检；只改 `img` 不重配音。
- `scripts/article_prep.py` — **文章地址 → 项目**：路径归一（`E:\` ↔ `/mnt/e/`、`%20`、全角引号、UNC）、
  图片解析并复制成 `assets/img01.png`、每张图的内容占比与 `card/poster/裁切` 建议、字数与时长预估、
  按章节的段落/图片/链接/数字摘要 → `out/article_digest.md`。
- `scripts/workspace/organize_workspace.py` — **工作区整理（v17）**：扫描工作区，项目按
  `<创建日>_<slug>` 归到 `work/`（≤24h）或 `archive/<创建月>/`（>24h），编号素材包 → `sources/`，
  文档 → `library/`；默认 dry-run、`--apply` 才动；幂等、写 `INDEX.md` 与 `archive/_manifest.json`（可回滚），
  并把项目里写死的绝对路径同步到新位置。同时兼容「项目在根目录」与「项目在 `work/` 下」两种历史布局。
  **放在 `scripts/workspace/` 是故意的**：它不是项目脚本，不要跟着 `cp scripts/*.py` 拷进项目。
- `scripts/align_asr2.py` — 拼音词级对齐（同音字不再带偏切点），新项目首选，输出同 `asr_times.json`。
  **v48**：按 chunk 缓存 `audio/asr_cache.json`（音频 SHA1 + 模型 + 词级单元）；全量 156.8s →
  全命中 4.1s，只改一段 34.7s。`--refresh` 强制全量，`--no-cache` 不读写；换 atempo 只重转变化段。
- `scripts/make_clips.py` — 参考视频 → `clips/<beat_id>/` 帧序列（按 beat 时长映射）；`CLIP_FILE` / `CLIP_CROP` / `CLIP_SIZE` 支持两条源片混用、裁竖构图、竖尺寸卡片。
- `scripts/make_scope.py` — **原声示波器（v25）**：从真实 wav 画 1080×300 的波形带
  （峰值包络 + RMS + 秒标尺 + 脉冲刻度），另存 42% 亮度的暗版给"还没听到"的那一半；
  `extras.scope.seg` 可以让一拍只画整段的一部分。
- `scripts/mock_timeline.py` — **配音之前先验版式（v25）**：按 5.7 字/秒 + `hold` 秒数
  估一份 `out/timeline.json`，可以先 `render.py preview` 看 `listen` / 面板版式对不对，
  等 40 分钟配音出来才发现窗口高度不对，返工成本是重渲整片。
- `scripts/video_sheet.py` — 参考视频逐秒缩略图 + 剪辑点 + 镜头区间。
- `scripts/qa_video.py` — CFR/解码/帧差/响度检查。
- `scripts/check_audio.py` — 声音门禁：开头瞬态/爆音/长停顿/切点对齐/响度。
- `scripts/contact_sheet.py` — 按镜头抽帧拼成 `配图对照.png`，人工核对配图。
- `scripts/project_config.py` — 脚手架模板；默认启用 `TTS_BACKEND = "voxcpm"`、`VOICE = "q1"`。可选 `GROUPS`（一场景一段）/ `TEMPO` / `TEMPO_MAP`（逐段 atempo）/ `SEED_MAP`；Qwen 备选参数 `SPEAKER`、`SPEAKER_MAP`、`INSTRUCT`（模板里保持注释，只有 `TTS_BACKEND="qwen"` 才用）、`INSTRUCT_MAP`、`QWEN_MODEL`。
- `scripts/ffmpeg_path.py` — 自动定位 ffmpeg/ffprobe（避开 WSL 下 `%USERNAME%` 乱码）。

环境变量：`FFMPEG`、`FFPROBE`、`FONT_BOLD`、`FONT_MED`、`ASSET_DIR`（或 `render.py --assets <dir>`；WSL 不会自动透传任意环境变量，除非写进 `WSLENV`）、`VOICE`、`TEMPO`、`PROMPT_WAV`、`REFERENCE_WAV`、`PROMPT_TEXT`、`VOX_MODEL`、`VOX_STEPS`、`VOX_SEED`、`VOX_CFG`、`VIDEO_BRAND`、`VIDEO_TITLE`、`VIDEO_SUBTITLE`、`VIDEO_KICKER`、`VIDEO_CREDIT`、`VIDEO_END_*`、`VIDEO_SOURCE`、`VIDEO_TITLE_GHOST`、`VIDEO_DATA_SOURCE`、`VIDEO_OUT`、`SOURCE_VIDEO`（参考视频路径，优先于 `script_data.VIDEO_SRC`）。

当前故事的音效重点 beat 在 `build_audio_utils.py` 的 `IMPACT_IDS` / `RISER_BEFORE` 里改。
