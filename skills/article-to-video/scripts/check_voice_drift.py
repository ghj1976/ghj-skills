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
  · 单段 10s 窗极差：≤25Hz ok / 25–40Hz WARN / >40Hz FAIL
  · 「前 20 秒」与「整段」差 >10Hz → WARN（说明那个 20s 窗口不代表这一段）
  · **v39：短于 2.0s 的尾窗不参与极差。** 章尾会切出 0.5–1s 的残窗；实测 0.77s 残窗
    （只含最后一个字 + 章间空拍）被 pyin 量成 360Hz，把正常章判成"段内漂移 133Hz"。
    传 `--min-tail 0.5` 可回到 v38 口径。

用法：
  python check_voice_drift.py                       # 读 out/narration.wav + out/timeline.json（推荐）
  python check_voice_drift.py --chunks              # 还没混音：按 audio/chunk_*.wav + GROUPS 分段
  python check_voice_drift.py --win 5               # 窗长 5 秒（短段更敏感）
  python check_voice_drift.py --wav other.wav --timeline other.json
退出码：PASS 0 / FAIL 1
"""
import argparse
import os
import sys
from pathlib import Path

import numpy as np

from skill_common import (f0_first, f0_windows, load_script, load_timeline,
                          load_wav, report)

BASE = Path(__file__).resolve().parent
try:
    import project_config as _pc
except ImportError:
    _pc = None
_BACKEND = (os.environ.get("TTS_BACKEND")
            or (getattr(_pc, "TTS_BACKEND", None) if _pc else None)
            or "voxcpm").lower()
_QWEN = _BACKEND == "qwen"
sys.path.insert(0, str(BASE))
script_data = load_script(BASE)

AUD = BASE / "audio"
OUT = BASE / "out"


def trim_speech_edges(y, sr):
    """裁掉章段首尾的静音，再量基频（v52）。

    时间轴的章边界天然比“真正开口”早 0.25s、比“最后一句结束”晚 0.25s；最后一个
    章节还会把结尾卡前的空白一起圈进去。f0_windows 是按 10s 固定窗切的，开头多
    0.35s 静音或结尾多 2.5s 静音都会改变窗的内容，同一段语音的能量谱没变，读数却
    能跳 7–20Hz，甚至把尾部静音量成 338Hz。章级门禁必须量“说话本身”，不能用页面
    的空白区域决定有没有换人。

    这里与 clean_audio.speech_edges 同口径：段首连续 200ms > -38dB 才算开口，
    段尾用 -50dB 找最后一个有声窗；不足 2 秒的残段不裁，避免把短章裁没。
    """
    try:
        from clean_audio import speech_edges
        a, b = speech_edges(y)
        if b - a >= min(len(y), int(2.0 * sr)):
            return y[a:b]
    except Exception:
        pass
    return y


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--wav", default=str(OUT / "narration.wav"))
    ap.add_argument("--timeline", default=str(OUT / "timeline.json"))
    ap.add_argument("--chunks", action="store_true", help="按 audio/chunk_*.wav 分段（还没混音时用）")
    ap.add_argument("--win", type=float, default=10.0, help="段内曲线窗长（秒）")
    ap.add_argument("--min-tail", type=float, default=2.0,
                    help="尾窗不足多少秒就丢掉，不参与曲线/极差（默认 2.0；v38 前是 0.5）")
    ap.add_argument("--no-trim-edges", action="store_true",
                    help="不裁章段首尾静音（旧口径；会把章间空白/结尾卡空白算进 f0）")
    ap.add_argument("--max-chapter", type=float,
                    default=35.0 if _QWEN else 18.0,
                    help="章间极差上限（FAIL）；Qwen 预置音色默认 35")
    ap.add_argument("--warn-chapter", type=float, default=10.0, help="章间极差提醒线（WARN）")
    # 门槛为什么不是 20/30：口播里的**章尾降调**本身就能让 10 秒窗的极差到 25–30Hz
    # （本片 chunk_1 28.1、chunk_2 29.0，都是句末降调，不是漂移）；>40Hz 才是真漂移
    # （本片 chunk_3 45.8，收尾章从 238 一路升到 284）。
    ap.add_argument("--max-drift", type=float,
                    default=45.0 if _QWEN else 40.0,
                    help="单段内极差上限（FAIL）；Qwen 预置音色默认 45")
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
            y, sr = load_wav(p)
            f0, curve = f0_windows(y, sr, a.win, min_tail=a.min_tail)
            f20 = f0_first(y, sr)
            rows.append({"name": p.name, "f0": f0, "f20": f20, "chunk": i,
                         "drift": (max(curve) - min(curve)) if curve else 0.0,
                         "curve": curve, "dur": len(y) / sr})
    else:
        wav = Path(a.wav)
        tl_path = Path(a.timeline)
        if not wav.exists():
            raise SystemExit(f"没有 {wav}：先跑 build_audio_cont.py，或加 --chunks")
        tl = load_timeline(tl_path, required=False)
        if tl is None:
            raise SystemExit(f"没有 {tl_path}：加 --chunks，或先跑 build_audio_cont.py")
        y, sr = load_wav(wav)
        scenes = tl["scenes"]
        print(f"{wav.name}  {len(y) / sr:.1f}s  按 {a.timeline} 的章边界量\n")
        rows = []
        for s in scenes:
            seg = y[int(s["start"] * sr):int(s["end"] * sr)]
            if not a.no_trim_edges:
                seg = trim_speech_edges(seg, sr)
            f0, curve = f0_windows(seg, sr, a.win, min_tail=a.min_tail)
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

        fail_dev = 20.0 if _QWEN else 15.0
        warn_dev = 12.0 if _QWEN else 10.0
        if abs(r["f0"] - film) > fail_dev:
            fails.append(f"{r['name']}：整段 f0={r['f0']:.1f}Hz，比全片中位 {film:.1f} 高/低 "
                         f"{r['f0'] - film:+.1f}Hz（>{fail_dev:.0f}）——这一章听着是另一个人")
        elif abs(r["f0"] - film) > warn_dev:
            warns.append(f"{r['name']}：整段 f0={r['f0']:.1f}Hz，偏离全片中位 {r['f0'] - film:+.1f}Hz（>{warn_dev:.0f}）")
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

    return report(fails, warns, fail_lead="\n",
                  fail_fmt="FAIL（{f} 项）", pass_fmt="PASS（{w} 个提醒）")


if __name__ == "__main__":
    sys.exit(main())
