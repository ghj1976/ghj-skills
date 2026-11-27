# -*- coding: utf-8 -*-
"""找素材里“那一下”：切点检测 + 小 ROI 逐帧差，先确认动作到底在不在。

为什么需要：用户说「开头没有打出这个动作」时，第一件事不是改版面、不是加标注，
是**确认素材里那一帧究竟在哪**。实测踩过的三个坑：

1. **全帧 diff 会把动作埋掉**：手持镜头的抖动本身就比 0.015 秒的动作大。
   必须把 diff 限制在动作要素的小 ROI 上（一朵花、一根柱子、一只手）。
2. **最大峰值常常是硬切，不是动作**：一条 480×360 的素材在 16.447s 的 diff=58，
   看着像“猛地弹出去”，`ffmpeg select=gt(scene,0.2)` 一跑——是剪辑点。
   片段一旦跨了它，剪出来就是“前后两个镜头”，不是动作。
3. **动作真的只有 1–2 帧**：30fps 下 0.015 秒不到半帧。峰值表会告诉你
   哪一对相邻帧之间发生了变化（比如 1.20→1.23、2.67→2.70），那就是要慢放的那一对。
4. **第一大峰值经常是“画中画/放大镜出现”，而且场景检测抓不到它**：实测一条素材里
   3.37→3.40 的 diff=17.8（第二大只有 7.7），`select=gt(scene,0.2)` 却是 0 个剪辑点——
   因为它是圆形放大镜淡入，不是硬切。把那一段当成“弹射”去倒放，整条片子的开场就错了。
   **凡是峰值超过第二名 2 倍以上的，先抽帧看一眼再当真。**

用法：
  python action_scan.py --video ../32/某条.mp4                    # 只跑切点 + 全帧热点
  python action_scan.py --video ../32/某条.mp4 --roi 120:340:200:180
  python action_scan.py --video ../32/某条.mp4 --roi 120:340:200:180 --sheet out/scan
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ffmpeg_path import ffmpeg, ffprobe  # noqa: E402


def probe(path):
    r = subprocess.run([ffprobe(), "-v", "error", "-select_streams", "v:0",
                        "-show_entries", "stream=width,height,r_frame_rate",
                        "-show_entries", "format=duration", "-of", "json", str(path)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    j = json.loads(r.stdout or "{}")
    st = (j.get("streams") or [{}])[0]
    num, _, den = (st.get("r_frame_rate") or "30/1").partition("/")
    fps = float(num) / float(den or 1) if float(den or 1) else 30.0
    return int(st.get("width") or 0), int(st.get("height") or 0), fps, \
        float((j.get("format") or {}).get("duration") or 0.0)


def scene_cuts(path, thresh=0.2):
    r = subprocess.run([ffmpeg(), "-hide_banner", "-loglevel", "info", "-i", str(path),
                        "-vf", f"select='gt(scene,{thresh})',showinfo", "-f", "null", "-"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    cuts = []
    for line in r.stderr.splitlines():
        if "pts_time:" in line:
            try:
                cuts.append(round(float(line.split("pts_time:")[1].split()[0]), 3))
            except (IndexError, ValueError):
                pass
    return cuts


def extract(path, td):
    subprocess.run([ffmpeg(), "-y", "-loglevel", "error", "-i", str(path),
                    str(td / "%04d.png")], check=True)
    return sorted(td.glob("*.png"))


def diffs(frames, roi=None, scale=(160, 120)):
    out, prev = [], None
    for i, p in enumerate(frames):
        im = Image.open(p).convert("L")
        if roi:
            x, y, w, h = roi
            im = im.crop((x, y, x + w, y + h))
        a = np.asarray(im.resize(scale), dtype=np.float32)
        if prev is not None:
            out.append((i - 1, i, float(np.abs(a - prev).mean())))
        prev = a
    return out


def sheet(frames, idxs, out_path, roi=None, scale=4, cols=6):
    tiles = []
    for i in idxs:
        if i >= len(frames):
            continue
        im = Image.open(frames[i]).convert("RGB")
        if roi:
            x, y, w, h = roi
            im = im.crop((x, y, x + w, y + h))
        tiles.append((i, im.resize((w * scale // 2, (w * scale // 2) * im.height // im.width))))
    if not tiles:
        return
    w, h = tiles[0][1].size
    rows = (len(tiles) + cols - 1) // cols
    sh = Image.new("RGB", (w * cols, h * rows), (0, 0, 0))
    d = ImageDraw.Draw(sh)
    for k, (i, im) in enumerate(tiles):
        x, y = (k % cols) * w, (k // cols) * h
        sh.paste(im, (x, y))
        d.rectangle([x, y, x + 52, y + 16], fill=(0, 0, 0))
        d.text((x + 2, y + 2), str(i), fill=(255, 240, 0))
    sh.save(out_path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", required=True)
    ap.add_argument("--roi", default=None, help="x:y:w:h，动作要素所在的小区域（强烈建议给）")
    ap.add_argument("--top", type=int, default=12)
    ap.add_argument("--scene", type=float, default=0.2)
    ap.add_argument("--sheet", default=None, help="把前 3 个峰值的 ±4 帧拼成图，输出到这个目录")
    a = ap.parse_args()

    v = Path(a.video)
    if not v.exists():
        raise SystemExit(f"找不到 {v}")
    w, h, fps, dur = probe(v)
    roi = tuple(int(x) for x in a.roi.split(":")) if a.roi else None

    print(f"{v.name}: {w}×{h} {fps:.3g}fps {dur:.2f}s = {int(dur * fps)} 帧")
    if roi:
        print(f"ROI {roi}（只在这里比帧差）")
    cuts = scene_cuts(v, a.scene)
    print(f"\n剪辑点（scene>{a.scene}）：{len(cuts)} 个")
    for c in cuts:
        print(f"  {c:7.2f}s")

    td = Path(tempfile.mkdtemp())
    frames = extract(v, td)
    d = diffs(frames, roi)
    print(f"\n帧差前 {a.top} 名（第 i 帧 → i+1 帧）：")
    hits = []
    for i, j, val in sorted(d, key=lambda x: -x[2])[:a.top]:
        near = [c for c in cuts if abs(c - j / fps) < 2.0 / fps]
        tag = "  ← 剪辑点，别当动作" if near else ""
        print(f"  {i:4d}→{j:4d}  t≈{i / fps:6.2f}→{j / fps:6.2f}  diff={val:6.2f}{tag}")
        if not near:
            hits.append((i, j, val))

    if len(hits) >= 2 and hits[0][2] > 2.0 * hits[1][2]:
        print(f"\n  ! 第一大峰值 {hits[0][0]}→{hits[0][1]} 是第二名的 "
              f"{hits[0][2] / max(hits[1][2], 1e-6):.1f} 倍：多半是画中画/放大镜/转场，"
              f"先抽这两帧看一眼，别直接当动作。")

    if a.sheet:
        outdir = Path(a.sheet)
        outdir.mkdir(parents=True, exist_ok=True)
        for k, (i, j, _) in enumerate(hits[:3]):
            idxs = list(range(max(0, i - 4), min(len(frames), i + 6)))
            p = outdir / f"peak{k}_{i}_{j}.png"
            sheet(frames, idxs, p, roi)
            print(f"  峰值 {i}→{j} 的 ±帧 → {p}")
    print("\n下一步：把真实峰值那一对相邻帧夹在中间，按「原速一遍 → 慢放回放一遍 → 收势」"
          "三段做（scripts/make_action_hook.py），冲击字/白闪压在切点上。")


if __name__ == "__main__":
    main()
