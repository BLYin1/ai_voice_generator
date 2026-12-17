"""Editable pitch trajectories, time mapping and voiced-spectrum compensation."""
from __future__ import annotations

import numpy as np

# Control-point time is a percentage of the active voiced interval after the
# turn. Preset ordinates are fractions of the amplitude in semitones.
TEMPLATES = {
    "rise": [[0, 0], [100, 1]],
    "fall": [[0, 0], [100, -1]],
    "dip": [[0, 0], [40, -.55], [100, .9]],
    "arch": [[0, 0], [52, 1], [100, -.45]],
    "wave": [[0, 0], [30, .75], [65, -.25], [100, 1]],
    "reverse": [[0, 0], [30, -.65], [65, .65], [100, -.85]],
    "crest": [[0, 0], [35, .85], [64, .85], [100, -.35]],
    "shout": [[0, 0], [18, 1], [63, .72], [100, -.45]],
    "oath": [[0, 0], [22, .55], [57, .38], [100, -1]],
    "hold": [[0, 0], [100, 0]],
}


def voiced_region(times, freqs):
    """Isolate a continuous voiced nucleus, excluding octave errors at fricatives."""
    # A jump of more than 6 semitones between adjacent 5 ms observations
    # is not a plausible smooth pitch transition. Split before smoothing.
    splits = np.flatnonzero((np.diff(times) > .028) |
                            (np.abs(np.diff(np.log2(freqs))) > .5))+1
    return max(np.split(np.arange(len(times)), splits), key=len)


def validate_points(points):
    if not isinstance(points, list) or not 2 <= len(points) <= 12:
        raise ValueError("曲线需要 2 至 12 个节点。")
    last = -3
    for pair in points:
        if not isinstance(pair, list) or len(pair) != 2:
            raise ValueError("每个节点需要时间和音高。")
        time, pitch = pair
        if type(time) is not int or not last+3 <= time <= 100:
            raise ValueError("相邻节点需间隔至少 3%。")
        if type(pitch) not in (float, int) or not -9 <= pitch <= 9:
            raise ValueError("节点音高需在 −9 到 +9 半音之间。")
        last = time
    if points[0] != [0, 0] or last != 100:
        raise ValueError("曲线应从原音高的 0% 处开始，到 100% 处结束。")
    return points


def knots(tone):
    if tone["shape"] == "custom":
        return np.asarray(tone["points"], float)
    p = np.array(TEMPLATES[tone["shape"]], float)
    p[:,1] *= tone["steps"]
    return p


# Each signed bend shifts the motion towards the start (-) or end (+)
# of a segment, without shifting its extrema or changing its duration.
ACCENTS = {
    "shout": dict(bends=[-60, 0, 65], offset=1, punch=82),
    "oath": dict(bends=[-25, 0, 48], offset=0, punch=58),
}


def interpolate(points, fraction, bends=None):
    """Monotone cubic Hermite interpolation. Horizontal tangents at turns."""
    t, y = np.asarray(points, float).T
    dt = np.diff(t)
    secant = np.diff(y)/dt
    tangent = np.zeros(len(t))
    for k in range(1, len(t)-1):
        a, b = secant[k-1:k+1]
        if a*b > 0:
            wa, wb = 2*dt[k]+dt[k-1], dt[k]+2*dt[k-1]
            tangent[k] = (wa+wb)/(wa/a+wb/b)
    x = np.clip(fraction, 0, 1)*100
    j = np.clip(np.searchsorted(t, x, side="right")-1, 0, len(t)-2)
    u = np.clip((x-t[j])/dt[j], 0., 1.)
    if bends:
        bend = np.asarray(bends)[j]
        power = 1 + np.abs(bend)*.04
        u = np.where(bend > 0, u**power, 1-(1-u)**power)
    return (y[j] + (y[j+1]-y[j])*u*u*(3-2*u)
            + dt[j]*u*(1-u)*((1-u)*tangent[j]-u*tangent[j+1]))


def output_time(times, left, right, duration, delta):
    """Integrate the exact trapezoid used by the Praat duration tier."""
    if abs(delta) <= .00004:
        return times
    width = right-left
    if 1 + delta/(.8*width) < .35:
        return times*(1+delta/duration)
    u = np.clip((times-left)/width, 0, 1)
    area = np.where(u<.2, 2.5*u*u, np.where(u>.8, .8-2.5*(1-u)**2, u-.1))
    return times + delta*area/.8


def trajectory(times, freqs, left, right, stress, tone, duration, delta):
    """Control the slow melody and retain pitch variation between nodes."""
    base = 12*np.log2(np.asarray(freqs, float))
    pos = np.clip((times-left)/(right-left), 0., 1.)
    pitch = base + stress/100*(.45+3.2*np.sin(np.pi*pos)**1.4)
    if not tone:
        return np.exp2(pitch/12)
    active = (times>=left) & (times<=right)
    t = output_time(times[active], left, right, duration, delta)
    coord = (t-t[0])/(t[-1]-t[0])
    start = tone["start"]*.01
    u = np.clip((coord-start)/(1-start), 0, 1)
    p = pitch[active]
    # Smooth the underlying trend without smoothing away the actual consonants.
    slow = np.convolve(np.pad(p, 3, mode="edge"), [1,2,3,4,3,2,1], mode="valid")/16
    pts = knots(tone)
    node_pos = start + (1-start)*pts[:,0]/100
    at_nodes = np.interp(node_pos, coord, slow)
    # Preserve local inflections relative to the source's own line between
    # neighbouring nodes. This does not move the user's peak or trough targets.
    trend = np.interp(coord, node_pos, at_nodes)
    inflection = np.clip(slow-trend, -2.5, 2.5)
    detail = np.clip(p-slow, -.55, .55)
    natural = tone.get("natural", 45)/100
    goal = (at_nodes[0] + interpolate(pts, u, tone.get("bends"))
            + natural*inflection + (.42+.58*natural)*detail)
    blend = np.clip(u/min(.16, pts[1,0]*.008), 0, 1)
    blend = blend**2*(3-2*blend)
    # Only edit the principal voiced island. Later consonants or a second
    # fragment of voice must keep their original pitch.
    pitch[active] = p + blend*(goal-p)
    # Taper the complete pitch change at actual waveform joins in the
    # renderer. Tapering only the offset here creates an extra pitch bend.
    pitch[active] += tone.get("offset", 0)
    return np.clip(np.exp2(pitch/12), 58., 780.)


def balance_spectrum(x, y, sr, times, freqs, edited, left, right, delta):
    """Match broad spectral energy to the source while retaining new harmonics.

    The resynthesized waveform supplies all phases. Only smooth, locally bounded
    gains are applied, never a mix with the original pitched audio.
    """
    from scipy.ndimage import gaussian_filter1d

    t = output_time(times, left, right, len(x)/sr, delta)
    f0 = np.asarray(freqs)
    shift = np.abs(12*np.log2(edited/f0))
    # Stretching alone can reduce high-band energy during interpolation.
    # Estimate the need from both pitch displacement and local dilation.
    dilation = abs(delta) / max(.025, right-left)
    if shift.max() < .1 and dilation < .025:
        return y
    n = int(round(.020*sr))*2
    hop = n//6
    half = n//2
    window = np.sqrt(np.hanning(n)).astype(np.float32)
    source = np.pad(x, half)
    dest = np.pad(y, half)
    idx = np.arange(0, len(y), hop)
    when = idx/sr
    orig = np.interp(when, t, times)
    center = np.clip(np.rint(sr*orig).astype(int), 0, len(x)-1)
    # No alterations to consonants or airflow outside the voiced interval.
    weight = np.clip(np.minimum(orig-left, right-orig)/.010, 0, 1)
    weight *= np.clip(np.maximum(np.interp(when,t,shift)/.75, dilation/.25), 0, 1)
    result = np.zeros_like(dest)
    norm = np.zeros_like(dest)
    bw = max(165, .68*max(float(np.median(f0)),float(np.median(edited))))*n/sr
    offsets = np.arange(n)
    for k in range(0, len(idx), 160):
        ix = slice(k, k+160)
        index = idx[ix,None]+offsets
        xs = source[center[ix,None]+offsets]*window
        ys = dest[index]*window
        fx = np.fft.rfft(xs)
        fy = np.fft.rfft(ys)
        def energy(z):
            return gaussian_filter1d(np.abs(z)**2, bw, axis=1, mode="nearest")
        ex, ey = energy(fx), energy(fy)
        floor = np.maximum(ex.max(axis=1,keepdims=True), ey.max(axis=1,keepdims=True))*.00035 + 1e-12
        log_gain = .5*np.log((ex+floor)/(ey+floor))
        log_gain = np.clip(log_gain, -.52, .52)
        log_gain = gaussian_filter1d(log_gain, 1.1, axis=0, mode="nearest")
        gains = np.exp(1.08*weight[ix,None]*log_gain)
        frames = np.fft.irfft(fy*gains, n=n)*window
        for pos, block in zip(idx[ix], frames):
            result[pos:pos+n] += block
            norm[pos:pos+n] += window**2
    corrected = result[half:-half]/np.maximum(norm[half:-half],1e-7)
    # A short guard prevents window tails from altering transient consonants.
    a, b = np.interp([left, right], times, t)*sr
    mapped = np.arange(len(y))
    gate = np.clip(np.minimum(mapped-a,b-mapped)/(.005*sr),0.,1.).astype(np.float32)
    return y + gate*(corrected-y)

