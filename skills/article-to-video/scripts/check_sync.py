# -*- coding: utf-8 -*-
"""画面切点 vs 人声：找「图先出声」和「图赖着不走」。

为什么单做一个：`check_cuts.py` 只保证切点前 80ms 是静音，但切点如果落在
**一句话内部的微停顿**上，它照样通过——于是上一句还没说完，下一张图已经跳出来了。
用户听到的就是「先出图片，再出声音」。

两条判据（都不依赖 ASR）：
  1. 这一拍分到的语速：汉字 + **数字的中文读法**（"3525" 念 6 个字，不是 0 个字），
     英文词按 2 个字算；> 7.2 字/秒 = 切点被抢，上一句的时间被切给了这一拍；
     < 3.4 字/秒 = 上一张图赖在画面上。
  2. 切点前 80ms 的电平：> −34dB = 切在语音里（同 check_cuts），这里一并报出来。

v31 修了两处**误报**（这条片子第一次跑就踩齐了）：
  · 旧版只数汉字，一条满是数字的经济类片子（"25 万、3525 万、1 美元"）被算成
    13 个字/4.25 秒 = 3.1 字/秒，四个镜头全被冤枉成"图赖着"；
  · 末拍把结尾卡的 2.2 秒也算进去了（`beats[-1].end` 是 speech_end，不是最后一句话的结束），
    cps 直接掉到 2.5。现在末拍的 end 取"文件里最后一次开口"。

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


try:                                  # 数字按中文读法算字数（和 align_asr2 同一套）
    from align_asr2 import num_cn
except Exception:                     # 没装 faster-whisper 时退回"每位数算 1 个字"
    def num_cn(s):
        return "零" * max(1, len(s.replace(".", "")))


def speak_units(t):
    t = re.sub(r"\d+(?:\.\d+)?", lambda m: num_cn(m.group(0)), t)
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

    # 末拍的真实结束 = 文件里最后一次开口（结尾卡那 2.2 秒不算台词时间）
    last_speech = tl.get("duration", len(db) * WIN)
    voiced = np.where(db > THR)[0]
    if len(voiced):
        last_speech = min(last_speech, (voiced[-1] + 1) * WIN)

    print(f"{'beat':8}{'start':>8}{'end':>8}{'字数':>6}{'字/秒':>7}{'切点电平':>9}  判定")
    issues = []
    for bi, b in enumerate(beats):
        end = min(b["end"], last_speech) if bi == len(beats) - 1 else b["end"]
        dur = end - b["start"]
        units = speak_units(b["text"])
        cps = units / dur if dur > 0 else 0
        i0 = max(0, int(round(b["start"] / WIN)) - 4)
        i1 = max(1, int(round(b["start"] / WIN)))
        lvl = float(db[i0:i1].mean()) if i1 > i0 else -99
        flags, info = [], ""
        if cps > vmax:
            # 末拍没有"下一刀"可挪：最后一个镜头从开口一直放到结尾卡，语速快只说明
            # 这一句本身念得赶（本条 04_06「这瓜可以吃，但别吃反了。」1.3 秒念完 10 个字 =
            # 7.6 字/秒），不会造成"图先出声"。报成 info，不算 FAIL。
            if bi == len(beats) - 1:
                info = f"（末拍）语速 {cps:.1f} 字/秒：最后一句念得赶，没有下一刀可挪"
            else:
                flags.append(f"语速 {cps:.1f} 字/秒 > {vmax:g}：切点被抢，上一句被切短")
        if cps < vmin:
            flags.append(f"语速 {cps:.1f} 字/秒 < {vmin:g}：上一张图赖在画面上")
        if lvl > -34 and b["start"] > 1.0:
            flags.append(f"切在语音里（{lvl:.0f}dB）")
        if flags:
            issues.append((b["id"], b["start"], flags))
        print(f"{b['id']:8}{b['start']:8.2f}{b['end']:8.2f}{units:6}{cps:7.2f}{lvl:9.1f}"
              f"  {' / '.join(flags) if flags else info}")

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
