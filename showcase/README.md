# PrismAI showcase: comparison page, demo video, pitch deck

Everything here is presentation material for the Hack Apertus × Artificialy challenge. It does not
affect the pipeline or the submissions.

| Folder | What it is | How to work on it |
| --- | --- | --- |
| `comparison/` | One-page report comparing our rules pipeline, the team classifier and the merge: scores, experiments, remaining errors, next steps. Styled after a Swiss QR-bill payment slip. | Open `comparison/index.html` in a browser. Plain HTML/CSS/JS, no build. The data is in arrays at the bottom (`SUB`, `MG`, `SW`, `RR`, `ER`, `TM`): change a number there and the charts follow. |
| `video/` | **v4 (92 s, `PrismAI_v4_final.mp4`)**: v3 with the final public score, 1.00000 (tied for first). v3 (`PrismAI_v3_desk.mp4`): v2 plus a 22-second scene of the live desk app (real GPU scan time, fields marked green/red on the page), sources `scene3.html` + `music3.py` + `record_desk.py`. v2 (70 s, `PrismAI_v2_prism.mp4`, sources `scene2.html` + `music2.py`): why invoices are hard to read, the manual workflow and its errors, the 3D prism. v1: 53-second paper-craft demo video (`PrismAI_to_pay_or_not_to_pay.mp4`, 1080p) and its sources. | `scene.html` draws every frame from a time `t` (`setT(t)`); `render.py` screenshots it with headless Chrome and pipes the frames to ffmpeg; `music.py` writes the original soundtrack. See below. |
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
