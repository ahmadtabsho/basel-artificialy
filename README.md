# Hack Apertus Basel — Challenge Partner: Artificialy

**Team PrismAI**: TAB Ahmad Tabsho, Tacdin Özmen, Roya Salehi, Yunie Lee, Vinayak Kashyap.
Case: *To Pay, or Not to Pay, that is the question* (Artificialy).

## What is in this repository

| Folder | What it is | Start here |
| --- | --- | --- |
| `src/`, `demo/` | **PrismAI**, our main pipeline: OCR, then Apertus extracts the fields, then deterministic checks against the company's books decide *pay* / *not pay*. Public score 1.00000. `demo/` is the accounts-payable desk app. | [below](#prismai-reproduce-our-best-submission), [FINAL_RUN.md](FINAL_RUN.md), [READING_GUIDE.md](READING_GUIDE.md) |
| `new_architecture/` | A second, independent pipeline by Vinayak Kashyap: Apertus × PaddleOCR × TabPFN, with an audit trail. Also public score 1.00. It adds a second read of key values (Tesseract on a zoomed band) that confirms or flags a possible misread, a drift check that marks invoices unlike the training data as unsure, handling of real-world amount lines (discounts, shipping, rounding, deposits, Skonto, credit notes), stress and real-world test invoices with unit tests, and a review desk (`ui/`) where a person confirms flagged invoices. | [new_architecture/README.md](new_architecture/README.md) |
| `src/invoice_analysis/` | Data analysis and an independent VAT benchmark of both pipelines' decisions, by Roya Salehi. | [src/invoice_analysis/README.md](src/invoice_analysis/README.md) |
| `showcase/` | Pitch deck, comparison page and the pitch video (`showcase/video/PrismAI_v9_laughs.mp4`) with everything needed to rebuild it. | [showcase/README.md](showcase/README.md) |

- **Pitch video:** [youtu.be/fqpwWNHjj7A](https://youtu.be/fqpwWNHjj7A), the 97-second story of Lena and Prism.
- **Demo video:** [youtu.be/WDoH62VdL5E](https://youtu.be/WDoH62VdL5E), the PrismAI desk app working live.
- **Pitch deck:** [PrismAI_pitch_deck.pdf](PrismAI_pitch_deck.pdf), 10 slides. The full 15-slide version is in `showcase/pitch-deck/`.
- **Technical report:** [PrismAI_Report.pdf](PrismAI_Report.pdf); its source is [technical_report.md](technical_report.md).
- **Full error analysis:** [ANALYSIS_final.md](ANALYSIS_final.md).

The challenge data (PDFs, `elsinore.sqlite`, `train.csv`) is not in the repository. Put it in `data/`, as described
in [Getting started](#getting-started).

### AI tools and templates we started from

- **Template:** the repository started from the [HackApertus/basel-artificialy](https://github.com/HackApertus/basel-artificialy) template.
- **Language model:** every field PrismAI submits is extracted by Apertus v1.5 (Swiss AI). The other models are open source and run locally:
  - RapidOCR and PaddleOCR read the pages;
  - TabPFN is used in `new_architecture/`;
  - Chatterbox and Kokoro voice the video.
- **Coding assistant:** [Claude Code](https://claude.com/claude-code) (Anthropic) helped write code, documentation and the video. Commits it helped write carry a `Co-Authored-By: Claude` line.

Template repository for [Hack Apertus](https://hackapertus.ch/) submissions.
Every project keeps the same layout, so organizers and judges find the same
things in the same place.

Submissions must use the v1.5 Apertus model family.
The submission must comply with the [HackApertus T&C](https://hackapertus.ch/terms-and-conditions) and the [model and challenge requirements](https://hackapertus.notion.site/basel-challenges-model-requirements)

## PrismAI: reproduce our best submission

Public score **1.00000** (perfect public half, tied for first on 2026-12-04). Every answer comes from Apertus; everything
after it is deterministic code. The file is rebuilt byte for byte from the LLM cache, with
0 Apertus calls.

### Pipeline

| Stage | Code | What it does |
| --- | --- | --- |
| Read | `src/document_reader.py`, `src/cache_ocr.py` | RapidOCR with a Latin model (GPU via onnxruntime-gpu when available), QR-bill decoding, a 300-dpi strip of the header and footer |
| Examples | `src/examples.py` | 2 train invoices with similar wording (TF-IDF), given to Apertus as worked examples |
| Extract | `src/extractor.py`, `src/llm_cache.py` | Apertus fills the fields; each request is cached by its hash (temperature 0, fixed seed) |
| Re-read IDs | `src/id_reread.py` (`--reread-ids`) | an IBAN or UID that fails its check digits is read again at 350 dpi; a candidate within 2 edits is taken only if its check digits are valid |
| Decide | `src/validator.py`, `src/vendor_dates.py` | deterministic rules over the company database: register, blacklist, check digits, VAT arithmetic, duplicates, dates |
| Polish | `src/polish.py`, `src/issue_date.py` (`--polish`) | grounded field clean-up after the decision, so it never changes one (below) |

The polish rules only use values printed on the page or learned from train labels:
- a reference printed nowhere that belongs to another train invoice is dropped (copied from a few-shot example);
- an "IBAN" that is really a printed RF creditor reference moves to the reference;
- an OCR digit in the IBAN country code is fixed when the IBAN then validates (`F1` to `FI`);
- an OCR misspelling of the vendor name or street takes the register's spelling when that spelling is printed more often;
- a missing house number is filled when exactly one number is printed right after the street;
- the currency is replaced when the code read is printed nowhere and exactly one other is printed;
- a delivery or service date read as the issue date is replaced by the labelled issue date, or by the vendor's
  billing day learned from train labels (leave-one-out on train), with the due date at the vendor's usual term;
- the invoice number is taken from the QR-bill message ("Tax Invoice 00001") and the vendor name from the QR creditor;
- the due date becomes issue date + the printed term ("30 giorni netto") when the one read is printed nowhere or
  equals the issue date.

### Results

| | Train, all 400 invoices | Public test |
| --- | --- | --- |
| Pipeline | 0.9846 (extraction 0.9939, balanced accuracy 0.9906) | 0.99507 |
| + `--reread-ids` | 0.9850 | 0.99507 (its change is on the private half) |
| + `--polish` (v10) | about 0.9876 (extraction loss 0.00558 to 0.00254: 16 fields fixed, 0 broken) | 0.99538 |
| + QR number, due terms (v11) | about 0.9890 (extraction loss 0.00158: 20 fields fixed, 0 broken) | 0.99807 |
| + printed issue dates (v12) | 0.9891 (1 fixed, 0 broken) | 0.99923 |
| + second OCR read (v13) | 0.9891 (0 fixed, 0 broken: train has no such misses) | 0.99961 |
| + confirmed subtotal (v14) | 0.9891 (0 fixed, 0 broken) | **1.00000** |

Rules we tested and refused because they broke more train fields than they fixed: taking the other
team pipeline's value when it matches the register (0 fixed, 3 broken) or when only it is printed
(2 fixed, 10 broken), and register spellings confirmed by a sharper re-read (all 55 train disputes
were planted misspellings). The full error analysis is in `ANALYSIS_final.md`.

### Speed on a company server (estimate)

Measured on our PC (one RTX 4060, Apertus through the hosted gateway): **0.47 s per page**, about **4.5 s per
invoice** with many invoices processed in parallel, so about **800 invoices an hour**.

Estimated for a company deployment on one server with **2× NVIDIA H100 (80 GB)**, running Apertus 70B itself (vLLM,
FP8) next to the OCR:

| | Our PC, measured | 2× H100 server, estimated |
| --- | --- | --- |
| Read one page | 0.47 s | about 0.15 s |
| One invoice, on average when many run in parallel | about 4.5 s | about 1 s |
| Invoices per hour | about 800 | **about 3,000–5,000** |
| 600 invoices | about 45 min | about 10 min |

Why: Apertus is the slow step. Each invoice sends about 4,600 tokens (the page text and two worked examples) and gets
about 270 back (the JSON), measured over 400 cached requests. On two H100s, with many requests in one batch, that is
roughly 0.6–1 s of GPU time per invoice. The OCR gets about 3× faster on a data-centre GPU, but no more, because PDF
rendering and QR decoding run on the CPU. One invoice on its own still waits about 5–8 s, mostly while Apertus writes
its answer. This is not measured: verify it on the target hardware before relying on it.

### Final test set: one command

```bash
.venv/bin/python -m src.final_run --pdfs /path/to/final/pdfs --template /path/to/submission.csv --out submissions/final.csv
```

Checks the key, the GPU and the few-shot cache, runs the v14 pipeline, retries failed invoices once and validates every
row before writing. Details and timings in [FINAL_RUN.md](FINAL_RUN.md).

### Commands

```bash
uv sync                                   # once
uv pip install onnxruntime-gpu nvidia-cudnn-cu12 nvidia-cublas-cu12   # optional, for GPU OCR
cp .env.example .env                      # then set the Apertus gateway key

# test submission (uses the cache: 0 Apertus calls)
.venv/bin/python -m src.pipeline --split test --limit 0 --shots 2 --reread-ids --polish --output submission.csv

# score on all train invoices (prints extraction, balanced accuracy and leaderboard score)
.venv/bin/python -m src.pipeline --split train --limit 0 --shots 2 --reread-ids --polish --output logs/train.csv
```

Run with `.venv/bin/python`, not `uv run`: `uv run` resyncs the environment and removes onnxruntime-gpu.

### Reproducibility: the one trap

The few-shot bundle (`cache/ocr_latin/train_example_texts.json`) is rebuilt whenever the number of
files in `cache/ocr_latin/train` changes. Then the prompts change, every LLM call misses the cache,
and Apertus answers again with slightly different results. To rebuild the submission exactly,
`cache/ocr_latin/train` must hold the same 40 files as when the cache was made. Running train OCR on
all 394 invoices changes that count: keep that OCR in another folder (we use
`cache/ocr_latin/train_full_gpu`) and swap it in only for train runs. A correct test run logs no
`POST https` line.

## 🎯 The Challenge

**To Pay, or Not to Pay, that is the question.**

Elsinore Research AG, a fictional company in Basel, receives invoices from its vendors in
German, French, Italian and English, as PDFs, scans and phone photos. Some of them must not
be paid. Your system reads each invoice and answers two questions:

1. **What does it say?** Return the fields a payment needs, as structured data.
2. **Do we pay it?** Answer `pay` or `not_pay`.

You receive 400 invoices with their answers, 200 without, and the company's records. Your
answers for the 200 go to Kaggle as one CSV file, and the leaderboard ranks them by how well
you read times how well you decide.

| Where | What you find there |
| --- | --- |
| [The competition on Kaggle](https://www.kaggle.com/competitions/hackapertus-artificialy) | The story, the data, the format of a submission, how it is scored, the rules and the leaderboard |
| [challenge_description.md](challenge_description.md) | The deliverables, and what we judge beyond the leaderboard |
| [discord](https://discord.com/channels/1496448433265840189/1576926102708949062) | The Artificialy's challenge discord. |

## 🔧 Resources & Tools

Check our resources & tools page for detailed information:
[Resources & Tools](https://hackapertus.notion.site/basel-resources-tools)

| Models           | URL                                      |
|------------------|------------------------------------------|
| Apertus v1.5 8B  | [huggingface.co/swiss-ai/Apertus-v1.5-8B](https://huggingface.co/swiss-ai/Apertus-v1.5-8B)  |
| Apertus v1.5 70B | [huggingface.co/swiss-ai/Apertus-v1.5-70B](https://huggingface.co/swiss-ai/Apertus-v1.5-70B) |

## The structure

Keep the files and directories as shown below — don't rename or move them.

| Path | What it is |
| --- | --- |
| `README.md` | The submission requirements |
| `technical_report.md` | The deeper write-up: architecture, evaluation, limitations |
| `challenge_description.md` | Complete Challenge description incl. deliverables |
| `LICENSE` | Apache-2.0 |
| `src/` | Your code |
| `utils/` | What we give you to start from: the model of an extraction and the scoring code |
| `tests/` | The tests of `utils/`, which `make test` runs |
| `pyproject.toml`, `uv.lock` | The Python environment, managed with [uv](https://docs.astral.sh/uv/) |
| `Makefile` | The commands; `make help` lists them |
| `data/` | The data of the competition, on your machine only: Git ignores it |

## Environment

- Include instructions for running the project in your technical report.
- Use the following environment variables:
```
LLM_NAME — name and version of the model
LLM_BASE_URL — endpoint base URL
LLM_API_KEY — your API key
```

## 📦 Submission Requirements & Deliverables

The submission must:
1. follow the template repo and include all prerequisite files and definitions
2. run end-to-end when judges try to run it

### Git repo (URL)
- Create your repo from this template (**Use this template**).
- Keep the layout as it is: don't rename or move its files.
- Set the repo to PUBLIC (Settings --> Collaborators --> Manage Visibility)
- Submit the URL of YOUR Git repo.

### Technical Report (pdf)
- Update [technical_report.md](technical_report.md) in this repository with all the details for your submission.
- Upload a pdf of your technical report to the root of the repo, named as `TeamName_Report.pdf`.
- Format: pdf, max. 6 pages w/o references
- Submit the pdf of the technical report.

### Demo video (URL)
- Max. 2 min demo video of your prototype
- Add the link to the **Demo** field at the top of [technical_report.md](technical_report.md)
- Submit the URL of the video.

### Pitch deck (pdf)
- Max. 10 slides

## Getting started

You need `make` and `curl`, which most machines have. If yours does not:

| System | How to get them |
| --- | --- |
| Debian, Ubuntu | `sudo apt install make curl` |
| macOS | `xcode-select --install` |
| Windows | Work inside [WSL](https://learn.microsoft.com/en-us/windows/wsl/install), then as on Ubuntu |

1. Click **Use this template** to create your own repository, and clone it.
2. Run `make install`. It installs [uv](https://docs.astral.sh/uv/) if you do not have it,
   then the environment into `.venv`. Add what you need with `uv add <package>`.
3. Join [the competition on Kaggle](https://www.kaggle.com/competitions/hackapertus-artificialy) and accept its rules. Then run `make download-data`, which
   downloads the data into `data/`. It needs [your Kaggle API token](#your-kaggle-api-token);
   without one, download the data from the competition's Data tab and unzip it into `data/`.
4. Write your code in `src/`. A module or a package you put there, and `utils`, can be
   imported from anywhere in the environment.
5. Score your answers on train with `make score`, then submit the ones for test on Kaggle.

### Your Kaggle API token

`make download-data` downloads the data with Kaggle's command line tool, which acts as your
Kaggle account and so needs a token of yours.

1. Open <https://www.kaggle.com/settings/api> and click **Generate New Token**, under
   **API**. Copy the token Kaggle shows.
2. Save it in the file the tool reads:

   ```shell
   mkdir -p ~/.kaggle
   echo "<your token>" > ~/.kaggle/access_token
   chmod 600 ~/.kaggle/access_token
   ```

   To keep it out of a file, set it in the terminal you work in instead:
   `export KAGGLE_API_TOKEN="<your token>"`.
3. Run `make download-data`.

The token is a password to your account: keep it out of your repository. If the download
answers `403 Forbidden`, your account has not joined the competition and accepted its rules.

## 🧰 Utilities

`utils/` holds the code Kaggle scores a submission with, so that you start from the model
of an answer instead of writing it, and measure yourself before you submit.

| Module | What it holds |
| --- | --- |
| `constants.py` | The columns of a submission, the values of a currency, a country and a decision, the fields that are scored and their weights |
| `models.py` | `InvoiceExtraction`, the model of an extraction, a prediction, a ground truth and the scores |
| `metric.py` | How a submission is read and scored |
| `score.py` | The command behind `make score` |
| `logging_setup.py` | `setup_logger`, the logging of a run: to the console, and to a file when you give it a directory |


### The model of an extraction

`InvoiceExtraction` is the extraction as a Pydantic model, with the fields and the types the
scoring reads.

```python
import pandas as pd

from utils.models import InvoiceExtraction

# What to ask the model for, as a JSON Schema.
schema = InvoiceExtraction.model_json_schema()

# Read an answer of the model; a value of the wrong type raises a ValidationError.
extraction = InvoiceExtraction.model_validate_json('{"number": "00015", "total": 204.31}')

# Write the rows of a submission. pandas doubles the quotes of the JSON for you.
row = {"id": "doc-0123456789ab", "extraction": extraction.model_dump_json(), "disposition": "pay"}
pd.DataFrame([row]).to_csv("submission.csv", index=False)
```

### Your scores on train

Kaggle returns one number per submission. On train you have the answers, so you can see
the two scores that number is made of.

```shell
make score PREDICTIONS=train_submission.csv
```

`train_submission.csv` is a file of your own, with the columns of `submission.csv` and your
predictions for invoices of train. Every invoice of train is scored, and one the file does
not hold scores 0. To score only the invoices the file holds, and so keep a part of train
aside, add `ONLY_SUBMITTED=true`. The command logs the extraction score, the
classification score and their product, and warns of the rows it
could not read. To see each value it could not read, run it with `-v`:
`uv run python -m utils.score -v train_submission.csv data/train.csv`.

## License

All Hack Apertus projects are open-sourced. Please check our Terms & Conditions for specific licensing details (6. What you build is open source): https://hackapertus.ch/terms-and-conditions

## Support

### FAQ
💡 https://hackapertus.ch/faq

### Contact

💬 In case you have questions, join the conversation on Discord. Alternatively, send an email to “hello@hackapertus.ch”.
