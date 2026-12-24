# -*- coding: utf-8 -*-
"""Qwen 预置音色：按 seed 生成单段候选，写到 audio/cand/qwen_chunkN_seedS.wav。

用途：整段 check_voice 失败（LTAS<0.90 / 段内漂移>40Hz / f0 越界）时，只重配那一段。
比整片重跑便宜，也比用 VoxCPM 的 regen_chunk2.py 直接。

用法：
  python qwen_regen.py 21 3          # chunk 3 用 seed 21
  for s in 21 22 23; do python qwen_regen.py $s 3 & done   # 3 个 seed 并行
  python score_cand.py "audio/cand/qwen_chunk3_seed*.wav"  # 看 f0/漂移/LTAS/MFCC
"""
import sys
import time

import numpy as np
import soundfile as sf
import torch

import tts_chunks as B

seed = int(sys.argv[1])
gi = int(sys.argv[2])
cand = B.AUD / "cand"
cand.mkdir(exist_ok=True)

from qwen_tts import Qwen3TTSModel

model = Qwen3TTSModel.from_pretrained(
    B.qwen_model_path(), device_map="cuda:0", dtype=torch.bfloat16,
    attn_implementation="sdpa")
print("model ready", flush=True)
text = B.chunk_text(gi)
spk = B.qwen_speaker(gi)
ins = B.qwen_instruct(gi)
t = time.time()
torch.manual_seed(seed)
w, sr = model.generate_custom_voice(text=text, language="Chinese", speaker=spk,
                                    instruct=ins)
w = np.asarray(w, dtype=np.float32).squeeze()
w = np.concatenate([w, np.zeros(int(0.5 * sr), dtype=w.dtype)])
out = cand / f"qwen_chunk{gi}_seed{seed}.wav"
sf.write(str(out), w, sr)
if sr != 48000:
    B.ensure_48k(out, sr)
gen = time.time() - t
dur = len(w) / sr
f0, f20, curve = B.f0_report(out)
drift = (max(curve) - min(curve)) if len(curve) > 1 else 0.0
print(f"chunk {gi} seed {seed} dur={dur:.2f}s cps={len(text)/dur:.2f} "
      f"f0={f0:.1f} drift={drift:.1f} rtf={gen/dur:.1f}x -> {out.name}", flush=True)
