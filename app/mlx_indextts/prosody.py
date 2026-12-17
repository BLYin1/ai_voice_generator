"""Non-destructive, sample-aligned local editing and dual-format export."""
from __future__ import annotations

import io
import json
import math
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import numpy as np
import soundfile as sf

from mlx_indextts.alignment import ROOT, analyze
from mlx_indextts.expression import check_expressions, render_take, selection, set_endings, shape_voice


def encode(wav, mp3):
    ffmpeg = ROOT / ".install" / "ffmpeg" / "ffmpeg.exe"
    exe = str(ffmpeg) if ffmpeg.is_file() else shutil.which("ffmpeg")
    if not exe:
        raise RuntimeError("找不到 FFmpeg，无法编码 MP3。")
    # MPEG-1 rates avoid the extra tail samples some encoders add at 22.05 kHz.
    mp3_rate = 44100 if sf.info(wav).samplerate in (11025, 22050, 44100, 88200) else 48000
    try:
        proc = subprocess.run(
            [exe, "-nostdin", "-v", "error", "-y", "-i", str(wav), "-map", "0:a:0",
             "-ar", str(mp3_rate), "-c:a", "libmp3lame", "-q:a", "1", "-write_xing", "1", str(mp3)],
            capture_output=True, timeout=300, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("MP3 编码超时。") from exc
    if proc.returncode or not mp3.is_file() or mp3.stat().st_size < 128:
        raise RuntimeError("MP3 编码失败。" + proc.stderr.decode(errors="replace")[-240:])


def lengths(doc):
    return np.diff([0, *doc["cuts"], doc["duration"]]).tolist()


def validate(doc, request):
    if doc["revision"] != request.get("revision"):
        raise RuntimeError("录音已在其他页面更新，请重新打开这份录音。")
    cuts, values = request.get("cuts"), request.get("values")
    n = len(doc["initial"])
    if not isinstance(cuts, list) or len(cuts) != n or not isinstance(values, list) or len(values) != n + 1:
        raise ValueError("需要为每个字和间隔设置参数。")
    if any(type(c) is not int or not 0 <= c <= doc["duration"] for c in cuts):
        raise ValueError("切点必须是原声内的整数毫秒。")
    expressions = check_expressions(request.get("expressions", doc.get("expressions", {})), n+1)
    updated = dict(doc, cuts=cuts, values=values, expressions=expressions, toneMisses=[])
    if "guide" in request:
        from mlx_indextts.voice_guide import checked_guide
        if request["guide"] is None:
            updated.pop("guide", None)
        else:
            updated["guide"] = checked_guide(request["guide"], doc["units"])
    total = 0
    for i, (ms, item) in enumerate(zip(lengths(updated), values)):
        if ms < (10 if i % 2 else 0):
            raise ValueError("切点顺序有误，每个字至少保留 10 毫秒原声。")
        if not isinstance(item, list) or len(item) != 2:
            raise ValueError("调节参数格式错误。")
        length, gain = item
        low, high = (math.ceil(ms / 2), max(3000, ms * 8)) if i % 2 else (0, max(ms, 30000))
        if type(length) is not int or not low <= length <= high:
            raise ValueError(f"第 {i+1} 项时长需在 {low} 到 {high} 毫秒之间。")
        if type(gain) not in (int, float) or not -48 <= gain <= 30:
            raise ValueError("强弱范围为 −48 至 +30 dB。")
        total += length
    if total > max(8 * doc["duration"], doc["duration"] + 600000):
        raise ValueError("添加的停顿总时长太长。")
    return updated


def _resize(x, size, gap, rate):
    if len(x) == size:
        return x
    if not size or not len(x):
        return np.zeros(size, np.float32)
    if abs(len(x)-size) <= 1:
        return np.interp(np.linspace(0, len(x)-1, size), np.arange(len(x)), x).astype(np.float32)
    if gap:
        # Keep breaths at the edges. Add/remove room in the middle of the gap.
        k = min(size, len(x)) // 2
        y = np.zeros(size, np.float32)
        if k:
            y[:k], y[-k:] = x[:k], x[-k:]
            fade = min(k, rate // 160)
            ramp = np.linspace(1, 0, fade, dtype=np.float32)
            y[k-fade:k] *= ramp
            y[size-k:size-k+fade] *= ramp[::-1]
        return y
    return shape_voice(x, rate, size)


def render(source, doc, begin=0, end=None):
    values, base = doc["values"], lengths(doc)
    end = len(values) if end is None else end
    with sf.SoundFile(source) as inp:
        rate = inp.samplerate
        edges = np.rint(np.array([0, *doc["cuts"], doc["duration"]]) * rate / 1000).astype(int)
        edges[-1] = len(inp)
        timeline = np.rint(np.cumsum([0] + [a for a, _ in values]) * rate / 1000).astype(int)
        # Preserve all samples of the original when edits only change levels.
        if [a for a, _ in values] == base:
            timeline = edges
        # Include immediate audible neighbours so preview joins and the peak
        # limiter see the same material as the full export. Crop after mixing.
        wanted_start, wanted_stop = timeline[begin], timeline[end]
        while begin > 0 and wanted_start-timeline[begin] < rate*.05:
            begin -= 1
        while end < len(values) and timeline[end]-wanted_stop < rate*.05:
            end += 1
        if timeline[end]-timeline[begin] > 280_000_000:
            raise ValueError("成品太长，请将文稿分成几份处理。")
        wave = np.empty(timeline[end]-timeline[begin], np.float32)
        effects = doc.get("expressions", {})
        misses = []
        doc["toneMisses"] = misses
        level_context = (inp.read(rate*15, dtype="float32") if
                         any("breath" in e for e in effects.values()) else None)
        inp.seek(int(edges[begin]))
        previous = None
        for i in range(begin, end):
            size = int(timeline[i+1]-timeline[i])
            part = inp.read(int(edges[i+1]-edges[i]), dtype="float32", always_2d=True).mean(axis=1)
            if not size:
                continue
            pos = int(timeline[i]-timeline[begin])
            y = wave[pos:pos+size]
            factor = 10 ** (values[i][1] / 20)
            item = effects.get(str(i), {})
            missed = (lambda idx=i: misses.append(idx)) if item.get("tone") else None
            if "take" in item or "breath" in item:
                y[:] = render_take(source.parent, item, i, rate, size, level_context, missed)
            elif item.get("stress") or item.get("tone"):
                y[:] = shape_voice(part, rate, size, item.get("stress", 0), item.get("tone"), missed)
            else:
                y[:] = _resize(part, size, i % 2 == 0, rate)
            if previous is not None:
                prev_idx, prev, prev_gain = previous
                count = min(len(prev)//3, len(y)//3, rate // 210)
                earlier = effects.get(str(prev_idx), {})
                cut = (not len(part) or not base[prev_idx] or edges[prev_idx+1] != edges[i]
                       or earlier.get("take") != item.get("take") or "breath" in earlier or "breath" in item)
                if count and (cut or prev_gain != factor):
                    common = 0 if cut else min(prev_gain, factor)
                    ramp = np.linspace(0, 1, count, dtype=np.float32)
                    prev[-count:] *= 1 + (common / prev_gain - 1) * ramp
                    y[:count] *= 1 + (common / factor - 1) * ramp[::-1]
            y *= factor
            previous = i, y, factor
        # Smooth look-ahead attenuation instead of clipping boosted peaks.
        if len(wave) and max(wave.max(), -wave.min()) > .96:
            from scipy.ndimage import maximum_filter1d, uniform_filter1d

            span = max(1, rate // 100)
            previous_tail = np.empty(0, np.float32)
            for i in range(0, len(wave), rate * 30):
                block = wave[i:i+rate*30]
                pad = 4 * span
                context = np.concatenate((previous_tail, wave[i:i+len(block)+pad]))
                peaks = maximum_filter1d(np.abs(context), size=4*span+1)
                attenuation = .96 / np.maximum(peaks, .96)
                envelope = uniform_filter1d(attenuation, size=2*span+1)
                start = len(previous_tail)
                previous_tail = block[-pad:].copy()
                block *= envelope[start:start+len(block)]
    return wave[wanted_start-timeline[begin]:wanted_stop-timeline[begin]], rate


def publish(folder, doc):
    original = folder / "original.wav"
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        work = Path(temp)
        wav = work / "speech.wav"
        if not doc.get("expressions") and all(pair == [ms, 0] for pair, ms in zip(doc["values"], lengths(doc))):
            shutil.copyfile(original, wav)
        else:
            wave, rate = render(original, doc)
            sf.write(wav, wave, rate, subtype="PCM_16")
        encode(wav, work / "speech.mp3")
        (work / "timing.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        # Publish only complete files. Keep the last usable pair if a player locks a file.
        done = []
        try:
            for name in ("speech.wav", "speech.mp3", "timing.json"):
                dest = folder / name
                if dest.exists():
                    shutil.copyfile(dest, work / ("old-" + name))
                (work / name).replace(dest)
                done.append(name)
        except OSError:
            for name in reversed(done):
                bak = work / ("old-" + name)
                if bak.exists():
                    bak.replace(folder / name)
                else:
                    (folder / name).unlink(missing_ok=True)
            raise


def prepare(job):
    folder = job.output.parent
    audio, rate = sf.read(job.output, dtype="float32", always_2d=True)
    from mlx_indextts.voice_guide import match, reliable, transfer
    driven = getattr(job, "guide_rows", None)
    rows = []
    mono = audio.mean(axis=1)
    doc = analyze(mono, rate, job.script, job.rhythm, job.speed, None if driven else rows)
    doc.update(revision=1, voice=job.name, model=job.model, id=job.id, expressions={},
               voiceKey=getattr(job, "voice_key", ""))
    doc["values"] = ([pair[:] for pair in doc["suggested"]] if job.follow and doc["suggested"]
                     else [[ms, 0] for ms in lengths(doc)])
    if driven or rows:
        guide = match(driven or rows, doc["units"], origin="audio" if driven else "reference")
        doc["guide"] = guide
        if driven or (job.follow and reliable(guide, 0, len(doc["units"]))):
            if driven:
                doc["values"] = [[ms, 0] for ms in lengths(doc)]
            count = transfer(doc, guide, mono, rate, folder, rhythm=bool(driven))
            doc["notes"].append(f"已跟随示范语调 {count}/{len(doc['units'])} 字词。")
    set_endings(doc, getattr(job, "ending", "natural"))
    validate(doc, doc)
    shutil.copyfile(job.output, folder / "original.wav")
    publish(folder, doc)
    return doc


def read_project(job):
    return json.loads(job.output.with_name("timing.json").read_text(encoding="utf-8"))


def edit(job, request, preview=False, tone_misses=None):
    with job.edit_lock:
        doc = validate(read_project(job), request)
        folder = job.output.parent
        if preview:
            i, last = selection(doc, request)
            extent = (2 if i % 2 else 1) if request.get("context") or not i % 2 else 0
            a, b = max(0, i-extent), min(len(doc["values"]), last+extent+1)
            wave, rate = render(folder / "original.wav", doc, a, b)
            if tone_misses is not None:
                tone_misses.extend(i for i in doc["toneMisses"] if a <= i < b)
            fade = min(len(wave) // 3, rate // 250)
            if fade:
                ramp = np.linspace(0, 1, fade)
                wave[:fade] *= ramp
                wave[-fade:] *= ramp[::-1]
            data = io.BytesIO()
            sf.write(data, wave, rate, format="WAV", subtype="PCM_16")
            return data.getvalue()
        doc["revision"] += 1
        publish(folder, doc)
        return doc

