# -*- coding: utf-8 -*-
"""用 VoxCPM2（默认）或 Qwen3-TTS 生成 2–7 个长段，并统一音色与语速。

默认后端是 VoxCPM2（本地 GPU 参考音克隆），默认音色是内置参考音 `q1`（`voices/q1/`，参考音 f0≈238.6Hz）。
后端/音色可在 project_config.py 里写：
    TTS_BACKEND = "voxcpm"          # "voxcpm"（默认）/ "qwen"
    VOICE = "q1"                    # Vox 内置参考音（voices/<VOICE>/），项目 audio/prompt_ref.wav 优先
    SEED_MAP = {"chunk_2": 24}      # 可选：逐段固定 Vox seed（默认取 voice.json preferred_seed=22）
备选 Qwen3-TTS 链路（project_config.py 写 TTS_BACKEND="qwen" 启用）：
    SPEAKER = "Vivian"              # Qwen 预置音色（Qwen 模式默认 Vivian）
    SPEAKER_MAP = {"chunk_2": "Serena"}   # 按章节内容换配音（优先于 SPEAKER）
    INSTRUCT = "纪录片解说风格，语速偏快，吐字清楚，语气克制，带一点悬念感。"
    INSTRUCT_MAP = {"chunk_3": "压低声音，制造悬念"}
环境变量 TTS_BACKEND / VOICE / VOX_SEED / QWEN_SPEAKER / QWEN_INSTRUCT / QWEN_MODEL / QWEN_ATTN 可临时覆盖。
voice.json 里也可以写 speaker / instruct / prompt_text / atempo / preferred_seed，作为音色包默认值。

为什么用长段：逐句克隆会让说话人漂移（实测各 beat 基频 71–154Hz）；
同一 prompt/reference 的 4 个长段稳定在 98–103Hz（男声）或 225–251Hz（q1 女声）。

为什么用长段：逐句克隆会让说话人漂移（实测各 beat 基频 71–154Hz）；
同一 prompt/reference 的 4 个长段稳定在 98–103Hz（男声）或 225–251Hz（q1 女声）。

音色来源（VoxCPM 后端按优先级）：
  1. 环境变量 PROMPT_WAV / REFERENCE_WAV / PROMPT_TEXT
  2. 项目里的 audio/prompt_ref.wav（自定义音色，可配 audio/reference_ref.wav）
  3. 技能自带的 voices/<VOICE>/（默认 VOICE=q1，见 voices/q1/voice.json）

语速：voice.json 里的 atempo 会在每段生成后统一应用（不变调，原始段存 *_raw.wav）；
      项目的 project_config.py 里写 TEMPO 可以覆盖。

v39 速度预检：`python tts_chunks.py --probe` 生成一段约 10 秒的测试音，报告
`生成耗时 / 音频时长`（RTF）。默认 `--max-rtf 5`（v50 从 10 收紧；干净环境
1.2–2x，5x 留 2.5 倍余量）：超过就退出 2，先把 GPU/进程/WSL 状态弄干净，
别带着慢生成跑完整片或一整个种子网格。正式生成每段也会打印 rtf，
超过阈值会在写完当前段后停下。`--max-rtf 0` 关闭。

v52：启动时检查 out/script_freeze.json，运行中比对每段口播文本快照，口播改稿就退出 4；
v57：运行中不再比对整份 script_data.py 文件哈希——只改 img/big/sub/layout 等画面字段
不应打断正在跑的 TTS；只比较各 chunk 的口播文本。
内部 f0 预检先裁首尾静音，漂移红线 40Hz，但它只是预筛，最终以 clean 后三关为准。
≤5 段一次跑完，不要用 --stop-on-fail；模型重载比省下的生成更贵。
"""
import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import soundfile as sf
import torch
import numpy as np

from ffmpeg_path import ffmpeg

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
import script_data  # noqa: E402

AUD = BASE / "audio"
AUD.mkdir(exist_ok=True)
try:
    import project_config as _pc
except ImportError:
    _pc = None

BACKEND = (os.environ.get("TTS_BACKEND")
           or (getattr(_pc, "TTS_BACKEND", None) if _pc else None)
           or "voxcpm").lower()
MODEL = os.environ.get("VOX_MODEL", "openbmb/VoxCPM2")
STEPS = int(os.environ.get("VOX_STEPS", "10"))
CFG = float(os.environ.get("VOX_CFG", "2.0"))
VOICE = os.environ.get("VOICE") or (
    getattr(_pc, "VOICE", None) if _pc else None) or (
    "qwen_vivian" if BACKEND == "qwen" else "q1")
VOICE_DIR = BASE / "voices" / VOICE
try:                       # 项目可在 project_config.GROUPS 里自定义分段（本片 4 段）
    from project_config import GROUPS as _GROUPS
except ImportError:
    _GROUPS = None
GROUPS = _GROUPS or [(i, min(i + 1, len(script_data.SCENES) - 1))
                     for i in range(0, len(script_data.SCENES), 2)]   # 每段 2 个场景
try:
    EXCLUDE = getattr(_pc, "EXCLUDE", set())
    _CFG_TEMPO = getattr(_pc, "TEMPO", None)
except ImportError:
    EXCLUDE = set()
    _CFG_TEMPO = None


def voice_meta():
    p = VOICE_DIR / "voice.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


META = voice_meta()
_local_prompt = AUD / "prompt_ref.wav"
_local_ref = AUD / "reference_ref.wav"
PROMPT = os.environ.get("PROMPT_WAV") or str(
    _local_prompt if _local_prompt.exists() else VOICE_DIR / "prompt_ref.wav")
REFERENCE = os.environ.get("REFERENCE_WAV") or str(
    _local_ref if _local_ref.exists() else VOICE_DIR / "reference_ref.wav")
# prompt_ref 的准确文本，prompt/续写模式必需
PROMPT_TEXT = os.environ.get("PROMPT_TEXT") or META.get("prompt_text", "")
TEMPO = float(os.environ.get("TEMPO")
              if os.environ.get("TEMPO")
              else (_CFG_TEMPO if _CFG_TEMPO is not None else META.get("atempo", 1.0)))


def qwen_model_path():
    """Qwen 模型路径：环境变量/项目配置 > 工作区 models/ 下的本地权重 > HF 模型 id。"""
    p = os.environ.get("QWEN_MODEL")
    if p:
        return p
    if _pc is not None:
        p = getattr(_pc, "QWEN_MODEL", None)
        if p:
            return p
    try:
        local = BASE.parents[1] / "models" / "Qwen3-TTS-12Hz-1.7B-CustomVoice"
        if local.exists():
            return str(local)
    except IndexError:
        pass
    return "Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice"


def qwen_speaker(gi):
    """按 chunk 选 Qwen 预置音色：环境变量 > SPEAKER_MAP > project_config.SPEAKER > voice.json > Vivian。"""
    env = os.environ.get("QWEN_SPEAKER")
    if env:
        return env
    if _pc is not None:
        smap = getattr(_pc, "SPEAKER_MAP", None) or {}
        if f"chunk_{gi}" in smap:
            return smap[f"chunk_{gi}"]
        s = getattr(_pc, "SPEAKER", None)
        if s:
            return s
    return META.get("speaker") or "Vivian"


def qwen_instruct(gi):
    """按 chunk 给 Qwen 风格指令：环境变量 > INSTRUCT_MAP > project_config.INSTRUCT > voice.json。"""
    env = os.environ.get("QWEN_INSTRUCT")
    if env:
        return env
    if _pc is not None:
        imap = getattr(_pc, "INSTRUCT_MAP", None) or {}
        if f"chunk_{gi}" in imap:
            return imap[f"chunk_{gi}"]
        ins = getattr(_pc, "INSTRUCT", None)
        if ins:
            return ins
    return META.get("instruct") or ""


def qwen_generate(model, text, gi):
    """Qwen 预置音色生成，返回 (wav, sr)。"""
    spk = qwen_speaker(gi)
    ins = qwen_instruct(gi)
    lang = os.environ.get("QWEN_LANGUAGE") or META.get("language") or "Chinese"
    wavs, sr = model.generate_custom_voice(
        text=text, language=lang, speaker=spk, instruct=ins)
    w = np.asarray(wavs[0], dtype=np.float32).squeeze()
    print(f"  speaker={spk} language={lang}"
          + (f" instruct={ins!r}" if ins else ""), flush=True)
    return w, sr


def voice_seed(meta):
    """种子优先级：VOX_SEED 环境变量 > voice.json 的 preferred_seed > 20。

    为什么种子要记在音色里、不能写死：同一参考音换种子，基频能差 25Hz。
    q1 实测（参考音 238.6Hz）：seed 22 = 237.2 / 234.5，seed 20/21/23 = 252–263。
    只认 seed 20 的后果是——先跑一轮 3 段（15 分钟），全部跑完才发现两段超标，
    再串行重跑 4 个种子 × 2 段（48 分钟）。种子对了，这一整轮重跑不存在。
    """
    env = os.environ.get("VOX_SEED")
    if env:
        return int(env), "env"
    if meta.get("preferred_seed") is not None:
        return int(meta["preferred_seed"]), "voice.json"
    return 20, "default"


SEED, SEED_SRC = voice_seed(META)


def chunk_seed(gi):
    """逐段 seed：环境变量 VOX_SEED > project_config.SEED_MAP > voice.json/默认。"""
    env = os.environ.get("VOX_SEED")
    if env:
        return int(env)
    if _pc is not None:
        smap = getattr(_pc, "SEED_MAP", None) or {}
        if f"chunk_{gi}" in smap:
            return int(smap[f"chunk_{gi}"])
    return SEED

PROBE_TEXT = "这是一段用来检查配音生成速度的测试文本。请用正常、平稳的语速朗读，不要刻意放慢，也不需要加快；连续念完这几句话，用来确认生成耗时是否在正常范围内。"


def f0_report(path, win=10.0):
    """段末立刻量一次基频（**整段**，不是前 20 秒），并把 10 秒窗曲线一起打出来。

    v34 改口径的原因：前 20 秒会系统性藏住段内漂移。实测本片 chunk_3 前 20 秒 242.8Hz
    （看着完全合格），整段 271.0Hz，10 秒窗一路 238 → 250 → 275 → 284 → 284 → 276；
    成片最后 26 秒实测 289Hz。旧版 `f0_report` 只看前 20 秒，所以当时打了 ok，
    整片渲完才发现收尾那一章比前面高 33Hz。

    返回 (整段 f0, 前 20 秒 f0, 逐窗曲线)；量不出来返回 (None, None, [])。
    """
    try:
        import librosa
        import numpy as np
        y, sr = sf.read(str(path), dtype="float32")
        if y.ndim > 1:
            y = y.mean(1)
        # v52：生成刚结束的 wav 带首尾静音；首段 0.35s / 尾段 2.5s 空白会把
        # 10s 固定窗的读数推高 7–20Hz（本片同一段 raw 报 258.7、clean 后 249.9）。
        # 内部预检先按 clean_audio 的口径裁首尾，再量，避免把正常段误判成 FAIL。
        try:
            from clean_audio import speech_edges
            a0, b0 = speech_edges(y)
            if b0 - a0 >= min(len(y), sr * 2):
                y = y[a0:b0]
        except Exception:
            pass

        def med(seg):
            f = librosa.pyin(seg, fmin=60, fmax=400, sr=sr, frame_length=2048)[0]
            f = f[~np.isnan(f)]
            return float(np.median(f)) if len(f) else float("nan")

        n = max(1, int(win * sr))
        curve = [med(y[a:a + n]) for a in range(0, len(y), n)
                 if len(y[a:a + n]) >= sr // 2]
        curve = [c for c in curve if c == c]
        if not curve:
            return None, None, []
        return float(np.median(curve)), med(y[:min(len(y), sr * 20)]), curve
    except Exception:
        return None, None, []


def chunk_text(gi):
    a, b = GROUPS[gi]
    parts = [x["text"] for x in script_data.flatten()
             if a <= x["scene"] <= b and x["id"] not in EXCLUDE
             and x["text"].strip()]          # 纯听镜头没有台词，不占 chunk 文本
    return " ".join(parts)


def text_snapshot():
    """当前各 chunk 的口播文本；用来判断 TTS 运行期间有没有改稿（v57）。"""
    return [chunk_text(gi) for gi in range(len(GROUPS))]


def changed_chunks(snapshot):
    """返回口播文本与启动时快照不同的 chunk 编号（画面字段改动不算）。"""
    return [gi for gi in range(len(GROUPS))
            if chunk_text(gi) != snapshot[gi]]


def apply_tempo(path):
    """统一语速：原始长段另存 *_raw.wav，再 atempo（不变调）。"""
    raw = path.with_name(path.stem + "_raw.wav")
    if raw.exists():
        # 静默 return 会留下「wav 是原速、raw 是旧稿」的错位（v20 实测踩过：
        # 手抖把旧 take 拷进 raw，重录后的 wav 没减速，音色还是上一版）。
        print(f"  WARN {raw.name} 已存在，跳过 atempo：只有确认它就是这一版才没事；"
              f"重录时先把 {path.name} 和 {raw.name} 都删掉", flush=True)
        return
    path.replace(raw)
    subprocess.run([ffmpeg(), "-y", "-hide_banner", "-loglevel", "error",
                    "-i", str(raw), "-filter:a", f"atempo={TEMPO}",
                    "-ar", "48000", "-ac", "1", str(path)], check=True)
    print(f"  tempo {TEMPO} 已应用（原始存 {raw.name}）", flush=True)


def ensure_48k(path, sr):
    """Qwen 原生 24kHz；后续 clean_audio 要求 48kHz，这里统一重采样（只改采样率）。"""
    if sr == 48000:
        return
    tmp = path.with_name(path.stem + "_resample.wav")
    subprocess.run([ffmpeg(), "-y", "-hide_banner", "-loglevel", "error",
                    "-i", str(path), "-ar", "48000", "-ac", "1", str(tmp)], check=True)
    tmp.replace(path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--part", type=int, default=0)
    # 默认 1 = 一次跑全部段。旧默认是 2，配合 --part 0 只跑偶数段：
    # 实测第一轮只出了 chunk_0 和 chunk_2，chunk_1 永远缺（v20 修）。
    ap.add_argument("--of", type=int, default=1)
    ap.add_argument("--probe", action="store_true",
                    help="只跑一段约 10 秒的测试，报告 RTF；超过 --max-rtf 退出 2")
    default_rtf = os.environ.get("VOX_MAX_RTF") or ("25" if BACKEND == "qwen" else "5")
    ap.add_argument("--max-rtf", type=float,
                    default=float(default_rtf),
                    help="生成耗时/音频时长 的上限倍率（Vox 默认 5；Qwen 本机实测约 15x，"
                         "默认 25；0=不限制；环境变量 VOX_MAX_RTF 可覆盖）")
    ap.add_argument("--stop-on-fail", action="store_true",
                    help="某段整段 f0 检查不合格就停（v46）。5 段以内不建议开："
                         "每停一次都要重载模型（约 1.5–2.5 分钟），往往比跑完再只补失败段更慢")
    ap.add_argument("--ignore-freeze", action="store_true",
                    help="忽略 out/script_freeze.json（v52；默认文本变化就拒绝加载模型）")
    a = ap.parse_args()
    texts_at_start = text_snapshot()
    try:
        from freeze_script import mismatches
        bad = mismatches()
    except Exception as e:
        bad = None
        print(f"[freeze] 跳过文本冻结检查：{e}", flush=True)
    if bad:
        if a.ignore_freeze:
            print("[freeze] WARN 口播与冻结锁不一致，--ignore-freeze 继续：", flush=True)
            for k, why in bad:
                print(f"  chunk_{k}: {why}", flush=True)
        else:
            print("[freeze] 口播文本与 out/script_freeze.json 不一致，先不加载模型：", flush=True)
            for k, why in bad:
                print(f"  chunk_{k}: {why}", flush=True)
            print("  确认是改稿：删掉受影响 chunk 的 wav/raw，重跑 freeze_script.py，再配。"
                  "只是没上锁/要强行配，用 --ignore-freeze。", flush=True)
            return 4
    elif bad is None:
        print("[freeze] 尚未上锁：TTS 前建议跑 `python freeze_script.py`（只改画面不受影响）。",
              flush=True)
    if BACKEND == "voxcpm":
        if not Path(PROMPT).exists():
            raise SystemExit(
                f"缺少音色参考 {PROMPT}：用 make_voice_ref.py 生成，或拷一份 4–8 秒、文本已知的音频到 audio/prompt_ref.wav")
        if not PROMPT_TEXT:
            raise SystemExit("缺少 PROMPT_TEXT：voice.json 没有 prompt_text，也没设环境变量")
    print(f"backend={BACKEND} voice={VOICE} tempo={TEMPO} seed={SEED}（{SEED_SRC}）", flush=True)
    ref_f0 = None
    if Path(PROMPT).exists():
        print(f"  prompt={PROMPT}\n  reference={REFERENCE}", flush=True)
        ref_f0, _ref20, _refc = f0_report(PROMPT)
        if ref_f0:
            print(f"  参考音 f0={ref_f0:.1f}Hz（写进 voice.json 的 preferred_seed 就是按它挑的）",
                  flush=True)

    if BACKEND == "qwen":
        from qwen_tts import Qwen3TTSModel
        qwen_model = qwen_model_path()
        print(f"  加载 Qwen3-TTS：{qwen_model}", flush=True)
        model = Qwen3TTSModel.from_pretrained(
            qwen_model, device_map="cuda:0", dtype=torch.bfloat16,
            attn_implementation=os.environ.get("QWEN_ATTN", "sdpa"))
        if hasattr(model, "get_supported_speakers"):
            try:
                print(f"  可用音色：{', '.join(model.get_supported_speakers() or [])}", flush=True)
            except Exception:
                pass
        cache = None
    else:
        from voxcpm import VoxCPM
        model = VoxCPM.from_pretrained(MODEL, load_denoiser=False, optimize=False, device="cuda")
        cache = model.tts_model.build_prompt_cache(
            prompt_text=PROMPT_TEXT, prompt_wav_path=PROMPT, reference_wav_path=REFERENCE)
    print("模型已加载", flush=True)

    if a.probe:
        t = time.time()
        torch.manual_seed(chunk_seed(0))
        if BACKEND == "qwen":
            w, sr = qwen_generate(model, PROBE_TEXT, 0)
        else:
            o, _, _ = model.tts_model.generate_with_prompt_cache(
                target_text=PROBE_TEXT, prompt_cache=cache,
                cfg_value=CFG, inference_timesteps=STEPS)
            w = o.detach().float().cpu().numpy().squeeze()
            sr = 48000
        dur = len(w) / sr
        gen = time.time() - t
        rtf = gen / max(dur, 1e-6)
        print(f"[probe] audio={dur:.2f}s gen={gen:.1f}s rtf={rtf:.1f}x"
              f"（干净环境约 1.2–2x；>5x 先查 CPU 抢占/占卡；越小越快）", flush=True)
        if a.max_rtf and rtf > a.max_rtf:
            print(f"RESULT: FAIL —— probe RTF {rtf:.1f}x > {a.max_rtf:.1f}x：生成速度异常。"
                  f"先查卡/进程（nvidia-smi、ps）、重启 WSL/干净进程后再跑；"
                  f"要放宽阈值用 --max-rtf {rtf * 1.2:.0f}，要关闭用 --max-rtf 0。", flush=True)
            return 2
        if rtf > 5.0:
            print(f"[warn] RTF {rtf:.1f}x 偏慢：正式段可能更慢；干净环境应约 1.2–2x", flush=True)
        print("RESULT: PASS —— probe 速度正常", flush=True)
        return 0

    done = []          # [(gi, 整段 f0)]：后段要跟"已经出来的段"比，而不是只跟参考音比
    for gi in range(len(GROUPS)):
        if gi % a.of != a.part:
            continue
        out = AUD / f"chunk_{gi}.wav"
        if out.exists():
            print("跳过", gi, flush=True)
            continue
        changed = [] if a.ignore_freeze else changed_chunks(texts_at_start)
        if changed:
            print("  << STOP：口播在 TTS 运行期间被改过（chunk "
                  + "、".join(str(x) for x in changed) + "）。"
                  "本次启动时读到的文本已经不是当前文件里的文本，继续跑会产出错稿；"
                  "先退出、改完并删掉受影响 chunk，再重跑 freeze_script.py。", flush=True)
            return 4
        text = chunk_text(gi)
        if BACKEND == "voxcpm" and len(text) > 300:
            print(f"  [warn] chunk {gi} 文本 {len(text)} 字 > 300：VoxCPM2 单段上限 "
                  f"max_len=2000，长上下文会变慢且有截断风险。"
                  f"清单片建议在 project_config.GROUPS 里改成一场景一段（v41）。", flush=True)
        t = time.time()
        torch.manual_seed(chunk_seed(gi))
        if BACKEND == "qwen":
            w, sr = qwen_generate(model, text, gi)
            # Qwen 有时把尾音正好收在最后一位；补 0.5s 静音，clean_audio 才能留出
            # 0.25s 段尾余量（check_audio_tails 要求末尾 100ms ≤ -45dB）。
            w = np.concatenate([w, np.zeros(int(0.5 * sr), dtype=w.dtype)])
        else:
            o, _, _ = model.tts_model.generate_with_prompt_cache(
                target_text=text, prompt_cache=cache,
                cfg_value=CFG, inference_timesteps=STEPS)
            w = o.detach().float().cpu().numpy().squeeze()
            sr = 48000
        sf.write(str(out), w, sr)
        dur = len(w) / sr
        ensure_48k(out, sr)
        gen = time.time() - t
        rtf = gen / max(dur, 1e-6)
        print(f"chunk {gi} chars={len(text)} dur={dur:.2f}s cps={len(text)/dur:.2f} "
              f"gen={gen:.0f}s rtf={rtf:.1f}x", flush=True)
        if abs(TEMPO - 1.0) > 1e-3:
            apply_tempo(out)
        if a.max_rtf and rtf > a.max_rtf:
            print(f"  << STOP：本段 RTF {rtf:.1f}x > {a.max_rtf:.1f}x（生成速度异常）。"
                  f"当前段已保留（含 atempo），不再继续下一段；修好环境后再跑。"
                  f"要放宽用 --max-rtf {rtf * 1.2:.0f}，关闭用 --max-rtf 0。", flush=True)
            return 2
        f0, f20, curve = f0_report(out)
        if f0:
            dev = (f0 - ref_f0) / ref_f0 if ref_f0 else 0.0
            drift = (max(curve) - min(curve)) if len(curve) > 1 else 0.0
            peer = float(np.median([v for _, v in done])) if done else None
            bad = []
            if ref_f0 and abs(dev) > 0.08:
                bad.append(f"音区（vs 参考 {dev:+.1%}）")
            if drift > 40.0:
                bad.append(f"段内漂移 {drift:.0f}Hz")
            elif drift > 25.0:
                print(f"  [warn] 段内 10s 窗极差 {drift:.1f}Hz（>25，未越 40Hz 红线）："
                      f"先记着，clean 后用 check_voice_drift 复核", flush=True)
            if peer is not None and abs(f0 - peer) > 12.0:
                bad.append(f"跟已出的段差 {f0 - peer:+.1f}Hz")
            print(f"  chunk {gi} 整段 f0={f0:.1f}Hz（前20s {f20:.1f}）"
                  f" 段内极差={drift:.1f}Hz  窗:{' '.join(f'{c:.0f}' for c in curve)}"
                  + (f"  参考 {ref_f0:.1f}（{dev:+.1%}）" if ref_f0 else ""), flush=True)
            if bad:
                seeds = ",".join(str(x) for x in (22, 20, 21, 23) if x != SEED)
                cmd = f"python regen_chunk2.py --chunks {gi} --seeds {seeds} --post"
                if peer is not None:
                    cmd += f" --target {peer:.0f}"
                print(f"  << FAIL：{'；'.join(bad)} → {cmd}", flush=True)
                if a.stop_on_fail:
                    print(f"  << STOP：本段不合格，后面还没生成的段不再烧（--stop-on-fail）。"
                          f" 先把 seed 候选一次跑齐，再 clean_audio 复核；"
                          f"要恢复连跑去掉该开关。", flush=True)
                    return 3
            else:
                print("  << ok", flush=True)
            done.append((gi, f0))
    return 0


if __name__ == "__main__":
    sys.exit(main())
