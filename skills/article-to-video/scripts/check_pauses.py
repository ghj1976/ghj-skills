# -*- coding: utf-8 -*-
"""配音句读门禁：两句话有没有「贴脸」（听起来像叠在一起 / 复读）。

为什么单做一个脚本：一条片子的配音、结构、画面、字幕、八个门禁全 PASS，
用户只留了一句「**2 分 06 左右，声音有重叠的感觉**」。量下来发现：

  04_01 的口播是「有人做了…的包，**有人做了**…的包」，两个分句之间只有 **0.06 秒**的缝
  （−50dB 只持续 60ms，下一句就贴上来了），而同一段的真句尾停顿是 0.24–0.50 秒。
  更糟的是两个分句开头四个字一模一样 —— 听感就是「回声 / 两个人同时说话」。

两类病，一个脚本：

  1) **文本病**：相邻两个分句的开头相同（≥4 字）。任何语速下都读成复读机，
     改标点、换种子、重录都救不了，只能改文案。
  2) **音频病**：一拍里明明有「。」「；」，但两个分句之间的缝 < 0.15s。
     TTS 在句号处本来会停 0.24–0.50s，出现 0.06s 就是它把两句话连读了。

判据（实测标定，不是拍的）：真句间停顿 ≥0.15s；0.12–0.15 偏短；**<0.12 就是贴脸**。

用法：
  python check_pauses.py                    # 读 out/timeline.json + out/narration.wav
  python check_pauses.py --min-gap 0.15
  python check_pauses.py --timeline out/timeline.json --wav out/narration.wav
退出码：PASS 0 / FAIL 1
"""
import argparse
import json
import re
import sys
from pathlib import Path

import numpy as np
import soundfile as sf

BASE = Path(__file__).resolve().parent

# 分句符：这些符号后面必须能听到「换气」，否则就是用逗号的节奏念完了整段
CLAUSE = re.compile(r"[，。；：、,;:！？!?]+")
SENTENCE = ("。", "；")

# 纯英文品牌名会让 cps 虚高，这里只关心中文分句的开头重复
ASCII_RUN = re.compile(r"[A-Za-z]{4,}")


def clauses(text):
    return [p.strip() for p in CLAUSE.split(text) if p.strip()]


def head_common(a, b):
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    return n


def check_text(beats, fails, warns):
    """相邻分句开头相同 = 复读机。"""
    for b in beats:
        cs = clauses(b["text"])
        for a, c in zip(cs, cs[1:]):
            k = head_common(a, c)
            if k >= 4:
                fails.append(
                    f"{b['id']} 相邻两个分句都以「{a[:k]}」开头（{a[:12]}… / {c[:12]}…）："
                    f"TTS 会把它们读成复读机，听感是「两个人同时说话」。改文案（换说法、去重复）"
                    f"比重录有用——实测把逗号改句号再生成，模型照样零缝")
            elif k == 3:
                warns.append(f"{b['id']} 相邻分句开头重复 3 字（「{a[:3]}」）：留意听一下会不会像复读")


def envelope(wav, hop=0.01, thr=-38.0):
    y, sr = sf.read(str(wav), dtype="float32")
    if y.ndim > 1:
        y = y.mean(1)
    w = max(1, int(sr * hop))
    n = len(y) // w
    e = 20 * np.log10(np.abs(y[:n * w].reshape(n, w)).max(1) + 1e-9)
    return e, hop, thr


def silence_runs(e, lo, hi, thr):
    """[lo, hi) 区间里（秒）的静音区段：[(起, 长)]。"""
    out, start = [], None
    for i in range(lo, hi):
        s = e[i] < thr
        if s and start is None:
            start = i
        if not s and start is not None:
            out.append((start, i - start))
            start = None
    if start is not None:
        out.append((start, hi - start))
    return out


def check_audio(beats, wav, min_gap, fails, warns):
    if not Path(wav).exists():
        raise SystemExit(f"没有 {wav}：先跑 build_audio_cont.py")
    e, hop, thr = envelope(wav)
    for b in beats:
        # 只有**内部**还有句号/分号才要求缝：一拍就一句话、末尾那个「。」是它的终点，
        # 不该按“两句之间要有 0.15s 停顿”去量（实测 01_06 是单句 + 逗号，
        # 逗号缝 0.14s 被判 FAIL，而它本来就不是两句话）。
        if not any(p in b["text"][:-1] for p in SENTENCE):
            continue
        lo = int((b["start"] + 0.06) / hop)
        hi = min(len(e) - 1, int((b["end"] - 0.06) / hop))
        if hi - lo < 10:
            continue
        runs = silence_runs(e, lo, hi, thr)
        longest = max((d for _, d in runs), default=0) * hop
        if longest < min_gap:
            where = [f"{b['start'] + 0.06 + (s - lo) * hop:.2f}s 处 {d * hop:.2f}s"
                     for s, d in runs] or ["没有静音"]
            fails.append(
                f"{b['id']} 这一拍里有句号/分号，但内部最长的缝只有 {longest:.2f}s（<{min_gap:.2f}s）："
                f"{b['text'][:26]}…  实测缝：{'、'.join(where)}。"
                f"两句话被连读了，观众听到的是「上一句的尾字 + 下一句的头字」叠在一起")
        elif longest < min_gap + 0.03:
            warns.append(f"{b['id']} 句间缝 {longest:.2f}s 偏短（{min_gap:.2f}s 起才像句号）：{b['text'][:20]}…")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--timeline", default=str(BASE / "out" / "timeline.json"))
    ap.add_argument("--wav", default=str(BASE / "out" / "narration.wav"))
    ap.add_argument("--min-gap", type=float, default=0.15,
                    help="带句号/分号的一拍，内部至少要有的静音（秒）")
    ap.add_argument("--no-audio", action="store_true", help="只查文本（配音还没回来时用）")
    a = ap.parse_args()

    tl = json.loads(Path(a.timeline).read_text(encoding="utf-8")) if Path(a.timeline).exists() else None
    if tl is None:
        raise SystemExit(f"没有 {a.timeline}：先跑 build_audio_cont.py（或 mock_timeline.py）")
    beats = tl["beats"]
    fails, warns = [], []

    print(f"beat {len(beats)} 个 / 时长 {tl.get('duration', 0):.1f}s / 句间缝门槛 {a.min_gap:.2f}s\n")
    check_text(beats, fails, warns)
    if not a.no_audio:
        check_audio(beats, a.wav, a.min_gap, fails, warns)

    for f in fails:
        print(f"[FAIL] {f}")
    for w in warns:
        print(f"[warn] {w}")
    print(f"\nRESULT: {'PASS' if not fails else 'FAIL'}（{len(fails)} FAIL / {len(warns)} warn）")
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
