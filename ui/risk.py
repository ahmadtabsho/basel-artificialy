"""Stage 4 for one invoice, with everything the console shows about it.

Same features and the same model call as `elsinore.orchestrator`: TabPFN v2 conditions in-context on
the 400 labelled training rows (the current document is left out if it is one of them) and returns
P(not_pay), with a drift report (elsinore/ood.py): a row unlike the context rows makes the score "unsure".
The feature table is built once, in memory, without rewriting outputs/.
"""
from __future__ import annotations

import json
import threading
import time
from collections import Counter

import numpy as np
import pandas as pd

from elsinore import audit, classify, config, ood as OOD

SHOWN = ["n_missing", "vendor_known", "iban_mismatch", "iban_of_other_vendor", "iban_valid", "uid_valid",
         "bl_name_sim", "dup_norm", "vat_sum_err", "ratio_total_sub", "qr_amount_mismatch", "recipient_sim",
         "hist_n", "amt_log_ratio_median", "terms_days", "ocr_score"]


class RiskModel:
    def __init__(self):
        self.table: pd.DataFrame | None = None
        self.cc: Counter | None = None
        self.ready = threading.Event()
        self.warm_error: str | None = None
        self._lock = threading.Lock()
        self.extra: pd.DataFrame | None = None   # invoices confirmed by a reviewer: more labelled context

    # ---------------------------------------------------------- table
    def build(self) -> None:
        from .vendors import base_only
        with base_only():            # the labelled table is the dataset's, never the desk's later edits
            self._build()
        self.load_reviews()

    def load_reviews(self) -> None:
        """Reviewer decisions become labelled rows in TabPFN's context: no retraining, just more evidence."""
        from . import store
        if not store.settings().get("learn_from_reviews", True):
            self.extra = None
            return
        known = set(self.table.id) if self.table is not None else set()
        rows = [dict(r["F"], id=r["id"], split="review", disposition=r["disposition"])
                for r in store.reviewed_rows() if r["id"] not in known]
        self.extra = pd.DataFrame(rows) if rows else None

    def _build(self) -> None:
        gt = pd.read_csv(config.TRAIN_CSV)
        test_ids = pd.read_csv(config.SUBMISSION_TEMPLATE).id.tolist()
        recs = []
        for split, ids in (("train", gt.id.tolist()), ("test", test_ids)):
            for i in ids:
                p = config.EXTRACT_CACHE / f"{i}.json"
                if p.exists():
                    r = json.loads(p.read_text(encoding="utf-8"))
                    recs.append((i, split, r["extraction"], r["aux"]))
        self.cc = audit.corpus_counter([e for _, _, e, _ in recs])
        rows = []
        for i, split, e, aux in recs:
            F, why = audit.audit(e, aux, self.cc)
            F.update(id=i, split=split, findings=" | ".join(why), hard=",".join(audit.hard_flags(F)))
            rows.append(F)
        df = pd.DataFrame(rows).merge(gt[["id", "disposition"]], on="id", how="left")
        self.table = df

    def warm(self) -> None:
        try:
            self.build()
            tr = self.table[self.table.split == "train"]
            cols = classify.feature_columns(tr)
            y = (tr.disposition == "not_pay").astype(int).values
            classify.fit_predict(classify.default_kind(), tr[cols].iloc[1:], y[1:], tr[cols].iloc[:1])
        except Exception as e:  # the console still works; stage 4 reports the error
            self.warm_error = repr(e)
        finally:
            self.ready.set()

    def corpus_for(self, doc_id: str, ext: dict) -> Counter:
        """Corpus counter as the batch run saw it; an upload is counted as one extra document."""
        cc = Counter(self.cc or {})
        if self.table is None or doc_id not in set(self.table.id):
            cc[((ext.get("issuer") or {}).get("uid"), audit.norm_number(ext.get("number")))] += 1
        return cc

    # ---------------------------------------------------------- inference
    def device(self) -> str:
        try:
            import torch
            if torch.cuda.is_available():
                return f"cuda · {torch.cuda.get_device_name(0)}"
        except Exception:
            pass
        return "cpu"

    def predict(self, doc_id: str, F: dict) -> dict:
        self.ready.wait()
        if self.table is None:
            raise RuntimeError(self.warm_error or "feature table unavailable")
        base = self.table[(self.table.split == "train") & (self.table.id != doc_id)]
        cols = classify.feature_columns(base)
        n_rev = 0
        if self.extra is not None and len(self.extra):
            ex = self.extra[self.extra.id != doc_id].reindex(columns=list(base.columns))
            n_rev = int(len(ex))
            tr = pd.concat([base, ex], ignore_index=True) if n_rev else base
        else:
            tr = base
        tr = tr.copy()
        tr[cols] = tr[cols].apply(pd.to_numeric, errors="coerce")
        y = (tr.disposition == "not_pay").astype(int).values
        row = pd.DataFrame([F]).reindex(columns=cols).astype(float)
        kind = classify.default_kind()
        t = time.perf_counter()
        with self._lock:
            p = float(classify.fit_predict(kind, tr[cols], y, row)[0])
        ms = round((time.perf_counter() - t) * 1000)
        version = str(classify.tabpfn_version().value) if kind == "tabpfn" else None

        def num(x):
            return None if x is None or (isinstance(x, float) and np.isnan(x)) else round(float(x), 4)

        med_pay = tr[tr.disposition == "pay"][cols].median(numeric_only=True)
        med_np = tr[tr.disposition == "not_pay"][cols].median(numeric_only=True)
        vector = [dict(name=c, value=num(row[c].iloc[0]), pay=num(med_pay.get(c)), not_pay=num(med_np.get(c)))
                  for c in cols]
        shown = [c for c in SHOWN if c in cols][:9]
        rv = tr[tr.split == "review"].tail(2)
        sample = pd.concat([tr[(tr.disposition == "pay") & (tr.split == "train")].sort_values("id").head(3 - min(1, len(rv))),
                            tr[(tr.disposition == "not_pay") & (tr.split == "train")].sort_values("id").head(3 - max(0, len(rv) - 1)),
                            rv])
        context = [dict(id=r["id"], label=r["disposition"], reviewed=r["split"] == "review", values=[num(r[c]) for c in shown])
                   for _, r in sample.iterrows()]
        ood = OOD.report(OOD.profile(tr[cols]), F)      # is this row like the context rows at all?
        return dict(model=kind, version=version, device=self.device(), n_train=int(len(tr)), n_reviewed=n_rev,
                    n_pay=int((y == 0).sum()), n_not_pay=int((y == 1).sum()), n_features=len(cols), p=p, ms=ms, ood=ood,
                    columns=shown, context=context, row=[num(row[c].iloc[0]) for c in shown], vector=vector,
                    thresholds=dict(low=config.P_LOW, high=config.P_HIGH))

    # ---------------------------------------------------------- dataset index
    def library(self) -> list[dict]:
        self.ready.wait()
        if self.table is None:
            return []
        out = []
        for _, r in self.table.iterrows():
            out.append(dict(id=r["id"], split=r["split"], label=r["disposition"] if isinstance(r["disposition"], str) else None,
                            hard=r["hard"], digital=bool(r.get("digital") == 1), qr=bool(r.get("qr_present") == 1)))
        return out

    def samples(self) -> list[dict]:
        """One labelled train invoice per story the console can tell (first by id: deterministic)."""
        self.ready.wait()
        if self.table is None:
            return []
        tr = self.table[self.table.split == "train"].sort_values("id")
        h = tr.hard.fillna("")
        picks = [
            ("Clean scan", "pay", (h == "") & (tr.digital == 0) & (tr.qr_present == 1) & (tr.disposition == "pay")),
            ("Born-digital", "pay", (h == "") & (tr.digital == 1) & (tr.disposition == "pay")),
            ("Blacklisted vendor", "not_pay", h.str.contains("bl_")),
            ("Changed IBAN", "not_pay", h.str.contains("iban_mismatch")),
            ("Already paid", "not_pay", h.str.contains("dup_")),
            ("VAT does not add up", "not_pay", h.str.contains("vat_arith_bad")),
            ("Unknown vendor", "not_pay", h == "unknown_vendor"),
            ("Blacked-out field", "not_pay", h.str.contains("missing_field") & (tr.n_missing == 1)),
        ]
        out = []
        for label, expect, m in picks:
            sel = tr[m]
            if len(sel):
                r = sel.iloc[min(2, len(sel) - 1)]
                out.append(dict(id=r["id"], label=label, expect=expect, hard=r["hard"]))
        return out


MODEL = RiskModel()
