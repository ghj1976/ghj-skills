# -*- coding: utf-8 -*-
"""钩子梯子门禁：钩子不是开场专利，正文也要隔几秒来一个新的、一个比一个大（v73）。

为什么单做一个脚本：一条片子的 pre 门禁、音色三关、切点同步、check_all 全 PASS，
观众的自评只有一句「整个故事推进感觉不够吸引人，很容易让人弃读，直接离开，请优化下，
开头有钩子，中间隔一段就又有一个钩子，层层递进的钩子」。回去量时间轴才看见两处：

  · 钩子断档：开场 5 个钩子在 16.0 秒用完，下一个钩子要等到 45.4 秒（01_07），
    中间 **29.4 秒**全是除零 → 异常 → 溢出 → 单点的机制说明——没有一个新问题、没有一次反转、
    没有一个新数字。
  · 章内平铺：第 02 章是 6 条并列事实（试验版 / 五月前科 / 评估过 / 选型政治 / Unix 界面 / COTS），
    每条都对，但彼此不分先后、不分轻重——观众读到的是清单，不是梯子。

check_hooks.py 只管前 15 秒（把观众留下来），「留下来之后会不会在 20–50 秒划走」没有门禁在管。

判据（读 `script_data.STRUCTURE['hook_ladder']`，每条 `{"at": 拍号, "type": 类型, "beat": 一句话}`）：

  [A] 梯子够长：条目 ≥8（2–3 分钟的片子，约每 8–12 秒一条）
  [B] 每章都有钩子：开场 ≥3 条；正文每章 ≥2 条；收尾章 ≥1 条
  [C] 章首接住、章末抛出：每章前 2 拍里有一条（章首钩 / 接住上一章的章末钩），
      后 2 拍里有一条（章末钩 → 变成下一章首拍的问题）
  [D] 不许断档：正文相邻钩子的最大间隔 ≤18s（>12s 报 WARN）；中位间隔 >8s 报 WARN
      （收尾章内部只回结论、不再抛新钩，那一段的间隔不计入最大空档）

时间优先取 `out/timeline.json`（mock 或成片时间轴都行，拍数对不上就不用）；没有时间轴时按
5.7 字/秒估，表头会写明来源。`hook_ladder` 缺省时退回去从 `hooks[].at` 里抽拍号（老项目只登记了
开场那几条，正文 0 条 → FAIL 并提示补梯子）。

用法：
  python check_hook_gap.py                                             # 读项目里的 script_data.py
  python check_hook_gap.py --script out/v1_backup/script_data_v1.py    # 回归：旧版必须 FAIL
  python check_hook_gap.py --max-gap 18 --warn-gap 12 --min-ladder 8
退出码：PASS 0 / FAIL 1
"""
import argparse
import re
import sys
from pathlib import Path

from skill_common import load_script, load_timeline, report

BASE = Path(__file__).resolve().parent
CPS = 5.7
BID = re.compile(r"(\d{2})_(\d{2})")

MIN_LADDER = 8          # 2–3 分钟的片子，钩子梯子至少这么多条
MEDIAN_WARN = 8.0       # 中位间隔超过这个数就是整体偏疏


def norm_entries(struct):
    """梯子条目 → [(beat_id, type, label)]；hook_ladder 优先，缺省退到 hooks[].at。"""
    ladder = struct.get("hook_ladder") or []
    out = []
    if ladder:
        for e in ladder:
            if isinstance(e, str):
                m = BID.search(e)
                if m:
                    out.append((m.group(0), "钩子", ""))
                continue
            at = str(e.get("at") or "")
            m = BID.search(at)
            if m:
                out.append((m.group(0), str(e.get("type") or "钩子"), str(e.get("beat") or "")))
        return out, "hook_ladder"
    # 兼容老项目：从 hooks[].at 文本里抽拍号（"01_01 → 01_03 回收" 这种一处抽多个）
    for h in struct.get("hooks") or []:
        at = str(h.get("at") or "")
        for m in BID.finditer(at):
            out.append((m.group(0), str(h.get("type") or "钩子"), str(h.get("text") or "")[:30]))
    return out, "hooks[].at（没写 hook_ladder）"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--script", default=str(BASE / "script_data.py"))
    ap.add_argument("--timeline", default=str(BASE / "out" / "timeline.json"))
    ap.add_argument("--max-gap", type=float, default=18.0, help="正文相邻钩子最大间隔上限（默认 18s，FAIL）")
    ap.add_argument("--warn-gap", type=float, default=12.0, help="超过这个间隔报 WARN（默认 12s）")
    ap.add_argument("--min-ladder", type=int, default=MIN_LADDER, help="梯子最少条数（默认 8）")
    a = ap.parse_args()

    mod = load_script(a.script)
    beats = mod.flatten()
    struct = getattr(mod, "STRUCTURE", None) or {}
    scenes = list(getattr(mod, "SCENES", None) or [])
    labels = [(s.get("label") or s.get("id") or f"scene {i}") for i, s in enumerate(scenes)]
    order = [b["id"] for b in beats]
    idx = {bid: i for i, bid in enumerate(order)}
    scene_of = {b["id"]: b["scene"] for b in beats}
    n_scene = len(scenes) or (max(scene_of.values()) + 1 if scene_of else 1)
    last_scene = n_scene - 1

    # 时间：timeline 优先（拍数对得上才用），否则按字数估
    times, src = None, "估（5.7 字/秒）"
    try:
        tl = load_timeline(a.timeline, required=False)
    except Exception:
        tl = None
    if tl and len(tl.get("beats", [])) == len(beats) and all("id" in b for b in tl["beats"]):
        got = {b["id"]: float(b["start"]) for b in tl["beats"]}
        if all(bid in got for bid in order):
            times, src = got, "timeline"
    if times is None:
        times, acc = {}, 0.0
        for b in beats:
            times[b["id"]] = acc
            acc += max(len(b["text"]), 1) / CPS

    raw, src_ladder = norm_entries(struct)
    entries, seen, unknown = [], set(), []
    for bid, typ, label in raw:
        if bid not in idx:
            unknown.append(bid)
            continue
        if bid in seen:
            continue
        seen.add(bid)
        entries.append({"id": bid, "t": times[bid], "scene": scene_of[bid],
                        "type": typ, "label": label})
    entries.sort(key=lambda e: (e["t"], idx[e["id"]]))

    print(f"{a.script}\n{len(beats)} 拍 / {n_scene} 场；钩子梯子 {len(entries)} 条"
          f"（来源 {src_ladder}；时间 {src}）\n")

    fails, warns = [], []
    if unknown:
        warns.append(f"hook_ladder 里有不存在的拍号：{'、'.join(unknown[:6])}（拍号写成了上一版的？）")

    # ---------------------------------------------------------------- A 梯子够长
    print(f"[A] 钩子梯子条数（门槛 ≥{a.min_ladder}）")
    if len(entries) < a.min_ladder:
        fails.append(
            f"钩子梯子只有 {len(entries)} 条（门槛 ≥{a.min_ladder}）：2–3 分钟的片子约每 8–12 秒"
            f"要有一个新钩子/新问题/反转，在 STRUCTURE['hook_ladder'] 里逐条登记（规则 171）")
    else:
        print(f"    {len(entries)} 条 ok")

    # ---------------------------------------------------------------- B 每章都有钩子
    print("\n[B] 每章的钩子条数（开场 ≥3；正文每章 ≥2；收尾 ≥1）")
    per_scene = {}
    for e in entries:
        per_scene.setdefault(e["scene"], []).append(e)
    for si in range(n_scene):
        n = len(per_scene.get(si, []))
        need = 3 if si == 0 else (1 if si == last_scene else 2)
        name = labels[si] if si < len(labels) else f"scene {si}"
        print(f"    scene {si}（{name[:18]}）{n} 条（要求 ≥{need}）")
        if n < need:
            fails.append(
                f"scene {si}（{name}）只有 {n} 条钩子（要求 ≥{need}）：这一章没有新钩子/新问题/反转，"
                f"观众读到这儿就是「开始念清单了」，划走（规则 171）")

    # ---------------------------------------------------------------- C 章首接住 / 章末抛出
    print("\n[C] 章首接住、章末抛出（正文每章前 2 拍、后 2 拍里都要有一条梯子）")
    for si in range(1, n_scene):
        ids = [b["id"] for b in beats if b["scene"] == si]
        head, tail = ids[:2], ids[-2:]
        hs = [e for e in entries if e["id"] in head]
        ts = [e for e in entries if e["id"] in tail]
        name = labels[si] if si < len(labels) else f"scene {si}"
        print(f"    scene {si}（{name[:18]}）章首 {'、'.join(e['id'] + '·' + e['type'] for e in hs) or '—'}"
              f" ；章末 {'、'.join(e['id'] + '·' + e['type'] for e in ts) or '—'}")
        if not hs:
            fails.append(
                f"scene {si}（{name}）前 2 拍里没有钩子：上一章末抛出的问题/悬念，这一章第一句就要"
                f"正面接住（「第三件，让海军和工程师撕破脸的，是……」），别换成平铺的简历句（规则 171–172）")
        if not ts:
            fails.append(
                f"scene {si}（{name}）后 2 拍里没有钩子：章末要抛一个比前面更大的问题/反转，"
                f"变成下一章的首拍（规则 171）")

    # ---------------------------------------------------------------- D 间隔
    print(f"\n[D] 钩子间隔（正文 ≤{a.max_gap:g}s；>{a.warn_gap:g}s 提醒；收尾章内部不计入最大空档）")
    gaps = []
    for k, e in enumerate(entries):
        name = labels[e["scene"]][:16] if e["scene"] < len(labels) else ""
        if k == 0:
            print(f"    {e['t']:6.1f}s  {e['id']}  {e['type']:<8s} {name:<16s} → {e['label'][:30]}")
            continue
        prev = entries[k - 1]
        gap = e["t"] - prev["t"]
        tail = e["scene"] >= last_scene
        if not tail:
            gaps.append((gap, prev["id"], e["id"]))
        mark = f"+{gap:4.1f}s" + ("（收尾）" if tail else "")
        print(f"    {e['t']:6.1f}s  {e['id']}  {e['type']:<8s} {name:<16s} → {e['label'][:30]}  {mark}")

    if gaps:
        mx = max(gaps, key=lambda g: g[0])
        gs = sorted(g for g, _, _ in gaps)
        n = len(gs)
        med = gs[n // 2] if n % 2 else (gs[n // 2 - 1] + gs[n // 2]) / 2
        print(f"\n    正文最大间隔 {mx[0]:.1f}s（{mx[1]} → {mx[2]}，上限 {a.max_gap:g}s）；"
              f"中位 {med:.1f}s（{n} 个间隔）")
        if mx[0] > a.max_gap:
            fails.append(
                f"正文钩子最大间隔 {mx[0]:.0f}s（{mx[1]} → {mx[2]}）> {a.max_gap:g}s：这段时间没有新问题、"
                f"没有反转、没有新数字，观众会在这里划走。把这段里最具体的 1–2 个事实（反例/前科/数字/"
                f"人物原话）提成钩子拍，登记进 hook_ladder（规则 171）")
        elif mx[0] > a.warn_gap:
            warns.append(
                f"正文钩子最大间隔 {mx[0]:.0f}s（{mx[1]} → {mx[2]}）> {a.warn_gap:g}s：可以再塞一个"
                f"反转/数字进去（规则 171）")
        if med > MEDIAN_WARN:
            warns.append(
                f"钩子中位间隔 {med:.1f}s > {MEDIAN_WARN:g}s：整体偏疏，钩子梯子要「隔几拍一个新东西」，"
                f"不是每章一头一尾各一个（规则 171）")
    else:
        warns.append("没有量到正文相邻钩子的间隔（梯子条目太少或全在收尾章）")

    return report(fails, warns, fail_lead="\n", pass_lead="\n",
                  fail_fmt="FAIL（{f} 项）—— 先补钩子梯子，再改正文；改到口播就要重配那一段",
                  pass_fmt="PASS —— 钩子不是只在开场：正文隔几秒有一个，章首接住、章末抛出")


if __name__ == "__main__":
    sys.exit(main())
