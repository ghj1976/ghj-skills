# -*- coding: utf-8 -*-
"""TTS 文本冻结锁：改画面可以，改口播必须先过锁（v52）。

为什么单做：2026-12-21《Waymo 停车场》在 chunk_4 生成途中改了两句口播（把“一响一小时”
补成“有时”），已经烧掉的 4 分钟只能作废、重启模型重来；上一部《退休欢送》也因 TTS
途中改开场，让整批候选的文本 sha1 失效。画面字段（img / big / sub / layout）随时可改，
但只要 chunks 的口播文本变了，就必须先删掉受影响的 chunk，再重新锁。

用法（TTS 前，且 `check_all.py --phase pre` 已 PASS）：

    python freeze_script.py            # 写 out/script_freeze.json
    python freeze_script.py --check    # 只检查当前文本是否仍与锁一致

`tts_chunks.py` 启动时会自动调 mismatches()；不一致就退出 4，不再加载模型。
确认要改文本时：先 `voice_plan` / 记录要保留的段，改完重跑 `--check`，删掉受影响
chunk 的 wav/raw，再 `freeze_script.py` 重新上锁。
"""
import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))

OUT = BASE / "out"
LOCK = OUT / "script_freeze.json"


def _groups():
    import script_data
    try:
        from project_config import GROUPS
        return list(GROUPS)
    except ImportError:
        n = len(script_data.SCENES)
        return [(i, min(i + 1, n - 1)) for i in range(0, n, 2)]


def _exclude():
    try:
        from project_config import EXCLUDE
        return set(EXCLUDE)
    except ImportError:
        return set()


def chunk_text(gi, groups=None, exclude=None):
    """与 tts_chunks.chunk_text 完全同口径：只拼有台词、未排除的 beat。"""
    import script_data
    groups = _groups() if groups is None else groups
    exclude = _exclude() if exclude is None else exclude
    a, b = groups[gi]
    return " ".join(
        x["text"] for x in script_data.flatten()
        if a <= x["scene"] <= b and x["id"] not in exclude and x["text"].strip())


def sha1_text(s):
    return hashlib.sha1(s.encode("utf-8")).hexdigest()


def snapshot():
    import script_data
    groups = _groups()
    chunks = {}
    for gi, (a, b) in enumerate(groups):
        text = chunk_text(gi, groups)
        chunks[str(gi)] = {
            "sha1": sha1_text(text),
            "chars": len(text),
            "scenes": [a, b],
            "preview": text[:48],
        }
    return {
        "created": time.strftime("%Y-%m-%d %H:%M:%S"),
        "script_sha1": hashlib.sha1((BASE / "script_data.py").read_bytes()).hexdigest(),
        "groups": groups,
        "chunks": chunks,
    }


def mismatches():
    """返回 [(chunk_id, 原因)]。无锁文件时返回 None（调用方据此提示“未上锁”）。"""
    if not LOCK.exists():
        return None
    try:
        old = json.loads(LOCK.read_text(encoding="utf-8"))
    except Exception as e:
        return [("lock", f"锁文件读不了：{e}")]
    groups = _groups()
    bad = []
    for gi in range(len(groups)):
        cur = chunk_text(gi, groups)
        rec = (old.get("chunks") or {}).get(str(gi))
        if rec is None:
            bad.append((str(gi), "锁里没有这一段（GROUPS 变了吗？）"))
        elif rec.get("sha1") != sha1_text(cur):
            bad.append((str(gi), f"口播已变（锁 {rec.get('chars')} 字，现 {len(cur)} 字）"))
    for k in sorted((old.get("chunks") or {}), key=lambda x: int(x)):
        if int(k) >= len(groups):
            bad.append((k, "这段在旧锁里有、现在没有了"))
    return bad


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="只检查，不重写锁")
    a = ap.parse_args()
    bad = mismatches()
    if a.check:
        if bad is None:
            print(f"没有锁文件 {LOCK.name}：先运行 python freeze_script.py")
            return 1
        if bad:
            print("口播文本与冻结锁不一致：")
            for k, why in bad:
                print(f"  chunk_{k}: {why}")
            print("确认要改：删掉受影响 chunk 的 wav/raw，重跑 freeze_script.py 再配。")
            return 1
        print(f"PASS：{len(_groups())} 段口播文本与 {LOCK.name} 一致")
        return 0
    if bad:
        print("注意：旧锁已失效，将重写。受影响段：")
        for k, why in bad:
            print(f"  chunk_{k}: {why}")
    snap = snapshot()
    OUT.mkdir(exist_ok=True)
    LOCK.write_text(json.dumps(snap, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已冻结 {len(snap['chunks'])} 段口播文本 -> {LOCK}")
    print("  TTS 途中若改 text，tts_chunks.py 会在加载模型前拒绝；只改 img/big/sub/layout 不受影响。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
