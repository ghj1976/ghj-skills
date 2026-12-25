# -*- coding: utf-8 -*-
"""画面配比门禁：**图要够、字要少、卡片要动**。

为什么单做一个脚本：`check_structure` 管"讲什么"，`check_text_gap` 管"字压没压图"，
但没人管"这一版到底有多少画面"。实测一条 3:12 的片子，配音、结构、字幕全合格，
照样被否——原话是"文字太多了，全是文字，感觉差点"。数完才发现：

    清晰图镜头 12/33（36%）   text 6 个（18%）   list 2 + layers 1 + quote 4
    卡片里的图是**静止**的（只有整帧 3.5% 推近），四周还被压暗成 alpha 150–215

也就是"黑底 + 一小块图 + 两行字"，观众看到的就是幻灯片。重排成
清晰图 21/33（64%）、text 1 个、卡片内 1.22 倍底图上做推轨运动、底色抬到 alpha 80–155 之后，
同一个文案的观感完全不同。这个脚本就是把那次返工的判据固化成门禁。

v51：多格漫画 / 九宫格 / 多图拼版整张入画时，每格只剩一两百像素（六格进 poster 每格
285×253），手机上脸和动作都看不清。检测“横竖都有内部近白格线”的图，按版式算每格实际
显示尺寸；任一边 < `--min-panel`（默认 300px）判 FAIL。处理方式见 `crop_panels.py`。

用法：
  python check_visual_mix.py                      # 读 out/timeline.json
  python check_visual_mix.py --min-image 0.60 --max-text 0.08
  python check_visual_mix.py --timeline out/timeline.json
退出码：PASS 0 / FAIL 1
"""
import argparse
import sys
from pathlib import Path

from skill_common import load_timeline, report

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))


# 画面版式（观众看到的是"一张图"）vs 面板版式（观众看到的是"一堆字/图表"）
IMAGE_LAYOUTS = ("card", "full", "hook", "poster", "cover", "phone", "diptych",
                  "listen")   # listen = 原片整幅 + 示波器，是"清晰画面"
PANEL_LAYOUTS = ("text", "quote", "data", "flow", "kpi", "compare", "bars",
                 "list", "layers", "chat", "terminal", "table")
# 这两种是纯文字面板里最"像 PPT"的：v12 之后默认不用（text 由占比管，留 1–2 个换节奏）
HEAVY_TEXT = ("list", "layers")


def aspect(path):
    try:
        from PIL import Image
        with Image.open(path) as im:
            return im.width / max(1, im.height)
    except Exception:
        return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--timeline", default=str(BASE / "out" / "timeline.json"))
    ap.add_argument("--min-image", type=float, default=0.60,
                    help="有清晰图片的镜头占比下限（默认 0.60）")
    ap.add_argument("--max-text", type=float, default=0.08,
                    help="text 纯文字卡占比上限（默认 0.08）")
    ap.add_argument("--full-aspect", type=float, default=1.42,
                    help="full 卡要求的图片宽高比（1080×760）；差太多会上下留黑边")
    ap.add_argument("--min-panel", type=float, default=300.0,
                    help="多格漫画/拼图整张入画时，每格最小边长（px）；低于它判 FAIL（v51）")
    a = ap.parse_args()

    tl = load_timeline(a.timeline, required=False)
    if tl is None:
        raise SystemExit(f"没有 {a.timeline}：先跑 build_audio_cont.py（或 mock_timeline.py）")
    beats = tl["beats"]
    n = len(beats)
    if not n:
        raise SystemExit("timeline 里没有 beat")

    import render  # 只为了用它的 asset_path（--assets 目录回落逻辑一致）

    img_beats = [b for b in beats if b["layout"] in IMAGE_LAYOUTS]
    text_beats = [b for b in beats if b["layout"] == "text"]
    heavy = [b for b in beats if b["layout"] in HEAVY_TEXT]
    no_img = [b for b in beats if not b.get("img")]
    no_big = [b for b in beats if not b.get("big")]
    clips = [b for b in beats if b.get("clip")]

    print(f"beat {n} 个 / 时长 {tl.get('duration', 0):.1f}s")
    print(f"  有清晰图片：{len(img_beats)}（{len(img_beats)/n:.0%}）"
          f"  门槛 ≥{a.min_image:.0%}")
    print(f"  纯文字卡 text：{len(text_beats)}（{len(text_beats)/n:.0%}）"
          f"  门槛 ≤{a.max_text:.0%}")
    print(f"  无大字镜头：{len(no_big)} 个（换节奏用，别当主力）")
    if clips:
        print(f"  动态片段：{len(clips)} 个（原片优先，图只是没有原片时的替代）")

    per = {}
    for b in beats:
        per[b["layout"]] = per.get(b["layout"], 0) + 1
    print("  版式：" + " / ".join(f"{k} {v}" for k, v in
                                 sorted(per.items(), key=lambda x: -x[1])))

    fails, warns = [], []

    # 0) 多格漫画 / 九宫格 / 多图拼版：整张入画时每格太小（v51，规则 129）
    #    一张 2×3 的六格漫画进 poster 后只有 570×760，每格 285×253；手机上脸和动作都糊。
    #    默认做法是 crop_panels.py 逐格裁开、单格进 poster/card；这里拦“整张入画”。
    def _runs(mask):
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

    def _grid(path):
        """横竖都有内部近白格线 → 返回 (rows, cols, img_w, img_h)，否则 None。"""
        try:
            import numpy as np
            from PIL import Image
            with Image.open(path) as im:
                iw, ih = im.size
                g = np.asarray(im.convert("L"), dtype=np.float32)
        except Exception:
            return None
        rg = [(x, y) for x, y in _runs((g > 248).mean(axis=1) > 0.85)
              if x > 0 and y < ih - 1 and y - x + 1 >= 3]
        cg = [(x, y) for x, y in _runs((g > 248).mean(axis=0) > 0.85)
              if x > 0 and y < iw - 1 and y - x + 1 >= 3]
        if not rg or not cg:
            return None
        return len(rg) + 1, len(cg) + 1, iw, ih

    grid_cache = {}
    panel_fails = []
    for b in beats:
        if b["layout"] not in ("card", "hook", "full", "poster"):
            continue
        img = b.get("img")
        if not img:
            continue
        try:
            path = render.asset_path(img)
            if not path.exists():
                continue
            key = str(path)
            if key not in grid_cache:
                grid_cache[key] = _grid(path)
            grid = grid_cache[key]
        except Exception:
            continue
        if not grid:
            continue
        rows, cols, iw, ih = grid
        if b["layout"] == "poster":
            dh = 760.0
            dw = dh * iw / ih
        else:
            dh = 760.0 if b["layout"] == "full" else 608.0
            sc = min(1080.0 / iw, dh / ih)
            dw, dh = iw * sc, ih * sc
        pw, ph = dw / cols, dh / rows
        if min(pw, ph) < a.min_panel:
            panel_fails.append(
                f"{b['id']}({b['layout']}) {img}：{rows}×{cols} 格，"
                f"整张铺到 {dw:.0f}×{dh:.0f} 后每格仅 {pw:.0f}×{ph:.0f}px")
    if panel_fails:
        print("  多格图整张入画（每格 < %.0fpx）：%d 个镜头" % (a.min_panel, len(panel_fails)))
        fails.append(
            "多格漫画/拼图整张入画，每格太小会看不清（v51，规则 129）："
            + "；".join(panel_fails[:6])
            + "。用 scripts/crop_panels.py 逐格裁开，单格进 poster/card（或只裁用其中的一部分）；"
              "确实要整张时调低 --min-panel 并在 README 说明理由")

    # 1) 图够不够
    if len(img_beats) / n < a.min_image:
        fails.append(f"只有 {len(img_beats)}/{n}（{len(img_beats)/n:.0%}）镜头有清晰图片，"
                     f"低于 {a.min_image:.0%}：观众会觉得\"全是文字\"。"
                     f"把 text/list/layers/quote 改成 card/full/poster，"
                     f"没有原片时新增 1.42:1 的 *_tall 裁切让 full 卡真的变大")

    # 2) 纯文字卡多不多
    if len(text_beats) / n > a.max_text:
        fails.append(f"text 纯文字卡 {len(text_beats)} 个（{len(text_beats)/n:.0%}）"
                     f"超过 {a.max_text:.0%}：这些句子交给字幕和口播，画面换成图")

    # 3) 重文字面板：list / layers 直接不允许（三行条目压满舞台 = PPT）
    if heavy:
        fails.append("这些版式是纯文字面板，v12 之后默认不用："
                     + "、".join(f"{b['id']}({b['layout']})" for b in heavy[:10])
                     + "——把结论留给口播，画面换成图/数字卡")

    # 4) 每一镜都得有图（没有 img 会回落到深色渐变底）
    if no_img:
        fails.append("这些 beat 没有 img，会退回纯色底："
                     + "、".join(b["id"] for b in no_img[:10]))

    # 5) 同版式不许连续
    dup = [(beats[i - 1]["id"], beats[i]["id"], beats[i]["layout"])
           for i in range(1, n) if beats[i]["layout"] == beats[i - 1]["layout"]]
    if dup:
        warns.append("同一版式连续出现：" + "、".join(f"{x}→{y}({k})" for x, y, k in dup[:6]))

    # 5b) GIF 是动画：不转 clip 就只会显示首帧（v42）
    gif_stills = [b for b in beats
                  if str(b.get("img") or "").lower().endswith(".gif") and not b.get("clip")]
    if gif_stills:
        fails.append(
            "这些镜头用了 GIF 但没有走动态片段（clip）："
            + "、".join(b["id"] for b in gif_stills[:8])
            + "——render.py/PIL 只取首帧，声纳/监测动画会不动。"
              "先把 GIF 转成循环 MP4，再 make_clips.py 切成 clips/<beat_id>/ 并标 clip=True（规则 116）")

    # 6) full 卡喂 16:9 会留黑边（画面一点没变大）
    for b in beats:
        if b["layout"] != "full":
            continue
        ar = aspect(render.asset_path(b["img"]))
        if ar is None:
            continue
        if ar < 1.15:
            warns.append(f"{b['id']} full 卡的图宽高比 {ar:.2f}（方图/竖图）："
                         f"contain 进 full 两侧会留黑边，改用 poster 更像整帧")
        elif abs(ar - a.full_aspect) > 0.10:
            warns.append(f"{b['id']} full 卡的图宽高比 {ar:.2f}（要求 ≈{a.full_aspect:.2f}）："
                         f"16:9 进 full 只是上下留黑边，先裁成 1.42:1 的 *_tall")

    # 7) 关键证据能用图，尽量用图（v61，规则 147）
    #    观众反馈「1 分钟处用文字说服力差」：把「A 版在左/B 版在右」写成 compare 列表、
    #    把「三件怪事」写成 kpi 数字卡，不如直接把两张实拍原照的对应局部裁出来并排放大。
    #    设 WARN 不设 FAIL：没有原照、或抽象概念确实需要面板时仍可用，但要在 README 说明。
    evidence_panels = [b for b in beats if b["layout"] in ("compare", "kpi")]
    if evidence_panels:
        warns.append(
            "这些镜头用 compare/kpi 文字面板复述证据："
            + "、".join(f"{b['id']}({b['layout']})" for b in evidence_panels[:8])
            + "——关键证据能用图尽量用图（规则 147）：用 scripts/evidence_compare.py "
              "从两张原照裁对应局部并排放大 + 红圈标注，文字只留标签与大字钩子。"
              "确无实拍原照需保留面板时，在 README 说明理由"
        )

    return report(fails, warns, ok=not fails)


if __name__ == "__main__":
    sys.exit(main())
