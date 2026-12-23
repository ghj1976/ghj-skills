# -*- coding: utf-8 -*-
"""保留共振峰的小幅音高微调：几 Hz 的残差，不再为它重配整段（v56）。

为什么单做一个工具：
  VoxCPM2 生成后常有 3–10Hz 的段间 f0 残差。整段重配要 4–5 分钟且结果仍随 seed
  抽签；而普通 rubberband 变调会把共振峰一起推高/压低（频谱质心实测 +108Hz），
  观众会听成“发尖/发闷”。本工具用 `formant=preserved` 只改基频、保留声道共振峰，
  把残差拉回目标，不重新生成、不改时长。

硬边界（不满足就拒绝，不要硬拉）：
  · 只修 ±4% 以内（`--max-shift`）的残差；超过就回去重配 seed / 扫 atempo；
  · 不改变音频时长（rubberband pitch 保持 tempo=1.0）；
  · 改完 MFCC 与原来余弦 ≥0.99、频谱质心变化 ≤60Hz，否则撤销；
  · 它是**最后一道小修**，不是音色门禁的替代品；改完仍要跑 check_voice /
    check_voice_joint / check_voice_drift，并重新 align_asr2 + build_audio_cont。

顺序：clean_audio → 音色初检 →（只在有小残差时）pitch_tune → 三关 → ASR → 重建。
不要对 raw 用本工具；它操作的是已经 clean 过的 audio/chunk_*.wav。重跑 clean_audio
会把这里的结果覆盖回 raw，所以若必须重跑 clean_audio，之后要再跑一次本工具。

用法：
  python pitch_tune.py --chunks 4 --target 232
  python pitch_tune.py --chunks 2,4 --targets 2=235,4=232 --max-shift 0.04
  python pitch_tune.py --chunks 3 --targets 3=235 --dry-run   # 只看偏移量
"""
import argparse
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
from ffmpeg_path import ffmpeg  # noqa: E402
from skill_common import cos, f0_windows, load_wav, mfcc_emb_audio  # noqa: E402


def _centroid(y, sr):
    import librosa
    return float(np.mean(librosa.feature.spectral_centroid(y=y.astype("float32"), sr=sr)))


def _measure(path):
    y, sr = load_wav(path)
    f0, curve = f0_windows(y, sr, 10.0, min_tail=1.0)
    drift = (max(curve) - min(curve)) if len(curve) > 1 else 0.0
    return y, sr, float(f0), float(drift)


def _shift(src, dst, factor):
    subprocess.run(
        [ffmpeg(), "-y", "-hide_banner", "-loglevel", "error", "-i", str(src),
         "-filter:a",
         f"rubberband=pitch={factor:.6f}:tempo=1.0:formant=preserved:pitchq=quality",
         "-ar", "48000", "-ac", "1", str(dst)],
        check=True)


def main():
    ap = argparse.ArgumentParser(description="保留共振峰的 ±4% 音高微调（v56，不是门禁）")
    ap.add_argument("--chunks", default="all", help="逗号分隔的段号，或 all")
    ap.add_argument("--target", type=float, default=None, help="所有指定段的目标 f0")
    ap.add_argument("--targets", default=None,
                    help="按段覆盖目标，如 2=235,4=232（与 --target 至少给一个）")
    ap.add_argument("--max-shift", type=float, default=0.04,
                    help="允许的最大音高偏移（比例，默认 0.04 = ±4%%）")
    ap.add_argument("--audio-dir", default=str(BASE / "audio"))
    ap.add_argument("--backup-dir", default=None,
                    help="原文件备份目录，默认 <audio-dir>/_pitch_backup/")
    ap.add_argument("--dry-run", action="store_true", help="只量，不写回")
    ap.add_argument("--json", default=str(BASE / "out" / "pitch_tune.json"))
    a = ap.parse_args()

    if a.target is None and not a.targets:
        ap.error("必须给 --target 或 --targets")
    tmap = {}
    if a.targets:
        for item in a.targets.split(","):
            if "=" not in item:
                ap.error(f"--targets 每项要写成 chunk=Hz：{item}")
            k, v = item.split("=", 1)
            tmap[int(k)] = float(v)
    aud = Path(a.audio_dir)
    if a.chunks == "all":
        files = sorted(p for p in aud.glob("chunk_*.wav")
                       if not p.stem.endswith("_raw") and not p.stem.startswith("_"))
        chunks = [int(p.stem.split("_")[-1]) for p in files]
    else:
        chunks = [int(x) for x in a.chunks.split(",") if x.strip()]
    if a.target is not None:
        for k in chunks:
            tmap.setdefault(k, a.target)

    backup_dir = Path(a.backup_dir) if a.backup_dir else aud / "_pitch_backup"
    tmp = aud / "_pitch_tune_tmp.wav"
    results = []
    failed = False
    for gi in chunks:
        target = tmap.get(gi)
        src = aud / f"chunk_{gi}.wav"
        if target is None:
            print(f"chunk_{gi}: 没有目标 f0，跳过", flush=True)
            continue
        if not src.exists():
            print(f"chunk_{gi}: 没有 {src.name}，跳过", flush=True)
            failed = True
            continue
        y, sr, f0, _drift = _measure(src)
        cen0 = _centroid(y, sr)
        need = target / f0 if np.isfinite(f0) and f0 > 0 else 1.0
        print(f"chunk_{gi}: f0={f0:.1f} -> 目标 {target:.1f}（需 {need:.4f}x）  "
              f"漂移={_drift:.1f}  质心={cen0:.0f}Hz", flush=True)
        if abs(need - 1.0) > a.max_shift + 1e-9:
            print(f"  << 拒绝：需要 {100 * (need - 1):+.1f}% > 上限 "
                  f"{100 * a.max_shift:.0f}%；回去重配 seed / 扫 atempo。", flush=True)
            failed = True
            continue
        if abs(need - 1.0) < 0.001:
            print("  << 已在目标内，跳过", flush=True)
            continue

        # 一次不够就迭代；总是从当前原文件出发，避免叠加处理。
        factor = need
        final = None
        used_factor = factor
        for it in range(3):
            if abs(factor - 1.0) > a.max_shift + 1e-9:
                break
            _shift(src, tmp, factor)
            used_factor = factor
            ny, nsr, nf0, ndrift = _measure(tmp)
            if abs(nf0 - target) <= 1.5:
                final = (tmp, used_factor, nf0, ndrift, ny, nsr)
                break
            # 下一次的累计系数 = 上次系数 * 目标/新读数
            factor = factor * (target / nf0) if np.isfinite(nf0) and nf0 > 0 else factor
        if final is None:
            # 最后一次可能只差 1.5–3Hz，接受；否则失败。
            if tmp.exists():
                ny, nsr, nf0, ndrift = _measure(tmp)
                if np.isfinite(nf0) and abs(nf0 - target) <= 3.0:
                    final = (tmp, used_factor, nf0, ndrift, ny, nsr)
        if final is None:
            print("  << 失败：3 次迭代后仍落不到目标；不改文件。", flush=True)
            tmp.unlink(missing_ok=True)
            failed = True
            continue

        _tmp, factor, nf0, ndrift, ny, nsr = final
        # 保真护栏：MFCC 像不像自己、频谱质心有没有被整体推走。
        m0 = mfcc_emb_audio(y, sr)
        m1 = mfcc_emb_audio(ny, nsr)
        mcos = cos(m0, m1)
        cen1 = _centroid(ny, nsr)
        dcen = cen1 - cen0
        ddur = len(ny) / nsr - len(y) / sr
        print(f"  -> f0={nf0:.1f}  偏移={100 * (factor - 1):+.2f}%  漂移={ndrift:.1f}  "
              f"MFCC余弦={mcos:.4f}  质心Δ={dcen:+.0f}Hz  时长Δ={ddur:+.3f}s", flush=True)
        guard_ok = (mcos >= 0.99 and abs(dcen) <= 60.0 and abs(ddur) <= 0.15)
        if not guard_ok:
            print("  << 拒绝：保真护栏未过（MFCC≥0.99 / 质心Δ≤60Hz / 时长Δ≤0.15s）；不改文件。",
                  flush=True)
            tmp.unlink(missing_ok=True)
            failed = True
            continue
        if a.dry_run:
            print("  << dry-run：未写回", flush=True)
            tmp.unlink(missing_ok=True)
            results.append({"chunk": gi, "old_f0": round(f0, 1), "new_f0": round(nf0, 1),
                            "target": target, "factor": round(factor, 5),
                            "mfcc_cos": round(mcos, 4), "centroid_delta": round(dcen, 1),
                            "dry_run": True})
            continue

        backup_dir.mkdir(parents=True, exist_ok=True)
        bak = backup_dir / f"chunk_{gi}_{time.strftime('%Y%m%d_%H%M%S')}.wav"
        shutil.copy2(src, bak)
        shutil.move(str(tmp), str(src))
        print(f"  << 已写回；原文件备份 {bak}", flush=True)
        results.append({"chunk": gi, "old_f0": round(f0, 1), "new_f0": round(nf0, 1),
                        "target": target, "factor": round(factor, 5),
                        "mfcc_cos": round(mcos, 4), "centroid_delta": round(dcen, 1),
                        "backup": str(bak), "dry_run": False})

    tmp.unlink(missing_ok=True)
    if results:
        jp = Path(a.json)
        jp.parent.mkdir(parents=True, exist_ok=True)
        jp.write_text(json.dumps({"created": time.strftime("%Y-%m-%dT%H:%M:%S"),
                                  "items": results}, ensure_ascii=False, indent=2) + "\n",
                      encoding="utf-8")
        print(f"结果 -> {jp}")
    if not a.dry_run and results:
        print("下一步：check_voice.py && check_voice_joint.py && check_voice_drift.py --chunks"
              " → align_asr2.py → build_audio_cont.py → check_all --phase pre_render")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
