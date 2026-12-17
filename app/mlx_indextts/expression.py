"""Local voice direction. All edits refer to original sample regions or immutable takes."""
from __future__ import annotations

import json
import math
import re
from pathlib import Path
from threading import Lock

import numpy as np
import soundfile as sf

from mlx_indextts.audio import time_stretch_wsola
from mlx_indextts.pulse_stretch import interpolate_pulses
from mlx_indextts.intonation import ACCENTS, TEMPLATES, balance_spectrum, trajectory, validate_points, voiced_region

# The Praat interpreter is process-global.
_PRAAT = Lock()
BREATHS = ("inhale", "exhale", "pant")
CUES = {
    "hum": ("嗯……", "calm", "嗯"),
    "hesitate": ("呃……", "reference", "呃"),
    "sigh": ("唉……", "melancholic", "叹息"),
    "gasp": ("啊！", "surprised", "惊呼"),
    "moan": ("嗯……啊……", "melancholic", "轻吟"),
    "chuckle": ("哈哈。", "happy", "轻笑"),
}


# Semitone targets refer to the pitch at the turn, not to the already
# declining pitch at the end of the recording.
CONTOURS = (*TEMPLATES, "custom")
ENDING_PRESETS = {
    "natural": None, "punctuation": None,
    "lift": ("rise", 5, 25, 200),
    "rise": ("rise", 4, 28, 0),
    "fall": ("fall", 4, 30, 0),
    "dip": ("dip", 5, 12, 160),
    "arch": ("arch", 5, 12, 120),
    "wave": ("wave", 3, 10, 240),
    "reverse": ("reverse", 3, 10, 240),
    "crest": ("crest", 3.5, 12, 200),
    "shout": ("shout", 5, 0, 250),
    "oath": ("oath", 4, 0, 145),
    "hold": ("hold", 0, 24, 240),
}


def sentence_end(marks, i):
    mark = marks[i]
    return (i == len(marks)-1 or bool(re.search(r"[。！？!?；;\n…]", mark))
            or bool(re.search(r"\.(?:\s|\.)", mark)))


def set_endings(doc, preset):
    if preset == "natural":
        return
    for i, mark in enumerate(doc["marks"]):
        if not sentence_end(doc["marks"], i):
            continue
        mode = preset
        if mode == "punctuation":
            if re.search("[?？]", mark):
                mode = "lift"
            elif re.search("[!！]", mark):
                mode = "arch"
            elif "…" in mark or "..." in mark:
                mode = "hold"
            else:
                continue
        shape, amount, turn, extra = ENDING_PRESETS[mode]
        index = 2*i + 1
        before = doc["values"][index][0]
        cap = max(3000, 8 * (doc["cuts"][index]-doc["cuts"][index-1]))
        extra = min(extra, cap-before)
        doc["values"][index][0] = before + extra
        doc.setdefault("expressions", {}).setdefault(str(index), {})["tone"] = dict(
            shape=shape, steps=amount, start=turn, extra=extra, natural=45, balance=True, **ACCENTS.get(shape, {}))


def checked_tone(tone):
    if not isinstance(tone, dict) or tone.get("shape") not in CONTOURS:
        raise ValueError("语调曲线无效。")
    steps, start, extra = (tone.get(k) for k in ("steps", "start", "extra"))
    if (type(steps) not in (int,float) or not 0 <= steps <= 9 or
            type(start) is not int or not 0 <= start <= 75 or
            type(extra) is not int or not 0 <= extra <= 2000):
        raise ValueError("语调幅度、起点或延长时间超出范围。")
    checked = dict(shape=tone["shape"], steps=steps, start=start, extra=extra)
    if tone["shape"] == "custom":
        checked["points"] = validate_points(tone.get("points"))
    count = len(checked["points"] if tone["shape"] == "custom" else TEMPLATES[tone["shape"]]) - 1
    if "bends" in tone:
        bends = tone["bends"]
        if (not isinstance(bends, list) or len(bends) != count or
                any(type(i) is not int or not -100 <= i <= 100 for i in bends)):
            raise ValueError("每段速度偏移量需在 −100 到 100 之间。")
        checked["bends"] = bends
    if "offset" in tone:
        shift = tone["offset"]
        if type(shift) not in (float, int) or not -5 <= shift <= 5:
            raise ValueError("整体移调超出范围。")
        checked["offset"] = shift
    if "punch" in tone:
        punch = tone["punch"]
        if type(punch) is not int or not 0 <= punch <= 100:
            raise ValueError("发力强度超出范围。")
        checked["punch"] = punch
    if "natural" in tone:
        if type(tone["natural"]) is not int or not 0 <= tone["natural"] <= 100:
            raise ValueError("原声起伏保留量需在 0 和 100 之间。")
        checked["natural"] = tone["natural"]
    if "balance" in tone:
        if type(tone["balance"]) is not bool:
            raise ValueError("音色保护参数无效。")
        checked["balance"] = tone["balance"]
    return checked


def check_expressions(raw, n):
    if not isinstance(raw, dict) or len(raw) > n:
        raise ValueError("表演参数格式错误。")
    result = {}
    for key, data in raw.items():
        if not isinstance(key, str) or not re.fullmatch(r"0|[1-9][0-9]{0,4}", key) or int(key) >= n:
            raise ValueError("表演位置超出录音。")
        if not isinstance(data, dict):
            raise ValueError("表演参数格式错误。")
        item = {}
        stress = data.get("stress", 0)
        if type(stress) is not int or not 0 <= stress <= 100 or stress and not int(key) % 2:
            raise ValueError("重音强度应在 0 到 100 之间。")
        if stress:
            item["stress"] = stress
        if "tone" in data:
            if not int(key) % 2:
                raise ValueError("请选择有发音的文字添加语调。")
            item["tone"] = checked_tone(data["tone"])
        if "take" in data:
            take = data["take"]
            if not isinstance(take, str) or not re.fullmatch(r"[0-9a-f]{32}", take):
                raise ValueError("找不到所选演绎片段。")
            item["take"] = take
            item["label"] = str(data.get("label", ""))[:32]
        if "breath" in data:
            breath = data["breath"]
            if int(key) % 2 or "take" in item or breath not in BREATHS:
                raise ValueError("请选择一个间隔来添加气息。")
            item["breath"] = breath
        if item:
            result[key] = item
    return result


def _psola(x, rate, target, stress, tone=None):
    """Stretch the voiced nucleus and keep plosives and fricatives short."""
    import parselmouth as pm
    from parselmouth.praat import call

    sound = pm.Sound(x, sampling_frequency=rate)
    duration = sound.xmax
    editor = call(sound, "To Manipulation", .005, 68, 760)
    pitch = call(editor, "Extract pitch tier")
    n = call(pitch, "Get number of points")
    if n < 4:
        return None
    times = np.array([call(pitch, "Get time from index", k+1) for k in range(n)])
    # Avoid lengthening a span between two disconnected voiced islands.
    freqs = [call(pitch, "Get value at index", k+1) for k in range(n)]
    vowel = times[voiced_region(times, freqs)]
    if len(vowel) < 4:
        return None
    left, right = float(vowel[0]), float(vowel[-1])
    width = right - left
    extra = (target - len(x)) / rate
    edited = trajectory(times, freqs, left, right, stress, tone, duration, extra)
    protect = not tone or tone.get("balance", True)
    if target == len(x) and np.allclose(edited, freqs, rtol=1e-5):
        return x.copy()
    # Use the original signal throughout, even for long manual extensions.
    marks = call(editor, "Extract pulses")
    pulses = np.array([call(marks, "Get time from index", k+1)
                       for k in range(call(marks, "Get number of points"))])
    y = interpolate_pulses(x, rate, target, pulses, times, freqs, edited, left, right)
    if y is not None:
        if protect:
            y = balance_spectrum(x, y, rate, times, freqs, edited, left, right, extra)
        return y

    # Praat's original overlap-add handles fragmented voicing and compression.
    if stress or tone:
        call(pitch, "Remove points between", 0, duration)
        for t, f in zip(times, edited):
            call(pitch, "Add point", t, f)
        call([pitch, editor], "Replace pitch tier")
    if abs(extra) > .00004:
        stretch = call(editor, "Extract duration tier")
        # The piecewise-linear plateau has area 0.8 * width above unity.
        peak = 1 + extra / (.8 * width)
        if peak < .35:
            call(stretch, "Add point", duration / 2, target / len(x))
        else:
            for t, v in ((left, 1.), (left+.2*width, peak), (right-.2*width, peak), (right, 1.)):
                call(stretch, "Add point", t, v)
        call([stretch, editor], "Replace duration tier")
    y = call(editor, "Get resynthesis (overlap-add)").values[0].astype(np.float32)
    if not np.isfinite(y).all() or abs(len(y)-target) > max(4, target*.025):
        return None
    if protect:
        y = balance_spectrum(x, y, rate, times, freqs, edited, left, right, extra)
    # Keep the original sample values at the join for continuous coarticulation.
    k = min(len(x)//6, len(y)//6, rate//120)
    if k:
        a = np.linspace(0, 1, k, dtype=np.float32)
        y[:k] = y[:k]*a + x[:k]*(1-a)
        y[-k:] = y[-k:]*(1-a) + x[-k:]*a
    return y


def shape_voice(x, rate, size, stress=0, tone=None, on_miss=None):
    if not len(x) or not size:
        return np.zeros(size, np.float32)
    y = None
    if (stress or tone or size > len(x)+1) and len(x) >= .055*rate and size >= .035*rate:
        try:
            with _PRAAT:
                y = _psola(x, rate, size, stress, tone)
                intermediate = x
                # A fallback for fragmented pitch tracks where direct
                # interpolation or Praat cannot reach the requested duration.
                if y is None and size > len(x)*2.35:
                    while size > len(intermediate)*2.35:
                        bigger = _psola(intermediate, rate, round(len(intermediate)*2.1), 0)
                        if bigger is None or len(bigger) <= len(intermediate):
                            break
                        intermediate = bigger
                    if intermediate is not x:
                        y = _psola(intermediate, rate, size, stress, tone)
                if tone and y is None:
                    # A short final particle may leave too little analysis context.
                    padding = int(rate*.028)
                    padded = np.pad(intermediate, padding)
                    longer = _psola(padded, rate, size+2*padding, stress, tone)
                    if longer is not None:
                        y = longer[padding:-padding]
        except (ImportError, RuntimeError, ValueError):
            y = None
    if y is None:
        if tone and on_miss is not None:
            on_miss()
        y = x
        # Multiple bounded WSOLA passes keep pitch stable on unvoiced material.
        while abs(len(y)-size) > max(1, size*.001):
            ratio = float(np.clip(len(y)/size, .5, 2))
            frame = max(2, min(32, int(min(len(y), size) * 480 / rate)))
            new = time_stretch_wsola(y, ratio, frame, rate)
            if len(new) == len(y):
                break
            y = new
    if len(y) != size:
        y = np.interp(np.linspace(0, len(y)-1, size), np.arange(len(y)), y).astype(np.float32)
    if tone and tone.get("punch"):
        # A fast attack with a sustained vowel and a decisive release.
        u = np.linspace(0, 1, size, dtype=np.float32)
        envelope = np.interp(u, [0,.055,.18,.62,.84,.96,1], [0,3,7,5,3,-1,0])
        y = y * np.exp2(envelope * (tone["punch"]/602.06)).astype(np.float32)
    if stress:
        u = np.linspace(0, 1, size, dtype=np.float32)
        contour = np.maximum(0., np.sin(np.pi * u)) ** 1.5
        y = y * 10 ** ((stress*.085/20) * contour)
    return y


def _loudness(x, rate):
    if not len(x):
        return 0.
    windows = np.arange(0, len(x), max(1, rate//50))
    rms = np.sqrt(np.add.reduceat(x*x, windows) / np.diff(np.r_[windows,len(x)]))
    return float(np.percentile(rms, 86))


def airflow(kind, rate, size, level, seed):
    """Shape aperiodic airflow with moving mouth resonances and a soft amplitude envelope."""
    from scipy.signal import butter, sosfilt, iirpeak, lfilter

    y = np.zeros(size, np.float32)
    if size < .025*rate:
        return y
    rng = np.random.default_rng(seed)
    length = min(size, round(rate * {"inhale": .62, "exhale": .94, "pant": 1.14}[kind]))
    offset = (size-length)//2
    for a, b, breathe_in in ([(.0,.42,True),(.46,1.,False)] if kind == "pant" else [(0.,1.,kind=="inhale")]):
        lo, hi = round(length*a), round(length*b)
        n = hi-lo
        u = np.linspace(0, 1, n)
        raw = rng.normal(size=n)
        air = sosfilt(butter(2, [150, min(7600, rate*.44)], "bandpass", fs=rate, output="sos"), raw)
        resonances = (750, 1450, 3400) if breathe_in else (510, 1070, 2300)
        sound = air * (.11 if breathe_in else .055)
        for i, freq in enumerate(resonances):
            f = min(freq*rng.uniform(.91,1.08), rate*.39)
            first = lfilter(*iirpeak(f, 1.9+i, fs=rate), air)
            last = lfilter(*iirpeak(f*(1.15 if breathe_in else .83), 2.4+i, fs=rate), air)
            sound += ((1-u)*first + u*last) * (1., .63, .27)[i]
        amp = (u**1.2 * (1-u)**.65 if breathe_in else u**.6 * (1-u)**1.7)
        knots = max(4, round(n/rate*24))
        amp *= np.interp(u, np.linspace(0, 1, knots), rng.uniform(.76,1.19,knots))
        sound *= amp
        target = level * (.32 if kind == "pant" else .18 if breathe_in else .16)
        y[offset+lo:offset+hi] = sound * (target / max(_loudness(sound, rate), 1e-7))
    return y


def take_path(folder, token, index):
    if not re.fullmatch(r"[0-9a-f]{32}", token):
        raise ValueError("演绎片段标识无效。")
    file = folder / "takes" / token / f"{index}.wav"
    if not file.is_file() or file.resolve().parent.parent.parent != folder.resolve():
        raise ValueError("找不到演绎片段，请重新生成或重置此项。")
    return file


def render_take(folder, expression, index, rate, size, nearby, on_miss=None):
    if "breath" in expression:
        level = float(np.clip(_loudness(nearby, rate), .008, .17))
        x = airflow(expression["breath"], rate, size, level, index + int.from_bytes(folder.name[:5].encode(), "little"))
        return x
    path = take_path(folder, expression["take"], index)
    x, sr = sf.read(path, dtype="float32")
    if sr != rate:
        import soxr
        x = soxr.resample(x, sr, rate)
    if index % 2:
        return shape_voice(x, rate, size, expression.get("stress", 0), expression.get("tone"), on_miss)
    # Leave room around a vocal gesture if its gap is extended.
    if size >= len(x):
        pad = size - len(x)
        return np.pad(x, (pad//2, pad-pad//2))
    return shape_voice(x, rate, size)



def selection(doc, request):
    first = request.get("index")
    last = request.get("endIndex", first)
    if (type(first) is not int or type(last) is not int or
            not 0 <= first <= last < len(doc["values"]) or
            first != last and not (first % 2 and last % 2)):
        raise ValueError("请选择单字、一段文字或一个间隔。")
    return first, last


def direction(doc, request, origin):
    from mlx_indextts.qwen_emotion import EMOTION_ORDER

    if request.get("revision") != doc["revision"]:
        raise RuntimeError("项目已更新，请重新打开这份录音。")
    first, last = selection(doc, request)
    intensity = request.get("intensity", 75)
    if type(intensity) is not int or not 0 <= intensity <= 100:
        raise ValueError("情感强度应在 0 到 100 之间。")
    info = dict(first=first, last=last, source=origin, intensity=intensity)
    if not first % 2:
        cue = request.get("cue")
        if cue == "upload":
            return dict(info, cue=cue, label="录音")
        if not isinstance(cue, str) or cue not in CUES:
            raise ValueError("请选择语气词或导入短音频。")
        text, emo, label = CUES[cue]
        return dict(info, text=text, emotion=emo, cue=cue, label=label)
    emo = request.get("emotion")
    if emo not in EMOTION_ORDER:
        raise ValueError("请选择局部情感。")
    units, marks = doc["units"], doc["marks"]
    a, b = first // 2, last // 2 + 1
    # Short targets need context for coarticulation and polyphonic characters.
    left, right = a, b
    if b-a <= 4:
        left, right = max(0, a-2), min(len(units), b+2)
        while left < a and re.search(r"[。！？!?\n]", marks[left]):
            left += 1
        for idx in range(b-1, right-1):
            if re.search(r"[。！？!?\n]", marks[idx]):
                right = idx+1
                break
    text = "".join(units[k]+marks[k] for k in range(left, right)).strip()
    if not re.search(r"[。！？!?…]$", text):
        text = text.rstrip("，,、；;：:") + ("！" if emo in ("happy", "angry", "surprised") else "。")
    return dict(info, text=text, emotion=emo, script=units[left:right], skip=a-left, label=emo)


def _align_take(x, rate, script):
    from mlx_indextts.alignment import Recognizer, envelope, match_times, boundaries

    db = envelope(x, rate)
    heard, times, forced = Recognizer().recognize(x, rate, script)
    t, matches = match_times(script, heard, times, db)
    if not forced and matches < .55 * len(script):
        raise ValueError("本次演绎与文稿的匹配度较低，已保留原音。请尝试多选前后几个字后重试。")
    cuts = boundaries(db, round(len(x)*1000/rate), t)
    return np.clip(np.rint(np.array(cuts)*rate/1000).astype(int),0,len(x))


def _trim(x, rate):
    from mlx_indextts.alignment import envelope

    db = envelope(x, rate)
    active = np.flatnonzero(db > max(-70, db.max()-34))
    if not len(active):
        raise ValueError("这次生成的片段没有声音，请重试。")
    return x[max(0,round((active[0]*.005-.04)*rate)):round((active[-1]*.005+.09)*rate)]


def finish_take(job):
    """Turn a candidate performance into individually addressable regions."""
    import soxr
    from mlx_indextts.audio import load_reference_audio

    info = job.direction
    folder = job.output.parent
    first, last = info["first"], info["last"]
    source = info["source"]
    with sf.SoundFile(str(source)) as stream:
        sr = stream.samplerate
        excerpt = stream.read(sr*20, dtype="float32")
    target = float(np.clip(_loudness(excerpt, sr), .008, .2))
    if info.get("cue") == "upload":
        x, rate = load_reference_audio(str(job.output), seconds=13)
        if len(x) > rate*12:
            raise ValueError("语气片段请控制在 12 秒以内。")
    else:
        x, rate = sf.read(job.output, dtype="float32")
    if rate != sr:
        x = soxr.resample(x, rate, sr)
    if x.ndim != 1 or not np.all(np.isfinite(x)) or len(x) < sr*.05 or np.max(np.abs(x)) < .0001:
        raise ValueError("片段太短或没有可用的声音。")
    if "cue" in info:
        if info["cue"] != "upload":
            x = _trim(x, sr)
            if len(x) > sr*5:
                raise ValueError("语气词生成过长，已保留原来的间隔。请重试。")
        target *= .72 if info["cue"] != "upload" else .86
        clips = {first: x}
    else:
        edges = _align_take(x, sr, info["script"])
        k = 2 * info["skip"]
        clips = {idx: x[edges[j]:edges[j+1]] for j,idx in enumerate(range(first, last+1), start=k)}
    gain = float(np.clip(target/max(_loudness(x, sr), .0001), .25, 3))
    items = {}
    for index, part in clips.items():
        if not len(part):
            if index % 2:
                raise ValueError("未能定位字音，请扩大选区后重试。")
            items[str(index)] = 0
            continue
        ms = round(1000*len(part)/sr)
        if not index % 2 and ms == 0:
            items[str(index)] = 0
            continue
        audio = part * gain
        if "cue" in info:
            ramp = np.linspace(0.,1.,min(len(audio)//4,round(.012*sr)))
            audio[:len(ramp)] *= ramp
            audio[-len(ramp):] *= ramp[::-1]
        sf.write(folder / f"{index}.wav", audio, sr, subtype="FLOAT")
        items[str(index)] = ms
    return {"take":job.id, "ms":items, "label":info["label"], "intensity":info["intensity"]}



def breath_candidates(source):
    """Find sustained aperiodic noise inside quiet pauses. Reject vowels, hiss and hum."""
    import soxr
    from scipy.ndimage import median_filter
    from mlx_indextts.audio import load_reference_audio

    if not source or source.suffix.lower() == ".npz":
        return []
    audio, sr = load_reference_audio(str(source), seconds=90)
    if len(audio) < sr*.7:
        return []
    x = soxr.resample(audio, sr, 16000)
    frames = np.lib.stride_tricks.sliding_window_view(x, 480)[::160]
    db = 10*np.log10(np.mean(frames**2, axis=1)+1e-11)
    db -= np.percentile(db, 88)
    freq = np.fft.rfftfreq(1024, 1/16000)
    scores = []
    # Small FFT batches keep memory independent of recording length.
    for i in range(0,len(frames),200):
        frame = frames[i:i+200] * np.hanning(480)
        spectrum = np.abs(np.fft.rfft(frame,1024))**2
        corr = np.fft.irfft(spectrum,1024)
        voice = np.max(corr[:,28:215],axis=1) / (corr[:,0]+1e-12)
        speech_band = spectrum[:,(freq>=360)&(freq<=4350)].sum(axis=1) / (spectrum.sum(axis=1)+1e-12)
        scores.append(np.stack((voice,speech_band),axis=1))
    voiced, band = np.concatenate(scores).T
    quiet = median_filter(db,size=5) < -12
    # Keep a guard band from both words. Require some amplitude variation
    # and no isolated pitch periods in the middle of the proposed breath.
    safe = (np.convolve(quiet.astype(int),np.ones(11),mode="same") == 11)
    ok = safe & (db > -40) & (db < -14) & (band > .64) & (voiced < .46)
    runs = np.flatnonzero(np.diff(np.r_[0,median_filter(ok.astype(int),size=5),0])).reshape(-1,2)
    results = []
    for a,b in runs:
        if not 12 <= b-a <= 68 or a < 8 or b > len(frames)-8:
            continue
        if np.max(voiced[a:b]) > .56 or np.mean(band[a:b]) < .73:
            continue
        lo, hi = np.percentile(db[a:b],[8,92])
        if hi-lo < 4 or hi-lo > 26 or hi < -35 or hi > -15:
            continue
        if not np.any(db[max(0,a-130):a] > -13) or not np.any(db[b:b+130] > -13):
            continue
        clip = x[160*a+180:160*b+180].copy()
        fade = min(len(clip)//3, 460)
        ramp = np.sin(np.linspace(0,np.pi/2,fade))**2
        clip[:fade] *= ramp
        clip[-fade:] *= ramp[::-1]
        quality = (b-a) * np.mean(band[a:b]) * (1-np.mean(voiced[a:b]))
        results.append((quality, clip))
    return [part for _,part in sorted(results,key=lambda p:-p[0])[:8]]


def reference_breaths(source, origin, indexes, out, token):
    import soxr

    parts = breath_candidates(source)
    if not parts:
        return {}
    with sf.SoundFile(origin) as stream:
        rate = stream.samplerate
        local = stream.read(15*rate,dtype="float32")
    level = np.clip(_loudness(local,rate),.008,.17)
    out.mkdir(parents=True)
    ready = {}
    for i, index in enumerate(indexes):
        x = soxr.resample(parts[i%len(parts)],16000,rate)
        # Keep it well below speech. Vary repetition levels slightly over long scripts.
        target = level * (.125 + .02 * math.cos(index))
        x *= min(8, target / max(.00001, _loudness(x,rate)))
        sf.write(out / f"{index}.wav", x, rate, subtype="FLOAT")
        ready[str(index)] = {"take":token,"ms":round(len(x)*1000/rate)}
    return ready

