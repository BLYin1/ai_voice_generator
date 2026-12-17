"""Offline checks for the local Chinese timing editor."""
from types import SimpleNamespace
from threading import Lock
import io
import json

import numpy as np
import pytest
import soundfile as sf

from mlx_indextts import alignment, prosody


def source(tmp_path):
    sr = 22050
    x = (.15 * np.sin(2*np.pi*220*np.arange(sr)/sr)).astype(np.float32)
    x[8820:13230] *= .08
    wav = tmp_path / "original.wav"
    sf.write(wav, x, sr, subtype="PCM_16")
    cuts = [0, 400, 600, 1000]
    doc = dict(revision=1, initial=cuts, cuts=cuts, duration=1000,
               values=[[0,0],[400,0],[200,0],[400,0],[0,0]])
    return wav, doc


def test_repeated_characters():
    scores = np.full((6, 3), -10, np.float32)
    scores[np.arange(6), [0, 2, 2, 0, 2, 0]] = 10
    assert alignment.forced_peaks(scores, [2,2]) == [1.5,4]
    assert alignment.forced_peaks(scores[:2], [2,2]) is None
    assert alignment.split_script("你好，好！MLX")[0] == ["你","好","好","MLX"]


def test_true_quiet_interval():
    db = np.r_[np.full(76, -17),np.full(48,-66),np.full(76,-18)]
    cuts, durations, _ = alignment.profile(db, 1000, [5,620])
    assert sum(durations) == 1000 and 185 <= durations[2] <= 230
    assert cuts == sorted(cuts)
    with pytest.raises(ValueError):
        alignment.profile(np.full(200,-99), 1000, [0, 490])


def test_gain_for_gap_and_character(tmp_path):
    wav, doc = source(tmp_path)
    orig, _ = sf.read(wav, dtype="float32")
    doc["values"][1][1] = -6
    doc["values"][2][1] = 4
    y, _ = prosody.render(wav,doc)
    assert y[1200:7000] == pytest.approx(orig[1200:7000] * 10**(-6/20),abs=1e-6)
    assert y[9000:13000] == pytest.approx(orig[9000:13000] * 10**(.2),abs=1e-6)
    assert np.array_equal(y[15000:],orig[15000:])


def test_duration_pitch_and_inserted_silence(tmp_path):
    wav, doc = source(tmp_path)
    doc["values"] = [[135,0],[600,0],[0,0],[400,0],[0,0]]
    y, rate = prosody.render(wav,doc)
    assert len(y) == round(rate*1.135)
    assert not y[:round(.135*rate)].any()
    section = y[round(.2*rate):round(.65*rate)]
    fundamental = np.argmax(abs(np.fft.rfft(section))) * rate / len(section)
    assert abs(fundamental - 220) < 4


def test_preview_and_validation(tmp_path):
    wav, doc = source(tmp_path)
    (tmp_path/"timing.json").write_text(json.dumps(doc))
    job = SimpleNamespace(output=tmp_path/"speech.wav", edit_lock=Lock())
    data = prosody.edit(job,dict(doc,index=1),preview=True)
    assert sf.info(io.BytesIO(data)).frames == 8820
    with pytest.raises(RuntimeError):
        prosody.validate(doc,dict(doc,revision=0))
    with pytest.raises(ValueError):
        prosody.validate(doc,dict(doc,cuts=[0,300,100,1000]))
    doc["values"][1][1]=float("nan")
    with pytest.raises(ValueError):
        prosody.validate(doc,doc)


def test_export_keeps_previous_on_failure(tmp_path,monkeypatch):
    wav, doc = source(tmp_path)
    def fail(*args):
        raise RuntimeError("encoder unavailable")
    monkeypatch.setattr(prosody,"encode",fail)
    (tmp_path/"speech.wav").write_bytes(b"previous")
    with pytest.raises(RuntimeError):
        prosody.publish(tmp_path,doc)
    assert (tmp_path/"speech.wav").read_bytes()==b"previous"


def test_both_formats_and_unchanged_original(tmp_path):
    wav, doc = source(tmp_path)
    old = wav.read_bytes()
    doc["values"][1][0] = 510
    prosody.publish(tmp_path,doc)
    assert wav.read_bytes()==old
    assert sf.info(tmp_path/"speech.wav").duration == pytest.approx(1.11,abs=.00005)
    assert sf.info(tmp_path/"speech.mp3").duration == pytest.approx(1.11,abs=.00005)
    doc["values"][1][0] = 400
    prosody.publish(tmp_path,doc)
    assert (tmp_path/"speech.wav").read_bytes()==old



def test_extended_time_and_gain(tmp_path):
    wav, doc = source(tmp_path)
    doc["values"][1]=[3200,30]
    doc["values"][2]=[8062,-48]
    doc["expressions"]={"1":{"stress":85}}
    validated=prosody.validate(doc,doc)
    audio,rate=prosody.render(wav,validated)
    assert len(audio)==round(11.662*rate)
    assert np.isfinite(audio).all() and np.max(np.abs(audio))<.97
    doc["values"][1]=[3201,30]
    with pytest.raises(ValueError):
        prosody.validate(doc,doc)


def test_emphasis_raises_pitch_and_level():
    from mlx_indextts.expression import shape_voice
    rate=22050
    x=(.12*np.sin(2*np.pi*220*np.arange(rate//2)/rate)).astype(np.float32)
    for stretch in (1,6):
        y=shape_voice(x,rate,len(x)*stretch,0)
        boosted=shape_voice(x,rate,len(x)*stretch,85)
        def f(w):
            region=w[len(w)*2//5:len(w)*3//5]
            return np.argmax(abs(np.fft.rfft(region)))*rate/len(region)
        assert abs(f(y)-220)<8
        assert f(boosted)>f(y)+12
        assert np.std(boosted)>np.std(y)*1.2


def test_range_preview_and_emotion_request(tmp_path):
    from mlx_indextts.expression import direction
    wav,doc=source(tmp_path)
    doc.update(units=["你","好"],marks=["","。"])
    info=direction(doc,dict(revision=1,index=3,emotion="surprised",intensity=86),wav)
    assert info["script"]==["你","好"] and info["skip"]==1
    info=direction(doc,dict(revision=1,index=1,endIndex=3,emotion="happy"),wav)
    assert info["text"]=="你好。"
    (tmp_path/"timing.json").write_text(json.dumps(doc))
    job=SimpleNamespace(output=tmp_path/"speech.wav", edit_lock=Lock())
    data=prosody.edit(job,dict(doc,index=1,endIndex=3,expressions={"3":{"stress":60}}),preview=True)
    assert sf.info(io.BytesIO(data)).frames==22050


@pytest.mark.parametrize("kind",["inhale","exhale","pant"])
def test_cue_and_export_repeatable(kind,tmp_path):
    wav,doc=source(tmp_path)
    doc["values"][2]=[640,-1]
    req=dict(doc,expressions={"2":{"breath":kind}})
    updated=prosody.validate(doc,req)
    audio,rate=prosody.render(wav,updated)
    region=audio[round(.4*rate):round(1.04*rate)]
    assert np.std(region)>.0001
    preview,_=prosody.render(wav,updated,2,3)
    assert np.allclose(preview,region)
    assert np.array_equal(audio,prosody.render(wav,updated)[0])


def test_take_is_local_and_persists(tmp_path):
    wav,doc=source(tmp_path)
    token="f"*32
    folder=tmp_path/"takes"/token
    folder.mkdir(parents=True)
    sf.write(folder/"1.wav",np.full(8820,.025,np.float32),22050)
    req=dict(doc,expressions={"1":{"take":token,"label":"happy|75"}})
    changed=prosody.validate(doc,req)
    prosody.publish(tmp_path,changed)
    reload=json.loads((tmp_path/"timing.json").read_text())
    y,_=prosody.render(wav,reload)
    original,_=sf.read(wav,dtype="float32")
    assert np.max(abs(y[400:8000]-.025))<.0001
    assert np.array_equal(y[12000:],original[12000:])
    for bad in [{"1":{"take":"bad"}},{"1":{"breath":"pant"}},{"3":{"stress":110}},{"2":{"stress":1}}]:
        with pytest.raises(ValueError):
            prosody.validate(doc,dict(doc,expressions=bad))



@pytest.mark.parametrize("shape", ["rise", "fall", "dip", "arch", "hold"])
def test_pitch_shapes_reverse_a_declining_source(shape):
    from mlx_indextts.expression import shape_voice
    from parselmouth import Sound

    rate = 22050
    x = np.linspace(220, 155, round(.42*rate))
    falling = (.2*np.sin(2*np.pi*np.cumsum(x)/rate)).astype("float32")
    tone = {"shape":shape, "steps":5, "start":20, "extra":200}
    rendered = shape_voice(falling, rate, len(falling)+rate//5, tone=tone)
    assert len(rendered) == len(falling)+rate//5
    f = Sound(rendered, rate).to_pitch(time_step=.005).selected_array["frequency"]
    sections = [np.median(span) for span in np.array_split(f[f>0],8)]
    early, middle, late = sections[1], sections[4], sections[-1]
    if shape == "rise":
        assert late > early*1.18
    elif shape == "fall":
        assert late < early*.85
    elif shape == "dip":
        assert middle < early*.95 and late > early*1.1
    elif shape == "arch":
        assert middle > early*1.1 and late < middle*.85
    else:
        assert abs(middle-late)<5


def test_marks_and_persistence(tmp_path):
    from mlx_indextts.expression import set_endings
    wav, doc = source(tmp_path)
    doc.update(marks=["。","？"], expressions={"3":{"stress":20}})
    set_endings(doc, "punctuation")
    assert doc["values"][1][0]==400 and doc["values"][3][0]==600
    assert doc["expressions"]["3"]["tone"]["shape"]=="rise"
    saved = prosody.validate(doc,doc)
    prosody.publish(tmp_path,saved)
    restored=json.loads((tmp_path/"timing.json").read_text())
    assert restored["expressions"]==doc["expressions"]
    assert restored["toneMisses"]==[]
    assert sf.info(tmp_path/"speech.wav").duration==pytest.approx(1.2)
    assert sf.info(tmp_path/"speech.mp3").duration==pytest.approx(1.2)
    original,_=sf.read(wav,dtype="float32")
    final,_=sf.read(tmp_path/"speech.wav",dtype="float32")
    assert np.array_equal(original[:12000],final[:12000])


def test_tone_reject_invalid_and_flag_unvoiced(tmp_path):
    wav,doc=source(tmp_path)
    tone=dict(shape="rise",steps=4.5,start=20,extra=0)
    for i,t in [(2,tone),(1,dict(tone,steps=10)),(3,dict(tone,start=88)),(1,dict(tone,shape="xyz"))]:
        with pytest.raises(ValueError):
            prosody.validate(doc,dict(doc,expressions={str(i):{"tone":t}}))
    sf.write(wav,np.zeros(22050),22050)
    doc["expressions"]={"1":{"tone":tone}}
    out,_=prosody.render(wav,doc)
    assert doc["toneMisses"]==[1] and not out.any()



def test_custom_pitch_validation_and_knots():
    from mlx_indextts.expression import checked_tone
    from mlx_indextts.intonation import interpolate, knots

    points = [[0, 0], [32, 2.5], [69, -1], [100, 3]]
    tone = dict(shape="custom", points=points, steps=3, start=10,
                extra=220, natural=55, balance=True)
    assert checked_tone(tone) == tone
    curve = interpolate(knots(tone), np.linspace(0, 1, 1001))
    np.testing.assert_allclose(curve[[0, 320, 690, 1000]], [0, 2.5, -1, 3])
    for start, end, sign in [(0, 320, 1), (320, 690, -1), (690, 1000, 1)]:
        assert (sign*np.diff(curve[start:end+1]) >= 0).all()
    for bad in [None, [[0, 0]], [[0, 1], [100, 2]], [[0, 0], [99, 2]],
                [[0, 0], [98, 2], [100, 2]], [[0, 0], [100, float("nan")]],
                [[0, 0], [65, 2], [60, 1], [100, 1]], [[0, 0], [100, 10]],
                [[x, 0] for x in range(0, 100, 8)] + [[100, 2]]]:
        with pytest.raises(ValueError):
            checked_tone(dict(tone, points=bad))
    for bad in [dict(natural=101), dict(natural=-1), dict(balance=1)]:
        with pytest.raises(ValueError):
            checked_tone(dict(tone, **bad))


@pytest.mark.parametrize("shape, directions", [
    ("wave", [1, -1, 1]), ("reverse", [-1, 1, -1]), ("crest", [1, 0, -1])
])
def test_multi_stage_endings(shape, directions, tmp_path):
    from mlx_indextts.expression import set_endings
    from mlx_indextts.intonation import knots

    wav, doc = source(tmp_path)
    doc.update(marks=["", "。"])
    set_endings(doc, shape)
    tone = prosody.validate(doc, doc)["expressions"]["3"]["tone"]
    assert np.sign(np.diff(knots(tone)[:, 1])).tolist() == directions
    audio, rate = prosody.render(wav, doc)
    assert not doc["toneMisses"]
    assert len(audio) == round(rate*(1+tone["extra"]/1000))


@pytest.mark.parametrize("balance", [False, True])
def test_custom_pitch_harmonics_with_extension(balance):
    from mlx_indextts.expression import shape_voice

    rate = 22050
    phase = 2*np.pi*180*np.arange(rate)/rate
    x = (.12*np.sin(phase)+.07*np.sin(2*phase)+.05*np.sin(3*phase)).astype("float32")
    tone = dict(shape="custom", points=[[0, 0], [32, 2.5], [69, -1], [100, 3]],
                steps=3, start=0, extra=400, natural=45, balance=balance)
    y = shape_voice(x, rate, round(1.4*rate), tone=tone)
    assert len(y) == round(1.4*rate) and np.isfinite(y).all()
    hz = np.fft.rfftfreq(65536, 1/rate)
    for fraction, step in [(.325, 2.5), (.68, -1), (.95, 3)]:
        at, half = round(len(y)*fraction), round(rate*.025)
        segment = y[at-half:at+half]
        spectrum = np.abs(np.fft.rfft(segment*np.hanning(len(segment)), 65536))
        peaks = []
        for multiple in [1, 2, 3]:
            expected = multiple*180*2**(step/12)
            band = np.flatnonzero(np.abs(hz-expected) < 30)
            peak = band[spectrum[band].argmax()]
            assert spectrum[peak] > .05*spectrum.max()
            assert hz[peak] == pytest.approx(expected, abs=8)
            peaks.append(hz[peak])
        np.testing.assert_allclose(peaks, peaks[0]*np.arange(1, 4), atol=3)


def test_retention_preserves_local_variation_and_only_edits_voiced_island():
    from mlx_indextts.intonation import trajectory

    t = np.arange(101)/100
    freq = 185*2**(np.sin(2*np.pi*(t-.1)/.8)/12)
    tone = dict(shape="hold", steps=0, start=0)
    flat, expressive = [trajectory(t, freq, .1, .9, 0, dict(tone, natural=p), 1., 0)
                        for p in (0, 100)]
    assert np.ptp(flat[20:80]) < 1
    assert np.ptp(expressive[20:80]) > 18
    outside = (t < .1) | (t > .9)
    np.testing.assert_allclose(flat[outside], freq[outside])


def test_segment_bends_change_speed_without_moving_turns():
    from mlx_indextts.intonation import interpolate
    from mlx_indextts.expression import checked_tone

    points = [[0, 0], [40, -5], [100, 3]]
    t = np.array([0, .2, .4, .7, 1.])
    early = interpolate(points, t, [-80, 60])
    late = interpolate(points, t, [80, -60])
    for val in [early, late]:
        np.testing.assert_allclose(val[::2], [0, -5, 3])
    assert early[1] < -4.5 and late[1] > -.5
    assert early[3] < -4 and late[3] > 2
    tone = dict(shape="custom", start=0, steps=5, extra=0, points=points)
    for bad in [dict(bends=[10]), dict(bends=[0,101]), dict(bends=[0,False]),
                dict(offset=-5.1), dict(offset=float('nan')), dict(punch=120)]:
        with pytest.raises(ValueError):
            checked_tone(dict(tone, **bad))


@pytest.mark.parametrize("name", ["shout", "oath"])
def test_projection_and_rate_presets(tmp_path, name):
    from mlx_indextts.expression import set_endings

    wav, doc = source(tmp_path)
    doc.update(units=["你", "好"], marks=["", "！"], expressions={})
    set_endings(doc, name)
    updated = prosody.validate(doc, doc)
    tone = updated["expressions"]["3"]["tone"]
    assert tone["punch"] > 0 and tone["bends"][-1] > 0
    out, _ = prosody.render(wav, updated, 3, 4)
    tone["punch"] = 0
    soft, _ = prosody.render(wav, updated, 3, 4)
    assert not updated["toneMisses"] and np.std(out) > 1.1*np.std(soft)


def test_tracking_rejects_fricative_pitch_jump():
    from mlx_indextts.intonation import voiced_region

    times = np.arange(12)*.005
    freq = [720, 724, 730, 171, 160, 159, 156, 155, 150, 148, 660, 661]
    assert voiced_region(times, freq).tolist() == list(range(3, 10))


def test_reading_mismatch_and_selection():
    from mlx_indextts.voice_guide import match, reliable, transcript

    rows = [dict(word=u, gap=0) for u in "今天真好"]
    rows[1]["gap"] = 420
    assert transcript(rows) == "今天，真好"
    selected = match(rows, list("我今天真好呀"), 1, 5)
    assert selected["mapping"] == [-1, 0, 1, 2, 3, -1]
    assert reliable(selected, 1, 5)
    assert not reliable(match(rows, list("天空很蓝")), 0, 4)
    assert match(rows, list("今天天真好"))["mapping"].count(-1) == 1


def test_transfer_relative_pitch_and_preserve_target(tmp_path):
    from mlx_indextts.voice_guide import checked_guide, match, trace, transfer

    wav, doc = source(tmp_path)
    x, sr = sf.read(wav, dtype="float32")
    dest = tmp_path/"original.wav"
    original = dest.read_bytes()
    doc.update(units=["你", "好"], marks=["", "！"], expressions={"1":{"stress":5}})
    # A much lower guide has a falling and rising vowel.
    rows = []
    for i, word in enumerate(doc["units"]):
        freq = np.linspace(135, 101, sr//2)[::1 if i == 0 else -1]
        v = .1*np.sin(2*np.pi*np.cumsum(freq)/sr)
        rows.append(dict(word=word, ms=500, db=2-i*4, gap=150 if i==0 else 0, **trace(v, sr)))
    guide = checked_guide(match(rows, doc["units"]), doc["units"])
    assert transfer(doc, guide, x, sr, tmp_path, strength=100) == 2
    doc = prosody.validate(doc, dict(doc, guide=guide))
    assert doc["values"][1:4] == [[500, 2], [150, 0], [500, -2]]
    assert doc["expressions"]["1"]["stress"] == 5
    assert doc["expressions"]["1"]["tone"]["points"][-1][1] < -3
    assert doc["expressions"]["3"]["tone"]["points"][-1][1] > 3
    prosody.publish(tmp_path,doc)
    restored = json.loads((tmp_path/"timing.json").read_text("utf8"))
    assert restored["guide"] == guide and not restored["toneMisses"]
    assert dest.read_bytes() == original
    y,_ = sf.read(tmp_path/"speech.wav")
    target = trace(y[:sr//2], sr)
    assert target["centerHz"] > 185 and target["points"][-1][1] < -2.5
    for bad in [dict(guide, mapping=[0, 3]), dict(guide, mapping=[-1]),
                dict(guide, rows=[dict(rows[0], track=[[0, 200],[0, 220]]), rows[1]])]:
        with pytest.raises(ValueError):
            checked_guide(bad,doc["units"])


def test_guide_only_updates_matched_range_and_skips_timing(tmp_path):
    from mlx_indextts.voice_guide import match, trace, transfer

    wav, doc = source(tmp_path)
    x, sr = sf.read(wav, dtype="float32")
    doc.update(units=["你","好"], marks=["",""], expressions={"1":{"stress":70}})
    values = [v[:] for v in doc["values"]]
    row = dict(word="好", ms=180, db=8, gap=0, **trace(x[:8500],sr))
    guide = match([row],doc["units"],1,2)
    assert transfer(doc,guide,x,sr,tmp_path,1,2,rhythm=False) == 1
    assert doc["expressions"]["1"] == {"stress":70} and doc["values"] == values
    assert "tone" in doc["expressions"]["3"]


def test_voiced_extension_is_one_pass_and_keeps_consonants(monkeypatch):
    from mlx_indextts import expression
    rate = 22050
    rng = np.random.default_rng(42)
    left = rng.normal(0, .025, int(rate*.09))
    right = rng.normal(0, .03, int(rate*.085))
    t = np.arange(round(.28*rate))/rate
    phase = 2*np.pi*(180*t + 25*t*t)
    vowel = .14*np.sin(phase) + (.055+.025*np.cos(17*t))*np.sin(2*phase)
    x = np.r_[left, vowel, right].astype("float32")
    before = x.copy()
    calls = []
    original = expression.interpolate_pulses

    def record(*args):
        y = original(*args)
        calls.append(y is not None)
        return y

    monkeypatch.setattr(expression, "interpolate_pulses", record)
    for ratio in (1.35, 3.5):
        calls.clear()
        size = round(len(x)*ratio)
        y = expression.shape_voice(x, rate, size)
        assert calls == [True]
        assert np.array_equal(x, before)
        assert len(y) == size and np.all(np.isfinite(y))
        # Unpitched margins are kept at their original speed, not looped.
        np.testing.assert_array_equal(y[:len(left)//2], x[:len(left)//2])
        np.testing.assert_array_equal(y[-len(right)//2:], x[-len(right)//2:])


def test_pitch_synchronous_interpolation_preserves_harmonic_envelope():
    from mlx_indextts.expression import shape_voice
    rate = 24000
    t = np.arange(rate//2)/rate
    phase = 2*np.pi*200*t
    x = (.19*np.sin(phase)+(.025+.18*t)*np.sin(2*phase)+.055*np.sin(3*phase)).astype("float32")
    y = shape_voice(x, rate, len(x)*4)
    ratios = []
    for position in (.25, .5, .75):
        i = round(position*len(y))
        frame = y[i-1200:i+1200]
        spectrum = np.abs(np.fft.rfft(frame*np.hanning(len(frame))))
        assert np.argmax(spectrum[15:26])+15 == 20
        assert .22 < spectrum[60]/spectrum[20] < .36
        ratios.append(spectrum[40]/spectrum[20])
        assert np.max(spectrum[68:130]) < spectrum[20]*.012
    assert ratios[0] < ratios[1] < ratios[2] and ratios[-1]-ratios[0] > .12


def test_automatic_guide_restricts_short_vowels_not_manual_edits(tmp_path):
    from mlx_indextts.voice_guide import _guided_length, _guide_tone
    target = dict(track=[[22, 480], [47, 477]], startHz=480, centerHz=478,
                  points=[[0, 0], [100, -.1]])
    assert 70 < _guided_length(70, 206, target) < 100
    assert _guided_length(70, 50, target) >= 58
    assert _guided_length(70, 300, {}) == 70
    row = dict(startHz=530, points=[[0, 0], [25, 5], [100, 9]])
    tone = _guide_tone(target, row, 478, 400, .85, 0)
    assert tone["offset"] + tone["points"][-1][1] < 4
    assert 0 < tone["points"][1][1] < tone["points"][-1][1]
    assert tone["balance"]
    _, doc = source(tmp_path)
    doc["values"][1][0] = 1950
    assert prosody.validate(doc, doc)["values"][1][0] == 1950


def test_native_guide_frame_budget():
    from mlx_indextts.pulse_stretch import guided_frames
    assert guided_frames(1000, None, 22050) == 1000
    assert guided_frames(1000, 11.61, 22050) == 1000
    assert 100 < guided_frames(100, 10, 22050) <= 122
    assert 915 <= guided_frames(1000, 1, 22050) < 1000
    assert guided_frames(1500, 60, 22050) <= 1673
