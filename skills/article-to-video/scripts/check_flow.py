# -*- coding: utf-8 -*-
"""叙事流畅度门禁：观众不认识这个人，为什么还能跟下去。

为什么单做一个脚本：一条片子的配音、字幕、画面、十个门禁全 PASS，观众的评语是
「**大家不熟悉这个人，视频是各个素材的拼接，拼接的感觉还很跳跃，就会让人觉得莫名其妙，
直接弃看**」。问题不在任何一条既有门禁里——`check_structure` 管"承诺几张、分组装不装得下"，
`check_plain` 管"听不听得懂"，`check_sync` 管"图跟不跟得上"，**没有人管"顺序是不是人能跟的"**。

那一条片子（v1，2:16）具体错在四处，都是可以数出来的：

  1. 开场第一句是「**他**把空气变成了面包」——人称代词开头。观众还不认识"他"，
     第一句就在用一个没有定义的指代，读到的是"你在说谁？"。
     v2 改成「今天世界上一半的**粮食**，靠一种**化肥**养着」：先用观众认识的东西锚住，
     第二拍才给名字。
  2. 02 章里 1914 → 1915.4 → **"五年后"**（1920）→ 又回到 **"几天后"**（1915）。
     一次远跳 + 一次回跳，同一章里两个时间框架，观众读到的是跳帧。
  3. 三件事只在画面左上角写着，口播从不报号——观众不知道自己走到第几件。
  4. 章长 17 / 27 / **37** / 21 / 31 秒：02 章 40 秒里换了 6 个场景，
     后面几章突然变短，"讲了好多"的感觉就是这么来的。

四条判据（都能从 `script_data.py` 数出来）：

  A. 开场锚定：第 1 拍不许以人称代词开头，且必须出现一个"观众已经认识"的名词
     （粮食 / 化肥 / 油价 / 工资 / 手机……见 `ANCHOR`）；声明了 `CAST` 时，
     第一个人名必须在前 2 拍内出现，并且全片最多 3 个人/机构（2–3 分钟的体量）。
  B. 时间框架：同一场景内，**先远跳（N年后）再回跳（几天后/第二天/当晚）** 判 FAIL；
     明写的年份（一九一四年 / 1915）倒退也判 FAIL。开场（scene 0）当预告片，不参与。
  C. 报号：每个 part>0 的章，第一拍要说「第 N 件 / 第 N 个 / 第 N 步」之类；
     路线图那一拍说了几件，就得有几个号。
  D. 章长均衡：max/min > 1.8（或最长章比最短多 12 秒以上）判 FAIL——
     不是"超时"，是"某章塞了别人两章的活"。

用法：
  python check_flow.py                       # 读项目里的 script_data.py
  python check_flow.py --script out/v1/script_data_v1.py   # 拿旧版回归（必须 FAIL）
  python check_flow.py --max-ratio 1.8 --max-cast 3
退出码：PASS 0 / FAIL 1
"""
import argparse
import re
import sys
from pathlib import Path

from skill_common import load_script, load_timeline, report

BASE = Path(__file__).resolve().parent
CPS = 5.7

# 观众"已经认识"的东西：日常名词。开场第 1 拍里必须出现至少一个。
# v65 注意：这里只查「熟悉度」，不查「原文是否成立」；选词必须来自原文，
# 不要为了过门禁自造任务目标/场景（如原文只讲近地轨道却写「冲着火星去」）。规则 154。
ANCHOR = [
    "粮食", "饭", "米饭", "面包", "面条", "菜", "肉", "奶", "化肥", "肥料", "农药", "种子",
    "油价", "汽油", "电费", "水费", "房租", "房价", "工资", "收入", "税", "贷款", "存款",
    "手机", "电脑", "芯片", "电池", "充电", "WiFi", "网络", "快递", "外卖", "网购",
    "机票", "火车", "高铁", "地铁", "公交", "车票", "堵车", "医院", "挂号", "药", "疫苗",
    "保险", "银行", "信用卡", "学费", "考试", "作业", "加班", "老板", "同事",
    "树", "火星", "航天飞机", "暴风雪号", "能源号", "火箭", "卫星", "飞机",
]
# 开场第 1 拍以这些词开头 = 在用一个还没定义的指代
PRONOUN_HEAD = ("他", "她", "它", "他们", "她们", "这个人", "此人", "该人",
                "这位", "那位", "这人", "有个人", "有一个人", "有人")
# 观众**本来就知道**的人/品牌：名字本身就能当锚，不必先锚物（"马斯克又…"可以直接开头）
KNOWN = ["马斯克", "黄仁勋", "爱因斯坦", "乔布斯", "比尔·盖茨", "库克", "马云", "马化腾",
         "雷军", "任正非", "张一鸣", "特朗普", "拜登", "普京", "鲁迅", "金庸", "张雪峰",
         "OpenAI", "SpaceX", "特斯拉", "英伟达", "苹果", "华为", "腾讯", "阿里", "字节"]

YEAR_ABS = re.compile(r"(?<![\d.])(1[89]\d{2}|20\d{2})(?![\d.])")
YEAR_CN = re.compile(r"([一二三四五六七八九十〇零]{4})\s*年")
CN_D = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "〇": 0, "零": 0}
CN_NUM = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
# 远跳：把时间框架往前推好几年
REL_FAR = re.compile(r"([一二两三四五六七八九十\d]+)\s*年后")
REL_NEXT = re.compile(r"(第二年|次年|翌年|转年)")
# 回跳：把镜头拉回"刚才那几天"
REL_NEAR = re.compile(r"(几天后|几天以后|没几天|当晚|当天夜里|那天夜里|第二天|次日|隔天|"
                      r"几个月后|几个星期后|两周后|一周后|同一年|这一年)")
# 报号
NUM_ORD = re.compile(r"第\s*([一二三四五六七八九十两\d]+)\s*(件|个|条|步|种|笔|层|部分)")

# 这些版式的信息全在 extras 里；extras 丢了，render.py 只会画一个大字+空舞台。
REQUIRED_EXTRAS = {"chat", "layers", "flow", "compare", "bars", "kpi", "list", "terminal", "table"}


def year_of(text):
    """从一句口播里抽"当前年份"：明写的年份优先，其次 N年后 / 第二年。"""
    m = YEAR_ABS.search(text)
    if m:
        return int(m.group(1)), "绝对年份"
    m = YEAR_CN.search(text)
    if m:
        s = m.group(1)
        if all(c in CN_D for c in s):
            return int("".join(str(CN_D[c]) for c in s)), "中文年份"
    m = REL_FAR.search(text)
    if m:
        n = m.group(1)
        if n.isdigit():
            return int(n), f"+{n} 年"
        if n in CN_NUM:
            return CN_NUM[n], f"+{n} 年"
    if REL_NEXT.search(text):
        return 1, "+1 年"
    return None, None


def chapter_secs(mod, tl):
    scenes = mod.SCENES
    if tl:
        got = {}
        for s in tl.get("scenes", []):
            got[s["index"]] = s["end"] - s["start"]
        if len(got) == len(scenes):
            return got, "timeline"
    out = {}
    for i, sc in enumerate(scenes):
        out[i] = sum(len(t[0]) for t in sc["beats"]) / CPS
    return out, "估"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--script", default=str(BASE / "script_data.py"))
    ap.add_argument("--timeline", default=str(BASE / "out" / "timeline.json"))
    ap.add_argument("--max-ratio", type=float, default=1.8,
                    help="最长章 / 最短章 的上限（默认 1.8）")
    ap.add_argument("--max-cast", type=int, default=3,
                    help="2–3 分钟的片子里，要求观众新认识的人/机构上限（默认 3）")
    a = ap.parse_args()

    mod = load_script(a.script)
    beats = mod.flatten()
    scenes = mod.SCENES
    try:
        tl = load_timeline(a.timeline, required=False)
        if tl is not None and len(tl.get("beats", [])) != len(beats):
            tl = None        # 时间轴与当前脚本不匹配（改过文案还没重跑），别拿旧时长判
    except Exception:
        tl = None
    secs, src = chapter_secs(mod, tl)
    struct = getattr(mod, "STRUCTURE", None) or {}
    chapters = struct.get("chapters") or []
    fails, warns = [], []

    print(f"{a.script}\n{len(beats)} 拍 / {len(scenes)} 场 / 时长来源：{src}\n")

    # ---------------------------------------------------------------- A 开场锚定
    # v36：cast / opening 是**结构卡上的字段**（`check_structure.py --card` 在 0.9 就查过），
    # 这里做第二遍：确认写出来的 beat 真的兑现了那张卡（别卡上写"锚粮食"、正文却还是"他把…"）。
    first = beats[0]
    t1 = first["text"]
    print(f"[A] 开场第 1 拍（{first['id']}）：「{t1}」")
    op = struct.get("opening") or {}
    if op.get("anchor"):
        anc = op["anchor"]
        anc_s = "、".join(anc) if isinstance(anc, (list, tuple)) else str(anc)
        miss = [w for w in (anc if isinstance(anc, (list, tuple)) else [anc_s]) if w not in t1]
        if miss:
            fails.append(
                f"结构卡 opening.anchor 写的是「{anc_s}」，但第 1 拍里没有"
                f"（缺：{'、'.join(miss)}）——卡和正文对不上，观众听到的还是没有一个锚（规则 96）")
        else:
            print(f"    结构卡声明的锚词兑现了：{anc_s}")
    if op.get("name_at") is not None:
        nat = int(op["name_at"])
        print(f"    结构卡声明名字在第 {nat} 拍出现")
    if t1.startswith(PRONOUN_HEAD):
        fails.append(
            f"开场第 1 拍以「{t1[:2]}」开头——观众还不认识这个指代。"
            f"第一句要用**观众已经认识的名词**起手（粮食/化肥/油价/工资…），"
            f"名字放到第 2 拍再说（规则 96）")
    hits = [w for w in ANCHOR if w in t1]
    known = [w for w in KNOWN if w in t1]
    if known:
        print(f"    第 1 拍里有观众本来就知道的名字：{'、'.join(known[:2])}（可以直接开头）")
        hits = hits or known
    if hits:
        print(f"    锚词：{'、'.join(hits[:4])}")
    else:
        fails.append(
            f"开场第 1 拍里没有一个「观众已经认识」的名词（粮食/化肥/油价/工资/手机…）。"
                f"不熟悉的题材尤其要先说清「这件事跟观众有什么关系」，再给名字（规则 96）")
    cast = struct.get("cast") or getattr(mod, "CAST", None)
    if cast:
        print(f"    要记住的人/机构（CAST）：{'、'.join(cast)}")
        if len(cast) > a.max_cast:
            fails.append(
                f"CAST 有 {len(cast)} 个（{'、'.join(cast)}）：2–3 分钟的片子里，"
                f"每多一个要观众新认识的人/机构，就多一次「这是谁」的走神；"
                f"砍到 ≤{a.max_cast} 个，或把次要的压成「他的朋友」「那个同事」（规则 97）")
        for i, name in enumerate(cast):
            first_at = next((bi for bi, b in enumerate(beats) if name in b["text"]), None)
            if first_at is None:
                continue
            if i == 0 and first_at > 1:
                fails.append(
                    f"第一个人名「{name}」到第 {first_at + 1} 拍才出现：观众前 "
                    f"{first_at} 拍不知道在说谁，先锚物、再给名字，名字最迟第 2 拍（规则 96）")
            print(f"      {name}: 第 {first_at + 1} 拍首现")
    else:
        print("    （没有声明 CAST：跳过「要记住几个人」的检查，建议补上）")

    # ---------------------------------------------------------------- B 时间框架
    print("\n[B] 时间框架（开场当预告片，不参与；正文只许往前走）")
    txt, _k = {}, 0          # (scene, beat_in_scene) → 口播；flatten() 按场顺序铺开
    for _si, _sc in enumerate(scenes):
        for _bi in range(len(_sc["beats"])):
            txt[(_si, _bi)] = beats[_k]["text"] if _k < len(beats) else ""
            _k += 1
    cursor = None
    for si, sc in enumerate(scenes):
        rows = []
        for bi in range(len(sc["beats"])):
            bid = f"{si:02d}_{bi:02d}"
            text = txt.get((si, bi), "")
            y, how = year_of(text)
            near = REL_NEAR.search(text)
            if si > 0:
                if y is not None:
                    if how and how.startswith("+"):
                        new_y = (cursor if cursor is not None else 0) + y
                    else:
                        new_y = y
                    if cursor is not None and new_y < cursor:
                        fails.append(
                            f"{bid} 把年份往回拉了：{cursor} → {new_y}（{how}）。"
                            f"观众的时间框架被打断，读起来就是「跳」（规则 97）")
                    cursor = new_y
                    rows.append(f"{bid} = {cursor}（{how}）")
                elif near:
                    rows.append(f"{bid} = {near.group(1)}")
            jn = how if y is not None else (near.group(1) if near else "")
            print(f"    {bid}  {jn:<12s} {text[:30]}")
        if si > 0:
            # 同一场景里"先远跳、后回跳" = 两个时间框架，观众觉得跳
            texts = [txt.get((si, bi), "") for bi in range(len(sc["beats"]))]
            far_idx = [bi for bi, t in enumerate(texts)
                       if REL_FAR.match(t) or REL_NEXT.search(t)]
            near_idx = [bi for bi, t in enumerate(texts) if REL_NEAR.search(t)]
            if far_idx and near_idx and max(near_idx) > min(far_idx):
                fails.append(
                    f"scene {si}（{sc['label']}）先远跳（第 {min(far_idx) + 1} 拍）"
                    f"又回跳（第 {max(near_idx) + 1} 拍）：同一章里两个时间框架，"
                    f"观众读到的是跳帧。把远跳那几拍挪到开场（预告片）或本章末尾（规则 97）")
            if rows:
                print("    本章时间轴：" + " → ".join(rows))
            # 卡与正文对账：结构卡写了 when，正文里却找不到这个年份 → 卡是摆设
            c_when = (chapters[si] or {}).get("when") if si < len(chapters) else None
            if c_when:
                # when 是**设计标注**（这一章从哪一年讲起），不强制念出来：
                # 把"卡上写的年份"和"这一章真正念到的年份"并排打出来，人眼对一眼即可。
                spoken = []
                for t in texts:
                    m2 = YEAR_ABS.search(t)
                    if m2:
                        spoken.append(m2.group(1))
                        continue
                    m3 = YEAR_CN.search(t)
                    if m3 and all(ch in CN_D for ch in m3.group(1)):
                        spoken.append(str(int("".join(str(CN_D[ch]) for ch in m3.group(1)))))
                print(f"    卡 when={c_when}；这一章念到的年份：{('、'.join(spoken) or '（没有明写年份）')}")

    # ---------------------------------------------------------------- C 报号
    print("\n[C] 报号（三件事只说在画面上，等于没说）")
    for si, sc in enumerate(scenes):
        c = chapters[si] if si < len(chapters) else {}
        part = c.get("part") or 0
        if not part:
            continue
        head = sc["beats"][0][0]
        m = NUM_ORD.search(head)
        ok = bool(m) and CN_NUM.get(m.group(1), 0) == part or (
            bool(m) and str(m.group(1)).isdigit() and int(m.group(1)) == part)
        print(f"    第 {part} 件「{sc['label']}」首拍：「{head[:26]}」")
        if not ok:
            fails.append(
                f"scene {si}（{sc['label']}）的第一拍没有报号（要找「第 {part} 件/条/步」）："
                f"三件事只写在画面左上角，观众就不知道自己走到哪一步；"
                f"口播报号 + 大字直接打章名（规则 98）")

    # ---------------------------------------------------------------- D 章长均衡
    print("\n[D] 章长均衡（不是超时，是某章塞了别人两章的活）")
    for i, sc in enumerate(scenes):
        print(f"    scene {i}（{sc['label'][:16]:<18s}）{secs.get(i, 0):5.1f}s")
    if len(scenes) > 1:
        mx = max(secs.values())
        mn = min(secs.values())
        who_mx = max(secs, key=lambda k: secs[k])
        who_mn = min(secs, key=lambda k: secs[k])
        ratio = mx / max(mn, 0.1)
        print(f"    最长 {mx:.1f}s（scene {who_mx}）/ 最短 {mn:.1f}s（scene {who_mn}）"
              f"= {ratio:.2f}（门槛 ≤{a.max_ratio}）")
        if ratio > a.max_ratio:
            fails.append(
                f"章长差 {ratio:.2f} 倍（scene {who_mx} {mx:.0f}s vs scene {who_mn} {mn:.0f}s）："
                f"最长那章一定塞了两个问题，最短那章其实只是一句话。"
                f"观众的原话是「后面讲了好多」，判据是这一行（规则 98）")

    # 开场总长：0–3 秒给钩子之后，不该再铺 20 秒背景（v42）
    opening = secs.get(0, 0)
    if opening > 26:
        fails.append(
            f"开场 {opening:.0f}s > 26s：第 1 拍钩子之后还在铺背景，观众早划走了。"
            f"把 3.15 亿方/300 米/一倒了之/给土剥皮这类背景移到正文，"
            f"开场只留「钩子→认名字→悬念→路线图」（规则 114）")
    elif opening > 20:
        warns.append(
            f"开场 {opening:.0f}s > 20s：钩子之后尽量 20 秒内进第一件（规则 114）")

    # 面板版式必须有 extras；丢了 extras 会得到空白 KPI / 空白对比 / 空白流程（v42）
    empty = [b for b in beats if b["layout"] in REQUIRED_EXTRAS and not b.get("extras")]
    if empty:
        fails.append(
            "这些面板版式的 extras 是空的：" + "、".join(b["id"] + "(" + b["layout"] + ")" for b in empty[:8])
            + "——render.py 只会画大字和空舞台。检查 beat 元组：图片后依次是 note、clip 布尔、extras；"
              "不要在 note 后多插一个标签字符串，否则 extras 会错位成 False（规则 118）")

    return report(fails, warns, fail_lead="\n", pass_lead="\n",
                  fail_fmt="FAIL（{f} 项）—— 先改开场/时间线/报号，再动配音",
                  pass_fmt="PASS —— 观众知道这是谁、走到第几步、时间往哪走")


if __name__ == "__main__":
    sys.exit(main())
