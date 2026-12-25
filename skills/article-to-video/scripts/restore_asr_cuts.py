# -*- coding: utf-8 -*-
"""把某一章的拍点边界恢复成 ASR 原生边界（修切点吸附晚半句）。

为什么单独做：`build_audio_cont.py` 会把 ASR 边界吸附到真实开口，但如果下一拍
开头是一个很轻的起音，吸附可能跳过它、落到句中后面的气口。结果上一拍白占
1 秒多、下一拍开头被抢走；`check_cuts` 看不出（切点确实落在开口），`check_sync`
只报“首拍语速慢”，`fix_sync --fix` 也因为前面没有更早开口而修不动。

修法不是继续挪切点，而是把这一章的拍点退回 `audio/asr_times.json` 的原生边界
（ASR 边界本来就在上一句收尾/下一句开口之间），再复跑 check_cuts/check_sync。
只改 out/timeline.json；不重配、不重跑 ASR。

用法：
  python restore_asr_cuts.py --chunks 3                 # 只看会改哪些
  python restore_asr_cuts.py --chunks 3 --apply         # 写回 timeline
  python restore_asr_cuts.py --chunks all --apply
  python restore_asr_cuts.py --chunks 3 --timeline tmp/timeline.json --apply

写回后必须复跑：
  python check_cuts.py && python check_sync.py
  python check_all.py --phase pre_render
"""
import argparse
import json
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
OUT = BASE / "out"
AUD = BASE / "audio"


def project_groups():
    import script_data
    try:
        from project_config import GROUPS
        return list(GROUPS)
    except ImportError:
        n = len(script_data.SCENES)
        return [(i, min(i + 1, n - 1)) for i in range(0, n, 2)]


def parse_chunks(spec, n):
    if not spec or spec.strip().lower() == "all":
        return list(range(n))
    out = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        i = int(part)
        if not (0 <= i < n):
            raise SystemExit(f"chunk {i} 不存在（共 {n} 段：0–{n - 1}）")
        out.append(i)
    return out


def main():
    ap = argparse.ArgumentParser(description="恢复某一章的 ASR 原生拍点边界")
    ap.add_argument("--chunks", default="all", help="逗号分隔的段号，或 all（默认）")
    ap.add_argument("--timeline", default=str(OUT / "timeline.json"))
    ap.add_argument("--asr", default=str(AUD / "asr_times.json"))
    ap.add_argument("--tol", type=float, default=0.05,
                    help="边界差小于该秒数就不算改动（默认 0.05s）")
    ap.add_argument("--apply", action="store_true", help="写回 timeline；不加只预览")
    a = ap.parse_args()

    groups = project_groups()
    timeline_path = Path(a.timeline)
    asr_path = Path(a.asr)
    if not timeline_path.exists():
        raise SystemExit(f"没有 timeline：{timeline_path}（先跑 build_audio_cont.py）")
    if not asr_path.exists():
        raise SystemExit(f"没有 ASR 时间：{asr_path}（先跑 align_asr2.py）")

    timeline = json.loads(timeline_path.read_text(encoding="utf-8"))
    asr = json.loads(asr_path.read_text(encoding="utf-8"))
    beats = timeline.get("beats") or []
    selected = parse_chunks(a.chunks, len(groups))
    total = 0

    for gi in selected:
        if str(gi) not in asr:
            print(f"chunk {gi}: ASR 里没有这一段，跳过")
            continue
        ts = asr[str(gi)].get("times") or []
        lo, hi = groups[gi]
        bs = [b for b in beats if lo <= b["scene"] <= hi]
        if len(ts) != len(bs) + 1:
            print(f"chunk {gi}: ASR 有 {len(ts)} 个边界，timeline 有 {len(bs)} 拍，"
                  f"数量对不上，跳过（先 refresh ASR / 重建 timeline）")
            continue
        if not bs:
            continue
        offset = bs[0]["start"]
        print(f"chunk {gi}: 起点 {offset:.2f}s，{len(bs)} 拍")

        changes = []
        for i, b in enumerate(bs):
            nstart = round(offset + float(ts[i]), 4)
            nend = round(offset + float(ts[i + 1]), 4)
            if abs(nstart - b["start"]) > a.tol or abs(nend - b["end"]) > a.tol:
                changes.append((i, b, nstart, nend))

        if not changes:
            print("  已经与 ASR 原生边界一致")
            continue

        for i, b, nstart, nend in changes:
            print(f"  {b['id']}: {b['start']:.2f}–{b['end']:.2f} → "
                  f"{nstart:.2f}–{nend:.2f}  (Δstart {nstart - b['start']:+.2f}s)")
            if a.apply:
                b["start"] = nstart
                b["end"] = nend
                b["duration"] = round(nend - nstart, 4)
        total += len(changes)

    if a.apply and total:
        timeline_path.write_text(
            json.dumps(timeline, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\n已写回 {total} 个拍点 → {timeline_path}")
        print("下一步：python check_cuts.py && python check_sync.py "
              "&& python check_all.py --phase pre_render")
    elif total:
        print(f"\n预览：{total} 个拍点会改；确认后加 --apply")
    else:
        print("\n没有需要改的拍点")
    return 0


if __name__ == "__main__":
    sys.exit(main())
