import base64, time, json
from playwright.sync_api import sync_playwright
URL="http://localhost:8765/?ids=doc-0b5cf9cdbd23,doc-04eb38afe645,doc-00429da844c7&pace=0.7&auto=1"
frames=[]
with sync_playwright() as p:
    b=p.chromium.launch(executable_path="/usr/bin/google-chrome")
    pg=b.new_page(viewport={"width":1600,"height":900},device_scale_factor=1.2)
    cdp=pg.context.new_cdp_session(pg)
    def on_frame(ev):
        frames.append((ev["metadata"]["timestamp"], ev["data"])); cdp.send("Page.screencastFrameAck",{"sessionId":ev["sessionId"]})
    cdp.on("Page.screencastFrame", on_frame)
    pg.goto("http://localhost:8765/"); pg.wait_for_timeout(500)
    cdp.send("Page.startScreencast",{"format":"jpeg","quality":92,"maxWidth":1920,"maxHeight":1080,"everyNthFrame":1})
    pg.goto(URL)
    pg.wait_for_function("document.querySelectorAll('#ledger tbody tr').length>=3",timeout=120000)
    pg.wait_for_timeout(2600)
    cdp.send("Page.stopScreencast"); b.close()
t0=frames[0][0]; lines=[]
for i,(t,d) in enumerate(frames):
    open(f"cast/f{i:05d}.jpg","wb").write(base64.b64decode(d))
for i,(t,d) in enumerate(frames):
    dur=(frames[i+1][0]-t) if i+1<len(frames) else 0.5
    lines.append(f"file 'f{i:05d}.jpg'\nduration {dur:.4f}")
lines.append(f"file 'f{len(frames)-1:05d}.jpg'")
open("cast/list.txt","w").write("\n".join(lines))
print(len(frames),"frames over",round(frames[-1][0]-t0,1),"s")
