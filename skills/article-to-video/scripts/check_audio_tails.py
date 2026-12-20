# -*- coding: utf-8 -*-
"""段尾门禁：清理后的配音长段不能停在说话中间（v49）。

为什么单做一个脚本：2026-12-20《偷偷上班半年》成片在 1:54「彩蛋」处听起来
“断了一下”。根因不在 TTS，也不在渲染：`clean_audio.py` 裁段尾时要求
**最后 200ms 连续高于 -38dB**；「蛋」的尾音里夹了一个 20ms 的气口（约 -40dB），
整段被判定成静音，末字被切掉。ASR 缓存里最后只剩 `cai`，没有 `dan`。
把 `chunk_3_raw.wav` 的 0.36s 尾音补回来后，人声才恢复完整。

判据（只看结果，不看过程）：
  每个 `audio/chunk_*.wav` 的**末尾 N 毫秒**都必须已经安静（默认 100ms ≤ -45dBFS）。
  文件如果停在语音中途，最后一个字/鼻音就可能是被切掉的；这是“听感断裂”的
  共同前兆，和 TTS 种子、音色漂移无关。

修复顺序：先查 `clean_audio.py` 的段尾阈值/余量（v49 起改用 -50dB + 0.25s 余量），
再从 `*_raw.wav` 重做清理；不要靠重配 TTS 来掩盖裁剪切掉的字。

用法：
  python check_audio_tails.py
  python check_audio_tails.py --tail 0.12 --max-db -45
退出码：PASS 0 / FAIL 1
"""
import argparse
import sys

import numpy as np
import soundfile as sf

from skill_common import report

from pathlib import Path

BASE = Path(__file__).resolve().parent
AUD = BASE / "audio"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tail", type=float, default=0.10,
                    help="检查段尾多少秒（默认 0.10）")
    ap.add_argument("--max-db", type=float, default=-45.0,
                    help="段尾 N 毫秒的 RMS 上限（默认 -45dBFS）")
    a = ap.parse_args()

    chunks = sorted(p for p in AUD.glob("chunk_*.wav") if not p.stem.endswith("_raw"))
    print(f"{AUD}  长段 {len(chunks)} 个，检查每段末尾 {a.tail * 1000:.0f}ms ≤ {a.max_db:.0f}dBFS")
    if not chunks:
        return report(["没有 audio/chunk_*.wav：先跑 tts_chunks.py / clean_audio.py"],
                      fail_fmt="FAIL（{f} 项）", pass_fmt="PASS（{w} 条提醒）")

    fails = []
    print("\n#  chunk          段尾RMS   结尾状态")
    for p in chunks:
        y, sr = sf.read(str(p))
        if y.ndim > 1:
            y = y.mean(axis=1)
        n = max(1, int(a.tail * sr))
        seg = y[-n:]
        rms = float(np.sqrt(np.mean(seg ** 2) + 1e-12))
        db = 20 * np.log10(rms + 1e-12)
        ok = db <= a.max_db
        print(f"  {p.name:<14} {db:8.1f}dB  {'安静' if ok else '仍在说话 ← 末字可能被切'}")
        if not ok:
            fails.append(
                f"{p.name} 末尾 {a.tail * 1000:.0f}ms 还有 {db:.1f}dB（门槛 ≤{a.max_db:.0f}）："
                f"文件停在语音中途，最后一个字/尾音可能已被 clean_audio 切掉；"
                f"先按 v49 的段尾阈值（-50dB + 0.25s 余量）从 *_raw.wav 重清，再复核 ASR 末字"
            )
    return report(fails, fail_fmt="FAIL（{f} 项）", pass_fmt="PASS（{w} 条提醒）")


if __name__ == "__main__":
    sys.exit(main())
