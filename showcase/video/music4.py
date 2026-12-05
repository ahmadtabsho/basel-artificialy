"""Original music-box soundtrack + sound effects for the 53 s PrismAI video (numpy only)."""
import numpy as np, wave
SR, DUR = 48000, 97.0
N = int(SR * DUR); out = np.zeros((N, 2))
def note(f): return 440 * 2 ** ((f - 69) / 12)
def bell(t0, midi, vol=.18, dec=1.6, pan=0.):
    f = note(midi); n = int(SR * (dec * 2.5)); t = np.arange(n) / SR
    w = (np.sin(2*np.pi*f*t) + .35*np.sin(2*np.pi*2*f*t)*np.exp(-t*3) + .12*np.sin(2*np.pi*4.17*f*t)*np.exp(-t*6))
    w *= np.exp(-t / dec * 2.2) * np.minimum(1, t / .004) * vol
    add(t0, w, pan)
def pad(t0, dur, midis, vol=.035):
    n = int(SR * dur); t = np.arange(n) / SR
    env = np.minimum(1, t / .6) * np.minimum(1, (dur - t) / .8)
    w = sum(np.sin(2*np.pi*note(m)*t) + .3*np.sin(2*np.pi*note(m)*2.003*t) for m in midis) * env * vol
    add(t0, w, 0)
def add(t0, w, pan):
    i = int(t0 * SR); j = min(N, i + len(w)); w = w[:j - i]
    out[i:j, 0] += w * (1 - pan) ; out[i:j, 1] += w * (1 + pan)
def noise(t0, dur, vol, lp=.2):
    n = int(SR * dur); x = np.random.default_rng(int(t0*100)).standard_normal(n)
    y = np.zeros(n); a = 0.
    for k in range(n): a += lp * (x[k] - a); y[k] = a
    env = np.exp(-np.arange(n) / SR / (dur / 4)) * np.minimum(1, np.arange(n) / (SR * .005))
    add(t0, y * env * vol, 0)
def thunk(t0, vol=.8):
    n = int(SR * .5); t = np.arange(n) / SR; f = 140 * np.exp(-t * 7) + 45
    add(t0, np.sin(2*np.pi*np.cumsum(f)/SR) * np.exp(-t * 9) * vol, 0); noise(t0, .12, .9, .35)

B = 60 / 96  # beat
prog = {'C': [60, 64, 67], 'Am': [57, 60, 64], 'F': [53, 57, 60], 'G': [55, 59, 62], 'Em': [52, 55, 59], 'Dm': [50, 53, 57]}
def section(t0, t1, chords, mel_pat, vol=1.):
    t, i = t0, 0
    while t < t1 - .1:
        ch = prog[chords[i % len(chords)]]; bar = 4 * B
        pad(t, min(bar, t1 - t) + .3, [c - 12 for c in ch], .03 * vol)
        bell(t, ch[0] - 12, .10 * vol, 2.0, -.2)
        for k, step in enumerate(mel_pat):
            if step is None: continue
            tt = t + k * B / 2
            if tt < t1 - .05: bell(tt, ch[step % 3] + 12 * (step // 3) + 12, .11 * vol, 1.2, .25 * (k % 2 * 2 - 1))
        t += bar; i += 1
calm = [0, None, 1, 2, 3, None, 2, 1]
section(0, 6, ['C', 'Am', 'F', 'G'], calm, .9)
section(6, 16, ['Am', 'Em', 'F', 'Em'], [2, None, 1, None, 0, None, 1, None], .7)      # hard to read
section(16, 30, ['Dm', 'Am', 'Em', 'Am'], [0, None, 0, None, 1, None, 0, None], .65)    # by hand
for k in range(28): bell(16 + k * .5, 96 if k % 2 else 91, .05, .08)                   # clock ticking
bell(25.4, 77, .12, .3); thunk(25.4, .35)                                               # PAID stamp
for m in (58, 59, 64): bell(27.1, m, .16, 1.4)                                          # wrong-account sting
bell(1.25, 88, .14, .5); bell(1.37, 93, .12, .6)                                     # boss mail 'pling'
section(30, 35, ['C', 'F', 'G', 'C'], [0, 2, 4, 2, 3, 5, 4, None], .8)                   # Prism pops out
for k in range(5): bell(30.3 + k * .07, 86 + [0, 4, 7, 12, 16][k], .1, .9)               # pop sparkle
section(35, 40, ['F', 'G', 'C', 'C'], [0, 1, 2, 3, 2, 3, 4, None], .9)
bell(37.0, 84, .2, .8); bell(37.15, 88, .16, .8)                                        # drop chime
section(40, 58, ['C', 'G', 'Am', 'F'], [0, 2, 1, 3, 2, 4, 3, 2], 1.)                    # the prism
for k in range(6): bell(40.3 + k * .08, 84 + [0, 2, 4, 7, 9, 12][k], .09, 1.0)          # prism sparkle
for k in range(4): bell(48.6 + k * .37, 50, .07, .3)
thunk(50.2)                                                                              # NOT PAY
section(58, 80, ['C', 'Am', 'F', 'G'], [0, None, 2, None, 1, None, 2, None], .55)  # the live desk, calm
section(80, 86, ['C', 'G', 'Am', 'F'], [0, 2, 1, 3, 2, 4, 3, 2], .9)
section(86, 92, ['F', 'G', 'C', 'C'], [3, None, 4, 3, 5, None, 4, None], 1.)
for k, m in enumerate([79, 83, 86, 91]): bell(88.5 + k * .06, m, .12, .6)
bell(92.2, 72, .2, 3.0); bell(92.2, 76, .16, 3.0, .3); bell(92.2, 79, .14, 3.0, -.3); bell(92.6, 84, .12, 3.0)
fade = np.ones(N); fn = int(SR * 2); fade[-fn:] = np.linspace(1, 0, fn); out *= fade[:, None]
out = np.tanh(out * 1.4) / np.tanh(1.4) * .85
pcm = (out * 32767).astype('<i2')
with wave.open('music4.wav', 'wb') as w:
    w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR); w.writeframes(pcm.tobytes())
print('ok', np.abs(out).max())
