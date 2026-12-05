"""Stage 5 decision: the hard rules and TabPFN decide together.

Each side gives its own verdict first:
    rules  : not_pay (a veto or evidence rule fired) | check (only watch flags) | pay (nothing fired)
    TabPFN : pay (P < P_LOW) | not_pay (P > P_HIGH) | unsure (in between, or no score)

Before that, two checks on the inputs themselves:
    a rule whose value a second read contradicts (confirm.py) is a misread: it is dropped and a person
        checks the suggested value (review:misread[rule])
    a veto rule whose field was not really read (empty, or failing check digits and unconfirmed) only
        counts as evidence (audit.read_ok)
    a row unlike TabPFN's training rows (ood.py) makes TabPFN "unsure" (review:ood[features])

Then they are combined:
    veto rule (blacklist, duplicate, foreign bank account)  -> not_pay          whatever TabPFN says
    misread (a second read contradicts a rule)              -> review           a person checks the value
    evidence rule + TabPFN not_pay                          -> not_pay          both agree
    evidence rule + TabPFN pay / unsure                     -> review           they disagree: a person decides
    no rule, watch flag, TabPFN not not_pay                 -> review           nothing learnt covers it
    no rule, TabPFN pay                                     -> pay
    no rule, TabPFN not_pay                                 -> not_pay          the model caught what the rules missed
    no rule, TabPFN unsure                                  -> review           (review:ood when drift is why)

`review` is resolved by Apertus in the batch run and by a person in the desk. A review never becomes an
automatic payment: the batch fallback keeps the rules' side when the judge is unavailable.

Every decision carries `rules_say`, `model_says` and `agree`, so the trail shows how often the two
disagree. If that stays at zero, TabPFN is only repeating the rules.
"""
from __future__ import annotations

import math

from . import audit, config, ood as OOD


def model_verdict(p: float | None) -> str:
    if p is None or (isinstance(p, float) and math.isnan(p)):
        return "unsure"
    if p < config.P_LOW:
        return "pay"
    if p > config.P_HIGH:
        return "not_pay"
    return "unsure"


def combine(F: dict, p: float | None, hard=None, confirm: dict | None = None, ood: dict | None = None) -> dict:
    """F: audit features (a feature row works too). hard: hard_flags list or the `hard` column; computed from F
    when omitted. confirm: confirm.confirm() output (rule -> confirmed | contradicted | inconclusive).
    ood: ood.report() for this row. Returns disposition (pay | not_pay | review), route, and both sides' verdicts."""
    if hard is None:
        hard = audit.hard_flags(F)
    confirm = confirm or {}
    fired = audit.parse_flags(hard)
    misread = [r for r in fired if confirm.get(r) == "contradicted"]
    veto, evidence = audit.split_rules([r for r in fired if r not in misread], F, confirm)
    watch = audit.watch_flags(F)
    drift = OOD.names(ood)
    raw_model = model_verdict(p)
    model = "unsure" if drift else raw_model
    rules = "not_pay" if (veto or evidence) else ("check" if (watch or misread) else "pay")

    if veto:
        disp, route = "not_pay", f"fast-path:hard-rule[{','.join(veto + evidence)}]"
    elif misread:
        disp, route = "review", f"review:misread[{','.join(misread)}]"
    elif evidence:
        if model == "not_pay":
            disp, route = "not_pay", f"fast-path:hard-rule+tabpfn[{','.join(evidence)}]"
        elif drift and raw_model == "not_pay":
            disp, route = "review", f"review:ood[{','.join(drift)}]"
        else:
            disp, route = "review", f"review:rule-vs-tabpfn[{','.join(evidence)}]"
    elif model == "not_pay":
        disp, route = "not_pay", "fast-path:high-risk" + (f"[{','.join(watch)}]" if watch else "")
    elif watch:
        disp, route = "review", f"review:watch[{','.join(watch)}]"
    elif model == "pay":
        disp, route = "pay", "fast-path:low-risk"
    elif drift:
        disp, route = "review", f"review:ood[{','.join(drift)}]"
    else:
        disp, route = "review", "review:uncertain"

    # agree: TabPFN gave a verdict and it is the rules' pay / not_pay (watch flags are not a verdict)
    agree = model != "unsure" and model == ("not_pay" if rules == "not_pay" else "pay")
    return dict(disposition=disp, route=route, p=p, rules_say=rules, model_says=model, agree=agree,
                veto=veto, evidence=evidence, watch=watch, misread=misread, drift=drift,
                suggest=(confirm.get("suggest") or {}) if misread else {},
                misread_why=[(confirm.get("why") or {}).get(r, "") for r in misread])


def fallback(dec: dict) -> str:
    """Pay or not pay for a review when nobody (no judge, no person) can look: the cautious side wins. A misread
    value or a row TabPFN cannot judge is never paid unseen."""
    if dec["rules_say"] == "not_pay" or dec.get("misread") or dec.get("drift"):
        return "not_pay"
    p = dec.get("p")
    return "not_pay" if p is None or p >= 0.5 or dec["watch"] else "pay"
