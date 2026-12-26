# -*- coding: utf-8 -*-
"""信息密集整版图 → 按话术裁局部（规则 148–150，v62）。

文章配图常常是塞满文字、图标、标签、数字的整版信息图；整张塞进竖屏卡片后
每条信息只剩两三百像素，手机上既看不清也没法突出这一拍话术的重点。
默认动作不是"换一张图"或"整张放大"，而是按每拍口播重点裁出对应那一块：
一张原图可以裁 4–6 个局部，供多个 beat 复用。

与 crop_panels.py（规则 129，按格线自动分格）的区别：
- crop_panels 处理的是"有规则格线的多格漫画/九宫格"，能自动检出格线；
- make_crops 处理的是"没有格线、模块自由排布的信息图"，坐标必须人看着图逐块定，
  所以本脚本只做「坐标表 → 裁切 → 升采样/锐化 → 落盘」，不猜边界。

坐标约定（本片验证过）：
- 统一用一份"审图参考视图"（默认 1080×608，即 16:9 图缩到宽 1080 时的样子）
  记绝对坐标，脚本按每张原图的实际尺寸等比换算，换机器/换分辨率不用重定坐标；
- 画幅与参考视图不一致的图（如 1600×1029）用 prop_crops 直接写 0–1 比例坐标；
- full 版式只吃约 1.42:1 的图，单独裁一份 *_tall；16:9 原图一律 card（规则 46/59）。

用法：
  python make_crops.py --init                 # 在当前目录生成 crops.json 模板
  python make_crops.py                       # 读 crops.json，输出到 assets/
  python make_crops.py --manifest out/my_crops.json --scale 2
  python make_crops.py --only c01_bid,c01_gavel --sheet out/crops_sheet.png
  python make_crops.py --list                 # 只打印清单，不落盘

crops.json 格式：
  {
    "ref": [1080, 608],
    "crops": {
      "c01_bid": ["img01.png", 215, 185, 495, 500, "造价11亿欧元 + 1万欧举牌"]
    },
    "prop_crops": {
      "c02_tall": ["img02.png", 0.29, 0.31, 0.75, 0.82, "航站楼 + 跑道，约 1.42:1"]
    }
  }
  值可以是 [源图, x0, y0, x1, y1] 或 [源图, x0, y0, x1, y1, 备注]；备注只进日志/拼图。

裁完必须目检「边缘半行字」：render.py preview 抽帧 + 成片抽帧，见 visual.md v62。
--sheet 把所有裁块拼成一张带名字的缩略图，一次看全，比逐张打开快。
"""
import argparse
import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

BASE = Path(__file__).resolve().parent
DEFAULT_ASSETS = Path("assets")
DEFAULT_MANIFEST = Path("crops.json")
TEMPLATE = {
    "ref": [1080, 608],
    "crops": {
        "c01_example": ["img01.png", 215, 185, 495, 500, "换成这一拍话术对应的那一块"]
    },
    "prop_crops": {
        "c02_tall": ["img02.png", 0.29, 0.31, 0.75, 0.82, "非 16:9 源图 / full 版式用比例坐标"]
    }
}


def load_jobs(manifest, only=None):
    data = json.loads(manifest.read_text(encoding="utf-8"))
    rw, rh = (float(v) for v in data.get("ref", [1080, 608]))
    jobs = []
    for name, row in data.get("crops", {}).items():
        src, x0, y0, x1, y1 = row[:5]
        note = row[5] if len(row) > 5 else ""
        jobs.append((name, src, (x0 / rw, y0 / rh, x1 / rw, y1 / rh), note, False))
    for name, row in data.get("prop_crops", {}).items():
        src, x0, y0, x1, y1 = row[:5]
        note = row[5] if len(row) > 5 else ""
        jobs.append((name, src, (x0, y0, x1, y1), note, True))
    if only:
        want = {s.strip() for s in only.split(",")}
        jobs = [j for j in jobs if j[0] in want]
    return jobs


def main():
    ap = argparse.ArgumentParser(description="按话术从整版信息图裁局部（规则 148）")
    ap.add_argument("--manifest", default=str(DEFAULT_MANIFEST), help="裁切清单 JSON")
    ap.add_argument("--assets", default=str(DEFAULT_ASSETS), help="原图与输出目录")
    ap.add_argument("--scale", type=float, default=2.0, help="升采样倍数，默认 2")
    ap.add_argument("--no-sharpen", action="store_true", help="不做 UnsharpMask")
    ap.add_argument("--only", help="只重出指定裁块，逗号分隔")
    ap.add_argument("--list", action="store_true", help="只打印清单")
    ap.add_argument("--sheet", help="额外把所有裁块拼成一张缩略图，便于一次目检")
    ap.add_argument("--init", action="store_true", help="生成 crops.json 模板后退出")
    args = ap.parse_args()

    if args.init:
        out = Path(args.manifest)
        if out.exists():
            print(f"[SKIP] {out} 已存在，不覆盖")
            return 0
        out.write_text(json.dumps(TEMPLATE, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"[INIT] 已写 {out}，按 assets/ 里的图逐块填坐标")
        return 0

    manifest = Path(args.manifest)
    if not manifest.exists():
        print(f"[FAIL] 找不到 {manifest}；先跑 `python make_crops.py --init`，"
              f"或参考 scripts/templates/crops.json", file=sys.stderr)
        return 2

    jobs = load_jobs(manifest, args.only)
    if not jobs:
        print("[FAIL] 清单里没有匹配的裁块", file=sys.stderr)
        return 2
    assets = Path(args.assets)
    cache = {}
    sheets = []
    for name, src, (fx0, fy0, fx1, fy1), note, is_prop in jobs:
        if not (0 <= fx0 < fx1 <= 1 and 0 <= fy0 < fy1 <= 1):
            print(f"[FAIL] {name} 坐标越界或反了: {(fx0, fy0, fx1, fy1)}", file=sys.stderr)
            return 2
        if src not in cache:
            path = assets / src
            if not path.exists():
                print(f"[FAIL] 源图不存在: {path}", file=sys.stderr)
                return 2
            cache[src] = Image.open(path).convert("RGB")
        im = cache[src]
        w, h = im.size
        box = (int(fx0 * w), int(fy0 * h), int(fx1 * w), int(fy1 * h))
        crop = im.crop(box)
        if crop.width < 60 or crop.height < 60:
            print(f"[FAIL] {name} 裁块过小 {crop.size}，检查坐标单位", file=sys.stderr)
            return 2
        # 2× 升采样 + 轻锐化：竖屏 1080 卡片里小字才立得住
        scale = args.scale
        if scale != 1:
            crop = crop.resize((int(crop.width * scale), int(crop.height * scale)), Image.LANCZOS)
        if not args.no_sharpen:
            crop = crop.filter(ImageFilter.UnsharpMask(radius=1.0, percent=110, threshold=3))
        tag = "prop" if is_prop else "ref"
        print(f"{name}: {src} [{tag}] {box} -> {crop.size}  {note}".rstrip())
        if args.list:
            continue
        out = assets / f"{name}.png"
        crop.save(out, optimize=True)
        sheets.append((name, out, note))
    if args.sheet and sheets:
        make_sheet(sheets, Path(args.sheet))
    return 0


def make_sheet(items, out, cell_w=320, cols=4, label_h=26, pad=8):
    """把所有裁块拼成一张带名字的缩略图，一次目检有没有半行字/切歪。"""
    rows = []
    for name, path, note in items:
        im = Image.open(path).convert("RGB")
        ch = max(1, int(im.height * cell_w / im.width))
        rows.append((name, im.resize((cell_w, ch), Image.LANCZOS), ch))
    per_row_h = max(ch for _, _, ch in rows) + label_h + pad * 2
    nrows = (len(rows) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * (cell_w + pad) + pad, nrows * (per_row_h + pad) + pad), (24, 26, 32))
    d = ImageDraw.Draw(sheet)
    try:
        font = ImageFont.load_default()
    except Exception:
        font = None
    for i, (name, im, ch) in enumerate(rows):
        x = pad + (i % cols) * (cell_w + pad)
        y = pad + (i // cols) * (per_row_h + pad)
        d.text((x + 2, y + 2), name, fill=(255, 210, 120), font=font)
        sheet.paste(im, (x, y + label_h))
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out)
    print(f"[SHEET] {out}  ({len(rows)} 块)")


if __name__ == "__main__":
    sys.exit(main())
