# -*- coding: utf-8 -*-
"""极短原片（十几秒的新闻素材）→ 逐段 B-roll，帧数严格等于 beat 时长 × 30。

为什么不用 `make_clips.py`：它按片段原速抽帧，beat 比素材长时渲染器只能**重复帧**
（观众看到的是 13fps 的抽帧感）。这里先用 `setpts` 把片段拉长、再用 `minterpolate`
补帧，慢放是平滑的；同时把低码率素材"柔化"得没那么刺眼。

配置写在 `script_data.py`（和 make_clips 同一套字段，另加 CLIP_CROP 可选）：

    VIDEO_SRC = "assets/clip_src.mp4"        # 已裁掉重传模糊边 / 提过对比的那份
    CLIP_SRC  = {"01_00": (0.40, 2.90), ...}  # beat_id -> (起点, 终点)
    CLIP_SIZE = {"01_00": (1080, 824), ...}   # 输出尺寸（phone 卡就是这里的尺寸）
    CLIP_CROP = {"01_00": "448:300:0:0"}      # 可选：先裁再放
    HOOK_BEATS = ("00_01",)                   # 可选：这些 beat 由 make_hook_clip.py 出，别覆盖

用法：
  python make_short_clips.py                 # 需要先有 out/timeline.json（beat 时长）
  python make_short_clips.py --only 01_05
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default=None)
    a = ap.parse_args()

    tl = json.loads((BASE / "out" / "timeline.json").read_text(encoding="utf-8"))
    durs = {b["id"]: b["duration"] for b in tl["beats"]}
    src = (BASE / script_data.VIDEO_SRC).resolve()
    hook = tuple(getattr(script_data, "HOOK_BEATS", ()))

    for b in script_data.flatten():
        cid = b.get("clip")
        if not cid or (a.only and cid != a.only):
            continue
        if cid in hook:
            print(f"{cid}: 三段式开场，交给 make_hook_clip.py，跳过", flush=True)
            continue
        if cid not in script_data.CLIP_SRC:
            raise SystemExit(f"{cid} 标了 clip，但 CLIP_SRC 里没有源区间")
        start, end = script_data.CLIP_SRC[cid]
        span = end - start
        n = max(1, int(round(durs.get(cid, span) * FPS)))
        k = max(1.0, n / FPS / span)          # 慢放倍数（beat 比素材长就 >1）
        w, h = script_data.CLIP_SIZE.get(cid, (1080, 824))
        crop = getattr(script_data, "CLIP_CROP", {}).get(cid, "")
        d = CLIPS / cid
        d.mkdir(parents=True, exist_ok=True)
        for old in d.glob("f_*.jpg"):
            old.unlink()
        vf = (f"{'crop=' + crop + ',' if crop else ''}"
              f"scale={w}:{h}:flags=lanczos,unsharp=5:5:0.6:5:5:0,"
              f"setpts={k:.5f}*PTS,"
              f"minterpolate=fps={FPS}:mi_mode=mci:mc_mode=aobmc:vsbmc=1")
        # 多要 15 帧再截断：minterpolate 出帧数会比 -frames:v 少几帧（实测要 196 只给 185），
        # 少一帧渲染器就取到重复帧，多一帧会把后一段顶偏。
        cmd = [ffmpeg(), "-y", "-hide_banner", "-loglevel", "error",
               "-ss", f"{start:.3f}", "-t", f"{span + 0.5:.3f}", "-i", str(src),
               "-vf", vf, "-frames:v", str(n + 15), "-q:v", "2",
               "-start_number", "1", str(d / "f_%04d.jpg")]
        subprocess.run(cmd, check=True)
        frames = sorted(d.glob("f_*.jpg"))
        for extra in frames[n:]:
            extra.unlink()
        got = len(list(d.glob("f_*.jpg")))
        if got < n:
            raise SystemExit(f"{cid}: 只出了 {got} 帧（要 {n}），把 -t 再放长一点重跑")
        (d / "meta.json").write_text(json.dumps(
            {"frames": got, "fps": FPS, "src": [start, end], "slow": round(k, 2)},
            ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"{cid}: {got} 帧 / beat {durs.get(cid, 0):.2f}s "
              f"<- {start:.2f}-{end:.2f}s ({span:.2f}s, {k:.2f}×)", flush=True)


if __name__ == "__main__":
    main()
