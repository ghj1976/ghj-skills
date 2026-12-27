# 内置音色

- `q1/`：**默认音色**。VoxCPM2 克隆参考音（影视解说女声，参考音 f0≈238.6Hz），
  默认 `TTS_BACKEND="voxcpm"`、`VOICE="q1"` 时直接用它（`prompt_ref.wav` + `reference_ref.wav` + `voice.json`）。
- `qwen_<speaker>/`：Qwen3-TTS-12Hz-1.7B-CustomVoice 的 9 个预置音色参考音（备选链路）。
  在 `project_config.py` 设 `TTS_BACKEND="qwen"` 后用 `SPEAKER` / `SPEAKER_MAP` 选用；
  `voice.json` 里的 `speaker` 是 Qwen 的 speaker 名，`prompt_ref.wav` 只用于
  `check_voice.py` 的音高/音色参考，不参与生成。

| 目录 | speaker | 适合内容 |
|---|---|---|
| `qwen_vivian/` | Vivian（Qwen 模式默认） | 科技、快讯、年轻化内容 |
| `qwen_serena/` | Serena | 故事、情感、悬念叙述 |
| `qwen_uncle_fu/` | Uncle_Fu | 历史、解读、权威感内容 |
| `qwen_dylan/` | Dylan | 口语化、轻松内容 |
| `qwen_eric/` | Eric | 轻松、生活化内容 |
| `qwen_ryan/` | Ryan | 强节奏、英文内容 |
| `qwen_aiden/` | Aiden | 英文科技内容 |
| `qwen_ono_anna/` | Ono_Anna | 日文、轻快内容 |
| `qwen_sohee/` | Sohee | 韩文、情感内容 |
