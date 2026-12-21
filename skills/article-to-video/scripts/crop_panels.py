# -*- coding: utf-8 -*-
"""把多格漫画 / 九宫格 / 多图拼版裁成单格，供视频逐格使用。

为什么单做一个脚本：整张六格漫画进 `poster` 后只有约 570×760，
每格 285×253，手机上根本看不清脸和动作；观众不会去“放大看”。
先裁成单格（每格约 382×345）再 2× LANCZOS 升采样 + 轻度 unsharp，
`poster` 下单格可铺到约 842×760，脸和手都看得清。规则 129。

用法：
  python crop_panels.py assets/img01.png
  python crop_panels.py assets/img01.png --out-dir out/panels --scale 2
  python crop_panels.py assets/img01.png --no-upscale --inset 2

它只做“检出格线 → 逐格裁 → 升采样/锐化 → 落盘”，不会改 `script_data.py`；
脚本会打印 p1..pN 的文件名和尺寸，照着把 beat 里的 `img` 从整张改成单格。
告警/门禁见 `check_visual_mix.py`：整张多格图入画、每格 < 300px 会 FAIL。
"""
import argparse
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter


def runs(mask):
    """布尔数组里的连续 True 区间。"""
    out, st = [], None
    for i, v in enumerate(mask):
        if v and st is None:
            st = i
        if not v and st is not None:
            out.append((st, i - 1))
            st = None
    if st is not None:
        out.append((st, len(mask) - 1))
    return out


def internal_gutters(frac, n, white=0.85, min_len=3):
    """整行/整列几乎全白的内部格线（外框白边不算）。"""
    return [(a, b) for a, b in runs(frac > white)
            if a > 0 and b < n - 1 and b - a + 1 >= min_len]


def split_regions(n, gutters):
    cuts = [0]
    for a, b in gutters:
        cuts += [a, b + 1]
    cuts.append(n)
    return [(cuts[i], cuts[i + 1] - 1) for i in range(0, len(cuts), 2)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("image", help="多格源图（一般是项目的 assets/imgXX.png）")
    ap.add_argument("--out-dir", default=None, help="输出目录（默认与源图同目录）")
    ap.add_argument("--prefix", default=None, help="输出前缀（默认源文件名）")
    ap.add_argument("--scale", type=int, default=2, help="裁完升采样倍数（默认 2）")
    ap.add_argument("--no-upscale", action="store_true", help="不升采样，保持原格尺寸")
    ap.add_argument("--unsharp", type=int, default=55,
                    help="锐化强度，0=关闭（默认 55，配合 2× 升采样）")
    ap.add_argument("--radius", type=float, default=1.4, help="锐化半径（默认 1.4）")
    ap.add_argument("--inset", type=int, default=3,
                    help="每格向内缩多少像素，去掉黑色格框（默认 3）")
    ap.add_argument("--min-gutter", type=int, default=3, help="格线最短像素（默认 3）")
    a = ap.parse_args()

    src = Path(a.image)
    if not src.exists():
        raise SystemExit(f"找不到：{src}")
    im = Image.open(src).convert("RGB")
    g = np.asarray(im.convert("L"), dtype=np.float32)
    h, w = g.shape
    rowg = internal_gutters((g > 248).mean(axis=1), h, min_len=a.min_gutter)
    colg = internal_gutters((g > 248).mean(axis=0), w, min_len=a.min_gutter)
    if not rowg or not colg:
        raise SystemExit(
            f"没检出多格格线：{src}（行格线 {len(rowg)} 条 / 列格线 {len(colg)} 条）。\n"
            "只有横竖都有内部白缝才当作多格图；单张插画不需要裁。")
    rows = split_regions(h, rowg)
    cols = split_regions(w, colg)

    out_dir = Path(a.out_dir) if a.out_dir else src.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    prefix = a.prefix or src.stem

    print(f"{src}：{len(rows)}×{len(cols)} 格，输出到 {out_dir}/")
    n = 0
    for ri, (y0, y1) in enumerate(rows, 1):
        for ci, (x0, x1) in enumerate(cols, 1):
            sub = g[y0:y1 + 1, x0:x1 + 1]
            ys, xs = np.where(sub < 235)
            if len(xs) == 0:
                print(f"  [skip] 第{ri}行第{ci}列是空白")
                continue
            bx0 = int(x0 + xs.min()) + a.inset
            by0 = int(y0 + ys.min()) + a.inset
            bx1 = int(x0 + xs.max()) + 1 - a.inset
            by1 = int(y0 + ys.max()) + 1 - a.inset
            if bx1 <= bx0 or by1 <= by0:
                continue
            crop = im.crop((bx0, by0, bx1, by1))
            if not a.no_upscale and a.scale > 1:
                crop = crop.resize((crop.width * a.scale, crop.height * a.scale),
                                   Image.LANCZOS)
                if a.unsharp:
                    crop = crop.filter(ImageFilter.UnsharpMask(
                        radius=a.radius, percent=a.unsharp, threshold=2))
            n += 1
            out = out_dir / f"{prefix}_p{n}.png"
            crop.save(out)
            print(f"  p{n}: {out.name}  源框=({bx0},{by0},{bx1},{by1})  "
                  f"输出={crop.width}×{crop.height}")

    if not n:
        raise SystemExit("没有裁出任何一格（源图可能是纯色或格线识别失败）")
    print(f"\n共 {n} 格。下一步：在 script_data.py 里加 IMG 映射，"
          f"把 beat 的 img 从整张换成 {prefix}_p1..{prefix}_p{n}；"
          f"逐格对应内容再看一眼。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
