"""The sound of the demo: python tools/music.py <folder of demo.py>   Needs numpy; writes music.wav.

Every note is computed here, so there is nothing to license. Each scene adds an instrument; at the crash the beat stops, and it returns with the session.
"""
import json, sys, wave
from pathlib import Path
import numpy as np

RATE, BEAT = 48000, 60 / 104
folder = Path(sys.argv[1])
length = json.loads((folder / "times.json").read_text())[-1]
title, drag, library, surface, moving, sql, crash, replay, end = json.loads((folder / "scenes.json").read_text())
back = crash + 2.3                                            # when the session answers again
rng = np.random.default_rng(1)
dry, wet = np.zeros((2, int(length * RATE) + RATE)), np.zeros((2, int(length * RATE) + RATE))
CHORDS = [(50, 57, 62, 66, 69), (47, 54, 59, 62, 69), (43, 55, 59, 62, 66), (45, 52, 57, 61, 64)]      # D, Bm7, Gmaj7, A


def pitch(n): return 440 * 2 ** ((n - 69) / 12)
def seconds(n): return np.arange(int(n * RATE)) / RATE


def add(sound, at, loud, side=0.0, room=0.3):
    a = int(at * RATE)
    if a < 0 or a >= dry.shape[1]: return
    sound = sound[:dry.shape[1] - a] * loud
    for k, part in enumerate((min(1, 1 - side), min(1, 1 + side))):
        dry[k, a:a + len(sound)] += sound * part
        wet[k, a:a + len(sound)] += sound * part * room


def pad(n, long):
    t = seconds(long + 1.2)
    shape = np.minimum(1, t / .6) * np.clip((long + 1.2 - t) / 1.2, 0, 1)
    return shape * sum(np.sin(2 * np.pi * pitch(n) * d * h * t + h) / h ** 2.2 for d in (.997, 1.003) for h in (1, 2, 3, 4)) / 2


def pluck(n):
    t = seconds(.9)
    return np.minimum(1, t / .004) * sum(np.sin(2 * np.pi * pitch(n) * h * t) * np.exp(-t * (4 + 5 * h)) / h for h in (1, 2, 3, 5))


def bass(n):
    t = seconds(BEAT * .95)
    return np.minimum(1, t / .008) * np.clip((BEAT * .95 - t) / .06, 0, 1) * (np.sin(2 * np.pi * pitch(n) * t) + .35 * np.sin(4 * np.pi * pitch(n) * t)) * np.exp(-t * 1.5)


def kick():
    t = seconds(.3)
    return np.sin(2 * np.pi * (48 * t + 3.2 * (1 - np.exp(-t * 32)))) * np.exp(-t * 13)


def hat():
    t = seconds(.06)
    return np.diff(rng.standard_normal(len(t) + 1)) * np.exp(-t * 75)


# The grid starts so that a beat falls on the first scene.
first = drag - np.ceil(drag / BEAT) * BEAT
count = int((end - first) / BEAT) + 1
for b in range(count):
    at = first + b * BEAT
    chord = CHORDS[(b // 8) % 4]
    quiet = crash - .05 <= at < back
    if b % 8 == 0 and at < end - BEAT:
        for k, n in enumerate(chord[1:]): add(pad(n, min(8 * BEAT, end - at)), max(at, 0), .05, (-.4, .4, -.2, .2)[k], .5)
    if at < drag - .05 or at > end - BEAT / 2 or quiet: continue
    for half in range(4 if at >= moving else 2):              # sixteenths from the animation on
        step = b * 4 + half * (1 if at >= moving else 2)
        add(pluck(chord[1:][(step * 3) % 4] + 12 * (1 + (step % 8 == 5))), at + half * BEAT / (4 if at >= moving else 2), .085 * (1 if half == 0 else .7), .5 if step % 2 else -.5, .6)
    if at >= surface: add(bass(chord[0] - 12), at, .15, room=.05)
    if at >= moving: add(kick(), at, .3, room=.03)
    if at >= sql: add(hat(), at + BEAT / 2, .035, .2, .15)
t = seconds(1.2)
add(np.sin(2 * np.pi * (180 * t - 60 * t * t)) * np.exp(-t * 4), crash + .5, .16, room=.8)              # the crash: a tone that falls
for k, n in enumerate((50, 57, 62, 66, 69, 74)): add(pluck(n + 12), end + k * .05, .12, (k - 2.5) / 5, .8); add(pad(n, 2.2), end, .05, 0, .6)

# A room: noise that dies away, a little different on each side.
t = seconds(1.8)
size = 2 ** int(np.ceil(np.log2(dry.shape[1] + len(t))))
for k in range(2):
    room = np.convolve(rng.standard_normal(len(t)), np.ones(6) / 6, "same") * np.exp(-t * 3.6)
    room /= np.sqrt((room ** 2).sum())
    dry[k] += np.fft.irfft(np.fft.rfft(wet[k], size) * np.fft.rfft(room, size), size)[:dry.shape[1]]
mix = dry[:, :int(length * RATE)]
mix = np.tanh(mix / np.abs(mix).max() * 1.3)
fade = np.minimum(1, seconds(length)[:mix.shape[1]] / .3) * np.clip((length - np.arange(mix.shape[1]) / RATE) / 1.2, 0, 1)
mix = mix * fade / np.abs(mix).max() * .7
with wave.open(str(folder / "music.wav"), "wb") as f:
    f.setnchannels(2), f.setsampwidth(2), f.setframerate(RATE)
    f.writeframes((mix.T * 32767).astype("<i2").tobytes())
print(f"{length:.1f} s, loudest {20 * np.log10(np.abs(mix).max()):.1f} dB, average {20 * np.log10(np.sqrt((mix ** 2).mean())):.1f} dB")
