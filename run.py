"""Elsinore invoice pipeline - command line entry point.

    python run.py ingest   [--workers 6]          # stage 1: PDF -> text + QR (cached)
    python run.py extract  [--split train|test]   # stage 2: Apertus structured extraction (cached)
    python run.py eval-extract                    # field accuracy of stage 2 vs train.csv
    python run.py features                        # stage 3: SQL audit feature table
    python run.py cv                              # stage 4: cross-validated disposition model
    python run.py predict  [--adjudicate]         # stages 4-5 on test -> outputs/submission.csv
    python run.py agent --doc doc-xxxx            # Apertus tool-calling agent on one document
    python run.py all                             # everything end to end
"""
from __future__ import annotations

import argparse
import sys
import warnings

warnings.filterwarnings("ignore")
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

from elsinore import config  # noqa: E402


def _pdfs(split: str):
    dirs = {"train": [config.TRAIN_DIR], "test": [config.TEST_DIR],
            "all": [config.TRAIN_DIR, config.TEST_DIR]}[split]
    return sorted(p for d in dirs for p in d.glob("*.pdf"))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd")
    ap.add_argument("--split", default="all")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--overwrite", action="store_true")
    ap.add_argument("--adjudicate", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--doc", default="")
    a = ap.parse_args()

    if a.cmd in ("ingest", "all"):
        from elsinore import ingest
        ingest.ingest_all(_pdfs(a.split), workers=a.workers, overwrite=a.overwrite)
    if a.cmd in ("extract", "all"):
        from elsinore import extract
        paths = _pdfs(a.split)
        if a.limit:
            paths = paths[: a.limit]
        extract.extract_all([p.stem for p in paths], workers=a.workers, overwrite=a.overwrite)
    if a.cmd in ("eval-extract", "all"):
        from elsinore import evaluate
        evaluate.eval_extraction()
    if a.cmd in ("features",):
        from elsinore import audit
        audit.build_feature_table(verbose=True)
    if a.cmd in ("cv", "all"):
        from elsinore import classify
        classify.cross_validate()
    if a.cmd == "agent":
        from elsinore import orchestrator
        r = orchestrator.agent_process(a.doc)
        print(f"decision: {r['decision']}")
        print(f"rationale: {r['rationale']}")
    if a.cmd in ("predict", "all"):
        from elsinore import orchestrator
        orchestrator.predict_test(adjudicate=a.adjudicate or a.cmd == "all")


if __name__ == "__main__":
    main()
