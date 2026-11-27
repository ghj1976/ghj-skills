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

用法：
  python check_structure.py                  # 读 script_data.STRUCTURE 与 SCENES
  python check_structure.py --max-chapter 40 --max-beats 8
退出码：PASS 0 / FAIL 1
"""
import argparse
import json
import re
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
import script_data  # noqa: E402

CPS = 5.9                      # 没有 timeline 时按这个估章时长
NUM = {"两": 2, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6,
       "2": 2, "3": 3, "4": 4, "5": 5, "6": 6}
# “只看三件事” / “两个问题” / “四条建议” / “3 个真相” 都算报数
PROMISE_RE = re.compile(
    r"(?:只看|只有|就|讲|说|是)?\s*([两二三四五六2-6])\s*(?:件|个|条)\s*"
    r"(?:事|问题|真相|建议|结论|误区|坑|判断)")


def spoken_promises(beats):
    hits = []
    for b in beats:
        for m in PROMISE_RE.finditer(b["text"]):
            phrase = m.group(0).strip()
            n = NUM[m.group(1)]
            hits.append((b["id"], phrase, n))
    return hits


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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-chapter", type=float, default=40.0,
                    help="单章时长上限（秒），超了多半是塞了两件事")
    ap.add_argument("--max-beats", type=int, default=8, help="单章 beat 数上限")
    a = ap.parse_args()

    scenes = script_data.SCENES
    beats = script_data.flatten()
    tl = None
    p = BASE / "out" / "timeline.json"
    if p.exists():
        tl = json.loads(p.read_text(encoding="utf-8"))
    secs, src = chapter_secs(scenes, tl)

    struct = getattr(script_data, "STRUCTURE", None)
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
    for w in warns:
        print(f"[warn] {w}")
    for f in fails:
        print(f"[FAIL] {f}")
    if fails:
        print(f"\nRESULT: FAIL（{len(fails)} 项）—— 先改结构卡，再动 beat/配音")
        return 1
    print(f"RESULT: PASS（{len(warns)} 个提醒）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
