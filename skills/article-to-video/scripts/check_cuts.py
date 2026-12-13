# -*- coding: utf-8 -*-
"""切点体检：每一个镜头切点，是不是落在「静音之后的开口」上。

为什么单独做：`align_asr2` 只保证“切点附近有个词起头”，`fix_cps` 只保证“前后两拍语速最平衡”，
**两个都不检查那一点到底是不是静音**。实测一条片子：
  - `02_03` 的切点在 47.5s，而 48.06–48.46 是一整段静音，真正的开口在 48.50s
    → 字幕提前 1 秒换（观众看到“下一句的字幕”，耳朵还在听上一句）；
  - `fix_cps` 建议把 `05_00` 从 115.79 挪到 115.32，而那一点正落在静音里
    → 画面比声音早 0.5s，`check_audio` 的章节偏差直接飘 0.52s。
两处都是“数字看着没问题、耳朵立刻能听出来”的错，所以判据要落到波形上。

做法：
  1. 20ms 窗算 narration.wav 的 dB；
  2. 每个 beat 的起点 t，取 [t-80ms, t) 的平均电平：> quiet_db（默认 -34）就说明
     **上一句还没说完就切了**；
  3. 在 t ± tol（默认 1.2s）内找所有「静音段结束处」（=真正的开口），按
     「前后两拍 cps 都最接近 TARGET」挑一个（同分取离 t 最近的）；
  4. `--fix` 把切点挪过去，写回 timeline.json / subtitles.srt / 解说稿.md（音频不动，
     之后要重渲一遍画面；约 3 分钟）。

v18 补了第二种形态：**切点晚半句**。切点确实在静音之后，但它落在“句中词间停顿”上——
一句话先说半句（0.4–1.0s）、停 0.1–0.2s、再说下半句，`snap_to_onsets` 会吸到第二个停顿。
后果是字幕晚 0.9 秒、上一镜多停 1 秒（观众觉得“换了话题但画面还没换”）。
判据：这一拍 cps > 6.8（明显快于 6.1 的平均），且切点前 1.4s 内存在一处 **≥0.20s 的句间停顿**
（词间停顿一般 0.10–0.15s，靠时长区分），切点比它晚 ≥0.35s。`--fix` 把它挪到那次停顿的结束处
（= 真正的句首）。落在“最后一次句间停顿”之后 0.35s 以内的切点是正常开口，不动。

用法：
  python check_cuts.py                 # 只体检（两种形态都查）
  python check_cuts.py --fix           # 修完写回 timeline/srt/解说稿
  python check_cuts.py --tol 2.0 --quiet -40 --target 6.0
  python check_cuts.py --no-phrase     # 跳过“晚半句”检查
退出码：0 = 全部切点都在静音后；1 = 有切点落在语音里（--fix 前）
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
AUD = BASE / "audio"

WIN = 0.02          # 20ms 分析窗
TARGET = 6.0        # 目标字/秒（只是用来挑候选，不判 FAIL）
OK_LO, OK_HI = 4.3, 7.2


def db_track(path, win=WIN):
    y, sr = sf.read(str(path), dtype="float32")
    if y.ndim > 1:
        y = y.mean(1)
    n = int(len(y) / sr / win)
    db = 20 * np.log10(np.sqrt(np.mean(y[:n * int(sr * win)].reshape(n, int(sr * win)) ** 2, 1))
                       + 1e-12)
    return db, win


def silence_ends(db, win, quiet_db, min_len=0.10):
    """静音段结束的时刻（= 真正的开口）。"""
    q = db < quiet_db
    need = max(2, int(min_len / win))
    ends, i, n = [], 0, len(q)
    while i < n:
        if q[i]:
            j = i
            while j < n and q[j]:
                j += 1
            if j - i >= need and j < n:
                ends.append(round(j * win, 3))
            i = j
        else:
            i += 1
    return ends


def silence_gaps(db, win, quiet_db, min_len=0.10):
    """静音段 (start, end, dur)：句间停顿和词间停顿都在里面，后面按 dur 区分。"""
    q = db < quiet_db
    need = max(2, int(min_len / win))
    gaps, i, n = [], 0, len(q)
    while i < n:
        if q[i]:
            j = i
            while j < n and q[j]:
                j += 1
            if j - i >= need:
                gaps.append((i * win, j * win, (j - i) * win))
            i = j
        else:
            i += 1
    return gaps


def level(db, win, t0, t1):
    a, b = int(t0 / win), int(t1 / win)
    a, b = max(0, a), min(len(db), b)
    return float(np.mean(db[a:b])) if b > a else -120.0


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
    ap.add_argument("--tol", type=float, default=1.2, help="在切点 ±tol 秒内找开口")
    ap.add_argument("--quiet", type=float, default=-34.0,
                    help="切点前 80ms 平均电平高于这个值就算“落在语音里”")
    ap.add_argument("--target", type=float, default=TARGET)
    ap.add_argument("--fix", action="store_true", help="把切点挪到最近的真正开口并写回")
    ap.add_argument("--phrase-cps", type=float, default=6.8,
                    help="这一拍 cps 高于它、且前面还有一次静音，才怀疑“晚半句”")
    ap.add_argument("--no-phrase", action="store_true", help="跳过“晚半句”检查")
    a = ap.parse_args()

    tl = json.loads(Path(a.timeline).read_text(encoding="utf-8"))
    beats = tl["beats"]
    db, win = db_track(a.narration)
    ends = silence_ends(db, win, -45.0)

    print(f"{len(beats)} 个 beat / {tl['duration']:.1f}s / 静音后开口 {len(ends)} 个\n")
    bad = []
    for i, b in enumerate(beats):
        if i == 0:
            continue
        t = b["start"]
        pre = level(db, win, t - 0.08, t)
        if pre <= a.quiet:
            continue
        prev = beats[i - 1]
        cand = [e for e in ends if abs(e - t) <= a.tol and e > prev["start"] + 0.8]

        def score(e):
            p = len(prev["text"]) / max(1e-6, e - prev["start"])
            nx = len(b["text"]) / max(1e-6, b["end"] - e)
            pen = 0.0
            if not (OK_LO <= p <= OK_HI):
                pen += 1.0
            if not (OK_LO <= nx <= OK_HI):
                pen += 1.0
            return (pen, abs(p - a.target) + abs(nx - a.target), abs(e - t))

        best = min(cand, key=score) if cand else None
        cp = len(b["text"]) / max(1e-6, b["end"] - t)
        bad.append((b["id"], t, pre, prev, b, best, cp))

    # v18：切点晚半句——切点本身在静音里，但那是句中的一个词间停顿，
    # 真正的句首在更早的一次静音结束处。
    late = []
    if not a.no_phrase:
        gaps = silence_gaps(db, win, -45.0)
        for i, b in enumerate(beats):
            if i == 0:
                continue
            t = b["start"]
            prev = beats[i - 1]
            cp = len(b["text"]) / max(1e-6, b["end"] - t)
            if cp <= a.phrase_cps:
                continue
            if any(x[1] == t for x in bad):       # 已经在“落在语音里”里报过
                continue
            # 只看“句间停顿”（≥0.20s，词间停顿一般 0.10–0.15s），取窗口内最后一段
            long_gaps = [g for g in gaps if g[2] >= 0.20 and t - 1.4 <= g[1] <= t]
            if not long_gaps:
                continue
            e = max(g[1] for g in long_gaps)
            # 切点落在最后一次句间停顿之后 0.35s 以上 = 晚半句；
            # 落在 0.35s 内说明它本来就是“停顿之后的开口”，不动。
            if t - e < 0.35:
                continue
            # 挪过去会不会把上一拍压成"不可能的快"？会就说明那次停顿是**句中的**，
            # 不是句首——这时候硬挪，观众看到的就是"上一句还没说完，画面已经跳了"
            # （实测 03_01：挪到 80.98 会把「可还有一家…第三家 Klarna」压成 12.1 字/秒）。
            if len(prev["text"]) / max(1e-6, e - prev["start"]) > 7.6:
                continue
            late.append((b["id"], t, prev, b, e, cp, len(prev["text"]) / max(1e-6, e - prev["start"])))

    if not bad and not late:
        print("RESULT: PASS —— 每个切点都落在静音之后的开口上")
        return 0

    print(f"落在语音里的切点 {len(bad)} 个：")
    for bid, t, pre, prev, b, best, cp in bad:
        msg = f"  {bid}  {t:7.2f}s  前置电平 {pre:6.1f}dB  （这一拍 {cp:.1f} 字/秒）"
        if best is None:
            msg += f"\n        ±{a.tol}s 内没找到静音开口：这句和下一句之间没有停顿，"
            msg += "只能二选一——要么接受字幕早切，要么重配这一句"
        else:
            pp = len(prev["text"]) / max(1e-6, best - prev["start"])
            nx = len(b["text"]) / max(1e-6, b["end"] - best)
            msg += (f"\n        → 建议挪到 {best:.2f}s（上一拍 {pp:.1f} / 这一拍 {nx:.1f} 字/秒，"
                    f"位移 {best - t:+.2f}s）")
        print(msg)

    if late:
        lag = min(x[1] - x[4] for x in late)
        print(f"\n切点晚半句（落在句中词间停顿，字幕晚 {lag:.1f}s 以上）{len(late)} 个：")
        for bid, t, prev, b, e, cp, pp in late:
            print(f"  {bid}  {t:7.2f}s  这一拍 {cp:.1f} 字/秒（平均 6.1）")
            print(f"        → 真正的句首在 {e:.2f}s（位移 {e - t:+.2f}s，上一拍 {pp:.1f} 字/秒）")

    if not a.fix:
        print("\nRESULT: FAIL —— 加 --fix 写回，或手工改 timeline.json")
        return 1

    moved = 0
    for bid, t, prev, b, e, cp, pp in late:
        prev["end"] = e
        prev["duration"] = round(e - prev["start"], 4)
        b["start"] = e
        b["duration"] = round(b["end"] - e, 4)
        moved += 1
        print(f"  fixed(晚半句) {bid}: {t:.2f} → {e:.2f}")

    for bid, t, pre, prev, b, best, cp in bad:
        if best is None:
            continue
        prev["end"] = best
        prev["duration"] = round(best - prev["start"], 4)
        b["start"] = best
        b["duration"] = round(b["end"] - best, 4)
        moved += 1
        print(f"  fixed {bid}: {t:.2f} → {best:.2f}")

    sync_scenes(tl)
    Path(a.timeline).write_text(json.dumps(tl, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        import build_audio_utils as ba
        ba.write_srt(tl)
        ba.write_script(tl)
        print("  已写回 subtitles.srt / 解说稿.md")
    except Exception as e:                      # noqa: BLE001
        print(f"  [warn] srt/解说稿 没重写：{e}")
    print(f"\nRESULT: fixed {moved} 个切点 —— 记得重渲一遍画面（render.py parallel 6，约 3 分钟）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
