# -*- coding: utf-8 -*-
"""门禁脚本共用的一份工具：读脚本/时间轴、字与语速、f0、MFCC、电平、统一收尾。

为什么要有它：14 个门禁 `check_*.py` 原来各抄了同一段代码——读 `script_data` 有两种写法、
pyin 取 f0 散在 5 个文件、MFCC 余弦 2 份、20ms 电平 3 份、静音区段 3 份、
「改完拍边界再把场景边界同步回去」2 份。抄的时候都没错，**改口径的时候就出事**：
v34 把「量前 20 秒」改成「量整段」，四个脚本改了三个，剩下那个是靠观众说「后面变尖了」
才补上的。口径收在一处，改一次就全改。

约定：
  · numpy / soundfile / librosa 一律在函数里 import。`check_title.py`、`check_plain.py`
    不该为了一个 RESULT 行去付几秒的 librosa 导入时间，也不该被它的 warnings 弄脏输出。
  · 输出文案不在这里「优化」——每个门禁的 RESULT 行由调用方给出格式，
    这里只负责按原顺序打印 `[warn] / [FAIL]` 并返回退出码。
"""
import importlib.util
import json
import re
import sys
from pathlib import Path


# ---------------------------------------------------------------- 读项目文件
def load_script(project="."):
    """exec `<project>/script_data.py`，返回 module。

    `project` 也可以是某个 .py 的路径（`--script out/v1/script_data_v1.py` 那种回归用法）。
    原来的两种写法合并成这一份：
      · `import script_data`（靠 sys.path，check_structure / check_voice / joint / drift）
      · `importlib.spec_from_file_location`（靠 --script，check_flow / check_hooks / check_plain）
    失败时给一句能照着做的话，而不是 `ModuleNotFoundError: No module named 'script_data'`。
    """
    p = Path(project)
    if p.suffix != ".py":
        p = p / "script_data.py"
    if not p.exists():
        raise SystemExit(f"没有 {p}：在项目目录里跑（脚本和 script_data.py 要在同一个目录）")
    d = str(p.resolve().parent)
    if d not in sys.path:              # script_data 自己也会 import project_config
        sys.path.insert(0, d)
    spec = importlib.util.spec_from_file_location("script_data", str(p))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    sys.modules.setdefault("script_data", mod)
    return mod


def load_timeline(path, required=True):
    """读 `out/timeline.json`；required=False 时不存在返回 None（老项目还没对齐）。

    不存在时报错信息沿用 check_pauses 的那句——它最常被人在这一步撞上。
    """
    p = Path(path)
    if not p.exists():
        if not required:
            return None
        raise SystemExit(f"没有 {p}：先跑 build_audio_cont.py（或 mock_timeline.py）")
    return json.loads(p.read_text(encoding="utf-8"))


def timeline_beats(tl):
    """timeline 里的 beat 列表（每个含 id / scene / start / end / text / layout…）。"""
    return tl["beats"]


def load_wav(path):
    """读成单声道 float32：`(y, sr)`。多声道取平均（和三个音色门禁原来的口径一致）。"""
    import soundfile as sf

    y, sr = sf.read(str(path), dtype="float32")
    if y.ndim > 1:
        y = y.mean(1)
    return y, sr


def project_exclude():
    """项目里 `project_config.EXCLUDE` 的默认值（空集）。

    `project_config.py` 已经是唯一来源，这里只把「没这个文件怎么办」收成一处，
    不在每个脚本里重写一遍 try/except。注意：本函数要在项目目录（sys.path 里有
    project_config）时调用。
    """
    try:
        from project_config import EXCLUDE
    except ImportError:
        return set()
    return set(EXCLUDE or ())


# ---------------------------------------------------------------- 字 / 语速
DIG = "零一二三四五六七八九"


def num_cn(s):
    """阿拉伯数字转中文读法；小数按“点”读。

    v21：补 万 / 亿 两个量级。旧版只到 9999，写“12000 吨”直接把 n//1000=12 塞进
    DIG 里 → IndexError（实测本轮 `align_asr2.py` 一启动就崩在 chunk 0 的 beat 上）。
    两侧（原文、转写）都走同一个函数，所以只要转换一致，「一万二千」和「两千」
    这种读法差异最多差一个字，不影响首字匹配。
    """
    if "." in s:
        a, b = s.split(".", 1)
        return num_cn(a) + "点" + "".join(DIG[int(c)] for c in b)
    n = int(s)
    if n == 0:
        return DIG[0]
    for base, name in ((10 ** 8, "亿"), (10 ** 4, "万")):
        if n >= base:
            hi, lo = divmod(n, base)
            out = num_cn(str(hi)) + name
            if lo:
                out += ("零" if lo < base // 10 else "") + num_cn(str(lo))
            return out
    if n < 10:
        return DIG[n]
    if n < 20:
        return "十" + (DIG[n % 10] if n % 10 else "")
    if n < 100:
        return DIG[n // 10] + "十" + (DIG[n % 10] if n % 10 else "")
    if n < 1000:
        out = DIG[n // 100] + "百"
        r = n % 100
        if r:
            out += ("零" if r < 10 else "") + num_cn(str(r))
        return out
    out = DIG[n // 1000] + "千"
    r = n % 1000
    if r:
        out += ("零" if r < 100 else "") + num_cn(str(r))
    return out


def speak_units(t):
    """这句话要念几个字：汉字 1 字、数字按中文读法、英文词按 2 字。

    "3525 万" 念 6 个字，不是 0 个；一个英文词念 2–3 个音节，按 2 算。
    只数汉字会让满是数字的经济类片子算出 3.1 字/秒，把四个镜头全冤枉成"图赖着"。
    """
    t = re.sub(r"\d+(?:\.\d+)?", lambda m: num_cn(m.group(0)), t)
    t = re.sub(r"[\s，。、；：？！「」（）—…·\-\"']", "", t)
    n = len(re.findall(r"[\u4e00-\u9fa5]", t))
    n += 2 * len(re.findall(r"[A-Za-z]+", t))
    return max(1, n)


# ---------------------------------------------------------------- f0（基频）
def f0_median(path, sec=20):
    """前 sec 秒的基频中位数：`(f0, 时长)`。

    **保留只为兼容**：v34 起判据改用整段（见 f0_whole / f0_windows）。
    「前 20 秒」会系统性地藏住段内漂移——本片 chunk_3 前 20 秒 242.8Hz（在带内），
    整段 271.0Hz，两个门禁当时都 PASS，观众听到的却是"后面变尖了"。
    """
    y, sr = load_wav(path)
    return f0_first(y, sr, sec), len(y) / sr


def f0_first(y, sr, sec=20.0):
    """波形前 sec 秒的基频中位数（pyin，60–400Hz）。"""
    import librosa
    import numpy as np

    f = librosa.pyin(y[:min(len(y), int(sr * sec))], fmin=60, fmax=400, sr=sr,
                     frame_length=2048)[0]
    f = f[~np.isnan(f)]
    return float(np.median(f)) if len(f) else float("nan")


def f0_windows(y, sr, win=10.0, min_tail=0.5):
    """整段 f0 = 每 win 秒窗逐段取中位、再取中位；同时返回逐窗曲线。

    逐窗量而不是整段一次 pyin：整段一次更容易被长停顿/低能量段带偏，也慢。
    min_tail 是"尾巴不足多少秒就丢掉"——各处在 0.5s（check_voice_drift / regen_chunk2）
    和 1.0s（check_voice / check_voice_joint）之间有过分歧，保留成参数，别悄悄改读数。
    """
    import librosa
    import numpy as np

    n = max(1, int(win * sr))
    vals = []
    for a in range(0, len(y), n):
        seg = y[a:a + n]
        if len(seg) < min_tail * sr:
            continue
        f = librosa.pyin(seg, fmin=60, fmax=400, sr=sr, frame_length=2048)[0]
        f = f[~np.isnan(f)]
        if len(f):
            vals.append(float(np.median(f)))
    if not vals:
        return float("nan"), []
    return float(np.median(vals)), vals


def f0_whole(path, win=10.0, min_tail=1.0):
    """`f0_windows` 的读文件版：`(整段中位, 逐窗曲线)`。"""
    y, sr = load_wav(path)
    return f0_windows(y, sr, win, min_tail)


# ---------------------------------------------------------------- 音色（LTAS / MFCC）
def ltas(y, sr):
    """长时平均频谱：80–7500Hz、1/3 倍频程分箱、归一化。"""
    import librosa
    import numpy as np

    S = np.abs(librosa.stft(y, n_fft=2048, hop_length=512)) ** 2
    freqs = librosa.fft_frequencies(sr=sr, n_fft=2048)
    m = (freqs >= 80) & (freqs <= 7500)
    spec = S[m].mean(1)
    spec = spec / (spec.sum() + 1e-12)
    bins = np.floor(np.log2(freqs[m]) * 3).astype(int)
    out = np.array([spec[bins == b].mean() for b in np.unique(bins)])
    return out / out.sum()


def corr(a, b):
    """两条频谱的对数相关（音色相似度，check_voice 用）。"""
    import numpy as np

    n = min(len(a), len(b))
    return float(np.corrcoef(np.log(a[:n] + 1e-12), np.log(b[:n] + 1e-12))[0, 1])


def mfcc_emb(path):
    """20 维 MFCC 的均值 / 标准差 / delta 标准差（与参考音整体比，check_voice 用）。"""
    import librosa
    import numpy as np

    y, sr = load_wav(path)
    y = librosa.resample(y.astype("float32"), orig_sr=sr, target_sr=16000)
    m = librosa.feature.mfcc(y=y, sr=16000, n_mfcc=20)
    return np.concatenate([m.mean(1), m.std(1), librosa.feature.delta(m).std(1)])


def mfcc_emb_audio(y, sr):
    """同样的 20 维 MFCC，但**不带 delta**（接缝余弦用，check_voice_joint / regen_chunk2）。

    为什么和 mfcc_emb 不合并：接缝只取 2.5s 窗口，delta 在这么短的片段上放大抖动，
    同一交界实测会在门槛上抖（0.963~0.978）；两个口径都是标定过的，合并就等于改判据。
    """
    import librosa
    import numpy as np

    y = librosa.resample(y.astype("float32"), orig_sr=sr, target_sr=16000)
    m = librosa.feature.mfcc(y=y, sr=16000, n_mfcc=20)
    return np.concatenate([m.mean(1), m.std(1)])


def cos(a, b):
    """两个嵌入向量的余弦相似度（说话人相似度）。"""
    import numpy as np

    a = a - a.mean()
    b = b - b.mean()
    return float(a @ b / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-12))


# ---------------------------------------------------------------- 电平 / 静音
def db_track(y, sr, win=0.02):
    """20ms 窗 RMS 电平（dB 数组）。

    窗数用整数窗算（`len(y)//w`）：原来 check_audio 用 `len(y)//WIN`，
    check_cuts / fix_sync 用 `int(len(y)/sr/win)`，同一份文件偶尔差一窗，
    切点位置就跟着差 0.02s。
    """
    import numpy as np

    w = int(sr * win)
    n = len(y) // w
    db = 20 * np.log10(np.sqrt(np.mean(y[:n * w].reshape(n, w) ** 2, 1)) + 1e-12)
    return db


def _silence_frames(db, thresh, min_len, win, lo, hi):
    """返回静音区段的**帧下标** [(i, j)]；lo/hi 也是帧下标（hi=None 到结尾）。"""
    hi = len(db) if hi is None else hi
    q = db < thresh
    out, i = [], lo
    while i < hi:
        if q[i]:
            j = i
            while j < hi and q[j]:
                j += 1
            if (j - i) * win >= min_len:
                out.append((i, j))
            i = j
        else:
            i += 1
    return out


def silence_runs(db, thresh=-45.0, min_len=0.12, win=0.02, lo=0, hi=None):
    """静音区段 `[(起秒, 长秒)]`。

    起是**相对 lo** 的秒数（check_pauses 要拿它算「这一拍里第几秒」，
    check_audio 传 lo=0 就是绝对时间）。min_len 是"短于它就不算一段"的秒数，
    0 表示不过滤（check_pauses 只看缝有多长，不看有没有到 0.12s）。
    """
    return [((i - lo) * win, (j - i) * win)
            for i, j in _silence_frames(db, thresh, min_len, win, lo, hi)]


def silence_gaps(db, win=0.02, quiet_db=-45.0, min_len=0.10):
    """静音区段 `(起, 止, 长)`（秒）。check_cuts 用它按长度区分句间/词间停顿。"""
    return [(i * win, j * win, (j - i) * win)
            for i, j in _silence_frames(db, quiet_db, min_len, win, 0, None)]


def silence_ends(db, win=0.02, quiet_db=-45.0, min_len=0.10):
    """静音段结束的时刻（= 真正的开口，秒）。末尾那段不算——它后面没有开口。"""
    return [round(j * win, 3)
            for i, j in _silence_frames(db, quiet_db, min_len, win, 0, None)
            if j < len(db)]


# ---------------------------------------------------------------- timeline 写回
def sync_scenes(tl):
    """拍边界挪过之后，场景边界跟着走（v35 补）。

    实测踩到的坑：`fix_sync.py` 把 `01_00` 从 22.27 挪到 21.08（真实开口），
    但 `scenes[1].start` 还停在 22.27——`check_audio` 拿"场景起点"比"实际开口"，
    报 PASS（22.27 vs 22.24，差 0.03），而章节标签/黑场其实比第一拍晚 1.19 秒，
    正好落在句子中间。凡是按拍改时间（`fix_sync` / `check_cuts --fix` / `fix_cps`），
    写完 timeline 之前都要调一次它。
    """
    by = {}
    for b in tl.get("beats", []):
        by.setdefault(b.get("scene"), []).append(b)
    for s in tl.get("scenes", []):
        bl = by.get(s.get("index"))
        if not bl:
            continue
        s["start"] = round(bl[0]["start"], 4)
        s["end"] = round(bl[-1]["end"], 4)
    return tl


def save_timeline(tl, path):
    """同步场景边界后写回 timeline.json，并尽量重写 subtitles.srt / 解说稿.md。"""
    sync_scenes(tl)
    Path(path).write_text(json.dumps(tl, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        import build_audio_utils as ba
        ba.write_srt(tl)
        ba.write_script(tl)
        print("  已写回 subtitles.srt / 解说稿.md")
    except Exception as e:                      # noqa: BLE001
        print(f"  [warn] srt/解说稿 没重写：{e}")


# ---------------------------------------------------------------- 统一收尾
def report(fails=(), warns=(), *, ok=None, order="wf",
           fail_lead="", pass_lead="", fail_fmt="FAIL", pass_fmt="PASS",
           warn_prefix="[warn] ", fail_prefix="[FAIL] "):
    """打印门禁的 `[warn] / [FAIL]` 行与最后一行 RESULT，返回退出码。

    每个脚本的固定文案都在调用处给出，所以这里只统一三件事：
      1. 顺序（`order="wf"` 先提醒后失败；`"fw"` 反过来——check_pauses 原来就是这样）；
      2. 三个现有 RESULT 格式（`PASS` / `FAIL(n 项)` / `PASS（n 条提醒）`）；
      3. 退出码（有 FAIL 就 1）。
    `{f}` / `{w}` 分别是失败项数、提醒项数。`ok=` 给「自己逐条打印 FAIL、只借这里收尾」
    的脚本用（check_audio）；不传就按 `not fails` 判。
    """
    fails, warns = list(fails), list(warns)
    pairs = [(warn_prefix, m) for m in warns] + [(fail_prefix, m) for m in fails]
    if order == "fw":
        pairs = [(fail_prefix, m) for m in fails] + [(warn_prefix, m) for m in warns]
    for prefix, msg in pairs:
        print(prefix + msg)
    good = (not fails) if ok is None else bool(ok)
    if good:
        print(pass_lead + "RESULT: " + pass_fmt.format(f=len(fails), w=len(warns)))
        return 0
    print(fail_lead + "RESULT: " + fail_fmt.format(f=len(fails), w=len(warns)))
    return 1


def exit_code(ok):
    """PASS → 0 / FAIL → 1。给 RESULT 行不是标准格式的脚本（check_title / check_sync）用。"""
    return 0 if ok else 1
