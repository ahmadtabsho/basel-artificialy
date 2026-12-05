"""Drift report: are the hard rules and TabPFN still looking at the invoices they were built for?

    python scripts/drift_report.py                 # outputs/audit_trail.jsonl + ui/data/desk.sqlite
    python scripts/drift_report.py --by month      # coarser periods (default: week)

Per period (by invoice date) and per vendor:
    fire      share of invoices on which a hard rule fired
    review    share sent to a person or the Apertus judge
    disagree  share where the rules and TabPFN did not give the same verdict (or TabPFN was unsure)
    misread   share where a second read contradicted a rule (review:misread)
    ood       share TabPFN could not judge because the invoice is unlike its training rows

A vendor whose rule-fire rate jumps (its latest invoices fire far more often than its earlier ones) is
flagged: the usual sign of a new invoice layout that the extraction reads badly, not of a run of fraud.
Both sources are read only; the desk database is opened read-only.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

import pandas as pd  # noqa: E402

from elsinore import config  # noqa: E402

DESK = ROOT / "ui" / "data" / "desk.sqlite"
RECENT = 3              # a vendor's latest invoices compared with all its earlier ones
JUMP = 0.5              # flag when the recent rule-fire rate is this much higher
MIN_EARLIER = 2


def _ext(doc_id: str) -> dict:
    p = config.EXTRACT_CACHE / f"{doc_id}.json"
    return json.loads(p.read_text(encoding="utf-8"))["extraction"] if p.exists() else {}


def from_trail() -> pd.DataFrame:
    p = config.OUT_DIR / "audit_trail.jsonl"
    if not p.exists():
        return pd.DataFrame()
    rows = []
    for line in p.read_text(encoding="utf-8").splitlines():
        t = json.loads(line)
        if "uid" not in t:                                  # a trail written before vendor/date were logged
            e = _ext(t["id"])
            t.update(vendor=(e.get("issuer") or {}).get("name"), uid=(e.get("issuer") or {}).get("uid"),
                     issued_on=e.get("issued_on"))
        rows.append(dict(source="batch", id=t["id"], vendor=t.get("vendor"), uid=t.get("uid"),
                         issued_on=t.get("issued_on"), route=t["route"], hard=t.get("hard_rules") or "",
                         agree=t.get("agree")))
    return pd.DataFrame(rows)


def from_desk() -> pd.DataFrame:
    if not DESK.exists():
        return pd.DataFrame()
    con = sqlite3.connect(f"file:{DESK.as_posix()}?mode=ro", uri=True)
    d = pd.read_sql("select id, vendor, uid, issued_on, route, hard from invoices where route is not null", con)
    con.close()
    d["source"], d["agree"] = "desk", None
    return d


def classify_rows(d: pd.DataFrame) -> pd.DataFrame:
    d = d.copy()
    d["hard"] = d.hard.fillna("")
    d["fire"] = d.hard != ""
    d["review"] = d.route.str.contains("review:|adjudication|model-threshold", regex=True)
    d["misread"] = d.route.str.contains("misread[", regex=False)
    d["ood"] = d.route.str.contains("ood[", regex=False)
    # the trail logs rules vs TabPFN directly; for the desk, a rule-vs-model route is the disagreement
    d["disagree"] = d.agree.map(lambda a: None if a is None or a != a else not a)
    d["disagree"] = d.disagree.where(d.disagree.notna(), d.route.str.contains("rule-vs-tabpfn|uncertain|ood\\[|high-risk"))
    d["disagree"] = d.disagree.astype(bool)
    d["date"] = pd.to_datetime(d.issued_on, errors="coerce")
    d["vendor_key"] = d.uid.fillna("") + " " + d.vendor.fillna("?")
    return d


RATES = ["fire", "review", "disagree", "misread", "ood"]


def table(g) -> pd.DataFrame:
    t = g[RATES].mean().round(2)
    t.insert(0, "n", g.size())
    return t


def jumps(d: pd.DataFrame) -> pd.DataFrame:
    out = []
    for v, g in d.dropna(subset=["date"]).sort_values("date").groupby("vendor_key"):
        k = min(RECENT, len(g) - MIN_EARLIER)          # recent window; the earlier one keeps MIN_EARLIER or more
        if k < 1:
            continue
        recent, earlier = g.iloc[-k:], g.iloc[:-k]
        r, e = recent.fire.mean(), earlier.fire.mean()
        if r - e >= JUMP:
            out.append(dict(vendor=v.strip(), earlier_n=len(earlier), earlier_fire=round(e, 2), recent_n=len(recent),
                            recent_fire=round(r, 2), since=recent.date.min().date(),
                            rules=", ".join(sorted({h for x in recent.hard for h in x.split(",") if h}))))
    return pd.DataFrame(out)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--by", choices=["week", "month"], default="week")
    a = ap.parse_args()
    d = pd.concat([from_trail(), from_desk()], ignore_index=True)
    if d.empty:
        print("no decisions yet: run `python run.py predict` or process invoices in the desk")
        return
    d = classify_rows(d.drop_duplicates(subset=["id", "source"]))
    print(f"{len(d)} decisions ({(d.source == 'batch').sum()} batch, {(d.source == 'desk').sum()} desk), "
          f"{d.date.notna().sum()} with an invoice date")
    print("\n=== overall")
    print(table(d.groupby("source")).to_string())
    freq = "W-MON" if a.by == "week" else "M"
    per = d.dropna(subset=["date"]).assign(period=lambda x: x.date.dt.to_period(freq).astype(str))
    print(f"\n=== per {a.by} (invoice date; last 12)")
    print(table(per.groupby("period")).tail(12).to_string())
    print("\n=== vendors with the most rule fires (3 or more invoices)")
    v = table(d.groupby("vendor_key"))
    print(v[v.n >= 3].sort_values(["fire", "n"], ascending=False).head(15).to_string())
    j = jumps(d)
    print(f"\n=== vendors whose rule-fire rate jumped (latest {RECENT} vs earlier, +{JUMP:.0%} or more)")
    print(j.to_string(index=False) if len(j) else "none")


if __name__ == "__main__":
    main()
