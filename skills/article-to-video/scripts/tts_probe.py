# -*- coding: utf-8 -*-
"""短样音色预筛：整段重配之前，先用每段开头约 10 秒筛种子。

为什么需要（v56）：
  VoxCPM2 没有目标 f0 参数；生成前只能调参考音、seed、文本、CFG/步数。
  seed 与 f0 又不单调、还随文本变（同片同一段，29/28/30/31 四个 seed 实测
  253.5 / 243.1 / 260.2 / 235.2Hz）。因此“生成前一次到位”做不到，但可以不
  用整段 35 秒去抽签：先按同一份开头文本、同一个 CFG/步数生成约 10 秒探针，
  量处理后 f0 和段内漂移，挑出最接近参考音的 2 个 seed，再整段生成。

边界：
  · 它只是**预筛**，不是门禁。探针只有开头 10 秒，全文的平均 f0 仍可能偏；
    整段后必须照常 clean_audio + check_voice / joint / drift。
  · 探针和整段共用 `voices/<VOICE>/` 参考音、project_config.TEMPO/TEMPO_MAP，
    默认步数也相同（不是低步数代替品），只是文本短。
  · 候选按文本 sha1 记录在 manifest 里；改稿后旧探针自动作废。

用法：
  bash scripts/tts_preflight.sh --strict
  python freeze_script.py --check                 # 必须先上锁
  python tts_probe.py --chunks all --seeds 20,21,22,23
  python tts_probe.py --chunks 1,3 --seeds 27,28,29,31 --target 238 --pick 2
  # 按打印出的命令，只对入选 seed 做整段生成：
  python regen_chunk2.py --chunks 1,3 --seeds 29,31 --post --target 238 --stop-on-pass

退出码：0 完成 / 2 RTF 超限 / 4 未冻结或文本不一致。
"""
import argparse
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

import numpy as np
import soundfile as sf

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
import tts_chunks as base  # noqa: E402
from regen_chunk2 import post_process  # noqa: E402
from skill_common import f0_windows, load_wav  # noqa: E402


def sha1_text(text):
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def probe_text(text, max_chars):
    """取口播开头的若干字。开头就是章节切点，也是观众最容易听出换人的位置。"""
    n = 0
    end = len(text)
    for i, ch in enumerate(text):
        if re.match(r"[\u4e00-\u9fffA-Za-z0-9]", ch):
            n += 1
            if n >= max_chars:
                end = i + 1
                break
    return text[:end].strip().rstrip("，、；：,;:")


def _load_manifest(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {"chunks": {}}


def _save_manifest(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _ref_f0():
    try:
        y, sr = load_wav(base.PROMPT)
        f, _ = f0_windows(y, sr, 10.0, min_tail=0.5)
        return float(f) if np.isfinite(f) else None
    except Exception:
        return None


def _pick(cands, pick, target):
    rows = []
    for seed, rec in cands.items():
        f = rec.get("f0")
        if f is None or not np.isfinite(f):
            continue
        drift = rec.get("drift") or 0.0
        # f0 离目标越近越好；同样近时，段内漂移小的优先。
        rows.append((abs(f - target) + 0.04 * drift, int(seed), f, drift))
    rows.sort()
    return [r[1] for r in rows[:max(1, pick)]]


def main():
    ap = argparse.ArgumentParser(description="VoxCPM2 短样音色预筛（v56，不是门禁）")
    ap.add_argument("--chunks", default="all", help="逗号分隔的段号，或 all")
    ap.add_argument("--seeds", default="20,21,22,23", help="要预筛的 seed，逗号分隔")
    ap.add_argument("--chars", type=int, default=60,
                    help="探针取开头多少字（默认 60，约 10 秒；不是整段）")
    ap.add_argument("--pick", type=int, default=2, help="每段推荐几个 seed（默认 2）")
    ap.add_argument("--target", type=float, default=None,
                    help="目标 f0；默认参考音的 f0")
    ap.add_argument("--timesteps", type=int, default=None,
                    help="推理步数；默认与 tts_chunks 相同（不靠降步数造便宜探针）")
    ap.add_argument("--max-rtf", type=float,
                    default=float(os.environ.get("VOX_MAX_RTF", "5")),
                    help="候选中止的 RTF 上限；0=不限（默认取 VOX_MAX_RTF，否则 5）")
    ap.add_argument("--refresh", action="store_true", help="忽略缓存，全部重算")
    ap.add_argument("--ignore-freeze", action="store_true",
                    help="忽略文本冻结锁（默认锁不一致就退出，避免为旧稿烧探针）")
    ap.add_argument("--out", default=str(BASE / "audio" / "probe"),
                    help="探针 wav 和 manifest 目录（默认 audio/probe/）")
    ap.add_argument("--json", default=str(BASE / "out" / "voice_probe.json"),
                    help="预筛结论 JSON")
    a = ap.parse_args()

    try:
        from freeze_script import mismatches
        bad = mismatches()
    except Exception as e:
        bad = None
        print(f"[freeze] 跳过文本冻结检查：{e}", flush=True)
    if bad is None:
        print("[freeze] 没有 out/script_freeze.json：先跑 check_all --phase pre 和 freeze_script.py",
              flush=True)
        if not a.ignore_freeze:
            return 4
    elif bad:
        print("[freeze] 口播文本与冻结锁不一致，先别烧探针：", flush=True)
        for k, why in bad:
            print(f"  chunk_{k}: {why}", flush=True)
        if not a.ignore_freeze:
            return 4

    n_groups = len(base.GROUPS)
    chunks = (list(range(n_groups)) if a.chunks == "all"
              else [int(x) for x in a.chunks.split(",") if x.strip()])
    chunks = [g for g in chunks if 0 <= g < n_groups]
    seeds = [int(x) for x in a.seeds.split(",") if x.strip()]
    if not chunks or not seeds:
        print("没有可用的 chunk 或 seed", flush=True)
        return 2

    out_dir = Path(a.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    mpath = out_dir / "manifest.json"
    manifest = _load_manifest(mpath)
    manifest.setdefault("chunks", {})
    manifest["chars"] = a.chars
    manifest["steps"] = a.timesteps or base.STEPS

    ref = _ref_f0()
    target = a.target if a.target is not None else ref
    if target is None:
        print("量不到参考音 f0，请显式传 --target", flush=True)
        return 2

    print(f"参考音 f0={ref if ref is None else round(ref, 1)}  目标 f0={target:.1f}  "
          f"探针长度={a.chars} 字  seeds={seeds}  steps={manifest['steps']}", flush=True)
    print("探针只量开头；整段后仍要 clean_audio + 音色三关。", flush=True)

    # 先把缓存命中的项打印/收集；只有缺的才加载模型。
    todo = []
    for gi in chunks:
        fulltext = base.chunk_text(gi)
        h = sha1_text(fulltext)
        rec = manifest["chunks"].setdefault(str(gi), {})
        rec["text_sha1"] = h
        rec["probe_text"] = probe_text(fulltext, a.chars)
        rec.setdefault("seeds", {})
        for seed in seeds:
            f = out_dir / f"chunk_{gi}_seed{seed}.wav"
            cached = rec["seeds"].get(str(seed))
            ok = (not a.refresh and cached and cached.get("text_sha1") == h
                  and cached.get("chars") == a.chars
                  and cached.get("steps") == manifest["steps"]
                  and f.exists())
            if not ok:
                todo.append((gi, seed, f))

    if todo:
        from voxcpm import VoxCPM
        print(f"需要生成 {len(todo)} 个探针；加载模型...", flush=True)
        model = VoxCPM.from_pretrained(base.MODEL, load_denoiser=False, optimize=False,
                                       device="cuda")
        cache = model.tts_model.build_prompt_cache(
            prompt_text=base.PROMPT_TEXT, prompt_wav_path=base.PROMPT,
            reference_wav_path=base.REFERENCE)
        import torch
        for gi, seed, f in todo:
            text = manifest["chunks"][str(gi)]["probe_text"]
            h = manifest["chunks"][str(gi)]["text_sha1"]
            t0 = time.time()
            torch.manual_seed(seed)
            o, _, _ = model.tts_model.generate_with_prompt_cache(
                target_text=text, prompt_cache=cache,
                cfg_value=base.CFG,
                inference_timesteps=a.timesteps or base.STEPS)
            y = o.detach().float().cpu().numpy().squeeze()
            gen = time.time() - t0
            raw_dur = len(y) / 48000
            rtf = gen / max(raw_dur, 1e-6)
            yp = post_process(y, 48000, gi)
            f0, curve = f0_windows(yp, 48000, 10.0, min_tail=1.0)
            drift = (max(curve) - min(curve)) if len(curve) > 1 else 0.0
            sf.write(str(f), yp, 48000, subtype="PCM_16")
            rec = {"text_sha1": h, "f0": round(float(f0), 1) if np.isfinite(f0) else None,
                   "drift": round(float(drift), 1), "dur": round(len(yp) / 48000, 2),
                   "rtf": round(rtf, 1), "chars": a.chars,
                   "steps": manifest["steps"],
                   "created": time.strftime("%Y-%m-%dT%H:%M:%S")}
            manifest["chunks"][str(gi)]["seeds"][str(seed)] = rec
            _save_manifest(mpath, manifest)
            print(f"  chunk_{gi} seed={seed:2d} f0={rec['f0']} drift={rec['drift']} "
                  f"dur={rec['dur']}s rtf={rec['rtf']}x", flush=True)
            if a.max_rtf and rtf > a.max_rtf:
                print(f"  << STOP：探针 RTF {rtf:.1f}x > {a.max_rtf:.1f}x；"
                      f"先处理环境，别继续铺 seed（--max-rtf 0 关闭）", flush=True)
                return 2

    picks = {}
    print("\n结果与建议：", flush=True)
    for gi in chunks:
        rec = manifest["chunks"][str(gi)]
        cands = {s: v for s, v in rec.get("seeds", {}).items() if v.get("text_sha1") == rec["text_sha1"]}
        for seed in seeds:
            v = cands.get(str(seed))
            if v:
                print(f"  chunk_{gi} seed={seed:2d} f0={v['f0']:6.1f} drift={v['drift']:4.1f}")
        ps = _pick(cands, a.pick, target)
        picks[str(gi)] = ps
        print(f"  -> chunk_{gi} 建议：{ps}")

    # 同一组 seed 的 chunk 合并成一条整段命令。
    groups = {}
    for gi in chunks:
        groups.setdefault(tuple(picks.get(str(gi), [])), []).append(gi)
    commands = []
    for ps, gs in groups.items():
        if not ps:
            continue
        cmd = (f"python regen_chunk2.py --chunks {','.join(map(str, gs))} "
               f"--seeds {','.join(map(str, ps))} --post --target {target:.0f} --stop-on-pass")
        commands.append(cmd)
    if commands:
        print("\n整段生成命令（只跑入选 seed）：")
        for c in commands:
            print(" ", c)
    print("\n整段生成后照常：clean_audio → 音色三关 → align_asr2 → build_audio_cont。")

    summary = {"created": time.strftime("%Y-%m-%dT%H:%M:%S"), "reference_f0": ref,
               "target": target, "chars": a.chars, "seeds": seeds,
               "picks": picks, "commands": commands}
    jpath = Path(a.json)
    jpath.parent.mkdir(parents=True, exist_ok=True)
    jpath.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"预筛结论 -> {jpath}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
