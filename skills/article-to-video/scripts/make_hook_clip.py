# -*- coding: utf-8 -*-
"""开场三段式：原速 → 慢放回放 → 余波（v13）。

什么时候用：一条极短素材里"出事"只有 1–2 秒，而开场那一拍有 5–7 秒。
整段摊平（6.5s / 2.0s = 3.2×）出来的是慢漂，观众看不出发生了什么；
拆成三段，观众先"感到"那一下有多快，再"看清"它怎么发生的，最后停在"已经结束了"。

两个必踩的坑：
  1. `minterpolate` 输出的帧数会**少于** `-frames:v` 请求数（实测要 196 帧只出 185 帧）。
     少一帧渲染时就抽帧、多一帧会把后一段整体顶偏 → 每段先多渲 12 帧到 tmp/，再精确取前 N 帧。
  2. `n = int(round(span) * FPS)` 是错的：`round(0.55) = 1`，原速段会变成 30 帧（1.82× 慢放）。
     要写 `round(span * FPS)`。

用法：
  python make_hook_clip.py                 # 读 out/timeline.json 的 beat 时长，精确出帧
  python make_hook_clip.py --beat 00_01
"""
import argparse
import json
import subprocess
from pathlib import Path

import script_data
from ffmpeg_path import ffmpeg

BASE = Path(__file__).resolve().parent
CLIPS = BASE / "clips"
FPS = 30

# ---------------------------------------------------------------- CONFIG（每个项目改这里）
BEAT = "00_01"                    # 哪一拍用三段式（源片用 script_data.VIDEO_SRC）
CROP = "448:342:0:0"              # 先裁再放：w:h:x:y（不裁就写整幅尺寸）
SIZE = (1080, 824)                # 输出帧尺寸，和 phone 卡的 CLIP_SIZE 一致
STAGES = [(5.55, 6.10, 1.0),      # (起点, 终点, 倍速) 1.0 = 原速
          (5.55, 6.60, 2.40),     # 回放：同一段，慢放看清
          (6.60, 7.98, 2.50)]     # 余波：事件之后


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--beat", default=BEAT)
    a = ap.parse_args()
    beat = a.beat
    tl = json.loads((BASE / "out" / "timeline.json").read_text(encoding="utf-8"))
    dur = next(b["duration"] for b in tl["beats"] if b["id"] == beat)
    total = max(1, int(round(dur * FPS)))
    print(f"beat {beat} = {dur:.2f}s → {total} 帧")

    src = (BASE / script_data.VIDEO_SRC).resolve()
    d = CLIPS / beat
    d.mkdir(parents=True, exist_ok=True)
    for old in d.glob("f_*.jpg"):
        old.unlink()

    # 按比例分配帧数：原速段固定 0.55s，剩下按两段回放平分
    n_a = max(1, int(round((STAGES[0][1] - STAGES[0][0]) * FPS)))   # 原速段：0.55s × 30
    rest = total - n_a
    n_b = int(round(rest * 0.44))
    n_c = rest - n_b
    plan = [(STAGES[0][0], STAGES[0][1], 1.0, n_a),
            (STAGES[1][0], STAGES[1][1], STAGES[1][2], n_b),
            (STAGES[2][0], STAGES[2][1], STAGES[2][2], n_c)]

    # 每段先多渲 12 帧到临时目录，再精确取前 n 帧：minterpolate 偶尔会比算出来的少几帧，
    # 少一帧渲染时就会抽帧、多一帧会把后面的段整体顶偏。
    tmp_root = BASE / "tmp" / "hook_stage"
    idx = 0
    for si, (lo, hi, slow, n) in enumerate(plan):
        span = hi - lo
        need = n / FPS
        k = max(1.0, need / span)
        td = tmp_root / f"s{si}"
        td.mkdir(parents=True, exist_ok=True)
        for old in td.glob("*.jpg"):
            old.unlink()
        vf = (f"crop={CROP},scale={SIZE[0]}:{SIZE[1]}:flags=lanczos,"
              f"unsharp=5:5:0.6:5:5:0,setpts={k:.5f}*PTS,"
              f"minterpolate=fps={FPS}:mi_mode=mci:mc_mode=aobmc:vsbmc=1")
        cmd = [ffmpeg(), "-y", "-hide_banner", "-loglevel", "error",
               "-ss", f"{lo:.3f}", "-t", f"{span + 0.5:.3f}", "-i", str(src),
               "-vf", vf, "-q:v", "2", "-start_number", "1", str(td / "x_%04d.jpg")]
        subprocess.run(cmd, check=True)
        got_stage = sorted(td.glob("x_*.jpg"))
        if len(got_stage) < n:
            raise SystemExit(f"stage {si} 只有 {len(got_stage)} 帧，需要 {n}")
        for j in range(n):
            idx += 1
            (d / f"f_{idx:04d}.jpg").write_bytes(got_stage[j].read_bytes())
        print(f"  {lo:.2f}-{hi:.2f}s  1:{slow:.1f}  {n} 帧  ({k:.2f}× 铺满)", flush=True)

    got = len(list(d.glob("f_*.jpg")))
    (d / "meta.json").write_text(json.dumps(
        {"frames": got, "fps": FPS, "src": [STAGES[0][0], STAGES[2][1]],
         "stages": [[a, b, c] for a, b, c in STAGES], "hook": True},
        ensure_ascii=False, indent=1), encoding="utf-8")
    tag = "原速→回放→余波" if got == total else f"帧数不符（要 {total}）"
    print(f"-> clips/{beat} {got} 帧（{tag}）")


if __name__ == "__main__":
    main()
