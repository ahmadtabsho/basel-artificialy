"""Re-run extraction (with the rescue pass) for documents that still have missing mandatory fields."""
import json
import sys
import warnings
from concurrent.futures import ThreadPoolExecutor

warnings.filterwarnings("ignore")
sys.path.insert(0, __file__.rsplit("scripts", 1)[0])
from elsinore import config, extract  # noqa: E402

if __name__ == "__main__":
    todo = []
    for p in config.EXTRACT_CACHE.glob("*.json"):
        r = json.loads(p.read_text(encoding="utf-8"))
        if extract._missing(r["extraction"]) and not r["aux"].get("digital"):
            todo.append(p.stem)
    print(f"[rescue] {len(todo)} documents with missing fields")
    with ThreadPoolExecutor(8) as ex:
        res = list(ex.map(lambda d: extract.extract_doc(d, overwrite=True), todo))
    still = sum(bool(extract._missing(r["extraction"])) for r in res)
    print(f"[rescue] done; {still} still have missing fields (genuinely blank or unreadable)")
