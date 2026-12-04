import sys, json, re, warnings; warnings.filterwarnings("ignore")
sys.path.insert(0, __file__.rsplit("scripts", 1)[0])
from elsinore import ingest, extract
doc, pat = sys.argv[1], sys.argv[2]
r = json.load(open(f"cache/extract/{doc}.json", encoding="utf-8"))
keys = sys.argv[3].split(",") if len(sys.argv) > 3 else []
print("=====", doc, {k: r["spans"].get(k) for k in keys})
t = extract.all_text(ingest.load(doc))
for l in t.splitlines():
    if re.search(pat, l, re.I): print("   ", l[:160])
