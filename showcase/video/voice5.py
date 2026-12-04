"""Expressive two-voice dialogue for the v7 video with Chatterbox (Resemble AI, MIT licence) on the GPU.

    video/.tts2/bin/python voice5.py    -> voice5.wav (97 s) + dialogue_timed.json (subtitle timings)

Each character's voice is cloned from a short reference clip (lena_ref.wav, prism_ref.wav), with
Chatterbox's emotion control: Lena moderately fed up, Prism very excited. Chatterbox is less
predictable than plain TTS, so every line is generated a few times with different seeds; each take is
transcribed with Whisper, and the take that says the words best and fits its slot is kept. A take
may be sped up by at most 1.25x, and may run up to 1 s into the pause before the next line.
"""
import json
import re
import subprocess
import sys

import numpy as np
import soundfile as sf
import torch
from chatterbox.tts import ChatterboxTTS
from faster_whisper import WhisperModel

SR_OUT, DUR, TRIES = 24000, 97.0, 4
CAST = {"L": dict(ref="lena_ref.wav", exaggeration=0.6, cfg_weight=0.45),
        "P": dict(ref="prism_ref.wav", exaggeration=0.9, cfg_weight=0.35)}
SPOKEN = [("PrismAI", "Prism A.I."), ("IBAN", "eye-ban"), ("VAT", "V.A.T."), ("PDFs", "P.D.F.s")]


def spoken(text):
    for a, b in SPOKEN:
        text = text.replace(a, b)
    return text


def words(s):
    s = s.lower().replace("a pertus", "apertus").replace("a-pertus", "apertus").replace("eye-ban", "iban").replace("v.a.t.", "vat").replace("p.d.f.s", "pdfs").replace("prism a.i.", "prismai")
    s = s.replace("600", "six hundred").replace("1.0", "one point zero").replace("5 p.m.", "five pm").replace("p.m.", "pm")
    return re.findall(r"[a-z']+", s)


def match(said, text):
    a, b = words(said), words(text)
    if not b:
        return 1.0
    hits = sum(1 for w in b if w in a)
    return hits / len(b) - 0.05 * max(0, len(a) - len(b) - 2)


def stretch(audio, sr, factor):
    if factor <= 1.0:
        return audio
    raw = subprocess.run(["ffmpeg", "-v", "error", "-f", "f32le", "-ar", str(sr), "-ac", "1", "-i", "-",
                          "-af", f"atempo={factor:.4f}", "-f", "f32le", "-"],
                         input=audio.astype(np.float32).tobytes(), capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.float32)


def trim(audio, sr):
    """Cut leading/trailing silence (Chatterbox often adds some)."""
    env = np.convolve(np.abs(audio), np.ones(int(sr * .02)) / int(sr * .02), mode="same")
    idx = np.where(env > 0.01 * env.max())[0]
    if not len(idx):
        return audio
    return audio[max(0, idx[0] - int(sr * .03)): idx[-1] + int(sr * .08)]


def to16k(audio, sr):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-f", "f32le", "-ar", str(sr), "-ac", "1", "-i", "-", "-ar", "16000", "-f", "f32le", "-"],
                         input=audio.astype(np.float32).tobytes(), capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.float32)


def pop(at):
    """A soft 'bloop' with a sparkle, for Prism popping out of the laptop."""
    n = int(.35 * SR_OUT); t = np.arange(n) / SR_OUT
    f = 300 + 900 * (t / t[-1]) ** .6
    s = np.sin(2 * np.pi * np.cumsum(f) / SR_OUT) * np.exp(-t * 9) * .5
    for k, fr in enumerate((2100, 2800, 3500)):
        i = int((.08 + k * .06) * SR_OUT); m = n - i
        s[i:] += np.sin(2 * np.pi * fr * np.arange(m) / SR_OUT) * np.exp(-np.arange(m) / SR_OUT * 25) * .12
    return int(at * SR_OUT), s.astype(np.float32)


def main():
    lines = json.load(open(sys.argv[1] if len(sys.argv) > 1 else "dialogue5.json"))
    tts = ChatterboxTTS.from_pretrained(device="cuda")
    sr = tts.sr
    asr = WhisperModel("small.en", device="cpu", compute_type="int8")
    track = np.zeros(int(DUR * SR_OUT), dtype=np.float32)
    timed = []
    for n, ln in enumerate(lines):
        nxt = lines[n + 1]["at"] if n + 1 < len(lines) else DUR
        room = max(ln["by"], min(nxt - 0.12, ln["by"] + 1.0)) - ln["at"]  # may run into the pause before the next line
        best = None
        for k in range(TRIES):
            torch.manual_seed(1000 * len(timed) + k)
            c = CAST[ln["who"]]
            wav = tts.generate(spoken(ln["text"]), audio_prompt_path=c["ref"], exaggeration=c["exaggeration"],
                               cfg_weight=c["cfg_weight"], temperature=0.8).squeeze(0).cpu().numpy()
            wav = trim(wav, sr)
            fac = max(1.0, len(wav) / sr / room)
            if fac > 1.25:
                print(f"   take {k}: {len(wav) / sr:.2f}s, too long for {room:.2f}s")
                continue
            wav = stretch(wav, sr, fac)
            said = " ".join(s.text for s in asr.transcribe(to16k(wav, sr), beam_size=5)[0])
            score = match(said, ln["text"]) - 0.2 * (fac - 1)
            print(f"   take {k}: {len(wav) / sr:.2f}s x{fac:.2f} score {score:.2f}  '{said.strip()[:70]}'")
            if best is None or score > best[0]:
                best = (score, wav, fac)
            if score >= 0.97 and fac == 1.0:
                break
        if best is None:
            sys.exit(f"no take fits for line at {ln['at']}s: shorten it")
        score, wav, fac = best
        if sr != SR_OUT:
            wav = np.frombuffer(subprocess.run(["ffmpeg", "-v", "error", "-f", "f32le", "-ar", str(sr), "-ac", "1", "-i", "-",
                                                "-ar", str(SR_OUT), "-f", "f32le", "-"], input=wav.astype(np.float32).tobytes(),
                                               capture_output=True, check=True).stdout, dtype=np.float32)
        secs = len(wav) / SR_OUT
        print(f"{ln['at']:5.1f} {ln['who']} kept {secs:.2f}s of {room:.2f} (x{fac:.2f}, score {score:.2f})  {ln['text'][:50]}")
        i = int(ln["at"] * SR_OUT)
        track[i:i + len(wav)] += wav[: len(track) - i]
        timed.append({**ln, "end": round(ln["at"] + secs, 2), "score": round(score, 2)})
    i, s = pop(30.3)
    track[i:i + len(s)] += s
    sf.write("voice5.wav", track / np.abs(track).max() * 0.89, SR_OUT)
    json.dump(timed, open("dialogue_timed.json", "w"), ensure_ascii=False, indent=1)
    print("voice5.wav + dialogue_timed.json written; lowest score", min(t["score"] for t in timed))


if __name__ == "__main__":
    main()
