"""Two-voice dialogue for the v6 video: Lena and Prism, the PrismAI agent (Kokoro TTS, open source).

    video/.tts/bin/python voice4.py     -> voice4.wav (97 s) + dialogue_timed.json (for the subtitles)

Lines come from dialogue.json: start second, latest end second, speaker, text. A line that would run
past its slot is spoken a little faster (at most 1.2x); one that still does not fit stops the build.
Prism's voice is Kokoro's playful `am_puck`, pitched up for a small, cheerful agent.
"""
import json
import subprocess
import sys

import numpy as np
import soundfile as sf
from kokoro import KPipeline

SR, DUR = 24000, 97.0
VOICES = {"L": ("af_heart", 1.0), "P": ("am_puck", 1.22)}  # voice, pitch factor
SPOKEN = [("PrismAI", "Prism A.I."), ("IBAN", "eye-ban"), ("VAT", "[VAT](/vˈi ˈA tˈi/)"),
          ("Apertus", "[Apertus](/əpˈɜɹtəs/)"), ("PDFs", "P.D.F.s")]


def spoken(text):
    for a, b in SPOKEN:
        text = text.replace(a, b)
    return text


def pitch(audio, factor):
    """Raise the pitch by `factor` and keep the length (ffmpeg asetrate + atempo)."""
    if factor == 1.0:
        return audio
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", "-",
         "-af", f"asetrate={SR * factor:.0f},aresample={SR},atempo={1 / factor:.4f}", "-f", "f32le", "-"],
        input=audio.astype(np.float32).tobytes(), capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.float32)


def say(pipe, who, text, speed):
    voice, factor = VOICES[who]
    audio = np.concatenate([np.asarray(a, dtype=np.float32) for _, _, a in pipe(spoken(text), voice=voice, speed=speed)])
    return pitch(audio, factor)


def pop(at):
    """A soft 'bloop' with a sparkle, for Prism popping out of the laptop."""
    n = int(.35 * SR); t = np.arange(n) / SR
    f = 300 + 900 * (t / t[-1]) ** .6
    s = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 9) * .5
    for k, fr in enumerate((2100, 2800, 3500)):
        i = int((.08 + k * .06) * SR); m = n - i
        s[i:] += np.sin(2 * np.pi * fr * np.arange(m) / SR) * np.exp(-np.arange(m) / SR * 25) * .12
    return int(at * SR), s.astype(np.float32)


def main():
    lines = json.load(open("dialogue.json"))
    pipe = KPipeline(lang_code="a", device="cuda")
    track = np.zeros(int(DUR * SR), dtype=np.float32)
    timed = []
    for ln in lines:
        room = ln["by"] - ln["at"]
        speed = 1.0
        audio = say(pipe, ln["who"], ln["text"], speed)
        while len(audio) / SR > room and speed < 1.2:
            speed = round(min(1.2, speed + 0.03), 2)
            audio = say(pipe, ln["who"], ln["text"], speed)
        secs = len(audio) / SR
        print(f"{ln['at']:5.1f}-{ln['by']:5.1f} {ln['who']} {secs:5.2f}s of {room:5.2f} speed {speed:.2f}  {ln['text'][:55]}")
        if secs > room + 0.05:
            sys.exit(f"line at {ln['at']}s is {secs - room:.2f}s too long: shorten it")
        i = int(ln["at"] * SR)
        track[i:i + len(audio)] += audio
        timed.append({**ln, "end": round(ln["at"] + secs, 2)})
    i, s = pop(30.3)
    track[i:i + len(s)] += s
    sf.write("voice4.wav", track / np.abs(track).max() * 0.89, SR)
    json.dump(timed, open("dialogue_timed.json", "w"), ensure_ascii=False, indent=1)
    print("voice4.wav + dialogue_timed.json written")


if __name__ == "__main__":
    main()
