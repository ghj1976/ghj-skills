#!/usr/bin/env python3
r"""工作区整理（article-to-video v17，规则 66）：默认只打印计划，加 --apply 才移动。

目标布局（一个项目一个目录；项目内部仍是 README + script_data.py + audio/ + assets/ + out/）：

    <工作区>/
    ├── work/<YYYY-MM-DD>_<slug>/              活跃项目：最近 24h 内有改动
    ├── archive/<YYYY-MM>/<YYYY-MM-DD>_<slug>/ 超过 24h 的项目，按创建月份分桶
    ├── sources/<YYYY-MM>/<NN>_<短标题>/        文章正文+配图、纯素材片这类“原始输入”
    ├── library/                               文案、参考资料等零散文档
    ├── archive/<YYYY-MM>/_loose/              根目录散落的临时脚本
    ├── tools/organize.py INDEX.md README.md   整理脚本 / 全量索引 / 规范说明
    └── .venv* wheels/ .agents/                运行环境与 skill，永远不动

兼容两种历史位置：项目无论在根目录（video_*/work_*/纯编号）还是在 work/ 下，都按同一规则归位。
移动后会把项目里写死的绝对路径（/mnt/x/...、X:\...、X:/...、JSON 的 X:\\...）同步到新位置。

用法（在工作区根目录执行）：
    python organize_workspace.py                        # 只打印计划（dry-run）
    python organize_workspace.py --apply                # 真正移动，并生成 INDEX.md + manifest
    python organize_workspace.py --apply --max-age-hours 48
    python organize_workspace.py --root /path/to/ws     # 不在根目录执行时
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

MEDIA_EXT = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".mp3", ".wav", ".m4a", ".flac",
             ".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}
TEXT_EXT = {".md", ".py", ".sh", ".json", ".txt", ".bat", ".ps1", ".yaml", ".yml", ".toml", ".srt"}
PROJECT_MARKERS = ("script_data.py", "render.py", "tts_chunks.py", "build_audio_cont.py")
INFRA = {".agents", ".venv-tts", "wheels", "tools", "archive", "work", "sources", "library"}

MANIFEST_NAME = "_manifest.json"


@dataclass
class Item:
    path: Path
    kind: str                 # project | article | clips | doc | loose
    files: int = 0
    size: int = 0
    oldest: float = 0.0
    newest: float = 0.0
    title: str = ""
    slug: str = ""
    date: str = "0000-00-00"
    age_hours: float = 0.0
    dest: Path | None = None
    reason: str = ""


def is_infra(name: str) -> bool:
    return name.startswith(".") or name in INFRA or name.startswith("~$")


def walk_stats(path: Path) -> tuple[int, int, float, float]:
    """返回 (文件数, 字节数, 最早 mtime, 最新 mtime)。"""
    try:
        res = subprocess.run(
            ["find", str(path), "-type", "f", "-printf", "%T@ %s\n"],
            capture_output=True, text=True, check=True, timeout=900,
        )
        files = size = 0
        oldest = float("inf")
        newest = 0.0
        for line in res.stdout.splitlines():
            head, _, tail = line.partition(" ")
            if not tail:
                continue
            try:
                t, s = float(head), int(tail)
            except ValueError:
                continue
            files += 1
            size += s
            oldest = min(oldest, t)
            newest = max(newest, t)
        if files:
            return files, size, oldest, newest
    except (OSError, subprocess.SubprocessError):
        pass

    # 回退：纯 Python 遍历
    files = size = 0
    oldest = float("inf")
    newest = 0.0
    for root, dirs, names in os.walk(path, followlinks=False):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for n in names:
            p = os.path.join(root, n)
            try:
                st = os.lstat(p)
            except OSError:
                continue
            if not os.path.isfile(p):
                continue
            files += 1
            size += st.st_size
            oldest = min(oldest, st.st_mtime)
            newest = max(newest, st.st_mtime)
    if files == 0:
        st = path.stat()
        oldest = newest = st.st_mtime
    return files, size, oldest, newest


def first_heading(md: Path) -> str:
    try:
        for line in md.read_text(encoding="utf-8", errors="ignore").splitlines():
            s = line.strip()
            if s.startswith("# "):
                return s[2:].strip()
            if s and not s.startswith(("#", ">", "!", "|", "-", "*")):
                return s.strip()
    except OSError:
        pass
    return ""


def find_title(path: Path) -> str:
    readme = path / "README.md"
    if readme.is_file():
        t = first_heading(readme)
        if t:
            return t
    docs = [p for p in path.glob("*.md") if p.name.lower() != "readme.md"]
    if len(docs) == 1:
        return docs[0].stem
    if docs:
        docs.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        return docs[0].stem
    return ""


def classify(path: Path) -> str:
    names = {p.name for p in path.iterdir()}
    if any(m in names for m in PROJECT_MARKERS):
        return "project"
    has_readme = "README.md" in names
    mds = [n for n in names if n.lower().endswith(".md") and n.lower() != "readme.md"]
    media = [n for n in names if Path(n).suffix.lower() in MEDIA_EXT]
    if has_readme and (path / "out").is_dir():
        return "project"
    if path.name.isdigit():
        return "source"           # 01..35：编号的原始素材包（文章正文+配图 / 纯素材片）
    if mds and not media:
        return "doc"
    return "misc"                 # 其它历史遗留目录（审片帧、探针输出等）


def sanitize(s: str, limit: int = 40) -> str:
    s = re.sub(r'[\\/:*?"<>|\r\n\t]+', " ", s)
    s = re.sub(r"\s+", " ", s).strip(" .")
    return s[:limit].strip(" .") or "untitled"


def short_title(title: str, limit: int = 12) -> str:
    m = re.search(r"《([^》]+)》", title)
    if m:
        title = m.group(1)
    title = re.sub(r"^(竖屏|横屏)?解说视频[：:]\s*", "", title)
    t = re.sub(r"[《》“”‘’「」『』\"'：:，,。.、！!？?（）()\[\]【】|\-—_/]+", " ", title)
    t = re.sub(r"\s+", "", t)
    return t[:limit].strip(" .")


def slug_for(name: str) -> str:
    s = re.sub(r"^(video|work)_", "", name)
    s = re.sub(r"^\d{4}-\d{2}-\d{2}_", "", s)   # 已经带日期前缀的，别再加一层
    return sanitize(s or name)


def target_for(it: Item, now: float, max_age_h: float) -> None:
    """决定目标路径。"""
    name = it.path.name
    date = it.date
    month = date[:7]

    if it.kind == "project":
        if it.age_hours <= max_age_h:
            it.dest = Path("work") / f"{date}_{it.slug}"
            it.reason = f"活跃（{it.age_hours:.1f}h 内有改动）"
        else:
            it.dest = Path("archive") / month / f"{date}_{it.slug}"
            it.reason = f"超过 {max_age_h:g}h（{it.age_hours / 24:.1f} 天）"
        return

    if it.kind == "source":
        it.dest = Path("sources") / month / f"{date}_{it.slug}"
        it.reason = "原始素材/文章包"
        return

    if it.kind == "doc":
        it.dest = Path("library") / f"{date}_{it.slug}"
        it.reason = "文档/参考资料"
        return

    # misc / 散落文件
    if it.path.is_file():
        it.dest = Path("archive") / month / "_loose" / name
        it.reason = "根目录散落文件"
    else:
        it.dest = Path("archive") / month / f"{date}_{it.slug}"
        it.reason = "历史遗留目录"


def collect(root: Path) -> list[Item]:
    items: list[Item] = []

    # 1) work/ 下的一级项目
    wd = root / "work"
    if wd.is_dir():
        for p in sorted(wd.iterdir()):
            if p.is_dir() and not p.is_symlink() and not is_infra(p.name):
                items.append(Item(path=p, kind=classify(p)))

    # 2) 根目录：项目 / 素材包 / 文档 / 散落文件
    for p in sorted(root.iterdir()):
        if is_infra(p.name) or p.is_symlink():
            continue
        if p.name in {"README.md", "INDEX.md"}:
            continue
        if p.is_dir():
            items.append(Item(path=p, kind=classify(p)))
        elif p.is_file():
            items.append(Item(path=p, kind="loose"))
    return items


def fill(it: Item, root: Path) -> None:
    if it.path.is_file():
        st = it.path.stat()
        it.files, it.size, it.oldest, it.newest = 1, st.st_size, st.st_mtime, st.st_mtime
        it.title, it.slug = it.path.stem, it.path.stem
    else:
        it.files, it.size, it.oldest, it.newest = walk_stats(it.path)
        it.title = find_title(it.path)
        base = slug_for(it.path.name)
        if it.path.name.isdigit() and it.title:
            base = f"{it.path.name}_{short_title(it.title)}"
        it.slug = base
    it.date = datetime.fromtimestamp(it.oldest).strftime("%Y-%m-%d")
    if not it.title:
        it.title = it.path.stem if it.path.is_file() else it.path.name


def rel_source(it: Item, root: Path) -> str:
    """历史位置：根目录 or work/。"""
    parent = it.path.parent
    return "work/" if parent == root / "work" else "根目录"


def plan(root: Path, max_age_h: float) -> list[Item]:
    now = time.time()
    items = collect(root)
    out: list[Item] = []
    for it in items:
        fill(it, root)
        it.age_hours = (now - it.newest) / 3600.0
        target_for(it, now, max_age_h)
        # 已在正确位置且名字合规：不用动
        cur = it.path.relative_to(root).as_posix()
        if it.dest is not None and cur == it.dest.as_posix():
            it.dest = None
            it.reason = "已合规，跳过"
        out.append(it)
    return out


def resolve_conflict(root: Path, dest: Path) -> Path:
    if not (root / dest).exists():
        return dest
    stem, parent = dest.stem, dest.parent
    for i in range(2, 100):
        cand = parent / f"{stem}-{i}"
        if not (root / cand).exists():
            return cand
    raise RuntimeError(f"目标冲突无法消解: {dest}")


def rewrite_refs(root: Path, mapping: list[tuple[str, str]]) -> list[str]:
    """把 md/py/sh/json 里写死的旧绝对路径改成新位置。"""
    if not mapping:
        return []

    pats: list[tuple[re.Pattern[str], str]] = []
    for old, new in mapping:
        o, n = old.replace("\\", "/"), new.replace("\\", "/")
        variants = [(o, n)]                                    # /mnt/d/test/sp01/...
        mo = re.match(r"^/mnt/([A-Za-z])/(.*)$", o)
        mn = re.match(r"^/mnt/([A-Za-z])/(.*)$", n)
        if mo and mn:
            do, ro = mo.group(1).upper(), mo.group(2)
            dn, rn = mn.group(1).upper(), mn.group(2)
            variants.append((f"{do}:\\" + ro.replace("/", "\\"),
                             f"{dn}:\\" + rn.replace("/", "\\")))      # D:\test\sp01\...
            variants.append((f"{do}:/" + ro, f"{dn}:/" + rn))         # D:/test/sp01/...
            variants.append((f"{do}:\\\\" + ro.replace("/", "\\\\"),
                             f"{dn}:\\\\" + rn.replace("/", "\\\\")))  # JSON: D:\\test\\...
        for ov, nv in variants:
            if ov == nv:
                continue
            # 后面必须不是字母数字，避免 32 命中 320
            pats.append((re.compile(re.escape(ov) + r"(?![A-Za-z0-9_])"), nv))
    changed = []
    for base, dirs, names in os.walk(root, followlinks=False):
        if Path(base) == root:
            dirs[:] = [d for d in dirs if d not in {".venv-tts", "wheels", ".agents"}]
        for n in names:
            p = Path(base) / n
            if p.suffix.lower() not in TEXT_EXT:
                continue
            if p.stat().st_size > 4 * 1024 * 1024:
                continue
            try:
                text = p.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue
            new_text = text
            for rx, rep in pats:
                new_text = rx.sub(lambda _m, r=rep: r, new_text)
            if new_text != text:
                p.write_text(new_text, encoding="utf-8", newline="")
                changed.append(str(p.relative_to(root)))
    return changed


def human(n: float) -> str:
    for unit in ("B", "K", "M", "G"):
        if n < 1024 or unit == "G":
            return f"{n:.0f}{unit}" if unit == "B" else f"{n:.1f}{unit}"
        n /= 1024
    return f"{n:.1f}G"


def write_index(root: Path, rows: list[dict]) -> None:
    rows = sorted(rows, key=lambda r: (r["date"], r["name"]))
    lines = [
        "# 项目索引",
        "",
        "按创建日期排序。`work/` = 最近 24h 有改动，`archive/` = 已归档，`sources/` = 原始文章/素材包。",
        "",
        "| 创建 | 最后改动 | 类型 | 名称 | 位置 | 标题 |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for r in rows:
        title = (r["title"] or "").replace("|", "\\|")
        lines.append(
            f"| {r['date']} | {r['newest']} | {r['kind']} | {r['name']} | `{r['location']}` | {title} |"
        )
    (root / "INDEX.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=os.getcwd(), help="工作区根目录（默认当前目录）")
    ap.add_argument("--apply", action="store_true", help="真正执行移动")
    ap.add_argument("--max-age-hours", type=float, default=24.0,
                    help="最近多少小时内有改动算“活跃项目”（默认 24）")
    args = ap.parse_args()
    root = Path(args.root).resolve()

    items = plan(root, args.max_age_hours)
    todo = [it for it in items if it.dest is not None]

    print(f"根目录: {root}")
    print(f"活跃阈值: {args.max_age_hours:g} 小时 | 待整理: {len(todo)} 项 / 共 {len(items)} 项")
    print()
    print(f"{'类型':<8}{'来源':<7}{'日期':<12}{'文件':>6}{'大小':>8}  {'原位置':<34}{'新位置'}")
    print("-" * 130)
    for it in sorted(items, key=lambda x: (x.dest is None, str(x.dest or ""))):
        src = it.path.relative_to(root).as_posix()
        dst = it.dest.as_posix() if it.dest else "（不变）"
        print(f"{it.kind:<8}{rel_source(it, root):<7}{it.date:<12}{it.files:>6}{human(it.size):>8}  {src:<34}{dst}   # {it.reason}")
    print("-" * 130)
    n_files = sum(it.files for it in todo)
    n_size = sum(it.size for it in todo)
    print(f"合计搬运: {len(todo)} 项，{n_files} 个文件，{human(n_size)}")

    if not args.apply:
        print("\n[dry-run] 未做任何改动。加 --apply 执行。")
        return 0

    moved: list[dict] = []
    mapping: list[tuple[str, str]] = []
    for it in todo:
        dest = resolve_conflict(root, it.dest)
        src_abs = str(it.path)
        dst_abs = str(root / dest)
        (root / dest).parent.mkdir(parents=True, exist_ok=True)
        shutil.move(src_abs, dst_abs)
        mapping.append((src_abs, dst_abs))
        moved.append({
            "kind": it.kind, "date": it.date, "name": it.path.name,
            "location": dest.as_posix(), "title": it.title,
            "newest": datetime.fromtimestamp(it.newest).strftime("%Y-%m-%d %H:%M"),
            "files": it.files, "size": it.size, "reason": it.reason,
            "old": it.path.relative_to(root).as_posix(),
        })

    changed = rewrite_refs(root, mapping)

    # 旧索引 + 新索引合并，保证多次运行不丢行
    index_path = root / "INDEX.md"
    old_rows: list[dict] = []
    if index_path.is_file():
        for line in index_path.read_text(encoding="utf-8").splitlines():
            if not line.startswith("|") or line.startswith("| 创建") or line.startswith("| ---"):
                continue
            cells = [c.strip() for c in line.strip("|").split("|")]
            if len(cells) >= 6:
                old_rows.append({"date": cells[0], "newest": cells[1], "kind": cells[2],
                                 "name": cells[3], "location": cells[4].strip("`"), "title": cells[5]})
    by_loc = {r["location"]: r for r in old_rows}
    for r in moved:
        by_loc[r["location"]] = {k: r[k] for k in ("date", "newest", "kind", "name", "location", "title")}
    write_index(root, list(by_loc.values()))

    manifest = root / "archive" / MANIFEST_NAME
    hist = []
    if manifest.is_file():
        try:
            hist = json.loads(manifest.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            hist = []
    hist.append({"at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                 "moves": [{"from": m["old"], "to": m["location"]} for m in moved]})
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(json.dumps(hist, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"\n[apply] 已移动 {len(moved)} 项；改写路径引用 {len(changed)} 个文件。")
    for c in changed[:20]:
        print(f"  ref → {c}")
    print(f"清单: archive/{MANIFEST_NAME} ；索引: INDEX.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
