# -*- coding: utf-8 -*-
"""事实口径门禁：片子里说的每一件事，都要能在原文里指回一句。

为什么单做一个脚本（v68）：v68 认知肥胖片连续返了两轮工，两次都不是配音/画面/节奏的问题，
而是**口播里出现了原文没有的设定**：
  · 第一轮：宾大 PNAS 实验被口播成"一半能用AI"——把"两组 AI 用法"说漏了；
  · 第二轮：改稿时又把对照组写成"一组只翻课本笔记"——原文只写"对照组/从没用过AI的"，
    从没说过对照组在什么场景、干什么。"对照组"三个字一具象，就成了自造设定。
两次都要重录 chunk + 重对齐 + 重渲，各烧 40 分钟，而 6 项 pre 门禁从头到尾全是 PASS——
**没有任何一道门禁在管"这句话原文有没有"**。

判据（都能机器核对，读项目根目录的 `facts.json`）：
  1. 每条 claim 的 `source` 引文必须能在原文里找到（去空白/标点后子串匹配）
     → 找不到就是"口播里的这条事实没有出处"，FAIL；
  2. 每条 claim 的 `forbidden` 词不得出现在口播 / 字幕 / 大字 / 面板文字 / 发布文案里
     → 命中就是"原文没有的设定混进了成片"，FAIL 并给出出现位置；
  3. 每条 claim 的 `must`（正则，任一命中即可）必须至少命中一次
     → 该说的口径被改丢了，FAIL；
  4. 自动数字核对：口播里的百分比、万/亿级数字，原文必须出现同值写法
     （中文数字与阿拉伯数字互认）→ 原文没有的数字，FAIL。

facts.json 长这样（项目根目录，和 script_data.py 同级）：
  {
    "claims": [
      {"id": "宾大实验两组", "source": ["允许一部分学生使用类似ChatGPT的工具", "直接抄答案组", "只给提示组"],
       "forbidden": ["课本笔记", "翻课本", "三组"], "must": ["直接抄答案", "只给提示"]},
      {"id": "48%", "source": ["比对照组高48%"], "must": ["百分之四十八|48%"]}
    ]
  }
原文没写、但经公开报道核实的关键事实（如用户要求呈现的根本性修复方案）不许塞进 source 假装原文有，
改用 {"id": "...", "source_type": "supplement", "citation": "<出处标识>", "must": [...]}，
并在 README.md 口径边界逐字登记该 citation；脚本只校验登记，不替你核实报道真伪（规则 169）。
没有 facts.json 时 PASS 但大声提醒（老项目不拦；新项目开工就写一份，见 workflow.md）。

用法：
  python check_facts.py                       # 读 ./facts.json + out/article_digest.md 里的原文路径
  python check_facts.py --article "E:/x/文章.md"
  python check_facts.py --facts facts.json --verbose
退出码：PASS 0 / FAIL 1
"""
import argparse
import json
import re
import sys
from pathlib import Path

from skill_common import load_script

BASE = Path(__file__).resolve().parent

# 中文数字（0–9999）→ int
_CN_DIGIT = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
             "六": 6, "七": 7, "八": 8, "九": 9}
_CN_UNIT = {"十": 10, "百": 100, "千": 1000, "万": 10000}


def cn2int(s):
    """「四十八」→ 48，「一百零七」→ 107，「两万」→ 20000；认不出就返回 None。"""
    s = s.strip()
    if not s:
        return None
    total, num = 0, 0
    for ch in s:
        if ch in _CN_DIGIT:
            num = _CN_DIGIT[ch]
        elif ch in _CN_UNIT:
            u = _CN_UNIT[ch]
            if u == 10000:
                total = (total + num) * u if (total or num) else u
                num = 0
            else:
                total += (num or 1) * u
                num = 0
        else:
            return None
    return total + num


def norm(t):
    """去空白与标点，保留中文/字母/数字/%，用于"这句话原文有没有"的子串匹配。"""
    t = re.sub(r"[\s\u3000]+", "", t or "")
    return re.sub(r"[^\w\u4e00-\u9fff%]+", "", t).lower()


def collect_text(sc):
    """口播 + 字幕 + 大字 + 面板文字（extras 里的 note/text/steps），返回 [(位置, 文本)]。"""
    out = []
    for si, s in enumerate(getattr(sc, "SCENES", [])):
        lab = s.get("label", f"scene{si}")
        for bi, b in enumerate(s.get("beats", [])):
            tag = f"{lab}#{bi + 1:02d}"
            for idx, name in ((0, "口播"), (1, "字幕"), (2, "大字")):
                if len(b) > idx and isinstance(b[idx], str) and b[idx].strip():
                    out.append((f"{tag} {name}", b[idx]))
            if len(b) > 9 and isinstance(b[9], dict):
                ex = b[9]
                for k, v in ex.items():
                    if isinstance(v, str):
                        out.append((f"{tag} extras.{k}", v))
                    elif isinstance(v, list):
                        for it in v:
                            if isinstance(it, dict):
                                out.append((f"{tag} extras.{k}", json.dumps(it, ensure_ascii=False)))
    return out


def ngrams(txt, n=6):
    c = norm(txt)
    return {c[i:i + n] for i in range(0, max(0, len(c) - n + 1))}


def article_path(project):
    """原文路径优先级：--article > out/article_digest.md 的「文章：」行。"""
    dg = project / "out" / "article_digest.md"
    if dg.exists():
        for line in dg.read_text(encoding="utf-8", errors="ignore").splitlines()[:10]:
            m = re.search(r"文章[：:]\s*`?([^`]+?)`?\s*$", line.strip())
            if m:
                p = Path(m.group(1).strip())
                if p.exists():
                    return p
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", default=".")
    ap.add_argument("--facts", default=None, help="默认 <project>/facts.json")
    ap.add_argument("--article", default=None, help="原文 md；默认读 out/article_digest.md 里的路径")
    ap.add_argument("--verbose", action="store_true")
    a = ap.parse_args()

    proj = Path(a.project).resolve()
    fails, warns = [], []

    facts_p = Path(a.facts) if a.facts else proj / "facts.json"
    if not facts_p.exists():
        print("未配置 facts.json：跳过事实口径核对（建议按脚本头部注释写一份，3–6 条 claim 即可）")
        print("RESULT: PASS（0 条提醒）")
        return 0
    facts = json.loads(facts_p.read_text(encoding="utf-8"))
    claims = facts.get("claims", []) if isinstance(facts, dict) else []

    art_p = Path(a.article) if a.article else article_path(proj)
    if not art_p or not art_p.exists():
        print(f"[FAIL] 找不到原文（--article 未给、out/article_digest.md 里也没有可用路径）")
        print("RESULT: FAIL（1 项）")
        return 1
    art = norm(art_p.read_text(encoding="utf-8", errors="ignore"))

    sc = load_script(str(proj))
    spoken = collect_text(sc)
    pub = proj / "out" / "发布文案.md"
    if pub.exists():
        spoken.append(("发布文案.md", pub.read_text(encoding="utf-8", errors="ignore")))
    blob = "\n".join(t for _, t in spoken)

    print(f"原文：{art_p.name}（归一化后 {len(art)} 字）  口播/画面文本：{len(spoken)} 处  claim：{len(claims)} 条")

    # 1) 出处引文必须在原文里；外部补充事实必须显式登记出处（规则 169）
    readme = (proj / "README.md").read_text(encoding="utf-8", errors="ignore") \
        if (proj / "README.md").exists() else ""
    for c in claims:
        cid = c.get("id", "?")
        if c.get("source_type") == "supplement":
            cite = (c.get("citation") or "").strip()
            if not cite or cite not in readme:
                fails.append(
                    f"[{cid}] 外部补充事实未在 README.md 登记出处（citation={cite!r}）："
                    "原文没写的事实不能混进 source 假装原文有，必须在 README 写明来源与口径边界"
                )
            else:
                print(f"  [supplement] {cid}：原文未写，已登记外部出处 → {cite}")
        else:
            for q in c.get("source", []):
                if norm(q) not in art:
                    fails.append(f"[{cid}] 出处引文在原文找不到：{q!r}（口播里的事实必须有原文句子兜底）")
        for pat in c.get("must", []):
            if not re.search(pat, blob):
                fails.append(f"[{cid}] 该说的口径没出现：/{pat}/（片子和发布文案里都没有）")

    # 2) 原文没有的设定，任何位置出现都算
    for c in claims:
        cid = c.get("id", "?")
        for term in c.get("forbidden", []):
            for loc, t in spoken:
                if term in t:
                    snippet = t.replace("\n", " ")[:34]
                    fails.append(f"[{cid}] 出现禁用表述「{term}」于 {loc}：{snippet}…")

    # 3) 自动数字核对：百分比 / 万·亿级数字
    for loc, t in spoken:
        for m in re.finditer(r"百分之([零〇一二两三四五六七八九十百千万]+)", t):
            v = cn2int(m.group(1))
            if v is None:
                continue
            if not _num_in_article(v, "%", art, lenient=False):
                fails.append(f"{loc}：「百分之{m.group(1)}」= {v}，原文没有这个数字")
        for m in re.finditer(r"(\d+(?:\.\d+)?)\s*%", t):
            v = float(m.group(1))
            if not _num_in_article(v, "%", art, lenient=True):
                fails.append(f"{loc}：「{m.group(1)}%」= {v}，原文没有这个数字")
        for m in re.finditer(r"([零〇一二两三四五六七八九十百千]+)万", t):
            v = cn2int(m.group(1))
            if v and v >= 2 and not _num_in_article(v, "万", art, lenient=False):
                fails.append(f"{loc}：「{m.group(1)}万」原文没有这个量级")

    if a.verbose:
        for c in claims:
            print(f"  claim {c.get('id','?')}: source={c.get('source')} forbidden={c.get('forbidden')} must={c.get('must')}")
        for loc, t in spoken[:8]:
            print(f"  [{loc}] {t[:40]!r}")

    for w in warns:
        print("[warn] " + w)
    for f in fails:
        print("[FAIL] " + f)
    if fails:
        print(f"RESULT: FAIL（{len(fails)} 项）")
        return 1
    print(f"RESULT: PASS（{len(warns)} 条提醒）")
    return 0


def _num_in_article(v, unit, art, lenient):
    """v（数值）在原文里能不能找到：阿拉伯写法、或中文数字写法都认。"""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    arab = (str(int(v)) if float(v).is_integer() else str(v))
    if re.search(rf"(?<!\d){re.escape(arab)}\s*{re.escape(unit)}", art):
        return True
    if re.search(rf"(?<!\d){re.escape(arab)}(?!\d)", art) and unit in ("%",):
        # 「48」在文中出现（如“48%”被归一化成 48%），unit=% 时合并判断上面已做，这里兜底“涨了48个百分点”
        if re.search(rf"(?<!\d){re.escape(arab)}", art) and re.search(rf"{re.escape(arab)}[^\d]{{0,3}}[%％]", art):
            return True
    if unit == "%":
        pat = re.compile(r"百分之([零〇一二两三四五六七八九十百千]+)")
        for m in pat.finditer(art):
            if cn2int(m.group(1)) == int(v):
                return True
    return False


if __name__ == "__main__":
    sys.exit(main())
