# PrismAI: jury-ready data analysis summary

Roya Salehi (`roya-salehi-data`) · [Full evidence and calculations](FINAL_REPORT.md)

**What did our data analysis reveal?**

Business checks catch most invalid invoices, but a plausible total is not proof
that an invoice is financially consistent. My independent benchmark correctly
classified 387 of 400 training invoices with no false rejections. Its 13 errors
exposed the need to reconcile printed VAT. Adding the team's saved numerical
VAT residuals as an eleventh rule produces **400/400 and 100% balanced accuracy**
in the extended independent training benchmark.

**Which validation rules were most effective?**

Unknown-vendor checks flagged 116 invalid invoices and uniquely caught 50.
Already-paid invoice numbers uniquely caught 31; missing IBANs caught 20 and
missing totals 14. Checksum validation and the amount heuristic added 20
detections beyond the earlier 367/400 baseline. Rule counts overlap, so I
measured both individual and incremental contributions. None of the ten rules
rejected a valid invoice in the original ground-truth training benchmark.
The eleventh VAT rule adds 13 detections, with 26 total flags and no false rejections.

**How were the remaining errors resolved?**

I extended our engine to reject an inconsistent printed-VAT residual. On all
400 invoices it resolves the 13 baseline false approvals: six equal-subtotal/total
cases and seven other VAT discrepancies. The only added decision input is the
saved numerical residual; IDs join records and labels are used afterward for
scoring. No team flags or predictions determine our answers. Our separate 70B
experiment confirms two discrepancies and one valid control. This is not a fresh
end-to-end rerun: the raw 400-invoice extraction cache is unavailable.

**Why is deterministic financial validation necessary alongside Apertus?**

Apertus reads the document; arithmetic checks whether the printed amounts agree.
For one invoice, the printed VAT was EUR 128.19, although calculating 8.1% tax
would produce EUR 399.35. Copying the printed amount exposed a EUR 271.16
discrepancy. A model that silently corrected the amount would hide the problem.
Missing or conflicting VAT should trigger review rather than approval just
because one candidate balances.

**What evidence supports our results?**

The preserved baseline and reproducible local calculations establish **97.20%
balanced accuracy, 96.75% overall accuracy, 13 false approvals, zero false
rejections** on ground-truth training extractions. Executing the extension with
saved VAT residuals yields **100% balanced and overall accuracy, 400/400, zero
false approvals and false rejections**. Nineteen offline tests check VAT edge
cases and input independence. Sixteen residuals are missing: one correctly
classified pay invoice requires review, so this is not 100% automatic clearance.
Saved OCR, raw model
answers, evaluation results, and GPU logs support the three-PDF experiment.
The team's reported **1.00000 public Kaggle score** is a separate end-to-end
public-test result, not my benchmark score or a guarantee on the private test.
Two branches report perfect submissions; a receipt tying score to exact file
hash is still missing from the evidence reviewed.

**What was my individual contribution?**

I developed the independent data analysis and ten-rule decision engine, measured
which rules contributed, tested and rejected unsafe hypotheses, investigated
the 13 false approvals, and ran the independent Apertus 70B VAT experiment
within the $5 budget. I then implemented rule 11, preserved the original baseline,
verified 400/400 using saved financial features, and added tests and five SVG
figures. I documented reproducible results, evidence boundaries, and production
recommendations. The final pipeline and perfect public submission are a team
achievement; my contribution provides an independent benchmark and validation
of the financial reasoning.
