# -*- coding: utf-8 -*-
"""段与段之间「像不像同一个人」——`check_voice.py` 管的是"每段离参考音多远"，
这个脚本管的是"相邻两段离彼此多远"。两者必须都过。

为什么单独做一个门禁：一条片子配音、字幕、画面、八个门禁全 PASS，观众只留了一句
「1 分 14 秒开始的声音感觉突然换了个人」。1:14 正好是 chunk_2 的拼接点，量下来三件事叠在一起：

  1. **音区差 13.8Hz**（chunk_1 247.0 → chunk_2 233.2）。而 `check_voice.py` 是 PASS 的——
     因为它是按"离参考音 ±8%、段间极差 ≤18Hz"判的，13.8Hz 在门槛内；
     更要命的是 `regen_chunk2.py` 的自动挑选是**离参考音最近**，
     于是它专门挑了 233Hz（参考 238.6）这一段，跟上一段差出 13.8Hz。
     **观众听到的是"跟上一段差多少"，不是"跟参考音差多少"**——这两件事可以同时成立而互相打架。
  2. **一段减速 0.80、相邻段加速 1.03**：处理后 cps 都是 6.1，但一个被拉长 22%、一个被压短 3%。
     WSOLA 的痕迹 + 语速方向相反，听感就是"换了个人在念"。
  3. **拼接处的音色**：chunk_1 尾 2.5s 到 chunk_2 头 2.5s 的 MFCC 余弦只有 **0.944**，
     而另外两个交界是 0.969 / 0.974。这一项最能直接对上"换了个人"。

修法与判据（本轮实测）：
  · 挑种子改成"贴上一段"：`regen_chunk2.py --chunks k --target-f0 <上一段的实测 f0>`，
    并且**在候选上跑一遍 atempo+裁剪**再量 f0——处理后相对 raw 会偏 ±7Hz（实测 raw 252.8 → 处理后 255.7；
    raw 241.4 → 240.0），只看 raw 会挑错。
  · atempo 全片收进 0.88–1.05 的窄带，**不许某一段 0.80、相邻段 1.03**。
  · 修完：四段 245.6 / 247.0 / 255.7 / 249.9（极差 10.1Hz），交界余弦 0.969 / 0.978 / 0.971。

判据（默认值，可按项目放宽）：
  · 相邻两段 f0 差：> 10Hz FAIL，> 6Hz WARN
  · 交界 2.5s MFCC 余弦：< 0.95 FAIL，< 0.965 WARN
  · 任何一段 atempo < 0.80 FAIL（< 0.80 是"音色会发闷"的红线），出 0.88–1.05 只 WARN
  · 全片段间极差 > 18Hz FAIL（和 check_voice 同一根线，这里再报一次方便对照）

用法：
  python check_voice_joint.py                       # 读 audio/chunk_*.wav + project_config
  python check_voice_joint.py --dir audio/cand_v1   # 也可以量一组候选/旧版本
  python check_voice_joint.py --max-f0-jump 8 --min-cos 0.955
退出码：PASS 0 / FAIL 1
"""
import argparse
import glob
import os
import sys
from pathlib import Path

import librosa
import numpy as np
import soundfile as sf

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
import script_data  # noqa: E402

SR_TARGET = 16000
EDGE_SEC = 2.5          # 接缝窗口：耳朵听到"接上"的就是这一小段
CONTEXT_SEC = 6.0       # 上下文窗口：内容差异被平均掉，更接近"是不是同一个人"
# 两个都打出来：2.5s 在门槛上抖（同一个交界实测 0.963~0.978，取决于接缝那半句的词），
# 6s 更稳（同一个交界 0.983~0.993）。判据看 2.5s，读数时对照 6s。


def load(path):
    y, sr = sf.read(str(path), dtype="float32")
    if y.ndim > 1:
        y = y.mean(1)
    return y, sr


def f0_median(path, sec=20):
    """前 sec 秒的 pyin 中位数。**只为兼容保留**：v34 起判据用 f0_whole（整段）。"""
    y, sr = load(path)
    f = librosa.pyin(y[:min(len(y), sr * sec)], fmin=60, fmax=400,
                     sr=sr, frame_length=2048)[0]
    f = f[~np.isnan(f)]
    return float(np.median(f)) if len(f) else float("nan"), len(y) / sr


def f0_whole(path, win=10.0):
    """整段 f0：10 秒窗逐段取中位再取中位。和 check_voice.py 同一套口径（v34）。

    为什么不用前 20 秒：本片 chunk_3 前 20 秒 242.8Hz、整段 271.0Hz，
    相邻段的 Δf0 也因此被算成 -8.6Hz（其实是 -25Hz 以上），
    正好卡在 ±10Hz 的门槛内——这就是"每段都合格、成片后半截换人"的漏点。
    """
    y, sr = load(path)
    n = int(win * sr)
    vals = []
    for a in range(0, len(y), n):
        seg = y[a:a + n]
        if len(seg) < sr:
            continue
        f = librosa.pyin(seg, fmin=60, fmax=400, sr=sr, frame_length=2048)[0]
        f = f[~np.isnan(f)]
        if len(f):
            vals.append(float(np.median(f)))
    return (float(np.median(vals)) if vals else float("nan")), len(y) / sr


def mfcc_emb(y, sr):
    y = librosa.resample(y.astype("float32"), orig_sr=sr, target_sr=SR_TARGET)
    m = librosa.feature.mfcc(y=y, sr=SR_TARGET, n_mfcc=20)
    return np.concatenate([m.mean(1), m.std(1)])


def cos(a, b):
    a = a - a.mean()
    b = b - b.mean()
    return float(a @ b / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-12))


def chunk_chars(groups):
    """每段对应的口播字数（只用来算 cps，对齐/切点与这里无关）。"""
    beats = script_data.flatten()
    out = {}
    for gi, (a, b) in enumerate(groups):
        out[gi] = sum(len(x["text"]) for x in beats if a <= x["scene"] <= b)
    return out


def tempo_map():
    try:
        import project_config as pc
        return dict(getattr(pc, "TEMPO_MAP", {}) or {}), getattr(pc, "TEMPO", 1.0)
    except ImportError:
        return {}, 1.0


def groups_of():
    try:
        import project_config as pc
        g = getattr(pc, "GROUPS", None)
        if g:
            return g
    except ImportError:
        pass
    sc = len(script_data.SCENES)
    return [(i, min(i + 1, sc - 1)) for i in range(0, sc, 2)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=str(BASE / "audio"),
                    help="chunk_*.wav 所在目录（默认 audio/）")
    ap.add_argument("--max-f0-jump", type=float, default=10.0,
                    help="相邻段 f0 差 FAIL 线（Hz，默认 10）")
    ap.add_argument("--warn-f0-jump", type=float, default=6.0,
                    help="相邻段 f0 差 WARN 线（Hz，默认 6）")
    ap.add_argument("--min-cos", type=float, default=0.95,
                    help="交界 MFCC 余弦 FAIL 线（默认 0.95）")
    ap.add_argument("--warn-cos", type=float, default=0.965,
                    help="交界 MFCC 余弦 WARN 线（默认 0.965）")
    ap.add_argument("--spread", type=float, default=18.0,
                    help="全片段间极差 FAIL 线（Hz，默认 18，与 check_voice 一致）")
    a = ap.parse_args()

    files = sorted(glob.glob(os.path.join(a.dir, "chunk_*.wav")))
    # 排除 _tmp.wav / chunk_0_raw.wav：raw 是"没做 atempo 的原件"，混进来量的是另一个口径
    files = [f for f in files
             if not os.path.basename(f).startswith("_")
             and not os.path.basename(f)[:-4].endswith("_raw")]
    if len(files) < 2:
        raise SystemExit(f"{a.dir} 里不到 2 个 chunk_*.wav，先跑 tts_chunks.py")

    groups = groups_of()
    chars = chunk_chars(groups)
    tmap, tempo = tempo_map()

    rows = []
    for i, f in enumerate(files):
        f0, dur = f0_whole(f)
        stem = Path(f).stem
        f20, _ = f0_median(f)
        rows.append({"i": i, "file": Path(f).name, "f0": f0, "dur": dur,
                     "f20": f20,
                     "cps": (chars.get(i, 0) / dur) if dur else float("nan"),
                     "tempo": tmap.get(stem, tempo)})

    fails, warns = [], []
    print(f"{a.dir}  段数 {len(rows)}\n")
    print(f"{'#':<3}{'chunk':<10}{'f0整段':>8}{'f0前20s':>9}{'cps':>7}{'atempo':>8}"
          f"{'Δf0(上段)':>10}{'cos2.5s':>9}{'cos6s':>8}")
    for k, r in enumerate(rows):
        d = ""
        c = ""
        c6 = ""
        if k:
            d = f"{r['f0'] - rows[k - 1]['f0']:+.1f}"
            ya, sra = load(files[k - 1])
            yb, srb = load(files[k])
            n_a, n_b = int(EDGE_SEC * sra), int(EDGE_SEC * srb)
            c = f"{cos(mfcc_emb(ya[-n_a:], sra), mfcc_emb(yb[:n_b], srb)):.3f}"
            m_a, m_b = int(CONTEXT_SEC * sra), int(CONTEXT_SEC * srb)
            c6 = f"{cos(mfcc_emb(ya[-m_a:], sra), mfcc_emb(yb[:m_b], srb)):.3f}"
        print(f"{r['i']:<3}{r['file']:<10}{r['f0']:>8.1f}{r['f20']:>9.1f}{r['cps']:>7.2f}"
              f"{r['tempo']:>8.3f}{d:>10}{c:>9}{c6:>8}")

    print()
    for k, r in enumerate(rows):
        if not k:
            continue
        d = r["f0"] - rows[k - 1]["f0"]
        ya, sra = load(files[k - 1])
        yb, srb = load(files[k])
        c = cos(mfcc_emb(ya[-int(EDGE_SEC * sra):], sra),
                mfcc_emb(yb[:int(EDGE_SEC * srb)], srb))
        if abs(d) > a.max_f0_jump:
            fails.append(f"chunk_{k-1} → chunk_{k}：f0 差 {d:+.1f}Hz（>±{a.max_f0_jump:.0f}），"
                         f"观众会听到换了个人。按「贴上一段」重挑种子，"
                         f"并量 **处理后** 的 f0（不是 raw）")
        elif abs(d) > a.warn_f0_jump:
            warns.append(f"chunk_{k-1} → chunk_{k}：f0 差 {d:+.1f}Hz（>±{a.warn_f0_jump:.0f}），"
                         f"先听一下这一处")
        c6 = cos(mfcc_emb(ya[-int(CONTEXT_SEC * sra):], sra),
                 mfcc_emb(yb[:int(CONTEXT_SEC * srb)], srb))
        if c < a.min_cos:
            fails.append(f"chunk_{k-1} 尾 → chunk_{k} 头 的音色余弦 {c:.3f}（<{a.min_cos}）："
                         f"这一段听着不是同一个人，换种子重配 chunk_{k}")
        elif c < a.warn_cos:
            warns.append(f"chunk_{k-1} → chunk_{k}：接缝余弦 {c:.3f}（<{a.warn_cos}），"
                         f"6s 上下文的余弦是 {c6:.3f}——6s 也低于 0.975 才值得返工")

    for r in rows:
        t = r["tempo"]
        if t < 0.80:
            fails.append(f"{r['file']} atempo={t:.3f} <0.80：减速超过 20%，音色会发闷；"
                         f"重生成一段更慢的，不要继续慢放")
        elif not (0.88 <= t <= 1.05):
            warns.append(f"{r['file']} atempo={t:.3f}：出了 0.88–1.05 的窄带，"
                         f"和相邻段的处理和速度差会变成「换个人」")

    f0s = [r["f0"] for r in rows if not np.isnan(r["f0"])]
    if f0s:
        spread = max(f0s) - min(f0s)
        print(f"段间基频极差 {spread:.1f}Hz（{min(f0s):.1f}–{max(f0s):.1f}，"
              f"门槛 ≤{a.spread:.0f}）")
        if spread > a.spread:
            fails.append(f"段间极差 {spread:.1f}Hz > {a.spread:.0f}Hz")

    for w in warns:
        print("[warn]", w)
    for f in fails:
        print("[FAIL]", f)
    print()
    print("RESULT:", "PASS" if not fails else f"FAIL（{len(fails)} 项）")
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
