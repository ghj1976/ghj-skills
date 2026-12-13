# -*- coding: utf-8 -*-
"""按种子重生成长段，挑“最像参考音”的一次（音色漂移的主力工具）。

为什么需要：同一 prompt cache、同一文本，换 seed 生成 4 次，基频能差 15–25Hz、
频谱亮度能差 500Hz。实测一条片子的 4 段拿到 262/251/250/239Hz，第一段听着
就是“换了个人”；换种子挑到 240/237/246/240 之后才和参考音一致。

和 regen_chunk.py 的区别：
  - 目标基频默认取参考音实测值（不再写死 243Hz）；
  - 候选全部落盘到 audio/cand/，方便事后人工对比；
  - 打分只看“像不像参考”：|f0-目标| + 频谱项；谱心默认不参与（它随文本内容
    变化很大，同一段不同文本能差 800Hz，拿它当目标容易挑到错误的音色）。

用法：
  python regen_chunk2.py                      # 4 段 × seed 20–23
  python regen_chunk2.py --chunks 0 --seeds 20,21,22,23,24
  python regen_chunk2.py --target-f0 239 --target-centroid 3300   # 谱心确实要管时才用

生成结果写 audio/chunk_<i>_raw.wav（未做 atempo），之后照常跑
clean_audio.py（可用 TEMPO_MAP 逐段调速）/ check_voice.py。
"""
import argparse
import subprocess
import sys

import librosa
import numpy as np
import soundfile as sf
import torch

from voxcpm import VoxCPM

import tts_chunks as base
from ffmpeg_path import ffmpeg


def feats(y, sr):
    y = y.astype("float32")
    f = librosa.pyin(y[:min(len(y), sr * 20)], fmin=60, fmax=400,
                     sr=sr, frame_length=2048)[0]
    f = f[~np.isnan(f)]
    c = float(np.mean(librosa.feature.spectral_centroid(y=y, sr=sr)))
    S = np.abs(librosa.stft(y, n_fft=2048, hop_length=512)) ** 2
    fr = librosa.fft_frequencies(sr=sr, n_fft=2048)
    m = (fr >= 80) & (fr <= 7500)
    s = S[m].mean(1)
    s = s / (s.sum() + 1e-12)
    b = np.floor(np.log2(fr[m]) * 3).astype(int)
    o = np.array([s[b == k].mean() for k in np.unique(b)])
    return (float(np.median(f)) if len(f) else float("nan")), c, o / o.sum()


def ltas_corr(a, b):
    n = min(len(a), len(b))
    return float(np.corrcoef(np.log(a[:n] + 1e-12), np.log(b[:n] + 1e-12))[0, 1])


# ---------------------------------------------------------------- v34：量「处理后」的整段
def tempo_for(gi):
    """clean_audio.py 会用的那一个 atempo（TEMPO_MAP 优先，其次 TEMPO，最后 voice.json）。"""
    try:
        import project_config as pc
        tmap = getattr(pc, "TEMPO_MAP", None) or {}
        if f"chunk_{gi}" in tmap:
            return float(tmap[f"chunk_{gi}"])
        t = getattr(pc, "TEMPO", None)
        if t:
            return float(t)
    except ImportError:
        pass
    return float(base.TEMPO)


def post_process(y, sr, gi):
    """候选先跑一遍成品链路：atempo → 裁首尾静音 → 压长停顿（和 clean_audio 同一套函数）。

    为什么必须这么量：`--post` 之前，候选的 f0 是 raw 前 20 秒；成品是 atempo 之后前 20 秒，
    两者覆盖的**文字不是同一段**。实测同一 take raw 251.4Hz → 成品 235.9Hz（差 15.5Hz），
    raw 上挑出来的"最像参考音"的种子，到成品里反倒离上一段最远。
    """
    import clean_audio as ca
    t = tempo_for(gi)
    work = y
    if abs(t - 1.0) > 1e-3:
        tmp_in = base.AUD / "_regen_in.wav"
        tmp_out = base.AUD / "_regen_tmp.wav"
        sf.write(str(tmp_in), y, sr, subtype="PCM_16")
        subprocess.run([ffmpeg(), "-y", "-hide_banner", "-loglevel", "error", "-i", str(tmp_in),
                        "-filter:a", f"atempo={t}", "-ar", str(ca.SR), "-ac", "1", str(tmp_out)],
                       check=True)
        work, sr = sf.read(str(tmp_out), dtype="float32")
        tmp_in.unlink(missing_ok=True)
        tmp_out.unlink(missing_ok=True)
        if work.ndim > 1:
            work = work.mean(1)
    a0, b0 = ca.speech_edges(work)
    work, _n = ca.squash_pauses(work[a0:b0], 0.55, 0.45)
    return work


def f0_curve(y, sr, win=10.0):
    """10 秒窗逐段 pyin 中位 → (整段中位, 逐窗曲线)。"""
    n = max(1, int(win * sr))
    vals = []
    for a in range(0, len(y), n):
        seg = y[a:a + n]
        if len(seg) < sr // 2:
            continue
        f = librosa.pyin(seg, fmin=60, fmax=400, sr=sr, frame_length=2048)[0]
        f = f[~np.isnan(f)]
        if len(f):
            vals.append(float(np.median(f)))
    return (float(np.median(vals)) if vals else float("nan")), vals


def f0_whole(path):
    y, sr = sf.read(str(path), dtype="float32")
    if y.ndim > 1:
        y = y.mean(1)
    f, _ = f0_curve(y, sr)
    return f


def seam_cos(a, sa, b, sb, sec=2.5):
    """上一段尾 sec 秒 vs 这一段头 sec 秒的 MFCC 余弦（和 check_voice_joint 同一套）。"""
    from check_voice_joint import cos as jcos, mfcc_emb as jemb
    n = int(sec * sa)
    m = int(sec * sb)
    try:
        return jcos(jemb(a[-n:], sa), jemb(b[:m], sb))
    except Exception:
        return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--chunks", default=",".join(str(i) for i in range(8)))
    ap.add_argument("--seeds", default="20,21,22,23")
    ap.add_argument("--target-f0", type=float, default=None,
                    help="目标基频；默认用参考音实测值")
    ap.add_argument("--target-centroid", type=float, default=None,
                    help="目标谱心（默认不参与打分：它随文本变化太大）")
    ap.add_argument("--target", default=None,
                    help="auto = 贴「上一段成品的整段 f0」（v34 新增，推荐）；"
                         "也可以直接给数字。不给就用 --target-f0 / 参考音")
    ap.add_argument("--post", action="store_true",
                    help="候选先跑一遍 atempo+裁首尾+压停顿再量 f0/漂移（v34，推荐）："
                         "raw 的前 20 秒与成品的前 20 秒覆盖的不是同一段文字，"
                         "实测能差 15Hz，只看 raw 会挑错种子")
    ap.add_argument("--max-drift", type=float, default=30.0,
                    help="候选段内 10s 窗极差超过它就重罚（默认 30Hz）")
    ap.add_argument("--no-save", action="store_true", help="不把候选落盘到 audio/cand/")
    a = ap.parse_args()

    ref, rsr = sf.read(base.PROMPT, dtype="float32")
    ref_f0, ref_c, ref_l = feats(ref, rsr)
    target_f0 = a.target_f0 if a.target_f0 is not None else ref_f0
    if a.target and a.target != "auto":
        target_f0 = float(a.target)
    print(f"参考音 f0={ref_f0:.1f} centroid={ref_c:.0f}  目标 f0={target_f0:.1f}"
          + ("（--post：量处理后的整段）" if a.post else ""), flush=True)

    n_groups = len(base.GROUPS)
    chunks = [int(x) for x in a.chunks.split(",") if int(x) < n_groups]
    cand_dir = base.AUD / "cand"
    if not a.no_save:
        cand_dir.mkdir(exist_ok=True)

    model = VoxCPM.from_pretrained(base.MODEL, load_denoiser=False, optimize=False, device="cuda")
    cache = model.tts_model.build_prompt_cache(
        prompt_text=base.PROMPT_TEXT, prompt_wav_path=base.PROMPT,
        reference_wav_path=base.REFERENCE)
    print("model ready", flush=True)

    for gi in chunks:
        # 「贴上一段」：目标改成上一段**成品**的实测整段 f0（v27/规则 87），
        # 而不是「离参考音最近」——观众听的是"跟上一段差多少"。
        tgt = target_f0
        prev_file = base.AUD / f"chunk_{gi - 1}.wav"
        if a.target == "auto":
            if prev_file.exists():
                tgt = f0_whole(prev_file)
                print(f"  chunk{gi}: --target auto → 贴上一段 {prev_file.name} 的 f0={tgt:.1f}", flush=True)
            else:
                print(f"  chunk{gi}: --target auto 但 {prev_file.name} 不存在，退回参考音 {tgt:.1f}",
                      flush=True)
        prev_y = None
        if prev_file.exists():
            prev_y, prev_sr = sf.read(str(prev_file), dtype="float32")
            if prev_y.ndim > 1:
                prev_y = prev_y.mean(1)
        text = base.chunk_text(gi)
        cands = []
        for seed in [int(x) for x in a.seeds.split(",")]:
            torch.manual_seed(seed)
            o, _, _ = model.tts_model.generate_with_prompt_cache(
                target_text=text, prompt_cache=cache,
                cfg_value=base.CFG, inference_timesteps=base.STEPS)
            y = o.detach().float().cpu().numpy().squeeze()
            f, c, L = feats(y, 48000)
            lc = ltas_corr(L, ref_l)
            drift, seam = 0.0, None
            if a.post:
                yp = post_process(y, 48000, gi)
                fp, curve = f0_curve(yp, 48000)
                f = fp if fp == fp else f
                drift = (max(curve) - min(curve)) if len(curve) > 1 else 0.0
                if prev_y is not None:
                    seam = seam_cos(prev_y, prev_sr, yp, 48000)
            score = abs(f - tgt) - 30 * (min(lc, 0.98) - 0.98)
            if drift > a.max_drift:
                score += 10.0 + (drift - a.max_drift) * 0.5      # 段内漂了：重罚
            if seam is not None and seam < 0.965:
                score += (0.965 - seam) * 200                     # 接缝像另一个人：重罚
            if a.target_centroid is not None:
                score += abs(c - a.target_centroid) / 120.0
            print(f"  chunk{gi} seed={seed:2d} f0={f:6.1f} centroid={c:5.0f} "
                  f"ltas={lc:.3f} 段内极差={drift:5.1f}"
                  + (f" 接缝余弦={seam:.3f}" if seam is not None else "")
                  + f" score={score:6.2f}", flush=True)
            if not a.no_save:
                sf.write(str(cand_dir / f"chunk_{gi}_seed{seed}.wav"), y, 48000, subtype="PCM_16")
            cands.append((score, seed, y, f, c, lc))
        best = min(cands, key=lambda x: x[0])
        _, seed, y, f, c, lc = best
        out = base.AUD / f"chunk_{gi}_raw.wav"
        sf.write(str(out), y, 48000, subtype="PCM_16")
        print(f"chunk{gi}: seed={seed} f0={f:.1f} centroid={c:.0f} ltas={lc:.3f} -> {out.name}",
              flush=True)

    print("下一步：clean_audio.py（可配 TEMPO_MAP）→ check_voice.py --baseline <上一版/audio>")
    return 0


if __name__ == "__main__":
    sys.exit(main())
