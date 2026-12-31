# -*- coding: utf-8 -*-
"""读音门禁：多音字缩略词，TTS 会读错，必须写成无歧义的说法。

为什么单做一个脚本：2026-12-31 空客A380 成片交付后，用户只留一句
「读音里重布（chongbu），读成了 zhongbu，这个是多音字」。19 项门禁全 PASS——
因为此前没有任何一道门禁看过「这个字在这里该读什么」。
`重布` 不是词典里的标准词，VoxCPM2 按「重 + 名词」的默认读法念成 zhòng bù；
同一章里「重做」「重建」「减重」都没事，只有这个两字缩写中招。
2026-12-31 又实测到标准词「重写」（chóng xiě）被念成 zhòng xiě（y2k-103 项目 01_04 拍），
说明「重 + 单字」哪怕成词也不安全，同样改写为「重新写」。

改法不是调种子、也不是换音色：把 `重布` 写成原文本来就有的 `重新布线`
（chóng xīn bù xiàn），读音唯一，字幕、大字和配音还能保持同一句话。
只改 `*_raw.wav` 或标音符号都没用——VoxCPM2 不吃拼音标注，改文本才是正解。

判据（拦「重 + 布/铺/涂/贴/焊/写」这类 TTS 实测读错的两字词）：
  · 口播 `text` 命中 → FAIL，并给出建议写法
  · 大字 `sub` 命中 → WARN（屏幕写「重布」、嘴里念「重新布线」，观众会以为读错）
  · 「重做 / 重建 / 重来 / 重启 / 重装 / 重录」「减重 / 超重 / 重心 / 重量」等
    词典里有固定读法的词不拦：前者读 chóng、后者读 zhòng，TTS 没读错

用法：
  python check_pron.py
  python check_pron.py --script out/v1/script_data.py
退出码：PASS 0 / FAIL 1
"""
import argparse
import re
import sys
from pathlib import Path

from skill_common import load_script, report

BASE = Path(__file__).resolve().parent

# 「重 + 单字」没成词的缩写：读 chóng 还是 zhòng 全靠猜，TTS 默认念 zhòng
RISK = re.compile(r"重(?=[布铺涂贴焊写])")
SUGGEST = {
    "重布": "重新布线",
    "重铺": "重新铺",
    "重涂": "重新涂",
    "重贴": "重新贴",
    "重焊": "重新焊",
    "重写": "重新写",
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--script", default=".", help="script_data.py 或项目目录")
    a = ap.parse_args()
    mod = load_script(a.script)
    beats = mod.flatten()

    fails, warns = [], []
    for b in beats:
        for field, bucket in (("text", fails), ("sub", warns)):
            s = b.get(field) or ""
            for m in RISK.finditer(s):
                word = s[m.start():m.start() + 2]
                fix = SUGGEST.get(word, "重新" + word[1])
                msg = (f"{b['id']} {field}「{s}」里的「{word}」是多音字词，"
                       f"TTS 会把「重」念成 zhòng（实测：重布→zhòng bù、重写→zhòng xiě）。"
                       f"改成「{fix}」——读音唯一，不出错")
                if bucket is fails:
                    bucket.append(msg)
                elif msg not in warns:
                    bucket.append(msg + "（大字与口播对齐）")

    n = sum(len(b.get("text") or "") for b in beats)
    print(f"读音门禁：{len(beats)} 拍 / {n} 字；扫描 重+布铺涂贴焊写")
    return report(fails, warns, fail_fmt="FAIL（{f} 项）—— 先改文本再冻稿、重配受影响段",
                  pass_fmt="PASS —— 没有未成词的多音字缩写")


if __name__ == "__main__":
    sys.exit(main())
