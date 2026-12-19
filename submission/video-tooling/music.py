"""Original background music, synthesized from scratch with numpy (no samples, no third-party audio: no licensing issues).
Calm, modern "product demo" feel: warm pads, a soft plucked arpeggio with echo, sub bass and light percussion.
Usage: python music.py <out.wav> <seconds>"""
import sys
import wave

import numpy as np

SR = 44100
OUT, LENGTH = sys.argv[1], float(sys.argv[2])
BPM = 96
BEAT = 60 / BPM
BAR = 4 * BEAT
N = int(SR * (LENGTH + 4))
rng = np.random.default_rng(7)
L = np.zeros(N)
R = np.zeros(N)


def hz(m):
    return 440.0 * 2 ** ((m - 69) / 12)


# vi – IV – I – V in C major, voiced warm and low (MIDI notes)
CHORDS = [[57, 60, 64, 69], [53, 57, 60, 65], [48, 55, 60, 64], [55, 59, 62, 67]]
ROOTS = [45, 41, 36, 43]
BARS = int(np.ceil((LENGTH + 2) / BAR))


def env(n, a, r):
    e = np.ones(n)
    na, nr = int(a * SR), int(r * SR)
    e[:na] = np.linspace(0, 1, na) if na else 1
    if nr:
        e[-nr:] *= np.linspace(1, 0, nr)
    return e


def add(sig, start, gl, gr):
    i = int(start * SR)
    j = min(N, i + len(sig))
    if i >= N:
        return
    L[i:j] += sig[: j - i] * gl
    R[i:j] += sig[: j - i] * gr


def section(bar):
    """Arrangement by bar: intro pads, then arpeggio, then full groove, then a calm outro."""
    t = bar * BAR
    return {"arp": t >= 4 * BAR, "bass": t >= 8 * BAR and t < LENGTH - 6 * BAR,
            "drums": t >= 10 * BAR and t < LENGTH - 8 * BAR}


for b in range(BARS):
    ch = CHORDS[b % 4]
    sec = section(b)
    t0 = b * BAR
    # pad: soft additive tones (few harmonics), detuned pair for width, slow swell
    n = int((BAR + 0.6) * SR)
    t = np.arange(n) / SR
    for k, m in enumerate(ch):
        f = hz(m)
        tone_l = sum(np.sin(2 * np.pi * f * h * 1.0015 * t) / h ** 1.6 for h in (1, 2, 3))
        tone_r = sum(np.sin(2 * np.pi * f * h * 0.9985 * t + 0.7) / h ** 1.6 for h in (1, 2, 3))
        e = env(n, 0.9, 0.9) * 0.05
        add(tone_l * e, t0, 1.0, 0.0)
        add(tone_r * e, t0, 0.0, 1.0)
    # arpeggio: eighth notes up the chord, plucked (fast decay), alternating pan
    if sec["arp"]:
        pattern = [0, 1, 2, 3, 2, 1, 2, 3]
        for i, p in enumerate(pattern):
            m = ch[p] + 24
            n2 = int(0.7 * SR)
            tt = np.arange(n2) / SR
            s = (np.sin(2 * np.pi * hz(m) * tt) + 0.3 * np.sin(4 * np.pi * hz(m) * tt)
                 + 0.12 * np.sin(6 * np.pi * hz(m) * tt)) * np.exp(-tt * 8)
            s *= env(n2, 0.003, 0.05) * 0.05 * (1.0 if i % 2 == 0 else 0.8)
            pan = 0.35 if i % 2 == 0 else 0.65
            add(s, t0 + i * BEAT / 2, 1 - pan, pan)
    # bell: one soft high note per bar on the chord's top voice (adds air)
    n6 = int(2.5 * SR)
    tt = np.arange(n6) / SR
    fb = hz(ch[-1] + 24)
    bell = (np.sin(2 * np.pi * fb * tt) + 0.35 * np.sin(2 * np.pi * fb * 2.76 * tt) * np.exp(-tt * 3)) * np.exp(-tt * 1.6)
    add(bell * env(n6, 0.005, 0.3) * 0.03, t0 + 0.02, 0.45, 0.55)
    # bass: sub sine on the root, two notes per bar
    if sec["bass"]:
        for k in range(2):
            n3 = int((BAR / 2) * SR)
            tt = np.arange(n3) / SR
            s = np.sin(2 * np.pi * hz(ROOTS[b % 4]) * tt) * env(n3, 0.02, 0.25) * 0.11
            add(s, t0 + k * BAR / 2, 0.5, 0.5)
    # percussion: soft kick on 1 and 3, quiet off-beat hats
    if sec["drums"]:
        for beat in (0, 2):
            n4 = int(0.35 * SR)
            tt = np.arange(n4) / SR
            f = 52 + 70 * np.exp(-tt * 30)
            s = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-tt * 9) * 0.16
            add(s, t0 + beat * BEAT, 0.5, 0.5)
        for h in range(4):
            n5 = int(0.05 * SR)
            noise = np.diff(rng.standard_normal(n5 + 1))
            s = noise * np.exp(-np.arange(n5) / SR * 90) * 0.02
            add(s, t0 + h * BEAT + BEAT / 2, 0.4, 0.6)

# echo on everything (dotted-eighth), then a light diffuse reverb
d = int(BEAT * 0.75 * SR)
for _ in range(3):
    L[d:] += 0.28 * R[:-d]
    R[d:] += 0.28 * L[:-d]
ir_n = int(2.2 * SR)
ir = rng.standard_normal(ir_n) * np.exp(-np.arange(ir_n) / SR * 2.6)
ir /= np.sqrt((ir ** 2).sum())
for ch_ in (L, R):
    wet = np.fft.irfft(np.fft.rfft(ch_, 2 * N) * np.fft.rfft(ir, 2 * N))[:N]
    ch_ += 0.22 * wet

out = np.stack([L, R], 1)[: int(LENGTH * SR)]
fade_in, fade_out = int(1.5 * SR), int(4.0 * SR)
out[:fade_in] *= np.linspace(0, 1, fade_in)[:, None]
out[-fade_out:] *= np.linspace(1, 0, fade_out)[:, None]
out /= np.abs(out).max() / 0.89
with wave.open(OUT, "wb") as w:
    w.setnchannels(2)
    w.setsampwidth(2)
    w.setframerate(SR)
    w.writeframes((out * 32767).astype("<i2").tobytes())
print("wrote", OUT, round(len(out) / SR, 1), "s")
