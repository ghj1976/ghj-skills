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

v39：候选落盘同时在 audio/cand/manifest.json 记录文本 sha1；voice_plan.py 只使用
与当前 chunk 文本一致的候选，避免文案改过以后把旧 take 当成新候选。
接缝打分与 check_voice_joint 对齐：2.5s 低但 6s 上下文 ≥0.975 不按换人重罚。
每个候选打印 rtf；超过 --max-rtf（v50 起默认 5，0=关）就选完当前候选后停下，别烧完整张种子表。

v48：--stop-on-ok（默认关）+ --ok-tol 6。候选一进目标窗口 6Hz、漂移/接缝合格就停，
不必把 20/24/26 整张种子表跑完；漂移 40–50 的候选先 tempo_sweep 再决定补不补。

v50：--stop-on-pass（默认关，需配 --post）。候选同时满足参考 ±8%、与现有成品段的
全片极差 ≤18Hz、段内 10s 极差 ≤40Hz、LTAS ≥0.90、接缝 2.5s/6s 规则时，立即选它写
chunk_<i>_raw.wav 并停该段后续种子。--max-rtf 默认 10→5：实测 1.3x 与 8x 会跳变，
8x 漏过 10x 会白烧整批种子；干净环境 1.2–2x，5x 留 2.5 倍余量。
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import time

import librosa
import numpy as np
import soundfile as sf
import torch

from voxcpm import VoxCPM

import tts_chunks as base
from ffmpeg_path import ffmpeg
from skill_common import corr, f0_first, f0_windows, ltas, load_wav

CONTEXT_SEC = 6.0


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


def candidate_ok(f, tgt, drift, seam, seam6, ok_tol, max_drift):
    """--stop-on-ok 的唯一判据：目标窗口内、漂移合格、接缝也合格。"""
    seam_ok = (seam is None or seam >= 0.95
               or (seam6 is not None and seam6 >= 0.975))
    return abs(f - tgt) <= ok_tol and drift <= max_drift and seam_ok


def pass_ok(f, ref_f0, drift, ltas_val, seam, seam6, other_f0s,
            ref_tol=0.08, max_spread=18.0, max_drift=40.0, min_ltas=0.90):
    """--stop-on-pass 的唯一判据：候选直接过成片音色硬门槛，不等整批跑完。

    other_f0s 是已经存在的成品段 chunk_*.wav 整段 f0（不含当前段）；候选要和它们
    同处一条全片带内。缺读数（NaN/空）不阻塞单段项目；任何一项不达标就继续抽。
    """
    if not all(np.isfinite(x) for x in (f, ref_f0, drift, ltas_val)):
        return False
    if ref_f0 <= 0 or abs(f - ref_f0) / ref_f0 > ref_tol + 1e-9:
        return False
    if drift > max_drift or ltas_val < min_ltas - 1e-9:
        return False
    seam_ok = (seam is None or seam >= 0.95
               or (seam6 is not None and seam6 >= 0.975))
    if not seam_ok:
        return False
    vals = [float(v) for v in other_f0s if np.isfinite(v)]
    vals.append(float(f))
    return max(vals) - min(vals) <= max_spread + 1e-9


def seam_cos(a, sa, b, sb, sec=2.5):
    """上一段尾 sec 秒 vs 这一段头 sec 秒的 MFCC 余弦（和 check_voice_joint 同一套）。"""
    from skill_common import cos as jcos, mfcc_emb_audio as jemb
    n = int(sec * sa)
    m = int(sec * sb)
    try:
        return jcos(jemb(a[-n:], sa), jemb(b[:m], sb))
    except Exception:
        return None


def record_candidate(cand_dir, gi, seed):
    """写/更新候选 manifest：voice_plan 靠 text_sha1 认出“这条候选属于当前文案”。"""
    mp = cand_dir / "manifest.json"
    try:
        manifest = json.loads(mp.read_text(encoding="utf-8"))
    except Exception:
        manifest = {}
    manifest[f"chunk_{gi}_seed{seed}"] = {
        "chunk": gi,
        "seed": seed,
        "text_sha1": hashlib.sha1(base.chunk_text(gi).encode("utf-8")).hexdigest(),
        "created": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    mp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
                  encoding="utf-8")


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
    ap.add_argument("--stop-on-ok", action="store_true",
                    help="一出现目标窗口内且漂移/接缝合格的候选就停（省后续 seed 的生成时间；默认关）")
    ap.add_argument("--ok-tol", type=float, default=6.0,
                    help="--stop-on-ok 的 f0 目标窗口（默认 ±6Hz；别设成 1–2Hz，否则又变成追单点）")
    ap.add_argument("--stop-on-pass", action="store_true",
                    help="候选直接过成片音色硬门槛（参考 ±8%%、全片极差 ≤18Hz、漂移 ≤40Hz、"
                         "LTAS ≥0.90、接缝）就写 chunk_<i>_raw.wav 并停本段后续 seed；"
                         "默认关，需配 --post（v50）")
    ap.add_argument("--max-rtf", type=float,
                    default=float(os.environ.get("VOX_MAX_RTF", "5")),
                    help="单个候选 生成耗时/音频时长 的上限倍率（v50 起默认 5；0=不限制）")
    ap.add_argument("--max-neighbor-delta", type=float, default=10.0,
                    help="候选与**相邻成品段**（chunk_{i-1}/chunk_{i+1}）整段 f0 的允许差（v68，默认 10Hz，"
                         "与 check_voice_joint 的 ±10Hz 红线同源）；超了重罚且不许 --stop-on-ok 提前收")
    a = ap.parse_args()
    if a.stop_on_pass and not a.post:
        ap.error("--stop-on-pass 需要配 --post：否则量不到成品漂移和接缝读数")

    ref, rsr = load_wav(base.PROMPT)
    ref_f0 = f0_first(ref, rsr)
    ref_c = float(np.mean(librosa.feature.spectral_centroid(y=ref, sr=rsr)))
    ref_l = ltas(ref, rsr)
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
                tgt, _ = f0_windows(*load_wav(prev_file))
                print(f"  chunk{gi}: --target auto → 贴上一段 {prev_file.name} 的 f0={tgt:.1f}", flush=True)
            else:
                print(f"  chunk{gi}: --target auto 但 {prev_file.name} 不存在，退回参考音 {tgt:.1f}",
                      flush=True)
        other_f0s = []
        if a.stop_on_pass:
            for j in range(n_groups):
                if j == gi:
                    continue
                pf = base.AUD / f"chunk_{j}.wav"
                if not pf.exists():
                    continue
                try:
                    pf0, _ = f0_windows(*load_wav(pf), min_tail=1.0)
                    if np.isfinite(pf0):
                        other_f0s.append(float(pf0))
                except Exception:
                    pass
        prev_y = None
        if prev_file.exists():
            prev_y, prev_sr = sf.read(str(prev_file), dtype="float32")
            if prev_y.ndim > 1:
                prev_y = prev_y.mean(1)
        # v68：把"相邻成品段"的 f0 也量出来。此前 pick 只按 score（≈|f-tgt|）挑，
        # 当一批种子全都不在目标窗口时，会挑一个离目标/离邻段都很远的（实测被挑中 237.4Hz，
        # 与 ±10Hz 红线差 16Hz），clean 后直接 check_voice_joint FAIL，白烧一轮。
        neigh = []
        for j in (gi - 1, gi + 1):
            if j < 0 or j >= n_groups:
                continue
            nf = base.AUD / f"chunk_{j}.wav"
            if nf.exists():
                try:
                    v, _ = f0_windows(*load_wav(nf), min_tail=1.0)
                    if np.isfinite(v):
                        neigh.append((j, float(v)))
                except Exception:
                    pass
        if neigh:
            print("  相邻成品段 f0：" + "  ".join(f"chunk_{j}={v:.1f}" for j, v in neigh), flush=True)
        text = base.chunk_text(gi)
        cands = []
        pass_pick = None
        slow = False
        for seed in [int(x) for x in a.seeds.split(",")]:
            t0 = time.time()
            torch.manual_seed(seed)
            o, _, _ = model.tts_model.generate_with_prompt_cache(
                target_text=text, prompt_cache=cache,
                cfg_value=base.CFG, inference_timesteps=base.STEPS)
            y = o.detach().float().cpu().numpy().squeeze()
            gen = time.time() - t0
            dur = len(y) / 48000
            rtf = gen / max(dur, 1e-6)
            f = f0_first(y, 48000)
            c = float(np.mean(librosa.feature.spectral_centroid(y=y, sr=48000)))
            lc = corr(ltas(y, 48000), ref_l)
            drift, seam, seam6 = 0.0, None, None
            if a.post:
                yp = post_process(y, 48000, gi)
                fp, curve = f0_windows(yp, 48000)
                f = fp if fp == fp else f
                drift = (max(curve) - min(curve)) if len(curve) > 1 else 0.0
                if prev_y is not None:
                    seam = seam_cos(prev_y, prev_sr, yp, 48000)
                    seam6 = seam_cos(prev_y, prev_sr, yp, 48000, CONTEXT_SEC)
            score = abs(f - tgt) - 30 * (min(lc, 0.98) - 0.98)
            if drift > a.max_drift:
                score += 10.0 + (drift - a.max_drift) * 0.5      # 段内漂了：重罚
            # v39：与 check_voice_joint 的 6s 兜底对齐。只有 2.5s 和 6s 都低才重罚；
            # 2.5s 低但 6s ≥0.975（句尾/句首内容边界）不逼着换种子。
            if seam is not None and seam < 0.95 and (seam6 is None or seam6 < 0.975):
                score += 10.0 + (0.95 - seam) * 300
            elif seam is not None and seam < 0.965 and (seam6 is not None and seam6 < 0.975):
                score += (0.965 - seam) * 80
            nviol = sum(max(0.0, abs(f - nf) - a.max_neighbor_delta) for _, nf in neigh)
            if nviol > 0:
                score += 20.0 + nviol * 3.0          # v68：会把相邻接缝顶过 ±10Hz 的种子重罚
            if a.target_centroid is not None:
                score += abs(c - a.target_centroid) / 120.0
            print(f"  chunk{gi} seed={seed:2d} f0={f:6.1f} centroid={c:5.0f} "
                  f"ltas={lc:.3f} 段内极差={drift:5.1f} rtf={rtf:.1f}x"
                  + (f" 接缝2.5s={seam:.3f}" if seam is not None else "")
                  + (f" 接缝6s={seam6:.3f}" if seam6 is not None else "")
                  + f" score={score:6.2f}"
                  + (f" 邻段超差={nviol:.1f}" if nviol > 0 else ""), flush=True)
            if not a.no_save:
                sf.write(str(cand_dir / f"chunk_{gi}_seed{seed}.wav"), y, 48000, subtype="PCM_16")
                record_candidate(cand_dir, gi, seed)
            cands.append((score, seed, y, f, c, lc))
            stop_now = False
            if a.stop_on_pass and pass_ok(f, ref_f0, drift, lc, seam, seam6, other_f0s):
                pass_pick = cands[-1]
                print(f"  << STOP-PASS：seed={seed} 过成片硬门槛（参考 {ref_f0:.1f}Hz ±8%，"
                      f"与现有 {len(other_f0s)} 段全片极差 ≤18Hz、漂移 {drift:.1f} ≤40Hz、"
                      f"LTAS {lc:.3f} ≥0.90、接缝通过）；选它并停本段后续 seed。", flush=True)
                stop_now = True
            if a.stop_on_ok and candidate_ok(f, tgt, drift, seam, seam6, a.ok_tol, a.max_drift) and nviol == 0:
                print(f"  << STOP-OK：seed={seed} 已在目标 {tgt:.1f}±{a.ok_tol:.1f}Hz 窗口内，"
                      f"漂移={drift:.1f}、接缝通过；不再烧后续 seed。"
                      f"若全局极差还差一点，再对这段跑 tempo_sweep.py。", flush=True)
                stop_now = True
            if a.max_rtf and rtf > a.max_rtf:
                slow = True
                print(f"  << STOP：候选 RTF {rtf:.1f}x > {a.max_rtf:.1f}x（生成速度异常）。"
                      f"本段只保留已出的候选，不再继续后面的种子；修好环境后再跑。"
                      f"要放宽用 --max-rtf {rtf * 1.2:.0f}，关闭用 --max-rtf 0。", flush=True)
                stop_now = True
            if stop_now:
                break
        if pass_pick is not None:
            best = pass_pick
        else:
            # v68：没有候选落在目标窗口时，不能只按 score 选——score 里 drift/接缝的罚分
            # 量级不一（实测 10.6 分那粒比 15 分的更差：离目标 10Hz、离邻段 16Hz）。
            # 先保证"不破坏相邻接缝"，再保证"离目标尽量近"，最后才看 score。
            def _pick_key(it):
                _sc, _seed, _y, _f, _c, _lc = it
                over = max(0.0, abs(_f - tgt) - a.ok_tol)
                nv = sum(max(0.0, abs(_f - nf) - a.max_neighbor_delta) for _, nf in neigh)
                return (nv > 0, over > 0, nv * 3.0 + over * 2.0 + _sc * 0.2)
            best = min(cands, key=_pick_key) if cands else None
            if best is not None:
                _b = best
                if abs(_b[3] - tgt) > a.ok_tol:
                    print(f"  << 注意：没有候选落在目标 {tgt:.1f}±{a.ok_tol:.1f}Hz 窗口内，"
                          f"按「邻段不超差 → 离目标最近」选了 seed={_b[1]}(f0={_b[3]:.1f})；"
                          f"clean 后请先跑 check_voice_joint 再决定是否换文本/tempo。", flush=True)
        if best is None:
            print("  << 没有任何候选可用（模型没出音频或全部失败），本段跳过。", flush=True)
            continue
        _, seed, y, f, c, lc = best
        out = base.AUD / f"chunk_{gi}_raw.wav"
        sf.write(str(out), y, 48000, subtype="PCM_16")
        print(f"chunk{gi}: seed={seed} f0={f:.1f} centroid={c:.0f} ltas={lc:.3f} -> {out.name}",
              flush=True)
        if slow:
            return 2

    print("下一步：clean_audio.py（可配 TEMPO_MAP）→ check_voice.py --baseline <上一版/audio>")
    return 0


if __name__ == "__main__":
    sys.exit(main())
