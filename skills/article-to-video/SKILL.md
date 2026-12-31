---
name: article-to-video
description: 把 Markdown 文章（尤其中文公众号）做成带解说的短视频：给一个文章地址（Windows/WSL 路径、公众号链接）就能开工——VoxCPM2 本地 GPU 参考音克隆长段配音（默认内置参考音 q1；也可切 Qwen3-TTS 1.7B 预置音色）、文章配图与原片 B-roll、连续音频、ASR 词级对齐字幕、手机优先的竖屏/横屏动态画面；也用于返工：开头不吸引人/容易划走、开场自造原文没有的设定、**中间平铺直叙、隔十几秒没有新钩子、推进不吸引人容易弃读（v73）**、说三件事却讲了七件、中间跳跃突然换话题、不熟的人听着像素材拼接、图和话对不上（太早/太晚）、全是文字像 PPT、关键证据用文字说服力差、声音像叠在一起或中途换了个人、竖屏素材显示不全、卡顿冻结断音、只有一条十几秒原片、只有配图没有原片、工作区整理、发布文案与标题字符门禁（X 中文圈 / 订阅号 / 视频号 / 微博 / 抖音五平台分发文案）、切换镜头画面跳一下（尤其同一张图连拍）、文章配图是信息密集整版图想截取局部突出话术重点。article-to-video / MD → 视频。
---

# 文章 → 解说视频

**一个文章地址 → 一条 2:15–3:30 的解说片**（9:16 竖屏或 16:9 横屏）：VoxCPM2 本地 GPU 长段参考音克隆配音（默认内置参考音 q1）、
ASR 词级对齐字幕、文章配图 + 原片 B-roll、手机优先的动态版式。不需要先反问一堆问题——
先按流程跑一遍，缺什么在对应阶段问。

本文件是**路由器**：只放"怎么走、读哪份、什么时候算过"。深内容都在 `references/`，按阶段读，
不要一次全读。

## 什么时候用

- 把公众号 / Markdown 文章做成视频（用户给的是文件路径、`/mnt/` 路径、带引号的中文路径，或公众号链接）。
- 只有文章配图、没有原片；或只有一套参考视频（发布会录像 / 新闻原片），要剪静音 B-roll。
- 已经有一条成片要返工：开头不吸引人、结构跳跃、图话不匹配、全是文字、声音不对、字幕不同步。
- 需要一套可复用的流程：配音、字幕、解说稿、发布文案、质量门禁。

**公众号链接**先用 `wechat-obsidian-archive` 存成 Obsidian 里的 Markdown，再回来；
不要拿网页 HTML 当文章读。

## 流程：按阶段走，别跳

| 阶段 | 做什么 | 读这份 | 出门门禁 |
|---|---|---|---|
| 开工 | 建 `work/<创建日>_<slug>/`、落图、字数→时长预估 | [workflow.md](references/workflow.md) | `article_prep.py` |
| 0 素材 | 图片映射、量空白边、参考视频镜头区间、事件帧；**整版信息图先裁局部** | [workflow.md](references/workflow.md) / [visual.md](references/visual.md) v62 | `image_margins.py` / `video_sheet.py` / `make_crops.py` |
| **0.8 钩子（默认必做）** | 从原文抄 ≥3 条钩子并**逐句核对开场口径**，定 6 拍开场；**写 `facts.json`**（事实→原文引文，v68）；**排全片 `hook_ladder` 钩子梯子**（每章首尾 + 章内每 2–4 拍一条，v73）；八卦/名单片再埋 1 条可回收悬念 | [structure.md](references/structure.md) / [workflow.md](references/workflow.md) 阶段 0.5 | `check_hooks.py` + `check_hook_gap.py` + `check_facts.py` |
| **0.9 结构** | 结构卡：一章一问、`groups` 装得下每章、`cast`/时间线/报号 | [structure.md](references/structure.md) | `check_structure.py --card` + `check_structure.py` |
| 1 脚本 | 35–50 个 beat、≥8 种版式 | [workflow.md](references/workflow.md) | `check_flow` / `check_plain` / `check_pauses --no-audio` |
| **1.5 冻稿** | `mock_timeline.py` → `check_all --phase pre` 全过 → `freeze_script.py` 上文本锁 | [audio.md](references/audio.md) | 锁文件 + 之后改 text 会被 `tts_chunks` 拒绝 |
| 2 配音 | 2–7 个长段（5 场以上清单片一场景一段）；默认 `tts_chunks.py` 走 **VoxCPM2 + 内置参考音 q1**（`TTS_BACKEND="voxcpm"`、`VOICE="q1"`）；先 `tts_preflight.sh --strict` + `--probe` 测 RTF（默认上限 5）；≤5 段一次跑完；clean 后跑音色三关，偏离段用 `regen_chunk2.py --post --stop-on-pass` 补种、`pitch_tune.py` 收最后几 Hz（必须在最后一次 `clean_audio` 之后）；用户明确要 Qwen 或 `TTS_BACKEND="qwen"` 时才走 Qwen 链路 | [audio.md](references/audio.md) | `check_voice` + `check_voice_joint` + `check_voice_drift` |
| 3 音频 | 连续 `narration.wav`、垫乐/音效/混音 | [audio.md](references/audio.md) | `check_audio.py` |
| 4 对齐 | ASR 词级 → `timeline.json`、切点三关 | [audio.md](references/audio.md) | `check_cuts` → `check_sync` |
| **4b 渲前锁定** | 切点定稿后，音色/音频/画面一起再跑一遍 | [audio.md](references/audio.md) | `check_all.py --phase pre_render` |
| 5 渲染 | 版式、配图、机位运动、封面；裁块边缘半行字目检 | [visual.md](references/visual.md) | `check_visual_mix` + `check_text_gap` + 抽帧 |
| 6 交付 | 发布文案（基础五项 + X 中文圈 / 订阅号 / 视频号 / 微博 / 抖音五套分发）、封面、README、对照图 | [gates.md](references/gates.md) | `check_all.py --all`（含 `check_title` + `check_publish`） |

顺序是有代价教训的：**结构卡定稿前不配音，音频定稿前不渲整片**（v34 白渲 3.4 分钟）。
唯一可以晚做的是画面——只改 `img/layout` 时走 `patch_timeline.py`，不重配。

## 铁律（违反一定返工，全文见 [rules.md](references/rules.md)）

1. **先结构、后配音**：`out/结构卡.md` + `script_data.STRUCTURE` 定稿前，不写 beat、不配音（规则 44）。
2. **一章只回答一个问句；口播报了条数，章数就必须等量**；分组名要装得下该组每一章（规则 19/44/58）。
3. **钩子先于结构，且每次默认先做**：开场要"先进 → 更牛 → 冲突 → 让梗响 → 才转折"，梗不许被同拍否定；八卦/名单片在前 15 秒埋 1 条**后文必须回收**的真实悬念，每章第一句用"你以为/段子里的他/他亲口说"而非简历句（规则 99–101、109）。
4. **0–3 秒是画面 + 一句结论**，不是标题卡；第 1 拍不许人称代词开头，先锚观众认识的东西（规则 27/96）。
5. **长段 TTS 不切句，按场景拆段**：2–7 段、每段约 25–40 秒；一场景一段不算切句，ASR 只用来定时间（规则 1、112）。
6. **三个音色门禁都 PASS 才渲整片**：`check_voice` / `check_voice_joint` / `check_voice_drift`（v27/v34）。
7. **切点 = 下一句开口**；`check_cuts --fix` 之后先 `check_sync`，再跑 `check_all --phase pre_render` 锁定音色/音频/画面，然后再渲（规则 2/62，v28；v40）。
8. **图多字少，关键证据用图**：清晰图镜头 ≥60%、`text` ≤8%；观众只看"这一秒画面里有没有事在发生"（规则 46）。**能用实拍图一眼验真的差异，绝不用 `compare` / `kpi` 文字面板复述**——裁对应局部并排放大 + 红圈标注，解释交给口播/字幕（规则 147）。
9. **只改画面不重配**：`OVERRIDE` 冻 `text`，或 `patch_timeline.py` 同步 `img/layout/clip`（规则 42，v33）。
10. **讲清楚比讲全更值时间**：砍支线、砍案例数、砍行话、**外来典故先交底**（一磅肉要说出《威尼斯商人》的剧情）；"听懂了"才算过（规则 13/90/93–95/120）。
11. **开场是钩子，不是背景片**：0–3 秒先把反差砸下来，3.15 亿方这类规模后移；开场 >20s 警告、>26s 判 FAIL；压短后章长差 >1.8 就先砍最长章（规则 114）。
12. **交接问题只问一次**：上一章末拍问，下一章首拍直接答，别把同一个问句再念一遍（规则 115）；**文章 GIF 必须转 `clip`**，只当图片只会动首帧（规则 116）。
13. **先冻结文案，再选种**：首轮配音后先用实际时长对齐验章长/切点，再一次一批 `regen_chunk2.py --post --stop-on-pass`；章长预算目标 ≤1.6（留 15% 余量），短过渡拍不用逗号（规则 128）。
14. **TTS 前先把门禁跑满并上锁**：`mock_timeline.py` → `check_all --phase pre` → `freeze_script.py`；≤5 段一次跑完（`--stop-on-fail` 只给 ≥6 段）；章级音色只量说话段，末拍不得带 `TAIL`（规则 132–135，v52）。
15. **整帧位置固定，不按拍重置推近（v53）**：每拍 2–5% 整帧推近再弹回，会让每次切镜“跳一下”，同一张图连拍最明显；卡片窗口固定，卡片内配图的慢速机位按全局时间连续，光扫按 8 秒全片周期（规则 136）。
16. **音高无法在生成前写死，但可以提前筛、残差小修**：整段重配前先 `tts_probe.py` 用每段开头约 10 秒短样筛 seed；`--stop-on-pass` 在其他段还是旧版时会被"全片极差"条件卡死，改用 `--stop-on-ok --ok-tol 8`，一批后用 `voice_plan.py` 全局选；整段后只差几 Hz 的残差用 `pitch_tune.py` 做保留共振峰的 ±4% 微调，不要为它重配整段，也不要用普通变调硬拉（规则 137–138、160，v56/v67）。
17. **配图是信息密集整版图，就按话术裁局部再用**：一张图裁 4–6 块供多拍复用，`make_crops.py` + `crops.json`；裁完必须过"边缘半行字"目检（`preview` 抽帧 + 成片抽帧 + `--sheet`），带标签的图按最坏横移 4%–8% 留右安全边（约 300px），`diptych` 两块同时收窄；只改画面不重配（规则 148–150、157，v62/v65）。

18. **开场第一拍的每个设定都要在原文里找得到**：`ANCHOR` 词表只说明"观众认识这个词"，不是可以自造任务目标/场景/时间的许可证；写完第 1 拍逐句回查原文，首拍口播 20–25 字为宜、不超 28 字（规则 154，v65）。

19. **改词就按新 ASR 重建时间轴，五平台文案各自按机制写**：换词重配后必须 `clean → 三关 → align_asr2 → build_audio_cont → check_cuts --fix → check_sync`，先拼轨会沿用旧切点；发布文案在 X 中文圈 / 订阅号 / 视频号之外再给微博（**另给 ≤30 字标题栏表格，标题与正文分开填**；前 140 字见反差、≤400 字、2–4 个 `#话题#`、主贴不带外链）与抖音（描述首行标题 ≤30 字、作品描述 ≤200 字/前 60 字见反差、3–5 个 `#话题`、置顶评论 + 自评 2 条、无导流词），五套与成片同一口径（规则 155–156、158–159、165，v65/v66/v69）。

20. **事实写进 `facts.json`，改口径一次改全链（v68）**：每条要出口的事实都落到 `facts.json`（`source` 原文引文 / `forbidden` "一具象就出错"的词 / `must` 必须保留的口径），`check_facts.py` 在 `pre` 阶段拦住"原文没有的设定/数字"；**原文没写的形态（角色在干什么、场景、工具、人数分布）一律不补**——把"没碰过AI的对照组"写成"只翻课本笔记"就是这样错的。用户指出一句不对时：先改 `facts.json`，再 grep 同一条表述的**所有出口**（`text/sub/big/extras.note/items/结构卡/钩子清单/发布文案五平台/README`），一次改完再重录受影响的那一个 chunk（规则 162–163）。

21. **面向普通人 ≠ 猎奇化，原文的类比清单不许当事实口播（v70）**：原文拿高档/猎奇配置打比方时，只转述它的工程含义，不把名词串搬进口播与大字（ shower / spa / casino 类比 → 「大空间 + 航司定制 + 整套客舱系统预装」）；这类词写进 `facts.json` 的 `forbidden` 拦住（规则 166）。

22. **核心机制点名、修复方案分层（v70）**：标题/梗说「软件版本打架」时，开场前 25 秒必须点名具体软件与版本，正文讲清不兼容与失真机制；事故/返工类成片必须把「现场止血」与「根治重做」两层都讲全，不能只留手工补丁（规则 167–168）。

23. **外部补充事实显式登记，不伪造原文引文（v70）**：原文没写、但经公开报道核实且用户要求呈现的关键事实，在 `facts.json` 标 `source_type: "supplement"` + `citation`，并在 `README.md` 口径边界逐字登记出处；`check_facts.py` 对普通 claim 仍按原文逐字校验，对 supplement 校验 README 登记（规则 169）。

24. **多音字缩略词一律写成无歧义完整词（v71）**：口播里不许出现「重布」这类未成词的两字缩写（TTS 念 zhòng bù），写成原文已有的「重新布线」（chóng xīn bù xiàn）；`check_pron.py` 已在 `pre` 阶段拦截 `重+布/铺/涂/贴/焊`，`sub` 同步改齐，改完只重配受影响 chunk 并复跑音色三关（规则 170）。

25. **钩子不是开场专利：全片是一条钩子梯子（v73）**：`check_hooks` 只管前 15 秒，留不留得住 20–50 秒没有门禁在管。`STRUCTURE["hook_ladder"]` 逐拍登记全片钩子（章首接住上一章章末钩、章内每 2–4 拍升级一次、章末抛出新问题），`check_hook_gap.py` 在 `pre` 阶段拦：梯子 <8 条、某章 <2 条、章首 2 拍 / 章末 2 拍没钩子、正文相邻钩子间隔 >18s（>12s 提醒）都不过。章内写成**递进链**（「更魔幻的是 → 更打脸的是 → 士官一敲键盘全试出来了」），别把事实排成并列清单；改完要重配就只重配受影响 chunk，整稿改版先备份 v1 到 `out/v1_backup/`（规则 171–173）。

## 开工

```bash
SKILL=<本 skill 根目录>
PROJ=work/$(date +%F)_<视频短名>          # 一个项目一个目录，见 workflow.md
mkdir -p "$PROJ"/{audio,out}
cp "$SKILL"/scripts/*.py "$PROJ"/ && cp -r "$SKILL"/scripts/voices "$PROJ"/
cp "$SKILL"/scripts/*.sh "$PROJ"/ 2>/dev/null || true
cp "$SKILL"/scripts/script_data_template.py "$PROJ"/script_data.py
cp "$SKILL"/scripts/templates/run_env.sh "$PROJ"/   # 改掉 <> 占位符，source 它
cd "$PROJ"
python article_prep.py "E:\obsidian\推文\SRE\某篇文章.md"   # 路径归一 + 图片落地 + 字数/时长预估
```

然后：`out/article_digest.md` 看时长预算 → 结构卡（structure.md）→ `script_data.py` →
`python mock_timeline.py` → `python check_all.py --phase pre` → `python freeze_script.py`。
（顺序不能反：没有 mock timeline，`check_pauses --no-audio` 读不到时间轴，“分句同头”会漏到
TTS 中途才炸；v52 的 Waymo 片就是这样白烧了一段。）

升级已有项目时**不要覆盖 `project_config.py`**（项目里的带 `GROUPS`/`TEMPO_MAP`，见 workflow.md）。

`run_env.sh` 里的 `VIDEO_*` 必须登记进 `WSLENV`（否则 Windows python 静默回落到示例文案，规则 33）；
文件保持 LF。

TTS 前先跑 `bash scripts/tts_preflight.sh --strict`（杀干净后台 CPU/GPU 任务），再 `tts_chunks.py --probe`；
5 场以上的清单片在 `project_config.GROUPS` 里写成一场景一段（规则 111–112）。
默认 **VoxCPM2 + q1**：脚手架模板 `project_config.py` 已写好 `TTS_BACKEND="voxcpm"`、`VOICE="q1"`，
`voice.json` 自带 `prompt_text`、`atempo=0.92`、`preferred_seed=22`（`tts_chunks` 与 `clean_audio` 在没写
`TEMPO` 时都用它）。先整段一次跑完（≤5 段），`clean_audio.py` 后跑音色三关；偏离段用
`regen_chunk2.py --chunks ... --seeds ... --post --target ... --stop-on-pass` 只补这几段；`TEMPO`/`TEMPO_MAP`
与章长比定稿后，最后用 `pitch_tune.py`（保留共振峰，单次 ≤4% 且质心 Δ≤60Hz）收几 Hz 残差——
**重跑 `clean_audio` 会覆盖 `pitch_tune` 结果**（规则 139、151、152）。
若用户明确要求 Qwen3-TTS（在 `project_config.py` 写 `TTS_BACKEND="qwen"`），才走 Qwen 备用链路：
用已验证的纪录片 `INSTRUCT`，整段后三关、`qwen_regen.py` 补种，`tts_probe.py` 对 Qwen 只作参考（规则 141–145）。

## 开工前 5 分钟：先勾掉这 9 条（v63/v68）

0. **事实先落账**：项目根目录写 `facts.json`（每条要出口的事实 → 原文逐字引文；`forbidden` 放"一具象就出错"的词和猎奇类比名词；`must` 锁住核心软件/机制/根治方案的口径），`check_facts.py` 已在 `pre` 里；原文没写的形态一律不补，确需外部补充走 `source_type: supplement` + README 登记（v68 规则 162、v70 规则 166–169）。

1. **文本预算按 5.8 字/秒**：单章 ≤220 字（≈38s）、开场 ≤140 字（≈24s）。
   `mock_timeline.py` 后立刻跑 `check_visual_mix.py` + `check_text_gap.py`，不等渲染。
2. **`check_plain.py` 从第一场就看**：阿拉伯数字 ≤6 个、英文词出现次数 ≤4；
   大数写中文，`Claude / Sancar / Virlo` 每出现一次都算一个英文词。
3. **默认配音不额外写 INSTRUCT**：Vox q1 克隆参考音本身（`voices/q1/`），`INSTRUCT` 只对 Qwen 生效；
   默认速度直接用 `voice.json` 的 `atempo=0.92`（或全片统一 `TEMPO`，一般 0.88–0.92）。
   别在 16G 卡上同时开两个 VoxCPM2 进程（单进程 reserved 已约 7.3GB，并行会互相拖慢到数倍 RTF）。
4. **种子先抄再补，但别把上一片当保证**：q1 `voice.json` 默认 `preferred_seed=22` 只是起点（seed 对 f0
   的影响随文本变）；clean 后三关定位偏离段，只给偏离段补种
   （`regen_chunk2.py --post --target ... --stop-on-pass`），固定进 `project_config.SEED_MAP`。
   最后的小残差（几 Hz）用 `pitch_tune.py`，且放在最后一次 `clean_audio` 之后。
5. **版式提前守**：不用 `list` / `layers`；关键证据别用 `compare` / `kpi` 文字复述，有对照原图先用
   `evidence_compare.py` 裁局部放大；`full` 只配 1.42:1 的 `*_tall`；相邻别同版式；
   16:9 原图一律 `card`。**整版信息图先 `make_crops.py --init` 建 `crops.json`，逐块定坐标再写 beat**（规则 148）；
   **带中文标签的裁块按机位最坏横移 4%–8% 留边**（右 300px 左右），别在已裁图上只补 140px 试（规则 157）。
6. **公式只用常见符号**：`= × % →` 可以；`⁻¹`、`²`、`㎡` 等上标先测，渲后抽帧看有没有豆腐块。
7. **sub 显式换行**：每行 ≤14 字，别让“里 / 的 / 了”单独一行；只改
   `sub / big / extras / img / layout` 用 `patch_timeline.py`，不重配。
8. **章长比超 1.8 先调 TEMPO_MAP 再收口**：短收尾章会让最长/最短章长比超标，用 `TEMPO_MAP` 微调个别段
   atempo（别动文案重配）；调完要重跑 `clean_audio` + 三关 + 对齐切点，最后再做 `pitch_tune`。
   `check_sync` 报首拍慢而 `check_cuts` PASS 时，用 `restore_asr_cuts.py` 恢复 ASR 边界（规则 146）。

出问题先跑 `check_all.py --phase pre` 再决定改哪一层；锁稿后不碰 `text`。

## 门禁：一条命令

```bash
python check_all.py --phase pre     # 钩子/结构/白话/句读（写 beat 之前）
python check_all.py --phase tts     # 音色三关（都 PASS 才允许渲）
python check_all.py --phase audio   # 切点/同步/整轨（对齐之后）
python check_all.py --phase visual  # 配比/大字间距（渲染之后）
python check_all.py --all           # 交付前全跑，含 qa_video
```

输出一张表（`<阶段> <脚本> PASS/FAIL/SKIP`），有 FAIL 退出码 1；`--json out/gates.json` 可二次消费。
老项目少了新脚本会显示 SKIP，不算失败。**门禁不是可选项**：FAIL 就改，不要"先渲一版看看"。
每道门禁的判据/阈值/专治什么，见 [gates.md](references/gates.md)。

## 项目布局

```
work/<创建日>_<slug>/
  script_data.py      # 分镜 + STRUCTURE（结构卡）+ OVERRIDE
  audio/chunk_N.wav   # 长段配音（*_raw.wav 是 atempo 前）
  audio/probe/        # tts_probe.py 的 10 秒短样与 manifest（不是成片素材）
  assets/             # 图片与裁切衍生图
  crops.json          # v62 信息密集图的局部裁切清单（make_crops.py 读它）
  clips/<beat_id>/    # 动态片段帧序列
  out/                # timeline.json / narration.wav / 成片 / 字幕 / 结构卡.md / 发布文案.md
  out/script_freeze.json  # freeze_script.py 写的口播文本锁（改 text 会被 tts_chunks 拦）
  run_env.sh          # 环境变量（VIDEO_* 进 WSLENV）
  facts.json          # 事实口径账本（v68，check_facts.py 读它）
  README.md           # 参数、配图理由、重跑命令、口径边界
```

## 按症状找

| 用户说 | 先跑 | 读 |
|---|---|---|
| 开头不吸引人 / 容易划走 / 太正式不好玩 | `check_hooks.py` | structure.md 阶段 0.8（含 v41 八卦体/悬念）… visual.md 开场铁律 |
| 开头铺了 25 秒背景还没进正题 / 前 3 秒没反差 | `check_flow.py`（开场 >20s WARN / >26s FAIL） | structure.md 0.8 的 v42 补丁 |
| 推进太平 / 隔十几秒没有新钩子 / 像在念清单，容易弃读（v73） | `check_hook_gap.py`（梯子条数、章首章末、正文最大间隔 ≤18s） | structure.md 0.8 第八节；rules.md 规则 171–173 |
| 开头只有钩子、观众不知道“它”是谁/在哪试 | `check_flow.py` 看开场时长；人工补名称/地址/能力边界 | structure.md 0.8 第七节（v47：背景和钩子一起在场） |
| 说三件事却讲了好几个 / 就两层后面讲好多 | `check_structure.py --card` | structure.md 阶段 0.9 |
| 中间跳跃 / 突然换话题 | `check_structure.py`（handoff） | structure.md 0.9 三点七 |
| 每章末的问题下一章开头又念一遍 / 像复读机 | `check_structure.py`（check_question_once） | structure.md 0.9「问题只问一次」 |
| 不熟悉这个人 / 像素材拼接 | `check_flow.py` | structure.md（v36 一节） |
| 太深奥 / 看不懂 | `check_plain.py` | structure.md（v35 讲透版） |
| 某个典故/梗观众听不懂（一磅肉、潘多拉…） | `check_plain.py` | structure.md（v44 外来典故先交底） |
| 图和话对不上 / 太早太晚 | `check_cuts.py` + `check_sync.py` → `beat_sheet.py` | troubleshooting.md |
| 切换镜头时画面“跳一下” / 图没换也在跳（v53） | 抽切点前后 1 帧：卡片顶边是否变、同图切点卡片区 MAD；看 `render.py` 是否还在按拍 `slow_zoom` | visual.md 运动规则；troubleshooting.md；规则 136 |
| 全是文字 / 像 PPT | `check_visual_mix.py` | visual.md 图要多、字要少 |
| 信息多但只讲一部分 / 名单说不全 / 想让人暂停截图 | `check_flow.py`（table extras 非空）+ `check_visual_mix.py` | visual.md「表格版式：信息多、只讲一部分时用」 |
| 文章里的 GIF 不动 / 声纳只显示首帧 | `check_visual_mix.py`（GIF 未走 clip 直接 FAIL） | visual.md「文章里的 GIF 是动画，不是图片」 |
| 六格漫画 / 九宫格整张进画面，每格看不清（v51） | `crop_panels.py` 逐格裁开（2× 升采样）→ 单格进 poster/card；`check_visual_mix.py` 新门禁（每格 <300px FAIL） | visual.md「多格漫画」；规则 129 |
| 配图是塞满文字/图标的整版信息图，整张看不清、突出不了重点（v62） | `make_crops.py --init` → `crops.json` 逐块定坐标 → `make_crops.py --sheet` 一次目检；只改 `img` 不重配 | visual.md「v62」；规则 148–150 |
| 裁切边缘露出邻区半行字 / 并排对照接缝有半字（v62） | `render.py preview <t>` + 成片 `ffmpeg -ss <t>` 抽帧；`diptych` 左右两块同时往中间收窄；只重出裁块再 `render.py parallel 6` | visual.md「v62 两个必踩的坑」；规则 150 |
| 带中文标签的对照图右侧标签被机位裁掉（v65） | `render.py preview <t>` + 裁边缘核对图；从原图放宽裁块，或在裁块左右补边（左 140px、右 300px 起，按横移幅度调整） | structure.md 0.8；rules.md 规则 157 |
| 用户指出开场有事实错误 / 自造了原文没有的设定（v65） | 把开头第 1 拍与原文对应句逐句比对，删掉所有原文没有的目标/场景/数字，首拍压到 20–25 字后重新冻稿、重配该 chunk | structure.md 0.8「原文口径核对」；rules.md 规则 154 |
| 用户说某句说法不对 / 原文没这个分组或角色（v68） | 先写/改 `facts.json`（新错词进 `forbidden`）→ `check_facts.py` → grep 这条表述的全部出口一次改完（口播/字幕/大字/KPI note/结构卡/钩子清单/五平台文案/README）→ 只重录受影响 chunk | workflow.md 阶段 0.5；rules.md 规则 162–163 |
| 用户说「太低级 / 拿猎奇配置当卖点」（v70） | 回原文分辨类比与事实，把猎奇名词进 `facts.json` 的 `forbidden`，改述工程含义并重查结构卡/钩子清单/五平台文案 | rules.md 规则 166 |
| 用户说「核心是什么都没说清 / 那个软件呢」（v70） | 开场前 25 秒点名具体软件与版本，`facts.json` 的 `must` 锁住产品名，正文用对照面板讲机制；改全出口后重录受影响 chunk | rules.md 规则 167 |
| 用户说「最后怎么解决没讲 / 只讲了小修」（v70） | 把「止血」与「根治」分层写进结构卡、03 章与结尾判断；原文未写的根治方案须核实公开报道并以 `source_type: supplement` + README 登记 | rules.md 规则 168–169 |
| 用户说某个字读错音 / 多音字念错（如 重布→zhòng bù，v71；重写→zhòng xiě，v72） | 改写成原文已有的无歧义完整词（重布→重新布线、重写→重新写），`check_pron.py` 过一遍，同步 `sub`/结构卡/钩子清单/文案/README，只重配受影响 chunk 后复跑音色三关；要报给模型方就交 `scripts/repro_polyphone.py` 生成的最小复现包 | rules.md 规则 170 |
| 换词重配后首拍时长突然变长 / 切点连锁错位（v65） | 查 `audio/asr_times.json` 是否比 `timeline.json` 新；先 `align_asr2.py` 再 `build_audio_cont.py` → `check_cuts --fix` → `check_sync` | audio.md；rules.md 规则 155 |
| Vox（q1）段间音高差 20Hz+，补种越补越乱（v62） | 先统一 `TEMPO` → `clean_audio` 后三关定位偏离段 → `regen_chunk2 --chunks ... --post --target ... --stop-on-pass` 只补这几段 → 最后 `pitch_tune` | audio.md「v62」；规则 151 |
| 声音像叠在一起 / 中途换了个人 | `check_pauses.py` / `check_voice_joint.py` | audio.md |
| 某个字听起来断了 / 尾音像被吃掉 | `check_audio_tails.py` | audio.md（v49：段尾裁切） |
| 结尾或某一段突然变快 / 节奏和前面不一样 | `check_voice.py`（段间 cps 一致性） | audio.md、rules.md 规则 119（v43） |
| 生成很慢 / 候选越跑越久 / RTF 7–11x | `tts_preflight.sh --strict` → `tts_chunks.py --probe` | audio.md（v41 规则 111、v39 规则 102–105） |
| 又跑了一个多小时 / 一个种子一个种子试 | ≤5 段一次跑完（`--stop-on-fail` 只给 ≥6 段）→ `regen_chunk2.py --post` 一次跑齐 → `voice_plan.py --apply` | audio.md「v46 的种子搜索成本账」「v52 的停跑账」；规则 122、133 |
| 生成总时长 >1 小时 / 8 个候选 / 改完一段又要重对齐全片（v48） | 候选先 seed20 + `--stop-on-ok --ok-tol 6` → 漂移 40–50 先 `tempo_sweep` → `check_voice_drift --chunks --max-drift 35 --max-chapter 15` → `align_asr2`（按 chunk 缓存） | audio.md「v48 的提速账」；规则 124–126 |
| 又跑了两个多小时 / chunk0 文案改两次 / 种子分三批 / RTF 8x 没停（v50） | 冻结文案 → 首轮后先对齐验 `check_flow`/`check_sync` → 一章一批 `regen_chunk2.py --post --stop-on-pass` → `--max-rtf` 默认 5；章长预算留 15%（目标 ≤1.6） | audio.md「v50 的返工账」；规则 128 |
| 候选跑了快一小时 / 目标设成 247 去迁就偏高段 / tempo_sweep 结论没用 / 改图后切点被重置（v51） | 先 `tempo_sweep` 定 TEMPO_MAP → 目标贴参考音/全片中位 → 一批 `--stop-on-pass` → 每批立刻 `check_voice`；只改图用 `patch_timeline.py`，别重建时间轴 | audio.md「候选目标不要凑相邻链」；规则 130–131 |
| 5 段停停跑跑 / TTS 中途改词 / 章级音色读数跳 7–20Hz / 结尾卡空白被量成 338Hz（v52） | 先 `mock_timeline` + `check_all --phase pre` + `freeze_script.py`；≤5 段一次跑完；章级先裁首尾静音、末拍收在 ASR 结束；RTF 7–8x 当本机基线 | audio.md「v52 的停跑账」；规则 132–135 |
| Qwen 五段一起偏高/偏亮、LTAS 0.78–0.86（v60） | 先查 INSTRUCT 是否自创；换回模板默认“纪录片解说、语气克制”，整片重跑；不要先补种子 | audio.md「v60」；规则 143 |
| 同一段补了 3–4 批 seed 还是不过（v60） | 停止抽签；先筛 raw LTAS≥0.90、raw 时长能进章长，再改文本/指令/tempo | audio.md「v60」；规则 144–145 |
| `check_sync` 报章节首拍慢，`check_cuts` 却 PASS，`fix_sync --fix` 修不动（v60） | 比 `audio/asr_times.json` 与 timeline；`restore_asr_cuts.py --chunks N --apply` 恢复 ASR 原生边界，再复跑 cuts/sync | audio.md「v60」；规则 146 |
| PowerShell 日志满屏乱码 / 以为渲染坏了 | 读日志用 `Get-Content -Encoding UTF8`；看输出文件 mtime/进程，别凭乱码杀渲染 | environment.md「PowerShell 与 UTF-8 日志」；troubleshooting.md |
| 音色差几 Hz / 不想再跑 5 分钟种子 | 先 `tempo_sweep.py --chunks N`；仍只剩几 Hz 用 `pitch_tune.py --chunks N --target ...`（保留共振峰，≤4%） | audio.md（v40 规则 106、v56 规则 138） |
| Vox 音高不稳 / 不想整段一段段抽 seed | 先 `tts_probe.py --chunks all --seeds ...` 用短样筛 2 个 seed，再 `regen_chunk2.py --post --stop-on-pass` | audio.md「v56 的短样预筛」；规则 137 |
| Vox 五段补种又跑了半小时 / 每批 4–6 个种子全跑满、早停不生效（v67） | 偏离段先 `tts_probe.py --chunks all --seeds 20,21,22,23 --pick 2` 短样预筛；他段未定稿时 `--stop-on-pass` 被旧段 f0 拖死，改用 `--stop-on-ok --post --target <参考音/中位> --ok-tol 8`；一段一轮（≤4 个）不过就转 tempo_sweep/pitch_tune；批后 `voice_plan.py` 全局挑 | audio.md「v67」；规则 160 |
| 只改画面字段 TTS 却退出 4 / 音高调好后改 tempo 又被打回（v57） | 冻结锁只认口播文本；`clean_audio` 会覆盖 `pitch_tune`，所以先定 `TEMPO_MAP` 与章长，最后才 pitch_tune | audio.md「v57」；规则 139 |
| 百分比条形图 15% 看起来像 90%（v57） | 行标签含 `%` 时 `bars.max` 固定 100，不取样本最大值 | visual.md「百分比条形图」；规则 140 |
| 关键证据（左右反没反、位置差在哪）用了文字说服力差（v61） | `compare` / `kpi` 面板把实拍能验真的事写成文字列表 | `evidence_compare.py` 裁两版局部并排放大 + 红圈；`patch_timeline.py` 只换画面；visual.md「v61」；规则 147 |
| 渲完才发现音色漂移 / 切点修完音色变了 | `check_all.py --phase pre_render` | gates.md（v40 规则 107） |
| 显示不全 / 卡顿 / 冻结 / 断音 | `qa_video.py` | visual.md、troubleshooting.md |
| 工作区找不到最新那条 | `organize_workspace.py` | workflow.md 工作目录规范 |

更多症状（60+ 行）→ [troubleshooting.md](references/troubleshooting.md)。

## 参考文档

| 文件 | 什么时候读 | 内容 |
|---|---|---|
| [workflow.md](references/workflow.md) | 开工、阶段 0/1 | 目录规范、脚手架、素材、分镜、耗时预算 |
| [structure.md](references/structure.md) | 写 beat 之前 | 钩子、结构卡、讲透、讲顺 |
| [audio.md](references/audio.md) | 阶段 2–4 | 配音、音色、对齐、切点、句读 |
| [visual.md](references/visual.md) | 阶段 5、开场 | 开场、版式、配图、B-roll、动作镜头、渲染 |
| [gates.md](references/gates.md) | 每个门禁、交付前 | 门禁矩阵、交付清单、完成标准 |
| [rules.md](references/rules.md) | 随时 | 硬性规则 1–173（编号是接口，只增不改） |
| [scripts.md](references/scripts.md) | 找工具 | 40+ 个脚本逐个说明 |
| [pitfalls.md](references/pitfalls.md) | 想知道"为什么" | 90+ 条踩坑的实测数据与推导 |
| [troubleshooting.md](references/troubleshooting.md) | 出问题 | 症状 → 原因 → 修法 |
| [history.md](references/history.md) | 追溯判据来源 | v1–v73 每一轮被否的原因 |
| [qa-checklist.md](references/qa-checklist.md) | 人工抽查 | 门禁管不到的那几项 |
| [environment.md](references/environment.md) | 换机器 | Windows/WSL、ffmpeg、VoxCPM2 |

## 维护

- 改完 `SKILL.md` / `scripts` / `references` 就提交：`article-to-video vN：…`，只 `git add` 本次改的文件。
- 规则编号只增不改（脚本和文档按号引用）；新判据先写成门禁脚本，再写进文档。
- 版本史与"这一轮为什么改"记在 [history.md](references/history.md)。
