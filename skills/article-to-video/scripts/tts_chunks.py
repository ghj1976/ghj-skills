# -*- coding: utf-8 -*-
"""用 VoxCPM2 生成 2–4 个长段，并统一音色与语速。

为什么用长段：逐句克隆会让说话人漂移（实测各 beat 基频 71–154Hz）；
同一 prompt/reference 的 4 个长段稳定在 98–103Hz（男声）或 225–251Hz（q1 女声）。

音色来源（按优先级）：
  1. 环境变量 PROMPT_WAV / REFERENCE_WAV / PROMPT_TEXT
  2. 项目里的 audio/prompt_ref.wav（自定义音色，可配 audio/reference_ref.wav）
  3. 技能自带的 voices/<VOICE>/（默认 VOICE=q1，见 voices/q1/voice.json）

语速：voice.json 里的 atempo 会在每段生成后统一应用（不变调，原始段存 *_raw.wav）；
      项目的 project_config.py 里写 TEMPO 可以覆盖。
"""
import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import soundfile as sf
import torch

from voxcpm import VoxCPM

from ffmpeg_path import ffmpeg

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
import script_data  # noqa: E402

AUD = BASE / "audio"
AUD.mkdir(exist_ok=True)
MODEL = os.environ.get("VOX_MODEL", "openbmb/VoxCPM2")
STEPS = int(os.environ.get("VOX_STEPS", "10"))
CFG = float(os.environ.get("VOX_CFG", "2.0"))
VOICE = os.environ.get("VOICE", "q1")
VOICE_DIR = BASE / "voices" / VOICE
try:                       # 项目可在 project_config.GROUPS 里自定义分段（本片 4 段）
    from project_config import GROUPS as _GROUPS
except ImportError:
    _GROUPS = None
GROUPS = _GROUPS or [(i, min(i + 1, len(script_data.SCENES) - 1))
                     for i in range(0, len(script_data.SCENES), 2)]   # 每段 2 个场景
try:
    import project_config as _pc
    EXCLUDE = getattr(_pc, "EXCLUDE", set())
    _CFG_TEMPO = getattr(_pc, "TEMPO", None)
except ImportError:
    EXCLUDE = set()
    _CFG_TEMPO = None


def voice_meta():
    p = VOICE_DIR / "voice.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


META = voice_meta()
_local_prompt = AUD / "prompt_ref.wav"
_local_ref = AUD / "reference_ref.wav"
PROMPT = os.environ.get("PROMPT_WAV") or str(
    _local_prompt if _local_prompt.exists() else VOICE_DIR / "prompt_ref.wav")
REFERENCE = os.environ.get("REFERENCE_WAV") or str(
    _local_ref if _local_ref.exists() else VOICE_DIR / "reference_ref.wav")
# prompt_ref 的准确文本，prompt/续写模式必需
PROMPT_TEXT = os.environ.get("PROMPT_TEXT") or META.get("prompt_text", "")
TEMPO = float(os.environ.get("TEMPO")
              if os.environ.get("TEMPO")
              else (_CFG_TEMPO if _CFG_TEMPO is not None else META.get("atempo", 1.0)))


def voice_seed(meta):
    """种子优先级：VOX_SEED 环境变量 > voice.json 的 preferred_seed > 20。

    为什么种子要记在音色里、不能写死：同一参考音换种子，基频能差 25Hz。
    q1 实测（参考音 238.6Hz）：seed 22 = 237.2 / 234.5，seed 20/21/23 = 252–263。
    只认 seed 20 的后果是——先跑一轮 3 段（15 分钟），全部跑完才发现两段超标，
    再串行重跑 4 个种子 × 2 段（48 分钟）。种子对了，这一整轮重跑不存在。
    """
    env = os.environ.get("VOX_SEED")
    if env:
        return int(env), "env"
    if meta.get("preferred_seed") is not None:
        return int(meta["preferred_seed"]), "voice.json"
    return 20, "default"


SEED, SEED_SRC = voice_seed(META)


def f0_report(path):
    """段末立刻量一次基频并打出来——门禁前移，避免"全跑完才发现音区不对"。"""
    try:
        import librosa
        import numpy as np
        y, sr = sf.read(str(path), dtype="float32")
        if y.ndim > 1:
            y = y.mean(1)
        f = librosa.pyin(y[:min(len(y), sr * 20)], fmin=60, fmax=400,
                         sr=sr, frame_length=2048)[0]
        f = f[~np.isnan(f)]
        if not len(f):
            return None
        return float(np.median(f))
    except Exception:
        return None


def chunk_text(gi):
    a, b = GROUPS[gi]
    parts = [x["text"] for x in script_data.flatten()
             if a <= x["scene"] <= b and x["id"] not in EXCLUDE
             and x["text"].strip()]          # 纯听镜头没有台词，不占 chunk 文本
    return " ".join(parts)


def apply_tempo(path):
    """统一语速：原始长段另存 *_raw.wav，再 atempo（不变调）。"""
    raw = path.with_name(path.stem + "_raw.wav")
    if raw.exists():
        # 静默 return 会留下「wav 是原速、raw 是旧稿」的错位（v20 实测踩过：
        # 手抖把旧 take 拷进 raw，重录后的 wav 没减速，音色还是上一版）。
        print(f"  WARN {raw.name} 已存在，跳过 atempo：只有确认它就是这一版才没事；"
              f"重录时先把 {path.name} 和 {raw.name} 都删掉", flush=True)
        return
    path.replace(raw)
    subprocess.run([ffmpeg(), "-y", "-hide_banner", "-loglevel", "error",
                    "-i", str(raw), "-filter:a", f"atempo={TEMPO}",
                    "-ar", "48000", "-ac", "1", str(path)], check=True)
    print(f"  tempo {TEMPO} 已应用（原始存 {raw.name}）", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--part", type=int, default=0)
    # 默认 1 = 一次跑全部段。旧默认是 2，配合 --part 0 只跑偶数段：
    # 实测第一轮只出了 chunk_0 和 chunk_2，chunk_1 永远缺（v20 修）。
    ap.add_argument("--of", type=int, default=1)
    a = ap.parse_args()
    if not Path(PROMPT).exists():
        raise SystemExit(
            f"缺少音色参考 {PROMPT}：用 make_voice_ref.py 生成，或拷一份 4–8 秒、文本已知的音频到 audio/prompt_ref.wav")
    if not PROMPT_TEXT:
        raise SystemExit("缺少 PROMPT_TEXT：voice.json 没有 prompt_text，也没设环境变量")
    print(f"voice={VOICE} tempo={TEMPO} seed={SEED}（{SEED_SRC}）\n"
          f"  prompt={PROMPT}\n  reference={REFERENCE}", flush=True)
    ref_f0 = f0_report(PROMPT)
    if ref_f0:
        print(f"  参考音 f0={ref_f0:.1f}Hz（写进 voice.json 的 preferred_seed 就是按它挑的）",
              flush=True)

    model = VoxCPM.from_pretrained(MODEL, load_denoiser=False, optimize=False, device="cuda")
    cache = model.tts_model.build_prompt_cache(
        prompt_text=PROMPT_TEXT, prompt_wav_path=PROMPT, reference_wav_path=REFERENCE)
    print("模型已加载", flush=True)

    for gi in range(len(GROUPS)):
        if gi % a.of != a.part:
            continue
        out = AUD / f"chunk_{gi}.wav"
        if out.exists():
            print("跳过", gi, flush=True)
            continue
        text = chunk_text(gi)
        t = time.time()
        torch.manual_seed(SEED)
        o, _, _ = model.tts_model.generate_with_prompt_cache(
            target_text=text, prompt_cache=cache,
            cfg_value=CFG, inference_timesteps=STEPS)
        w = o.detach().float().cpu().numpy().squeeze()
        sf.write(str(out), w, 48000)
        dur = len(w) / 48000
        print(f"chunk {gi} chars={len(text)} dur={dur:.2f}s cps={len(text)/dur:.2f} "
              f"gen={time.time()-t:.0f}s", flush=True)
        if abs(TEMPO - 1.0) > 1e-3:
            apply_tempo(out)
        f0 = f0_report(out)
        if f0 and ref_f0:
            dev = (f0 - ref_f0) / ref_f0
            flag = "ok" if abs(dev) <= 0.08 else "FAIL 音区"
            print(f"  chunk {gi} f0={f0:.1f}Hz（参考 {ref_f0:.1f}，偏差 {dev:+.1%}）{flag}"
                  + ("" if abs(dev) <= 0.08 else
                     f" → python regen_chunk2.py --chunks {gi} --seeds "
                     f"{','.join(str(x) for x in (22, 20, 21, 23) if x != SEED)}"), flush=True)


if __name__ == "__main__":
    main()
