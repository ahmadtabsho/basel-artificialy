"""Voice-over for PrismAI_v4_final.mp4: Kokoro (open-source TTS, Apache-2.0) on the GPU.

    video/.tts/bin/python voice.py        -> voice.wav (92 s, each line placed in its scene)

Each line has the second it starts and the second its scene ends. A line that would run past
its scene is spoken a little faster (at most 1.18x); one that still does not fit stops the build.
"""
import sys

import numpy as np
import soundfile as sf
from kokoro import KPipeline

SR = 24000
DUR = 92.0
VOICE = "af_heart"

# (start s, must end by s, text). Spelled for the voice: "Prism A.I.", "eye-ban", "[VAT](/vˈi ˈA tˈi/)".
LINES = [
    (0.5, 6.0, "Meet Lena. Friday, five p.m. Six hundred invoices still to pay."),
    (6.4, 16.0, "Some are scans. Some are photos. Four languages. And one was clearly printed by a potato. "
                "Is that a zero, or the letter O? Nobody knows."),
    (16.4, 30.0, "So Lena does it by hand. Open. Read. Type. Check the eye-ban. Check the [VAT](/vˈi ˈA tˈi/) Six hundred times. "
                 "By invoice three hundred, her coffee is cold, her eyes are square, and one wrong digit pays a fraudster."),
    (30.3, 35.0, "So Lena does something smart. She hands the pile to Prism A.I."),
    (35.5, 53.0, "Every invoice goes through the prism. The page is read in half a second. "
                 "[Apertus](/əpˈɛɹtʊs/), the Swiss open model, pulls out every field, exactly as printed. "
                 "Then the company's own books check it. Known vendor? Paid before? Does the [VAT](/vˈi ˈA tˈi/) add up? "
                 "This one doesn't. Nice try. Stopped."),
    (53.5, 75.0, "This is the Prism A.I. desk, live. An invoice lands. Green means checked and fine. "
                 "Red means somebody got creative. Scan, read, check, decide: a few seconds per invoice. "
                 "Six hundred of them? Done before Lena's coffee cools down. "
                 "And she still has the last word. She just stops typing, and starts deciding."),
    (75.5, 81.0, "The result? A perfect public score. One point zero. Tied for first."),
    (81.4, 87.0, "Lena goes home on time. The fraudsters? Not so much."),
    (87.4, 92.0, "Prism A.I. Pay the honest ones. Stop the rest."),
]


def say(pipe, text, speed):
    parts = [np.asarray(audio, dtype=np.float32) for _, _, audio in pipe(text, voice=VOICE, speed=speed)]
    return np.concatenate(parts)


def main():
    pipe = KPipeline(lang_code="a", device="cuda")
    track = np.zeros(int(DUR * SR), dtype=np.float32)
    for start, end, text in LINES:
        room = end - start - 0.15
        speed = 1.0
        audio = say(pipe, text, speed)
        while len(audio) / SR > room and speed < 1.18:
            speed = round(min(1.18, speed + 0.03), 2)
            audio = say(pipe, text, speed)
        secs = len(audio) / SR
        print(f"{start:5.1f}-{end:5.1f}  {secs:5.2f}s of {room:5.2f}  speed {speed:.2f}  {text[:60]}")
        if secs > room + 0.05:
            sys.exit(f"line at {start}s is {secs - room:.2f}s too long: shorten it")
        i = int(start * SR)
        track[i:i + len(audio)] += audio
    peak = np.abs(track).max()
    sf.write("voice.wav", track / peak * 0.89, SR)
    print("voice.wav written")


if __name__ == "__main__":
    main()
