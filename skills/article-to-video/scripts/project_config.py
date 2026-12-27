# -*- coding: utf-8 -*-
"""tts_chunks / align_asr / build_audio_cont 共用的项目开关。"""

# Beat ids intentionally left out of the narration. Keep the same set in all
# three scripts by importing this module.
EXCLUDE = set()

# v41：配音长段的分组。默认每 2 个场景一段；但 **5 场以上的清单片建议一场景一段**：
# VoxCPM2 单段 max_len=2000，两场合并常到 300+ 字，长上下文会明显变慢、且有截断风险，
# 一场景一段还能只重配出问题的那一章、让章节切点天然等于 chunk 起点。
# GROUPS = [(0, 0), (1, 1), (2, 2), (3, 3), (4, 4), (5, 5), (6, 6)]

# 默认配音：VoxCPM2 本地 GPU 参考音克隆 + 内置参考音 q1（v63 起默认）。
TTS_BACKEND = "voxcpm"

# 音色：默认用技能内置的 voices/<VOICE>/（q1 女声，f0≈238.6Hz）。
# 项目里放了 audio/prompt_ref.wav 时以项目为准，这里的 VOICE 就不起作用。
VOICE = "q1"

# 语速：voice.json 里的 atempo 会自动应用（q1 是 0.92，tts_chunks 与 clean_audio 一致）；
# 写在这里可覆盖。不要为了补几 Hz 音高把 TEMPO 降到 0.80 以下（会发闷）。
# TEMPO = 0.92

# 可选：逐段 atempo（从 audio/chunk_*_raw.wav 一次到位，只做一次）。
# 同一批生成里各段语速能差 10–13%（实测 6.17 / 5.37 / 5.45 / 6.02 字/秒），
# 统一一个 TEMPO 会“有的快有的慢”；逐段给值能拉到 5.6–5.9。
# 不要为了调速叠第二次 atempo：0.78 再 0.91 会让声音发闷，像换了个人。
# TEMPO_MAP = {"chunk_0": 0.744, "chunk_1": 0.855, "chunk_2": 0.843, "chunk_3": 0.763}


# ---- 备选：Qwen3-TTS 链路（仅 TTS_BACKEND = "qwen" 时生效）----
# 默认预置音色（9 个预置，见 voices/qwen_*/voice.json 或 references/audio.md 的音色表）
# SPEAKER = "Vivian"
# 按章节内容换配音：chunk 编号 -> speaker
# SPEAKER_MAP = {"chunk_2": "Serena"}
# 全片/逐章风格指令（影响语速、情绪、语气，也影响 f0/LTAS）
# v60：Qwen 首轮直接用这条已验证的纪录片解说风格，不要自创“科技解说/语气笃定/揭秘感”。
# 确需换风格时先决定、再生成；换之前的候选按旧指令作废，不能混用。
# INSTRUCT = "纪录片解说风格，语速偏快，吐字清楚，语气克制，带一点悬念感。"
# INSTRUCT_MAP = {"chunk_3": "压低声音，制造悬念"}
# 同一音色不同 take 的 f0 也会差 30–50Hz；按整段实测结果固定每段 seed（Vox 与 Qwen 通用）
# SEED_MAP = {"chunk_1": 24, "chunk_2": 23}
