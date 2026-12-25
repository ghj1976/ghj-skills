# -*- coding: utf-8 -*-
"""关键证据说明：把两张实拍原照的对应部位裁出来，左右并排放大 + 红圈标注（v61）。

为什么要有它：2026-12-25《爱因斯坦与哥德尔合影》片里，1 分钟处（02_02）原本用
`compare` 文字面板写「AIP 流传版：哥德尔笔在左胸 / 爱因斯坦笔在左胸 / 手表在左手腕」，
03_01 用 `kpi` 数字卡复述「三件怪事」。观众反馈「文字说服力差」——这类"左右反没反、
笔插在哪、表戴哪只手"的证据，一眼就能验真，应该直接给实拍局部放大对照，
让画面自己下结论，文字只留极短的标签和大字钩子。

两种模式：
  1) 局部放大对照（默认）：两版照片各裁一块，各放大到 500×500 并排，红圈标出物件。
  2) 全景总览（--overview）：两版全照并排，各画多个红圈，用于"三处同时反了"的收束镜。

画布固定 1344×756（与 card/hook 版式的 1.78:1 一致），左右默认留 100px 安全边距：
render.py 的 card/hook 会对图做约 1.05–1.08 倍轻微推近，边距 <80px 时标题首字会被裁掉。
生成后务必抽帧检查标题完整、红圈准确落在物件上。

用法：
  # 局部对照
  python evidence_compare.py --a assets/img02.png --b assets/img01.png \\
      --box-a 95,250,205,360 --box-b 475,540,590,660 \\
      --circle-a 47,55,22 --circle-b 70,54,22 \\
      --title "线索一 · 哥德尔的胸袋钢笔" --out assets/ev_pen_godel.png

  # 全景总览（三处红圈）
  python evidence_compare.py --a assets/img02.png --b assets/img01.png --overview \\
      --crop-a 0,0,526,708 --crop-b 65,42,700,1010 \\
      --marks-a "150,305;385,288;450,425" --marks-b "467,558;222,538;152,678" \\
      --title "三处独立线索，同时反了" --out assets/ev_three.png

坐标说明：--box-* 为 "x1,y1,x2,y2"；--circle-* / --marks-* 为相对裁切块的 "cx,cy,r"
（--marks-* 只写 "cx,cy"，半径用 --mark-radius）。--crop-* 用于先裁掉原照白边。
"""
import argparse
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

W, H = 1344, 756
BG = (247, 246, 242)
BORDER = (212, 206, 196)
INK = (36, 36, 36)
MUTED = (90, 86, 78)
RED = (214, 48, 42)


def font(size, bold=False):
    candidates = (["C:/Windows/Fonts/msyhbd.ttc"] if bold else []) + [
        "C:/Windows/Fonts/msyh.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
        "/System/Library/Fonts/PingFang.ttc",
    ]
    for p in candidates:
        if Path(p).exists():
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def parse_nums(s, expected):
    parts = [int(float(x)) for x in str(s).replace("，", ",").split(",") if x.strip()]
    if len(parts) != expected:
        raise ValueError(f"需要 {expected} 个数字，收到 {len(parts)}：{s}")
    return parts


def parse_marks(s):
    out = []
    for item in str(s).split(";"):
        if item.strip():
            out.append(parse_nums(item, 2))
    return out


def base_canvas(title, label_a, label_b, margin):
    cv = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(cv)
    d.rectangle((20, 20, W - 20, H - 20), outline=BORDER, width=3)
    d.text((margin, 38), title, font=font(24), fill=MUTED)
    d.text((margin, 88), label_a, font=font(32, True), fill=INK)
    d.text((W // 2 + margin - 80, 88), label_b, font=font(32, True), fill=INK)
    return cv, d


def paste_crop(cv, d, src, box, marks, margin, left, panel, circle_width=8):
    """按 box 裁切并等比放进 panel×panel，再按相对裁块坐标画红圈。"""
    c = src.crop(box)
    sc = min(panel / c.width, panel / c.height)
    c = c.resize((int(c.width * sc), int(c.height * sc)), Image.LANCZOS)
    ox = margin if left else W // 2 + margin - 80
    px, py = int(ox + (panel - c.width) // 2), int(150 + (panel - c.height) // 2)
    cv.paste(c, (px, py))
    for m in marks:
        cx, cy = m[0], m[1]
        r = m[2] if len(m) > 2 else 24
        rcx, rcy, rr = px + cx * sc, py + cy * sc, r * sc
        d.ellipse((rcx - rr, rcy - rr, rcx + rr, rcy + rr),
                  outline=RED, width=circle_width)
    return px, py, sc


def main():
    ap = argparse.ArgumentParser(description="两张实拍原照的证据局部放大对照图")
    ap.add_argument("--a", required=True, help="A 版原图（如 AIP 流传版）")
    ap.add_argument("--b", required=True, help="B 版原图（如 IAS 官网版）")
    ap.add_argument("--label-a", default="A 版")
    ap.add_argument("--label-b", default="B 版")
    ap.add_argument("--title", default="")
    ap.add_argument("--out", required=True)
    ap.add_argument("--margin", type=int, default=100,
                    help="左右安全边距（默认 100px；低于 80px 会被 card/hook 推近裁字）")
    ap.add_argument("--panel", type=int, default=500, help="局部放大块边长（默认 500）")
    # 局部模式
    ap.add_argument("--box-a", help="A 版裁切框 x1,y1,x2,y2")
    ap.add_argument("--box-b", help="B 版裁切框 x1,y1,x2,y2")
    ap.add_argument("--circle-a", help="A 版红圈 cx,cy,r（相对裁切块）")
    ap.add_argument("--circle-b", help="B 版红圈 cx,cy,r（相对裁切块）")
    # 全景模式
    ap.add_argument("--overview", action="store_true", help="两版全照并排 + 多组红圈")
    ap.add_argument("--crop-a", help="A 版先裁白边 x1,y1,x2,y2")
    ap.add_argument("--crop-b", help="B 版先裁白边 x1,y1,x2,y2")
    ap.add_argument("--marks-a", help="A 版多个红圈 cx,cy;cx,cy（相对裁切块）")
    ap.add_argument("--marks-b", help="B 版多个红圈 cx,cy;cx,cy（相对裁切块）")
    ap.add_argument("--mark-radius", type=int, default=26, help="全景红圈半径（默认 26）")
    a = ap.parse_args()

    sa, sb = Image.open(a.a).convert("RGB"), Image.open(a.b).convert("RGB")
    if a.overview:
        if not (a.marks_a and a.marks_b):
            raise SystemExit("全景模式需要 --marks-a 与 --marks-b")
        cv, d = base_canvas(a.title, a.label_a, a.label_b, a.margin)
        ca = sa.crop(parse_nums(a.crop_a, 4)) if a.crop_a else sa
        cb = sb.crop(parse_nums(a.crop_b, 4)) if a.crop_b else sb
        panel = 550
        ma = [[x, y, a.mark_radius] for x, y in parse_marks(a.marks_a)]
        mb = [[x, y, a.mark_radius] for x, y in parse_marks(a.marks_b)]
        paste_crop(cv, d, ca, (0, 0, ca.width, ca.height), ma, a.margin, True, panel, 6)
        paste_crop(cv, d, cb, (0, 0, cb.width, cb.height), mb, a.margin, False, panel, 6)
    else:
        if not (a.box_a and a.box_b and a.circle_a and a.circle_b):
            raise SystemExit("局部模式需要 --box-a/--box-b 与 --circle-a/--circle-b")
        cv, d = base_canvas(a.title, a.label_a, a.label_b, a.margin)
        paste_crop(cv, d, sa, parse_nums(a.box_a, 4), [parse_nums(a.circle_a, 3)],
                   a.margin, True, a.panel)
        paste_crop(cv, d, sb, parse_nums(a.box_b, 4), [parse_nums(a.circle_b, 3)],
                   a.margin, False, a.panel)

    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    cv.save(out)
    print(f"-> {out}  {W}x{H}")


if __name__ == "__main__":
    main()
