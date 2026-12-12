# -*- coding: utf-8 -*-
"""只改画面、不动时间轴：把 script_data 里的版式/配图/大字/面板数据同步进 timeline.json。

为什么需要：`render.py` 读的是烘焙好的 `out/timeline.json`，不会重新 import script_data；
而 `build_audio_cont.py` 会重算切点，把 `fix_cps.py` 修好的几处又冲回去（那几个数字句
的切点 whisper 认不出来）。所以改了 `layout / img / big / extras / eyebrow / clip` 之后走这里：
时间一个不动，音频、字幕、`asr_times.json` 全部复用，重渲只要 2 分钟。

v33：`clip` 也在同步列表里。以前漏了它——把某一拍从静图改成片段后，timeline 里还是 `clip=""`，
渲染出来仍是静图，**不报错、不警告**（v33 实测 06_03 白渲了一遍）。改完仍要扫一眼
`check_visual_mix.py` 的「动态片段 N 个」有没有变。

用法：
  python patch_timeline.py            # 同步画面字段并打印差异
  python patch_timeline.py --dry
"""
import argparse
import json
from pathlib import Path

import script_data
import build_audio_utils as ba

BASE = Path(__file__).resolve().parent
OUT = BASE / "out"
FIELDS = ("text", "sub", "big", "layout", "accent", "eyebrow", "img", "note", "extras", "clip")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()

    tl = json.loads((OUT / "timeline.json").read_text(encoding="utf-8"))
    src = {b["id"]: b for b in script_data.flatten()}
    diffs = []
    for b in tl["beats"]:
        s = src.get(b["id"])
        if not s:
            continue
        for k in FIELDS:
            if b.get(k) != s.get(k):
                diffs.append((b["id"], k, b.get(k), s.get(k)))
                if not a.dry:
                    b[k] = s.get(k)
    for d in diffs:
        old, new = d[2], d[3]
        if isinstance(old, dict) or isinstance(new, dict):
            old, new = bool(old), bool(new)
        print(f"{d[0]}.{d[1]}: {str(old)[:40]} -> {str(new)[:40]}")
    print(f"{'dry-run' if a.dry else 'synced'}: {len(diffs)} 个字段")

    if a.dry or not diffs:
        return
    (OUT / "timeline.json").write_text(json.dumps(tl, ensure_ascii=False, indent=2),
                                       encoding="utf-8")
    ba.write_srt(tl)
    ba.write_script(tl)
    print("已重写 timeline.json / subtitles.srt / 解说稿.md（时间轴未动）")


if __name__ == "__main__":
    main()
