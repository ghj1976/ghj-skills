# -*- coding: utf-8 -*-
"""配音之前先把时间轴"假装"算出来，用来验版式与画面配比。

为什么值得：`listen` 版式（原片 1.0× + 示波器）和真实时长强相关，等 40 分钟
配音出来才发现窗口高度不对、示波器对不上，返工成本是"重渲一遍整片"。
这里按 5.7 字/秒 + 纯听镜头的 hold 秒数估一份 timeline，先出预览帧。

它**不写** audio_mix / srt，只写 out/timeline.json，之后 build_audio_cont.py 会覆盖掉。
"""
import json
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
import script_data  # noqa: E402

OUT = BASE / "out"
OUT.mkdir(exist_ok=True)
CPS = 5.7
LEAD = 0.35
TAIL = 2.2
GAP = 0.45


def main():
    beats, t = [], LEAD
    for b in script_data.flatten():
        hold = b.get("hold")
        if hold:
            dur = float(hold)
        else:
            dur = max(1.1, len(b["text"]) / CPS)
        beats.append({
            "id": b["id"], "scene": b["scene"], "text": b["text"], "sub": b["sub"],
            "big": b["big"], "layout": b["layout"], "accent": b["accent"],
            "eyebrow": b["eyebrow"], "img": b["img"], "note": b["note"],
            "clip": b["clip"], "extras": b["extras"],
            "start": round(t, 3), "end": round(t + dur, 3), "duration": round(dur, 3),
        })
        t += dur + (0 if hold else GAP * 0.15)
    total = t + TAIL
    scenes = []
    for si, sc in enumerate(script_data.SCENES):
        sb = [x for x in beats if x["scene"] == si]
        if not sb:
            continue
        scenes.append({"index": si, "id": sc["id"], "label": sc["label"], "kind": sc["kind"],
                       "start": sb[0]["start"], "end": sb[-1]["end"]})
    scenes[0]["start"] = 0.0
    for i in range(1, len(scenes)):
        scenes[i - 1]["end"] = scenes[i]["start"]
    (OUT / "timeline.json").write_text(json.dumps(
        {"sr": 48000, "duration": round(total, 3), "speech_end": round(t, 3),
         "beats": beats, "scenes": scenes}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"mock timeline: {len(beats)} beats / {total:.1f}s / "
          f"{len([b for b in beats if b['layout'] == 'listen'])} listen")


if __name__ == "__main__":
    main()
