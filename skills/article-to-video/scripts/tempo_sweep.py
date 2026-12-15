# -*- coding: utf-8 -*-
"""在重配之前，先花一分钟扫一遍 atempo：现有 raw 能不能靠语速救回来。

为什么单做一个工具（v40）：
  一次整段音色不合格，`regen_chunk2.py` 换种子要 4–5 分钟；而同一份 raw 只改
  `TEMPO_MAP`，10 秒就能看到 0.90 / 0.94 / 1.00 / 1.04 下的成品 f0、段内 10s 极差和
  cps。v40 现场就是因为没先做这件事，chunk_2/chunk_3/chunk_4 连跑了多轮种子，
  最后其中两段还是靠 atempo 才进的门。

注意：atempo 不改变真实音高。它改变的是“裁首尾 + 10s 窗覆盖哪几段文字”，
所以量到的整段 f0 会移动几 Hz。**同一把声音不会因为 0.98→1.02 变成另一个人**；
这里用它把门禁读数拉回带内，是口径对齐，不是变调。差距很大时仍需重配。

它只预测 f0 / 段内极差 / cps / 与左右邻段的 f0 差；MFCC、接缝余弦仍以
`clean_audio.py` + `check_voice*.py` 为准。

用法：
  python tempo_sweep.py --chunks 2,3,4
  python tempo_sweep.py --chunks all --tempos 0.90,0.94,0.98,1.02,1.04
  python tempo_sweep.py --chunks 4 --tempos 0.86,0.88,0.90,0.92
"""
import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import soundfile as sf

from ffmpeg_path import ffmpeg
from skill_common import f0_windows

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
AUD = BASE / "audio"
VOICE = os.environ.get("VOICE", "q1")


def load_chars(gi):
    """当前这一段的字符数（与 check_voice 的 cps 口径一致），避开 import tts_chunks。"""
    import script_data
    from project_config import GROUPS
    try:
        from project_config import EXCLUDE
    except ImportError:
        EXCLUDE = set()
    a, b = GROUPS[gi]
    return sum(len(x["text"]) for x in script_data.flatten()
               if a <= x["scene"] <= b and x["id"] not in EXCLUDE and x["text"].strip())


def ref_f0():
    p = BASE / "voices" / VOICE / "voice.json"
    if p.exists():
        try:
            v = json.loads(p.read_text(encoding="utf-8")).get("f0_median_hz")
            if v:
                return float(v)
        except Exception:
            pass
    return None


def atempo_file(src, t, out):
    subprocess.run([ffmpeg(), "-y", "-hide_banner", "-loglevel", "error", "-i", str(src),
                    "-filter:a", f"atempo={t}", "-ar", "48000", "-ac", "1", str(out)], check=True)


def measure(src, t, chars, tmpdir):
    import clean_audio as ca
    work = src
    if abs(t - 1.0) > 1e-6:
        work = tmpdir / f"_sweep_{t:.3f}.wav"
        atempo_file(src, t, work)
    y, sr = sf.read(str(work), dtype="float32")
    if y.ndim > 1:
        y = y.mean(1)
    a0, b0 = ca.speech_edges(y)
    y, _ = ca.squash_pauses(y[a0:b0], 0.55, 0.45)
    f, curve = f0_windows(y, 48000, 10.0, min_tail=1.0)
    drift = (max(curve) - min(curve)) if len(curve) > 1 else 0.0
    cps = chars / max(len(y) / 48000, 1e-6)
    return float(f) if f == f else float("nan"), float(drift), float(cps), len(y) / 48000


def current_f0(gi):
    """邻段用的是磁盘上的成品 chunk_N.wav；没有就返回 None。"""
    p = AUD / f"chunk_{gi}.wav"
    if not p.exists():
        return None
    y, sr = sf.read(str(p), dtype="float32")
    if y.ndim > 1:
        y = y.mean(1)
    f, _ = f0_windows(y, sr, 10.0, min_tail=1.0)
    return float(f) if f == f else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--chunks", default="all",
                    help="逗号分隔的段号，或 all（默认）")
    ap.add_argument("--tempos", default="0.90,0.94,0.98,1.02,1.04",
                    help="逗号分隔的 atempo；默认 0.90/0.94/0.98/1.02/1.04")
    ap.add_argument("--ref-tol", type=float, default=0.08)
    ap.add_argument("--max-jump", type=float, default=10.0)
    ap.add_argument("--max-drift", type=float, default=40.0)
    a = ap.parse_args()

    tempos = sorted({float(x) for x in a.tempos.split(",") if x.strip()})
    if any(t < 0.80 or t > 1.05 for t in tempos):
        print("[warn] atempo 超出 0.80–1.05：太慢会闷、太快会赶；门禁也只看这个区间")
    chunks = sorted(int(x) for x in a.chunks.split(",")) if a.chunks != "all" else \
        sorted(int(re.sub(r"\D", "", p.stem)) for p in AUD.glob("chunk_*_raw.wav"))
    ref = ref_f0()
    print(f"参考 f0={ref}  |  atempo={tempos}")
    print(f"门槛：f0 在参考 ±{a.ref_tol:.0%}；邻近 |Δf0|≤{a.max_jump:.0f}Hz；"
          f"段内 10s 极差≤{a.max_drift:.0f}Hz；cps 4.0–7.5")
    tmpdir = AUD / "_tempo_sweep_tmp"
    tmpdir.mkdir(exist_ok=True)
    try:
        for gi in chunks:
            src = AUD / f"chunk_{gi}_raw.wav"
            if not src.exists():
                print(f"\nchunk_{gi}: 没有 chunk_{gi}_raw.wav，跳过")
                continue
            chars = load_chars(gi)
            prev = current_f0(gi - 1) if gi > 0 else None
            nxt = current_f0(gi + 1) if (AUD / f"chunk_{gi + 1}.wav").exists() else None
            print(f"\nchunk_{gi}  chars={chars}  prev={prev and round(prev, 1)}  next={nxt and round(nxt, 1)}")
            print(f"  {'atempo':>7} {'f0':>7} {'偏差':>7} {'Δ前':>7} {'Δ后':>7} "
                  f"{'drift':>7} {'cps':>6} {'时长':>7}  判定")
            print("  " + "-" * 78)
            any_good = False
            for t in tempos:
                f, drift, cps, dur = measure(src, t, chars, tmpdir)
                dev = (f - ref) / ref if (ref and f == f) else float("nan")
                dp = (f - prev) if (prev is not None and f == f) else None
                dn = (f - nxt) if (nxt is not None and f == f) else None
                ok = (f == f and (ref is None or abs(dev) <= a.ref_tol)
                      and (dp is None or abs(dp) <= a.max_jump)
                      and (dn is None or abs(dn) <= a.max_jump)
                      and drift <= a.max_drift and 4.0 <= cps <= 7.5)
                any_good = any_good or ok
                def fmt(v):
                    return "   -" if v is None else f"{v:+7.1f}"
                print(f"  {t:7.3f} {f:7.1f} {dev:+7.1%} {fmt(dp):>7} {fmt(dn):>7} "
                      f"{drift:7.1f} {cps:6.2f} {dur:7.2f}  {'OK' if ok else ''}")
            if not any_good:
                print("  → 单靠 atempo 没有全过的取值：优先看最接近的一组，再换种子 / 重配")
    finally:
        for p in tmpdir.glob("_sweep_*.wav"):
            p.unlink(missing_ok=True)
        try:
            tmpdir.rmdir()
        except OSError:
            pass
    print("\n选定 atempo 后：改 project_config.TEMPO_MAP → clean_audio.py → "
          "check_voice.py / check_voice_joint.py / check_voice_drift.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
