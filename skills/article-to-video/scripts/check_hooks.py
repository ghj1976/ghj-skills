# -*- coding: utf-8 -*-
"""开场门禁：前 15 秒会不会被划走（v37）。

为什么单做一个脚本：一条片子的结构、配音、字幕、十一道门禁全 PASS，用户的反馈只有一句
「开头不够吸引人，容易让人划走，开头突出下先进的航天设备，也需要用大家都习惯的重启大法
这种反差感」。数完才发现问题不在配音也不在画面：

    v1 开场：表情包（尺寸反差）→ 名字 → 哑了 → 回话 → 「可他们干的不是重启，是三件事」
             —— 先进的"分量"只放在第 2 拍的一句"一光日"里；
             **原文最好笑的梗（重启）在第 4 拍就被当场否掉**（"可那帮人干的不是重启"），
             观众刚想笑就被纠正，剩下的是一条信息转述。

v2 的改法（就是这条片子现在的开场）：**先把"牛"立住，再让"土办法"砸下来，梗先响一下再转折**：

    [1] 259 亿公里 / 四十九年 / 还在发信号   ← 先进
    [2] 拍过活火山、拍过一个像素的地球        ← 更牛
    [3] 可上个月十四号，它突然不吭声了        ← 冲突
    [4] 第一招是你手机卡了也会用的：重启      ← 反差（观众的日常 x 这台机器）
    [5] 它回话了，网上都在说重启治百病        ← 让梗落地
    [6] 可要真以为按个键就好了，就错过了三件事 ← 才转折 + 路线图

判据（全部读 `script_data.STRUCTURE['dropoff']`，所以换个题材也能用）：

  [A] hooks 清单 ≥3 条，且至少各有一条 反差 / 冲突
      —— 钩子必须是**从原文里抄出来的**（`text` 写原文那句），不是自己编的比喻
  [B] 第 1 拍含 `dropoff.anchor`，且这个词在"观众已经认识"的词表里（check_flow.ANCHOR）
  [C] 先进词 `awe`（距离/年份/规模）全部出现在 `awe_by` 拍内——先亮"这东西有多牛"
  [D] 冲突词 `conflict` 出现在 `conflict_by` 拍内——观众要知道"出事了"
  [E] 反差对 `contrast`：`fancy` 必须在 `plain` 之前出现，且两者都在 `contrast_by` 拍内
      —— 顺序反了就是"先讲土办法、再补一句它很牛"，观众的判断已经定了
  [F] 承诺词 `promise` 出现在 `promise_by` 拍内
  [G] 梗不许被同拍否定：某一拍同时含 `plain` 和「不是 + plain」→ FAIL
      （v1 就是这一条：第 4 拍「可那帮人干的不是重启，是三件事」）

用法：
  python check_hooks.py                     # 读项目里的 script_data.py
  python check_hooks.py --script out/script_data_v1.py   # 旧版回归：必须 FAIL
  python check_hooks.py --relaxed           # 只报 WARN（老项目兼容）
退出码：PASS 0 / FAIL 1
"""
import argparse
import importlib.util
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))

try:
    import check_flow as _cf
    ANCHOR = list(_cf.ANCHOR)
    KNOWN = list(_cf.KNOWN)
except Exception:                      # check_flow 不在时退化成"不查词表"
    ANCHOR, KNOWN = [], []

MIN_HOOKS = 3


def load(path):
    spec = importlib.util.spec_from_file_location("_hooks_target", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def first_at(beats, words, limit=None):
    """这些词里第一个出现在第几拍（1 起）；返回 (拍号, 命中词)。"""
    for i, b in enumerate(beats[:limit] if limit else beats, 1):
        for w in words:
            if w and w in b["text"]:
                return i, w
    return None, None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--script", default=str(BASE / "script_data.py"))
    ap.add_argument("--relaxed", action="store_true", help="只报 WARN，不判 FAIL（老项目）")
    a = ap.parse_args()

    mod = load(a.script)
    beats = mod.flatten()
    struct = getattr(mod, "STRUCTURE", None) or {}
    hooks = struct.get("hooks") or []
    d = struct.get("dropoff") or {}

    print(f"{a.script}\n{len(beats)} 拍，开场 6 拍 = "
          f"{sum(len(b['text']) for b in beats[:6]) / 5.9:.0f}s\n")

    fails, warns = [], []

    def bad(msg):
        (warns if a.relaxed else fails).append(msg)

    # [A] 钩子清单
    kinds = [h.get("type") for h in hooks]
    print(f"[A] 钩子清单：{len(hooks)} 条（{('、'.join(kinds) or '无')}）")
    for h in hooks:
        print(f"      {h.get('type', '?'):<3s} {h.get('text', '')[:40]:<42s} → {h.get('at', '')}")
    if len(hooks) < MIN_HOOKS:
        bad(f"钩子清单只有 {len(hooks)} 条（门槛 ≥{MIN_HOOKS}）：开场没有素材可挑，"
            f"先回原文把 反差 / 数字炸点 / 冲突 / 观众的日常经验 各抄几条出来（阶段 0.8）")
    if "反差" not in kinds:
        bad("钩子清单里没有「反差」：这类片子最容易被划走的原因就是"
            "「这跟我有什么关系」——最先进的东西 x 最土的办法，是最好用的那一对")
    if "冲突" not in kinds:
        bad("钩子清单里没有「冲突」：没有「出事了」，观众就没有「往下看」的理由")

    # [B] 第 1 拍的锚词
    t1 = beats[0]["text"] if beats else ""
    anchor = d.get("anchor") or ""
    print(f"\n[B] 第 1 拍：「{t1}」")
    if not anchor:
        bad("dropoff.anchor 没写：第 1 拍必须落在观众已经认识的东西上（手机 / 电脑 / 电费…）")
    elif anchor not in t1:
        bad(f"dropoff.anchor「{anchor}」不在第 1 拍里：第一句要用观众认识的名词起手")
    elif ANCHOR and anchor not in ANCHOR and anchor not in KNOWN:
        bad(f"dropoff.anchor「{anchor}」不在「观众已经认识」的词表里"
            f"（见 check_flow.ANCHOR）：换一个日常名词，别用行业词")
    else:
        print(f"    锚词「{anchor}」兑现 ok")

    # [C] 先进 / 规模
    awe = d.get("awe") or []
    awe_by = int(d.get("awe_by") or 2)
    print(f"[C] 先进词 {awe}，必须在第 {awe_by} 拍内全出现")
    miss = [w for w in awe if not any(w in b["text"] for b in beats[:awe_by])]
    if miss:
        bad(f"先进词 {miss} 没在第 {awe_by} 拍内出现：观众第一眼不知道"
            f"「这东西到底有多牛」，就没有「它出事」的分量（先亮规模，再讲问题）")
    else:
        for w in awe:
            i, _ = first_at(beats, [w])
            print(f"    {w} → 第 {i} 拍")

    # [D] 冲突
    conf = d.get("conflict") or []
    cby = int(d.get("conflict_by") or 4)
    i, w = first_at(beats, conf, cby)
    print(f"[D] 冲突词 {conf}，必须在第 {cby} 拍内")
    if not w:
        bad(f"第 {cby} 拍内没有出现冲突（{'/'.join(conf) or '没写 conflict'}）："
            f"观众不知道「出事了」，就没有往下看的理由")
    else:
        print(f"    「{w}」→ 第 {i} 拍")

    # [E] 反差对
    pair = d.get("contrast") or {}
    fancy, plain = pair.get("fancy"), pair.get("plain")
    kby = int(d.get("contrast_by") or 5)
    print(f"[E] 反差对：{fancy} x {plain}，都要在第 {kby} 拍内，且牛的先说")
    if not (fancy and plain):
        bad("dropoff.contrast 没写全（fancy / plain）：开场必须有一对"
            "「最先进 x 最土的办法」，这是防划走最有效的一拍")
    else:
        fi, fw = first_at(beats, [fancy], kby)
        pi, pw = first_at(beats, [plain], kby)
        if not fw or not pw:
            bad(f"第 {kby} 拍内没有凑齐反差对（{fancy}={fi or '缺失'}，"
                f"{plain}={pi or '缺失'}）：牛的设备要先亮出来，土办法要砸得下来")
        elif fi > pi:
            bad(f"反差对顺序反了（{plain} 在第 {pi} 拍，{fancy} 在第 {fi} 拍）："
                f"先讲土办法、再补一句它很牛，观众的判断已经定了——先立起「多牛」，再让「多土」砸下来")
        else:
            print(f"    {fancy} 第 {fi} 拍 → {plain} 第 {pi} 拍 ok（相隔 {pi - fi} 拍）")

    # [F] 承诺
    pr = d.get("promise") or ""
    pby = int(d.get("promise_by") or 7)
    i, w = first_at(beats, [pr], pby)
    print(f"[F] 承诺「{pr}」，必须在第 {pby} 拍内")
    if not pr:
        bad("dropoff.promise 没写：口播报的条数要在开场说清")
    elif not w:
        bad(f"第 {pby} 拍内没有出现承诺「{pr}」：观众听到第 20 秒还不知道要讲几件事")
    else:
        print(f"    → 第 {i} 拍")

    # [G] 梗被同拍否定
    print("[G] 梗有没有被同拍否定（「不是 + 重启」这种）")
    hits = []
    if plain:
        for i, b in enumerate(beats[:8], 1):
            if plain in b["text"] and f"不是{plain}" in b["text"]:
                hits.append((i, b["id"], b["text"]))
    if hits:
        for i, bid, txt in hits:
            print(f"    {bid}（第 {i} 拍）「{txt}」")
        bad("原文的梗在同一拍里被否掉了：观众刚想笑就被纠正，读到的是一条信息转述。"
            "把梗放出去（让它响一拍），下一拍再用「可要真以为…」转折")
    else:
        print("    没有 ok")

    for w in warns:
        print(f"[warn] {w}")
    for f in fails:
        print(f"[FAIL] {f}")
    if fails:
        print(f"\nRESULT: FAIL（{len(fails)} 项）—— 先改开场，再配音（开场一改就要重配）")
        return 1
    print("\nRESULT: PASS —— 前 15 秒有分量、有冲突、有反差，梗没被当场否掉")
    return 0


if __name__ == "__main__":
    sys.exit(main())
