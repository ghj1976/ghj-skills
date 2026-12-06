# -*- coding: utf-8 -*-
"""按"每一拍的口播文本"重新钉切点（只修错的，不动对的）。

为什么需要：`align_asr2.py` 用 whisper small 的词起点算切点，中文数字会被转成
阿拉伯数字（"三百三十五" → "3 35"），pinyin 匹配跳过这几个词，切点被推到下一句
中间。实测本片 02_03 只有 0.79s（12.7 字/秒）、04_02 只有 2.01s（11.4 字/秒）——
字幕一闪而过、上一句字幕停在画面上，观众感知为"卡一下 / 字幕抢跑"。

做法（只在 cps 越界时才动手）：
  1. 用 whisper 的词级时间戳（tmp/words.json，16k 重采样后转写）当候选开口；
  2. 对每一拍取它口播文本的前 4 个拼音音节，在候选词里找"从这里开始像这句话"的位置；
  3. 在现行切点 ±2.5s 内挑一个，使前后两拍的 cps 都最接近 5.9；
  4. 只改 out/timeline.json（以及 out/subtitles.srt、out/解说稿.md），音频不动。

用法：
  python fix_cps.py --dry      # 只报告
  python fix_cps.py            # 写回 timeline / srt / 解说稿
"""
import argparse
import json
import re
import sys
from pathlib import Path

from pypinyin import lazy_pinyin

BASE = Path(__file__).resolve().parent
OUT = BASE / "out"
TARGET = 5.9
OK_LO, OK_HI = 4.7, 6.7

# 含英文品牌名的拍，len(text) 会把每个字母都算成一"字"，
# 「名单里是 Facebook、Netflix、Spotify、PayPal…」实测 8.4 字/秒（看着像切点错），
# 其实是字符计数虚高。这种拍不许用 cps 判据去挪切点（v20）。
ASCII_RUN = re.compile(r"[A-Za-z]{4,}")


def cps_unreliable(text):
    return bool(ASCII_RUN.search(text))


DIGIT = {"0": "零", "1": "一", "2": "二", "3": "三", "4": "四",
         "5": "五", "6": "六", "7": "七", "8": "八", "9": "九"}


def py_chars(text):
    """只保留有读音的中文字符，数字按中文读法，拉丁字母逐字。"""
    out = []
    for ch in text:
        if ch.isdigit():
            out.append(DIGIT[ch])
        elif "\u4e00" <= ch <= "\u9fff":
            out.append(ch)
        elif ch.isalpha():
            out.append(ch)
    res = []
    for part in out:
        p = lazy_pinyin(part)
        res.extend([x.lower() for x in p])
    return res


def ensure_words():
    """没有 tmp/words.json 就自己转一遍（16k + word_timestamps，small 模型 CPU 约 2 分钟）。"""
    p = BASE / "tmp" / "words.json"
    if p.exists():
        return p
    import librosa
    import soundfile as sf
    from faster_whisper import WhisperModel

    y, sr = sf.read(str(BASE / "out" / "narration.wav"), dtype="float32")
    p16 = librosa.resample(y, orig_sr=sr, target_sr=16000)
    m = WhisperModel("small", device="cpu", compute_type="int8")
    segs, _ = m.transcribe(p16, language="zh", word_timestamps=True, vad_filter=False)
    words = [{"t": round(float(w.start), 3), "e": round(float(w.end), 3), "w": w.word}
             for s in segs for w in s.words]
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(words, ensure_ascii=False, indent=0), encoding="utf-8")
    print(f"已生成 {p.name}（{len(words)} 个词）")
    return p


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()

    tl = json.loads((OUT / "timeline.json").read_text(encoding="utf-8"))
    words = json.loads(ensure_words().read_text(encoding="utf-8"))
    # 平铺成"音节流"：whisper 的一个词常常含 2–3 个音节（"tong" / "bu tong"），
    # 按词头匹配会让 "同，你品" 这种跨词尾的序列永远对不上。
    sp, st, se = [], [], []
    for w in words:
        p = py_chars(w["w"])
        for syl in p:
            sp.append(syl)
            st.append(w["t"])
            se.append(w["e"])

    beats = tl["beats"]
    n = len(beats)

    def cps(i, start=None, end=None):
        b = beats[i]
        st = b["start"] if start is None else start
        en = b["end"] if end is None else end
        return len(b["text"]) / max(0.2, en - st)

    def _match(want, need):
        hits = []
        for j in range(len(sp) - len(want) + 1):
            ok = sum(1 for k in range(len(want)) if sp[j + k] == want[k])
            if ok >= need:
                hits.append(j)
        return hits

    def candidates(beat_text):
        """这一拍可能开始的音节位置（前 4 个音节里至少 3 个对上）。"""
        want = py_chars(beat_text)[:4]
        if len(want) < 2:
            return []
        return [st[j] for j in _match(want, min(3, len(want)))]

    def tail_candidates(beat_text):
        """上一拍最后 3 个音节落在哪（text 以数字开头、前 4 音节对不上时用）。"""
        want = py_chars(beat_text)[-3:]
        if len(want) < 2:
            return []
        return [se[j + len(want) - 1] + 0.10
                for j in _match(want, len(want))]

    changed, skipped = [], []
    for i in range(1, n):
        prev, cur = beats[i - 1], beats[i]
        a_cps, b_cps = cps(i - 1), cps(i)
        if cps_unreliable(prev["text"]) or cps_unreliable(cur["text"]):
            skipped.append((cur["id"], round(a_cps, 1), round(b_cps, 1)))
            continue
        if OK_LO <= a_cps <= OK_HI and OK_LO <= b_cps <= OK_HI:
            continue
        now = cur["start"]
        base_cost = abs(a_cps - TARGET) + abs(b_cps - TARGET)
        best = None
        cand = candidates(cur["text"]) or tail_candidates(prev["text"])
        for c in cand:
            if abs(c - now) > 2.5:
                continue
            if not (prev["start"] + 0.8 <= c <= cur["end"] - 0.8):
                continue
            cost = (abs(cps(i - 1, end=c) - TARGET)
                    + abs(cps(i, start=c) - TARGET))
            if best is None or cost < best[0]:
                best = (cost, c)
        if best and best[0] + 0.25 < base_cost:
            changed.append((cur["id"], round(now, 2), round(best[1], 2),
                            round(a_cps, 1), round(b_cps, 1), round(best[0], 2)))
            if not a.dry:
                cur["start"] = round(best[1], 4)
                prev["end"] = round(best[1], 4)
                prev["duration"] = round(prev["end"] - prev["start"], 4)
                cur["duration"] = round(cur["end"] - cur["start"], 4)

    for c in skipped:
        print(f"{c[0]}: 跳过（含英文品牌名，cps {c[1]}/{c[2]} 不可信，按字符数虚高）")
    for c in changed:
        print(f"{c[0]}: {c[1]} -> {c[2]}s   cps {c[3]}/{c[4]}  (cost {c[5]})")
    print(f"{'dry-run' if a.dry else 'applied'}: {len(changed)} 处（跳过 {len(skipped)} 处）")

    if a.dry or not changed:
        return 0

    # 章节时间跟着 beat 走（导演轨/进度条用）
    for sc in tl["scenes"]:
        sb = [b for b in beats if b["scene"] == sc["index"]]
        if sb:
            sc["start"] = sb[0]["start"] if sc["index"] else 0.0
            sc["end"] = sb[-1]["end"]
    (OUT / "timeline.json").write_text(json.dumps(tl, ensure_ascii=False, indent=2),
                                       encoding="utf-8")

    import build_audio_utils as ba
    ba.write_srt(tl)
    ba.write_script(tl)
    print("已重写 timeline.json / subtitles.srt / 解说稿.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
