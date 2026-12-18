# -*- coding: utf-8 -*-
"""白话门禁：这条片子，没有背景的人能不能看懂。

为什么单做一个脚本：v1 被否的原话是「太深奥了，没有相关背景的根本看不懂，而且信息量太大」。
配音、画面、字幕、十个门禁全 PASS——**没有人管"观众听不听得懂"**。
数一遍就清楚了：一条 2:46 的片子里十几处行话（共模误差 / 有效独立判断 / 静态优先权 /
判断锁定 / 否决权 / 问责 / 不可让渡）、7 个数字、4 个英文缩写、3 章 + 三把尺 + 一张表。
讲透版删到 2 章、3 个数字、0 处行话、「二十个人在抄同一份卷子」一个比喻——同一个素材，
观众的复述从"讲了挺多"变成"人多不算多，AI 不能替你担"。

判据（都是"能数出来"的）：
  1. 行话    每命中一处 → FAIL（必须换成日常说法，见 JARGON 表右边的建议）
  2. 阿拉伯数字（含 %）> 6 个 → FAIL：它们是"证明严谨"用的，不是"让人听懂"用的
  3. 英文缩写/单词（≥2 个字母）> 4 个 → FAIL
  4. 章节数 > 3 → WARN（讲透版一般 2 章 + 开场 + 收尾）
  5. 中文数字 > 10 处 → WARN（"二十个人""一点三个"这种留着，别堆）
  6. 非中文语境的典故/作品梗（一磅肉 / 潘多拉 / 特洛伊…）只抛梗不交底 → FAIL：
     命中词所在拍的 ±1 拍（同一章）里必须有"讲明白"的字（作品名 + 剧情，或"就是…"）

用法：
  python check_plain.py                       # 读项目里的 script_data.py
  python check_plain.py --script out/v1/script_data.py   # 拿旧版回归
  python check_plain.py --level easy          # 更严：数字 >4、英文 >2 就拦
退出码：PASS 0 / FAIL 1
"""
import argparse
import re
import sys
from pathlib import Path

from skill_common import load_script, report

BASE = Path(__file__).resolve().parent

# 行话 → 日常说法（这张表就是返工清单；命中一处就该改口播）
JARGON = {
    "共模误差": "错也错在同一个地方 / 一起错",
    "有效独立判断": "二十个人只算一个人",
    "独立判断": "自己看了一遍",
    "二阶信号": "答案先摆在那儿，人只会检查它",
    "二阶": "（同上，别用）",
    "锚定": "先看到答案，就只会检查答案",
    "静态优先权": "系统的手比人快 / 人只剩点头",
    "判断锁定": "久了就真的不会了",
    "结构性锁定": "（同判断锁定）",
    "不可逆节点": "退不回来的事",
    "可逆性": "能不能退回来",
    "否决权": "能不能拦住 / 最后看一眼",
    "问责": "出了事谁的名字在上面",
    "不可让渡": "交出去就收不回来",
    "让渡": "交出去",
    "认知承诺": "愿意为答案负责",
    "形式化模型": "有研究算过",
    "判断回路": "判断这件事",
    "冗余确认": "点头",
    "委托代理": "老板和下属",
    "逆向选择": "挑错人",
    "道德风险": "拿了钱不干活",
    "第一性原理": "（别用）",
    "底层逻辑": "（别用）",
    "赋能": "帮上忙",
    "闭环": "（别用）",
    "抓手": "（别用）",
    "颗粒度": "粗细",
    "范式": "做法",
    "心智模型": "想法",
    "鲁棒": "扛得住",
    "熵增": "越来越乱",
}
# 只数"有信息量的"中文数字：>=10 的（二十、四十八、一百）和小数（一点三）。
# "一个判断""一份建议"这类量词不算——它们不是数字，是语法。
BIG_CN = re.compile(
    r"(?:[一二三四五六七八九]?十[一二三四五六七八九]?"
    r"|[一二三四五六七八九]百[零一二三四五六七八九]?"
    r"|[一二三四五六七八九]千[零一二三四五六七八九]?"
    r"|[一二三四五六七八九]万|[一二三四五六七八九]亿"
    r"|一点[一二三四五六七八九])")
# 题材本身就绕不开的英文（AI 是这条片子的主语，不算行话）
ALLOW_ENG = {"AI", "APP", "PPT", "OK"}

# 非中文语境的典故 / 作品梗（v44，规则 120）。普通观众未必知道它是什么，
# 第一次出现要在同一章、相邻 1 拍内用白话交底。值是「讲清楚时会出现的字」：
#   - 作品梗：作品名 + 一句剧情（"他写过《威尼斯商人》：借债还不上，就割一磅肉"）
#   - 神话/寓言：一句直白解释（"阿喀琉斯之踵" → "全身上下只有脚后跟是弱点"）
# 不在这里的常见典故（莎士比亚 / 牛顿这类中文观众基本认识的）不拦；
# 名单只收「中文观众大概率不知道出处」的，新踩的坑往这里加。
ALLUSION = {
    "一磅肉": ("威尼斯商人", "借债", "还不上", "欠债", "割肉", "抵债"),
    "哈姆雷特": ("王子", "复仇", "丹麦", "莎士比亚", "扮演", "戏里"),
    "潘多拉": ("盒子", "放出来", "灾难", "魔盒"),
    "特洛伊": ("木马", "士兵", "藏", "城门"),
    "阿喀琉斯": ("脚后跟", "弱点", "踵"),
    "达摩克利斯": ("剑", "头顶", "随时"),
    "西西弗斯": ("石头", "推上", "滚下", "永无止境"),
    "薛定谔": ("猫", "既死又活", "叠加", "观测", "量子"),
    "卡夫卡": ("荒诞", "变形", "甲虫", "手续"),
    "第二十二条军规": ("自相矛盾", "死循环", "规定", "规则"),
    "俄狄浦斯": ("恋母", "弑父", "命运", "预言"),
    "斯德哥尔摩综合征": ("人质", "认同", "劫持", "同情"),
    "诺亚方舟": ("洪水", "大船", "动物", "成对"),
    "滑铁卢": ("惨败", "拿破仑", "失败", "转折"),
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--script", default=str(BASE / "script_data.py"))
    ap.add_argument("--level", choices=("easy", "plain"), default="plain",
                    help="easy = 普通人/泛人群（数字 >4、英文 >2 就拦）；plain = 默认门槛")
    a = ap.parse_args()

    mod = load_script(a.script)
    beats = mod.flatten()
    scenes = mod.SCENES
    text = "".join(b["text"] for b in beats)
    cjk = len(re.findall(r"[\u4e00-\u9fa5]", text))
    print(f"{a.script}：{len(beats)} 拍 / {len(scenes)} 章 / {cjk} 汉字")

    fails, warns = [], []

    # 1) 行话
    hits = []
    for word, plain in JARGON.items():
        for b in beats:
            if word in b["text"]:
                hits.append((b["id"], word, plain))
    if hits:
        print("\n行话命中（必须换成日常说法）：")
        seen = set()
        for bid, word, plain in hits:
            if word in seen:
                continue
            seen.add(word)
            print(f"  {bid}  「{word}」 → 建议说成「{plain}」")
        fails.append(f"口播里有 {len(seen)} 处行话："
                     + "、".join(w for _, w, _ in hits[:6])
                     + "——没有背景的人听不懂，按上面的建议逐条换成日常说法")

    # 2) 阿拉伯数字
    nums = re.findall(r"\d+(?:\.\d+)?%?", text)
    print(f"\n阿拉伯数字：{len(nums)} 个 {nums if nums else ''}")
    limit = 4 if a.level == "easy" else 6
    if len(nums) > limit:
        fails.append(f"阿拉伯数字 {len(nums)} 个（门槛 ≤{limit}）：它们证明严谨，不帮人听懂——"
                     f"只留观众能复述的那两三个（例：一点三个 / 四十八小时），其余删掉或改中文")

    # 3) 英文
    eng = [w for w in re.findall(r"[A-Za-z]{2,}", text) if w.upper() not in ALLOW_ENG]
    print(f"英文词/缩写：{len(eng)} 个 {sorted(set(eng))}")
    elimit = 2 if a.level == "easy" else 4
    if len(eng) > elimit:
        fails.append(f"英文词/缩写 {len(eng)} 个（门槛 ≤{elimit}）："
                     f"{'、'.join(sorted(set(eng))[:5])}——品牌名和缩写要么删，要么换中文说法")

    # 6) 典故 / 作品梗：只抛梗不交底（v44，规则 120）
    print("\n典故/作品梗：")
    missing = []
    for idx, b in enumerate(beats):
        for term, clues in ALLUSION.items():
            if term not in b["text"]:
                continue
            lo, hi = max(0, idx - 1), min(len(beats), idx + 2)
            window = "".join(x["text"] for x in beats[lo:hi] if x["scene"] == b["scene"])
            if any(c in window for c in clues):
                print(f"  {b['id']} 「{term}」→ 同章相邻拍里有白话解释")
            else:
                print(f"  {b['id']} 「{term}」→ 只抛梗，没交底")
                missing.append((b["id"], term))
    if missing:
        fails.append(
            "%d 处典故/作品梗没有讲明白（%s）：观众不知道这个梗是什么的时候，"
            "它不会响，只会显得跳。第一次出现先加一句白话——作品名 + 一句剧情，"
            "或「就是……」；不要把「一磅肉」「阿喀琉斯之踵」这类外部典故直接当常识 "
            "（规则 120）" % (len(missing), "、".join(t for _, t in missing[:5])))
    else:
        print("  没有未解释的典故")

    # 4) 章节数（只数"承诺项"的章；开场/收尾 part=0 不算）
    struct = getattr(mod, "STRUCTURE", None) or {}
    parts = {c.get("part") for c in (struct.get("chapters") or []) if c.get("part")}
    n_body = len(parts) if parts else max(0, len(scenes) - 2)
    print(f"正文章节：{n_body} 章（+ 开场/收尾共 {len(scenes)} 场）")
    if n_body > 3:
        warns.append(f"正文 {n_body} 章（讲透版一般 2–3 章）：多出来的那章先做一次删章测试——"
                     f"删掉它，突破点还成立吗？成立就砍成一句话")

    # 5) 中文数字
    cn = BIG_CN.findall(text)
    print(f"中文数字：{len(cn)} 处")
    if len(cn) > 10:
        warns.append(f"中文数字 {len(cn)} 处（≥10 的和小数）：留能让人复述的"
                     f"（二十个人 / 一点三个），其余的换说法或删")

    # 6) 每章的口播量（讲透版的读者是"一次听"，一章讲太多就落不住）
    for i, sc in enumerate(scenes):
        n = sum(len(b[0]) for b in sc["beats"])
        if n > 240:
            warns.append(f"scene {i}（{sc['label']}）口播 {n} 字 > 240：一章讲太多，"
                         f"观众一次听记不住——砍到一个问句能回答的体量")

    return report(fails, warns, fail_fmt="FAIL （{w} 个提醒）",
                  pass_fmt="PASS （{w} 个提醒）")


if __name__ == "__main__":
    sys.exit(main())
