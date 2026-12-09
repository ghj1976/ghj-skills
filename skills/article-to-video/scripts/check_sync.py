# -*- coding: utf-8 -*-
"""画面切点 vs 人声：找「图先出声」和「图赖着不走」。

为什么单做一个：`check_cuts.py` 只保证切点前 80ms 是静音，但切点如果落在
**一句话内部的微停顿**上，它照样通过——于是上一句还没说完，下一张图已经跳出来了。
用户听到的就是「先出图片，再出声音」。

两条判据（都不依赖 ASR）：
  1. 这一拍分到的语速：只数汉字（英文品牌名按 1 个字算），> 8.0 字/秒 = 切点被抢，
     上一句的时间被切给了这一拍；< 4.0 字/秒 = 上一张图赖在画面上。
  2. 切点前 80ms 的电平：> −34dB = 切在语音里（同 check_cuts），这里一并报出来。

用法：
  python check_sync.py                 # 体检
  python check_sync.py --speak 8.0 4.0 # 自定义上下限
"""
import argparse
import json
import re
from pathlib import Path

import numpy as np
import soundfile as sf

BASE = Path(__file__).resolve().parent
OUT = BASE / "out"
WIN = 0.02
THR = -38.0


def speak_units(t):
    t = re.sub(r"[\s，。、；：？！「」（）—…·\-\"']", "", t)
    n = len(re.findall(r"[\u4e00-\u9fa5]", t))
    n += 2 * len(re.findall(r"[A-Za-z]+", t))   # 一个英文词按 2 个字算（念 2–3 个音节）
    return max(1, n)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--speak", nargs=2, type=float, default=[7.2, 3.4],
                    metavar=("MAX", "MIN"))
    a = ap.parse_args()
    vmax, vmin = a.speak

    y, sr = sf.read(str(OUT / "narration.wav"), dtype="float32")
    if y.ndim > 1:
        y = y.mean(1)
    win = int(WIN * sr)
    n = len(y) // win
    rms = np.sqrt(np.mean(y[: n * win].reshape(n, win) ** 2, 1) + 1e-12)
    db = 20 * np.log10(rms + 1e-12)

    tl = json.loads((OUT / "timeline.json").read_text(encoding="utf-8"))
    beats = tl["beats"]

    print(f"{'beat':8}{'start':>8}{'end':>8}{'字数':>6}{'字/秒':>7}{'切点电平':>9}  判定")
    issues = []
    for b in beats:
        dur = b["end"] - b["start"]
        units = speak_units(b["text"])
        cps = units / dur if dur > 0 else 0
        i0 = max(0, int(round(b["start"] / WIN)) - 4)
        i1 = max(1, int(round(b["start"] / WIN)))
        lvl = float(db[i0:i1].mean()) if i1 > i0 else -99
        flags = []
        if cps > vmax:
            flags.append(f"语速 {cps:.1f} 字/秒 > {vmax:g}：切点被抢，上一句被切短")
        if cps < vmin:
            flags.append(f"语速 {cps:.1f} 字/秒 < {vmin:g}：上一张图赖在画面上")
        if lvl > -34 and b["start"] > 1.0:
            flags.append(f"切在语音里（{lvl:.0f}dB）")
        if flags:
            issues.append((b["id"], b["start"], flags))
        print(f"{b['id']:8}{b['start']:8.2f}{b['end']:8.2f}{units:6}{cps:7.2f}{lvl:9.1f}"
              f"  {' / '.join(flags)}")

    print()
    if issues:
        print(f"FAIL {len(issues)} 处图/声不匹配：")
        for i, t, fl in issues:
            print(f"  {i} @ {t:.2f}s  " + "；".join(fl))
        return 1
    print("PASS 每个镜头都在「这句话开口」时切，且这一拍分到的语速正常")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
