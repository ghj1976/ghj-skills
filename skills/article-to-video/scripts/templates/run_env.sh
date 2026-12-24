#!/usr/bin/env bash
# 项目环境变量模板 —— 复制成项目根目录的 run_env.sh，改掉 <> 里的值，再 `source run_env.sh`。
#
# 三个人踩过的坑，都在这个文件里：
#   ① `VIDEO_*` 必须整行登记进 WSLENV，否则 Windows python 读不到 → 品牌名/结尾卡静默变成示例文案（规则 33）。
#   ② 路径变量（VOX_MODEL / ASSET_DIR）**不要**登记进 WSLENV —— 会被 WSL 路径转换搞坏（规则 55）。
#   ③ 本文件必须是 LF：`sed -i 's/\r$//' run_env.sh`，CRLF 会让 `source` 报奇怪的错。

export PY="<Windows python.exe 的 WSL 路径，如 /mnt/d/xxx/.venv-tts/Scripts/python.exe>"
export PYTHONIOENCODING=utf-8
export FFMPEG="<可选：ffmpeg.exe 路径>"

# ---- 文案（都是纯文本，必须进 WSLENV）----
export VIDEO_BRAND="<品牌/账号名>"
export VIDEO_TITLE="<结尾卡主标题，≤8 字>"
export VIDEO_SUBTITLE="<结尾卡副标题>"
export VIDEO_KICKER="<开场小字 / 来源注>"
export VIDEO_TITLE_GHOST="<背景幽灵数字或大字，可空>"
export VIDEO_CREDIT="配音：Qwen3-TTS 1.7B · 音色 Vivian"
export VIDEO_END_1="<结尾卡第一行>"
export VIDEO_END_2="<结尾卡第二行>"
export VIDEO_END_Q="<结尾卡问句>"
export VIDEO_END_CTA="<结尾卡行动句>"
export VIDEO_SOURCE="原文：<公众号名 + 标题>"
export VIDEO_DATA_SOURCE="口径：<数字与结论的出处>"
export VIDEO_NO_TITLE=1          # 第一帧不要标题卡（开场铁律）
export VIDEO_OUT="<成片文件名>_竖屏.mp4"

# ---- 生成速度熔断（v39，纯文本，必须进 WSLENV）----
# RTF = TTS 生成耗时 / 音频时长；超过就退出 2。0 = 关闭。也可在命令行传 --max-rtf。
# v50：10→5。实测同机 RTF 会在 1.3x 与 8x 间跳；8x 漏过 10x 会白烧整批种子。5x 留 2.5 倍余量。
export VOX_MAX_RTF="5"
# TTS 前跑：bash scripts/tts_preflight.sh --strict   （v41：先清后台 CPU/GPU，再 --probe）

# 只登记纯文本变量；路径变量别放进来
export WSLENV="VIDEO_BRAND:VIDEO_TITLE:VIDEO_SUBTITLE:VIDEO_KICKER:VIDEO_TITLE_GHOST:VIDEO_CREDIT:VIDEO_END_1:VIDEO_END_2:VIDEO_END_Q:VIDEO_END_CTA:VIDEO_SOURCE:VIDEO_DATA_SOURCE:VIDEO_NO_TITLE:VIDEO_OUT:VOX_MAX_RTF"
