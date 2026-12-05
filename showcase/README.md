# PrismAI showcase: comparison page, demo video, pitch deck

Everything here is presentation material for the Hack Apertus × Artificialy challenge. It does not
affect the pipeline or the submissions.

| Folder | What it is | How to work on it |
| --- | --- | --- |
| `comparison/` | One-page report comparing our rules pipeline, the team classifier and the merge: scores, experiments, remaining errors, next steps. Styled after a Swiss QR-bill payment slip. | Open `comparison/index.html` in a browser. Plain HTML/CSS/JS, no build. The data is in arrays at the bottom (`SUB`, `MG`, `SW`, `RR`, `ER`, `TM`): change a number there and the charts follow. |
| `video/` | **v10 (60 s, `PrismAI_v10_1min.mp4`)**: a 1-minute cut of v9 for the 5-minute final. It keeps 10 pieces of v9, cut only in pauses between lines: the boss's e-mail, the potato, the wrong account, Prism arriving, read / check / VAT stopped, the live desk with the blacklisted vendor, the perfect score, home on time, and the logo. Build: `python3 cut60.py` (needs v9, `voice5.wav`, `music4.wav`). v9 (97 s, `PrismAI_v9_laughs.mp4`): v8 with laughs: a sarcastic laugh at the boss's e-mail, a laugh at the potato invoice, Prism's chuckle when it arrives, a chuckle after "Show-off!", and a laugh at "I'm going home on time!". Made with Chatterbox-Turbo's `[laugh]`/`[chuckle]` tags; `voice5.py` keeps only takes where the laugh is actually heard, and caches kept takes in `voice_cache/`. Build as v7, output `PrismAI_v9_laughs.mp4`. v8 (`PrismAI_v8_elsinore.mp4`): v7 opening with who Lena is: an Elsinore Research AG nameplate (Accounts Payable, Basel) and an e-mail from her boss asking her to pay all 600 invoices before Monday; new opening lines. Build as v7, output name `PrismAI_v8_elsinore.mp4`. v7 (`PrismAI_v7_expressive.mp4`): v6 with expressive voices (Chatterbox, open source, emotion control; each line picked from several takes by a Whisper check), punchier lines (`dialogue5.json`), and the speech bubbles drawn on top of the live-desk recording. v6 (`PrismAI_v6_prism_agent.mp4`): a funny two-character story. Lena grumbles through 600 invoices until Prism, a cute prism agent, pops out of her laptop and explains reading, Apertus, the checks and the live desk. Two Kokoro voices, speech-bubble subtitles; sources `scene4.html`, `dialogue.json`, `voice4.py`, `music4.py`; storyboard in `video/STORYBOARD.md`. v5 (`PrismAI_v5_voice.mp4`): v4 with a narrated voice-over (Lena's Friday, the prism, the live desk, the score), made with the open-source Kokoro TTS on the GPU by `voice.py`; the music ducks under the voice. v4 (`PrismAI_v4_final.mp4`): v3 with the final public score, 1.00000 (tied for first). v3 (`PrismAI_v3_desk.mp4`): v2 plus a 22-second scene of the live desk app (real GPU scan time, fields marked green/red on the page), sources `scene3.html` + `music3.py` + `record_desk.py`. v2 (70 s, `PrismAI_v2_prism.mp4`, sources `scene2.html` + `music2.py`): why invoices are hard to read, the manual workflow and its errors, the 3D prism. v1: 53-second paper-craft demo video (`PrismAI_to_pay_or_not_to_pay.mp4`, 1080p) and its sources. | `scene.html` draws every frame from a time `t` (`setT(t)`); `render.py` screenshots it with headless Chrome and pipes the frames to ffmpeg; `music.py` writes the original soundtrack. See below. |
| `pitch-deck/` | The 10 slides of the pitch (HTML per slide + shared `deck.css`, speaker notes in each `<aside>`). | The editable deck lives as a Claude artifact (ask Ahmad for the link); these files are a copy for review and diffs. Fill the bracketed placeholders before presenting. |

## Rendering the video

```bash
cd showcase/video
uv run --with numpy python music.py                       # writes music.wav
uv run --with playwright python render.py ../prismAILogo.jpeg 0.950 stills 3,23,27.6   # quick stills
uv run --with playwright python render.py ../prismAILogo.jpeg 0.950 video              # silent.mp4, ~5 min
ffmpeg -i silent.mp4 -i music.wav -c:v copy -c:a aac -b:a 192k -shortest PrismAI_to_pay_or_not_to_pay.mp4
```

`render.py` uses the system Chrome (`/usr/bin/google-chrome`); change `executable_path` if yours lives
elsewhere. The second argument is the score shown on the leaderboard scene. Captions and timing are
the `CAPS` and `SCENES` arrays at the end of `scene.html`.

## Ideas to improve

- Comparison page: add the 2-shot deterministic pipeline (public 0.99507) as a third method, and its
  full 400-invoice train score.
- Video: voice-over, a shot of the real QR-bill, the final score once the leaderboard closes.
- Deck: fill `[names]`, the merged score on slide 6 and the kept switches on slide 7.

v2: `uv run --with numpy python music2.py`, then
`uv run --with playwright python render.py ../prismAILogo.jpeg 0.998 video - scene2.html` (the fifth argument picks the scene file).

v3: start the desk (`.venv/bin/python -m demo.app` on branch `exp/final-analysis`), record it with
`record_desk.py` (Chrome screencast, 1920x1080), encode the frames at 30 fps, render
`scene3.html` + `music3.py`, then overlay the recording into the frame at x 224, y 196, 1472x828,
from 53.2 s to 74.8 s:
`ffmpeg -i silent.mp4 -i desk_clip.mp4 -i music3.wav -filter_complex "[1:v]setpts=PTS+53.2/TB[d];[0:v][d]overlay=224:196:enable='between(t,53.2,74.8)':eof_action=pass[v]" -map "[v]" -map 2:a -c:a aac PrismAI_v4_final.mp4`

### Voice-over (v5)

```bash
uv venv -p 3.12 .tts && uv pip install -p .tts/bin/python kokoro soundfile en_core_web_sm@https://github.com/explosion/spacy-models/releases/download/en_core_web_sm-3.8.0/en_core_web_sm-3.8.0-py3-none-any.whl
.tts/bin/python voice.py      # voice.wav: each line placed in its scene, sped up at most 1.18x to fit
ffmpeg -i PrismAI_v4_final.mp4 -i voice.wav -filter_complex "[1:a]aresample=48000,pan=stereo|c0=c0|c1=c0,highpass=f=80,acompressor=threshold=-20dB:ratio=3:attack=5:release=120,volume=1.6,asplit=2[vo][sc];[0:a]volume=0.55[mu];[mu][sc]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=350[duck];[duck][vo]amix=inputs=2:duration=first:normalize=0,loudnorm=I=-15:TP=-1.5:LRA=11[a]" -map 0:v -map "[a]" -c:v copy -c:a aac -b:a 192k PrismAI_v5_voice.mp4
```

The voice is synthetic (Kokoro-82M, Apache-2.0, voice `af_heart`). The mix was checked by transcribing it with Whisper.

### Video v6 (Prism the agent)

```bash
.tts/bin/python voice4.py        # voice4.wav + dialogue_timed.json, from dialogue.json
python3 music4.py                # music4.wav (97 s)
uv run --with playwright python render.py ../prismAILogo.jpeg 1.0 video - scene4.html
ffmpeg -i silent.mp4 -i desk_clip.mp4 -i music4.wav -i voice4.wav -filter_complex "[1:v]setpts=PTS+58.2/TB[d];[0:v][d]overlay=224:196:enable='between(t,58.2,79.8)':eof_action=pass[v];[3:a]aresample=48000,pan=stereo|c0=c0|c1=c0,highpass=f=80,acompressor=threshold=-20dB:ratio=3:attack=5:release=120,volume=1.6,asplit=2[vo][sc];[2:a]volume=0.55[mu];[mu][sc]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=350[duck];[duck][vo]amix=inputs=2:duration=first:normalize=0,loudnorm=I=-15:TP=-1.5:LRA=11[a]" -map "[v]" -map "[a]" -c:v libx264 -crf 18 -pix_fmt yuv420p -c:a aac -b:a 192k -shortest PrismAI_v6_prism_agent.mp4
```
To change a line, edit `dialogue.json` and rerun all four steps; the subtitles follow the real voice timings.

### Video v7 (expressive voices)

```bash
uv venv -p 3.11 .tts2 && uv pip install -p .tts2/bin/python chatterbox-tts faster-whisper "setuptools<80"
# the laughs need Chatterbox-Turbo: HF_HUB_DISABLE_XET=1 python -c "from huggingface_hub import snapshot_download; snapshot_download('ResembleAI/chatterbox-turbo', allow_patterns=['t3_turbo_v1.safetensors','s3gen_meanflow.safetensors','ve.safetensors','*.json','*.txt','*.pt','*.yaml'])"
.tts2/bin/python voice5.py                     # voice5.wav + dialogue_timed.json, from dialogue5.json; voices cloned from lena_ref.wav / prism_ref.wav
uv run --with playwright python render.py ../prismAILogo.jpeg 1.0 overlay 58.2,79.8 scene4.html   # subs.mov: bubbles over the desk clip
uv run --with playwright python render.py ../prismAILogo.jpeg 1.0 video - scene4.html             # silent.mp4
ffmpeg -i silent.mp4 -i desk_clip.mp4 -i subs.mov -i music4.wav -i voice5.wav -filter_complex "[1:v]setpts=PTS+58.2/TB[d];[0:v][d]overlay=224:196:enable='between(t,58.2,79.8)':eof_action=pass[v1];[2:v]setpts=PTS+58.2/TB[s];[v1][s]overlay=0:0:enable='between(t,58.2,79.8)':eof_action=pass[v];[4:a]aresample=48000,pan=stereo|c0=c0|c1=c0,highpass=f=80,acompressor=threshold=-20dB:ratio=3:attack=5:release=120,volume=1.6,asplit=2[vo][sc];[3:a]volume=0.55[mu];[mu][sc]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=350[duck];[duck][vo]amix=inputs=2:duration=first:normalize=0,loudnorm=I=-15:TP=-1.5:LRA=11[a]" -map "[v]" -map "[a]" -c:v libx264 -crf 18 -pix_fmt yuv420p -c:a aac -b:a 192k -shortest PrismAI_v9_laughs.mp4
```
