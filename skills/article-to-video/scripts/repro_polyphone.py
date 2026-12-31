#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""VoxCPM2 多音字读音复现脚本（最小可复现包）。

【现象】
  口播里的多音字被读成错误读音，例如：
    - 「重写」的「重」被读成 zhòng（第四声，下坠），应为 chóng（第二声，上扬）
    - 「重布」的「重」被读成 zhòng（第四声），应为 chóng（第二声）
  同一模型、同一参考音、同一参数下，换随机种子仍会出现，属于文本→读音映射问题，
  不是随机噪声；VoxCPM2 也不支持拼音/音素标注覆盖。

【本脚本做什么】
  用与视频制作**完全相同**的模型（VoxCPM2）、参考音（q1）和生成参数，
  把给定的若干短语 × 若干随机种子逐个合成短音频，写到输出目录：
    - 01_重写_seed20.wav …          每个「短语 × 种子」一个 wav，48kHz 单声道
    - compare_seed20.wav            同一种子下所有短语拼成一条（句间 0.4s 静音），
                                    听一遍即可对比「重写 / 重新 / 重做 / 重要」
    - manifest.json                 环境、模型、参考音、参数与文件清单
  把整个目录（脚本 + voices/ + 生成的 wav）发给对方即可复现。

【用法】
  # 1) 先装依赖（有 GPU 的机器）：
  #    pip install voxcpm==2.0.3 soundfile numpy
  #    （首次运行会自动下载 openbmb/VoxCPM2；本机已缓存时设 HF_HUB_OFFLINE=1）
  # 2) 在任意目录运行（脚本会自动找同目录或当前目录下的 voices/q1）：
  python repro_polyphone.py
  # 只测目标词、单种子：
  python repro_polyphone.py --text "重写" "重写一遍" --seeds 20 --no-concat
  # 不带参考音（用模型默认音色，验证是否与参考音无关，报 upstream 用）：
  python repro_polyphone.py --no-ref
  # 指定参考音目录 / 输出目录 / 模型：
  python repro_polyphone.py --voice-dir voices/q1 --out out/repro --model openbmb/VoxCPM2

【怎么听】
  每个字读一遍即可判断：
    重写 / 重写一遍 : 「重」应为 chóng（阳平，音高从低到高上扬）
    重新写一遍 / 重新 / 重做 : 对照组，「重」确定读 chóng
    重要 : 对照组，「重」确定读 zhòng（去声，音高从高到低下坠）
    重布 : 同族错读样本（应为 chóng bù）
    重新布线 : 改写后的无歧义写法（chóng xīn bù xiàn）
  如果「重写」的「重」听感与「重要」同调、与「重新」不同调 → 复现成功。
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent

# 默认词表：目标词 + 对照词（同一「重」字的两种读法）+ 同族已踩坑词
DEFAULT_TEXTS = [
    "重写",            # 目标：应为 chóng xiě
    "重写一遍",        # 目标：语境下再测一次
    "重新写一遍",      # 对照：重 = chóng（无歧义）
    "重新",            # 对照：重 = chóng
    "重做",            # 对照：重 = chóng
    "重要",            # 对照：重 = zhòng
    "重布",            # 同族错读：应为 chóng bù
    "重新布线",        # 改写后的正确形式
]


def parse_seeds(s: str) -> list[int]:
    return [int(x) for x in re.split(r"[,\s]+", s.strip()) if x]


def find_voice_dir(explicit: str | None, voice: str) -> Path | None:
    cands: list[Path] = []
    if explicit:
        cands.append(Path(explicit))
    env_dir = os.environ.get("VOICE_DIR")
    if env_dir:
        cands.append(Path(env_dir))
    cands += [Path.cwd() / "voices" / voice, ROOT / "voices" / voice]
    for c in cands:
        if (c / "voice.json").exists() or (c / "prompt_ref.wav").exists():
            return c
    return None


def safe_name(text: str) -> str:
    s = re.sub(r'[\\/:*?"<>|\s]+', "_", text.strip())
    return s[:24] or "text"


def main() -> int:
    ap = argparse.ArgumentParser(
        description="VoxCPM2 多音字读音最小复现（默认复现「重写」读成 zhòng xiě）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("--text", nargs="+", default=DEFAULT_TEXTS,
                    help="要合成的短语列表（默认：重写 / 重写一遍 / 重新写一遍 / 重新 / 重做 / 重要 / 重布 / 重新布线）")
    ap.add_argument("--seeds", default="20,21,22",
                    help="随机种子，逗号分隔（默认 20,21,22；同片制作时 seed 20 是基线）")
    ap.add_argument("--out", default="out/repro",
                    help="输出目录（默认 out/repro）")
    ap.add_argument("--model", default=os.environ.get("VOX_MODEL", "openbmb/VoxCPM2"),
                    help="VoxCPM2 模型路径或 HF 仓库名（默认 openbmb/VoxCPM2）")
    ap.add_argument("--voice", default=os.environ.get("VOICE", "q1"),
                    help="参考音 id（默认 q1，与成片一致）")
    ap.add_argument("--voice-dir", default=None,
                    help="参考音目录（默认自动找 当前目录/voices/<voice> 或 脚本目录/voices/<voice>）")
    ap.add_argument("--steps", type=int, default=int(os.environ.get("VOX_STEPS", "10")),
                    help="推理步数（默认 10，与成片一致）")
    ap.add_argument("--cfg", type=float, default=float(os.environ.get("VOX_CFG", "2.0")),
                    help="CFG 权重（默认 2.0，与成片一致）")
    ap.add_argument("--device", default=None,
                    help="cuda / cpu（默认自动：有 CUDA 用 cuda）")
    ap.add_argument("--no-ref", action="store_true",
                    help="不使用参考音（不传 prompt/reference，测模型默认音色，报 upstream 用）")
    ap.add_argument("--no-concat", action="store_true",
                    help="不生成 compare_seed*.wav 拼接对照音频")
    ap.add_argument("--gap", type=float, default=0.4,
                    help="拼接对照音频的句间静音秒数（默认 0.4）")
    a = ap.parse_args()

    texts: list[str] = list(a.text)
    seeds = parse_seeds(a.seeds)
    out_dir = Path(a.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    import numpy as np
    import soundfile as sf
    import torch

    from voxcpm import VoxCPM

    try:
        import importlib.metadata as _md
        voxcpm_ver = _md.version("voxcpm")
    except Exception:
        voxcpm_ver = "unknown"

    device = a.device or ("cuda" if torch.cuda.is_available() else "cpu")
    gpu_name = None
    if device.startswith("cuda") and torch.cuda.is_available():
        gpu_name = torch.cuda.get_device_name(0)

    voice_dir = None
    prompt_path = ref_path = prompt_text = None
    if not a.no_ref:
        voice_dir = find_voice_dir(a.voice_dir, a.voice)
        if voice_dir is None:
            print(f"[FAIL] 找不到参考音目录 voices/{a.voice}（可用 --voice-dir 指定，或加 --no-ref 不用参考音）",
                  file=sys.stderr)
            return 2
        meta = {}
        vj = voice_dir / "voice.json"
        if vj.exists():
            meta = json.loads(vj.read_text(encoding="utf-8"))
        prompt_path = str(voice_dir / meta.get("prompt_wav", "prompt_ref.wav"))
        ref_path = str(voice_dir / meta.get("reference_wav", "reference_ref.wav"))
        prompt_text = meta.get("prompt_text", "")
        if not Path(prompt_path).exists():
            print(f"[FAIL] 缺少参考音 {prompt_path}", file=sys.stderr)
            return 2

    env = {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "torch": torch.__version__,
        "cuda_available": bool(torch.cuda.is_available()),
        "gpu": gpu_name,
        "voxcpm": voxcpm_ver,
        "model": a.model,
        "device": device,
        "voice": None if a.no_ref else a.voice,
        "voice_dir": None if a.no_ref else str(voice_dir),
        "prompt_wav": prompt_path,
        "reference_wav": ref_path,
        "prompt_text": prompt_text,
        "cfg": a.cfg,
        "inference_timesteps": a.steps,
        "seeds": seeds,
        "texts": texts,
    }
    print("=== 环境 ===")
    for k in ("python", "torch", "voxcpm", "gpu", "device", "model", "voice", "prompt_wav"):
        print(f"  {k}: {env[k]}")
    print(f"  cfg={a.cfg} steps={a.steps} seeds={seeds}")

    print("加载模型 ...", flush=True)
    t0 = time.time()
    model = VoxCPM.from_pretrained(a.model, load_denoiser=False, optimize=False, device=device)
    cache = None
    if not a.no_ref:
        cache = model.tts_model.build_prompt_cache(
            prompt_text=prompt_text, prompt_wav_path=prompt_path, reference_wav_path=ref_path)
    print(f"模型已加载（{time.time() - t0:.1f}s）", flush=True)

    rows = []
    per_seed: dict[int, list[np.ndarray]] = {s: [] for s in seeds}

    for si, text in enumerate(texts):
        for seed in seeds:
            torch.manual_seed(seed)
            t = time.time()
            if cache is not None:
                o, _, _ = model.tts_model.generate_with_prompt_cache(
                    target_text=text, prompt_cache=cache,
                    cfg_value=a.cfg, inference_timesteps=a.steps)
                w = o.detach().float().cpu().numpy().squeeze()
            else:
                w = np.asarray(
                    model.generate(text=text, cfg_value=a.cfg, inference_timesteps=a.steps),
                    dtype="float32")
            w = np.ascontiguousarray(w, dtype="float32")
            sr = 48000
            fn = f"{si + 1:02d}_{safe_name(text)}_seed{seed}.wav"
            sf.write(str(out_dir / fn), w, sr)
            dur = len(w) / sr
            gen = time.time() - t
            rows.append({"text": text, "seed": seed, "file": fn,
                         "duration_s": round(dur, 2), "gen_s": round(gen, 1)})
            per_seed[seed].append(w)
            print(f"  [{si + 1:02d}/{len(texts)}] seed={seed} {dur:5.2f}s gen={gen:4.1f}s  {text}", flush=True)

    if not a.no_concat and len(texts) > 1:
        gap = np.zeros(int(a.gap * 48000), dtype="float32")
        for seed in seeds:
            parts = []
            for w in per_seed[seed]:
                parts += [w, gap]
            comp = np.concatenate(parts[:-1])
            fn = f"compare_seed{seed}.wav"
            sf.write(str(out_dir / fn), comp, 48000)
            rows.append({"text": "（拼接对照）", "seed": seed, "file": fn,
                         "duration_s": round(len(comp) / 48000, 2), "gen_s": None})

    manifest = {"generated_at": time.strftime("%Y-%m-%d %H:%M:%S"), "env": env, "files": rows}
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print("\n=== 输出 ===")
    print(f"  目录: {out_dir.resolve()}")
    for r in rows:
        print(f"  {r['file']}  {r['duration_s']}s")
    print("\n怎么判断：「重写」的「重」如果听感像「重要」（去声、下坠）= 复现成功；"
          "像「重新」（阳平、上扬）= 正常。")
    print("听 compare_seed20.wav 一条即可对比全部短语。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
