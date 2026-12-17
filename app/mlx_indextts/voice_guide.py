"""Audio-driven prosody. Store measured features, never mix in the guide voice."""
from __future__ import annotations

from difflib import SequenceMatcher
from threading import Lock
import math

import numpy as np
import soundfile as sf

from mlx_indextts.alignment import Recognizer, envelope, profile
from mlx_indextts.audio import load_reference_audio
from mlx_indextts.intonation import voiced_region

_ANALYSIS = Lock()


def trace(x, sr):
    """Raw samples of the dominant voiced interval and robust editable knots."""
    from parselmouth import Sound
    from scipy.ndimage import gaussian_filter1d, median_filter

    if len(x) < sr*.055 or np.max(np.abs(x)) < .0001:
        return {}
    f = Sound(x, sr).to_pitch(time_step=.005, pitch_floor=68, pitch_ceiling=760)
    hz = f.selected_array["frequency"]
    valid = np.flatnonzero(hz > 0)
    if len(valid) < 4:
        return {}
    ix = valid[voiced_region(f.xs()[valid], hz[valid])]
    if len(ix) < 4:
        return {}
    times = f.xs()[ix]
    raw = hz[ix]
    # Store the measured F0 separately from the smoothed approximation.
    stride = max(1, math.ceil((len(ix)-1)/96))
    track = [[round(times[j]*1000), round(float(raw[j]), 1)]
             for j in [*range(0, len(ix)-1, stride), len(ix)-1]]
    st = 12*np.log2(raw)
    clean = median_filter(st, size=3, mode="nearest")
    clean = gaussian_filter1d(clean, 1.55, mode="nearest")
    start = float(2**(clean[0]/12))
    y = np.clip(clean-clean[0], -9, 9)
    u = np.rint(100*(times-times[0])/(times[-1]-times[0])).astype(int)
    # Preserve turning points, then keep significant nonlinear movement.
    keep = [0, len(ix)-1]
    for _ in range(min(8, len(ix)//5)):
        residual = np.abs(y-np.interp(u, u[keep], y[keep]))
        residual[np.min(np.abs(u[:,None]-u[keep]), axis=1) < 5] = 0
        j = int(np.argmax(residual))
        if residual[j] < .48:
            break
        keep.append(j)
        keep.sort()
    points = [[int(u[j]), round(float(y[j]), 2)] for j in keep]
    return dict(track=track, points=points, startHz=round(start, 2),
                centerHz=round(float(np.median(raw)), 2))


def measured(audio, rate, heard, cuts, power):
    rows = []
    for i, name in enumerate(heard):
        a, b = cuts[2*i:2*i+2]
        piece = audio[round(a*rate/1000):round(b*rate/1000)]
        gap = cuts[2*i+2]-b if i+1 < len(heard) else 0
        rows.append(dict(word=name, ms=b-a, gap=gap, db=round(float(power[i]), 1),
                         **trace(piece, rate)))
    return rows


def read_audio(path):
    """Recognize the actual recording without forcing the desired script."""
    with _ANALYSIS:
        x, sr = load_reference_audio(str(path), seconds=121)
        if len(x) > sr*120:
            raise ValueError("示范音频请控制在 120 秒内，可分段套用。")
        if len(x) < sr*.12 or not np.isfinite(x).all() or np.max(np.abs(x)) < .0001:
            raise ValueError("没有检测到清晰发音，请重新录制。")
        try:
            heard, at, _ = Recognizer().recognize(x, sr)
        except Exception as exc:
            raise ValueError("本地 SenseVoice 识别失败，请检查语音模型。") from exc
        if not heard:
            raise ValueError("无法从录音识别字词，请靠近麦克风清晰朗读。")
        cuts, _, power = profile(envelope(x, sr), round(len(x)*1000/sr), at)
        return measured(x, sr, heard, cuts, power)


def transcript(rows):
    text = ""
    for i, row in enumerate(rows):
        word = row["word"]
        if i and word.isascii() and text[-1:].isascii() and text[-1:].isalpha():
            text += " "
        text += word + ("。" if row["gap"] >= 460 else "，" if row["gap"] >= 210 else "")
    return text


def match(rows, units, lo=0, hi=None, origin="audio"):
    """Keep only aligned words. A missing or repeated word must not shift the rest."""
    hi = len(units) if hi is None else hi
    def norm(word):
        return word.casefold().translate(str.maketrans("0123456789", "零一二三四五六七八九"))
    a = [norm(u) for u in units[lo:hi]]
    b = [norm(r["word"]) for r in rows]
    mapping = [-1]*len(units)
    for i, j, n in SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks():
        for k in range(n):
            mapping[lo+i+k] = j+k
    return dict(rows=rows, mapping=mapping, origin=origin)


def reliable(guide, lo, hi):
    matched = sum(i >= 0 for i in guide["mapping"][lo:hi])
    return matched >= .7*max(hi-lo, len(guide["rows"]))


def checked_guide(data, units):
    """Validate client-side draft data before publishing a measurement overlay."""
    from mlx_indextts.intonation import validate_points
    error = "参考曲线数据无效，请重新分析示范录音。"
    def number(n, lo, hi):
        return type(n) in (float, int) and lo <= n <= hi
    if not isinstance(data, dict) or data.get("origin") not in ("audio", "reference"):
        raise ValueError(error)
    rows, mapping = data.get("rows"), data.get("mapping")
    if (not isinstance(rows, list) or not 1 <= len(rows) <= 2400 or
            not isinstance(mapping, list) or len(mapping) != len(units) or
            any(type(m) is not int or not -1 <= m < len(rows) for m in mapping)):
        raise ValueError(error)
    out = []
    for row in rows:
        if (not isinstance(row, dict) or not isinstance(row.get("word"), str)
                or not 1 <= len(row["word"]) <= 200 or not number(row.get("ms"), 1, 120000)
                or not number(row.get("gap"), 0, 120000) or not number(row.get("db"), -180, 180)):
            raise ValueError(error)
        r = {k:row[k] for k in ("word", "ms", "gap", "db")}
        if "track" in row:
            track = row["track"]
            if (not isinstance(track, list) or not 2 <= len(track) <= 98
                    or not number(row.get("startHz"), 50, 800) or not number(row.get("centerHz"), 50, 800)):
                raise ValueError(error)
            last = -1
            for pair in track:
                if (not isinstance(pair, list) or len(pair) != 2 or not number(pair[0], 0, r["ms"]+1)
                        or pair[0] <= last or not number(pair[1], 50, 800)):
                    raise ValueError(error)
                last = pair[0]
            r.update(track=track, points=validate_points(row.get("points")),
                     startHz=row["startHz"], centerHz=row["centerHz"])
        out.append(r)
    return dict(rows=out, mapping=mapping, origin=data["origin"])


def target_data(doc, audio, rate, folder, lo, hi):
    """Analyze the original or local take, independently of previously applied effects."""
    details, centers, levels = {}, [], {}
    for i in range(lo, hi):
        k = 2*i+1
        a, b = doc["cuts"][k-1:k+1]
        x, sr = audio[round(a*rate/1000):round(b*rate/1000)], rate
        take = doc["expressions"].get(str(k), {}).get("take")
        if take:
            path = folder/"takes"/take/f"{k}.wav"
            if path.is_file() and path.resolve().is_relative_to(folder.resolve()):
                x, sr = sf.read(path, dtype="float32", always_2d=True)
                x = x.mean(axis=1)
        if len(x):
            levels[i] = float(np.percentile(envelope(x, sr), 78))
        detail = trace(x, sr)
        if detail:
            details[i] = detail
            centers.append(detail["centerHz"])
    if not centers or not levels:
        return {}, {}, 0
    mid = np.median(list(levels.values()))
    return details, {i:v-mid for i,v in levels.items()}, float(np.median(centers))


def _guided_length(duration, desired, target):
    """Keep timing corrections proportional to the usable voiced material."""
    if not target:
        # Avoid looping a hiss or a plosive to fill a long guide vowel.
        return duration
    span = max(1, target["track"][-1][0]-target["track"][0][0])
    # Give sustained vowels more freedom than very short voiced islands.
    extra = round(span*(.62 + .62*min(1., span/180)))
    return max(duration-round(span*.43), min(desired, duration+extra))


def _guide_tone(target, row, center, base, ratio, extra):
    """Retain the target register and temper extreme pitch moves as a unit."""
    shift = 12*math.log2((row["startHz"]/base)/(target["startHz"]/center))
    source_t, source_y = np.asarray(target["points"]).T
    gt, gy = np.asarray(row["points"]).T
    native = np.interp(gt, source_t, source_y)
    # Never flatten a syllable by turning down the amount. Interpolate from
    # the native melody, reducing the whole gesture if one knot is implausible.
    span = target["track"][-1][0]-target["track"][0][0]
    confidence = min(1., span/80)
    high = float(np.clip((target["centerHz"]-300)/200, 0., 1.))
    onset = 2.7 + .65*confidence - .85*high
    peak = float(np.max(np.abs(shift+gy-native)))*ratio
    if peak > onset:
        width = 1.3 + .55*confidence - .55*high
        ratio *= (onset+width*math.tanh((peak-onset)/width))/peak
    # Reserve headroom for high-register voices, avoiding a flat frequency cap.
    if shift > 0 or np.any(gy > native):
        maximum = 12*math.log2(735/target["startHz"])
        for y, original in zip(gy, native):
            move = shift+y-original
            if move > 0 and original < maximum:
                ratio = min(ratio, (maximum-original)/move)
    points = [[int(t), round(float(ratio*y + (1-ratio)*original), 2)]
              for t,y,original in zip(gt,gy,native)]
    return dict(shape="custom", points=points, start=0, extra=extra,
                steps=max(.1, max(abs(p[1]) for p in points)),
                offset=round(float(np.clip(shift*ratio, -5, 5)), 1),
                natural=round(100-76*ratio), balance=True)


def transfer(doc, guide, audio, rate, folder, lo=0, hi=None, *, rhythm=True, strength=85):
    """Map relative F0, duration, pauses and intensity. No guide waveform is consumed."""
    hi = len(doc["units"]) if hi is None else hi
    if type(strength) is not int or not 1 <= strength <= 100:
        raise ValueError("跟随程度需为 1 至 100。")
    ratio = strength/100
    rows, mapping = guide["rows"], guide["mapping"]
    src = [rows[j]["centerHz"] for j in mapping[lo:hi] if j >= 0 and "centerHz" in rows[j]]
    if not src:
        return 0
    base = float(np.median(src))
    details, levels, center = target_data(doc, audio, rate, folder, lo, hi)
    n = 0
    for i in range(lo, hi):
        j, k = mapping[i], 2*i+1
        if j < 0:
            continue
        row = rows[j]
        values = doc["values"]
        effects = doc["expressions"]
        item = effects.get(str(k), {})
        duration = doc["cuts"][k]-doc["cuts"][k-1]
        if rhythm:
            ms = round(duration + ratio*(row["ms"]-duration))
            ms = _guided_length(duration, ms, details.get(i))
            gain = round(float(np.clip((row["db"]-levels.get(i,0))*ratio, -8, 8)), 1)
            values[k] = [ms, gain]
            if "tone" in item:
                item["tone"]["extra"] = 0
            if i+1 < hi and mapping[i+1] == j+1 and str(k+1) not in effects:
                old = doc["cuts"][k+1]-doc["cuts"][k]
                values[k+1][0] = round((1-ratio)*old + ratio*min(row["gap"], 5000))
        if "points" not in row or i not in details:
            continue
        item["tone"] = _guide_tone(details[i], row, center, base, ratio,
                                    item.get("tone", {}).get("extra", 0))
        effects[str(k)] = item
        n += 1
    return n
