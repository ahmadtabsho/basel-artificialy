"""A 1-minute cut of the v9 video for the 5-minute final: keeps 10 pieces of v9, cut only in pauses between lines.

    python3 cut60.py   -> PrismAI_v10_1min.mp4   (needs PrismAI_v9_laughs.mp4, voice5.wav, music4.wav)

Video, voice and music are cut at the same points; the voice and music get 60 ms fades at each cut, then the
voice is mixed over the ducked music as in v9.
"""
import subprocess
KEEP = [(0.0, 7.65), (10.0, 16.25), (23.8, 28.2), (30.0, 35.15), (40.1, 52.9),
        (58.3, 62.7), (63.8, 70.7), (80.1, 85.6), (86.2, 88.5), (92.3, 97.0)]
F = 0.06
total = sum(b - a for a, b in KEEP)
parts = []
for i, (a, b) in enumerate(KEEP):
    d = b - a
    parts.append(f"[0:v]trim={a}:{b},setpts=PTS-STARTPTS[v{i}]")
    for s, n in ((1, "o"), (2, "m")):
        parts.append(f"[{s}:a]atrim={a}:{b},asetpts=PTS-STARTPTS,afade=t=in:d={F},afade=t=out:st={d - F:.3f}:d={F}[{n}{i}]")
n = len(KEEP)
parts.append("".join(f"[v{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=0,fade=t=out:st={total - 0.6:.2f}:d=0.6[v]")
parts.append("".join(f"[o{i}]" for i in range(n)) + f"concat=n={n}:v=0:a=1[vox]")
parts.append("".join(f"[m{i}]" for i in range(n)) + f"concat=n={n}:v=0:a=1[mus]")
parts.append("[vox]aresample=48000,pan=stereo|c0=c0|c1=c0,highpass=f=80,acompressor=threshold=-20dB:ratio=3:attack=5:release=120,"
             "volume=1.6,asplit=2[vo][sc];[mus]aresample=48000,volume=0.55[mu];"
             "[mu][sc]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=350[duck];"
             f"[duck][vo]amix=inputs=2:duration=first:normalize=0,loudnorm=I=-15:TP=-1.5:LRA=11,afade=t=out:st={total - 0.8:.2f}:d=0.8[a]")
subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", "PrismAI_v9_laughs.mp4", "-i", "voice5.wav", "-i", "music4.wav",
                "-filter_complex", ";".join(parts), "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-crf", "18",
                "-preset", "medium", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "PrismAI_v10_1min.mp4"], check=True)
print(f"PrismAI_v10_1min.mp4: {total:.2f} s")
