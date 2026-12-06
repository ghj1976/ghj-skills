# -*- coding: utf-8 -*-
"""把一段源码 / 终端输出画成「代码卡」（深色编辑器 + 行号 + 语法高亮）。

为什么不用截图：文章里没有源码图时，截图只能截到网页/编辑器的一角，字小、行距乱、
还带着别人的配色；观众要看清的是「就这么几行」。用脚本画的好处是能控四件事：
字重、行距、配色、以及**安全边**——`card`/`full` 版式的 1.22 倍机位会切边
（规则 57），自绘时把代码块收进安全框，第 17 行和右上角标签才不会被切掉。

安全边怎么算（实测标定，不用猜）：
  机位在 6 种模式里轮换，z ∈ {1.10, 1.13}；最坏情况（平移模式）+ 基础裁切，
  **单边最多吃掉 1.05×(1−1/z) 的画幅**：z=1.10 → 9.5% 宽；z=1.13 → 12.1% 高。
  所以默认留 **11% 宽 / 6% 高**（push/pull/pan_l/pan_r 的竖切只有 4.5–5.8%）；
  这一拍如果是 `pan_up`（`render.beat_motion()` 可查），把 `--pad-y` 调到 0.13。
  要放 `full`（1080×760）时比例必须是 1.421（1080:760），否则上下留 78px 黑边（规则 49）。

用法：
  python make_code_card.py --file ./leftpad.js --title "left-pad/index.js" --badge "去掉空行 = 11 行"
  python make_code_card.py --text "console.log(1)" --ratio 1.78 --out assets/code_card.png
  python make_code_card.py --file a.py --lang py --line-numbers off --font 34
"""
import argparse
import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

MONO = r"C:\Windows\Fonts\consola.ttf"
MONO_B = r"C:\Windows\Fonts\consolab.ttf"
SANS = r"C:\Windows\Fonts\Noto Sans SC Bold (TrueType).otf"

BG = (13, 17, 23)
FG = (230, 237, 243)
NUM = (72, 79, 88)
MUTED = (150, 160, 176)
DIM = (96, 104, 118)
PUNCT = (201, 209, 217)
ORANGE = (255, 166, 104)

KW = {
    "js": {"module", "exports", "function", "var", "let", "const", "return", "if", "else",
           "while", "for", "new", "this", "class", "async", "await", "typeof", "in", "of"},
    "py": {"def", "class", "return", "if", "elif", "else", "for", "while", "import", "from",
           "as", "with", "try", "except", "lambda", "None", "True", "False", "in", "not",
           "and", "or", "yield", "self"},
}
KEY = (255, 123, 114)
BLUE = (121, 192, 255)
STR = (165, 214, 255)
COMMENT = (139, 148, 158)

BUILTIN = {"String", "length", "console", "require", "print", "len", "range", "str", "int"}


def tokens(line, lang):
    """切 token：(文本, 颜色, 是否加粗)。够用就行，不做完整词法分析。"""
    out, i, n = [], 0, len(line)
    hash_comment = (lang == "py") and line.lstrip().startswith("#")
    if hash_comment or line.lstrip().startswith("//"):
        return [(line, COMMENT, False)]
    while i < n:
        c = line[i]
        if c in "'\"":
            j, q = i + 1, c
            while j < n:
                if line[j] == "\\":
                    j += 2
                    continue
                if line[j] == q:
                    break
                j += 1
            out.append((line[i:j + 1], STR, False))
            i = j + 1
        elif c == "#" and lang == "py":
            out.append((line[i:], COMMENT, False))
            break
        elif c == "/" and line[i:i + 2] == "//":
            out.append((line[i:], COMMENT, False))
            break
        elif c.isdigit():
            j = i
            while j < n and (line[j].isdigit() or line[j] == "."):
                j += 1
            out.append((line[i:j], BLUE, False))
            i = j
        elif c.isalpha() or c in "_$":
            j = i
            while j < n and (line[j].isalnum() or line[j] in "_$"):
                j += 1
            w = line[i:j]
            if w in KW[lang]:
                out.append((w, KEY, True))
            else:
                out.append((w, BLUE if w in BUILTIN else FG, False))
            i = j
        else:
            out.append((c, PUNCT, False))
            i += 1
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", default=None, help="源码文件")
    ap.add_argument("--text", default=None, help="直接给文本（和 --file 二选一）")
    ap.add_argument("--out", default="assets/code_card.png")
    ap.add_argument("--title", default="", help="左上角文件名，例：left-pad/index.js")
    ap.add_argument("--sub", default="", help="文件名后面的版本号/说明")
    ap.add_argument("--badge", default="", help="右上角标签，例：去掉空行 = 11 行")
    ap.add_argument("--lang", default="js", choices=["js", "py"])
    ap.add_argument("--ratio", type=float, default=1.421,
                    help="1.421=full 卡（1080×760）；1.776=card 卡（1080×608）")
    ap.add_argument("--width", type=int, default=1092)
    ap.add_argument("--font", type=int, default=0, help="0=按行数自动")
    ap.add_argument("--line-numbers", default="on", choices=["on", "off"])
    ap.add_argument("--max-lines", type=int, default=24)
    ap.add_argument("--pad-x", type=float, default=0.11,
                    help="左右安全边（占画幅比）：平移机位最坏 9.5%%，留 11%%")
    ap.add_argument("--pad-y", type=float, default=0.06,
                    help="上下安全边：push/pull/pan_l/pan_r 只要 4.5–5.8%%，留 6%%；"
                         "这一拍如果是 pan_up，调到 0.13")
    a = ap.parse_args()

    if a.file:
        lines = Path(a.file).read_text(encoding="utf-8").splitlines()
    elif a.text:
        lines = a.text.splitlines() or [a.text]
    else:
        raise SystemExit("要么 --file，要么 --text")
    if len(lines) > a.max_lines:
        raise SystemExit(f"{len(lines)} 行超过 {a.max_lines} 行：手机上看不清，先删/截取关键段")

    W = a.width
    H = int(round(W / a.ratio))
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)

    pad_x = int(W * a.pad_x)
    pad_y = int(H * a.pad_y)
    head_h = 34 if (a.title or a.badge) else 0
    avail_h = H - 2 * pad_y - head_h - 12
    n = max(1, len(lines))
    lh = max(18, min(52, avail_h // n))
    fs = a.font or max(12, int(lh * 0.78))
    f = ImageFont.truetype(MONO, fs)
    fb = ImageFont.truetype(MONO_B, fs)
    fn = ImageFont.truetype(MONO, max(11, int(fs * 0.62)))
    fsans = ImageFont.truetype(SANS, max(11, int(fs * 0.62)))

    if a.title:
        d.text((pad_x, pad_y - int(head_h * 0.55)), a.title, font=fn, fill=MUTED)
        if a.sub:
            d.text((pad_x + fn.getlength(a.title) + 12, pad_y - int(head_h * 0.55)),
                   a.sub, font=fn, fill=DIM)
    if a.badge:
        bw = fsans.getlength(a.badge)
        d.text((W - pad_x - bw, pad_y - int(head_h * 0.55) - 2), a.badge, font=fsans, fill=ORANGE)

    top = pad_y + head_h
    num_w = int(fs * 2.6) if a.line_numbers == "on" else 0
    code_x = pad_x + num_w + int(fs * 0.6)
    for i, line in enumerate(lines):
        y = top + i * lh
        if a.line_numbers == "on":
            s = str(i + 1)
            d.text((pad_x + num_w - fn.getlength(s), y + int(lh * 0.22)), s, font=fn, fill=NUM)
        x = code_x
        for text, col, bold in tokens(line, a.lang):
            ff = fb if bold else f
            d.text((x, y + int(lh * 0.06)), text, font=ff, fill=col)
            x += ff.getlength(text)

    # 底部一条细光：收住画面，也避免编码器把大块纯色判成冻结
    d.rectangle([0, H - 4, W, H], fill=ORANGE)

    # 安全框自检：最长一行是否越出右边界
    longest = max((sum(f.getlength(t) for t, c, b in tokens(l, a.lang)) for l in lines), default=0)
    right = code_x + longest
    flag = "" if right <= W - pad_x else f"  ! 最长一行到 {right:.0f}px，越出安全框右界 {W - pad_x}px"
    print(f"{a.out}  {W}x{H}  ratio={W / H:.3f}  font={fs}  lh={lh}  "
          f"safe x {pad_x}-{W - pad_x} / y {pad_y}-{H - pad_y}{flag}")
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    img.save(a.out)


if __name__ == "__main__":
    main()
