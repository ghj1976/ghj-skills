# -*- coding: utf-8 -*-
"""视频流程的分镜契约。

复制到项目里改名为 `script_data.py`，替换示例内容。
`IMG` 里的文件名直接用 `article_prep.py` 复制出来的 `assets/img01.png`
（它会同时打印一份可直接粘的 `IMG = {...}`）。
`flatten()` 必须返回包含以下字段的 dict：
  id, scene, text, sub, big, layout, accent, eyebrow, img, note, clip

beat 元组（后几项可省）：
  (口播, 字幕, 大字, 版式, 主色, 小标签, 图片, 数据卡说明, 是否用动态片段, extras)

版式（layout）：
  card    图片卡 / 16:9 片段卡（铺满 1080×608；超宽横幅自动走深色卡底）
  poster  竖构图/近方形插画：卡片按图收窄，图铺满卡片（配合 image_margins.py 裁空白边）
  cover   竖幅照片整屏铺满（近 9:16 的实拍图用这个，别塞进 16:9 卡片）
  text    纯文字卡（观点/一句话）
  data    数据卡（主数字 count-up + 说明行）
  hook    全屏大字钩子
  full    更高的图片卡（配图用；片段别用，会被拉伸）
  phone   竖屏/竖构图**片段**整帧进设备卡，不裁高度（手机录屏、竖构图资产卡；尺寸见 CLIP_SIZE）
  diptych 左右对照：{"left":{"img","label"},"right":{"img","label"},"note"}（换装前/换装后）

结构版式（不依赖图片，数据和文案写在 extras 里；一条视频至少用 4 种，见 SKILL.md）：
  chat     {"title","badge","msgs":[{"who","role":"user|agent","text","tag"}]}
  layers   {"top":{"label","sub","chips":[]},"bottom":[{"label","lines":[]}],"note"}
  flow     {"steps":[{"t","s"}],"note"}
  compare  {"left":{"kicker","title","items":[]},"right":{...},"vs":"VS"}
  bars     {"rows":[{"label","value","text","strong"}],"max","note"}
  kpi      {"items":[{"v":"300","u":"条消息","l":"模拟环境"}],"note"}
  list     {"items":[{"k":"连续","d":"跨群聊和 PR 保持上下文"}],"note"}
  terminal {"title","lines":[{"k":"add|del|ctx|meta","t"}],"status","note"}
  quote    {"text","by"}

## 注意：大字的位置和字号由 render.py 的 layout_text_box() 统一决定（card 268 / full 236 /
## phone 232 / 结构版式 262 / text+窗口 172），再按真实字形 bbox 收到「不压卡片」为止。
## 不要再手写 200px；改完跑 check_text_gap.py。

## 【图要多、字要少（v12）】观众判断"这是不是视频"只看这一秒画面里有没有东西在发生：
##   有清晰图片的镜头 ≥60%（card/full/hook/poster）、text ≤8%、list/layers 默认不用。
##   16:9 原图走 card（正好铺满 1080×608）；裁成 1.42:1 的 *_tall 走 full（1080×760，画面大 25%）；
##   方图/竖图走 poster。写 beat 之前先跑 check_visual_mix.py 数一遍，别凭感觉。

## 「视频 + 文字」：任何版式都可以在元组第 9 位标 True 带一段原片（CLIP_SRC 里给区间）。
##   宽素材（CLIP_SIZE=(1080,764)）  -> text/quote/data 变成「上文字 + 下满幅窗口」
##   竖素材（CLIP_SIZE=(720,1280)）  -> 当模糊动态底（图表类、或同一段素材要复用）
## 纯色文字卡一条片子别超过 20%，剩下的都该有画面（见 SKILL.md「视频 + 文字」一节）。

图片路径：`render.py` 先找 `--assets` 目录，找不到再回落到项目 `assets/`。
原素材只读引用；用 `python image_margins.py ../06 --crop` 裁过空白边的衍生图放 `assets/`，
beat 里直接写衍生文件名（如 `file-xxx_crop.png`）。
"""

# 顺序：突破点（THESIS）→ 结构卡（STRUCTURE）→ 才写 SCENES。见 SKILL.md 阶段 0.9 / 阶段 1。
# 结构卡的作用：口播里报了几件事，就必须真的有几章，而且一章只回答一个问题。
THESIS = "观众看完要记住的那句话"

# STRUCTURE：机器读的结构卡（人读版本写 out/结构卡.md），check_structure.py 按它检查。
#   promise    口播里对观众的原话（"只看三件事"）；不报条数就写 None
#   promise_n  报了几件；None = 不检查条数（素材不是三问时，别硬凑）
#   chapters   每章一行：q = 这一章只回答的那个问句（≤18 字）；part = 第几件（开场/收尾填 0）；
#              handoff = 交给下一章的那句话（末章填 None）
STRUCTURE = {
    "promise": None,
    "promise_n": None,
    "chapters": [
        {"scene": 0, "part": 0, "q": "开场只回答什么？", "handoff": "交给下一章的那句"},
        {"scene": 1, "part": 1, "q": "这一章只回答什么？", "handoff": None},
    ],
}
# 报数写法的例子（只有素材天然是三问时才用）：
#   STRUCTURE = {"promise": "只看三件事", "promise_n": 3,
#                "chapters": [{...part:1...}, {...part:2...}, {...part:3...}]}

IMG = {
    "cover": "file-20260101000000000.png",   # 文章同目录下的本地图片
    "detail": "file-20260101000000001.png",
}

# 可选：参考视频（相对本目录）。文章没有配图、或想加真实运动镜头时用。
# 选片段前先跑 `python video_sheet.py --video ../03/01.mp4` 看镜头区间。
VIDEO_SRC = "../03/01.mp4"

# beat_id -> 源片上的 (起点, 终点)，单位秒；不要跨剪辑点，也不要配原片人声。
CLIP_SRC = {
    "00_00": (0.15, 3.30),
    "01_02": (23.00, 25.50),
}

SCENES = [
    {
        "id": "hook",
        "label": "00 / 开场",          # 显示在左上角
        "kind": "hook",
        "default_img": IMG["cover"],
        "beats": [
            # 第 9 位 True：这个镜头用同名动态片段（clips/00_00/）
            ("一个 AI，为了查清公园门口谁人多，连轴转了十一天。",
             "一个 AI，为了查清\n公园门口谁人多\n连轴转了 11 天",
             "11 天", "hook", "orange", "真实事件", IMG["cover"], "", True),
            ("被风控封了，就自己找密钥。",
             "被风控封了\n就自己找密钥",
             "被封之后", "hook", "cyan", "越界操作", IMG["detail"]),
            # 「上文字 + 下满幅原片」：第 9 位 True，CLIP_SRC 给 26 秒那一段，
            # CLIP_CROP="3056:2150:0:5"、CLIP_SIZE=(1080,764)；大字会自动上移到 y≈172
            ("然后身体自己动了：腰一拧，前爪找方向，尾巴当舵。",
             "身体自己动了\n腰一拧 尾巴当舵",
             "身体先动", "text", "orange", "翻身反射", None, "", True),
            # 第 10 位 extras：结构版式的数据（这里画一条群聊消息流）
            ("群里没人 @ 它，它自己认领了这件事。",
             "没人 @ 它\n它自己认领",
             "没人 @ 它", "chat", "cyan", "工作群", None, "",
             {"title": "飞书 · 产品技术群", "badge": "12 人在线",
              "msgs": [
                  {"who": "前端 小明", "role": "user",
                   "text": "窗口没聚焦时点会话，会变成双击进入重命名。", "tag": "没人 @ 它"},
                  {"who": "Super-agent", "role": "agent",
                   "text": "已复现，根因找到，修复和 PR 都提了。", "tag": "自主动手"},
              ]}),
        ],
    },
    {
        "id": "data",
        "label": "01 / 数字",
        "kind": "story",
        "default_img": None,
        "beats": [
            # 竖构图插画：先用 image_margins.py 裁掉空白边，再用 poster 让图铺满卡片
            ("它之所以值钱，是因为没人能一句话说清它怎么坏的。",
             "没人能一句话说清\n它怎么坏的",
             "说不清", "poster", "cyan", "竖构图", "cover_crop.png"),
            # 第 8 位是数据卡说明行，count-up 结束后显示在数字下面
            ("报告说，至少 35,300 次网络请求。",
             "报告：至少 35,300 次网络请求",
             "35,300", "data", "orange", "请求量", None,
             "份安全报告里的数字"),
            ("数字有争议，但都不是随便点两下。",
             "数字有争议\n但都不是随便点两下",
             "都不是点两下", "data", "cyan", "数字争议", None,
             "腾讯方面给出的另一组口径"),
        ],
    },
]


def flatten(scenes=None):
    scenes = SCENES if scenes is None else scenes
    out = []
    for si, sc in enumerate(scenes):
        for bi, b in enumerate(sc["beats"]):
            text, sub, big, layout, accent, eyebrow = b[:6]
            img = b[6] if len(b) > 6 else None
            if img is None:
                img = (sc.get("beat_imgs") or [None] * len(sc["beats"]))[bi] \
                      or sc.get("default_img")
            note = b[7] if len(b) > 7 else ""
            # 片段目录按 beat id 命名；render.py 读 clips/<id>/meta.json
            clip = f"{si:02d}_{bi:02d}" if len(b) > 8 and b[8] else ""
            extras = b[9] if len(b) > 9 else None
            out.append({
                "id": f"{si:02d}_{bi:02d}",
                "scene": si,
                "text": text,
                "sub": sub,
                "big": big,
                "layout": layout,       # 见文件头：图片版式 + 结构版式
                "accent": accent,       # orange | cyan
                "eyebrow": eyebrow,
                "img": img,
                "note": note,
                "clip": clip,
                "extras": extras or {},
            })
    return out


if __name__ == "__main__":
    beats = flatten()
    chars = sum(len(b["text"]) for b in beats)
    clips = [b["id"] for b in beats if b["clip"]]
    print("beats", len(beats), "chars", chars, "est", f"{chars / 5.7 / 60:.1f}min",
          "clips", len(clips))
