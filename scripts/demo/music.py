"""An original, calm lo-fi track for the demo video, made from scratch (no samples, so no licence questions).

    python3 scripts/demo/music.py out.wav 96      # length in seconds

Electric piano on swung eighths, a warm pad, a round bass and soft drums over Fmaj7, Em7, Dm9, Cmaj9, two bars each,
at 80 beats a minute. Drums come in after the intro and leave before the end. Needs numpy and scipy.
"""
import sys
import wave

import numpy as np
from scipy.signal import butter, sosfilt

SR = 44100
BPM = 80
BEAT = 60 / BPM
BAR = 4 * BEAT
rng = np.random.default_rng(7)


def hz(midi):
    return 440.0 * 2 ** ((midi - 69) / 12)


def lp(x, cut, order=2):
    return sosfilt(butter(order, cut, "low", fs=SR, output="sos"), x)


def hp(x, cut, order=2):
    return sosfilt(butter(order, cut, "high", fs=SR, output="sos"), x)


def env(n, a, d, s, r, sus_len):
    """ADSR in samples: attack, decay, sustain level, release; sus_len is how long the note is held."""
    e = np.zeros(n)
    a, d, r, h = int(a * SR), int(d * SR), int(r * SR), int(sus_len * SR)
    pts = [(0, 0), (a, 1), (a + d, s), (max(h, a + d), s), (min(n, max(h, a + d) + r), 0)]
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if x1 > x0:
            e[x0:x1] = np.linspace(y0, y1, x1 - x0)
    return e


def epiano(f, dur, vel):
    n = int((dur + 1.2) * SR)
    t = np.arange(n) / SR
    idx = 1.6 * np.exp(-t * 6)                      # bell-like attack that mellows
    mod = np.sin(2 * np.pi * f * 2 * t) * idx
    tone = np.sin(2 * np.pi * f * t + mod) + 0.25 * np.sin(2 * np.pi * f * 2 * t) * np.exp(-t * 3)
    return tone * env(n, 0.005, 0.4, 0.35, 0.9, dur) * vel


def pad(freqs, dur):
    n = int((dur + 2.0) * SR)
    t = np.arange(n) / SR
    out = np.zeros(n)
    for f in freqs:
        for det in (-0.12, 0.0, 0.11):               # cents-ish detune for width
            ff = f * (1 + det / 100)
            for k, amp in ((1, 1.0), (2, 0.35), (3, 0.18), (4, 0.08)):
                out += amp * np.sin(2 * np.pi * ff * k * t + rng.uniform(0, 6.28))
    out = lp(out, 1400)
    return out * env(n, 1.2, 0.8, 0.8, 1.8, dur) / (len(freqs) * 6)


def bass(f, dur):
    n = int((dur + 0.4) * SR)
    t = np.arange(n) / SR
    x = np.sin(2 * np.pi * f * t) + 0.3 * np.sin(2 * np.pi * f * 2 * t)
    return np.tanh(1.6 * x) * env(n, 0.01, 0.25, 0.55, 0.25, dur) * 0.55


def kick():
    n = int(0.45 * SR)
    t = np.arange(n) / SR
    f = 52 + 70 * np.exp(-t * 28)
    return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 9) * 0.9


def snare():
    n = int(0.3 * SR)
    t = np.arange(n) / SR
    noise = hp(lp(rng.standard_normal(n), 5500), 900)
    return (noise * np.exp(-t * 18) * 0.25 + np.sin(2 * np.pi * 190 * t) * np.exp(-t * 30) * 0.25)


def hat(open_=False):
    n = int((0.25 if open_ else 0.08) * SR)
    t = np.arange(n) / SR
    return hp(rng.standard_normal(n), 7000) * np.exp(-t * (14 if open_ else 55)) * 0.07


def place(buf, x, at):
    i = int(at * SR)
    if i < 0:  # a note nudged before the start loses its first few samples
        x, i = x[-i:], 0
    if i >= len(buf):
        return
    j = min(len(buf), i + len(x))
    buf[i:j] += x[: j - i]


def main(path, seconds):
    n = int(seconds * SR)
    L, R = np.zeros(n + SR * 3), np.zeros(n + SR * 3)
    # chord tones (MIDI): Fmaj7, Em7, Dm9, Cmaj9
    chords = [([53, 57, 60, 64], 41), ([52, 55, 59, 62], 40), ([50, 53, 57, 64], 38), ([48, 52, 55, 62], 36)]
    swing = 0.12 * BEAT / 2
    drums_in, drums_out = 2 * BAR, seconds - 2 * BAR
    duck = np.ones(len(L))
    bar = 0
    while bar * BAR < seconds:
        tones, root = chords[(bar // 2) % len(chords)]
        t_bar = bar * BAR
        if bar % 2 == 0:
            p = pad([hz(m) for m in tones], 2 * BAR)
            place(L, p * 0.9, t_bar)
            place(R, p * 1.0, t_bar + 0.012)
        for beat in (0, 2):
            place(L, bass(hz(root), BEAT * 1.6) * 0.8, t_bar + beat * BEAT)
            place(R, bass(hz(root), BEAT * 1.6) * 0.8, t_bar + beat * BEAT)
        order = [0, 2, 1, 3, 2, 1, 3, 0] if bar % 2 == 0 else [3, 1, 2, 0, 1, 2, 0, 3]
        for k in range(8):
            if rng.random() < 0.18:                    # leave space now and then
                continue
            at = t_bar + k * BEAT / 2 + (swing if k % 2 else 0) + rng.normal(0, 0.006)
            m = tones[order[k]] + 12
            note = epiano(hz(m), BEAT * 0.45, 0.16 + 0.07 * rng.random())
            pan = 0.35 + 0.3 * (order[k] / 3)
            place(L, note * (1 - pan) * 1.4, at)
            place(R, note * pan * 1.4, at)
        if drums_in <= t_bar < drums_out:
            for beat in range(4):
                at = t_bar + beat * BEAT
                if beat in (0, 2) or (beat == 3 and bar % 4 == 3):
                    k = kick()
                    place(L, k * 0.55, at + (BEAT / 2 + swing if beat == 3 else 0))
                    place(R, k * 0.55, at + (BEAT / 2 + swing if beat == 3 else 0))
                    i = int(at * SR)
                    w = int(0.35 * SR)
                    duck[i:i + w] = np.minimum(duck[i:i + w], 0.55 + 0.45 * np.linspace(0, 1, len(duck[i:i + w])))
                if beat in (1, 3):
                    s = snare()
                    place(L, s * 0.8, at)
                    place(R, s * 0.9, at + 0.004)
                for half in (0, 1):
                    h = hat(open_=(beat == 3 and half == 1))
                    hat_at = at + half * (BEAT / 2 + swing)
                    place(L, h * 0.9, hat_at)
                    place(R, h * 1.1, hat_at)
        bar += 1
    L, R = L * duck, R * duck
    crackle = np.zeros(len(L))                          # a little vinyl dust
    pops = rng.integers(0, len(L), int(seconds * 6))
    crackle[pops] = rng.uniform(-0.25, 0.25, len(pops))
    crackle = lp(crackle, 3000) + lp(rng.standard_normal(len(L)), 1200) * 0.004
    L, R = lp(L + crackle, 9000), lp(R + crackle, 9000)
    st = np.stack([L, R], axis=1)[:n]
    fade_in, fade_out = int(2.0 * SR), int(4.0 * SR)
    st[:fade_in] *= np.linspace(0, 1, fade_in)[:, None]
    st[-fade_out:] *= np.linspace(1, 0, fade_out)[:, None]
    rms = np.sqrt(np.mean(st ** 2))
    st *= 0.12 / max(rms, 1e-9)                          # about -18 dBFS RMS: background level under captions
    st = np.tanh(st * 1.1) / 1.1
    st = (np.clip(st, -0.98, 0.98) * 32767).astype(np.int16)
    with wave.open(path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(st.tobytes())


if __name__ == "__main__":
    main(sys.argv[1], float(sys.argv[2]) if len(sys.argv) > 2 else 96)
