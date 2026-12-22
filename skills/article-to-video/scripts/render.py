# -*- coding: utf-8 -*-
"""1080×1920 竖屏：动态大字、模糊底图、30fps。

图片镜头：
  - 静帧 card/hook/full/poster：整图进固定卡片窗口；卡片内配图按全局时间连续慢速机位（跨拍不重置），整帧固定 + 光扫；
  - 超宽横幅（gap > 0.28h）：深色卡底 + 上下细边，不用“同图放大模糊填空”（会成色块）；
  - poster：竖构图/近方形插画，卡片按图片比例收窄，让图铺满卡片（先裁掉原图空白边）；
  - cover：竖幅照片整屏铺满，上下渐变 scrim 给大字和字幕让位；
  - 动态 B-roll（clip）：读 clips/<beat_id>/ 的帧序列，按 beat 时长线性播放。
  - phone：竖屏/竖构图片段整帧进「设备卡」，**不裁高度**（手机录屏、竖构图资产卡用这个）；
  - diptych：左右两张对照图（从片段里抽的前后帧），讲「换装前 / 换装后」这类对比。

结构版式（不依赖图片，靠程序画，数据和文案写在 beat 的 extras 里）：
  - chat     群聊/消息流：左人右 AI，气泡逐条出现，可带“没人@它”之类的标签
  - layers   分层架构：上层调度 + 下层多工位 + 箭头，逐层点亮
  - flow     纵向流程：编号步骤 + 连接线，按顺序推进
  - compare  左右对比：两栏标题 + 要点 + 中间 VS
  - bars     条形对比：数值条生长 + 数值标注
  - kpi      多数字并排：2–3 个关键数字 + 说明
  - list     清单：序号 + 标题 + 一行说明，逐行点亮
  - terminal 终端/PR 卡：标题栏 + diff 行 + 状态徽章
  - quote    长引语：左侧竖条 + 出处

图片查找顺序：--assets 目录 → 项目 assets/ 目录（放裁切过的衍生图，不覆盖原始素材）。
"""
import bisect
import json
import math
import re
import os
import subprocess
import sys
import time
import zlib
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

from ffmpeg_path import ffmpeg as _ffmpeg

BASE = Path(__file__).resolve().parent
ASSET_DIR = Path(os.environ.get("ASSET_DIR", str(BASE.parent)))
ROOT = ASSET_DIR
OUT = BASE / "out"
OUT.mkdir(exist_ok=True)
TIMELINE = json.loads((OUT / "timeline.json").read_text(encoding="utf-8"))

W, H = 1080, 1920
FPS = 30
SCENE_FADE = 0.22          # 场景首拍从黑场淡入的时长（章节呼吸，见 frame_at）
FFMPEG = _ffmpeg()
FONT_BOLD = os.environ.get("FONT_BOLD", r"C:\Windows\Fonts\Noto Sans SC Bold (TrueType).otf")
FONT_MED = os.environ.get("FONT_MED", r"C:\Windows\Fonts\Noto Sans SC Medium (TrueType).otf")

# --- 项目副本：每条视频改这里 ---
BRAND = os.environ.get("VIDEO_BRAND", "AI 失控 11 天")
TITLE_MAIN = os.environ.get("VIDEO_TITLE", "AI 失控 11 天")
TITLE_SUB = os.environ.get("VIDEO_SUBTITLE", "不毁灭世界，只想查清哪个门人多")
TITLE_KICKER = os.environ.get("VIDEO_KICKER", "真实事件 · 一份 AI 安全报告")
TITLE_GHOST = os.environ.get("VIDEO_TITLE_GHOST", "11")   # 标题卡右上角的装饰数字
TITLE_CREDIT = os.environ.get("VIDEO_CREDIT", "AI 配音：VoxCPM2")
END_L1 = os.environ.get("VIDEO_END_1", "有些事，人类早忘了")
END_L2 = os.environ.get("VIDEO_END_2", "AI 还在较真")
END_Q = os.environ.get("VIDEO_END_Q", "你猜，它下一个执念会是什么？")
END_CTA = os.environ.get("VIDEO_END_CTA", "你怎么看？评论区聊聊")
END_SOURCE = os.environ.get("VIDEO_SOURCE", "资料来源：Swarmcha.se 报告 / 腾讯方面回应")
DATA_SOURCE = os.environ.get("VIDEO_DATA_SOURCE", "数据来自公开资料")
# 开场第一句就是原声/钩子时，不要那 1 秒静态标题卡：VIDEO_NO_TITLE=1
NO_TITLE = os.environ.get("VIDEO_NO_TITLE", "0") == "1"
if not NO_TITLE:
    print("[warn] 标题卡开启：0–1 秒是一张静态标题卡。若开场第一句就是钩子，"
          "按「开场铁律」设 VIDEO_NO_TITLE=1。", flush=True)

def plate_preflight():
    """渲染前把片尾/品牌文案打出来。

    为什么值得：`VIDEO_*` 没进 `WSLENV` 时 `os.environ.get` 会静默回落成示例文案，
    成片能出、错在最显眼的两处；等渲完 3 分钟再抽帧发现，就得整片重渲一轮（实测 4 分钟）。
    这里把六行文案直接打在两行日志里，回落成示例值时再单独告警。
    """
    print(f"[plate] brand={BRAND} | end1={END_L1} | end2={END_L2}", flush=True)
    print(f"[plate] q={END_Q} | cta={END_CTA}", flush=True)
    print(f"[plate] source={END_SOURCE} | credit={TITLE_CREDIT} | data={DATA_SOURCE}", flush=True)
    demo = ["AI 失控 11 天", "有些事，人类早忘了", "AI 还在较真", "数据来自公开资料"]
    hit = [x for x in demo if x in (BRAND, TITLE_MAIN, END_L1, END_L2, DATA_SOURCE)]
    if hit:
        print(f"[warn] 片尾/品牌还是示例文案 {hit}：VIDEO_* 十有八九没进 WSLENV（规则 33）",
              flush=True)


WHITE = (247, 248, 250)
MUTED = (158, 167, 180)
ORANGE = (255, 138, 61)
CYAN = (58, 224, 240)
INK = (7, 10, 16)

_f = {}


def font(size, bold=True):
    k = (size, bold)
    if k not in _f:
        _f[k] = ImageFont.truetype(FONT_BOLD if bold else FONT_MED, size)
    return _f[k]


def smooth(x):
    x = max(0.0, min(1.0, x))
    return x * x * (3 - 2 * x)


def ease_out(x):
    x = max(0.0, min(1.0, x))
    return 1 - (1 - x) ** 2


def make_bg():
    yy = np.linspace(0, 1, H, dtype=np.float32)[:, None, None]
    top = np.array([12, 17, 28], np.float32)[None, None, :]
    bot = np.array([4, 6, 10], np.float32)[None, None, :]
    img = np.repeat(top + (bot - top) * yy, W, axis=1)
    gx, gy = np.meshgrid(np.linspace(0, 1, W, dtype=np.float32), np.linspace(0, 1, H, dtype=np.float32))
    for cx, cy, col, rad, amp in ((0.8, 0.1, (40, 120, 140), 0.5, 0.6), (0.1, 0.9, (150, 70, 30), 0.55, 0.5)):
        g = np.exp(-(((gx - cx) ** 2 + (gy - cy) ** 2) / rad ** 2)).astype(np.float32)
        for c in range(3):
            img[:, :, c] += g * col[c] * amp
    base = Image.fromarray(np.clip(img, 0, 255).astype(np.uint8), "RGB")
    grid = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(grid)
    for x in range(0, W, 90):
        d.line([(x, 0), (x, H)], fill=(255, 255, 255, 5), width=1)
    for y in range(0, H, 90):
        d.line([(0, y), (W, y)], fill=(255, 255, 255, 5), width=1)
    return Image.alpha_composite(base.convert("RGBA"), grid).convert("RGB")


BG = make_bg()

SCENES = TIMELINE["scenes"]
BEATS = TIMELINE["beats"]
STARTS = [b["start"] for b in BEATS]

# caches
_BG = {}
_FG = {}
_CAP = {}


ASSETS = BASE / "assets"


def asset_path(img):
    """先找 --assets 目录，再回落到项目自己的 assets/。

    没有空白边的原图直接引用素材目录；量过墨迹 bbox、裁过空白边的衍生图放
    项目 assets/，这样既不覆盖用户素材，也不用把整份素材复制一遍。
    """
    p = ROOT / img
    if p.exists():
        return p
    q = ASSETS / img
    return q if q.exists() else p


def bg_for(img):
    if img not in _BG:
        src = Image.open(asset_path(img)).convert("RGB")
        sw, sh = src.size
        scale = max(W / sw, H / sh)
        big = src.resize((int(sw * scale) + 1, int(sh * scale) + 1), Image.LANCZOS)
        x0 = (big.width - W) // 2
        y0 = (big.height - H) // 2
        crop = big.crop((x0, y0, x0 + W, y0 + H)).filter(ImageFilter.GaussianBlur(26))
        # 按底图平均亮度加深：白底照片（如白背景蝴蝶）用 150 会糊成一片灰，字也没对比
        mean = float(np.asarray(crop.resize((90, 160), Image.BILINEAR), dtype=np.float32).mean())
        alpha = int(min(215, max(150, 150 + (mean - 55) * 1.15)))
        dark = Image.new("RGBA", (W, H), (4, 6, 10, alpha))
        _BG[img] = Image.alpha_composite(crop.convert("RGBA"), dark).convert("RGB")
    return _BG[img]


def bg_for_card(img):
    """卡片/整图版式的底：只做轻度压暗，四周仍是"这张照片"。

    原来所有版式都走 bg_for()（alpha 150–215），四周等于黑底，观众看到的永远是
    "黑底 + 一小块图 + 两行字"——就是"全是文字"的根源。这里把压暗降到 85–150，
    再用上下渐变 scrim 单独保护大字区（0–620）和字幕区（1150+），
    画面读起来是一帧照片，而不是一张幻灯片。
    """
    key = ("card", img)
    if key in _BG:
        return _BG[key]
    src = Image.open(asset_path(img)).convert("RGB")
    sw, sh = src.size
    scale = max(W / sw, H / sh)
    big = src.resize((int(sw * scale) + 1, int(sh * scale) + 1), Image.LANCZOS)
    x0 = (big.width - W) // 2
    y0 = (big.height - H) // 2
    crop = big.crop((x0, y0, x0 + W, y0 + H)).filter(ImageFilter.GaussianBlur(22))
    mean = float(np.asarray(crop.resize((90, 160), Image.BILINEAR), dtype=np.float32).mean())
    alpha = int(min(155, max(80, 80 + (mean - 55) * 0.95)))
    base = Image.alpha_composite(crop.convert("RGBA"),
                                 Image.new("RGBA", (W, H), (4, 6, 10, alpha))).convert("RGB")
    ys = np.arange(H, dtype=np.float32)
    g = (100 * np.clip((640 - ys) / 640.0, 0, 1) ** 1.1
         + 80 * np.clip((ys - 1180) / (H - 1180.0), 0, 1) ** 1.2)
    mask = Image.fromarray(np.clip(g, 0, 255).astype(np.uint8)[:, None].repeat(W, axis=1), "L")
    out = Image.composite(Image.new("RGB", (W, H), (5, 5, 7)), base, mask)
    _BG[key] = out
    return out


_BG_MEAN = {}


_BG_DARK = {}


def bg_for_dark(img):
    """结构版式/data 卡的压暗底：按图缓存，避免每帧整幅 blend。"""
    if img not in _BG_DARK:
        # 0.38 → 0.30：压得太狠时 data 卡等于纯色底，观众又会觉得"这是 PPT"
        _BG_DARK[img] = Image.blend(bg_for(img), Image.new("RGB", (W, H), (4, 6, 10)), 0.30)
    return _BG_DARK[img]


def bg_mean(img):
    key = img or "__gradient__"
    if key not in _BG_MEAN:
        src = bg_for(img) if img else BG
        small = src.resize((120, 213), Image.BILINEAR)
        arr = np.asarray(small, dtype=np.float32)
        _BG_MEAN[key] = float(arr.mean())
    return _BG_MEAN[key]


def fg_for(img):
    """只做尺寸上限，不强行拉成 16:9；竖图/方图交回 image_card 按比例摆放。"""
    if img not in _FG:
        src = Image.open(asset_path(img)).convert("RGB")
        scale = min(1.0, 1600 / max(1, src.width), 900 / max(1, src.height))
        if scale < 1.0:
            src = src.resize((max(1, int(src.width * scale)),
                              max(1, int(src.height * scale))), Image.LANCZOS)
        _FG[img] = src
    return _FG[img]


def wrap(text, f, maxw):
    lines = []
    for raw in text.split("\n"):
        cur = ""
        for ch in raw:
            if not cur or f.getlength(cur + ch) <= maxw:
                cur += ch
            else:
                lines.append(cur)
                cur = ch
        lines.append(cur)
    return lines


def cap_for(b):
    if b["id"] in _CAP:
        return _CAP[b["id"]]
    img = Image.new("RGBA", (W, 470), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    size = 64
    f = font(size)
    lines = wrap(b["sub"], f, 930)
    while len(lines) > 3 and size > 50:
        size -= 4
        f = font(size)
        lines = wrap(b["sub"], f, 930)
    lh = int(size * 1.28)
    total = lh * len(lines)
    y = (470 - total) // 2 + lh // 2
    for ln in lines:
        d.text((W // 2 + 3, y + 4), ln, font=f, fill=(0, 0, 0, 220), anchor="mm",
               stroke_width=8, stroke_fill=(0, 0, 0, 220))
        d.text((W // 2, y), ln, font=f, fill=WHITE, anchor="mm",
               stroke_width=8, stroke_fill=(3, 5, 9, 240))
        y += lh
    _CAP[b["id"]] = (img.convert("RGB"), img.getchannel("A"))
    return _CAP[b["id"]]


def accent(b):
    return ORANGE if b["accent"] == "orange" else CYAN


def fit_big(text, start=170, min_size=62, maxw=960):
    size = start
    while size > min_size and font(size).getlength(text) > maxw:
        size -= 6
    return font(size), size


EYE_GAP = 13          # 小标签下划线与字形的间距（写死 top+42 时正好压在字底）
EYE_W, EYE_H_ = 36, 4


def draw_eyebrow(d, x, y, text, size, color, ac, gap=EYE_GAP, upper=False):
    """小标签 + 下划线。线按字形 bbox 下移 gap 像素画，不按字号估算。"""
    t = text.upper() if upper else text
    if not t:
        return None
    f = font(size, False)
    d.text((x, y), t, font=f, fill=color)
    bb = d.textbbox((x, y), t, font=f)
    ly = bb[3] + gap
    d.rectangle([x, ly, x + EYE_W, ly + EYE_H_], fill=ac)
    return ly


_MEASURE = ImageDraw.Draw(Image.new("RGB", (8, 8)))


def layout_text_box(b):
    """大字在某个版式里的（字号起点, 基线, 下划线最低 y）。

    为什么单独抽出来：`card` 的卡片从 y=540 起，而 200px 的中文字形下缘在
    base+251、下划线再 +16——写死"200px"就会压进画面 19px。渲染和
    `check_text_gap.py` 必须用同一套算式，否则检查脚本和成片会各说各话。
    """
    lay = b["layout"]
    big = b.get("big") or ""
    if lay in ("phone", "diptych"):
        return 150, 232, 442
    if lay == "full":
        return 150, 236, 442
    if lay in STAGE_LAYOUTS:
        return 200, 262, STAGE_TOP - 28
    if lay == "poster":
        # poster_card() 从 y=500 起（v14 把 540/800 改成 500/760），但这里原来落到
        # 下面的默认分支（200/268/512）：200px 的字形下缘在 511，下划线正好压在卡片
        # 顶边上（实测「旧金山号」的橙色下划线贴住徽章卡的上沿 0px 间距）。
        return 150, 236, 472
    if lay == "text":
        if has_win(b):
            start = 200 if len(big) <= 4 else 172 if len(big) <= 6 else 146
            return start, 172, WIN_Y - 28
        return 200, 570, 1180
    return 200, 268, 512          # card / hook


def fit_text_in_box(text, start, base, lim, floor=72):
    """按宽度收完，再按真实字形 bbox 收，直到「下划线底」不越过 lim。"""
    f, size = fit_big(text, start=start)
    while size > floor and _MEASURE.textbbox((60, base), text, font=f)[3] + 16 > lim:
        size -= 4
        f = font(size)
    return f, size


def draw_big(frame, b, lt):
    if b["layout"] == "text":
        return draw_text_layout(frame, b, lt)
    d = ImageDraw.Draw(frame)
    ac = accent(b)
    draw_eyebrow(d, 60, 214, b.get("eyebrow") or "", 27, ac, ac, upper=True)
    big = b.get("big")
    if not big:
        return
    # phone / full / diptych 这几种版式的卡片从 y≈470 起，大字必须缩一号，
    # 否则 200px 的「换一身」会直接压到卡片和标签上（实测正好差 30px）
    start, base, lim = layout_text_box(b)
    f, size = fit_text_in_box(big, start, base, lim)
    y = base + int(10 * (1 - ease_out(lt / 0.28)))
    d.text((63, y + 4), big, font=f, fill=(0, 0, 0), stroke_width=5, stroke_fill=(0, 0, 0))
    # 亮背景（彩灯/雪地/白墙）上橙字会糊成一团：给主字补一圈细描边
    d.text((60, y), big, font=f, fill=ac, stroke_width=3, stroke_fill=(6, 9, 14))
    # underline sweep, placed below the real glyph bbox
    bbox = d.textbbox((60, y), big, font=f)
    ly = bbox[3] + 16
    w = int(min(300, f.getlength(big) * 0.55) * ease_out(lt / 0.35))
    if w > 0:
        d.rectangle([60, ly, 60 + w, ly + 8], fill=ac)


def draw_text_layout(frame, b, lt):
    d = ImageDraw.Draw(frame)
    ac = accent(b)
    if has_win(b):
        # 下面有满幅原片窗口：大字整体上移，去掉装饰引号
        draw_eyebrow(d, 60, 118, b.get("eyebrow") or "", 28, ac, ac)
        big = b.get("big") or ""
        start, base, lim = layout_text_box(b)
        f, size = fit_text_in_box(big, start, base, lim)
        y = base + int(12 * (1 - ease_out(lt / 0.28)))
        d.text((63, y + 4), big, font=f, fill=(0, 0, 0))
        d.text((60, y), big, font=f, fill=ac)
        bbox = d.textbbox((60, y), big, font=f)
        ly = bbox[3] + 16
        w = int(min(320, f.getlength(big) * 0.55) * ease_out(lt / 0.35))
        if w:
            d.rectangle([60, ly, 60 + w, ly + 8], fill=ac)
        return
    d.text((44, 240), "“", font=font(240), fill=(ac[0] // 4, ac[1] // 4, ac[2] // 4))
    draw_eyebrow(d, 60, 480, b.get("eyebrow") or "", 28, ac, ac)
    big = b.get("big") or ""
    start = 200 if len(big) <= 4 else 172 if len(big) <= 6 else 140
    f, size = fit_big(big, start=start, min_size=64, maxw=960)
    y = 570 + int(12 * (1 - ease_out(lt / 0.28)))
    d.text((63, y + 4), big, font=f, fill=(0, 0, 0))
    d.text((60, y), big, font=f, fill=ac)
    bbox = d.textbbox((60, y), big, font=f)
    ly = bbox[3] + 18
    w = int(min(320, f.getlength(big) * 0.55) * ease_out(lt / 0.35))
    if w:
        d.rectangle([60, ly, 60 + w, ly + 8], fill=ac)


# ---------------------------------------------------------------- 结构版式
# 不依赖图片的“程序画”版式：数据/文案写在 beat 的 extras（元组第 10 位）里。
# 这些镜头一律用深色渐变底，不拿配图当背景——它们读起来是界面/图表，不是照片。
STAGE_LAYOUTS = ("chat", "layers", "flow", "compare", "bars", "kpi",
                 "list", "terminal", "quote", "table")
STAGE_TOP = 536
STAGE_BOT = 1180

# 「视频 + 文字」的两种做法：
#  1) 文字类（text/quote/data）：大字在上，原片按**原始画幅**放在 y=470–1234 的满幅窗口里。
#     这批素材是 1.414:1，硬裁 9:16 只剩 40% 宽——实测鸽子被裁成一面白墙、猫只剩一截，
#     所以不做竖裁，宁可把文字挪到画面上方。
#  2) 图表类（list/compare/bars/chat/...）：面板要占住 536–1180，原片只能当模糊底，
#     否则图表和画面互相抢；压暗 + 高斯模糊后只保留运动感。
CLIP_WINDOW_LAYOUTS = {"text", "quote", "data"}
CLIP_BG_LAYOUTS = {"list", "compare", "bars", "kpi",
                   "chat", "flow", "layers", "terminal", "table"}
WIN_Y, WIN_H = 470, 764          # 满幅原片窗口（1080 × 764 = 1.414:1，不裁不拉伸）


def clamp01(x):
    return max(0.0, min(1.0, x))


def ellip(text, f, maxw):
    """按像素宽度截断并加省略号，保证任何版式都不会把字顶出安全区。"""
    if f.getlength(text) <= maxw:
        return text
    s = ""
    for ch in text:
        if f.getlength(s + ch + "…") > maxw:
            break
        s += ch
    return s + "…"


NO_LINE_START = "，。！？、；：）》」』】·…,.!?;:)]}"


def _tokens(text):
    """把中英混排切成“字”和“整词”：Agent / macOS / 29.5% 不能被拆到两行。"""
    out, buf = [], ""
    for ch in text:
        if ch.isascii() and (ch.isalnum() or ch in "+-_.%/'"):
            buf += ch
        else:
            if buf:
                out.append(buf)
                buf = ""
            out.append(ch)
    if buf:
        out.append(buf)
    return out


def wrap_cjk(text, f, maxw):
    """按像素换行，但不让行首落在标点上、也不拆英文词。"""
    lines = []
    for raw in text.split("\n"):
        cur = ""
        for tok in _tokens(raw):
            if not cur:
                cur = tok
            elif f.getlength(cur + tok) <= maxw:
                cur += tok
            elif tok in NO_LINE_START:
                cur += tok            # “，。”不许另起一行
            else:
                lines.append(cur)
                cur = tok
        if cur:
            lines.append(cur)
    return lines


def fit_lines(text, f, maxw, maxlines=2):
    lines = wrap_cjk(text, f, maxw)
    if len(lines) <= maxlines:
        return lines
    lines = lines[:maxlines]
    last = lines[-1]
    while last and f.getlength(last + "…") > maxw:
        last = last[:-1]
    lines[-1] = last + "…"
    return lines


def paste_alpha(frame, layer, xy, a):
    """按 alpha 把一层 RGBA 贴进 RGB 帧（气泡/卡片入场用）。"""
    if a <= 0.01:
        return
    if a >= 0.995:
        frame.paste(layer, xy, layer)
        return
    lay = layer.copy()
    lay.putalpha(lay.getchannel("A").point(lambda v: int(v * a)))
    frame.paste(lay, xy, lay)


def draw_chat(frame, b, lt):
    """群聊消息流：左人右 AI，气泡逐条出现，最后一条带“正在输入”。

    extras = {"title","badge","msgs":[{"who","role","text","tag"}]}
    """
    ex = b.get("extras") or {}
    ac = accent(b)
    msgs = ex.get("msgs") or []
    d = ImageDraw.Draw(frame)
    y0 = STAGE_TOP
    d.rounded_rectangle([60, y0, 1020, y0 + 54], radius=14, fill=(19, 25, 35),
                        outline=(44, 54, 70), width=2)
    d.text((84, y0 + 14), ellip(ex.get("title", "工作群"), font(26, False), 700),
           font=font(26, False), fill=(176, 187, 202))
    d.text((998, y0 + 16), ex.get("badge", "群聊"), font=font(22, False),
           fill=(118, 130, 148), anchor="ra")

    size = 30
    maxw = 660
    # 每条消息上方还要放名字（34px），所以舞台从标题条下 34px 才开始算
    avail = STAGE_BOT - (y0 + 54) - 34

    def build(size):
        f = font(size, False)
        pad = max(12, int(size * 0.58))
        lh = int(size * 1.36)
        items = []
        for m in msgs:
            lines = fit_lines(m.get("text", ""), f, maxw, 3)
            bh = pad * 2 + lh * len(lines)
            items.append((m, lines, bh, pad, lh))
        total = sum(it[2] + 46 for it in items)
        return f, items, total

    f, items, total = build(size)
    while total > avail and size > 22:
        size -= 2
        f, items, total = build(size)
    gap = int(min(40, max(0, (avail - total) / max(1, len(items) - 1)))) if len(items) > 1 else 0
    dur = max(1.2, float(b.get("duration") or 2.0))
    step = min(0.5, dur * 0.55 / max(1, len(items)))
    yy = y0 + 54 + 40
    last_agent = bool(items) and items[-1][0].get("role") == "agent"
    for i, (m, lines, bh, pad, lh) in enumerate(items):
        appear = i * step
        a = clamp01((lt - appear) / 0.22)
        role = m.get("role", "user")
        if a <= 0:
            if i == len(items) - 1 and last_agent:
                # 还没发出来：先给“正在输入”的三点，别让画面空着
                for k in range(3):
                    cx = 940 - k * 30
                    rad = 6 + 2 * abs(math.sin(lt * 5 + k * 1.1))
                    d.ellipse([cx - rad, yy + 14 - rad, cx + rad, yy + 14 + rad],
                              fill=(96, 112, 132))
            continue
        layer = Image.new("RGBA", (W, bh + 40), (0, 0, 0, 0))
        ld = ImageDraw.Draw(layer)
        name_f = font(23, False)
        if role == "agent":
            color = ac
            fill = (int(ac[0] * 0.14) + 12, int(ac[1] * 0.14) + 15, int(ac[2] * 0.14) + 20)
            outl = (int(ac[0] * 0.62), int(ac[1] * 0.62), int(ac[2] * 0.62))
            name_x, anchor = 978, "ra"
        else:
            color = (152, 164, 184)
            fill = (28, 34, 46)
            outl = (62, 74, 92)
            name_x, anchor = 102, "la"
        who = m.get("who", "")
        ld.text((name_x, 2), who, font=name_f, fill=color, anchor=anchor)
        tag = m.get("tag")
        if tag:
            cf = font(20, False)
            cw = cf.getlength(tag) + 20
            tw = name_f.getlength(who)
            cx = name_x + tw + 10 if anchor == "la" else name_x - tw - 10 - cw
            ld.rounded_rectangle([cx, 1, cx + cw, 29], radius=14,
                                 fill=(int(ac[0] * 0.28), int(ac[1] * 0.28), int(ac[2] * 0.28)))
            ld.text((cx + 10, 15), tag, font=cf, fill=ac, anchor="lm")
        textw = max((f.getlength(l) for l in lines), default=0)
        bw = min(maxw + 2 * pad, int(textw) + 2 * pad)
        bx0 = 978 - bw if role == "agent" else 102
        bx1 = bx0 + bw
        ld.rounded_rectangle([bx0, 34, bx1, 34 + bh], radius=18, fill=fill,
                             outline=outl, width=2)
        ty = 34 + pad
        for ln in lines:
            ld.text((bx0 + pad, ty), ln, font=f, fill=(238, 244, 250))
            ty += lh
        paste_alpha(frame, layer, (0, yy - 34 + int(10 * (1 - a))), a)
        yy += bh + 46 + gap


def draw_layers(frame, b, lt):
    """分层架构：上层调度 + 下层并列工位 + 分流箭头，逐层点亮。

    extras = {"top":{"label","sub","chips":[]}, "bottom":[{"label","lines":[]}], "note":""}
    """
    ex = b.get("extras") or {}
    ac = accent(b)
    d = ImageDraw.Draw(frame)
    top = ex.get("top") or {}
    p = ease_out(clamp01(lt / 0.45))
    dy = int(18 * (1 - p))
    x0, x1 = 60, 1020
    y0, y1 = STAGE_TOP, STAGE_TOP + 186
    d.rounded_rectangle([x0, y0 + dy, x1, y1 + dy], radius=22, fill=(18, 24, 34),
                        outline=(int(ac[0] * 0.55), int(ac[1] * 0.55), int(ac[2] * 0.55)),
                        width=2)
    d.text((x0 + 30, y0 + 18 + dy), top.get("label", "Router"), font=font(40), fill=ac)
    d.text((x0 + 30, y0 + 72 + dy), ellip(top.get("sub", ""), font(25, False), 880),
           font=font(25, False), fill=(168, 179, 196))
    cx = x0 + 30
    for i, c in enumerate(top.get("chips") or []):
        a = clamp01((lt - 0.22 - i * 0.1) / 0.2)
        if a <= 0:
            continue
        cf = font(23, False)
        cw = cf.getlength(c) + 26
        if cx + cw > x1 - 24:
            break
        d.rounded_rectangle([cx, y0 + 124 + dy, cx + cw, y0 + 158 + dy], radius=17,
                            fill=(int(ac[0] * 0.13 * a) + 14, int(ac[1] * 0.13 * a) + 18,
                                  int(ac[2] * 0.13 * a) + 24))
        d.text((cx + 13, y0 + 141 + dy), c, font=cf, fill=(222, 232, 244), anchor="lm")
        cx += cw + 12

    items = ex.get("bottom") or []
    n = max(1, len(items))
    gap = 14
    bw = (x1 - x0 - gap * (n - 1)) / n
    by0 = y1 + 92
    bh = ex.get("bottom_h", 196)
    bus_y = y1 + 46
    trunk = clamp01(lt / 0.3)
    d.line([(540, y1 + 2), (540, y1 + 2 + 44 * trunk)], fill=(72, 84, 104), width=3)
    if trunk >= 1:
        d.line([(x0 + bw / 2, bus_y), (x0 + (n - 1) * (bw + gap) + bw / 2, bus_y)],
               fill=(72, 84, 104), width=3)
    for i, it in enumerate(items):
        bx0 = x0 + i * (bw + gap)
        bx1 = bx0 + bw
        acx = bx0 + bw / 2
        a = clamp01((lt - 0.4 - i * 0.12) / 0.28)
        if a <= 0:
            continue
        off = int(14 * (1 - a))
        if trunk >= 1:
            d.line([(acx, bus_y), (acx, by0 - 12 + off)], fill=(72, 84, 104), width=3)
            d.polygon([(acx - 7, by0 - 18 + off), (acx + 7, by0 - 18 + off), (acx, by0 - 8 + off)],
                      fill=ac)
        last = i == n - 1
        fill = ((int(ac[0] * 0.20) + 10, int(ac[1] * 0.20) + 12, int(ac[2] * 0.20) + 16)
                if last else (20, 26, 37))
        d.rounded_rectangle([bx0, by0 + off, bx1, by0 + bh + off], radius=18, fill=fill,
                            outline=(int(ac[0] * 0.55), int(ac[1] * 0.55), int(ac[2] * 0.55))
                            if last else (56, 68, 86), width=2)
        d.text((bx0 + 20, by0 + 20 + off), ellip(it.get("label", ""), font(29), bw - 40),
               font=font(29), fill=(236, 241, 248))
        rows = it.get("lines") or ([it["sub"]] if it.get("sub") else [])
        for j, s in enumerate(rows[:4]):
            d.text((bx0 + 20, by0 + 66 + j * 34 + off),
                   ellip(s, font(22, False), bw - 40), font=font(22, False),
                   fill=(160, 172, 190))
    note = ex.get("note")
    if note:
        d.text((60, by0 + bh + 18), ellip(note, font(23, False), 940),
               font=font(23, False), fill=(140, 152, 170))


def draw_flow(frame, b, lt):
    """纵向流程：编号 + 连接线，按顺序推进，最后一步高亮。

    extras = {"steps":[{"t":"群聊吐槽","s":"Trigger · 没人 @"}], "note":""}
    """
    ex = b.get("extras") or {}
    ac = accent(b)
    steps = ex.get("steps") or []
    n = max(1, len(steps))
    d = ImageDraw.Draw(frame)
    top = STAGE_TOP
    avail = STAGE_BOT - top
    rh = min(124, int((avail - 8 * (n - 1)) / n))
    gap = max(4, int((avail - rh * n) / max(1, n - 1))) if n > 1 else 0
    # 只有 2 步时 gap 会被算成 396px：两行字一上一下隔着半个屏，像两段不相干的话。
    # 收住上限，并把整块在舞台区里居中。
    gap = min(gap, 88)
    top += max(0, (avail - (rh * n + gap * (n - 1))) // 2)
    # 流程是直接画在模糊底上的：底图一亮（白墙、橙色插画），白字就糊成一片。
    # 先铺一块半透明深色面板，再画步骤——对比度稳定在 4.5:1 以上。
    py0 = top - 34
    py1 = top + n * (rh + gap) + 46
    panel = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(panel).rounded_rectangle(
        [44, py0, 1036, py1], radius=30, fill=(9, 12, 18, 158),
        outline=(64, 76, 96, 120), width=2)
    frame.paste(Image.alpha_composite(frame.convert("RGBA"), panel).convert("RGB"))
    for i, s in enumerate(steps):
        y = top + i * (rh + gap)
        a = clamp01((lt - i * 0.14) / 0.28)
        if a <= 0:
            continue
        off = int(12 * (1 - a))
        last = i == n - 1
        if i < n - 1:
            d.line([(104, y + rh // 2 + 24), (104, y + rh + gap + 20)],
                   fill=(58, 70, 88), width=3)
        cy = y + rh // 2 + off
        d.ellipse([104 - 24, cy - 24, 104 + 24, cy + 24],
                  fill=((int(ac[0] * 0.15) + 10, int(ac[1] * 0.15) + 12,
                         int(ac[2] * 0.15) + 16) if last else (28, 34, 46)),
                  outline=ac if last else (70, 82, 100), width=2)
        d.text((104, cy), f"{i + 1}", font=font(26),
               fill=ac if last else (170, 182, 198), anchor="mm")
        d.text((152, y + 16 + off), ellip(s.get("t", ""), font(34), 820), font=font(34),
               fill=(240, 244, 250) if last else (210, 218, 230))
        d.text((152, y + 64 + off), ellip(s.get("s", ""), font(23, False), 820),
               font=font(23, False), fill=(150, 162, 182))
    note = ex.get("note")
    if note:
        d.text((152, top + n * (rh + gap) + 4), ellip(note, font(23, False), 820),
               font=font(23, False), fill=(136, 148, 166))


def draw_compare(frame, b, lt):
    """左右对比：两栏标题 + 要点，中间 VS。

    extras = {"left":{"kicker","title","items":[]},
              "right":{...}, "vs":"VS"}
    """
    ex = b.get("extras") or {}
    ac = accent(b)
    d = ImageDraw.Draw(frame)
    cols = [(60, 500), (580, 1020)]
    for k, key in enumerate(("left", "right")):
        c = ex.get(key) or {}
        a = clamp01((lt - k * 0.18) / 0.3)
        if a <= 0:
            continue
        x0, x1 = cols[k]
        off = int(16 * (1 - a))
        y0, y1 = STAGE_TOP + 8 + off, STAGE_TOP + 500 + off
        strong = key == "right"
        col = ac if strong else (150, 162, 182)
        d.rounded_rectangle([x0, y0, x1, y1], radius=20,
                            fill=((int(ac[0] * 0.1) + 12, int(ac[1] * 0.1) + 14,
                                   int(ac[2] * 0.1) + 18) if strong else (22, 28, 40)),
                            outline=col if strong else (58, 70, 88), width=2)
        d.text((x0 + 26, y0 + 20), ellip(c.get("kicker", ""), font(23, False), 380),
               font=font(23, False), fill=col)
        d.text((x0 + 26, y0 + 54), ellip(c.get("title", ""), font(35), 380),
               font=font(35), fill=(240, 244, 250))
        yy = y0 + 130
        for j, it in enumerate(c.get("items") or []):
            ia = clamp01((lt - (0.3 + k * 0.15 + j * 0.08)) / 0.22)
            if ia <= 0:
                break
            d.ellipse([x0 + 28, yy + 12, x0 + 38, yy + 22], fill=col)
            d.text((x0 + 54, yy), ellip(it, font(27, False), x1 - x0 - 84),
                   font=font(27, False), fill=(206, 214, 228))
            yy += 62
    va = clamp01((lt - 0.55) / 0.22)
    if va > 0:
        cy = STAGE_TOP + 238
        r = int(30 * (0.6 + 0.4 * va))
        d.ellipse([540 - r, cy - r, 540 + r, cy + r], fill=(10, 13, 19), outline=ac, width=3)
        d.text((540, cy - 2), ex.get("vs", "VS"), font=font(24), fill=ac, anchor="mm")


def draw_bars(frame, b, lt):
    """条形对比：数值条生长 + 右侧数值。

    extras = {"rows":[{"label","value","text","strong"}], "max":30, "note":""}
    """
    ex = b.get("extras") or {}
    ac = accent(b)
    rows = ex.get("rows") or []
    d = ImageDraw.Draw(frame)
    n = max(1, len(rows))
    maxv = float(ex.get("max") or max([float(r.get("value", 0)) for r in rows] + [1]))
    rh = min(152, int((STAGE_BOT - STAGE_TOP - 46) / n))
    # 只有两行时原来从 STAGE_TOP+16 起排，下面空出 390px（观众看到"标题 + 两根条 + 一大片空"）。
    # 整块上下居中，行数少也不会让舞台下半截空着（v30）。
    block = n * rh
    top = STAGE_TOP + 16 + max(0, (STAGE_BOT - STAGE_TOP - 46 - block) // 2)
    f_lab = font(27, False)
    f_val = font(42)
    for i, r in enumerate(rows):
        y = top + i * rh
        a = clamp01((lt - i * 0.12) / 0.7)
        if a <= 0:
            continue
        val = float(r.get("value", 0))
        strong = r.get("strong", i == n - 1)
        col = ac if strong else (118, 132, 152)
        d.text((60, y), ellip(r.get("label", ""), f_lab, 690), font=f_lab, fill=(196, 205, 220))
        d.text((1020, y - 8), r.get("text") or f"{val:g}", font=f_val,
               fill=ac if strong else (226, 233, 244), anchor="ra")
        d.rounded_rectangle([60, y + 44, 940, y + 84], radius=20, fill=(30, 36, 48))
        bw = int(880 * min(1.0, val / maxv) * ease_out(a))
        if bw > 4:
            d.rounded_rectangle([60, y + 44, 60 + bw, y + 84], radius=20, fill=col)
    note = ex.get("note")
    if note:
        d.text((60, min(STAGE_BOT - 4, top + n * rh + 8)), ellip(note, font(23, False), 930),
               font=font(23, False), fill=(140, 152, 170))


def draw_kpi(frame, b, lt):
    """2–3 个关键数字并排（可 count-up）。

    extras = {"items":[{"v":"300","u":"条消息","l":"模拟环境"}], "note":""}
    """
    ex = b.get("extras") or {}
    ac = accent(b)
    items = ex.get("items") or []
    d = ImageDraw.Draw(frame)
    n = max(1, len(items))
    gap = 16
    w = (960 - gap * (n - 1)) / n
    top, h = STAGE_TOP + 30, 336
    for i, it in enumerate(items):
        a = clamp01((lt - i * 0.14) / 0.4)
        if a <= 0:
            continue
        off = int(18 * (1 - a))
        x0 = 60 + i * (w + gap)
        d.rounded_rectangle([x0, top + off, x0 + w, top + h + off], radius=20,
                            fill=(20, 26, 37), outline=(60, 72, 90), width=2)
        v = str(it.get("v", ""))
        m = re.match(r"^([+-]?)([0-9]+(?:\.[0-9]+)?)(.*)$", v)
        if m:
            sign, num, suf = m.group(1), float(m.group(2)), m.group(3)
            pr = smooth(clamp01(a * 1.7))
            dec = len(m.group(2).split(".")[1]) if "." in m.group(2) else 0
            v = sign + (f"{num * pr:.{dec}f}" if dec else f"{int(round(num * pr))}") + suf
        f, _ = fit_big(v, start=86, min_size=38, maxw=w - 44)
        d.text((x0 + w / 2, top + 104 + off), v, font=f, fill=ac, anchor="mm")
        if it.get("u"):
            d.text((x0 + w / 2, top + 178 + off), it["u"], font=font(26, False),
                   fill=(168, 180, 198), anchor="mm")
        ly = top + 238 + off
        for ln in fit_lines(it.get("l", ""), font(25, False), w - 44, 2):
            d.text((x0 + w / 2, ly), ln, font=font(25, False), fill=(150, 162, 182), anchor="mm")
            ly += 34
    note = ex.get("note")
    if note:
        d.text((60, top + h + 26), ellip(note, font(23, False), 930),
               font=font(23, False), fill=(140, 152, 170))


def draw_list(frame, b, lt):
    """清单：序号 + 标题 + 一行说明，逐行点亮。

    extras = {"items":[{"k":"连续","d":"跨群聊和 PR 保持上下文"}], "note":""}
    """
    ex = b.get("extras") or {}
    ac = accent(b)
    items = ex.get("items") or []
    d = ImageDraw.Draw(frame)
    n = max(1, len(items))
    top = STAGE_TOP + 4
    rh = min(146, int((STAGE_BOT - top) / n))
    for i, it in enumerate(items):
        y = top + i * rh
        a = clamp01((lt - i * 0.13) / 0.3)
        if a <= 0:
            continue
        off = int(10 * (1 - a))
        d.line([(60, y + rh - 2), (1020, y + rh - 2)], fill=(40, 48, 62), width=1)
        d.text((60, y + 16 + off), f"{i + 1:02d}", font=font(30), fill=ac)
        d.text((140, y + 8 + off), ellip(it.get("k", ""), font(40), 840),
               font=font(40), fill=(238, 243, 250))
        if it.get("d"):
            d.text((140, y + 70 + off), ellip(it["d"], font(24, False), 840),
                   font=font(24, False), fill=(152, 164, 182))
    note = ex.get("note")
    if note:
        d.text((60, top + n * rh + 6), ellip(note, font(23, False), 930),
               font=font(23, False), fill=(136, 148, 166))


TONE_COLORS = {
    "dead": (255, 132, 118),
    "pivot": (255, 196, 110),
    "exit": (128, 206, 255),
    "good": (126, 220, 170),
}


def _tone(tone, ac):
    return TONE_COLORS.get(str(tone or ""), ac)


def _table_title(d, ex, ac):
    """表格上方的标题/备注；返回表格起点 y。"""
    title = ex.get("title")
    note = ex.get("note")
    if not title and not note:
        return STAGE_TOP + 8
    if title:
        f = font(29)
        d.text((60, STAGE_TOP + 6), ellip(str(title), f, 700), font=f,
               fill=(236, 242, 250))
        bb = d.textbbox((60, STAGE_TOP + 6), str(title), font=f)
        d.rectangle([60, bb[3] + 8, 104, bb[3] + 12], fill=ac)
    if note:
        nf = font(21, False)
        d.text((1020, STAGE_TOP + 14), ellip(str(note), nf, 400), font=nf,
               fill=(140, 152, 170), anchor="ra")
    return STAGE_TOP + 56


def _table_grid(frame, b, lt, ex):
    """标准表格：表头 + 行 + 可选序号；ledger 把第 2 列放大成主数字。

    extras = {"style":"roster|ledger","title","note","index":true,
              "columns":["赛道","公司","结局"],
              "widths":[0.26,0.34,0.40],
              "rows":[{"cells":[...],"tone":"dead|pivot|exit"}],
              "note":"..."}
    """
    ac = accent(b)
    d = ImageDraw.Draw(frame)
    cols = ex.get("columns") or []
    rows = ex.get("rows") or []
    cells_max = max([len(r.get("cells") or []) for r in rows] + [0])
    ncol = max(1, len(cols), cells_max)
    n = max(1, len(rows))
    top = _table_title(d, ex, ac)
    header_h = 44 if cols else 0
    avail = STAGE_BOT - top - header_h - 6
    ledger = str(ex.get("style") or "") == "ledger"
    row_h = min(116 if ledger else 96, max(34, int(avail / n)))
    idx = bool(ex.get("index"))
    index_w = 56 if idx else 0
    x0, x1 = 60, 1020
    total_w = (x1 - x0) - index_w
    widths = list(ex.get("widths") or [1.0] * ncol)
    widths = (widths + [1.0] * ncol)[:ncol]
    if sum(widths) <= 0:
        widths = [1.0] * ncol
    ws = [w / sum(widths) * total_w for w in widths]
    xs = [x0 + index_w]
    for w in ws:
        xs.append(xs[-1] + w)
    if cols:
        d.rounded_rectangle([x0, top, x1, top + header_h], radius=14,
                            fill=(28, 34, 47), outline=(52, 64, 82), width=1)
        for j, c in enumerate(cols):
            fh = font(21, False)
            d.text((xs[j] + 14, top + header_h / 2), ellip(str(c), fh, ws[j] - 26),
                   font=fh, fill=(150, 163, 182), anchor="lm")
    base = top + header_h
    for i, r in enumerate(rows):
        y = base + i * row_h
        a = clamp01((lt - i * 0.035) / 0.22)
        if a <= 0:
            continue
        off = int(6 * (1 - a))
        fill = (21, 27, 39) if i % 2 == 0 else (16, 21, 31)
        d.rectangle([x0 + 1, y + off, x1 - 1, y + row_h + off - 2], fill=fill)
        d.line([(x0 + 1, y + row_h + off - 2), (x1 - 1, y + row_h + off - 2)],
               fill=(36, 44, 58), width=1)
        if idx:
            d.text((x0 + 16, y + row_h / 2 + off), f"{i + 1:02d}",
                   font=font(20, False), fill=(106, 120, 141), anchor="lm")
        cells = r.get("cells") or []
        tone = _tone(r.get("tone"), ac)
        for j in range(min(ncol, len(cells))):
            cell = str(cells[j])
            if ledger and j == 1:
                f, col = font(38), ac
            elif j == 1:
                f, col = font(25), (238, 244, 251)
            elif j == 0:
                f, col = font(23, False), (170, 182, 200)
            else:
                f, col = font(23, False), (206, 214, 228)
            if j == ncol - 1 and r.get("tone"):
                col = tone
            d.text((xs[j] + 14, y + row_h / 2 + off), ellip(cell, f, ws[j] - 28),
                   font=f, fill=col, anchor="lm")
    note = ex.get("note")
    if note:
        d.text((60, STAGE_BOT - 6), ellip(str(note), font(22, False), 930),
               font=font(22, False), fill=(140, 152, 170))


def _table_cards(frame, b, lt, ex):
    """卡片表：每行一张横卡，适合 2–3 家公司的“同类死法”清单。

    extras = {"style":"cards","title","rows":[
        {"head":"OpenAI Atlas","sub":"AI 浏览器 · 存活 292 天后下线",
         "tag":"入口","tone":"dead"}]}
    """
    ac = accent(b)
    d = ImageDraw.Draw(frame)
    rows = ex.get("rows") or []
    top = _table_title(d, ex, ac)
    n = max(1, len(rows))
    gap = 14
    avail = STAGE_BOT - top - 6
    ch = min(196, max(112, int((avail - gap * (n - 1)) / n)))
    for i, r in enumerate(rows):
        a = clamp01((lt - i * 0.12) / 0.3)
        if a <= 0:
            continue
        y = top + i * (ch + gap)
        off = int(14 * (1 - a))
        tone = _tone(r.get("tone"), ac)
        d.rounded_rectangle([60, y + off, 1020, y + ch + off], radius=20,
                            fill=(20, 26, 38), outline=(54, 66, 84), width=2)
        d.rounded_rectangle([60, y + off + 18, 71, y + ch + off - 18], radius=5,
                            fill=tone)
        tag = r.get("tag")
        if tag:
            tf = font(20, False)
            tw = tf.getlength(str(tag)) + 24
            d.rounded_rectangle([1000 - tw, y + off + 18, 1000, y + off + 52],
                                radius=17,
                                fill=(int(tone[0] * 0.13) + 10, int(tone[1] * 0.13) + 10,
                                      int(tone[2] * 0.13) + 14),
                                outline=tone, width=1)
            d.text((1000 - tw + 12, y + off + 35), str(tag), font=tf, fill=tone,
                   anchor="lm")
        hf = font(36)
        d.text((94, y + off + 22), ellip(str(r.get("head", "")), hf, 780), font=hf,
               fill=(240, 245, 252))
        sf = font(24, False)
        yy = y + off + 84
        for ln in fit_lines(str(r.get("sub", "")), sf, 860, 2):
            d.text((94, yy), ln, font=sf, fill=(168, 180, 198))
            yy += 34
    note = ex.get("note")
    if note:
        d.text((60, STAGE_BOT - 6), ellip(str(note), font(22, False), 930),
               font=font(22, False), fill=(140, 152, 170))


def _table_chips(frame, b, lt, ex):
    """分类表：左边是“死法”，右边是公司名药丸。适合“四种死法 × 公司”速查。

    extras = {"style":"chips","title","split_after":4,"rows":[
        {"label":"功能被模型原生吸收",
         "items":["OpenAI Atlas","Notion Mail","Relay"],"tone":"main"}]}
    """
    ac = accent(b)
    d = ImageDraw.Draw(frame)
    rows = ex.get("rows") or []
    top = _table_title(d, ex, ac)
    n = max(1, len(rows))
    rh = min(90, max(44, int((STAGE_BOT - top - 6) / n)))
    split = ex.get("split_after")
    for i, r in enumerate(rows):
        a = clamp01((lt - i * 0.06) / 0.25)
        if a <= 0:
            continue
        y = top + i * rh
        off = int(8 * (1 - a))
        if split is not None and i == int(split):
            d.line([(60, y), (1020, y)], fill=(72, 84, 102), width=2)
        d.line([(60, y + rh - 2), (1020, y + rh - 2)], fill=(38, 46, 60), width=1)
        tone = ac if str(r.get("tone") or "main") != "side" else (150, 162, 180)
        lf = font(23, False)
        lines = fit_lines(str(r.get("label", "")), lf, 270, 2)
        ty = y + max(0, (rh - len(lines) * 30) // 2) + off
        for ln in lines:
            d.text((60, ty), ln, font=lf, fill=tone)
            ty += 30
        items = r.get("items") or []
        csize = 20
        cf = font(csize, False)
        while items and csize > 15 and (
                sum(cf.getlength(str(it)) + 26 for it in items)
                + 10 * (len(items) - 1) > 650):
            csize -= 1
            cf = font(csize, False)
        x = 370
        cy = y + max(8, (rh - 34) // 2) + off
        for it in items:
            tw = cf.getlength(str(it)) + 26
            d.rounded_rectangle([x, cy, x + tw, cy + 34], radius=17,
                                fill=(int(tone[0] * 0.12) + 10, int(tone[1] * 0.12) + 10,
                                      int(tone[2] * 0.12) + 14),
                                outline=tone, width=1)
            d.text((x + 13, cy + 17), str(it), font=cf, fill=(232, 239, 248),
                   anchor="lm")
            x += tw + 10
    note = ex.get("note")
    if note:
        d.text((60, STAGE_BOT - 6), ellip(str(note), font(22, False), 930),
               font=font(22, False), fill=(140, 152, 170))


def draw_table(frame, b, lt):
    """表格版式（v45）：roster / ledger / cards / chips 四种模板。

    extras 的公共字段：style / title / note / rows。
      · roster：行多（8–12 行），表头 + 序号 + 3 列，适合“名单/对照表”；
      · ledger：第 2 列放大成主数字，适合“规模 vs 结局”；
      · cards ：每行一张卡，适合 2–3 家公司的同类死法；
      · chips ：左分类 + 右公司药丸，适合“死法 × 公司”分类速查。
    表格都自带按行入场；整帧固定不推近，靠光扫（全片周期）保证编码时不冻结。
    """
    ex = b.get("extras") or {}
    style = str(ex.get("style") or "roster")
    if style == "cards":
        _table_cards(frame, b, lt, ex)
    elif style == "chips":
        _table_chips(frame, b, lt, ex)
    else:
        _table_grid(frame, b, lt, ex)


def draw_terminal(frame, b, lt):
    """终端 / PR 卡：窗口标题 + diff 行 + 状态徽章。

    extras = {"title","lines":[{"k":"add|del|ctx|meta","t":"..."}],
              "status":"已合并","note":""}
    """
    ex = b.get("extras") or {}
    ac = accent(b)
    d = ImageDraw.Draw(frame)
    x0, y0, x1 = 60, STAGE_TOP, 1020
    rows = (ex.get("lines") or [])[:9]
    lh = 40
    # 窗口高度跟着 diff 行数走：行少就不要留一大块空面板
    y1 = y0 + 82 + lh * max(3, len(rows)) + 84
    d.rounded_rectangle([x0, y0, x1, y1], radius=18, fill=(13, 17, 23),
                        outline=(54, 66, 84), width=2)
    d.rounded_rectangle([x0, y0, x1, y0 + 54], radius=18, fill=(24, 30, 38))
    d.rectangle([x0, y0 + 34, x1, y0 + 54], fill=(24, 30, 38))
    for i, c in enumerate(((255, 95, 86), (255, 189, 46), (39, 201, 63))):
        d.ellipse([x0 + 20 + i * 24, y0 + 19, x0 + 32 + i * 24, y0 + 31], fill=c)
    d.text((x0 + 110, y0 + 15), ellip(ex.get("title", "Terminal"), font(24, False), 760),
           font=font(24, False), fill=(168, 180, 198))
    f = font(24, False)
    yy = y0 + 82
    for i, ln in enumerate(rows):
        a = clamp01((lt - 0.1 - i * 0.05) / 0.18)
        if a <= 0:
            break
        k = ln.get("k", "ctx")
        txt = ln.get("t", "")
        if k == "add":
            d.rectangle([x0 + 8, yy - 5, x1 - 8, yy + lh - 9], fill=(20, 44, 30))
            fill, prefix = (150, 232, 168), "+ "
        elif k == "del":
            d.rectangle([x0 + 8, yy - 5, x1 - 8, yy + lh - 9], fill=(52, 24, 28))
            fill, prefix = (255, 160, 160), "- "
        elif k == "meta":
            fill, prefix = (120, 205, 225), ""
        else:
            fill, prefix = (168, 178, 194), "  "
        d.text((x0 + 22, yy), ellip(prefix + txt, f, x1 - x0 - 52), font=f, fill=fill)
        yy += lh
    st = ex.get("status")
    if st:
        a = clamp01((lt - 0.6) / 0.25)
        if a > 0:
            sf = font(26)
            bw = sf.getlength(st) + 40
            bx, by = x1 - 30 - bw, y1 - 68
            d.rounded_rectangle([bx, by, bx + bw, by + 46], radius=23,
                                fill=(int(ac[0] * 0.18), int(ac[1] * 0.18), int(ac[2] * 0.18)),
                                outline=ac, width=2)
            d.text((bx + 20, by + 22), st, font=sf, fill=ac, anchor="lm")
    if ex.get("note"):
        d.text((x0 + 2, y1 + 14), ellip(ex["note"], font(23, False), 940),
               font=font(23, False), fill=(146, 158, 176))


def draw_quote(frame, b, lt):
    """长引语：左侧竖条 + 出处，适合官方原话/金句。

    extras = {"text":"...","by":"Super-agent 官方哲学"}
    """
    ex = b.get("extras") or {}
    ac = accent(b)
    d = ImageDraw.Draw(frame)
    text = ex.get("text") or b.get("big") or ""
    # 引语是整段话，不能按“单行塞进 860px”去缩字号（会缩到 44px 还把句号甩到下一行）。
    # 按最多 3 行反推字号，并保证最后一行不是孤零零的标点。
    # 72px 在 1080 宽的竖屏里只有 6 字宽，读起来像「注释」不像「金句」；
    # 抬到 88px（3 行内放不下会自动回落），与 200px 的卡片大字之间有个明确的档位差。
    size = 54 if has_win(b) else 88
    while size > 40:
        f = font(size)
        lines = wrap_cjk(text, f, 860)
        tail = lines[-1].strip("。！？，、；：") if lines else ""
        if len(lines) <= 3 and (len(lines) == 1 or len(tail) >= 3):
            break
        size -= 4
    f = font(size)
    lines = fit_lines(text, f, 860, 3 if has_win(b) else 4)
    lh = int(size * 1.44)
    total = lh * len(lines)
    # 没有 big 时整块引语占满大字区 + 舞台区，不要顶在 536 以下留一大片空
    if has_win(b):
        top = 150
    else:
        top = 420 if not b.get("big") else STAGE_TOP + 20
    y = top if has_win(b) else top + max(0, (STAGE_BOT - top - 120 - total) // 2)
    p = ease_out(clamp01(lt / 0.4))
    bar_h = int((total + 6) * p)
    d.rectangle([58, y - 8, 64, y - 8 + bar_h], fill=ac)
    for i, ln in enumerate(lines):
        la = clamp01((lt - i * 0.07) / 0.25)
        if la <= 0:
            break
        d.text((98, y), ln, font=f, fill=(240, 245, 252),
               stroke_width=3, stroke_fill=(4, 6, 10))
        y += lh
    by = ex.get("by")
    if by:
        ba = clamp01((lt - 0.5) / 0.3)
        if ba > 0:
            d.text((98, y + 22), "—— " + by, font=font(26, False),
                   fill=(150, 162, 182))


STAGE_DRAW = {
    "chat": draw_chat,
    "layers": draw_layers,
    "flow": draw_flow,
    "compare": draw_compare,
    "bars": draw_bars,
    "kpi": draw_kpi,
    "list": draw_list,
    "terminal": draw_terminal,
    "quote": draw_quote,
    "table": draw_table,
}


def clip_frame_image(b, lt):
    """按 beat 时长线性取一帧片段（和 clip_card / clip_phone_card 同一套取帧规则）。"""
    cid = b["clip"]
    meta = clip_meta(cid)
    n = int(meta["frames"])
    dur = max(0.2, float(b.get("duration") or 1.0))
    idx = int(min(n - 1, max(0.0, lt / dur) * n)) + 1
    return Image.open(CLIPS / cid / f"f_{idx:04d}.jpg").convert("RGB")


def cover_card(frame, b, lt):
    """竖幅照片/竖屏片段整屏铺满（cover），上下渐变 scrim 给大字和字幕让位。

    近 9:16 的素材放进 16:9 卡片会在两侧留几百像素空；整屏 cover 只裁掉几个百分点。
    带 `clip` 时逐帧取片段帧（9:16 现场视频），画面自己在动；整帧位置固定，不做按拍推近。
    """
    if b.get("clip") and (CLIPS / b["clip"] / "meta.json").exists():
        src = clip_frame_image(b, lt)
        img = src if src.size == (W, H) else ImageOps.fit(src, (W, H), method=Image.LANCZOS)
    else:
        src = fg_for(b["img"])
        img = ImageOps.fit(src, (W, H), method=Image.LANCZOS)
    arr = np.asarray(img.resize((90, 160), Image.BILINEAR), dtype=np.float32)
    mean = float(arr.mean())
    base = int(min(120, max(45, 30 + (mean - 60) * 0.55)))
    ys = np.arange(H, dtype=np.float32)
    top_a = (base + 175) * np.clip((700 - ys) / 700.0, 0, 1) ** 0.95
    bot_a = (base + 150) * np.clip((ys - 1150) / (H - 1150.0), 0, 1) ** 1.25
    alpha = np.clip(base + np.maximum(top_a, bot_a), 0, 232).astype(np.uint8)
    rows = Image.fromarray(np.repeat(alpha[:, None], W, axis=1), "L")
    frame.paste(Image.composite(Image.new("RGB", (W, H), (5, 5, 7)), img, rows), (0, 0))
    return frame


CLIPS = BASE / "clips"
_CLIP_META = {}


def clip_meta(cid):
    if cid not in _CLIP_META:
        _CLIP_META[cid] = json.loads(
            (CLIPS / cid / "meta.json").read_text(encoding="utf-8"))
    return _CLIP_META[cid]


def clip_card(frame, b, lt, y=540, h=608):
    """把原片镜头按 beat 时长线性铺进图片卡（静音 B-roll）。

    不做循环、不在结尾冻结：整段素材按 beat 时长映射，短素材自然放慢，
    每帧都在动。推近交给素材本身；整帧位置固定（v53 起镜头不再套整帧 slow_zoom）。
    """
    cid = b["clip"]
    meta = clip_meta(cid)
    n = int(meta["frames"])
    dur = max(0.2, float(b.get("duration") or 1.0))
    idx = int(min(n - 1, max(0.0, lt / dur) * n)) + 1
    im = Image.open(CLIPS / cid / f"f_{idx:04d}.jpg").convert("RGB")
    if im.size != (W, h):
        im = im.resize((W, h), Image.LANCZOS)
    frame.paste(im, (0, y))
    d = ImageDraw.Draw(frame)
    d.rectangle([0, y, W, y + 3], fill=accent(b))
    return frame


_WIDE = {}


def clip_is_wide(cid):
    """片段的画幅决定「视频+文字」的做法：宽片段进窗口，竖片段只当模糊底。"""
    if cid not in _WIDE:
        try:
            _WIDE[cid] = Image.open(CLIPS / cid / "f_0001.jpg").width > 900
        except Exception:
            _WIDE[cid] = False
    return _WIDE[cid]


def has_win(b):
    cid = b.get("clip") or ""
    return bool(cid) and b["layout"] in (CLIP_WINDOW_LAYOUTS | CLIP_BG_LAYOUTS) \
        and clip_is_wide(cid)


def clip_bg_fill(b, lt, dim=0.62, stage=True):
    """图表版式的整屏底：9:16 铺满 + 高斯模糊 + 压暗，只保留「画面在动」。"""
    cid = b["clip"]
    meta = clip_meta(cid)
    n = int(meta["frames"])
    dur = max(0.2, float(b.get("duration") or 1.0))
    idx = int(min(n - 1, max(0.0, lt / dur) * n)) + 1
    im = Image.open(CLIPS / cid / f"f_{idx:04d}.jpg").convert("RGB")
    im = ImageOps.fit(im, (W, H), method=Image.LANCZOS).filter(
        ImageFilter.GaussianBlur(26))
    im = ImageEnhance.Brightness(im).enhance(dim)
    ys = np.arange(H, dtype=np.float32)
    a = 0.22 * (1 - np.clip(ys / 240.0, 0, 1))
    a += 0.55 * np.clip((ys - 1150) / 170.0, 0, 1)
    a += 0.30 * np.clip((ys - 470) / 120.0, 0, 1) * (1 - np.clip((ys - 1150) / 100.0, 0, 1))
    a = np.clip(a, 0, 0.86)
    rows = Image.fromarray(np.repeat((a * 255).astype(np.uint8)[:, None], W, axis=1), "L")
    return Image.composite(Image.new("RGB", (W, H), (4, 6, 10)), im, rows)


def clip_window(frame, b, lt):
    """文字类版式底下的「满幅原片窗口」：1080×764，按原始画幅贴，不裁不拉伸。

    画面上方留给大字（y≈130–420），下方留给字幕（y≈1400）。窗口本身自带
    逐帧推进；整帧位置固定，不套按拍推近。
    """
    cid = b["clip"]
    meta = clip_meta(cid)
    n = int(meta["frames"])
    dur = max(0.2, float(b.get("duration") or 1.0))
    idx = int(min(n - 1, max(0.0, lt / dur) * n)) + 1
    im = Image.open(CLIPS / cid / f"f_{idx:04d}.jpg").convert("RGB")
    if im.size != (W, WIN_H):
        im = ImageOps.fit(im, (W, WIN_H), method=Image.LANCZOS)
    frame.paste(im, (0, WIN_Y))
    d = ImageDraw.Draw(frame)
    d.rectangle([0, WIN_Y, W, WIN_Y + 3], fill=accent(b))
    d.rectangle([0, WIN_Y, 2, WIN_Y + WIN_H], fill=(30, 36, 48))
    d.rectangle([0, WIN_Y + WIN_H - 2, W, WIN_Y + WIN_H], fill=(18, 22, 30))
    return frame


def clip_phone_card(frame, b, lt, y=470):
    """竖屏/竖构图片段：整帧进「设备卡」，**不裁高度**。

    手机录屏（600×800）和从 16:9 里裁出来的竖构图资产卡（400×640）都走这里：
    片段帧按原比例摆放，圆角 + 描边 + 投影，看上去是一块屏幕，而不是被切掉一截的截图。
    片段帧的分辨率就是卡片尺寸（`make_clips.py` 的 `CLIP_SIZE` 决定），这里不再缩放。
    """
    cid = b["clip"]
    meta = clip_meta(cid)
    n = int(meta["frames"])
    dur = max(0.2, float(b.get("duration") or 1.0))
    idx = int(min(n - 1, max(0.0, lt / dur) * n)) + 1
    im = Image.open(CLIPS / cid / f"f_{idx:04d}.jpg").convert("RGB")
    w, h = im.size
    x = (W - w) // 2
    # 投影
    pad = 30
    mask = Image.new("L", (w + pad * 2, h + pad * 2), 0)
    ImageDraw.Draw(mask).rectangle([pad, pad, pad + w - 1, pad + h - 1], fill=105)
    mask = mask.filter(ImageFilter.GaussianBlur(16))
    frame.paste((0, 0, 0), (x - pad, y - pad + 10), mask)
    # 圆角 + 描边
    rad = 26
    rmask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(rmask).rounded_rectangle([0, 0, w - 1, h - 1], radius=rad, fill=255)
    frame.paste(im, (x, y), rmask)
    d = ImageDraw.Draw(frame)
    d.rounded_rectangle([x, y, x + w - 1, y + h - 1], radius=rad,
                        outline=(84, 96, 116), width=2)
    d.rectangle([x, y, W - x, y + 3], fill=accent(b))
    return frame


def draw_diptych(frame, b, lt):
    """左右对照：两张图并排 + 各自标签，讲「换装前 / 换装后」。

    extras = {"left": {"img","label"},"right": {"img","label"},"note":""}
    两张图按同高摆放（等高更整齐），各自带 1px 描边和标签下划线。
    图从片段里抽：`ffmpeg -ss <t> -i src -frames:v 1 -vf crop=w:h:x:y -y assets/x.png`
    """
    ex = b.get("extras") or {}
    ac = accent(b)
    d = ImageDraw.Draw(frame)
    y0, h = 508, 650
    sides = []
    for key in ("left", "right"):
        c = ex.get(key) or {}
        src = fg_for(c["img"])
        nw = max(1, int(round(src.width * h / src.height)))
        sides.append((src.resize((nw, h), Image.LANCZOS), nw, c))
    gap = ex.get("gap", 34)
    total = sum(nw for _, nw, _ in sides) + gap
    # 两张偏宽的图并排会超出 1080：按比例缩到安全区，否则左右各被切掉一截，
    # 连标签都跟着出画（实测 0.906 + 1.209 两张 → 1409px > 1080）。
    if total > W - 120:
        k = (W - 120 - gap) / max(1, sum(nw for _, nw, _ in sides))
        h = max(1, int(round(h * k)))
        sides = [(art.resize((max(1, int(round(w0 * k))), h), Image.LANCZOS),
                  max(1, int(round(w0 * k))), c) for art, w0, c in sides]
        total = sum(nw for _, nw, _ in sides) + gap
    x = (W - total) // 2
    for i, (art, nw, c) in enumerate(sides):
        p = ease_out(clamp01((lt - i * 0.18) / 0.36))
        off = int(16 * (1 - p))
        lab = c.get("label") or ""
        if lab:
            draw_eyebrow(d, x, y0 - 46 + off, lab, 27, (208, 216, 228), ac)
        frame.paste(art, (x, y0 + off))
        d.rectangle([x, y0 + off, x + nw - 1, y0 + h + off - 1],
                    outline=(74, 84, 100), width=2)
        x += nw + gap
    note = ex.get("note")
    if note:
        d.text((60, y0 + h + 26), ellip(note, font(23, False), 940),
               font=font(23, False), fill=(142, 154, 172))
    return frame


def poster_card(frame, b, lt, prog=0.0, y=540, h=800, t_abs=None):
    """竖构图插画（原图左右大片空白）：卡片按插画比例收窄，让图铺满卡片。

    宽卡片 contain 一张 0.73 比例的竖图，两侧会剩几百像素的空，观众看到的是
    “一张纸上画了个小人”。改成窄卡片后插画顶到卡片四边，留白交给深色背景；
    前提是先用 image_margins.py 把原图的空白边裁掉（比例已是内容比例）。
    t_abs 给定时用全局时间连续机位（跨拍不重置）；None 保留旧的按 beat 推近。
    """
    src = fg_for(b["img"])
    nw = max(1, int(round(src.width * h / src.height)))
    # 竖卡也让它自己在动：先按 1.12 倍画好，再按全局时间裁连续视口
    aw, ah = int(nw * 1.12), int(h * 1.12)
    art = src.resize((aw, ah), Image.LANCZOS)
    if t_abs is not None:
        box = image_card_box(b, t_abs, aw, ah)
    else:
        z = 1.0 + 0.12 * prog
        vw, vh = aw / z, ah / z
        box = motion_box(aw, ah, vw, vh, prog, "push")
    art = art.crop(box).resize((nw, h), Image.BILINEAR)
    x = (W - nw) // 2
    pad = 26
    mask = Image.new("L", (nw + pad * 2, h + pad * 2), 0)
    ImageDraw.Draw(mask).rectangle([pad, pad, nw + pad, h + pad], fill=125)
    mask = mask.filter(ImageFilter.GaussianBlur(14))
    frame.paste((0, 0, 0), (x - pad, y - pad + 8), mask)
    frame.paste(art, (x, y))
    d = ImageDraw.Draw(frame)
    # 不加顶部强调条：它离大标题下划线只有十几像素，会看成“两条线”
    d.rectangle([x, y, x + nw - 1, y + h - 1], outline=(74, 84, 100), width=2)
    return frame


_CARD = {}


def card_image(b, y, h):
    """卡片（含填底 + 缩放后的配图）一次算好缓存。

    原来每帧都重做 LANCZOS 缩放 + 整幅高斯模糊 + alpha_composite：一个图片镜头
    约 40ms/帧，而这些东西对同一个 beat 完全不变。缓存后单帧 ~4ms。
    """
    key = (b["img"], y, h)
    if key in _CARD:
        return _CARD[key]
    src = fg_for(b["img"])
    scale = min(W / src.width, h / src.height)
    nw, nh = max(1, int(round(src.width * scale))), max(1, int(round(src.height * scale)))
    card = Image.new("RGB", (W, h), (13, 17, 25))
    if (nw, nh) != (W, h):
        gap = h - nh
        if gap > h * 0.28:
            # 3:1、4:1 这种超宽横幅：同图 cover 要放大 2 倍以上，模糊填充会被拉成
            # 一片刺眼色块，像渲染故障。改用深色卡底 + 上下两条细边。
            md = ImageDraw.Draw(card)
            md.rectangle([0, 0, W, 1], fill=(52, 62, 80))
            md.rectangle([0, h - 1, W, h], fill=(52, 62, 80))
        else:
            cover = ImageOps.fit(src, (W, h), method=Image.LANCZOS).filter(
                ImageFilter.GaussianBlur(max(16, int(h * 0.10))))
            shade = Image.new("RGBA", (W, h), (0, 0, 0, 150))
            card.paste(Image.alpha_composite(cover.convert("RGBA"), shade).convert("RGB"), (0, 0))
    card.paste(src.resize((nw, nh), Image.LANCZOS), ((W - nw) // 2, (h - nh) // 2))
    _CARD[key] = card
    return card


MOTION_MODES = ("push", "pan_l", "push", "pan_r", "pull", "pan_up")
_CARD_BIG = {}


_CARD_PHASE = {}


def _card_phase(img_key):
    """按图片名给一个固定的机位相位，同一张图的取景跨拍连续。"""
    if img_key not in _CARD_PHASE:
        _CARD_PHASE[img_key] = (zlib.crc32(img_key.encode("utf-8")) % 628) / 100.0
    return _CARD_PHASE[img_key]


def image_card_box(b, t_abs, bw, bh):
    """卡片内画面的连续机位（全局时间驱动，不按 beat 重置）。

    旧版每拍从 push 的 1.0 或 pan 的 1.10 重新起；同一张图连续两拍时，
    切点会让画面在卡片里缩放/平移跳一下（最多 13%）。改成全局时间上的慢速
    正弦后，卡片窗口位置固定、同一张图跨拍取景连续，切点只剩标题/字幕/配图切换。
    """
    ph = _card_phase(b.get("img") or "")
    tau = math.tau
    z = 1.065 + 0.025 * math.sin(tau * t_abs / 13.0 + ph)          # 1.04–1.09
    ux = 0.28 * math.sin(tau * t_abs / 17.0 + ph * 1.7 + 0.9)
    uy = 0.22 * math.sin(tau * t_abs / 11.0 + ph * 0.6 + 2.1)
    vw, vh = bw / z, bh / z
    cx = bw / 2.0 + ux * 0.5 * (bw - vw)
    cy = bh / 2.0 + uy * 0.5 * (bh - vh)
    x0 = min(max(0.0, cx - vw / 2.0), bw - vw)
    y0 = min(max(0.0, cy - vh / 2.0), bh - vh)
    return (int(round(x0)), int(round(y0)),
            int(round(x0 + vw)), int(round(y0 + vh)))


def beat_motion(b):
    """按 beat id 稳定地挑一种机位运动：推近 / 拉远 / 左右横移 / 上摇。

    原来所有镜头都是同一个 3.5% 推近，观众 30 秒就看出"这是静止图"；
    换成六种运动轮换后，同样 13 张图看起来像 13 个机位。
    """
    key = b.get("id") or ""
    return MOTION_MODES[sum((i + 1) * ord(c) for i, c in enumerate(key)) % len(MOTION_MODES)]


def card_composite_big(b, y, h, gap=1.22):
    """卡片内容先按 1.22 倍画好（填底 + 清晰图），之后每帧只做 crop+resize。"""
    key = ("big", b["img"], y, h)
    if key not in _CARD_BIG:
        base = card_image(b, y, h)
        _CARD_BIG[key] = base.resize((int(W * gap), int(h * gap)), Image.LANCZOS)
    return _CARD_BIG[key]


def motion_box(bw, bh, vw, vh, prog, mode):
    """在 bw×bh 的底图上取一个 vw×vh、随 prog 运动的视口（返回整数 box）。"""
    if vw > bw:
        vw = bw
    if vh > bh:
        vh = bh
    cx, cy = bw / 2.0, bh / 2.0
    if mode == "pan_l":
        cx = bw / 2.0 + (0.5 - prog) * (bw - vw) * 0.55
    elif mode == "pan_r":
        cx = bw / 2.0 + (prog - 0.5) * (bw - vw) * 0.55
    elif mode == "pan_up":
        cy = bh / 2.0 + (0.5 - prog) * (bh - vh) * 0.55
    x0 = min(max(0.0, cx - vw / 2.0), bw - vw)
    y0 = min(max(0.0, cy - vh / 2.0), bh - vh)
    return (int(round(x0)), int(round(y0)),
            int(round(x0 + vw)), int(round(y0 + vh)))


def image_card(frame, b, lt, prog=0.0, y=540, h=608, zoom_max=0.10, duration=None,
               t_abs=None):
    """整图按比例放进卡片，并且**卡片内部的画面自己在动**。

    contain 摆放（不裁、不拉变形、保留图上的说明文字）；外面这层底图是 1.22 倍，
    每帧从这里裁一个会推近/横移的视口，所以一张静态插画看起来像一段推轨镜头。
    t_abs 给定时用全局时间的连续机位（image_card_box），切镜头不重置取景；
    t_abs=None 保留旧的按 beat 机位（仅预览/兼容用）。
    """
    src = card_composite_big(b, y, h)
    bw, bh = src.size
    if t_abs is not None:
        box = image_card_box(b, t_abs, bw, bh)
    else:
        mode = beat_motion(b)
        if mode == "push":
            z = 1.0 + 0.13 * prog
        elif mode == "pull":
            z = 1.13 - 0.13 * prog
        elif mode == "pan_up":
            z = 1.13
        else:                       # pan_l / pan_r
            z = 1.10
        vw, vh = bw / z, (h * 1.22) / z
        box = motion_box(bw, bh, vw, vh, prog, mode)
    frame.paste(src.crop(box).resize((W, h), Image.BILINEAR), (0, y))
    d = ImageDraw.Draw(frame)
    d.rectangle([0, y, W, y + 3], fill=accent(b))
    return frame


# ---------------------------------------------------------------- listen（原声镜头）
# 这条片子的核心是"让人真的听见机器"。纯听镜头不能是一块静止画面：
#   · 上半屏：原片按 1.0× 同步播放（make_clips 的区间 = 音频区间，帧数 = 秒数×30）
#   · 中间：一条**按真实波形画的**示波器带（make_scope.py），播放头固定，波形往后滚
#   · 下面：3–5 个字的大字，只给一句判断；没有字幕
LISTEN_WIN_Y, LISTEN_WIN_H = 296, 620
SCOPE_Y, SCOPE_H = 1024, 300


def _scope_meta(cid):
    return json.loads((CLIPS / cid / "scope.json").read_text(encoding="utf-8"))


def listen_scope(frame, b, lt):
    """示波器带：全段铺满 1080，播放头按进度从左扫到右。

    已经听过的一段是亮的，还没到的是暗的（两张预渲染的图切着贴，不逐帧滤镜）；
    播放头处画一条亮线 + 一个发光块，让"声音正在经过"这件事看得见。
    """
    cid = b["clip"]
    dur = max(0.4, float(b["end"] - b["start"]))
    prog = clamp01(lt / dur)
    # 一拍可能是"一段连续原声"的后半截（01_02 / 01_03 是 7.5 秒切成两拍）：
    # 两拍用同一张带子、只把扫描区间接上，面板就不会在中途"清零重来"。
    sc = (b.get("extras") or {}).get("scope") or {}
    p0 = float(sc.get("p0", 0.0))
    p1 = float(sc.get("p1", 1.0))
    frac = p0 + (p1 - p0) * prog
    px = max(0, min(W, int(round(frac * W))))
    bright = Image.open(CLIPS / cid / "scope.png").convert("RGB")
    dim = Image.open(CLIPS / cid / "scope_dim.png").convert("RGB")
    frame.paste(dim, (0, SCOPE_Y))
    if px > 0:
        frame.paste(bright.crop((0, 0, px, SCOPE_H)), (0, SCOPE_Y))
    d = ImageDraw.Draw(frame)
    # 播放头
    d.rectangle([px - 1, SCOPE_Y, px + 1, SCOPE_Y + SCOPE_H], fill=(255, 255, 255))
    d.polygon([(px - 9, SCOPE_Y), (px + 9, SCOPE_Y), (px, SCOPE_Y + 13)],
              fill=(255, 255, 255))
    d.rectangle([0, SCOPE_Y - 3, W, SCOPE_Y - 1], fill=(52, 68, 88))
    d.rectangle([0, SCOPE_Y + SCOPE_H, W, SCOPE_Y + SCOPE_H + 2], fill=(52, 68, 88))


def draw_listen(frame, b, lt):
    """原声镜头：画面在动、波形在滚、只有 3–5 个字。"""
    ac = accent(b)
    ex = b.get("extras") or {}
    dur = max(0.4, float(b["end"] - b["start"]))
    prog = clamp01(lt / dur)
    d = ImageDraw.Draw(frame)

    # 上半屏：原片整幅（与音频同一区间，1.0×）
    src = clip_frame_image(b, lt)
    if src.size != (W, LISTEN_WIN_H):
        src = ImageOps.fit(src, (W, LISTEN_WIN_H), method=Image.LANCZOS)
    frame.paste(src, (0, LISTEN_WIN_Y))
    d.rectangle([0, LISTEN_WIN_Y - 3, W, LISTEN_WIN_Y - 1], fill=ac)
    d.rectangle([0, LISTEN_WIN_Y + LISTEN_WIN_H, W, LISTEN_WIN_H + LISTEN_WIN_Y + 2],
                fill=(30, 38, 50))
    # REC：一个会闪的红点 + 原声标签，告诉观众"这不是配乐"
    blink = 1.0 if (lt % 1.0) < 0.62 else 0.25
    rx, ry = 26, LISTEN_WIN_Y + 20
    d.rounded_rectangle([rx - 10, ry - 8, rx + 232, ry + 46], radius=10,
                        fill=(10, 12, 16))
    red = (int(255 * blink), 42, 42)
    d.ellipse([rx + 6, ry + 12, rx + 22, ry + 28], fill=red)
    d.text((rx + 34, ry + 4), ex.get("tag") or "原声", font=font(26), fill=(240, 244, 250))
    # 时间码：这一段自己走到哪了（垫一块深色，压在过曝的画面上也读得清）
    tc = f"{lt:04.1f} / {dur:04.1f}"
    tw = font(24, False).getlength(tc)
    d.rounded_rectangle([W - 26 - tw - 22, LISTEN_WIN_Y + 12,
                         W - 14, LISTEN_WIN_Y + 54], radius=10, fill=(10, 12, 16))
    d.text((W - 26, LISTEN_WIN_Y + 20), tc, font=font(24, False),
           fill=(226, 232, 240), anchor="ra")

    # 这一段是什么（地点 / 序列号）
    tag2 = ex.get("sub_tag") or ""
    if tag2:
        d.text((60, LISTEN_WIN_Y + LISTEN_WIN_H + 20), tag2, font=font(26, False),
               fill=(166, 178, 196))

    # 示波器
    listen_scope(frame, b, lt)
    d.text((60, SCOPE_Y + SCOPE_H - 30), "原声 · 未做任何处理",
             font=font(24, False), fill=(120, 196, 210))
    seg_len = dur
    _sc = (b.get("extras") or {}).get("scope") or {}
    if _sc.get("seg"):
        seg_len = _sc["seg"][1] - _sc["seg"][0]
    d.text((W - 60, SCOPE_Y + SCOPE_H - 30), f"这段 {seg_len:0.1f} 秒",
             font=font(24, False), fill=(120, 132, 150), anchor="ra")

    # 大字：只有 3–5 个字，居中
    big = b.get("big") or ""
    if big:
        f, size = fit_big(big, start=168, min_size=64, maxw=940)
        y = 1440 + int(14 * (1 - ease_out(lt / 0.32)))
        d.text((W // 2 + 3, y + 5), big, font=f, fill=(0, 0, 0), anchor="ma",
               stroke_width=6, stroke_fill=(0, 0, 0))
        d.text((W // 2, y), big, font=f, fill=ac, anchor="ma",
               stroke_width=3, stroke_fill=(6, 9, 14))
        bb = d.textbbox((W // 2, y), big, font=f, anchor="ma")
        w = int(min(320, f.getlength(big) * 0.6) * ease_out(lt / 0.4))
        if w:
            d.rectangle([W // 2 - w // 2, bb[3] + 18, W // 2 + w // 2, bb[3] + 26], fill=ac)
    return frame


def draw_caption(frame, b, t):
    if not (b["sub"] or "").strip():
        return                       # 纯听镜头不配字幕：字幕会把人从声音上带走
    if not (b["start"] - 0.05 <= t <= b["end"] + 0.12):
        return
    rgb, mask = cap_for(b)
    frame.paste(rgb, (0, 1255), mask)


def header(frame, label):
    d = ImageDraw.Draw(frame)
    d.rectangle([58, 76, 66, 108], fill=ORANGE)
    d.text((82, 76), label, font=font(28), fill=(255, 166, 104))
    d.text((W - 58, 80), BRAND, font=font(24, False), fill=(150, 160, 176), anchor="ra")


def progress(frame, t, total):
    d = ImageDraw.Draw(frame)
    d.rectangle([0, 0, W, 6], fill=(255, 255, 255, 24))
    x = int(W * min(1, t / total))
    if x:
        d.rectangle([0, 0, x, 6], fill=ORANGE)
    for s in SCENES[1:]:
        xx = int(W * s["start"] / total)
        d.rectangle([xx - 1, 0, xx + 1, 14], fill=(20, 24, 32))


_SWEEP = None
SWEEP_W = 740          # 光带在 x 方向的宽度：polygon 覆盖 [x-500, x+240]


def light_sweep(frame, prog):
    """斜向光扫。光带形状固定、只沿 x 平移，所以整块 RGBA 只画一次，之后带 mask paste。

    原来每帧都新建 1080×1920 的 RGBA、整幅 alpha_composite、再 convert 回 RGB
    （实测 19ms/帧）；现在只合成 740×1920 的带状区域（约 5ms/帧），像素完全一致。
    """
    global _SWEEP
    if _SWEEP is None:
        _SWEEP = Image.new("RGBA", (SWEEP_W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(_SWEEP)
        d.polygon([(500, 0), (740, 0), (280, H), (0, H)], fill=(95, 175, 225, 9))
    x = int(-420 + (W + 900) * max(0.0, min(1.0, prog)))
    frame.paste(_SWEEP, (x - 500, 0), _SWEEP)
    return frame


def slow_zoom(frame, prog, amt=0.045):
    """整帧线性推近。用 crop+resize 代替 AFFINE transform：同样是双线性重采样，
    实测快 2.2 倍（53ms → 24ms/帧），1080×1920 上肉眼无差（平均差 1.2/255）。"""
    z = 1.0 + amt * max(0.0, min(1.0, prog))
    if z <= 1.0001:
        return frame
    sw, sh = W / z, H / z
    x0, y0 = (W - sw) / 2, (H - sh) / 2
    x1, y1 = min(W, int(round(x0 + sw))), min(H, int(round(y0 + sh)))
    box = (max(0, int(round(x0))), max(0, int(round(y0))), x1, y1)
    if box[2] - box[0] < 2 or box[3] - box[1] < 2:
        return frame
    return frame.crop(box).resize((W, H), Image.BILINEAR)


def beat_frame(b, lt, t, vis_dur=None):
    img = b.get("img")
    if b["layout"] == "listen":
        # 原声镜头：背景是同一段片段的模糊整屏（四周不是黑底），上面再贴清晰窗口
        cid = b.get("clip") or ""
        if cid and (CLIPS / cid / "meta.json").exists():
            src = clip_frame_image(b, lt)
            bg = ImageOps.fit(src, (W, H), method=Image.LANCZOS).filter(
                ImageFilter.GaussianBlur(24))
            bg = ImageEnhance.Brightness(bg).enhance(0.42)
        else:
            bg = bg_for_card(img).copy()
        return draw_listen(bg, b, lt)
    prog = (t - b["start"]) / max(0.9, b["end"] - b["start"])
    # poster/cover 不要整屏模糊底。结构版式（chat/layers/…）优先用**片段**当模糊动态底；
    # 没有片段（整片只有文章插画）时才退到 beat 的配图，再压暗 0.38——否则一条片子里
    # 十几张图表全是纯色渐变，就是观众说的“像 PPT 轮播”。
    # v24：poster 原来 bg_img=None，四周是一块纯色渐变——6 个 poster 镜头
    # 全变成"一张图贴在空背景上"，观众读成"照片太少"。改成拿这张照片自己的
    # 模糊底（和 card 同一档压暗），留白就有画面了。
    if b["layout"] in ("cover", "phone", "diptych"):
        bg_img = None
    else:
        bg_img = img
    has_clip = bool(b.get("clip")) and (CLIPS / b["clip"] / "meta.json").exists()
    is_stage = b["layout"] in STAGE_LAYOUTS
    win_clip = has_clip and (b["layout"] in CLIP_WINDOW_LAYOUTS
                             or b["layout"] in CLIP_BG_LAYOUTS) and clip_is_wide(b["clip"])
    bg_clip = has_clip and not win_clip and (b["layout"] in CLIP_BG_LAYOUTS
                                             or b["layout"] in CLIP_WINDOW_LAYOUTS)
    if win_clip:
        frame = BG.copy()
        clip_window(frame, b, lt)
    elif bg_clip:
        frame = clip_bg_fill(b, lt)
    elif bg_img:
        if b["layout"] in ("card", "hook", "full", "poster"):
            frame = bg_for_card(bg_img).copy()
        elif b["layout"] == "quote":
            # quote 是「整块大字」，和 text 同一档：要有足够压暗才读得清。
            # 白底/浅底插画上走 bg_for_card（alpha 80–155）时，白字只有 1.6:1，
            # 实测「边界没有消失，只是沿着可验证性…」整段发灰，观众读不下去。
            frame = bg_for(bg_img).copy()
        elif b["layout"] in STAGE_LAYOUTS or b["layout"] == "data":
            # 面板也垫「这张照片」，而不是压成黑底：bg_for_dark 走的是 bg_for()（alpha
            # 150–215），实测一条片子里 8 个面板全成了黑底 + 一行字，观感就是幻灯片。
            # bg_for_card()（alpha 80–155 + 上下 scrim）能让面板浮在照片上，
            # 数字/引语都带黑描边，读得清。压暗结果按图缓存，不每帧重算。
            frame = bg_for_card(bg_img).copy()
        else:
            frame = bg_for(bg_img).copy()
    else:
        frame = BG.copy()
    if b["layout"] == "phone" and has_clip:
        clip_phone_card(frame, b, lt)
    elif b["layout"] == "cover" and (img or has_clip):
        cover_card(frame, b, lt)
    elif b["layout"] == "poster" and img:
        # y=500/h=760：原来的 540+800 会伸到 1340，正好贴住 1255 起的字幕区
        poster_card(frame, b, lt, prog=prog, y=500, h=760, t_abs=t)
    elif bg_clip or win_clip:
        pass                      # 整屏底 / 满幅窗口已经在上面画过，不再放卡片
    elif has_clip:
        clip_card(frame, b, lt, y=540 if b["layout"] != "full" else 470,
                  h=608 if b["layout"] != "full" else 760)
    elif b["layout"] in ("card", "hook", "full") and img:
        image_card(frame, b, lt, prog=prog, y=540 if b["layout"] != "full" else 470,
                   h=608 if b["layout"] != "full" else 760,
                   duration=vis_dur, t_abs=t)
    if b["layout"] == "text" and not (bg_clip or win_clip):
        # 只在底图偏亮时压暗；深色底图再加 scrim 只会让画面发灰
        mean = bg_mean(bg_img)
        alpha = int(min(140, max(0, (mean - 42) * 2.6)))
        if alpha:
            dark = Image.new("RGBA", (W, H), (3, 5, 9, alpha))
            frame = Image.alpha_composite(frame.convert("RGBA"), dark).convert("RGB")
    if b["layout"] == "data":
        draw_data(frame, b, lt)
    else:
        draw_big(frame, b, lt)
    # 结构版式：大字画完之后在下方舞台区画界面/图表（自带分段入场动画）
    if b["layout"] in STAGE_DRAW:
        STAGE_DRAW[b["layout"]](frame, b, lt)
    elif b["layout"] == "diptych":
        draw_diptych(frame, b, lt)
    # 画面位置固定：不做按 beat 重置的整帧推近——每拍结尾推大 2–5%、
    # 切到下一拍又弹回 1.0，观众会看到「每次切换都跳一下」。
    # 卡片内插画的缓慢推拉由 image_card 按全局时间连续驱动（跨拍不重置取景）；
    # 结构版式靠入场动画 + 光扫保持微动。这里只保留整段连续的光扫。
    # 光扫也按全片时间连续走（8 秒一遍，首尾都在画面外），不在切镜头时从左边重扫，
    # 避免每拍开头右缘亮带突然消失被读成「闪一下」。
    frame = light_sweep(frame, (t % 8.0) / 8.0)
    draw_caption(frame, b, t)
    return frame


def draw_data(frame, b, lt):
    """通用数据卡：主数字 count-up + 说明行 + 展开的强调线，整块上下居中。"""
    d = ImageDraw.Draw(frame)
    ac = accent(b)

    big = b.get("big") or ""
    m = re.match(r"^([0-9][0-9,]*(?:\.[0-9]+)?)(.*)$", big)
    animatable = bool(m) and not re.search(r"\d", m.group(2))
    p = smooth(min(1.0, lt / 0.55))
    if animatable:
        raw, suffix = m.group(1), m.group(2)
        target = float(raw.replace(",", ""))
        cur = target * p
        dec = len(raw.split(".")[1]) if "." in raw else 0
        shown = f"{cur:.{dec}f}" if dec else f"{int(round(cur))}"
        text = shown + suffix
    else:
        text = big

    f, size = fit_big(text, start=200, min_size=88, maxw=940)
    note = b.get("note") or ""
    bbox0 = d.textbbox((0, 0), text, font=f)
    num_h = bbox0[3] - bbox0[1]
    eye_h = 60
    note_h = 56 if note else 0
    if has_win(b):
        top = 140
    else:
        block = eye_h + 18 + num_h + (note_h + 26 if note else 0) + 46 + 34
        top = 260 + max(0, int((820 - block) / 2))

    label = b.get("eyebrow") or "关键数字"
    draw_eyebrow(d, 60, top, label, 32, MUTED, ac)

    ny = top + eye_h + 18
    d.text((62, ny), text, font=f, fill=ac, stroke_width=4, stroke_fill=(4, 6, 10))
    y = ny + bbox0[3]
    if has_win(b):
        # 说明行放到原片窗口下面，别压在画面上
        if note:
            d.text((60, WIN_Y + WIN_H + 16), note, font=font(34, False),
                   fill=(206, 214, 226))
        w = int(320 * ease_out(lt / 0.6))
        if w:
            d.rectangle([62, WIN_Y + WIN_H + 62, 62 + w, WIN_Y + WIN_H + 68], fill=ac)
        return
    if note:
        d.text((62, y + 18), note, font=font(36, False), fill=(226, 231, 240),
               stroke_width=3, stroke_fill=(4, 6, 10))
        y += 18 + note_h
    w = int(360 * ease_out(lt / 0.6))
    if w:
        d.rectangle([62, y + 26, 62 + w, y + 32], fill=ac)
    d.text((60, y + 46), DATA_SOURCE, font=font(28, False), fill=(140, 150, 166))


def title_card(t):
    frame = BG.copy()
    d = ImageDraw.Draw(frame)
    p = ease_out(min(1, t / 0.35))
    # 装饰数字按长度自动缩：230px 的 "0.5g" 会贴右边缘被裁
    gsize = 420
    while gsize > 120 and font(gsize).getlength(TITLE_GHOST) > 640:
        gsize -= 20
    d.text((W - 72, 240), TITLE_GHOST, font=font(gsize), fill=(18, 25, 36),
           stroke_width=2, stroke_fill=(95, 48, 26), anchor="ra")
    y = 720 + int(24 * (1 - p))
    d.text((66, y + 5), TITLE_MAIN, font=font(112), fill=(0, 0, 0))
    d.text((60, y), TITLE_MAIN, font=font(112), fill=WHITE)
    bb = d.textbbox((60, y), TITLE_MAIN, font=font(112))
    d.rectangle([64, bb[3] + 20, 64 + int(300 * p), bb[3] + 28], fill=ORANGE)
    d.text((62, y + 178), TITLE_SUB, font=font(38, False), fill=(214, 220, 230))
    d.text((62, y + 250), TITLE_KICKER, font=font(28, False), fill=(130, 142, 160))
    d.text((62, 1812), TITLE_CREDIT, font=font(22, False), fill=(90, 100, 116))
    return frame


def endcard():
    frame = BG.copy()
    d = ImageDraw.Draw(frame)
    # 结尾卡的字按长度自动缩：100px × 9 个中文 = 1000px，1080 宽只剩 40px 边距，
    # 手机上会被平台 UI 压住。统一收到 ≤960px（左右各留 60px 安全区）。
    def _fit(s, size):
        while size > 48 and font(size).getlength(s) > 960:
            size -= 4
        return font(size)

    d.text((W // 2, 700), END_L1, font=_fit(END_L1, 82), fill=WHITE, anchor="mm")
    d.text((W // 2, 830), END_L2, font=_fit(END_L2, 100), fill=ORANGE, anchor="mm")
    d.rectangle([W // 2 - 90, 920, W // 2 + 90, 926], fill=CYAN)
    d.text((W // 2, 1040), END_Q, font=font(38, False), fill=MUTED, anchor="mm")
    d.text((W // 2, 1118), END_CTA, font=font(28, False), fill=(120, 132, 150), anchor="mm")
    d.text((W // 2, 1660), END_SOURCE, font=font(24, False), fill=(110, 120, 136), anchor="mm")
    d.text((W // 2, 1710), TITLE_CREDIT, font=font(22, False), fill=(88, 98, 114), anchor="mm")
    return frame


def frame_at(t, total):
    if not NO_TITLE and t < 1.0:
        fr = title_card(t)
        fr = slow_zoom(fr, t, 0.05)
        return light_sweep(fr, t)

    # 结尾卡从旁白结束（speech_end）开始：build_audio_cont 把最后一个 beat
    # 的 end 设成总时长，用 last["end"] 触发等于永远不会出现
    END_AT = float(TIMELINE.get("speech_end") or BEATS[-1]["end"])
    if t > END_AT:
        # 硬切到结尾卡（不做叠化），结尾卡同样保持缓慢推近 + 光扫
        span = max(0.6, total - END_AT)
        prog = min(1.0, (t - END_AT) / span)
        fr = endcard()
        fr = slow_zoom(fr, prog, 0.05)
        return light_sweep(fr, prog)

    i = max(0, bisect.bisect_right(STARTS, t) - 1)
    b = BEATS[i]
    nxt = BEATS[i + 1]["start"] if i + 1 < len(BEATS) else TIMELINE["duration"]
    vis = max(0.9, nxt - b["start"])
    frame = beat_frame(b, t - b["start"], t, vis)
    header(frame, scene_label_for(i))
    progress(frame, t, total)
    # 章节切换：每个场景的第一拍从黑场淡入 0.22s（00_00 除外）。
    # 观众反馈"中间有点跳跃、突然换话题"——口播加了交接句之后，
    # 画面再用一次短黑场把"换章"标出来，硬切就不会被读成"跳帧"。
    if b["id"].endswith("_00") and b["id"] != "00_00":
        lt = t - b["start"]
        if lt < SCENE_FADE:
            k = max(0.0, min(1.0, lt / SCENE_FADE))
            frame = Image.blend(Image.new("RGB", (W, H), (0, 0, 0)), frame, k)
    return frame


def scene_label_for(i):
    s = SCENES[BEATS[i]["scene"]]
    return s["label"]


def preview(times):
    p = OUT / "preview"; p.mkdir(exist_ok=True)
    for t in times:
        t0 = time.time()
        frame_at(t, TIMELINE["duration"]).save(p / f"p_{t:06.2f}.png")
        print(f"{t:.1f}s {time.time()-t0:.2f}s", flush=True)


def segment(idx, n, out_path):
    """渲染 [i/n, (i+1)/n) 这一段画面（无音轨），供 parallel() 并发调用。

    每个进程只算自己那几秒，frame_at(t) 是纯函数，所以分段与整段渲染逐帧一致。
    """
    total_frames = int(round(TIMELINE["duration"] * FPS))
    a = total_frames * idx // n
    b = total_frames * (idx + 1) // n
    cmd = [FFMPEG, "-y", "-hide_banner", "-loglevel", "error",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
           "-an", str(out_path)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    t0 = time.time()
    try:
        for f in range(a, b):
            proc.stdin.write(frame_at(f / FPS, TIMELINE["duration"]).tobytes())
            if (f - a) % 300 == 0:
                el = time.time() - t0
                r = (f - a + 1) / max(el, 1e-6)
                print(f"seg{idx} {f-a}/{b-a} {r:.1f}fps", flush=True)
    finally:
        proc.stdin.close()
        proc.wait()
    if proc.returncode:
        raise RuntimeError(f"ffmpeg segment {idx} failed")


def parallel(path, workers=6):
    """多进程分段渲染 + 无损拼接 + 混入音轨。

    为什么值得：单进程瓶颈是 PIL 的重采样/模糊，全是单线程 CPU 活；32 核机器上
    开 6–8 个进程基本线性加速。分段只影响编码边界，每段首帧都是关键帧，
    concat -c copy 拼接后与单进程输出同帧数、同时间基。
    """
    import shutil
    total_frames = int(round(TIMELINE["duration"] * FPS))
    workers = max(1, min(workers, total_frames))
    tmp = OUT / "_segs"
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)
    t0 = time.time()
    print(f"parallel render: {workers} workers", flush=True)
    procs = []
    for i in range(workers):
        out = tmp / f"seg_{i:02d}.mp4"
        procs.append(subprocess.Popen(
            [sys.executable, str(Path(__file__).resolve()), "segment",
             str(i), str(workers), str(out)]))
    for i, pr in enumerate(procs):
        pr.wait()
        if pr.returncode:
            raise RuntimeError(f"segment {i} exit {pr.returncode}")
    lst = tmp / "list.txt"
    lst.write_text("".join(
        "file '%s'\n" % str(tmp / f"seg_{i:02d}.mp4").replace("\\", "/")
        for i in range(workers)), encoding="utf-8")
    subprocess.run([FFMPEG, "-y", "-hide_banner", "-loglevel", "error",
                    "-f", "concat", "-safe", "0", "-i", str(lst),
                    "-i", str(OUT / "audio_mix.wav"),
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest",
                    "-movflags", "+faststart", str(path)], check=True)
    print(f"done {path} {(time.time()-t0)/60:.1f}min ({workers} workers)", flush=True)


def video(path, limit=None):
    total = TIMELINE["duration"] if not limit else min(limit, TIMELINE["duration"])
    n = int(total * FPS)
    cmd = [FFMPEG, "-y", "-hide_banner", "-loglevel", "error",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
           "-i", str(OUT / "audio_mix.wav"),
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
           "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", str(path)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    t0 = time.time()
    for f in range(n):
        proc.stdin.write(frame_at(f / FPS, TIMELINE["duration"]).tobytes())
        if f % 300 == 0:
            el = time.time() - t0
            r = (f + 1) / max(el, 1e-6)
            print(f"{f}/{n} {r:.1f}fps eta {(n-f)/max(r,1e-6)/60:.1f}min", flush=True)
    proc.stdin.close(); proc.wait()
    if proc.returncode:
        raise RuntimeError("ffmpeg")
    print("done", path, f"{(time.time()-t0)/60:.1f}min")


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", nargs="?", default="video")
    ap.add_argument("nums", nargs="*")
    ap.add_argument("--assets", default=None, help="folder containing the stills")
    a = ap.parse_args()
    if a.mode != "segment":
        plate_preflight()
    if a.assets:
        ASSET_DIR = Path(a.assets)
        ROOT = ASSET_DIR
    if a.mode == "preview":
        preview([float(x) for x in a.nums])
    elif a.mode == "test":
        video(OUT / "test.mp4", limit=float(a.nums[0]) if a.nums else 15)
    elif a.mode == "segment":
        segment(int(a.nums[0]), int(a.nums[1]), a.nums[2])
    elif a.mode == "parallel":
        parallel(OUT / os.environ.get("VIDEO_OUT", "final.mp4"),
                 int(a.nums[0]) if a.nums else 6)
    else:
        video(OUT / os.environ.get("VIDEO_OUT", "final.mp4"))
