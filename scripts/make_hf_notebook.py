"""Writes notebooks/hf_pipeline.ipynb. Edit the cells here, then run: python scripts/make_hf_notebook.py"""

import json
from pathlib import Path

CELLS: list[tuple[str, str]] = []


def md(text: str) -> None:
    CELLS.append(("markdown", text))


def code(text: str) -> None:
    CELLS.append(("code", text))


md(r"""
# 🧾 To Pay, or Not to Pay: the full pipeline, explained step by step

This notebook runs our whole system on a **Hugging Face Space (JupyterLab)** or on your PC.
Run the cells **from top to bottom**. Every cell has a short explanation above it.

### The big picture

```
 invoice PDF
     │
     ├─► 1. QR-bill decoder ──► IBAN, reference, vendor name + address, currency, amount  (exact, no AI)
     │
     ├─► 2. OCR (Docling) ────► the page as text  (+ a high-resolution re-read of headers/footers
     │                                              when the vendor UID is missing)
     │
     ├─► 3. Apertus (LLM) ────► reads the text and fills in the invoice form as JSON
     │
     ├─► 4. Clean-up (code) ──► fixes formats: UID, street / house number, reference, IBAN
     │
     └─► 5. Rules (code) ─────► checks against the company database ──► pay / not_pay + the reason
```

**Why this split?** Apertus is good at *reading*, while plain code is reliable at *checking*.
A payment system must be predictable, so every decision comes from a rule we can explain.

### Things you need before you start
* The secrets `LLM_API_KEY`, `LLM_BASE_URL`, `LLM_NAME`, `KAGGLE_API_TOKEN`
  (+ `GITHUB_TOKEN` while the GitHub repo is private), either as **Space secrets**
  or in a **`.env` file uploaded to `/data/.env`** (the private bucket)
* A **storage bucket** mounted at `/data` (so a restart loses nothing)
* Hardware: the free CPU works. A GPU makes Docling faster but is not required.

> 💾 **Nothing is computed twice.** Every step saves its result per invoice in `/data/artifacts`.
> If the Space restarts or a cell crashes, just run the cells again: they continue where they stopped.
""")

md(r"""
## ⚙️ Step 0: Settings (the only cell you normally edit)

| Setting | What it does |
|---|---|
| `BRANCH` | Which version of our code on GitHub to use |
| `LLM_MODEL` | `apertus-v1-5-70b` (best), `apertus-v1-5-8b` (faster), or the `-thinking` variants |
| `OCR_BACKEND` | `docling` (best), `textlayer` (baseline: digital PDFs only) |
| `WORKERS` | How many invoices are sent to Apertus at the same time |
| `QUICK_TEST` | `True` = only the 44-invoice dev sample of train (≈5 min). `False` = all 400 |
| `SUBMIT_TO_KAGGLE` | `True` = upload `submission.csv` to Kaggle at the end (counts toward your daily limit!) |
""")
code(r"""
REPO_URL = "https://github.com/ahmadtabsho/basel-artificialy.git"
BRANCH = "feat/pipeline-v1"

LLM_MODEL = "apertus-v1-5-70b"
OCR_BACKEND = "docling"
WORKERS = 8

QUICK_TEST = False
SUBMIT_TO_KAGGLE = False
SUBMISSION_MESSAGE = "docling + QR + apertus-70b + rules"
""")

md(r"""
## 📦 Step 1: Install everything

What this cell does:
1. Works out **where it runs** (HF Space, Colab, or your PC).
2. On HF, points all saved data at the **storage bucket `/data`**:
   * `/data/competition`: the invoices and the company database (downloaded once)
   * `/data/artifacts`: the saved result of every step, for every invoice
   * `/data/hf_cache`: downloaded AI models (Docling's layout and OCR models)
3. **Downloads our code** from GitHub (or updates it if it is already there).
4. **Installs** the Python packages. The first time takes a few minutes (PyTorch is big).

You can run it again safely: it skips what is already done.
""")
code(r"""
import os, sys, subprocess, pathlib, importlib.util, shutil

def runtime():
    if os.environ.get("SPACE_ID"): return "hf"
    if os.environ.get("COLAB_RELEASE_TAG"): return "colab"
    return "local"
RUNTIME = runtime()

# Where things that must survive a restart are kept
PERSIST = pathlib.Path("/data") if RUNTIME == "hf" and pathlib.Path("/data").is_dir() else None
if PERSIST:
    os.environ["APAY_DATA_DIR"] = str(PERSIST / "competition")
    os.environ["APAY_ARTIFACTS_DIR"] = str(PERSIST / "artifacts")
    os.environ["HF_HOME"] = str(PERSIST / "hf_cache")
elif RUNTIME == "hf":
    print("⚠️  No storage bucket at /data: results are lost when the Space restarts.")

# Our code: find it (running inside the repo) or clone it
def find_root():
    for p in [pathlib.Path.cwd(), *pathlib.Path.cwd().parents]:
        if (p / "src" / "apay").exists():
            return p
# Secrets: Space secrets first; otherwise a `.env` file uploaded to the private bucket (/data/.env)
# or next to this notebook. Values already set are never overwritten, and nothing is printed.
def load_env_file(path):
    if not path.is_file():
        return []
    loaded = []
    for line in path.read_text().splitlines():
        line = line.strip().removeprefix("export ")
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            key, value = key.strip(), value.strip().strip("'\"")
            if value and not os.environ.get(key):
                os.environ[key] = value
                loaded.append(key)
    return loaded
for env_file in [pathlib.Path("/data/.env"), pathlib.Path.cwd() / ".env", pathlib.Path.home() / ".env"]:
    if keys := load_env_file(env_file):
        print(f"🔑 loaded {', '.join(keys)} from {env_file}")
if not os.environ.get("GITHUB_TOKEN"):
    import getpass
    os.environ["GITHUB_TOKEN"] = getpass.getpass("GitHub token (Enter to skip if the repo is public): ")

# A private repo needs a GitHub token (read-only is enough).
# It is sent as a header, so it never appears in a URL, in .git/config or in an error message.
import base64
def git(*args):
    auth = []
    if os.environ.get("GITHUB_TOKEN"):
        basic = base64.b64encode(f"x-access-token:{os.environ['GITHUB_TOKEN']}".encode()).decode()
        auth = ["-c", f"http.https://github.com/.extraheader=AUTHORIZATION: basic {basic}"]
    r = subprocess.run(["git", *auth, *args], capture_output=True, text=True)
    if r.returncode:
        hint = "" if os.environ.get("GITHUB_TOKEN") else (
            "\n→ The repo is private: add a Space secret GITHUB_TOKEN, or make the repo public.")
        raise RuntimeError(f"git {args[0]} failed: {r.stderr.strip()}{hint}")
    return r.stdout

ROOT = find_root()
if ROOT is None:
    ROOT = pathlib.Path.home() / "basel-artificialy"
    if not ROOT.exists():
        git("clone", "-q", "--branch", BRANCH, REPO_URL, str(ROOT))
if RUNTIME != "local":
    git("-C", str(ROOT), "fetch", "-q", "origin", BRANCH)
    git("-C", str(ROOT), "checkout", "-q", BRANCH)
    git("-C", str(ROOT), "reset", "-q", "--hard", f"origin/{BRANCH}")
os.chdir(ROOT)

# Our code needs Python >= 3.12. If this kernel is older, build a 3.12 environment with uv
# and register it as a Jupyter kernel; then switch to it (Kernel → Change Kernel) and rerun.
if sys.version_info < (3, 12):
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "uv"], check=True)
    uv = shutil.which("uv") or str(pathlib.Path(sys.executable).parent / "uv")
    venv = pathlib.Path.home() / "apay-venv"
    subprocess.run([uv, "venv", "--python", "3.12", str(venv)], check=True)
    py = str(venv / "bin" / "python")
    subprocess.run([uv, "pip", "install", "-q", "--python", py, "-e", ".[docling]", "ipykernel", "kaggle"], check=True)
    subprocess.run([py, "-m", "ipykernel", "install", "--user", "--name", "apay312",
                    "--display-name", "apay (Python 3.12)"], check=True)
    raise SystemExit(f"Python {sys.version.split()[0]} is too old. Installed a 3.12 kernel: choose "
                     "Kernel → Change Kernel → 'apay (Python 3.12)', then run the notebook from the top.")

# Packages (uv is much faster than pip when available)
PIP = (["uv", "pip", "install", "-q", "--python", sys.executable] if shutil.which("uv")
       else [sys.executable, "-m", "pip", "install", "-q"])
needed = ["apay", "pymupdf", "zxingcpp", "openai", "docling", "json_repair"]
if any(importlib.util.find_spec(m) is None for m in needed):
    subprocess.run(PIP + ["-e", ".[docling]"], check=True)
    importlib.invalidate_caches()
for p in (ROOT, ROOT / "src"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
print(f"✅ runtime={RUNTIME}  code={ROOT} @ {commit}  python={sys.version.split()[0]}")
""")

md(r"""
## 🔑 Step 2: Check the secrets

On HF, the Space secrets become **environment variables**. This cell checks they are all
there **without printing them**, then sends one tiny test question to Apertus.
If something is missing, add it under *Space → Settings → Variables and secrets* and **restart** the Space.
""")
code(r"""
os.environ["LLM_NAME"] = LLM_MODEL          # the model chosen in Step 0
os.environ["APAY_OCR_BACKEND"] = OCR_BACKEND

for name in ["LLM_API_KEY", "LLM_BASE_URL", "LLM_NAME", "KAGGLE_API_TOKEN", "GITHUB_TOKEN"]:
    print(f"{'✅' if os.environ.get(name) else '❌ MISSING'}  {name}")

from apay.llm import client
from apay.config import settings
reply = client().chat.completions.create(
    model=settings().llm_name, messages=[{"role": "user", "content": "Say OK."}], max_tokens=5)
print("Apertus says:", reply.choices[0].message.content)
""")

md(r"""
## 📥 Step 3: Get the data

Downloads the competition data from Kaggle **once** (into the bucket on HF):
* `train/`: 400 invoices **with** the right answers (`train.csv`). We use these to measure ourselves.
* `test/`: 200 invoices **without** answers. These are what Kaggle scores.
* `elsinore.sqlite`: the company database (vendors, blacklist, already-paid invoices).
""")
code(r"""
from apay.config import settings
DATA = settings().data_dir
if not (DATA / "train.csv").exists():
    DATA.mkdir(parents=True, exist_ok=True)
    subprocess.run(PIP + ["kaggle"], check=True)
    subprocess.run(["kaggle", "competitions", "download", "hackapertus-artificialy", "-p", str(DATA)], check=True)
    import zipfile
    z = DATA / "hackapertus-artificialy.zip"
    zipfile.ZipFile(z).extractall(DATA)
    z.unlink()
print("📂", DATA, {s: len(list((DATA / s).glob("*.pdf"))) for s in ("train", "test")})
""")

md(r"""
## 👀 Step 4: Look at one invoice (optional)

To see what the system works with. Most invoices are **phone photos** or **scans**, and
many carry a **Swiss QR-bill** on the last page.
""")
code(r"""
from apay import documents
from IPython.display import display
EXAMPLE = documents.list_ids(DATA / "train")[4]
doc = documents.load(DATA / "train" / f"{EXAMPLE}.pdf", dpi=60)
print(EXAMPLE, "| pages:", len(doc.pages), "| digital text layer:", doc.is_digital)
for page in doc.pages:
    display(page.image)
""")

md(r"""
## 🧪 Step 5: Run the pipeline on TRAIN and measure the score

We run on the training invoices because **there we know the right answers**, so we can compute
the same score Kaggle would give.

The steps run in order, and each one saves its result:
1. **QR + OCR**: decode the QR-bill and turn every page into text (Docling: ≈5 s per invoice on CPU)
2. **Footer OCR**: only for invoices where no vendor UID was found, re-read headers/footers at 300 dpi
3. **Extraction**: Apertus fills in the JSON form (≈1-3 s per invoice, `WORKERS` at a time)
4. **Decision**: the rules check everything against the company database

⏱️ The first full run of 400 invoices takes about **35 minutes on CPU**; reruns take seconds.
""")
code(r"""
import logging
from utils.logging_setup import setup_logger
setup_logger(level="WARNING")
logging.getLogger("RapidOCR").setLevel(logging.ERROR)

from apay.pipeline import run, write_submission
from apay.evaluate import score, dev_ids, log_experiment, field_errors, decision_errors

train = run("train", ocr_backend=OCR_BACKEND, workers=WORKERS,
            ids=dev_ids() if QUICK_TEST else None)
print(f"✅ {len(train)} invoices processed")
""")

md(r"""
### How good is it?

* **extraction**: how well we *read* (weighted share of fields exactly right)
* **classification**: how well we *decide* pay / not_pay (balanced accuracy)
* **product** = extraction × classification = **the leaderboard score**

Two numbers matter:
* **all**: every invoice we ran
* **held-out**: only the invoices we **never looked at** while building the system.
  This is the honest estimate of the Kaggle score. The 44-invoice dev sample was used for tuning.
""")
code(r"""
import pandas as pd
result_all = score(train)
held = train[~train.id.isin(dev_ids())]
result_held = score(held) if len(held) else None

rows = {"all": result_all} | ({"held-out": result_held} if result_held else {})
display(pd.DataFrame({k: {m: v[m] for m in ("n", "extraction", "classification", "product")} for k, v in rows.items()}))
print("Accuracy per field (1.0 = always right):")
display(pd.Series(result_all["fields"]).sort_values().to_frame("accuracy"))
""")

md(r"""
### 📝 Save this experiment

Every run adds one line to `experiments/log.csv`. That is the **evidence for the technical report**:
the judges want to see how we measured each improvement.
""")
code(r"""
name = f"hf-{OCR_BACKEND}-{LLM_MODEL}-{'dev44' if QUICK_TEST else 'train400'}"
log_experiment(name, result_all, notes=f"notebook on {RUNTIME}, commit {commit}")
pd.read_csv(ROOT / "experiments" / "log.csv").tail(5)
""")

md(r"""
## 🔍 Step 6: Where do we still lose points?

**This is the cell to use when improving the system.** It lists:
1. **Reading mistakes**: which field, what we read, what the right value was
2. **Decision mistakes**: invoices we decided wrongly, with the reason our rules gave

Typical fixes:
* a **format** problem (e.g. spaces, wrong date format) → add a rule in `src/apay/normalize.py`
* the **text is missing** from the OCR → improve OCR (`src/apay/ocr/`)
* the model **misunderstood** the invoice → improve the prompt in `src/apay/extract.py`
* a wrong **decision** with correct reading → change a rule in `src/apay/decide.py`
""")
code(r"""
fe = field_errors(train)
print(f"Reading mistakes: {len(fe)}  (by field)")
display(fe.field.value_counts().to_frame("mistakes"))
display(fe.head(30))
""")
code(r"""
de = decision_errors(train)
print(f"Decision mistakes: {len(de)} of {len(train)}")
pd.set_option("display.max_colwidth", 120)
display(de)
""")

md(r"""
### Look at a specific invoice

Put an id from the tables above into `INVOICE` to see the picture, the text the OCR read,
and our answer.
""")
code(r"""
import json
INVOICE = de.id.iloc[0] if len(de) else train.id.iloc[0]
from apay.pipeline import Cache
cache = Cache(settings().artifacts_dir / "train")
print("OCR text (first 3000 characters):\n")
print((cache.get(f"ocr_{OCR_BACKEND}", INVOICE) or {}).get("text", "")[:3000])
print("\nOUR ANSWER:", json.dumps(json.loads(train.set_index("id").loc[INVOICE, "extraction"]), indent=1, ensure_ascii=False))
for page in documents.load(DATA / "train" / f"{INVOICE}.pdf", dpi=60).pages:
    display(page.image)
""")

md(r"""
## 🚀 Step 7: Run on TEST and write `submission.csv`

Same pipeline, now on the 200 test invoices (no answers here). The result is the file Kaggle wants:
one row per invoice with `id`, `extraction` (JSON) and `disposition` (`pay` / `not_pay`).

The cell also **checks the file** before we upload it: 200 rows, every extraction readable.
""")
code(r"""
from datetime import datetime
from utils.metric import SubmissionReader

test = run("test", ocr_backend=OCR_BACKEND, workers=WORKERS)
out = write_submission(test, ROOT / "submission.csv")

# Safety checks: the same reader Kaggle uses must accept every row
check = pd.read_csv(out, dtype=str, keep_default_na=False)
preds = SubmissionReader.read_predictions(check)
assert len(preds) == 200, f"expected 200 rows, got {len(preds)}"
assert all(p.extraction is not None and p.disposition is not None for p in preds), "unreadable rows!"
print("✅ submission.csv is valid:", test.disposition.value_counts().to_dict())

# Keep a timestamped copy in the bucket, so every submission can be traced back
if PERSIST:
    keep = PERSIST / "submissions" / f"submission_{datetime.now():%Y%m%d_%H%M}_{commit}.csv"
    keep.parent.mkdir(exist_ok=True)
    shutil.copy(out, keep)
    print("💾 copy saved to", keep)
""")

md(r"""
## 📤 Step 8: Upload to Kaggle (only if `SUBMIT_TO_KAGGLE = True`)

Kaggle limits submissions per day, so this only runs when you switch it on in Step 0.
You can also download `submission.csv` from the file browser on the left and upload it by hand
on the competition page.
""")
code(r"""
if SUBMIT_TO_KAGGLE:
    subprocess.run(["kaggle", "competitions", "submit", "hackapertus-artificialy",
                    "-f", str(out), "-m", f"{SUBMISSION_MESSAGE} @ {commit}"], check=True)
    subprocess.run(["kaggle", "competitions", "submissions", "hackapertus-artificialy"], check=False)
else:
    print("Skipped (SUBMIT_TO_KAGGLE = False). File ready at:", out)
""")

md(r"""
## 🧭 What to try next (ideas, best first)

| Idea | Where | Why |
|---|---|---|
| Check that the line items add up to the subtotal | `decide.py` | some refused invoices hide a wrong line sum |
| Ask Apertus a second time only when checks fail (e.g. total ≠ subtotal + VAT) | `extract.py` | fixes misreads without slowing everything down |
| Compare `apertus-v1-5-70b` vs `-thinking` | Step 0 | the reasoning variant may read tricky layouts better |
| A vision model for the worst photos (Qwen2.5-VL / PaddleOCR-VL on a GPU) | `ocr/` | for photos where Docling misreads numbers |

After every change: run Step 5 again, compare **held-out product**, and keep the change only if it goes up.
""")


def build() -> dict:
    cells = []
    for kind, src in CELLS:
        cell = {"cell_type": kind, "metadata": {}, "source": src.strip("\n").splitlines(keepends=True)}
        if kind == "code":
            cell.update(outputs=[], execution_count=None)
        cells.append(cell)
    return {"cells": cells, "nbformat": 4, "nbformat_minor": 5, "metadata": {
        "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
        "language_info": {"name": "python"}}}


def with_keys(nb: dict, env_file: Path) -> dict:
    """A private copy whose settings cell carries the keys from the local .env (gitignored)."""
    keys = {}
    for line in env_file.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            keys[k.strip()] = v.strip().strip("'\"")
    block = ("\n# 🔒 PRIVATE COPY: your keys are written here. Never commit or share this file.\n"
             "import os\n"
             + "".join(f"os.environ.setdefault({k!r}, {v!r})\n" for k, v in keys.items()))
    for cell in nb["cells"]:
        if cell["cell_type"] == "code" and "REPO_URL" in "".join(cell["source"]):
            cell["source"] = ["".join(cell["source"]) + "\n" + block]
            break
    return nb


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    out = root / "notebooks" / "hf_pipeline.ipynb"
    out.write_text(json.dumps(build(), indent=1, ensure_ascii=False))
    print("wrote", out)
    if (root / ".env").exists():
        private = root / "notebooks" / "hf_pipeline_WITH_KEYS.ipynb"
        private.write_text(json.dumps(with_keys(build(), root / ".env"), indent=1, ensure_ascii=False))
        print("wrote", private, "(gitignored)")
