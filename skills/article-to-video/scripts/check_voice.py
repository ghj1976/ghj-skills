# -*- coding: utf-8 -*-
"""量一量配音到底像不像选定的音色，避免“听不出来但观众觉得不对”。

检查六件事：
  1. 每段基频中位数是否落在参考音 ±8% 的区域内（默认；不是 ±18%——实测
     262Hz vs 参考 239Hz 只差 10%，但听感已经是“换了个人的开头”）；
  2. 段间基频极差 ≤18Hz（默认；超过就是章与章之间换人）；
  3. 每段与参考音的长时平均频谱（LTAS）相关 ≥0.90；
  4. 每段与参考音的 MFCC 说话人相似度 ≥0.985（同一个人，不看音区）；
  5. 语速：字/秒（含停顿）落在 4.0–7.5；同时打印静音占比。
  6. **段间语速一致**（v43）：每段 cps 相对全片中位偏离 >12% WARN / >18% FAIL。
     音色过关但某一段整体快一档，观众听到的是“突然加速”，f0/MFCC 完全不报。
     控制的是 cps，不是 atempo：各段自然语速本来就不同，atempo 允许不同，
     但成品 cps 必须落在同一条带里。**没有重配需求时，默认全片统一 TEMPO**；
     只为躲测量窗口（尾窗 f0 等）去改某段 atempo，不算“特殊情况”。

另外两件事（不达标只是警告，FAIL 仍由上面五条决定）：
  - 项目 TEMPO / TEMPO_MAP 里任何一段 <0.80：减速超过 20% 会明显改变音色，
    听起来“闷、拖、不像”；优先重生成更慢的段落，而不是继续慢放。
  - 传了 `--baseline <目录>`（上一版项目的 audio/）：打印与上一版 chunk_N.wav 的
    基频差与 MFCC 相似度。**MFCC ≥0.99 是硬门槛**；Δf0 只做参考（≤15Hz 为宜）——
    不同文稿的语调本来就会差 10–20Hz，用 MFCC 判“是不是同一个人”更稳。

用法：
  python check_voice.py                        # 默认参考 audio/prompt_ref.wav → voices/<VOICE>/
  python check_voice.py --baseline ../../work/soml/audio
  python check_voice.py --f0-tol 0.10 --spread 22     # 放宽（不推荐）
"""
import argparse
import os
import sys
from pathlib import Path

import numpy as np

from skill_common import (corr, cos, f0_median, f0_whole, load_script, load_wav,
                          ltas, mfcc_emb, report)

BASE = Path(__file__).resolve().parent
AUD = BASE / "audio"
script_data = load_script(BASE)

try:
    import project_config as _pc
except ImportError:
    _pc = None
_BACKEND = (os.environ.get("TTS_BACKEND")
            or (getattr(_pc, "TTS_BACKEND", None) if _pc else None)
            or "voxcpm").lower()
_QWEN = _BACKEND == "qwen"
VOICE = (os.environ.get("VOICE")
         or (getattr(_pc, "VOICE", None) if _pc else None)
         or ("qwen_vivian" if _QWEN else "q1"))


def tempo_warnings():
    try:
        import project_config as pc
    except ImportError:
        return []
    out = []
    t = getattr(pc, "TEMPO", None)
    if t is not None and t < 0.80:
        out.append(f"TEMPO={t}（减速超过 20%，音色会变闷）")
    for k, v in (getattr(pc, "TEMPO_MAP", None) or {}).items():
        if v < 0.80:
            out.append(f"TEMPO_MAP[{k}]={v}（减速超过 20%，音色会变闷）")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("ref", nargs="?", help="参考音频（默认 audio/prompt_ref.wav → voices/<VOICE>/prompt_ref.wav）")
    ap.add_argument("--baseline", default=None, help="上一版项目的 audio/ 目录，用来比“跟上一版像不像”")
    ap.add_argument("--f0-tol", type=float, default=0.16 if _QWEN else 0.08,
                    help="基频允许偏离参考的百分比（Vox 默认 0.08；Qwen 预置音色默认 0.16）")
    ap.add_argument("--spread", type=float, default=35.0 if _QWEN else 18.0,
                    help="段间基频极差上限 Hz（Vox 默认 18；Qwen 默认 35）")
    ap.add_argument("--mfcc-min", type=float, default=0.985, help="与参考的 MFCC 相似度下限（默认 0.985）")
    ap.add_argument("--cps-warn", type=float, default=0.12,
                    help="某段 cps 相对全片中位偏离超过多少报 WARN（默认 0.12）")
    ap.add_argument("--cps-fail", type=float, default=0.18,
                    help="某段 cps 相对全片中位偏离超过多少判 FAIL（默认 0.18）")
    ap.add_argument("--f0-window", type=float, default=0.0,
                    help="0 = 判据用整段 f0（v34 起的默认口径）；>0 = 只用前 N 秒（旧口径，仅对照）")
    a = ap.parse_args()

    def measure(p):
        """返回 (判据用的 f0, 前 20 秒的 f0, 时长, 逐窗曲线)。

        v34：判据改成整段。原因是前 20 秒会**系统性地藏住段内漂移**——
        本片 chunk_3 前 20 秒 242.8Hz（在带内），整段 271.0Hz，成片最后 26 秒 289Hz。
        两个门禁当时都 PASS，观众听到的却是"后面变尖了"。
        """
        all_f0, curve = f0_whole(p)
        f20, dur = f0_median(p)
        if a.f0_window > 0:
            fwb, _ = f0_median(p, a.f0_window)
            return fwb, f20, dur, curve
        return all_f0, f20, dur, curve

    ref = Path(a.ref) if a.ref else None
    if ref is None:
        local = AUD / "prompt_ref.wav"
        ref = local if local.exists() else BASE / "voices" / VOICE / "prompt_ref.wav"
    if not ref.exists():
        raise SystemExit(f"找不到参考音频：{ref}")
    ref_y, ref_sr = load_wav(ref)
    ref_l = ltas(ref_y, ref_sr)
    ref_f0, _f20, _, _c = measure(ref)
    ref_m = mfcc_emb(ref)
    print(f"参考音 {ref}  f0={ref_f0:.1f}Hz"
          f"（口径：{'整段' if a.f0_window <= 0 else f'前 {a.f0_window:g}s'}）")

    beats = script_data.flatten()
    chunks = sorted(AUD.glob("chunk_*.wav"))
    chunks = [c for c in chunks if not c.stem.endswith("_raw")]
    chunks = [c for c in chunks if not c.stem.startswith("_")]
    if not chunks:
        raise SystemExit("没有 audio/chunk_*.wav，先跑 tts_chunks.py")

    base_dir = Path(a.baseline) if a.baseline else None
    if base_dir and not base_dir.exists():
        raise SystemExit(f"--baseline 目录不存在：{base_dir}")

    rows, f0s, ok = [], [], True
    lo, hi = ref_f0 * (1 - a.f0_tol), ref_f0 * (1 + a.f0_tol)
    try:                      # 与 build_audio_cont 共用同一份分段
        from project_config import GROUPS as _G
    except ImportError:
        _G = None
    groups = _G or [(i * 2, min(i * 2 + 1, len(script_data.SCENES) - 1))
                    for i in range(len(chunks))]
    for i, c in enumerate(chunks):
        f0, f20, dur, curve = measure(c)
        drift = (max(curve) - min(curve)) if len(curve) > 1 else 0.0
        lo_s, hi_s = groups[i] if i < len(groups) else (i * 2, i * 2 + 1)
        n = sum(len(b["text"]) for b in beats if lo_s <= b["scene"] <= hi_s)
        cps = n / dur if dur else 0
        y, _sr = load_wav(c)
        r = corr(ltas(y, _sr), ref_l)
        sim = cos(ref_m, mfcc_emb(c))
        f0s.append(f0)

        bad, warn = [], []
        if not (4.0 <= cps <= 7.5):
            bad.append("语速")
        if r < 0.90:
            bad.append("音色")
        if sim < a.mfcc_min:
            bad.append("说话人")
        if not (lo <= f0 <= hi):
            bad.append("音区")
        if abs(f0 - f20) > 10.0:
            warn.append(f"整段 f0={f0:.1f} 与前 20 秒 f20={f20:.1f} 差 {f0 - f20:+.1f}Hz："
                        f"这一段音高在段内漂了，别拿前 20 秒的数字当结论")
        # 门槛 25 / 40 的来历：口播的章尾降调本身就能让 10 秒窗极差到 28–29Hz
        # （本片 chunk_1/2 实测），>40Hz 才是真的段内漂移（本片 chunk_3 45.8）。
        if drift > 40.0:
            bad.append("段内漂移")
        elif drift > 25.0:
            warn.append(f"段内 10s 窗极差 {drift:.1f}Hz（>25）：听一下后半截是不是变尖了")

        w = max(1, int(_sr * 0.02))
        nwin = len(y) // w
        db = 20 * np.log10(np.sqrt(np.mean(y[:nwin * w].reshape(nwin, w) ** 2, 1) + 1e-12))
        sil = float((db < -45).mean())

        line = (f"chunk {i}: {dur:6.2f}s  cps={cps:4.2f}  silence={sil:.0%}  "
                f"f0={f0:6.1f}Hz（前20s {f20:6.1f}）  段内极差={drift:5.1f}  "
                f"LTAS={r:.3f}  MFCC={sim:.3f}")
        if base_dir:
            b = base_dir / c.name
            if b.exists():
                bf0, _, _, _ = measure(b)
                bsim = cos(mfcc_emb(b), mfcc_emb(c))
                line += f"  | 上一版 f0={bf0:6.1f}Hz Δ={f0 - bf0:+5.1f}Hz 相似={bsim:.3f}"
                if bsim < 0.99:
                    bad.append("跟上一版不像")
                elif abs(f0 - bf0) > 15.0:
                    warn.append(f"chunk{i} 与上一版 f0 差 {f0 - bf0:+.1f}Hz（>15Hz，听一下是否换了语气）")
        line += f"  << FAIL: {'/'.join(bad)}" if bad else ("  << WARN" if warn else "  ok")
        print(line)
        for w in warn:
            print(f"      WARN {w}")
        if bad:
            ok = False
        rows.append((c.name, dur, cps, f0, r, sim))

    # ── v43：段间语速一致性 ────────────────────────────────────────────
    # 为什么单列：这条片子的音色三关全 PASS，观众却说“最后 10 秒突然加快”。
    # 原因是 chunk_4 的 atempo=1.0（其余段 0.92），结尾 7.0 字/秒；
    # check_sync 只拦单拍 >7.2，f0/MFCC 也都在带内，于是整段快一档没人报。
    cps_list = [r[2] for r in rows if r[2] > 0]
    film_cps = float(np.median(cps_list)) if cps_list else 0.0
    if film_cps:
        devs = [(abs(c - film_cps) / film_cps, r[0], c) for r in rows for c in [r[2]]
                if c > 0]
        worst = max(devs, key=lambda x: x[0])
        print(f"\n语速一致性：全片中位 {film_cps:.2f} 字/秒；"
              f"最慢 {min(cps_list):.2f} / 最快 {max(cps_list):.2f} "
              f"（偏离 {worst[1]} {worst[2]:.2f} 字/秒，{worst[0]:.0%}；"
              f"WARN >{a.cps_warn:.0%} / FAIL >{a.cps_fail:.0%}）")
        for dev, name, c in devs:
            if dev > a.cps_fail:
                ok = False
                print(f"  FAIL {name}：{c:.2f} 字/秒，比全片中位 {film_cps:.2f} "
                      f"偏 {c - film_cps:+.2f}（{dev:.0%}）——这一章整体快/慢一档，"
                      f"观众会听成“突然加速”或“突然拖住”。"
                      f"先检查各段 atempo 是否统一，再考虑重配该段；"
                      f"只为躲 f0 尾窗去改 atempo 不算理由")
            elif dev > a.cps_warn:
                print(f"  WARN {name}：{c:.2f} 字/秒，比全片中位 {film_cps:.2f} "
                      f"偏 {c - film_cps:+.2f}（{dev:.0%}）；听一遍这一段和相邻章")

    # atempo 本身只做参考：各段自然语速不同，允许逐段微调；但“默认统一”要能看出来。
    try:
        import project_config as _pc
        _tmap = getattr(_pc, "TEMPO_MAP", None) or {}
        _tvals = [float(v) for v in _tmap.values()]
        if len(_tvals) >= 2 and max(_tvals) - min(_tvals) > 0.05:
            print(f"  WARN 各段 atempo 不一致（{min(_tvals):.2f}–{max(_tvals):.2f}）："
                  f"默认全片统一 TEMPO；只有重配后校正音色且 cps 仍在带内才逐段改")
    except Exception:
        pass

    spread = max(f0s) - min(f0s)
    print(f"参考音区 {lo:.0f}–{hi:.0f}Hz（±{a.f0_tol:.0%}）；段间基频极差 {spread:.1f}Hz（阈值 ≤{a.spread:.0f}）")
    if spread > a.spread:
        ok = False
    for w in tempo_warnings():
        print(f"WARN  {w}：优先 regen_chunk2.py 换种子/重写句子，别继续 atempo")
    return report([], ok=ok)


if __name__ == "__main__":
    sys.exit(main())
