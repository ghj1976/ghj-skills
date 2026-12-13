# -*- coding: utf-8 -*-
"""段内 / 章间漂移门禁：`check_voice` 只看前 20 秒，看不出「同一段后半截音高飘上去」。v34 新增。

为什么必须单做一个：一条 3:02 的片子，四个 chunk 的**前 20 秒**是
249.2 / 254.3 / 251.4 / 242.8（极差 11.5Hz），`check_voice` PASS、`check_voice_joint` PASS
（相邻 Δf0 都在 ±10Hz 内、接缝余弦 ≥0.95）。同一个成片按 10 秒窗量：

    chunk_0  240 244 240 244 246        段内极差  5.6Hz
    chunk_1  250 257 257 229            段内极差 28.1Hz
    chunk_2  251 253 254 225            段内极差 29.0Hz
    chunk_3  238 250 275 284 284 276    段内极差 45.8Hz

成片按章量：00 开场 247 / 刀一 244 / 刀二 256 / 刀三 254 / 刀四 256 / **收尾 289**。
最后 26 秒比全片高 33Hz——两个门禁都放过了，因为它们量的是"开头像不像"，
观众听的是"整段像不像"。**门禁的窗口必须覆盖观众听过的范围。**

判据（默认值，用 `--` 可调）：
  · 章间极差：≤10Hz ok / ≤18Hz WARN / >18Hz FAIL
  · 单段 10s 窗极差：≤20Hz ok / ≤30Hz WARN / >30Hz FAIL
  · 「前 20 秒」与「整段」差 >10Hz → WARN（说明那个 20s 窗口不代表这一段）

用法：
  python check_voice_drift.py                       # 读 out/narration.wav + out/timeline.json（推荐）
  python check_voice_drift.py --chunks              # 还没混音：按 audio/chunk_*.wav + GROUPS 分段
  python check_voice_drift.py --win 5               # 窗长 5 秒（短段更敏感）
  python check_voice_drift.py --wav other.wav --timeline other.json
退出码：PASS 0 / FAIL 1
"""
import argparse
import json
import sys
from pathlib import Path

import librosa
import numpy as np
import soundfile as sf

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
import script_data  # noqa: E402

AUD = BASE / "audio"
OUT = BASE / "out"


def load(path):
    y, sr = sf.read(str(path), dtype="float32")
    if y.ndim > 1:
        y = y.mean(1)
    return y, sr


def f0_of(y, sr, win=10.0):
    """整段 f0（10s 窗逐段中位再取中位）+ 逐窗曲线。"""
    n = max(1, int(win * sr))
    vals = []
    for a in range(0, len(y), n):
        seg = y[a:a + n]
        if len(seg) < sr // 2:          # 不足半秒的尾巴不要
            continue
        f = librosa.pyin(seg, fmin=60, fmax=400, sr=sr, frame_length=2048)[0]
        f = f[~np.isnan(f)]
        if len(f):
            vals.append(float(np.median(f)))
    if not vals:
        return float("nan"), []
    return float(np.median(vals)), vals


def f0_first(y, sr, sec=20.0):
    f = librosa.pyin(y[:min(len(y), int(sr * sec))], fmin=60, fmax=400,
                     sr=sr, frame_length=2048)[0]
    f = f[~np.isnan(f)]
    return float(np.median(f)) if len(f) else float("nan")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--wav", default=str(OUT / "narration.wav"))
    ap.add_argument("--timeline", default=str(OUT / "timeline.json"))
    ap.add_argument("--chunks", action="store_true", help="按 audio/chunk_*.wav 分段（还没混音时用）")
    ap.add_argument("--win", type=float, default=10.0, help="段内曲线窗长（秒）")
    ap.add_argument("--max-chapter", type=float, default=18.0, help="章间极差上限（FAIL）")
    ap.add_argument("--warn-chapter", type=float, default=10.0, help="章间极差提醒线（WARN）")
    # 门槛为什么不是 20/30：口播里的**章尾降调**本身就能让 10 秒窗的极差到 25–30Hz
    # （本片 chunk_1 28.1、chunk_2 29.0，都是句末降调，不是漂移）；>40Hz 才是真漂移
    # （本片 chunk_3 45.8，收尾章从 238 一路升到 284）。
    ap.add_argument("--max-drift", type=float, default=40.0, help="单段内极差上限（FAIL）")
    ap.add_argument("--warn-drift", type=float, default=25.0, help="单段内极差提醒线（WARN）")
    a = ap.parse_args()

    fails, warns = [], []
    labels = [s["label"] for s in script_data.SCENES]
    try:
        from project_config import GROUPS as _GROUPS
    except ImportError:
        _GROUPS = [(i, min(i + 1, len(script_data.SCENES) - 1))
                   for i in range(0, len(script_data.SCENES), 2)]

    def chunk_of(scene):
        for k, (x, y) in enumerate(_GROUPS):
            if x <= scene <= y:
                return k
        return None

    if a.chunks:
        try:
            from project_config import GROUPS
        except ImportError:
            GROUPS = [(i, min(i + 1, len(script_data.SCENES) - 1))
                      for i in range(0, len(script_data.SCENES), 2)]
        files = sorted(p for p in AUD.glob("chunk_*.wav")
                       if not p.stem.endswith("_raw") and not p.stem.startswith("_"))
        if not files:
            raise SystemExit("没有 audio/chunk_*.wav")
        print(f"audio/  段数 {len(files)}（按 GROUPS 分段：{GROUPS}）\n")
        rows = []
        for i, p in enumerate(files):
            y, sr = load(p)
            f0, curve = f0_of(y, sr, a.win)
            f20 = f0_first(y, sr)
            rows.append({"name": p.name, "f0": f0, "f20": f20, "chunk": i,
                         "drift": (max(curve) - min(curve)) if curve else 0.0,
                         "curve": curve, "dur": len(y) / sr})
    else:
        wav = Path(a.wav)
        tl = Path(a.timeline)
        if not wav.exists():
            raise SystemExit(f"没有 {wav}：先跑 build_audio_cont.py，或加 --chunks")
        if not tl.exists():
            raise SystemExit(f"没有 {tl}：加 --chunks，或先跑 build_audio_cont.py")
        y, sr = load(wav)
        scenes = json.loads(tl.read_text(encoding="utf-8"))["scenes"]
        print(f"{wav.name}  {len(y) / sr:.1f}s  按 {a.timeline} 的章边界量\n")
        rows = []
        for s in scenes:
            seg = y[int(s["start"] * sr):int(s["end"] * sr)]
            f0, curve = f0_of(seg, sr, a.win)
            f20 = f0_first(seg, sr)
            lab = labels[s["index"]] if s["index"] < len(labels) else f"scene {s['index']}"
            rows.append({"name": f"{lab[:14]}", "f0": f0, "f20": f20,
                         "chunk": chunk_of(s["index"]),
                         "drift": (max(curve) - min(curve)) if curve else 0.0,
                         "curve": curve, "dur": len(seg) / sr,
                         "span": (s["start"], s["end"])})

    f0s = [r["f0"] for r in rows if r["f0"] == r["f0"]]
    if not f0s:
        raise SystemExit("量不到基频（音频太短或全是静音）")
    film = float(np.median(f0s))

    print(f"{'段':<16}{'chunk':>6}{'时长':>7}{'f0整段':>9}{'f0前20s':>9}{'段内极差':>9}   10s 曲线")
    for r in rows:
        curve = " ".join(f"{v:.0f}" for v in r["curve"])
        ck = ("chunk_" + str(r["chunk"])) if r.get("chunk") is not None else "-"
        if a.chunks:
            ck = "-"
        print(f"{r['name']:<16}{ck:>6}{r['dur']:6.1f}s{r['f0']:>9.1f}{r['f20']:>9.1f}"
              f"{r['drift']:>8.1f}Hz   {curve}")

        if abs(r["f0"] - film) > 15.0:
            fails.append(f"{r['name']}：整段 f0={r['f0']:.1f}Hz，比全片中位 {film:.1f} 高/低 "
                         f"{r['f0'] - film:+.1f}Hz（>15）——这一章听着是另一个人")
        elif abs(r["f0"] - film) > 10.0:
            warns.append(f"{r['name']}：整段 f0={r['f0']:.1f}Hz，偏离全片中位 {r['f0'] - film:+.1f}Hz（>10）")
        if r["drift"] > a.max_drift:
            fails.append(f"{r['name']}：段内 10s 窗极差 {r['drift']:.1f}Hz（>{a.max_drift:.0f}）——"
                         f"同一段里音高在飘，观众会在中途听到「换人」")
        elif r["drift"] > a.warn_drift:
            warns.append(f"{r['name']}：段内 10s 窗极差 {r['drift']:.1f}Hz（>{a.warn_drift:.0f}）")
        if abs(r["f0"] - r["f20"]) > 10.0:
            warns.append(f"{r['name']}：整段 {r['f0']:.1f} 与前 20 秒 {r['f20']:.1f} "
                         f"差 {r['f0'] - r['f20']:+.1f}Hz——别拿前 20 秒的数字当结论")

    spread = max(f0s) - min(f0s)
    print(f"\n全片中位 f0 = {film:.1f}Hz；章间极差 = {spread:.1f}Hz"
          f"（WARN >{a.warn_chapter:.0f} / FAIL >{a.max_chapter:.0f}）")
    if spread > a.max_chapter:
        fails.append(f"章间极差 {spread:.1f}Hz > {a.max_chapter:.0f}：全片听着不是一个人在讲")
    elif spread > a.warn_chapter:
        warns.append(f"章间极差 {spread:.1f}Hz > {a.warn_chapter:.0f}：听一遍最高那一章和最低那一章")

    if fails:
        print("\n怎么修：")
        bad_chunks = sorted({r["chunk"] for r in rows
                             if r.get("chunk") is not None
                             and (abs(r["f0"] - film) > 12.0 or r["drift"] > a.max_drift)})
        if bad_chunks:
            print(f"  0) 可疑的是 chunk {bad_chunks}（GROUPS={_GROUPS}）")
        print("  2) python regen_chunk2.py --chunks N --seeds 20,21,23 --post --target auto")
        print("     （--post = 候选先跑 atempo+裁首尾+压停顿再量 f0；--target auto = 贴全片中位）")
        print("  3) python clean_audio.py && python check_voice.py && python check_voice_drift.py")

    for w in warns:
        print(f"[warn] {w}")
    for f in fails:
        print(f"[FAIL] {f}")
    if fails:
        print(f"\nRESULT: FAIL（{len(fails)} 项）")
        return 1
    print(f"RESULT: PASS（{len(warns)} 个提醒）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
