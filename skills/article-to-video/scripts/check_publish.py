# -*- coding: utf-8 -*-
"""五平台发布文案门禁：X 中文圈、订阅号、视频号、微博、抖音（第六节至第十节）。

为什么单做这个脚本：以前 `out/发布文案.md` 只有视频号/抖音一套（短标题 + 描述 + 话题 + 置顶评论），
发布的人常常把同一串 `#话题1 #话题2 ...` 原样搬到 X，或者把带 16 字白名单限制的短标题直接当公众号标题。
v64 起 `publish_copy_template.md` 在保留原五项的基础上，分别给出各平台可直接用的文案；
v65 新增第九节微博（140 字折叠前见钩子、正文 ≤400 字、2–4 个 `#话题#`、主贴不带外链）；
v66 起微博节另需「微博标题」表（1 主推，可带备选），微博视频/图文标题栏上限 30 字（含标点空格逐字计）；
v69 新增第十节抖音（描述首行标题 ≤30 字、作品描述 ≤1000 硬上限/实用 ≤200、前 60 字见反差、
`#话题` 3–5 个、置顶评论 + 自评 2 条、不带外链与导流词）。
本脚本只查各平台硬约束（X 加权字符 280、标签 ≤2、摘要 ≤54 字、标题上限 64 等），不替人判断文采。

兼容性：
- 老项目没有这个脚本 → `check_all.py` 自动 SKIP（不会 FAIL）。
- 老项目拷了新脚本，但 `out/发布文案.md` 仍是旧格式（没有第六节 X 中文圈）→ 默认打印 SKIP 并退出 0；
  传 `--strict` 可要求必须填齐五节（适合新项目交付自查）。
- v64 的三平台文案没有第九节微博 → 默认打印 SKIP 并退出 0，`--strict` 要求补上微博节；
  v68 的四平台文案没有第十节抖音 → 默认打印 SKIP 并退出 0，`--strict` 要求补上抖音节。

用法：
  python check_publish.py --file out/发布文案.md
  python check_publish.py --file out/发布文案.md --strict
"""
import argparse
import re
import sys
from pathlib import Path

from skill_common import exit_code

URL_RE = re.compile(r"https?://\S+|www\.\S+")
TAG_RE = re.compile(r"#([^\s#，。、？！：；\"'“”‘’（）()]+)")
WEIBO_TOPIC_RE = re.compile(r"#([^#\n]{1,30})#")
DY_DRAIN_RE = re.compile(r"微信|加V|加v|私信|主页链接|扫码|联系方式|领取")
CODE_RE = re.compile(r"```[^\n`]*\n(.*?)```", re.S)
SEP_RE = re.compile(r"^\s*-{3,}\s*$", re.M)


def compact(s):
    return re.sub(r"\s+", "", s or "")


def x_weight(text):
    """X 的字符权重：汉字/全角标点算 2，半角字母数字空格算 1；URL 按 t.co 固定 23 计。"""
    s = text or ""
    n_urls = len(URL_RE.findall(s))
    s_wo = URL_RE.sub("", s)
    w = sum(1 if ord(ch) < 128 else 2 for ch in s_wo)
    return w + 23 * n_urls


def hashtags(text):
    return [m.group(1) for m in TAG_RE.finditer(text or "")
            if not m.group(1).isdigit()]


def section(text, num_cn, keyword=None):
    """按二级标题的中文序号（如 '六'）与可选关键词取整节正文（不含标题行）。"""
    pat = re.compile(rf"^##\s+{num_cn}、([^\n]*)$", re.M)
    for m in pat.finditer(text):
        if keyword is None or keyword.lower() in m.group(1).lower():
            rest = text[m.end():]
            nxt = re.search(r"\n##\s+", rest)
            return rest[:nxt.start()] if nxt else rest
    return None


def subsection(body, prefix):
    if body is None:
        return None
    m = re.search(rf"^###\s+{re.escape(prefix)}[^\n]*$", body, re.M)
    if not m:
        return None
    rest = body[m.end():]
    nxt = re.search(r"\n###\s+|\n##\s+", rest)
    return rest[:nxt.start()] if nxt else rest


def blocks(sub):
    return [b.strip() for b in CODE_RE.findall(sub or "") if b.strip()]


def sep_parts(sub):
    """取该小节所有代码块拼起来后按 `---` 分隔的多段文本。"""
    joined = "\n---\n".join(blocks(sub))
    return [p.strip() for p in SEP_RE.split(joined) if p.strip()]


def table_titles(sub):
    out = []
    for line in (sub or "").splitlines():
        if not line.strip().startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if cells and all(re.fullmatch(r":?-+:?", c or "-") for c in cells):
            continue
        for c in cells:
            mm = re.search(r"`([^`]+)`", c)
            if mm:
                out.append(mm.group(1).strip())
                break
    return out


def check_file(path, strict=False):
    p = Path(path)
    if not p.exists():
        print(f"[FAIL] 找不到发布文案文件：{path}")
        print("RESULT: FAIL")
        return False
    text = p.read_text(encoding="utf-8")

    sec_x = section(text, "六", "X")
    if sec_x is None:
        if strict:
            print("[FAIL] 缺少 `## 六、X 中文圈传播文案`（--strict 模式要求五平台齐全）")
            print("RESULT: FAIL")
            return False
        print("[SKIP] 未找到第六节 X 中文圈传播文案（旧版发布文案格式，不强制五平台小节）")
        print("RESULT: PASS")
        return True

    sec_sub = section(text, "七", "订阅号")
    sec_sph = section(text, "八", "视频号")
    n_fail, n_warn = 0, 0

    def ok(msg):
        print(f"[PASS] {msg}")

    def warn(msg):
        nonlocal n_warn
        n_warn += 1
        print(f"[WARN] {msg}")

    def fail(msg):
        nonlocal n_fail
        n_fail += 1
        print(f"[FAIL] {msg}")

    # ---- 六、X 中文圈 ----
    for label, sub_name in [("X 主推推文", "主推推文"), ("X 备选推文", "备选推文")]:
        bs = blocks(subsection(sec_x, sub_name))
        if len(bs) != 1:
            fail(f"{label}：应有 1 个代码块，实际 {len(bs)} 个")
            continue
        t = bs[0]
        w = x_weight(t)
        if w > 280:
            fail(f"{label}：X 加权字符 {w} > 280（超出发不出去）：{compact(t)[:24]}…")
        elif w > 260:
            warn(f"{label}：X 加权字符 {w}，接近 280 上限（建议 ≤260 留余量）")
        else:
            ok(f"{label}：加权字符 {w} ≤ 280")
        tags = hashtags(t)
        if len(tags) > 2:
            fail(f"{label}：# 标签 {len(tags)} 个（{tags}）> 2 个，像营销号；删掉多余标签")
        if URL_RE.search(t):
            warn(f"{label}：主贴里带了站外链接（可能被降流），建议挪到跟帖最后一条或自评")
        if not t.strip():
            fail(f"{label}：内容为空")

    thread = sep_parts(subsection(sec_x, "跟帖串"))
    if len(thread) < 2:
        fail(f"X 跟帖串：至少需要 2 条（当前 {len(thread)} 条，或忘了用单独一行 --- 分隔）")
    else:
        ok(f"X 跟帖串：共 {len(thread)} 条")
        if len(thread) > 4:
            warn(f"X 跟帖串：{len(thread)} 条偏长，建议控制在 2–4 条")
    for i, t in enumerate(thread, 1):
        w = x_weight(t)
        if w > 280:
            fail(f"X 跟帖第 {i} 条：加权字符 {w} > 280")
        elif w > 260:
            warn(f"X 跟帖第 {i} 条：加权字符 {w}，建议 ≤260")
        tags = hashtags(t)
        if len(tags) > 2:
            fail(f"X 跟帖第 {i} 条：# 标签 {len(tags)} 个 > 2 个")

    # ---- 七、订阅号 ----
    if sec_sub is None:
        fail("缺少 `## 七、订阅号传播文案`")
    else:
        titles = table_titles(subsection(sec_sub, "公众号标题"))
        if len(titles) < 3:
            fail(f"订阅号公众号标题：表格里只找到 {len(titles)} 个（需 3 个，用反引号包住标题）")
        if len(set(titles)) != len(titles):
            fail("订阅号公众号标题：有重复标题")
        for i, t in enumerate(titles):
            tag = "主推" if i == 0 else f"备选 {i}"
            n = len(t)
            if n > 64:
                fail(f"订阅号标题[{tag}]：{n} 字 > 微信硬上限 64 字")
            elif i == 0 and n > 26:
                warn(f"订阅号标题[主推]：{n} 字，订阅号列表/会话易截断（建议 ≤26 字）")
            elif i > 0 and n > 32:
                warn(f"订阅号标题[{tag}]：{n} 字（建议 ≤32 字）")
            else:
                ok(f"订阅号标题[{tag}]：{n} 字（{t}）")

        bs = blocks(subsection(sec_sub, "分享摘要"))
        if len(bs) != 1:
            fail(f"订阅号分享摘要：应有 1 个代码块，实际 {len(bs)} 个")
        else:
            n = len(compact(bs[0]))
            if n > 54:
                fail(f"订阅号分享摘要：{n} 字 > 54 字（卡片灰字会被截断）")
            elif n < 15:
                warn(f"订阅号分享摘要：只有 {n} 字，偏短")
            else:
                ok(f"订阅号分享摘要：{n} 字 ≤ 54 字")

        bs = blocks(subsection(sec_sub, "正文导语"))
        if not bs:
            fail("订阅号正文导语（视频上方）：缺代码块")
        else:
            n = len(compact(bs[0]))
            if n < 50 or n > 260:
                warn(f"订阅号正文导语：{n} 字（建议 80–200 字）")
            else:
                ok(f"订阅号正文导语：{n} 字")

        bs = blocks(subsection(sec_sub, "视频下方补充与出处"))
        if not bs:
            fail("订阅号视频下方补充与出处：缺代码块")
        else:
            ok("订阅号视频下方补充与出处：已填写")

        items = sep_parts(subsection(sec_sub, "群转发与朋友圈推荐语"))
        if len(items) < 2:
            fail(f"订阅号群转发与朋友圈推荐语：需要 2 版并用 `---` 分隔（当前 {len(items)} 版）")
        for i, t in enumerate(items, 1):
            n = len(compact(t))
            if n > 150:
                fail(f"订阅号转发推荐语第 {i} 版：{n} 字过长（>150，建议 ≤120）")
            elif n > 120:
                warn(f"订阅号转发推荐语第 {i} 版：{n} 字（建议 ≤120）")
            else:
                ok(f"订阅号转发推荐语第 {i} 版：{n} 字")
            if hashtags(t):
                warn(f"订阅号转发推荐语第 {i} 版：含 #话题（微信群/朋友圈手打推荐语不需要话题标签）")
            if titles and titles[0] in t:
                warn(f"订阅号转发推荐语第 {i} 版：整句照抄了公众号主推标题（卡片里已有标题，换个由头）")

    # ---- 八、视频号 ----
    if sec_sph is None:
        fail("缺少 `## 八、视频号传播文案`")
    else:
        bs = blocks(subsection(sec_sph, "发布时照抄"))
        if not bs:
            fail("视频号「发布时照抄」：缺描述框代码块")
        else:
            tags = hashtags(bs[0])
            if 4 <= len(tags) <= 6:
                ok(f"视频号描述框：话题 {len(tags)} 个（4–6 区间）")
            else:
                warn(f"视频号描述框：话题 {len(tags)} 个（建议 4–6 个）")

        items = sep_parts(subsection(sec_sph, "朋友圈与微信群转发配文"))
        if len(items) < 2:
            fail(f"视频号朋友圈与微信群转发配文：需要 2 版并用 `---` 分隔（当前 {len(items)} 版）")
        for i, t in enumerate(items, 1):
            n = len(compact(t))
            if n > 120:
                fail(f"视频号私域配文第 {i} 版：{n} 字过长（>120，易折叠，建议 ≤90）")
            elif n > 90:
                warn(f"视频号私域配文第 {i} 版：{n} 字（建议 ≤90 字、4 行内）")
            else:
                ok(f"视频号私域配文第 {i} 版：{n} 字")
            if hashtags(t):
                warn(f"视频号私域配文第 {i} 版：含 #话题（朋友圈/微信群配文不用话题标签）")

        bs = blocks(subsection(sec_sph, "置顶评论与订阅号联动"))
        if not bs:
            fail("视频号「置顶评论与订阅号联动」：缺代码块")
        else:
            ok("视频号置顶评论终稿：已填写")

    # ---- 九、微博（v65）----
    sec_wb = section(text, "九", "微博")
    if sec_wb is None:
        if strict:
            fail("缺少 `## 九、微博传播文案`（--strict 模式要求五平台齐全）")
        else:
            print("[SKIP] 未找到第九节 微博传播文案（v64 及以前的三平台格式，不强制）")
    else:
        # 微博视频/图文发布页的标题栏硬上限 30 字（v66，规则 159）
        wb_titles = table_titles(subsection(sec_wb, "微博标题"))
        if not wb_titles:
            msg = "缺少 `### 微博标题（≤30 字…）` 小节或表格内反引号标题（微博标题栏需 ≤30 字）"
            if strict:
                fail("微博标题：" + msg)
            else:
                warn("微博标题：" + msg + "（v65 旧格式兼容，非 --strict 只提醒）")
        else:
            if len(set(wb_titles)) != len(wb_titles):
                fail("微博标题：表格里有重复标题")
            for i, t in enumerate(wb_titles):
                tag = "主推" if i == 0 else f"备选 {i}"
                n = len(t)
                if n > 30:
                    fail(f"微博标题[{tag}]：{n} 字 > 30 字上限（含标点空格逐字计）：{t}")
                elif URL_RE.search(t) or "#" in t:
                    fail(f"微博标题[{tag}]：标题栏不要放 URL 或 #话题#（{t}）")
                elif n < 8:
                    warn(f"微博标题[{tag}]：只有 {n} 字，信息量偏少（建议 12–26 字，上限 30）：{t}")
                else:
                    ok(f"微博标题[{tag}]：{n} 字 ≤ 30（{t}）")

        for label, sub_name in [("微博主推", "主推微博"), ("微博备选", "备选微博")]:
            bs = blocks(subsection(sec_wb, sub_name))
            if len(bs) != 1:
                fail(f"{label}：应有 1 个代码块，实际 {len(bs)} 个")
                continue
            t = bs[0]
            n = len(compact(t))
            if n > 2000:
                fail(f"{label}：{n} 字 > 微博硬上限 2000")
            elif n > 400:
                warn(f"{label}：{n} 字 > 400，信息流会折叠成「全文」（建议 ≤400）")
            else:
                ok(f"{label}：{n} 字 ≤ 400")

            # 首屏 140 字内必须给出实质钩子，不能全是标签或铺垫
            lead = compact(t)[:140]
            lead_wo_tags = WEIBO_TOPIC_RE.sub("", lead)
            if len(lead_wo_tags) < 60:
                fail(f"{label}：前 140 字内实质内容只有 {len(lead_wo_tags)} 字（<60），折叠前立不住钩子")
            else:
                ok(f"{label}：前 140 字内实质内容 {len(lead_wo_tags)} 字")

            topics = WEIBO_TOPIC_RE.findall(t)
            if len(topics) > 6:
                fail(f"{label}：#话题# {len(topics)} 个 > 6，像营销号")
            elif len(topics) < 2 or len(topics) > 4:
                warn(f"{label}：#话题# {len(topics)} 个（建议 2–4 个）")
            else:
                ok(f"{label}：#话题# {len(topics)} 个（2–4 区间）")
            if URL_RE.search(t):
                warn(f"{label}：主贴带了站外链接（微博主贴易限流），建议放到评论区自评")

        items = sep_parts(subsection(sec_wb, "评论区自评"))
        if len(items) < 2:
            fail(f"微博评论区自评：需要 2 条并用 `---` 分隔（当前 {len(items)} 条）")
        else:
            ok(f"微博评论区自评：共 {len(items)} 条")
        for i, t in enumerate(items, 1):
            n = len(compact(t))
            if n > 1000:
                fail(f"微博评论区自评第 {i} 条：{n} 字 > 微博单条评论上限 1000")
            elif n > 600:
                warn(f"微博评论区自评第 {i} 条：{n} 字偏长（建议 ≤600）")

    # ---- 十、抖音（v69）----
    sec_dy = section(text, "十", "抖音")
    if sec_dy is None:
        if strict:
            fail("缺少 `## 十、抖音传播文案`（--strict 模式要求五平台齐全）")
        else:
            print("[SKIP] 未找到第十节 抖音传播文案（v68 及以前的四平台格式，不强制）")
    else:
        dy_titles = table_titles(subsection(sec_dy, "抖音标题"))
        if len(dy_titles) < 3:
            fail(f"抖音标题：需 1 主推 + 2 备选共 3 条（表格反引号包住，当前 {len(dy_titles)} 条）")
        if len(set(dy_titles)) != len(dy_titles):
            fail("抖音标题：表格里有重复标题")
        for i, t in enumerate(dy_titles):
            tag = "主推" if i == 0 else f"备选 {i}"
            n = len(t)
            if n > 30:
                fail(f"抖音标题[{tag}]：{n} 字 > 30 字（手机信息流两行内易折行折叠）：{t}")
            elif URL_RE.search(t) or "#" in t:
                fail(f"抖音标题[{tag}]：标题里不要放 URL 或 #话题#（{t}）")
            elif n < 8:
                warn(f"抖音标题[{tag}]：只有 {n} 字，信息量偏少（建议 12–30 字）：{t}")
            else:
                ok(f"抖音标题[{tag}]：{n} 字 ≤ 30（{t}）")

        for label, sub_name in [("抖音作品描述主推", "作品描述（主推"), ("抖音作品描述备选", "作品描述（备选")]:
            bs = blocks(subsection(sec_dy, sub_name))
            if len(bs) != 1:
                fail(f"{label}：应有 1 个代码块，实际 {len(bs)} 个")
                continue
            t = bs[0]
            n = len(compact(t))
            if n > 1000:
                fail(f"{label}：{n} 字 > 抖音作品文字硬上限 1000（含话题与 @）")
            elif n > 200:
                warn(f"{label}：{n} 字 > 200，信息流会折叠（建议 ≤200 字，硬上限 1000）")
            else:
                ok(f"{label}：{n} 字 ≤ 200")

            # 前 60 字去掉 #话题 后必须立住反差（信息流前两行约 38 字）
            lead = compact(t)[:60]
            lead_wo_tags = re.sub(r"#[^\s#]+", "", lead)
            if len(lead_wo_tags) < 40:
                fail(f"{label}：前 60 字内实质内容只有 {len(lead_wo_tags)} 字（<40），折叠前立不住钩子")
            else:
                ok(f"{label}：前 60 字内实质内容 {len(lead_wo_tags)} 字")

            tags = hashtags(t)
            if len(tags) > 5:
                fail(f"{label}：#话题 {len(tags)} 个 > 5（抖音联想气泡观察到的上限）")
            elif len(tags) < 3:
                warn(f"{label}：#话题 {len(tags)} 个（建议 3–5 个，1 大词 + 2–3 垂类 + 1 人群）")
            else:
                ok(f"{label}：#话题 {len(tags)} 个（3–5 区间）")
            if URL_RE.search(t):
                warn(f"{label}：描述里带了站外链接（易限流），口径与出处放评论区自评")
            drain = DY_DRAIN_RE.findall(t)
            if drain:
                warn(f"{label}：含导流词 {sorted(set(drain))}（抖音标题/描述/话题不建议放联系方式或站外引导）")

        bs = blocks(subsection(sec_dy, "置顶评论"))
        if len(bs) != 1:
            fail(f"抖音置顶评论：应有 1 个代码块，实际 {len(bs)} 个")
        else:
            n = len(compact(bs[0]))
            if n > 1000:
                fail(f"抖音置顶评论：{n} 字 > 1000")
            elif n > 200:
                warn(f"抖音置顶评论：{n} 字偏长（建议 ≤200，抛一个具体可答的问题）")
            else:
                ok(f"抖音置顶评论：{n} 字")

        items = sep_parts(subsection(sec_dy, "评论区自评"))
        if len(items) < 2:
            fail(f"抖音评论区自评：需要 2 条并用 `---` 分隔（当前 {len(items)} 条）")
        else:
            ok(f"抖音评论区自评：共 {len(items)} 条")
        for i, t in enumerate(items, 1):
            n = len(compact(t))
            if n > 1000:
                fail(f"抖音评论区自评第 {i} 条：{n} 字 > 1000")
            elif n > 400:
                warn(f"抖音评论区自评第 {i} 条：{n} 字偏长（建议 ≤400）")

    print(f"\n汇总：FAIL {n_fail} · WARN {n_warn}")
    print("RESULT: FAIL" if n_fail else "RESULT: PASS")
    return n_fail == 0


def main():
    ap = argparse.ArgumentParser(description="检查发布文案里 X 中文圈 / 订阅号 / 视频号 / 微博 / 抖音五节的平台硬约束")
    ap.add_argument("--file", default="out/发布文案.md", help="默认 out/发布文案.md")
    ap.add_argument("--strict", action="store_true", help="缺第六节 / 第九节 / 第十节也不放过（旧格式默认 SKIP）")
    a = ap.parse_args()
    ok = check_file(a.file, strict=a.strict)
    return exit_code(ok)


if __name__ == "__main__":
    sys.exit(main())
