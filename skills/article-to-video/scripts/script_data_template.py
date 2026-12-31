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
  table    {"style":"roster|ledger|cards|chips","title","note","columns","widths",
            "index","rows":[{"cells":[...],"tone":"dead|pivot|exit"}],"split_after"}
           roster = 多行名册（表头+序号+3 列）｜ledger = 第 2 列放大成主数字
           cards  = 每行一张横卡（2–3 家）｜chips = 左分类 + 右公司药丸速查
           表格适合“信息量大、口播只讲一部分”的场合：表里给全量，口播只点 1–3 条；
           一条片子 2–4 张为宜，加表后仍要清晰图镜头 ≥60%（check_visual_mix），
           别用表格替换掉图片卡。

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
#   groups     路线图上的「大分组」：口播说「两个身份 / 就两层 / 三条线」时**必须写**。
#              name = 分组名（画面上的词）；who = 谁在用；ops = 这一组按顺序有哪几个环节，
#              **ops 的字面必须等于该组章节的 label**——观众靠这两个词把画面和叙述对上。
#   chapters   每章一行：label = 章名（左上角显示、必须出现在 ops 里）；group = 属于哪个分组；
#              q = 这一章只回答的那个问句（≤18 字）；part = 第几件（开场/收尾填 0）；
#              handoff = 交给下一章的那句**口播原话**（末章填 None）。它不是备注：
#                        check_structure 会拿它跟「本章末两拍 + 下章头两拍」的 text 比覆盖率，
#                        <60% 判 FAIL——只写在结构卡里、没念出来，观众会觉得“突然换话题”（v18）。
#                        桥 5–14 字，例：「第二样，鹅肝。」「鹅肝也一样。」「可后半截，比的不是产量。」
#
# 为什么卡这么死：有条片子口播说「就两层 —— 一笔账 / 最后喂了谁」，正文五章里有两章
# 既不属于第一层也不属于第二层，观众的反馈是「就两层，后面讲了好多，关联不大」。
# 条数没报，旧检查全放过；问题不是条数，是**分组装不下章节**。所以要求每章都能写进
# 某个分组的某个环节——写不进去的那一章，就是支线，砍掉或压成一句话。
# STRUCTURE 里的两个 v37 字段（阶段 0.8：先挖钩子，再定结构；check_hooks.py 按它查）：
#   hooks     从原文抄出来的钩子清单（类型 / 原文那句 / 用在哪），≥3 条且含 1 条"反差" + 1 条"冲突"。
#             类型：反差 / 数字 / 冲突 / 日常 / 画面 / 悬念（v41 增加）。一条钩子只用一次。
#   dropoff   开场防划走设计：anchor（第 1 拍锚词）、awe + awe_by（先亮多牛）、conflict + conflict_by、
#             contrast.fancy|plain + contrast_by（牛的设备必须早于土办法）、promise + promise_by。
#             词要写成 beat.text 里的字面（中文数字就写中文数字）。
# v41 默认动作：先分析钩子，再动结构；八卦/名单片最好再埋一个“可回收的悬念”：
#   开场 15 秒内抛出一个原文事实里的未解问题（如“最离谱的是最后一个……”），后文明确回收；
#   不要用“看到最后你就懂了”这种空头钩子。类型写进 hooks 时可以标“悬念”。
#
STRUCTURE = {
    "promise": None,
    "promise_n": None,
    "groups": [
        {"name": "甲组", "who": "谁在用", "ops": ["环节一", "环节二"]},
    ],
    # v37：开场防划走（阶段 0.8）。词必须是 beat.text 里的字面。
    "dropoff": {
        "anchor": "手机", "awe": ["百分之四十"], "awe_by": 2,
        "conflict": ["坏了"], "conflict_by": 4,
        "contrast": {"fancy": "百分之四十", "plain": "重启"}, "contrast_by": 5,
        "promise": "三件事", "promise_by": 7,
    },
    "hooks": [
        {"type": "反差", "text": "原文里最好笑/最好转发的那一句", "at": "开场 04–05 拍"},
        {"type": "数字", "text": "一个能复述的规模/金额", "at": "开场第 1 拍"},
        {"type": "冲突", "text": "出事了（带死线）", "at": "开场第 3 拍"},
    ],
    # v73：钩子梯子（check_hook_gap.py 按它查）——钩子不是开场专利，正文也要隔几秒一个、一个比一个大。
    #   每拍立一个：{"at": 拍号, "type": 类型, "beat": 一句话（口播里那句的关键词）}
    #   要求：≥8 条；开场 ≥3 条、正文每章 ≥2 条、收尾 ≥1 条；每章前 2 拍有一条（章首钩/接住上一章章末钩）、
    #         后 2 拍有一条（章末钩 → 下一章首拍正面接住）；正文相邻钩子最大间隔 ≤18s（>12s 提醒）。
    #   类型示例：炸点 / 反差 / 冲突 / 数字 / 画面矛盾 / 认知反转 / 升级一 / 章末钩 / 章首钩 / 收束。
    "hook_ladder": [
        {"at": "00_00", "type": "炸点", "beat": "规模 × 荒诞，第一句立住"},
        {"at": "00_02", "type": "冲突", "beat": "排除大敌，落点更土"},
        {"at": "00_04", "type": "悬念转折", "beat": "一个问句 + 路线图"},
        {"at": "01_00", "type": "章首钩", "beat": "正面接住上一章那个问句"},
        {"at": "01_02", "type": "升级一", "beat": "第一道防线失守"},
        {"at": "01_04", "type": "章末钩", "beat": "结果落地 + 下一章的问题"},
        {"at": "02_00", "type": "章首钩", "beat": "正面接住「为什么没人拦」"},
        {"at": "02_01", "type": "反差", "beat": "更魔幻 / 更打脸：一级比一级大"},
        {"at": "02_02", "type": "收束", "beat": "落 THESIS"},
    ],
    "chapters": [
        {"scene": 0, "part": 0, "label": "开场", "group": None,
         "q": "开场只回答什么？", "handoff": "交给下一章的那句"},
        {"scene": 1, "part": 1, "label": "环节一", "group": "甲组",
         "q": "这一章只回答什么？", "handoff": "交给下一章的那句"},
        {"scene": 2, "part": 2, "label": "环节二", "group": "甲组",
         "q": "这一章只回答什么？", "handoff": None},
    ],
}
# 报数写法的例子（只有素材天然是三问时才用）：
#   STRUCTURE = {"promise": "只看三件事", "promise_n": 3,
#                "chapters": [{...part:1...}, {...part:2...}, {...part:3...}]}
# 只用「层」不用「身份」时同理：{"groups": [{"name": "第一层", ...}, {"name": "第二层", ...}]}，
# 每章写 group。

IMG = {
    "cover": "file-20260101000000000.png",   # 文章同目录下的本地图片
    "detail": "file-20260101000000001.png",
}

# 可选：参考视频（相对本目录）。文章没有配图、或想加真实运动镜头时用。
# 选片段前先跑 `python video_sheet.py --video ../03/01.mp4` 看镜头区间。
VIDEO_SRC = "../03/01.mp4"

# 极短原片（十几秒的新闻素材）用 make_short_clips.py / make_hook_clip.py：
#   CLIP_SIZE  每个片段输出的帧尺寸（phone 卡就是卡片尺寸，如 (1080, 824)）
#   CLIP_CROP  可选：先裁再放，"w:h:x:y"
#   HOOK_BEATS 这些 beat 走三段式（make_hook_clip.py 出帧），make_short_clips 会跳过
CLIP_SIZE = {}
CLIP_CROP = {}
HOOK_BEATS = ()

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
                # 纯听镜头（v25）：text 留空，extras 里写
                #   {"hold": 4.0, "seg": [6.0, 10.0], "level": -4, "tag": "原声 01"}
                # build_audio_cont 会在这里插入 hold 秒静音、把原声 seg 铺进来。
                # 口播底下的原声写 {"under": {"seg": [1.2, 6.0], "level": -9}}。
                # 一段连续原声被切成两拍时，两拍共用一张示波器带：
                #   "scope": {"seg": [6.0, 13.5], "p0": 0.0, "p1": 0.5333}
                "hold": (extras or {}).get("hold"),
            })
    return out


if __name__ == "__main__":
    beats = flatten()
    chars = sum(len(b["text"]) for b in beats)
    clips = [b["id"] for b in beats if b["clip"]]
    print("beats", len(beats), "chars", chars, "est", f"{chars / 5.7 / 60:.1f}min",
          "clips", len(clips))
