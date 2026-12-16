# -*- coding: utf-8 -*-
"""结构卡校验：口播里报了几件事，就必须真的有几件，而且一件一章。

为什么单独做一个脚本：两次返工都是结构问题，不是配音、不是画面——
  v1：开场说“只看三件事”，正文七章（批了什么 / 图什么 / 速度 / 账 / 代价 / 中美 / 结论）；
  v2：把“第二件”写成“建得成吗 + 算得过账吗”两章，章内又塞了为什么上天 / 散热 / 产能 / 运力 / 成本五件事。
观众原话：「感觉说了好几个，分段不清晰，感觉突然跳跃，整体结构不清晰」。
这些都能在写第一个 beat 之前用一张结构卡拦下来。

结构卡写在 `script_data.STRUCTURE`（机器读），人读版本放 `out/结构卡.md`：

    STRUCTURE = {
        "promise": "只看三件事",      # 口播里对观众的原话；没报条数就写 None
        "promise_n": 3,               # 报了几件；None 表示不检查条数
        "chapters": [
            {"scene": 0, "part": 0, "q": "结论是什么", "handoff": "那条官方原话"},
            {"scene": 1, "part": 1, "q": "批的是许可还是承诺", "handoff": "赌注有多大"},
            {"scene": 2, "part": 2, "q": "这笔账划不划得来", "handoff": "账之外还有一笔"},
            {"scene": 3, "part": 3, "q": "省下的账记在谁头上", "handoff": "所以算力真要上天吗"},
            {"scene": 4, "part": 0, "q": "到底算不算算力上天", "handoff": None},
        ],
    }

`part` = 对应承诺里的第几件；开场/收尾填 0（不计入承诺数）。

v14 补的第四项：**路线图的分组必须装得下每一章**。
    片子不报条数时（promise_n=None），上面三项全放过，但口播仍可能说「就两层」——
    观众拿它当目录。真实一次返工：两层里装不下「坑是谁抠的」「算不算浪费」两章，
    评语是「就两层，后面讲了好多，关联不大」。现在要求：口播说了分组（两个身份/就两层）
    就必须有 STRUCTURE['groups']，每章写 group，且 groups[].ops 的字面 = 该组章节的 label。

v36 补的第五项：**叙事顺序也要写在结构卡上**（这条不是"结构对不对"，是"观众跟不跟得下来"）。
    结构卡只写 q / part / handoff 时，一条 2:16 的人物片能全 PASS，观众却说
    「大家不熟悉这个人，素材拼接还很跳跃，直接弃看」——开场是代词 + 比喻、同章两个时间框架、
    三件事不报号、章长差 2 倍，四个问题**在卡上就能看见，只是没人写**。现在要求：
      cast     观众要记住的人/机构（≤3 个）
      opening  {"anchor": ["粮食","化肥"], "name_at": 2}
      每章     当章的时间锚 `when`（"1915" / "1900s"）与秒数预算 `t`
    `--card` 在**写 beat 之前**跑（缺字段直接 FAIL）；不带 `--card` 时缺字段只 WARN，
    老项目不至于一跑就红。写 beat 之后再用 `check_flow.py` 验"正文有没有兑现这张卡"。

用法：
  python check_structure.py --card            # 0.9 设计期：只查卡（缺 v36 四字段直接 FAIL）
  python check_structure.py                  # 读 script_data.STRUCTURE 与 SCENES
  python check_structure.py --max-chapter 40 --max-beats 8
退出码：PASS 0 / FAIL 1
"""
import argparse
import re
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
from skill_common import load_script, load_timeline, report  # noqa: E402

script_data = load_script(BASE)

CPS = 5.9                      # 没有 timeline 时按这个估章时长
NUM = {"两": 2, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6,
       "2": 2, "3": 3, "4": 4, "5": 5, "6": 6}
# “只看三件事” / “两个问题” / “四条建议” / “3 个真相” 都算报数
# v20：把「四步 / 四种」也算承诺——实测「中间只隔了四件事」被抓住，
# 而「只有四步」不会匹配，检查就静默放过了（那版差点没被查）。
# v31：把「三笔账」也算承诺——旧表里没有「笔 / 账」，一条报「只算三笔账」的片子
# 明明报了条数，检查却回落到「没报条数」的旁路，promise_n 形同虚设。
PROMISE_RE = re.compile(
    r"(?:只看|只有|就|讲|说|是)?\s*(?<!第)([两二三四五六2-6])\s*(?:件|个|条|步|种|笔)\s*"
    r"(?:事|问题|真相|建议|结论|误区|坑|判断|代价|教训|账)")
# 序数不算承诺：「第二笔账」「第三件事」里的数字是编号，不是对观众的条数承诺
# （实测一条横跨三章、每章开头写「第 N 笔账」的片子，被这条误判成「承诺 2 件、正文 3 章」）。


def spoken_promises(beats):
    hits = []
    for b in beats:
        for m in PROMISE_RE.finditer(b["text"]):
            phrase = m.group(0).strip()
            n = NUM[m.group(1)]
            hits.append((b["id"], phrase, n))
    return hits


# 口播里宣布「分组」的说法：两个身份 / 就两层 / 三条线…… 它比「三件事」更隐蔽——
# 不报条数，所以 PROMISE_RE 查不到，而观众照样会拿它当目录。
# 注意：故意不收「问题 / 真相 / 账」——那几个词已经被 PROMISE_RE 当“条数”管了
# （“只回答两个问题”= 两章，报数就够了，不该再逼人写 groups，否则是假报错）。
GROUP_RE = re.compile(
    r"[两二三四五2-5]\s*(?:个|层|条|块)?\s*(?:身份|层次|线|部分|群体|角度)"
    r"|(?:就)?[两二三]\s*层(?=[，。；：、！？\s]|$)")


def spoken_groups(beats):
    return [(b["id"], m.group(0).strip()) for b in beats
            for m in GROUP_RE.finditer(b["text"])]


# ---------------------------------------------------------------- v18：交接句必须念出来
_PUNCT = re.compile(r"[^\u4e00-\u9fa5A-Za-z0-9%]+")


def _norm(s):
    return _PUNCT.sub("", s or "")


def _lcs(a, b):
    """最长公共子串长度（连续）。结构卡只有几十字，O(n*m) 够用。"""
    if not a or not b:
        return 0
    best = 0
    prev = [0] * (len(b) + 1)
    for ca in a:
        cur = [0] * (len(b) + 1)
        for j, cb in enumerate(b, 1):
            if ca == cb:
                cur[j] = prev[j - 1] + 1
                if cur[j] > best:
                    best = cur[j]
        prev = cur
    return best


def check_handoffs(chs, scenes, beats, fails, warns):
    """交接句必须出现在口播里（v18）。

    为什么单查：一条 8 章的片子，`check_structure` 全 PASS，观众却说
    「好几处中间感觉有点跳跃，突然换话题」。STRUCTURE 每章都写了 handoff，
    但没有一句进了 beat.text——章与章之间没有过渡，剪完就是硬跳。
    判据：handoff 与「本章最后两拍 + 下一章头两拍」的最长公共子串覆盖率
    ≥60% 才算“念出来了”；写不成口播原话（比如用「→」拼两段）的，直接判不合格。
    """
    by_scene = {}
    for b in beats:
        by_scene.setdefault(b["scene"], []).append(b["text"])
    rows = []
    for i in range(len(chs) - 1):
        c = chs[i]
        h = (c.get("handoff") or "").strip()
        if not h:
            continue
        hn = _norm(h)
        if len(hn) < 4:
            warns.append(f"scene {i} 的 handoff「{h}」太短，查不出有没有念过")
            continue
        left = "".join(by_scene.get(i, [])[-2:])
        right = "".join(by_scene.get(i + 1, [])[:2])
        cl = _lcs(hn, _norm(left)) / len(hn)
        cr = _lcs(hn, _norm(right)) / len(hn)
        cov, where = (cl, "章末") if cl >= cr else (cr, "下一章章首")
        rows.append((scenes[i]["label"], h, cov, where))
        if cov < 0.6:
            fails.append(
                f"scene {i}（{scenes[i]['label']}）的 handoff「{h}」没在口播里（覆盖 {cov:.0%}）："
                f"交接句必须写成一句能念的话，放进本章最后一拍或下一章第一拍的 text——"
                f"只写在结构卡里，观众听不到，剪完就是“突然换话题”。"
                f"（老项目：把 handoff 改成口播里那句原话即可，只改结构卡、不用重配音）")
        elif "→" in h:
            fails.append(
                f"scene {i} 的 handoff 用了「→」拼接：「{h}」——handoff 要写成一句口播原话，"
                f"半句在章末、半句在章首就分开写两条")
    if rows:
        print("交接句覆盖（必须能在本章末拍 / 下一章首拍的口播里听到）：")
        for label, h, cov, where in rows:
            print(f"  {label[:18]:<20}→ {h[:26]:<28} {cov:5.0%} {where}")
        print()


def check_question_once(chs, scenes, beats, fails):
    """问题只在章末问一次，下一章首拍别再问一遍（v42）。

    真实返工：第 1 件末问「一百六十处堆存场，靠人盯，盯得过来吗？」，
    第 2 件首又原样问一遍；五处交接全部重复。观众听到的不是“递问题”，是“复读机”。
    判据：handoff 带问号时，下一章首拍与它的最长公共子串覆盖率 ≥60% 判 FAIL。
    下一章首拍应直接回答/给动作，问题只出现一次。
    """
    by_scene = {}
    for b in beats:
        by_scene.setdefault(b["scene"], []).append(b["text"])
    rows = []
    for i in range(len(chs) - 1):
        h = (chs[i].get("handoff") or "").strip()
        if not h or ("？" not in h and "?" not in h):
            continue
        nxt = by_scene.get(i + 1, [])
        if not nxt:
            continue
        hn = _norm(h)
        cov = _lcs(hn, _norm(nxt[0])) / max(1, len(hn))
        rows.append((scenes[i]["label"], h, nxt[0], cov))
        if cov >= 0.6:
            fails.append(
                f"scene {i}（{scenes[i]['label']}）的问题在下一章首拍又重复了（覆盖 {cov:.0%}）："
                f"「{h}」→「{nxt[0][:28]}」。问题只在章末问一次，下一章首拍直接回答，"
                f"别把同一个问句再念一遍（规则 115）")
    if rows:
        print("问题只问一次（章末问 → 下章首拍答）：")
        for label, h, nf, cov in rows:
            print(f"  {label[:18]:<20} {cov:5.0%}  {h[:22]} → {nf[:22]}")
        print()


def check_groups(struct, chs, beats, fails, warns):
    """路线图（分组）与章节必须字面对齐。

    为什么单查这一项：真实一次返工，口播说「就两层 —— 一笔账 / 最后喂了谁」，
    正文五章里「坑是谁抠的」「算不算浪费」两章既不属于第一层也不属于第二层，
    观众的反馈是「就两层，后面讲了好多，关联不大，还是结构没理清楚」。
    条数没报（promise_n=None），所以旧检查全放过；问题不在条数，在**分组装不下章节**。

    判据：
      1. 口播宣布了分组（两个身份/就两层）→ STRUCTURE 必须有 groups；
      2. 每个 part>0 的章必须写 group，且 group 必须是声明过的分组名
         （写不出来 = 这一章是悬空支线）；
      3. 分组里声明的 ops（路线图上的字面环节）必须与该组章节的 label 顺序完全一致
         （路线图写「采购·分餐·食客」，正文章名就得是这三个词，观众才对得上）。
    """
    hits = spoken_groups(beats)
    groups = struct.get("groups") or []

    for bid, phrase in hits:
        print(f"  口播宣布分组：{bid} 「{phrase}」")
    if hits:
        print()

    if hits and not groups:
        fails.append("口播说了分组（" + "、".join(p for _, p in hits) + "），但结构卡没有 groups："
                     "把「每个身份/每层分别装哪几章」写成 STRUCTURE['groups']，"
                     "否则观众拿这两层当目录，正文却对不上号")
        return
    if not groups:
        return

    names = [g.get("name") for g in groups]
    for i, c in enumerate(chs):
        if not c.get("part"):
            continue
        label = c.get("label") or f"scene {i}"
        g = c.get("group")
        if not g:
            fails.append(f"scene {i}（{label}）没写 group：它属于哪个身份/哪一层？"
                         f"填不出来就说明这一章是悬空支线，砍掉或并进相邻章")
        elif g not in names:
            fails.append(f"scene {i}（{label}）的 group「{g}」不在 groups {names} 里")

    for g in groups:
        ops = list(g.get("ops") or [])
        got = [c.get("label") for c in chs
               if c.get("group") == g.get("name") and c.get("part")]
        if ops and ops != got:
            fails.append(f"分组「{g.get('name')}」路线图写的是 {ops}，正文的章是 {got}："
                         f"字面对不上，观众串不起来（路线图上的每个词都该是一章，反之亦然）")
        if ops and not got:
            warns.append(f"分组「{g.get('name')}」声明了 ops 但没有任何章落在它下面")

    labels = [c.get("label") for c in chs if c.get("part")]
    dup = sorted({x for x in labels if labels.count(x) > 1})
    if dup:
        fails.append(f"章名重复：{dup}——观众靠章名定位，重复一次就丢一次锚点")

    for g in groups:
        got = [c.get("label") for c in chs
               if c.get("group") == g.get("name") and c.get("part")]
        who = f"（{g.get('who')}）" if g.get("who") else ""
        print(f"  分组 {g.get('name')}{who}: " + (" → ".join(got) if got else "（无章节）"))
    print()

    # v16：单组吃得太满。一组 ≥3 章且过半时，观众会拿它跟"报了几件事"对比——
    # 实测「名片三行字」的第三行独吞 4 章 / 51% 时长，评语是「后面很多内容跟这个对不上」。
    # 这一条只 WARN：v14 的「食堂五环节」就是被接受的，前提是路线图那一拍说清了"为什么这边多"。
    total = len([c for c in chs if c.get("part")])
    for g in groups:
        got = [c for c in chs if c.get("group") == g.get("name") and c.get("part")]
        if len(got) >= 3 and total and len(got) > total * 0.5:
            warns.append(f"分组「{g.get('name')}」占了 {len(got)}/{total} 章（过半）："
                         f"确认路线图那一拍说清了「为什么这边多」（v16 规则 64），"
                         f"否则观众会说「说三件事、后面讲了好多」")


def chapter_secs(scenes, tl):
    """每章时长：优先用 timeline.json（配音之后），否则按字数估。"""
    out = {}
    if tl:
        for s in tl.get("scenes", []):
            out[s["index"]] = s["end"] - s["start"]
        # timeline 与当前 SCENES 不匹配（改过结构还没重跑 build_audio_cont）就整份弃用，
        # 免得某几章算成 0 秒、把“一章塞两件事”漏过去
        if len(out) == len(scenes) and all(i in out for i in range(len(scenes))):
            return out, "timeline"
    for i, sc in enumerate(scenes):
        chars = sum(len(b[0]) for b in sc["beats"])
        out[i] = chars / CPS
    return out, "estimate"


# ---------------------------------------------------------------- v36：叙事顺序在 0.9 就要定
WHEN_YEAR = re.compile(r"(1[89]\d{2}|20\d{2})")


def _when_year(w):
    """把结构卡里的 when 解析成年份：1915.4 → 1915，1900s → 1900，战后 → None。"""
    if w is None:
        return None
    t = str(w).strip()
    m = WHEN_YEAR.search(t)
    if m:
        return int(m.group(1))
    m = re.match(r"^(\d{3,4})\s*s$", t)
    if m:
        return int(m.group(1))
    return None


def check_card_design(struct, chs, fails, warns, card_mode):
    """结构卡里的「叙事顺序」四项：cast / opening / 每章 when / 每章 t 预算。

    为什么放在 0.9、而不是等成片被否（v36）：一条 2:16 的人物片，配音、字幕、画面、十个门禁
    全 PASS，观众却说「大家不熟悉这个人，素材拼接还很跳跃，直接弃看」。四处病灶——
    开场是代词 + 比喻、同章两个时间框架、三件事不报号、章长差 2 倍——全都是结构卡上就能看见的；
    而当时的结构卡只写了 q / part / handoff（承诺兑现、一章一问、交接句），一个字都没提
    「观众认不认识这个人、时间往哪走、观众知不知道走到第几步、哪章比别人长一倍」。

    这四项写不出来就别开写 beat：改结构卡 5 分钟；改完成片要重配 + 重对齐 + 重渲，实测 35 分钟。
    """
    cast = struct.get("cast") or []
    opening = struct.get("opening") or {}
    missing = []
    if not cast:
        missing.append("cast（观众要记住的人/机构，≤3 个）")
    if not opening.get("anchor"):
        missing.append("opening.anchor（第 1 拍用哪个观众已经认识的名词起手）")
    if opening.get("name_at") is None:
        missing.append("opening.name_at（名字出现在第几拍，≤2）")
    for i, c in enumerate(chs):
        if c.get("part") and not c.get("when"):
            missing.append("scene %d 的 when（这一章发生在哪一年/哪个阶段）" % i)
        if c.get("t") is None:
            missing.append("scene %d 的 t（目标秒数预算）" % i)
    if missing:
        msg = ("结构卡缺叙事顺序字段（v36）：" + "；".join(missing[:6])
               + ("…" if len(missing) > 6 else "")
               + "。这四项决定「观众认不认识这个人、时间往哪走、走到第几步、哪章特别长」，"
                 "写 beat 之前就要定，定完跑 `check_structure.py --card`")
        (fails if card_mode else warns).append(msg)

    if cast:
        print("  要观众记住的人/机构（cast）：" + "、".join(str(c) for c in cast))
        if len(cast) > 3:
            fails.append("cast 有 %d 个（%s）：2–3 分钟的片子 ≤3 个；每多一个就多一次"
                         "「这是谁」的走神，砍掉或压成「他的朋友」（规则 97）"
                         % (len(cast), "、".join(str(c) for c in cast)))

    if opening:
        anc = opening.get("anchor")
        anc_s = "、".join(anc) if isinstance(anc, (list, tuple)) else str(anc or "")
        nat = opening.get("name_at")
        print("  开场设计：锚词「%s」，名字在第 %s 拍" % (anc_s, nat))
        if anc_s:
            try:
                import check_flow as _cf
                hit = [w for w in _cf.ANCHOR if w in anc_s] or [w for w in _cf.KNOWN if w in anc_s]
            except Exception:
                hit = None
            if hit is not None and not hit:
                fails.append("opening.anchor「%s」不在「观众已经认识」的词表里"
                             "（粮食/化肥/油价/工资/手机…，见 check_flow.ANCHOR）："
                             "不熟的人第一句必须落在观众认识的东西上（规则 96）" % anc_s)
        if nat is not None and int(nat) > 2:
            fails.append("opening.name_at = %s：名字最迟第 2 拍，前两拍还在用没有定义的指代，"
                         "观众读到的是「你在说谁」（规则 96）" % nat)

    last, last_i = None, None
    for i, c in enumerate(chs):
        if not c.get("part"):
            continue
        y = _when_year(c.get("when"))
        if y is None:
            continue
        if last is not None and y < last:
            fails.append("scene %d（%s）的 when=%s 比上一章（scene %d，%s）更早："
                         "正文只许往前走，远跳的段落搬到开场当预告片（规则 97）"
                         % (i, c.get("label"), c.get("when"), last_i,
                            chs[last_i].get("when")))
        last, last_i = y, i

    ts = [(i, float(c["t"])) for i, c in enumerate(chs) if c.get("t") is not None]
    if len(ts) == len(chs) and ts:
        vals = [v for _, v in ts]
        mx, mn, total = max(vals), min(vals), sum(vals)
        print("  章长预算：" + " / ".join("%.0fs" % v for v in vals)
              + " = %.0fs，最长/最短 = %.2f" % (total, mx / max(mn, 0.1)))
        if mx / max(mn, 0.1) > 1.8:
            fails.append("章长预算最长 %.0fs / 最短 %.0fs = %.2f 倍（阈值 1.8）："
                         "最长那章一定塞了两个问题，先砍再写 beat（规则 98）"
                         % (mx, mn, mx / max(mn, 0.1)))
        if not (100 <= total <= 210):
            warns.append("章长预算合计 %.0fs，落在 1:40–3:30 之外："
                         "超 3:30 完播会掉，少于 1:40 撑不起「三件事」" % total)
    print()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-chapter", type=float, default=40.0,
                    help="单章时长上限（秒），超了多半是塞了两件事")
    ap.add_argument("--max-beats", type=int, default=8, help="单章 beat 数上限")
    ap.add_argument("--card", action="store_true",
                    help="0.9 设计期：只查结构卡（cast/opening/when/t 缺了直接 FAIL），"
                         "可以还没有 beat / timeline")
    ap.add_argument("--script", default=None,
                    help="指定另一份 script_data.py（回归旧版用，如 out/v1/script_data_v1.py）")
    a = ap.parse_args()

    smod = script_data
    if a.script:
        import importlib.util
        spec = importlib.util.spec_from_file_location("_struct_target", a.script)
        smod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(smod)

    scenes = smod.SCENES
    beats = smod.flatten()
    tl = load_timeline(BASE / "out" / "timeline.json", required=False)
    secs, src = chapter_secs(scenes, tl)

    struct = getattr(smod, "STRUCTURE", None)
    promises = spoken_promises(beats)
    fails, warns = [], []

    print(f"章节 {len(scenes)} 个 / beat {len(beats)} 个 / 时长来源：{src}\n")

    # 1) 口播报了条数 → 必须有结构卡，且章数（part>0）相等
    if promises:
        for bid, phrase, n in promises:
            print(f"  口播承诺：{bid} 「{phrase}」→ {n} 件")
        print()
        if not struct:
            fails.append("口播报了条数，但没有 STRUCTURE 结构卡：要么去掉“N 件事”的说法，"
                         "要么把结构写成 STRUCTURE（一章一问），再跑一次")
        else:
            pn = struct.get("promise_n")
            if pn is not None and any(n != pn for _, _, n in promises):
                fails.append(f"口播承诺数与 STRUCTURE.promise_n={pn} 不一致："
                             + "、".join(f"{ph}→{n}" for _, ph, n in promises))
    elif struct and struct.get("promise_n"):
        warns.append("STRUCTURE 里写了 promise_n，但口播里没报条数——"
                     "观众没有被承诺，章节数不必等于它（确认这是有意的）")

    if not struct:
        print("[warn] 没有 STRUCTURE：只做了时长/beat 数体检，承诺与章节的对应关系没检查")
        struct = {"chapters": [{"scene": i} for i in range(len(scenes))]}

    chs = struct.get("chapters") or []
    if len(chs) != len(scenes):
        fails.append(f"结构卡 {len(chs)} 行 vs SCENES {len(scenes)} 章：一一对应才能查")

    # 2) 承诺数 = part>0 的不同编号数；同一个 part 不许跨两章
    parts = [c.get("part", 0) for c in chs]
    real = sorted({x for x in parts if x})
    pn = struct.get("promise_n")
    if pn:
        if len(real) != pn:
            fails.append(f"承诺 {pn} 件，结构卡里却有 {len(real)} 件（part={real}）——"
                         f"要么砍章节，要么改口播")
        for x in real:
            idx = [i for i, v in enumerate(parts) if v == x]
            if len(idx) > 1:
                span = sum(secs.get(i, 0) for i in idx)
                msg = (f"第 {x} 件占了 {len(idx)} 章（scene {idx}，合计 {span:.0f}s）："
                       f"一个承诺项用两章，多半是把两件事写成了一件")
                if span > 45:
                    fails.append(msg + "——合并成一章，或把第二件事砍掉")
                else:
                    warns.append(msg + "（确认这是有意的）")
        if real and real != list(range(1, len(real) + 1)):
            warns.append(f"part 编号不连续：{real}")

    # 3) 逐章：问句、时长、beat 数、交接句
    print(f"{'章':<28}{'问句':<24}{'part':<6}{'拍':<4}{'秒':<7}交接")
    for i, sc in enumerate(scenes):
        c = chs[i] if i < len(chs) else {}
        q = (c.get("q") or "").strip()
        part = c.get("part", 0)
        handoff = c.get("handoff")
        nb = len(sc["beats"])
        sec = secs.get(i, 0)
        flag = ""
        if not q:
            fails.append(f"scene {i}（{sc['label']}）没写 q：这一章到底回答什么？")
        elif len(q) > 18:
            warns.append(f"scene {i} 的 q 超过 18 字：「{q}」——一个问句说不完，说明这章是拼的")
        if sec > a.max_chapter:
            fails.append(f"scene {i}（{sc['label']}）{sec:.0f}s > {a.max_chapter:.0f}s："
                         f"一章只回答一个问题，超时多半是塞了两件事")
        if nb > a.max_beats:
            fails.append(f"scene {i}（{sc['label']}）{nb} 拍 > {a.max_beats} 拍：同上")
        if nb < 2:
            warns.append(f"scene {i} 只有 {nb} 拍：不如并进相邻章")
        if i < len(scenes) - 1 and not handoff:
            warns.append(f"scene {i} → {i + 1} 缺 handoff：观众在这一跳最容易迷路")
        print(f"{sc['label'][:26]:<28}{q[:22]:<24}{part:<6}{nb:<4}{sec:<7.0f}"
              f"{(handoff or '')[:24]}{flag}")

    print()
    # 4) 交接句必须念出来（v18）——「中间跳跃、突然换话题」就是这一项漏掉的
    check_handoffs(chs, scenes, beats, fails, warns)
    check_question_once(chs, scenes, beats, fails)

    # 5) 路线图（分组）与章节字面对齐——「就两层 / 后面讲了好多」就是这一项漏掉的
    check_groups(struct, chs, beats, fails, warns)

    # 6) 叙事顺序（v36）：cast / opening / 每章 when / 章长预算
    #    --card 时不看 beat，专给「写 beat 之前」用；缺字段直接 FAIL
    check_card_design(struct, chs, fails, warns, a.card)

    return report(fails, warns, fail_lead="\n",
                  fail_fmt="FAIL（{f} 项）—— 先改结构卡，再动 beat/配音",
                  pass_fmt="PASS（{w} 个提醒）")


if __name__ == "__main__":
    sys.exit(main())
