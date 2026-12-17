"""One-pass, pitch-synchronous interpolation of the original voiced waveform."""
from __future__ import annotations

import numpy as np

from mlx_indextts.intonation import output_time


def guided_frames(native_frames, seconds, sr):
    """Use a bounded amount of the guide tempo before vocoding.

    A 2.5 mel frame spans 256 samples. Keep normal generation unchanged
    and bound both the relative and absolute cost for longer segments.
    """
    if seconds is None or seconds <= 0:
        return native_frames
    target = seconds*sr/256
    gap = target-native_frames
    if abs(gap) <= native_frames*.06:
        return native_frames
    change = max(-.085*native_frames, min(.78*gap, .22*native_frames, 2.0*sr/256))
    return max(1, round(native_frames+change))


def _pulse_run(pulses, times, freqs, left, right):
    """Stay inside one well-tracked vowel. Reject lost or doubled pulses."""
    padding = .65 / np.interp([left, right], times, freqs)
    p = pulses[(pulses >= left-padding[0]) & (pulses <= right+padding[1])]
    if len(p) < 5:
        return None
    cycles = np.diff(p)*np.interp(.5*(p[1:]+p[:-1]), times, freqs)
    breaks = np.flatnonzero((cycles < .69) | (cycles > 1.4)) + 1
    p = max(np.split(p, breaks), key=lambda group: group[-1]-group[0])
    if len(p) < 5 or p[-1]-p[0] < .74*(right-left):
        return None
    return p


def _extend_marks(p, x, sr):
    """Recover periodic edges hidden by the pitch tracker's half-window.

    Extend only across waveform cycles that actually match. In particular a
    detected fricative or silence should stay on the original timeline.
    """
    def backward(signal, marks):
        if marks[0] > .032*sr:
            return marks
        head = list(marks[:3])
        extra = []
        while True:
            step = int(round((head[2]-head[0])*.5))
            k = round(head[0])
            reach = max(1, int(step*.06))
            at = k-step-reach
            if at < 1 or step < 4 or k+step > len(signal):
                break
            block = signal[at:k+reach].astype(float)
            ref = signal[k:k+step].astype(float)
            energy = np.dot(ref,ref)
            if energy < step*1e-9:
                break
            power = np.r_[0.,np.cumsum(block*block)]
            scores = 2*np.correlate(block,ref,"valid")/(energy+power[step:]-power[:-step])
            j = int(np.argmax(scores))
            if scores[j] < .68:
                break
            mark = head[0]-step-reach+j
            extra.append(mark)
            head = [mark, *head[:2]]
        return np.r_[extra[::-1],marks]

    marks = backward(x, p*sr)
    marks = len(x)-1-backward(x[::-1], len(x)-1-marks[::-1])[::-1]
    return marks/sr


def _synthesis_marks(p, mapped, times, freqs, edited, duration):
    """Integrate local F0 on the output clock. Lock both joins in phase."""
    f = np.interp(p, times, edited)
    source = np.interp(p, times, freqs)
    # Keep some of the original cycle-to-cycle variation. The tracker carries
    # the overall pitch, even where a pulse is located a fraction of a period off.
    # Blend at a voiced cut, but don't force a completed rise/fall back
    # to the source pitch where the voice dies into an unvoiced tail.
    ramp = np.clip(np.minimum(mapped, mapped[-1]-mapped+duration-p[-1])/.014, 0, 1)
    f = source+(f-source)*ramp*ramp*(3-2*ramp)
    cycles = np.diff(p)*.5*(source[1:]+source[:-1])
    rate = .5*(f[1:]+f[:-1]) * (1 - .28*np.clip(cycles-1, -.12, .12))
    phase = np.r_[0., np.cumsum(np.diff(mapped)*rate)]
    count = round(phase[-1])
    if count < 4:
        return None
    # A small distributed phase correction avoids a hard splice or a second,
    # out-of-phase copy of the source at the tail.
    return np.interp(np.linspace(0., phase[-1], count+1), phase, mapped)


def interpolate_pulses(x, sr, size, pulses, times, freqs, edited, left, right):
    """Stretch a voiced span without stretching the waveform inside a grain.

    Each output mark samples two neighbouring source cycles at their true
    fractional positions. The grain contains the voice's full waveform.
    Its mixture evolves even when several marks share a source period.
    """
    from scipy.ndimage import map_coordinates, spline_filter1d

    p = _pulse_run(pulses, times, freqs, left, right)
    if p is None:
        return None
    delta = (size-len(x))/sr
    if delta < -.51*(right-left):
        return None
    p = _extend_marks(p, x, sr)
    mapped = output_time(p, left, right, len(x)/sr, delta)
    # Anchor in unmodified audio on either side of the vowel.
    mapped = p[0]+(mapped-mapped[0])*((p[-1]-p[0]+delta)/(mapped[-1]-mapped[0]))
    marks = _synthesis_marks(p, mapped, times, freqs, edited, len(x)/sr)
    if marks is None:
        return None
    marks *= sr
    p *= sr
    position = np.interp(marks/sr, mapped, np.arange(len(p)))
    prev = np.minimum(position.astype(int), len(p)-2)
    mix = position-prev
    first, last = int(np.ceil(marks[0])), int(np.ceil(marks[-1]))
    y = np.empty(size, dtype=np.float32)
    y[:first] = x[:first]
    y[last:] = x[last+len(x)-size:]
    # Prefilter once, then use cubic fractional delays rather than rounding
    # each mark independently. Chunk long edits to bound scratch memory.
    coeff = spline_filter1d(x, order=3, mode="mirror")
    for begin in range(first, last, 65536):
        end = min(last, begin+65536)
        sample = np.arange(begin, end)
        i = np.clip(np.searchsorted(marks, sample, side="right")-1, 0, len(marks)-2)
        weight = .5-.5*np.cos(np.pi*(sample-marks[i])/(marks[i+1]-marks[i]))

        def grain(idx):
            j, frac = prev[idx], mix[idx]
            offset = sample-marks[idx]
            def read(at):
                return map_coordinates(coeff, [at+offset], order=3, mode="mirror", prefilter=False)
            a = read(p[j])
            b = read(p[j+1])
            return a + frac*(b-a)

        y[begin:end] = (1-weight)*grain(i) + weight*grain(i+1)
    return y
