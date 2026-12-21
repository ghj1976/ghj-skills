# -*- coding: utf-8 -*-
"""连续长段口播 + 时间轴。

不按 beat 切音频。长段之间只留短空隙，画面/字幕边界来自
asr_times.json（由 align_asr.py 生成）。
"""
import json
import sys
from pathlib import Path

import numpy as np
import soundfile as sf

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
import script_data  # noqa: E402
import build_audio_utils as ba  # noqa: E402

AUD = BASE / "audio"
OUT = BASE / "out"
OUT.mkdir(exist_ok=True)
SR = 48000
LEAD = 0.35         # 开头留白（视频号第一秒就是生死线：1.0 时第一句要 1.08s 才开口）
CHUNK_GAP = 0.45    # 长段之间的空白：trim 两端各留 0.08s pad，0.65 实测成 0.68–0.78s，
                    # 会被 check_audio 的“最长停顿 ≤0.65s”判 FAIL；0.45 落到约 0.58s
TAIL = 2.2          # 结尾卡停留
try:                       # 项目可在 project_config.GROUPS 里自定义分段（本片 4 段）
    from project_config import GROUPS as _GROUPS
except ImportError:
    _GROUPS = None
GROUPS = _GROUPS or [(i, min(i + 1, len(script_data.SCENES) - 1))
                     for i in range(0, len(script_data.SCENES), 2)]   # 每段 2 个场景
try:
    from project_config import EXCLUDE
except ImportError:
    EXCLUDE = set()


def trim(y, sr, th=-45.0, pad=0.08):
    win = max(1, int(sr * 0.02))
    n = len(y) // win
    if n < 3:
        return y
    rms = np.sqrt(np.mean(y[:n * win].reshape(n, win) ** 2, 1) + 1e-12)
    db = 20 * np.log10(rms + 1e-12)
    idx = np.where(db > th)[0]
    if not len(idx):
        return y
    return y[max(0, int(idx[0] * win - pad * sr)):min(len(y), int((idx[-1] + 1) * win + pad * sr))]


def fallback_boundaries(y, sr, beats):
    """按字数比例估算、偏晚的边界；只在 ASR 结果缺失时使用。"""
    n = len(y)
    dur = n / sr
    total = sum(len(b["text"]) for b in beats)
    cum = 0
    times = [0.0]
    for b in beats[:-1]:
        cum += len(b["text"])
        t = cum / total * dur
        t = max(times[-1] + 0.4, min(dur - 0.2, t))
        times.append(t)
    times.append(dur)
    return times


def onsets_of(y, sr, quiet_db=-38.0, voiced_db=-36.0, sustain=4):
    """返回语音起点（20ms 窗，从静音跳过阈值且持续 100ms）。"""
    win = int(0.02 * sr)
    n = len(y) // win
    db = 20 * np.log10(np.sqrt(np.mean(y[:n * win].reshape(n, win) ** 2, 1)) + 1e-12)
    out = []
    for i in range(1, n - sustain):
        if db[i] > voiced_db and db[i - 1] <= quiet_db and (db[i:i + sustain] > voiced_db).all():
            out.append(i * 0.02)
    return out, db


def silence_spans(y, sr, th=-45.0, min_len=0.12):
    """全片静音段（起点, 终点）；只用来找“下一句开口前的停顿”。"""
    win = int(0.02 * sr)
    n = len(y) // win
    db = 20 * np.log10(np.sqrt(np.mean(y[:n * win].reshape(n, win) ** 2, 1)) + 1e-12)
    q = db < th
    spans, i = [], 0
    while i < n:
        if q[i]:
            j = i
            while j < n and q[j]:
                j += 1
            if (j - i) * 0.02 >= min_len:
                spans.append((i * 0.02, j * 0.02))
            i = j
        else:
            i += 1
    return spans


def snap_forward_to_pause(times, y, sr, max_ahead=1.0, min_gap=0.35):
    """whisper 的词起点常常偏早，切点会落进上一句的尾音里（“话没说完就切”）。

    规则：如果切点之后紧跟一段停顿（停顿结束在 1 秒内），就把切点放到停顿结束——
    也就是下一句真正开口的地方。只往后挪、不动已经落在开口上的切点。
    """
    spans = silence_spans(y, sr)
    out = list(times)
    for k in range(1, len(out) - 1):
        t = out[k]
        for a, b in spans:
            if t - 0.06 <= a < b and 0.0 < b - t <= max_ahead:
                out[k] = b + 0.03
                break
        out[k] = max(out[k], out[k - 1] + min_gap)
        if k + 1 < len(out):
            out[k] = min(out[k], times[k + 1] - 0.25)
    return out


def snap_to_onsets(times, y, sr, tol=0.55):
    """把每个切点吸附到最近的语音起点，避免“画面先跳、声音没到”。

    whisper 的词起点会有 ±0.3s 误差，长段之间还有空白；不吸附就会出现
    章节切点比开口早/晚 0.2–0.5s，观众感知为“卡一下”。
    """
    ons, _ = onsets_of(y, sr)
    out = list(times)
    for k in range(1, len(times) - 1):
        t = times[k]
        cand = [o for o in ons if abs(o - t) <= tol]
        if cand:
            out[k] = min(cand, key=lambda x: abs(x - t))
    for k in range(1, len(out)):
        out[k] = max(out[k], out[k - 1] + 0.4)
    return out



def snap_insert_point(y, sr, t, before=0.65, after=1.10):
    """纯听镜头插静音的位置要在**气口**上，不能按 ASR 的边界切。

    实测：ASR 给的 01_01 边界是 32.78s，可这一句的字一直念到 33.0s 才有一个
    50ms 的气口（−43dB）。直接在那儿插 4 秒静音，会把最后一个音节劈成两半。
    VoxCPM2 读长段时句号处的停顿只有 0.06–0.12s，`silence_spans` 的 −45dB/0.12s
    根本抓不到，所以这里直接用 10ms 包络找**搜索窗里最深的那个点**。
    """
    win = max(1, int(0.01 * sr))
    a = max(0, int((t - before) * sr))
    b = min(len(y), int((t + after) * sr))
    if b - a < win * 3:
        return t
    n = (b - a) // win
    seg = y[a:a + n * win].reshape(n, win)
    db = 20 * np.log10(np.sqrt((seg ** 2).mean(1)) + 1e-12)
    k = int(np.argmin(db))
    if db[k] > -30.0:                      # 窗里没有气口：宁可按原边界切
        return t
    # 取这个低谷的中心（连续低于 谷底+6dB 的那一段）
    thr = db[k] + 6.0
    lo = k
    while lo > 0 and db[lo - 1] < thr:
        lo -= 1
    hi = k
    while hi + 1 < n and db[hi + 1] < thr:
        hi += 1
    mid = (lo + hi) // 2
    return a / sr + (mid * win) / sr


def main():
    asr_path = AUD / "asr_times.json"
    asr = json.loads(asr_path.read_text(encoding="utf-8")) if asr_path.exists() else None

    pieces, offsets = [], []
    t = LEAD
    for gi in range(len(GROUPS)):
        y, sr = sf.read(str(AUD / f"chunk_{gi}.wav"), dtype="float32")
        if y.ndim > 1:
            y = y.mean(1)
        y = trim(y, sr)
        offsets.append(t)
        pieces.append(y)
        t += len(y) / sr + CHUNK_GAP
    total = t + TAIL

    n = int(total * SR)
    buf = np.zeros(n, dtype=np.float32)
    for y, off in zip(pieces, offsets):
        s = int(off * SR)
        buf[s:s + len(y)] += y
    buf *= 0.89 / (float(np.max(np.abs(buf))) or 1.0)

    beats = []
    for gi in range(len(GROUPS)):
        y = pieces[gi]
        dur = len(y) / SR
        bs = [b for b in script_data.flatten()
              if GROUPS[gi][0] <= b["scene"] <= GROUPS[gi][1] and b["id"] not in EXCLUDE
              and b["text"].strip()]
        if asr and str(gi) in asr:
            ts = asr[str(gi)]["times"]
        else:
            ts = fallback_boundaries(y, SR, bs)
        assert len(ts) == len(bs) + 1, (gi, len(ts), len(bs))
        for i, b in enumerate(bs):
            st, en = offsets[gi] + ts[i], offsets[gi] + ts[i + 1]
            beats.append({
                "id": b["id"], "scene": b["scene"], "text": b["text"], "sub": b["sub"],
                "big": b["big"], "layout": b["layout"], "accent": b["accent"],
                "eyebrow": b["eyebrow"], "img": b["img"],
                "note": b.get("note", ""), "clip": b.get("clip", ""),
                "extras": b.get("extras") or {},
                "start": round(st, 4), "end": round(en, 4), "duration": round(en - st, 4),
            })

    # 切点吸附到真实开口（在拼接好的 narration 上做，不含音乐）
    starts = [b["start"] for b in beats] + [round(total, 4)]
    snapped = snap_to_onsets(starts, buf, SR)
    snapped = snap_forward_to_pause(snapped, buf, SR)
    for i, b in enumerate(beats):
        b["start"] = round(snapped[i], 4)
        b["end"] = round(snapped[i + 1], 4)
        b["duration"] = round(b["end"] - b["start"], 4)

    # v41：长段首拍的第一句常是轻声起音，onsets_of() 会漏掉 chunk 起点，
    # snap_to_onsets + snap_forward_to_pause 就把它推到句内半秒后的气口，
    # 导致章节标题/字幕晚于第一句、上一拍白白多占 1 秒多（实测过 +1.65s）。
    # 长段起点是已知的真实开口，直接钉回去；否则这一拍的 cps 会虚高，
    # check_audio 却因为“晚到的开口也算开口”而放过。
    for gi, off in enumerate(offsets):
        scene0 = GROUPS[gi][0]
        first = next((b for b in beats if b["scene"] == scene0), None)
        if first is None:
            continue
        if gi > 0:
            prev = next((b for b in reversed(beats) if b["end"] <= first["start"] + 1e-6), None)
            if prev is not None:
                prev["end"] = round(off, 4)
                prev["duration"] = round(prev["end"] - prev["start"], 4)
        first["start"] = round(off, 4)
        first["duration"] = round(first["end"] - first["start"], 4)

    # ------------------------------------------------ 纯听镜头：插入静音 + 原声
    # 为什么在"对齐之后"插：narration 的拍点已经按 ASR 定死了，这时把一段静音
    # 塞进 buffer、再把后面所有时间整体后移，切点一个都不用重算。
    order = [b for b in script_data.flatten() if b["id"] not in EXCLUDE]
    holds, sound_events, after_hold, hold_end = [], [], {}, {}
    for i, ob in enumerate(order):
        ex = ob.get("extras") or {}
        if ex.get("under"):
            sound_events.append({"kind": "under", "beat": ob["id"], **ex["under"]})
        if not ob.get("hold"):
            continue
        # 锚点 = 时间轴上紧挨在前面的那一拍。**连着的两个纯听镜头也要接上**：
        # 01_02 / 01_03 是一段 7.5 秒连续原声被切成两拍（大字换一次），
        # 若按"上一个有台词的拍"去锚定，两段都会落在同一个时刻，第二段把第一段盖掉。
        anchor, prev = None, None
        if i == 0:
            T = 0.0                     # 开场第一拍就是纯听：从 0 开始响
        else:
            prev = order[i - 1]
            if prev.get("hold"):
                T = float(hold_end[prev["id"]])
            else:
                anchor = next((x for x in beats if x["id"] == prev["id"]), None)
                if anchor is None:
                    raise SystemExit(f"纯听镜头 {ob['id']} 的锚点 {prev['id']} 不在时间轴里")
                T = float(anchor["end"])
        nxt = next((order[j] for j in range(i + 1, len(order))
                    if order[j]["text"].strip()), None)
        if nxt is not None:
            after_hold[nxt["id"]] = T + float(ob["hold"])
        hold = float(ob["hold"])
        if i == 0:
            P = 0.0
        elif prev.get("hold"):
            # 连着两个纯听镜头（01_02 / 01_03 是一段 7.5s 连续原声）：第二段必须
            # 从第一段结束处**紧接着**开始，再去"找气口"会找到前一段插入的静音里。
            P = T
        else:
            P = snap_insert_point(buf, SR, T)   # 真正的"上一句播完"点
        buf = np.insert(buf, int(round(P * SR)),
                        np.zeros(int(round(hold * SR)), dtype=np.float32))
        d = hold + (P - T)                    # 拍点要一起挪到 P+hold
        for x in beats:
            if x["start"] >= T - 1e-6:
                x["start"] = round(x["start"] + d, 4)
                x["end"] = round(x["end"] + d, 4)
        if anchor is not None:
            anchor["end"] = round(P, 4)
            anchor["duration"] = round(anchor["end"] - anchor["start"], 4)
        T = P
        seg = ex.get("seg")
        sound_events.append({"kind": "hold", "beat": ob["id"], "start": T,
                             "seg": seg, "level": ex.get("level", -6),
                             "fade": ex.get("fade_out", 0.25),
                             "dur": hold})
        hold_end[ob["id"]] = T + hold
        print(f"  纯听 {ob['id']}: {T:6.2f}s + {hold:.1f}s 原声 {seg[0]:.1f}-{seg[1]:.1f}s",
              flush=True)

    # 纯听拍本身进时间轴（render 用 layout=listen 画它），插在锚点后面
    for ob in order:
        if not ob.get("hold"):
            continue
        ev = next(e for e in sound_events
                  if e["kind"] == "hold" and e["beat"] == ob["id"])
        beats.append({
            "id": ob["id"], "scene": ob["scene"], "text": "", "sub": "",
            "big": ob["big"], "layout": ob["layout"], "accent": ob["accent"],
            "eyebrow": ob["eyebrow"], "img": ob["img"], "note": ob.get("note", ""),
            "clip": ob.get("clip", ""), "extras": ob.get("extras") or {},
            "start": round(ev["start"], 4), "end": round(ev["start"] + ev["dur"], 4),
            "duration": round(ev["dur"], 4),
        })
    beats.sort(key=lambda x: x["start"])

    # 旁白结束 = 最后一拍的结束（末拍通常是纯听镜头，它的 3.5s 要完整拿到），
    # 结尾卡排在它后面。用 `len(buf)-TAIL` 算会让末拍被结尾卡截掉一半：
    # 实测 3.5s 的「声音还在」只剩 1.69s，示波器扫到一半就硬切。
    # v52：末拍不是纯听时，ASR 的最后一句结束时间往往早于带 TAIL 的 total。
    # 若仍把 total 当末拍结束，末章会把结尾卡空白一起圈进去，check_voice_drift
    # 的 10s 窗会量到 338Hz 的伪漂移，逼出一轮 10 分钟的候选返工。把末拍/末章
    # 收在真实旁白结束处；纯听末拍要保留自己的 hold，所以跳过。
    if beats and beats[-1].get("layout") != "listen":
        last_asr = (asr or {}).get(str(len(GROUPS) - 1))
        if last_asr:
            real_end = offsets[-1] + float(last_asr["times"][-1])
            if real_end < float(beats[-1]["end"]):
                beats[-1]["end"] = round(real_end, 4)
                beats[-1]["duration"] = round(
                    beats[-1]["end"] - beats[-1]["start"], 4)
    t = round(float(beats[-1]["end"]), 4)
    total = max(len(buf) / SR, t + TAIL)
    need = int(round(total * SR))
    if len(buf) < need:
        buf = np.pad(buf, (0, need - len(buf)))
    # narration.wav 必须**在插入静音之后**才写：写早了，mix 读到的是没有留白的版本，
    # 纯听段里人声还在念（实测录到的就是"4 秒静音没生效、机器声压着旁白"）。
    sf.write(str(OUT / "narration.wav"), buf, SR, subtype="PCM_16")

    # 章节第一拍吸附到真正的开口：check_audio 要求「章节切点 = 第一句开口 ±0.15s」，
    # 实测三个章节的首拍比真实开口早 0.24s（ASR 边界偏早，落在前一句的尾音后面）。
    # 只动**章节首拍**——其它拍点交给 check_cuts 把关，别一次全挪乱。
    ons, _ = onsets_of(buf, SR, quiet_db=-35.0, voiced_db=-35.0, sustain=5)
    first_of = {}
    for i, b in enumerate(beats):
        first_of.setdefault(b["scene"], i)
    for si, i in first_of.items():
        b = beats[i]
        if si == 0 or i == 0 or b["layout"] == "listen":
            continue
        cand = [o for o in ons if abs(o - b["start"]) <= 0.45]
        if not cand:
            continue
        ts = round(min(cand, key=lambda x: abs(x - b["start"])), 4)
        if abs(ts - b["start"]) < 0.06:
            continue
        pv = beats[i - 1]
        pv["end"] = ts
        pv["duration"] = round(pv["end"] - pv["start"], 4)
        b["start"] = ts
        b["duration"] = round(b["end"] - b["start"], 4)
        print(f"  章首吸附 {b['id']} -> {ts:.2f}s", flush=True)

    scenes = []
    for si, sc in enumerate(script_data.SCENES):
        sb = [x for x in beats if x["scene"] == si]
        if not sb:
            continue
        scenes.append({
            "index": si, "id": sc["id"], "label": sc["label"], "kind": sc["kind"],
            "start": round(sb[0]["start"] - 0.25, 4), "end": round(sb[-1]["end"] + 0.25, 4),
        })
    scenes[0]["start"] = 0.0
    for i in range(1, len(scenes)):
        # 章节边界落在“新章节第一句的开口”，不是两段中间：长段之间还有 0.65s 空白，
        # 取中点会让进度条/章节标签在开口前 0.3–0.4s 就跳（check_audio 会判偏差过大）。
        cut = scenes[i]["start"] + 0.25
        scenes[i - 1]["end"] = round(cut, 4)
        scenes[i]["start"] = round(cut, 4)
    # 末章只算到「旁白结束」：`total = speech_end + TAIL`，TAIL 那 2.2 秒已经在放结尾卡了。
    # 把 TAIL 算给最后一个 beat 的后果是末章显示 41s，`check_structure` 判「一章塞了两件事」
    # （实测 39s 的末章被顶到 41s，直接 FAIL）；顺带让收尾那段片段从 0.56× 回到 0.77×，
    # 不再像慢漂。
    scenes[-1]["end"] = round(t, 4)
    if beats:
        beats[-1]["end"] = round(t, 4)
        beats[-1]["duration"] = round(beats[-1]["end"] - beats[-1]["start"], 4)

    # 口播底下的原声要等拍点全部定稿后才落位
    for ev in sound_events:
        if ev["kind"] == "under":
            b = next(x for x in beats if x["id"] == ev["beat"])
            ev["start"] = float(after_hold.get(ev["beat"], b["start"]))
            ev["dur"] = ev["seg"][1] - ev["seg"][0]
    room_events = [e for e in sound_events if e.get("start") is not None]
    duck = [(e["start"], e["dur"]) for e in room_events]

    tl = {"sr": SR, "duration": round(total, 4), "speech_end": round(t, 4),
          "beats": beats, "scenes": scenes,
          "sound": [{"start": round(e["start"], 4),
                     "dur": round(e["seg"][1] - e["seg"][0], 4),
                     "seg": e["seg"], "level": e.get("level"),
                     "kind": e["kind"]} for e in room_events]}
    ba.music(tl["duration"])
    ba.sfx_track(tl)
    ba.duck_music(duck, tl["duration"])
    # 没有原声的片子（只有配图、没有原片）不能调 room()：它一进来就 read assets/room.wav，
    # 没这个文件直接 LibsndfileError（v25 是"必有原声"的写法）。
    if room_events:
        ba.room(room_events, tl["duration"])
    ba.mix(has_room=bool(room_events))
    ba.write_srt(tl)
    ba.write_script(tl)
    (OUT / "timeline.json").write_text(json.dumps(tl, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"duration": tl["duration"], "beats": len(beats), "scenes": len(scenes)},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
