"""Local speech timing. SenseVoice CTC anchors are refined on the actual waveform."""
from __future__ import annotations

import difflib
import re
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
UNIT = re.compile(r"[a-zA-Z]+(?:['’-][a-zA-Z]+)*|[^\W_]", re.U)
PUNCT = re.compile(r"[，,、。.!！?？；;：:…\n]")
STRONG = re.compile(r"[。.!！?？；;…\n]")


def split_script(text):
    matches = list(UNIT.finditer(text))
    units = [m[0] for m in matches]
    marks = [text[m.end():matches[i + 1].start() if i + 1 < len(matches) else None]
             for i, m in enumerate(matches)]
    return units, marks


def forced_peaks(scores, ids):
    """Viterbi over blank/label states, including mandatory blanks between repeats."""
    labels = np.zeros(2 * len(ids) + 1, np.int32)
    labels[1::2] = ids
    n = len(labels)
    skip = np.zeros(n, dtype=bool)
    skip[3::2] = labels[3::2] != labels[1:-2:2]
    path = np.empty((len(scores), n), np.uint8)
    prev = np.full(n, -np.inf, dtype=np.float32)
    prev[0] = 0
    for t, row in enumerate(scores[:, labels]):
        left = np.roll(prev, 1)
        left[0] = -np.inf
        two = np.where(skip, np.roll(prev, 2), -np.inf)
        candidates = np.stack((prev, left, two))
        path[t] = candidates.argmax(axis=0)
        prev = candidates.max(axis=0) + row
    pos = n - 2 + int(prev[-1] > prev[-2])
    if not np.isfinite(prev[pos]):
        return None
    times = [[] for _ in ids]
    for t in range(len(scores) - 1, -1, -1):
        if pos % 2:
            times[pos // 2].append(t)
        pos -= int(path[t, pos])
    return [float(np.mean(ts)) for ts in times]


class Recognizer:
    def __init__(self):
        import onnxruntime as ort

        folder = ROOT / "models" / "rhythm"
        self.vocab = [line.rsplit(" ", 1)[0] for line in (folder / "tokens.txt").read_text("utf-8").splitlines()]
        self.ids = {token: i for i, token in enumerate(self.vocab)}
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 3
        opts.inter_op_num_threads = 1
        opts.enable_cpu_mem_arena = False
        self.net = ort.InferenceSession(str(folder / "model.int8.onnx"), opts, providers=["CPUExecutionProvider"])
        info = self.net.get_modelmeta().custom_metadata_map
        self.mean = np.fromstring(info["neg_mean"], dtype=np.float32, sep=",")
        self.scale = np.fromstring(info["inv_stddev"], dtype=np.float32, sep=",")
        self.width = int(info["lfr_window_size"])
        self.hop = int(info["lfr_window_shift"])
        self.norm = int(info["without_itn"])

    def logits(self, pcm):
        import kaldi_native_fbank as knf

        cfg = knf.FbankOptions()
        cfg.mel_opts.num_bins = 80
        cfg.frame_opts.snip_edges = False
        cfg.frame_opts.window_type = "hamming"
        cfg.frame_opts.dither = 0
        bank = knf.OnlineFbank(cfg)
        bank.accept_waveform(16000, (32768 * pcm).tolist())
        bank.input_finished()
        frames = np.stack([bank.get_frame(i) for i in range(bank.num_frames_ready)])
        indices = np.arange(0, len(frames) - self.width + 1, self.hop)[:, None] + np.arange(self.width)
        features = (frames[indices].reshape(len(indices), -1) + self.mean) * self.scale
        inputs = [features[None], *[np.array([v], np.int32) for v in (len(indices), 0, self.norm)]]
        feed = {key.name: value for key, value in zip(self.net.get_inputs(), inputs)}
        matrix = self.net.run([self.net.get_outputs()[0].name], feed)[0][0]
        return matrix[-len(features):]

    def recognize(self, audio, rate, script=None):
        import soxr

        x = soxr.resample(audio, rate, 16000)
        units, times = [], []
        # Bounded, overlapping context for long material. Emit each peak only once.
        chunk, margin = 16000 * 20, 16000
        for start in range(0, len(x), chunk):
            lo, hi = max(0, start - margin), min(len(x), start + chunk + margin)
            pcm = np.pad(x[lo:hi], (3200, 3200))
            logits = self.logits(pcm)
            def at(frame):
                return (lo - 3200) / 16 + 10 * (frame * self.hop + self.width / 2)
            winners = logits.argmax(axis=1)
            for i, idx in enumerate(winners):
                if not idx or (i and winners[i - 1] == idx):
                    continue
                token = self.vocab[idx]
                t = at(i)
                if t < start / 16 or t >= min(len(x), start + chunk) / 16 or token.startswith("<"):
                    continue
                name = token.lstrip("▁")
                if not UNIT.search(name):
                    continue
                if token == name and name.isascii() and name.isalpha() and units and units[-1].isascii():
                    units[-1] += name
                    times[-1] = (times[-1] + t) / 2
                else:
                    units.append(name)
                    times.append(t)
            if script and len(x) <= chunk and all(u in self.ids and not u.isascii() for u in script):
                if (0.7 <= len(units) / len(script) <= 1.35 and
                        difflib.SequenceMatcher(None, script, units, autojunk=False).ratio() >= .60):
                    forced = forced_peaks(logits, [self.ids[u] for u in script])
                    if forced:
                        return script, [at(f) for f in forced], True
        return units, times, False


def envelope(audio, rate):
    frames = np.arange(0, len(audio), rate / 200).astype(np.int64)
    power = np.add.reduceat(audio * audio, frames) / np.diff(np.r_[frames, len(audio)])
    smooth = np.convolve(power, [0.25, 0.5, 0.25], mode="same")
    return 10 * np.log10(1e-10 + smooth)


def _runs(mask):
    edges = np.flatnonzero(np.diff(np.r_[0, mask.astype(np.int8), 0]))
    return edges.reshape(-1, 2)


def guess_times(db):
    from scipy.signal import find_peaks

    smooth = np.convolve(db, np.ones(13) / 13, mode="same")
    peaks, _ = find_peaks(smooth, height=np.percentile(db, 90) - 19, prominence=3, distance=23)
    return np.maximum(0, peaks * 5 - 70).tolist()


def match_times(units, heard, t, db):
    """Unmatched words use the local speech envelope between reliable matches."""
    n = len(units)
    def normalize(u):
        return u.casefold().translate(str.maketrans("0123456789", "零一二三四五六七八九"))
    a, b = list(map(normalize, units)), list(map(normalize, heard))
    if a == b and n:
        return np.asarray(t), n
    matcher = difflib.SequenceMatcher(None, a, b, autojunk=max(len(a), len(b)) > 500)
    anchors = {}
    for i, j, count in matcher.get_matching_blocks():
        for k in range(count):
            anchors[i + k] = t[j + k]
    matched = len(anchors)
    if matched < 0.3 * n and 0.8 * n <= len(t) <= 1.2 * n:
        return np.interp(np.arange(n) * len(t) / n, np.arange(len(t)), t), matched
    weight = np.clip((db - np.percentile(db, 90) + 26) / 18, .035, 1)
    mass = np.r_[0, np.cumsum(weight)]
    clock = np.arange(len(mass)) * 5
    anchors[n] = clock[-1]
    if 0 not in anchors:
        anchors[0] = min(t[0], anchors[min(anchors)] / 2) if t else 0
    keys = sorted(anchors)
    points = np.interp([anchors[i] for i in keys], clock, mass)
    return np.interp(np.interp(np.arange(n), keys, points), mass, clock), matched


def boundaries(db, duration, times):
    """Return alternating speech starts/ends in ms. Never discard the intervening material."""
    n = len(times)
    if not n or duration < n * 10:
        raise ValueError("音频太短，无法对齐这份文稿。")
    guard = min(45, max(10, duration // (n * 2)))
    top = float(np.percentile(db, 90))
    quiet = top - 25
    active = np.flatnonzero(db > quiet)
    if len(active) == 0 or top < -78:
        raise ValueError("没有检测到清晰的语音。")
    t = np.clip(np.rint(times).astype(int), 0, duration - guard)
    cuts = [max(0, min(int(t[0] + 30), int(active[0] * 5 - 24), duration - n * guard))]
    for i in range(1, n):
        at = int(t[i])
        lo = int(max(cuts[-1] + guard, min(t[i - 1] + guard, at - 25)))
        hi = int(min(duration - guard * (n - i), max(at + 75, (at + (t[i+1] if i+1 < n else duration)) / 2)))
        hi = min(hi, at + 85)
        lo = min(lo, duration - guard * (n - i))
        hi = max(lo, hi)
        # Use low-energy regions preceding an onset for real pauses. Retain
        # consonants and the transition into/out of the neighbouring vowels.
        quiet_regions = _runs(db[lo // 5:hi // 5] < quiet)
        candidates = [(int(a * 5 + lo // 5 * 5), int(b * 5 + lo // 5 * 5))
                      for a, b in quiet_regions if b - a >= 16]
        if candidates:
            left, right = max(candidates, key=lambda p: p[1] - p[0])
            end, begin = max(lo, left + 17), min(hi, right - 20)
        else:
            l = max(lo, at - 65)
            grid = np.arange(l, hi + 1, 5)
            if len(grid):
                cost = db[np.minimum(len(db)-1, grid // 5)] + .004 * (grid - at - 5) ** 2
                begin = end = int(grid[cost.argmin()])
            else:
                begin = end = lo
        cuts.extend([int(end), int(begin)])
    cuts.append(int(min(duration, max(cuts[-1] + guard, active[-1] * 5 + 35, t[-1] + guard))))
    return cuts


def profile(db, duration, times):
    cuts = boundaries(db, duration, times)
    parts = np.diff([0, *cuts, duration]).tolist()
    strength = np.array([np.percentile(db[a//5:max(a//5+1, b//5)], 78)
                         for a, b in zip(cuts[::2], cuts[1::2])])
    return cuts, parts, strength - np.median(strength)


def reference_profile(ref, recognizer, pitch_rows=None):
    from mlx_indextts.audio import load_reference_audio

    heard, times = [], []
    if ref.suffix.lower() == ".npz":
        with np.load(ref, allow_pickle=False) as cache:
            mel = cache["ref_mel"].squeeze(0)
        if mel.ndim != 2 or mel.shape[0] != 80 or not np.all(np.isfinite(mel)):
            raise ValueError("音色文件没有有效的声谱。")
        length = round(mel.shape[1] * 256000 / 22050)
        power = np.exp(np.clip(2 * mel, -30, 20)).mean(axis=0)
        db = np.interp(np.arange(0, length, 5), np.arange(len(power)) * 256000 / 22050,
                       10 * np.log10(power))
        mode = "mel"
    else:
        audio, sr = load_reference_audio(str(ref), seconds=120)
        db, length = envelope(audio, sr), round(len(audio) * 1000 / sr)
        if recognizer is not None:
            heard, times, _ = recognizer.recognize(audio, sr)
        mode = "audio"
    if len(times) == 1 and heard and pitch_rows is not None:
        from mlx_indextts.voice_guide import measured
        cuts, _, power = profile(db, length, times)
        pitch_rows.extend(measured(audio, sr, heard, cuts, power))
    if len(times) < 2:
        times = guess_times(db)
        mode = "mel" if mode == "mel" else "energy"
        heard = []
    if len(times) < 2:
        raise ValueError("参考录音太短，无法分析节奏。")
    cuts, parts, power = profile(db, length, times)
    if heard and pitch_rows is not None:
        from mlx_indextts.voice_guide import measured
        pitch_rows.extend(measured(audio, sr, heard, cuts, power))
    return heard, np.array(parts[1::2]), np.array(parts[2:-1:2]), power, mode


def phrase_breaks(units, marks, gaps, target):
    # Respect explicit punctuation and real pauses. For unpunctuated long
    # phrases, choose a nearby word edge using Jieba and the acoustic gap.
    stops = {i for i, m in enumerate(marks[:-1]) if PUNCT.search(m) or gaps[i] >= 160}
    ends = [-1, *sorted(stops), len(units)-1]
    if max(np.diff(ends)) < max(10, 1.7 * target):
        return stops
    import jieba

    jieba.setLogLevel(40)
    words = set()
    k = 0
    for w in jieba.cut("".join(units), HMM=False):
        k += len(w)
        words.add(k)
    edges = np.cumsum(list(map(len, units)))
    for start, end in zip(ends, ends[1:]):
        while end - start >= max(10, 1.7 * target):
            candidates = [i for i in range(start + max(3, target // 2), min(end - 2, start + target * 2))
                          if edges[i] in words or marks[i].strip() or marks[i].isspace()]
            if not candidates:
                break
            start = min(candidates, key=lambda i: abs(i - start - target) - min(gaps[i], 120) / 50
                        - 1.2 * (units[i] in "的了着吗呢吧呀啊过"))
            stops.add(start)
    return stops


def recommend(units, marks, parts, levels, ref, speed):
    heard, widths, gaps, power, mode = ref
    long_gaps = gaps[gaps >= 115]
    edges = np.r_[0, np.flatnonzero(gaps >= 115) + 1, len(widths)]
    phrase = int(np.clip(np.median(np.diff(edges)), 5, 18))
    typical_pause = float(np.clip(np.median(long_gaps), 130, 700)) if len(long_gaps) else 155.
    width = float(np.clip(np.median(widths), 100, 490))
    same = len(heard) == len(units) and sum(a == b for a, b in zip(heard, units)) >= 0.80 * len(units)
    stops = set(np.flatnonzero(gaps >= 115)) if same else phrase_breaks(units, marks, parts[2:-1:2], phrase)
    out = [[ms, 0] for ms in parts]
    # Match the shape of a phrase even when its text and length are different.
    starts = [0, *[int(x) + 1 for x in sorted(stops)], len(units)]
    src_width = max(1, np.median(parts[1::2]))
    ratio = np.clip(width / (src_width * speed), .77, 1.31)
    for p, (a, b) in enumerate(zip(starts, starts[1:])):
        group = p % (len(edges)-1)
        left, right = edges[group:group+2]
        ids = np.arange(left, right)
        where = np.linspace(left, right-1, b-a)
        targets = np.interp(where, ids, widths[ids])
        emphasis = np.interp(where, ids, power[ids])
        for j in range(a, b):
            k = j * 2 + 1
            base = parts[k]
            if same:
                scale = .18 + .82 * widths[j] / (base * speed)
            else:
                scale = (.24 + .76 * ratio) * np.clip((targets[j-a] / width) ** .27, .87, 1.16)
            if base >= 65:
                out[k][0] = round(base * float(np.clip(scale, .75, 1.36)))
            delta = (emphasis[j-a] - levels[j]) * (.63 if same else .40)
            out[k][1] = round(float(np.clip(delta, -4.5, 4.5)), 1)
            if j == len(units)-1:
                continue
            gap = parts[k+1]
            if same:
                out[k+1][0] = int(np.clip(round(.15 * gap + .85 * gaps[j] / speed), 0, 1800))
            elif j in stops:
                pause = gaps[right-1] if right-1 < len(gaps) else typical_pause
                weight = 1 if STRONG.search(marks[j]) else .65 if PUNCT.search(marks[j]) else .44
                target = np.clip(weight * pause / speed, 65, 920)
                out[k+1][0] = round(float(.32 * gap + .68 * target)) if gap else round(float(target))
            elif gap > 0:
                out[k+1][0] = round(float(gap * ratio))
    return out, {"source": mode, "same": same, "rate": round(float(1000 / width), 2),
                 "phrases": len(starts)-1, "pause": round(typical_pause) if len(long_gaps) else None,
                 "breaks": [int(i) for i in sorted(stops)]}


def analyze(audio, rate, text, ref, speed=1, pitch_rows=None):
    units, marks = split_script(text)
    if not units:
        raise ValueError("文稿中没有可对齐的文字。")
    duration = round(len(audio) * 1000 / rate)
    db = envelope(audio, rate)
    notes = []
    try:
        net = Recognizer()
        heard, t, forced = net.recognize(audio, rate, units)
    except Exception as exc:
        notes.append(f"识别不可用，按波形估算字界。{exc}")
        net, heard, t, forced = None, [], [], False
    times, matched = match_times(units, heard, t, db)
    if matched < .7 * len(units):
        notes.append("有些字与录音不匹配，已估算位置。请核对文稿或用“校准切点”调整。")
    cuts, parts, levels = profile(db, duration, times)
    recommendation, stats = None, None
    try:
        recommendation, stats = recommend(units, marks, parts, levels, reference_profile(ref, net, pitch_rows), speed)
    except Exception as exc:
        notes.append(f"未能分析参考节奏，保留合成原声。{exc}")
    return dict(text=text, units=units, marks=marks, duration=duration, cuts=cuts, initial=cuts.copy(),
                suggested=recommendation, stats=stats, notes=notes, matched=matched, forced=forced)
