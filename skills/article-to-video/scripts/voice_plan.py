# -*- coding: utf-8 -*-
"""把 audio/cand/ 里的候选按**全片**约束选成一组，而不是每段各挑一个。

为什么单做一个：`regen_chunk2.py` 只能逐段选“像上一段 / 像参考音”；一条 6 段的片子，
chunk0 选高 3Hz 可能让 chunk1 的相邻差从 10.2 降到 9.0，但也会把全片极差推过 18Hz。
人工对候选矩阵（哪段选哪个 seed）费时间且容易看漏。v39 把这个选择变成一次有约束的搜索：

  硬约束（与三个音色门禁对齐）：
    · 每段 f0 在参考音 ±8% 内；
    · 相邻段 |Δf0| ≤ 10Hz；
    · 全片段间极差 ≤ 18Hz；
    · 相邻段接缝：2.5s 余弦 ≥0.95，或 2.5s 低于 0.95 但 6s 上下文 ≥0.975
      （v39 的 check_voice_joint 兜底；效果与“同一把声音、内容边界”相容）。
  目标：
    · 每段 f0 尽量靠近参考音（不是强求，硬门槛是 ±8%）；
    · 相邻 Δf0 >6Hz、接缝 2.5s <0.965 或 6s <0.975 时给软扣分。

候选来自 `regen_chunk2.py --post` 落盘的 `audio/cand/chunk_<i>_seed<seed>.wav`。v39 起
regen 会写 `audio/cand/manifest.json` 记录每条的文本 sha1；本脚本只使用与当前
`chunk_text(i)` 一致的候选（旧文案候选自动忽略，除非 `--allow-unverified` 强收）。

用法：
  python regen_chunk2.py --chunks 0,1,2,3 --seeds 20,21,23,24 --post
  python voice_plan.py                                  # 只算、只打印，不动文件
  python voice_plan.py --json out/voice_plan.json       # 另存全片方案
  python voice_plan.py --apply                          # 写回 chunk_i_raw.wav
  python clean_audio.py && python check_voice.py && python check_voice_drift.py
  # 以上三步后，再跑 check_all --phase tts 确认三关
退出码：0 全硬约束满足；1 没找到满足全部硬约束的组合（会打印当前最优 / 原因）。
"""
import argparse
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import soundfile as sf

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
import tts_chunks as base  # noqa: E402
import regen_chunk2 as rg  # noqa: E402
from skill_common import (cos, f0_first, f0_windows, load_wav,  # noqa: E402
                          mfcc_emb_audio)


def text_sha1(gi):
    return hashlib.sha1(base.chunk_text(gi).encode("utf-8")).hexdigest()


def load_manifest(cand_dir):
    p = cand_dir / "manifest.json"
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        print(f"[warn] {p} 读不了，按空 manifest 处理（旧候选一律忽略）", flush=True)
        return {}


def candidate_files(cand_dir, gi, manifest, allow_unverified, stats):
    """返回 [(seed, path)]；只收文本 sha1 与当前 chunk 文一致的候选。"""
    out = []
    for p in sorted(cand_dir.glob(f"chunk_{gi}_seed*.wav")):
        suffix = p.stem.split("seed", 1)[1]
        try:
            seed = int(suffix)
        except ValueError:
            continue
        meta = manifest.get(p.stem)
        if meta is None:
            if allow_unverified:
                out.append((seed, p, "unverified"))
            else:
                stats["unverified"] += 1
            continue
        if meta.get("text_sha1") != text_sha1(gi):
            stats["stale"] += 1
            continue
        out.append((seed, p, "ok"))
    return out


def reference_f0(target_f0):
    if target_f0 is not None:
        return float(target_f0)
    v = base.META.get("f0_median_hz")
    if v:
        return float(v)
    y, sr = load_wav(base.PROMPT)
    return float(f0_first(y, sr))


def measure(path, gi, is_current, target):
    """返回候选的 f0 + 2.5s/6s 接缝 embedding。current 是已处理成品，raw 先走 post_process。"""
    if is_current:
        y, sr = load_wav(path)
        proc = y.astype(np.float32)
    else:
        y, sr = sf.read(str(path), dtype="float32")
        if y.ndim > 1:
            y = y.mean(1)
        proc = rg.post_process(y, sr, gi).astype(np.float32)
        sr = 48000
    f0, _curve = f0_windows(proc, sr, 10.0, min_tail=1.0)
    n25, n6 = int(2.5 * sr), int(6.0 * sr)
    return {
        "chunk": gi, "path": str(path), "current": is_current,
        "f0": None if np.isnan(f0) else float(f0),
        "dev": None if np.isnan(f0) or not target else abs(float(f0) - target) / target,
        "head25": mfcc_emb_audio(proc[:n25], sr),
        "tail25": mfcc_emb_audio(proc[-n25:], sr),
        "head6": mfcc_emb_audio(proc[:n6], sr),
        "tail6": mfcc_emb_audio(proc[-n6:], sr),
    }


def pair_metrics(prev, cur):
    return (
        cos(prev["tail25"], cur["head25"]),
        cos(prev["tail6"], cur["head6"]),
    )


def seam_ok(c25, c6, a):
    return c25 >= a.min_cos or c6 >= a.min_cos_6s


def dp_for_interval(opts, target, a, L):
    """opts: 每段在 [L, L+max_spread] + 参考音带内的候选；返回最优 (cost, path)。"""
    n = len(opts)
    if n == 0 or any(not o for o in opts):
        return None
    # dp[j] = (cost, path) 当前段选第 j 个候选
    dp = {}
    for j, c in enumerate(opts[0]):
        dp[j] = (abs(c["f0"] - target), [j])
    for i in range(1, n):
        ndp = {}
        for j, c in enumerate(opts[i]):
            best = None
            for pi, (pcost, ppath) in dp.items():
                p = opts[i - 1][pi]
                jump = abs(c["f0"] - p["f0"])
                if jump > a.max_f0_jump:
                    continue
                c25, c6 = pair_metrics(p, c)
                if not seam_ok(c25, c6, a):
                    continue
                # 软扣分：越过 WARN 线才扣，不改变硬约束
                cost = (pcost + abs(c["f0"] - target)
                        + (max(0.0, jump - a.warn_f0_jump) * 2.0)
                        + (max(0.0, a.warn_cos - c25) * 10.0)
                        + (max(0.0, a.min_cos_6s - c6) * 10.0))
                if best is None or cost < best[0]:
                    best = (cost, ppath + [j])
            if best is not None:
                ndp[j] = best
        dp = ndp
        if not dp:
            return None
    # 全片极差软扣分（硬门槛已在区间里保证）
    best = None
    for j, (cost, path) in dp.items():
        f0s = [opts[i][path[i]]["f0"] for i in range(n)]
        spread = max(f0s) - min(f0s)
        total = cost + max(0.0, spread - a.warn_spread) * 2.0
        if best is None or total < best[0]:
            best = (total, path)
    return best


def select_plan(chunks, target, a):
    """先按参考音 ±ref_tol 过滤，再枚举全片下界 L（候选 f0 之一）做 DP。"""
    feasible = []
    for gi, opts in enumerate(chunks):
        if target:
            kept = [c for c in opts if c["dev"] is not None and c["dev"] <= a.ref_tol]
        else:
            kept = list(opts)
        feasible.append(kept)
    nof = [i for i, o in enumerate(feasible) if not o]
    if nof:
        return None, (f"chunk {', '.join(str(i) for i in nof)} 没有落在参考音 "
                      f"±{a.ref_tol:.0%} 内的候选")
    lowers = sorted({round(c["f0"], 3) for opts in feasible for c in opts})
    best = None
    for L in lowers:
        opts = [[c for c in cand if L - 1e-6 <= c["f0"] <= L + a.max_spread + 1e-6]
                for cand in feasible]
        if any(not o for o in opts):
            continue
        got = dp_for_interval(opts, target, a, L)
        if got is None:
            continue
        cost, path = got
        if best is None or cost < best[0]:
            best = (cost, path, opts, L)
    if best is None:
        return None, (f"没有候选组合同时满足：参考 ±{a.ref_tol:.0%} / "
                      f"相邻 ≤{a.max_f0_jump:.0f}Hz / 全片极差 ≤{a.max_spread:.0f}Hz / "
                      f"接缝 2.5s≥{a.min_cos:.2f} 或 6s≥{a.min_cos_6s:.3f}")
    _, path, opts, L = best
    chosen = [opts[i][path[i]] for i in range(len(chunks))]
    return chosen, None


def print_plan(chosen, target, a):
    print("\n选中方案：")
    for i, c in enumerate(chosen):
        name = "current" if c["current"] else Path(c["path"]).stem
        dev = "" if not target or c["dev"] is None else f"  参考偏差 {c['dev']:+.1%}"
        print(f"  chunk {i}: {name:<24s} f0={c['f0']:6.1f}Hz{dev}")
        if i:
            c25, c6 = pair_metrics(chosen[i - 1], c)
            j = c["f0"] - chosen[i - 1]["f0"]
            flag = ""
            if not seam_ok(c25, c6, a):
                flag = "  ← 接缝不达标"
            elif c25 < a.warn_cos or c6 < a.min_cos_6s:
                flag = "  ← 接缝 WARN"
            print(f"              Δf0 上段 {j:+5.1f}Hz  接缝 2.5s={c25:.3f} 6s={c6:.3f}{flag}")
    f0s = [c["f0"] for c in chosen]
    print(f"\n全片段间极差 {max(f0s) - min(f0s):.1f}Hz（门槛 ≤{a.max_spread:.0f}）")


def gate_warnings(chosen, target, a):
    warns = []
    f0s = [c["f0"] for c in chosen]
    spread = max(f0s) - min(f0s)
    if spread > a.warn_spread:
        warns.append(f"段间极差 {spread:.1f}Hz > {a.warn_spread:.0f}Hz")
    for i in range(len(chosen) - 1):
        j = chosen[i + 1]["f0"] - chosen[i]["f0"]
        c25, c6 = pair_metrics(chosen[i], chosen[i + 1])
        if abs(j) > a.warn_f0_jump:
            warns.append(f"chunk {i}→{i + 1} Δf0 {j:+.1f}Hz > ±{a.warn_f0_jump:.0f}Hz")
        if c25 < a.warn_cos or c6 < a.min_cos_6s:
            warns.append(f"chunk {i}→{i + 1} 接缝 2.5s={c25:.3f} / 6s={c6:.3f}")
    return warns


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cand-dir", default=str(base.AUD / "cand"))
    ap.add_argument("--target-f0", type=float, default=None,
                    help="目标 f0；默认取 voice.json 的 f0_median_hz / 参考音")
    ap.add_argument("--ref-tol", type=float, default=0.08,
                    help="每段 f0 必须在参考音 ±该比例内（默认 0.08，与 check_voice 一致）")
    ap.add_argument("--max-f0-jump", type=float, default=10.0)
    ap.add_argument("--warn-f0-jump", type=float, default=6.0)
    ap.add_argument("--max-spread", type=float, default=18.0)
    ap.add_argument("--warn-spread", type=float, default=10.0)
    ap.add_argument("--min-cos", type=float, default=0.95)
    ap.add_argument("--warn-cos", type=float, default=0.965)
    ap.add_argument("--min-cos-6s", type=float, default=0.975)
    ap.add_argument("--allow-unverified", action="store_true",
                    help="收没有 manifest 的旧候选（默认不收，避免旧文案混进来）")
    ap.add_argument("--apply", action="store_true",
                    help="把选中的候选写成 audio/chunk_i_raw.wav；之后必须重跑 clean_audio.py")
    ap.add_argument("--json", default=None, help="把方案写到 JSON（可选）")
    a = ap.parse_args()

    cand_dir = Path(a.cand_dir)
    if not cand_dir.is_absolute():
        cand_dir = BASE / cand_dir
    manifest = load_manifest(cand_dir)
    stats = {"stale": 0, "unverified": 0}
    target = reference_f0(a.target_f0)
    groups = base.GROUPS
    print(f"候选目录 {cand_dir}；{len(groups)} 段；目标 f0={target:.1f}Hz\n", flush=True)

    chunks = []
    for gi in range(len(groups)):
        opts = []
        cur = base.AUD / f"chunk_{gi}.wav"
        if cur.exists():
            m = measure(cur, gi, True, target)
            if m["f0"] is not None:
                opts.append(m)
        for seed, path, _kind in candidate_files(cand_dir, gi, manifest, a.allow_unverified, stats):
            try:
                m = measure(path, gi, False, target)
            except Exception as e:
                print(f"  [warn] 跳过坏候选 {path.name}: {e}", flush=True)
                continue
            if m["f0"] is None:
                print(f"  [warn] 跳过量不出 f0 的候选 {path.name}", flush=True)
                continue
            m["seed"] = seed
            opts.append(m)
            print(f"  chunk{gi} seed{seed} f0={m['f0']:.1f}Hz", flush=True)
        if not opts:
            raise SystemExit(f"chunk {gi} 没有任何候选（cand 为空且 audio/chunk_{gi}.wav 不存在）")
        # current 放最前，seed 升序
        opts.sort(key=lambda c: (0 if c["current"] else 1, c.get("seed", 0)))
        chunks.append(opts)

    if stats["stale"]:
        print(f"  忽略旧文案候选 {stats['stale']} 个（manifest 的文本 sha1 不匹配）", flush=True)
    if stats["unverified"] and not a.allow_unverified:
        print(f"  忽略无 manifest 候选 {stats['unverified']} 个（要收旧候选加 --allow-unverified）",
              flush=True)

    chosen, err = select_plan(chunks, target, a)
    if chosen is None:
        print(f"\n[FAIL] {err}\n"
              f"候选数：{['%d' % len(o) for o in chunks]}\n"
              f"给候选不足的 chunk 多生成几个 seed，或检查 TEMPO/候选文本是否一致。", flush=True)
        return 1

    print_plan(chosen, target, a)
    warns = gate_warnings(chosen, target, a)
    for w in warns:
        print(f"[warn] {w}")
    print("RESULT: PASS —— 选中的组合满足 f0 与接缝的全部硬门槛；"
          "clean_audio 后仍要跑 check_all --phase tts", flush=True)
    print("注意：本脚本只预测 f0/接缝；check_voice 的 MFCC/LTAS/cps 仍以 check_all 为准。",
          flush=True)

    if a.json:
        p = Path(a.json)
        if not p.is_absolute():
            p = BASE / p
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({
            "target_f0": target,
            "selected": [{
                "chunk": i, "name": "current" if c["current"] else Path(c["path"]).stem,
                "current": c["current"], "f0": c["f0"], "dev": c["dev"],
            } for i, c in enumerate(chosen)],
            "warnings": warns,
            "stats": stats,
            "candidates": [{
                "chunk": c["chunk"], "current": c["current"],
                "path": Path(c["path"]).name, "f0": c["f0"], "dev": c["dev"],
            } for opts in chunks for c in opts],
        }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"-> {p}")

    if a.apply:
        n = 0
        for i, c in enumerate(chosen):
            if c["current"]:
                continue
            src = Path(c["path"])
            dst = base.AUD / f"chunk_{i}_raw.wav"
            dst.write_bytes(src.read_bytes())
            print(f"  applied {dst.name} <- {src.name}")
            n += 1
        print(f"已写回 {n} 段 raw；下一步：python clean_audio.py，"
              f"再跑 check_all --phase tts", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
