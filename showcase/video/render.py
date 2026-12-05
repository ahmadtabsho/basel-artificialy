"""Render scene.html frame by frame with headless Chrome and pipe JPEGs into ffmpeg."""
import base64, subprocess, sys, pathlib
from playwright.sync_api import sync_playwright

here = pathlib.Path(__file__).parent
logo = base64.b64encode(pathlib.Path(sys.argv[1]).read_bytes()).decode()
final = sys.argv[2]
mode = sys.argv[3]  # "stills" or "video"
html = (here / (sys.argv[5] if len(sys.argv) > 5 else "scene.html")).read_text().replace("__LOGO__", "data:image/jpeg;base64," + logo).replace("__FINAL__", final).replace("__LINES__", (here / "dialogue_timed.json").read_text() if (here / "dialogue_timed.json").exists() else "[]")
(here / "built.html").write_text(html)
FPS = 30
with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--force-color-profile=srgb"])
    pg = b.new_page(viewport={"width": 1920, "height": 1080})
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto((here / "built.html").as_uri())
    pg.wait_for_function("document.fonts.ready.then(()=>true)")
    pg.wait_for_timeout(800)
    if errs: print("JS errors:", errs); sys.exit(1)
    if mode == "overlay":  # transparent subtitle layer for seconds a..b (argv[4] = "a,b") -> subs.mov
        a, bb = [float(x) for x in sys.argv[4].split(",")]
        pg.evaluate("SUBS_ONLY = true; document.body.style.background = 'transparent'; document.documentElement.style.background = 'transparent'; document.getElementById('grain').style.display = 'none'")
        ff = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "image2pipe", "-framerate", str(FPS), "-i", "-",
                               "-c:v", "qtrle", "-pix_fmt", "argb", str(here / "subs.mov")], stdin=subprocess.PIPE)
        for i in range(int(round((bb - a) * FPS))):
            pg.evaluate(f"setT({a + i / FPS})")
            ff.stdin.write(pg.screenshot(type="png", omit_background=True))
        ff.stdin.close(); ff.wait()
    elif mode == "stills":
        for t in [float(x) for x in sys.argv[4].split(",")]:
            pg.evaluate(f"setT({t})"); pg.screenshot(path=str(here / f"still_{t:05.1f}.jpg"), type="jpeg", quality=85)
    else:
        dur = pg.evaluate("DUR"); n = int(dur * FPS)
        ff = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "image2pipe", "-framerate", str(FPS), "-i", "-",
                               "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p", str(here / "silent.mp4")], stdin=subprocess.PIPE)
        for i in range(n):
            pg.evaluate(f"setT({i / FPS})")
            ff.stdin.write(pg.screenshot(type="jpeg", quality=93))
            if i % 150 == 0: print(f"frame {i}/{n}", flush=True)
        ff.stdin.close(); ff.wait()
    if errs: print("JS errors:", errs)
    b.close()
print("done")
