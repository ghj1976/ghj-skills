# -*- coding: utf-8 -*-
"""按「这一拍分到的语速」把切点挪回真正的句首（check_sync 的修复端）。

和 check_cuts.py 分工不同：
  · check_cuts：切点前 80ms 是不是静音？（会不会切在话中间）
  · check_sync ：这一拍分到的时长讲不讲得完这句话？（图早于声 / 图赖着）
  · fix_sync  ：按后者的判据挑一个**新的切点**——只落在「静音之后的开口」上，
                而且要求前后两拍的语速都更接近目标。

为什么需要它：`build_audio_cont` 的 `snap_forward_to_pause` 会把切点吸到
「下一段停顿结束」，可一句长句子中间也常有 0.3–1.0s 的停顿，于是切点落到**半句**上：
实测这一条 `04_05`（「数字都是真的。真正被割的…」）被吸到 152.31，而"数字"其实 151.0 就开口了，
这一拍只剩 2.4 秒讲 20 个字（8.2 字/秒），上一拍赖了 4.5 秒——观众看到的就是「先出图片，再出声音」。
`check_cuts --fix` 也修不了：那个切点确实在静音里（只是静止在句中）。

一次只修**一处**、修完重新量（同一处病灶会让相邻两个切点同时越界，一次修两处会互相打架）。

用法：
  python fix_sync.py            # 只报，不动
  python fix_sync.py --fix      # 写回 timeline.json / subtitles.srt / 解说稿.md
退出码：0 = 没有需要挪的；1 = 仍有（--fix 前）
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
import soundfile as sf

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
OUT = BASE / "out"
WIN = 0.02
TARGET = 6.0
OK_LO, OK_HI = 4.3, 7.2


def db_track(path):
    y, sr = sf.read(str(path), dtype="float32")
    if y.ndim > 1:
        y = y.mean(1)
    n = int(len(y) / sr / WIN)
    db = 20 * np.log10(np.sqrt(np.mean(y[:n * int(sr * WIN)].reshape(n, int(sr * WIN)) ** 2, 1))
                       + 1e-12)
    return db


def silence_ends(db, quiet=-45.0, min_len=0.10):
    q = db < quiet
    need = max(2, int(min_len / WIN))
    ends, i, n = [], 0, len(q)
    while i < n:
        if q[i]:
            j = i
            while j < n and q[j]:
                j += 1
            if j - i >= need and j < n:
                ends.append(round(j * WIN, 3))
            i = j
        else:
            i += 1
    return ends


def sync_scenes(tl):
    """拍边界挪过之后，场景边界跟着走（v35 补）。

    实测踩到的坑：`fix_sync.py` 把 `01_00` 从 22.27 挪到 21.08（真实开口），
    但 `scenes[1].start` 还停在 22.27——`check_audio` 拿"场景起点"比"实际开口"，
    报 PASS（22.27 vs 22.24，差 0.03），而章节标签/黑场其实比第一拍晚 1.19 秒，
    正好落在句子中间。凡是按拍改时间（`fix_sync` / `check_cuts --fix` / `fix_cps`），
    写完 timeline 之前都要调一次它。
    """
    by = {}
    for b in tl.get("beats", []):
        by.setdefault(b.get("scene"), []).append(b)
    for s in tl.get("scenes", []):
        bl = by.get(s.get("index"))
        if not bl:
            continue
        s["start"] = round(bl[0]["start"], 4)
        s["end"] = round(bl[-1]["end"], 4)
    return tl


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--timeline", default=str(OUT / "timeline.json"))
    ap.add_argument("--narration", default=str(OUT / "narration.wav"))
    ap.add_argument("--tol", type=float, default=1.9, help="在切点 ±tol 秒内找开口")
    ap.add_argument("--fix", action="store_true")
    ap.add_argument("--max", type=float, default=OK_HI)
    ap.add_argument("--min", type=float, default=OK_LO)
    ap.add_argument("--target", type=float, default=TARGET)
    ap.add_argument("--rounds", type=int, default=6, help="最多修几处（每修一处重算一次）")
    a = ap.parse_args()

    tl = json.loads(Path(a.timeline).read_text(encoding="utf-8"))
    beats = tl["beats"]
    db = db_track(a.narration)
    ends = [e for e in silence_ends(db) if 1.0 < e < len(db) * WIN - 0.3]
    try:
        from check_sync import speak_units
    except Exception:                       # noqa: BLE001
        def speak_units(t):
            return max(1, len(t))

    last_speech = tl.get("duration", len(db) * WIN)
    voiced = np.where(db > -38)[0]
    if len(voiced):
        last_speech = min(last_speech, (voiced[-1] + 1) * WIN)

    def end_of(i):
        b = beats[i]
        return min(b["end"], last_speech) if i == len(beats) - 1 else b["end"]

    def cps(i, start=None):
        b = beats[i]
        s = b["start"] if start is None else start
        return speak_units(b["text"]) / max(1e-6, end_of(i) - s)

    applied = []
    for _ in range(a.rounds):
        worst = None
        for i in range(1, len(beats)):
            t = beats[i]["start"]
            if t > last_speech - 0.3:
                continue
            cur, prv = cps(i), cps(i - 1)
            if not (cur > a.max or cur < a.min or prv > a.max or prv < a.min):
                continue
            cand = [e for e in ends if abs(e - t) <= a.tol and e > beats[i - 1]["start"] + 1.0]
            # 方向约束（v31）：这一拍太快 / 上一拍太快 = 切点被判晚了，只能往**前**挪；
            # 反之只能往后挪。否则"把下一刀的切点往后推"也能让 cps 达标——
            # 实测 00_06 会被建议 +0.91s，而那 0.91 秒正是「这 11 天」本身，画面就压在
            # 上一句的"这"字上了（cps 好看，耳朵立刻不对）。
            if cur > a.max or prv > a.max:
                cand = [e for e in cand if e < t]
            elif cur < a.min or prv < a.min:
                cand = [e for e in cand if e > t]
            if not cand:
                continue

            def cost(e):
                pn = speak_units(beats[i - 1]["text"]) / max(1e-6, e - beats[i - 1]["start"])
                nn = speak_units(beats[i]["text"]) / max(1e-6, end_of(i) - e)
                pen = (0 if a.min <= pn <= a.max else 2.0) + (0 if a.min <= nn <= a.max else 2.0)
                return (pen, abs(pn - a.target) + abs(nn - a.target), abs(e - t))

            best = min(cand, key=cost)
            if best == t or cost(best)[0] >= cost(t)[0]:
                continue
            score = cost(best)[0] * 10 + cost(best)[1]
            if worst is None or score < worst[-1]:
                worst = (i, t, best, cur, prv, score)
        if worst is None:
            break
        i, t, e, cur, prv, _ = worst
        b, prev = beats[i], beats[i - 1]
        prev["end"] = e
        prev["duration"] = round(e - prev["start"], 4)
        b["start"] = e
        b["duration"] = round(b["end"] - e, 4)
        applied.append((b["id"], t, e, prv, cps(i - 1), cur, cps(i)))
        print(f"  fix {b['id']}: {t:.2f} → {e:.2f}（{e - t:+.2f}s）  "
              f"上一拍 {prv:.1f} → {cps(i - 1):.1f} 字/秒，这一拍 {cur:.1f} → {cps(i):.1f} 字/秒")

    if not applied:
        print("没有需要挪的切点：每一拍分到的时长都讲得完自己的话")
        return 0
    if not a.fix:
        print("\nRESULT: FAIL —— 加 --fix 写回（之后要重渲画面）")
        return 1

    sync_scenes(tl)
    Path(a.timeline).write_text(json.dumps(tl, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        import build_audio_utils as ba
        ba.write_srt(tl)
        ba.write_script(tl)
        print("  已写回 subtitles.srt / 解说稿.md")
    except Exception as e:                  # noqa: BLE001
        print(f"  [warn] srt/解说稿 没重写：{e}")

    # 剩余的越界（挪不动的那几处：这一句本身就说得很赶，前面没有更早的开口）
    left = [(b["id"], b["start"], cps(i)) for i, b in enumerate(beats)
            if i and (cps(i) > a.max or cps(i) < a.min) and b["start"] <= last_speech - 0.3]
    if left:
        print("  仍越界（这一句本身说得快/慢，前面没有更早的开口）："
              + "、".join(f"{i}({c:.1f})" for i, _, c in left))
    print(f"\nRESULT: fixed {len(applied)} 个切点 —— 记得重渲一遍画面")
    return 0


if __name__ == "__main__":
    sys.exit(main())
