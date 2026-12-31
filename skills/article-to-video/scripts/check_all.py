# -*- coding: utf-8 -*-
"""一条命令跑完门禁：按阶段分组，汇总成一张表。

为什么要有它：门禁从 10 个涨到 14 个以后，文档里那串
`python check_a.py && python check_b.py && …` 已经没人照着敲了——v34 / v37 的返工都有
「某一道其实没跑」的影子。这里把「哪一道属于哪个阶段」写成表，跑完给一张
`<阶段> <脚本> PASS/FAIL/SKIP` 的表，FAIL 时把它自己的 `[FAIL]` 行原样带出来。

用法：
  python check_all.py --phase pre      # 写 beat 之前：结构/钩子/白话/句读/标题
  python check_all.py --phase tts      # 配音之后：音色三关 + 段尾是否完整
  python check_all.py --phase audio    # 对齐之后：切点/同步/整轨
  python check_all.py --phase visual   # 画面：配比/大字间距
  python check_all.py --phase pre_render  # 切点定稿后、渲染前：pre+tts+audio+visual
  python check_all.py --all            # 交付前全跑（= --phase final，含 qa_video）
  python check_all.py --json out/gates.json --verbose

判读规则（和单跑脚本时一致）：
  · 脚本不在这台项目里 → SKIP（老项目少了新门禁，不算失败）；
  · 每项最长 600s，超时 → TIMEOUT，算 FAIL；
  · 退出码非 0 → FAIL；但输出里写了 `RESULT: PASS` 就以输出为准（反之 `RESULT: FAIL`
    也以输出为准，免得静默 0 退出骗过汇总）。两者都没有的（check_sync / check_title
    的收尾文案不是 RESULT 格式）才只看退出码；
  · 有 FAIL（含 TIMEOUT）退出码 1。

v48：`--phase tts` 在还没有 `out/narration.wav` 时自动把 `check_voice_drift.py` 切到 `--chunks`，
否则它只能报“先跑 build_audio_cont.py，或加 --chunks”，音色三关没法在配音后独立跑；
一旦 narration 生成，仍按时间轴章边界量（pre_render / 交付口径不变）。

`--json` 写结构化结果：每项 phase / script / args / status / exit / duration / fail_lines，
外加 total 汇总。qa_video 按约定读 `out/video.mp4`；老项目的成片常带片子名，
`out/` 下只有一个 mp4 时就把那个路径传给它。
"""
import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent
TIMEOUT = 600

# 阶段 → [(脚本, 参数)]。顺序就是打印顺序（pre → tts → audio → visual → final）。
PHASES = [
    ("pre", [
        # v68：事实口径在前——口播里的每条事实都要能在原文指回一句（facts.json；缺文件则 PASS 提醒）
        ("check_facts.py", []),
        ("check_structure.py", []),
        ("check_hooks.py", []),
        # v73：钩子梯子——钩子不只在开场，正文每 8–12 秒要有一个新钩子，章首接住、章末抛出
        ("check_hook_gap.py", []),
        ("check_flow.py", []),
        ("check_plain.py", []),
        # v71：多音字缩略词（重布→zhòng bù）读错，改写成无歧义说法再配音
        ("check_pron.py", []),
        ("check_pauses.py", ["--no-audio"]),
        ("check_title.py", ["--file", "out/发布文案.md"]),
    ]),
    ("tts", [
        ("check_voice.py", []),
        ("check_voice_joint.py", []),
        ("check_voice_drift.py", []),
        ("check_audio_tails.py", []),
    ]),
    ("audio", [
        ("check_audio.py", []),
        ("check_pauses.py", []),
        ("check_cuts.py", []),
        ("check_sync.py", []),
    ]),
    ("visual", [
        ("check_visual_mix.py", []),
        ("check_text_gap.py", []),
    ]),
    ("final", [
        ("qa_video.py", []),
        # v65/v69：交付阶段查五平台发布文案（X 中文圈 / 订阅号 / 视频号 / 微博 / 抖音）；老项目没这脚本或旧格式文案时自动 SKIP/PASS
        ("check_publish.py", ["--file", "out/发布文案.md"]),
    ]),
]
PHASE_NAMES = [name for name, _ in PHASES]


def qa_args():
    """qa_video.py 的成片参数：`out/video.mp4` 没有、`out/` 下只有一个 mp4 时用它。"""
    if (BASE / "out" / "video.mp4").exists():
        return []
    vids = sorted((BASE / "out").glob("*.mp4"))
    return [str(vids[0])] if len(vids) == 1 else []


def verdict(out, rc):
    """先看脚本自己写的 RESULT，其次看退出码。"""
    if "RESULT: FAIL" in out:
        return "FAIL"
    if "RESULT: PASS" in out:
        return "PASS"
    return "PASS" if rc == 0 else "FAIL"


def run_one(phase, script, args):
    """跑一个门禁，返回一条结果（status: PASS / FAIL / SKIP / TIMEOUT）。"""
    path = BASE / script
    row = {"phase": phase, "script": script, "args": list(args), "status": "SKIP",
           "exit": None, "duration": 0.0, "fail_lines": []}
    if not path.exists():
        return row
    if script == "qa_video.py" and not args:
        args = qa_args()
        row["args"] = list(args)
    # v48：还没生成 narration 时，音色 phase 不可能按时间轴章边界量；漂移改用 chunk 级。
    # 一旦 build_audio_cont 写出 narration.wav，仍回到按章边界量（pre_render/交付口径不变）。
    if script == "check_voice_drift.py" and phase == "tts" \
            and not (BASE / "out" / "narration.wav").exists():
        args = ["--chunks"]
        row["args"] = list(args)
    cmd = [sys.executable, "-X", "utf8", str(path)] + list(args)
    t0 = time.time()
    try:
        p = subprocess.run(cmd, cwd=str(BASE), capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=TIMEOUT)
        out = (p.stdout or "") + (p.stderr or "")
        row["exit"] = p.returncode
        row["status"] = verdict(out, p.returncode)
    except subprocess.TimeoutExpired as e:
        out = ((e.stdout or "") + (e.stderr or ""))
        row["status"] = "TIMEOUT"
    row["duration"] = round(time.time() - t0, 1)
    lines = [ln for ln in out.splitlines() if "[FAIL]" in ln]
    if not lines and row["status"] in ("FAIL", "TIMEOUT"):
        # 有的脚本（qa_video / check_sync）不写 [FAIL]，退而取自己的 FAIL: 行
        lines = [ln for ln in out.splitlines() if ln.lstrip().startswith("FAIL")]
    row["fail_lines"] = lines
    return row


def main():
    ap = argparse.ArgumentParser(description="一条命令跑完门禁，按阶段分组汇总。")
    ap.add_argument("--phase", choices=PHASE_NAMES + ["pre_render", "all"], default="all",
                    help="只跑某个阶段；pre_render = 渲染前全部（不含 qa）；all / final = 全部 + qa_video")
    ap.add_argument("--all", action="store_true", help="等于 --phase all")
    ap.add_argument("--json", default=None, help="把结构化结果写到这个路径（如 out/gates.json）")
    ap.add_argument("--verbose", action="store_true", help="每行带上耗时和退出码")
    a = ap.parse_args()

    want = "final" if a.all else a.phase
    if want == "pre_render":
        # 渲前最后一遍：切点修完后，音色三关 + 音频 + 画面必须一起重跑。
        # check_voice_drift 用的是时间轴里的章边界；只跑 --phase tts 会漏掉
        # 「check_cuts --fix 改了切点，章级 f0 读数跟着变」这一类失败（v40 白渲一次）。
        phases = [p for p in PHASES if p[0] != "final"]
    elif want in ("all", "final"):
        phases = PHASES
    else:
        phases = [p for p in PHASES if p[0] == want]
    if not phases:
        raise SystemExit(f"没有阶段 {want}")

    rows = []
    for name, items in phases:
        for script, args in items:
            row = run_one(name, script, args)
            rows.append(row)
            line = f"{row['phase']:<7}{row['script']:<24}{row['status']}"
            if a.verbose:
                line += f"  {row['duration']:6.1f}s  exit={row['exit']}"
            print(line)
            for ln in row["fail_lines"]:
                print(ln)

    n_pass = sum(1 for r in rows if r["status"] == "PASS")
    n_fail = sum(1 for r in rows if r["status"] in ("FAIL", "TIMEOUT"))
    n_skip = sum(1 for r in rows if r["status"] == "SKIP")
    print(f"TOTAL: {n_pass} PASS / {n_fail} FAIL / {n_skip} SKIP")

    if a.json:
        p = Path(a.json)
        if not p.is_absolute():
            p = BASE / p
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({
            "project": str(BASE),
            "phases": [name for name, _ in phases],
            "gates": rows,
            "total": {"pass": n_pass, "fail": n_fail, "skip": n_skip},
        }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"-> {p}")
    return 0 if n_fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
