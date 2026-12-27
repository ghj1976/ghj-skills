# -*- coding: utf-8 -*-
"""给 Qwen 候选打分：f0 / 段内漂移 / 与参考的 LTAS 相关 / MFCC 余弦。

用法：
  python score_cand.py "audio/cand/qwen_chunk3_seed*.wav"
  python score_cand.py "audio/cand/*.wav" "audio/chunk_4_raw.wav"
挑：LTAS ≥0.90、MFCC ≥0.985、f0 贴近同片其他段、漂移 ≤40Hz（最好 ≤25）。
"""
import glob
import json
import os
import sys
from pathlib import Path

import numpy as np

import check_voice as CV
from skill_common import cos, ltas, mfcc_emb
from check_voice import load_wav
import tts_chunks as B

BASE = Path(".").resolve()
AUD = BASE / "audio"
VOICE = (os.environ.get("VOICE")
         or (getattr(CV._pc, "VOICE", None) if CV._pc else None)
         or ("qwen_vivian" if CV._QWEN else "q1"))
ref = AUD / "prompt_ref.wav"
if not ref.exists():
    ref = BASE / "voices" / VOICE / "prompt_ref.wav"
ry, rsr = load_wav(ref)
rl = ltas(ry, rsr)
rm = mfcc_emb(ref)
for pat in sys.argv[1:]:
    for p in sorted(glob.glob(pat)):
        y, sr = load_wav(Path(p))
        r = CV.corr(ltas(y, sr), rl)
        sim = cos(rm, mfcc_emb(Path(p)))
        f0, f20, curve = B.f0_report(Path(p))
        drift = (max(curve) - min(curve)) if len(curve) > 1 else 0.0
        print(f"{Path(p).name:36s} f0={f0:6.1f} drift={drift:5.1f} "
              f"LTAS={r:.3f} MFCC={sim:.3f}")
