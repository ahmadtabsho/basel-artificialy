"""Generate five accessible, dependency-free SVG charts from reproduced aggregates.

Only summary counts enter the figures; no invoice IDs, private extraction rows,
database records, credentials or model outputs are embedded.
"""

import argparse
import json
from pathlib import Path
import xml.etree.ElementTree as ET


NS = "http://www.w3.org/2000/svg"
ET.register_namespace("", NS)
NAVY, TEAL, BLUE, MUTED = "#102B46", "#008577", "#537A9C", "#53677A"
PALE, LINE, GOLD = "#EAF6F3", "#DCE5ED", "#A35C08"


def element(parent, tag, **attrs):
    return ET.SubElement(parent, f"{{{NS}}}{tag}", {k.replace('_', '-'): str(v) for k, v in attrs.items()})


def text(parent, x, y, value, size=20, color=NAVY, weight=400, anchor="start"):
    node = element(parent, "text", x=x, y=y, fill=color, font_size=size,
                   font_weight=weight, text_anchor=anchor)
    node.text = str(value)
    return node


def rect(parent, x, y, width, height, color, radius=10):
    return element(parent, "rect", x=x, y=y, width=width, height=height, rx=radius, fill=color)


def canvas(title, subtitle, height=720, invoice_count=400):
    root = ET.Element(f"{{{NS}}}svg", {
        "width": "1200", "height": str(height), "viewBox": f"0 0 1200 {height}",
        "role": "img", "aria-labelledby": "title description",
        "font-family": "Segoe UI, Arial, sans-serif",
    })
    element(root, "title", id="title").text = title
    element(root, "desc", id="description").text = subtitle
    rect(root, 0, 0, 1200, height, "#FFFFFF", 0)
    rect(root, 0, 0, 12, height, TEAL, 0)
    text(root, 60, 45, "PRISMAI / INDEPENDENT ANALYSIS", 15, TEAL, 700)
    text(root, 60, 96, title, 34, weight=700)
    text(root, 60, 132, subtitle, 18, MUTED)
    element(root, "line", x1=60, x2=1140, y1=height-70, y2=height-70, stroke=LINE)
    text(root, 60, height-39, f"{invoice_count} training invoices · Ground-truth fields + saved VAT residuals where stated", 16, MUTED)
    text(root, 60, height-16, "Independent benchmark; not fresh end-to-end extraction or the public Kaggle score.", 15, MUTED)
    return root


def save(root, directory, name):
    ET.indent(root)
    ET.ElementTree(root).write(directory / name, encoding="utf-8", xml_declaration=True)


def render(report, directory):
    directory.mkdir(parents=True, exist_ok=True)
    extended = report["extended_benchmark"]
    base, final = report["metrics"], extended["metrics"]
    rows = extended["rule_contributions"]
    vat = next(row for row in rows if row["rule"] == "vat_reconciliation")
    stages = extended["stages"]
    root = canvas("Complete benchmark evolution", "Balanced accuracy · Four baseline stages, then one additional financial input", invoice_count=final["n"])
    names = ["Required fields + vendor lookup", "+ Blacklist and paid duplicates",
             "+ Registered IBAN mismatch", "+ Checksum and amount anomaly", "+ Saved printed-VAT residual"]
    for i, (name, stage) in enumerate(zip(names, stages)):
        y = 200 + i * 71
        value = stage["balanced_accuracy"] * 100
        text(root, 60, y+25, name, 19, weight=600 if i == 4 else 400)
        rect(root, 420, y, 620, 38, "#F0F4F8")
        rect(root, 420, y, 620*value/100, 38, TEAL if i == 4 else BLUE)
        text(root, 1138, y+28, f"{value:.2f}%", 24, TEAL if i == 4 else NAVY, 700, "end")
    for tick in [0, 25, 50, 75, 100]:
        text(root, 420+620*tick/100, 571, str(tick), 15, MUTED, anchor="middle")
    text(root, 60, 615, "The final step changes the evidence: saved VAT residuals supplement ground-truth fields.", 18, GOLD)
    save(root, directory, "benchmark_evolution.svg")

    root = canvas("Contributions of all eleven rules", "Rules 1-10: ground-truth fields | Rule 11: saved VAT residuals", 850, final["n"])
    labels = ["Missing number", "Missing total", "Missing UID", "Missing IBAN", "Unknown vendor",
              "Blacklist", "Already paid", "IBAN mismatch", "IBAN checksum", "Amount anomaly", "VAT reconciliation"]
    text(root, 365, 180, "ADDITIONAL DETECTIONS", 15, MUTED, 700)
    text(root, 997, 180, "FIRES", 15, MUTED, 700, "end")
    text(root, 1138, 180, "UNIQUE", 15, MUTED, 700, "end")
    for i, (row, label) in enumerate(zip(rows, labels)):
        y = 202 + 46*i
        if i == 10:
            rect(root, 48, y-5, 1100, 44, PALE)
        text(root, 60, y+24, f"R{i+1:02d}  {label}", 21, weight=600 if i == 10 else 400)
        new = row["sequential_new"]["not_pay"]
        rect(root, 365, y+2, 490, 29, "#F0F4F8")
        if new:
            rect(root, 365, y+2, 490*new/100, 29, TEAL if i == 10 else BLUE)
        text(root, 887, y+24, new, 21, NAVY, 700, "end")
        text(root, 997, y+24, row["fires"]["not_pay"], 21, NAVY, 600, "end")
        text(root, 1138, y+24, row["unique_catches"]["not_pay"], 21, NAVY, 600, "end")
    new_total = sum(row["sequential_new"]["not_pay"] for row in rows)
    false_rejections = final["false_rejections"]
    text(root, 60, 746, f"Sequential contributions sum to {new_total} detections. All eleven rules fire on {false_rejections} valid pay invoices.", 18, MUTED)
    save(root, directory, "rule_contributions.svg")

    resolved = len(extended["resolved_baseline_errors"])
    equal = sum(row["subtotal"] == row["total"] for row in report["remaining_errors"])
    root = canvas("The remaining errors, resolved", "Original ground-truth benchmark to extension using saved VAT residuals", invoice_count=final["n"])
    cards = [(60, "BASELINE FALSE APPROVALS", base["false_approvals"], BLUE),
             (435, "NEW DETECTIONS FROM VAT", resolved, TEAL),
             (810, "EXTENDED FALSE APPROVALS", final["false_approvals"], TEAL)]
    for x, label, value, color in cards:
        rect(root, x, 193, 330, 232, PALE if color == TEAL else "#EEF3F8")
        text(root, x+24, 234, label, 14, color, 700)
        text(root, x+165, 352, value, 92, color, 700, "middle")
    text(root, 410, 320, "→", 32, MUTED, anchor="middle")
    text(root, 785, 320, "→", 32, MUTED, anchor="middle")
    text(root, 60, 482, f"{equal} equal subtotal / total cases  +  {resolved-equal} other VAT discrepancies", 27, weight=600)
    text(root, 60, 529, f"VAT flags {vat['fires']['not_pay']} invoices: {resolved} new catches and {vat['fires']['not_pay']-resolved} overlaps with baseline rules.", 21, MUTED)
    text(root, 60, 579, "No invoice-ID rules. Labels and final team predictions are excluded from prediction inputs.", 18, GOLD)
    save(root, directory, "vat_errors_resolved.svg")

    root = canvas("Final confusion matrix", "Extended: ground-truth fields + saved VAT residuals | True rows / predicted columns", 760, final["n"])
    matrix = final["confusion_matrix_true_rows_predicted_columns"]
    text(root, 550, 190, "PREDICTED PAY", 18, MUTED, 700, "middle")
    text(root, 900, 190, "PREDICTED NOT PAY", 18, MUTED, 700, "middle")
    for i, actual in enumerate(["pay", "not_pay"]):
        text(root, 315, 289+i*160, "TRUE " + actual.replace('_', ' ').upper(), 20, NAVY, 700, "end")
        for j, predicted in enumerate(["pay", "not_pay"]):
            x, y = 390+j*350, 215+i*160
            diagonal = i == j
            rect(root, x, y, 320, 140, TEAL if diagonal else "#EEF3F8")
            text(root, x+160, y+94, matrix[actual][predicted], 70,
                 "#FFFFFF" if diagonal else MUTED, 700, "middle")
    text(root, 60, 587, f"{final['correct']}/{final['n']} correct  ·  Balanced accuracy {final['balanced_accuracy']:.0%}  ·  Both class recalls {final['recall']['pay']:.0%}", 25, TEAL, 700)
    text(root, 60, 635, f"VAT evidence missing for {extended['requires_review']} rows; {extended['pay_classifications_requiring_review']} pay classification requires review.", 21, GOLD)
    save(root, directory, "final_confusion_matrix.svg")

    root = canvas("Original vs extended engine", f"Same {final['n']} training invoices and frozen baseline rules; one added VAT feature", 790, final["n"])
    for x, title, metric, color in [(60, "TEN-RULE BASELINE", base, BLUE), (620, "ELEVEN-RULE EXTENSION", final, TEAL)]:
        rect(root, x, 182, 520, 379, "#EEF3F8" if color == BLUE else PALE)
        text(root, x+28, 226, title, 19, color, 700)
        text(root, x+28, 294, f"{metric['correct']} / {metric['n']}", 55, color, 700)
        for i, (label, value) in enumerate([
            ("Balanced accuracy", f"{metric['balanced_accuracy']:.2%}"),
            ("Overall accuracy", f"{metric['accuracy']:.2%}"),
            ("False approvals", metric["false_approvals"]), ("False rejections", metric["false_rejections"]),
        ]):
            text(root, x+28, 353+i*51, label, 22, MUTED)
            text(root, x+490, 353+i*51, value, 25, color, 700, "end")
    text(root, 60, 602, "Baseline: ground-truth fields only. Extension: the same fields + saved VAT residuals.", 21, MUTED)
    text(root, 60, 650, f"Binary accuracy is not automatic clearance: {extended['auto_pay_eligible']} pay-eligible, {extended['pay_classifications_requiring_review']} pay case held for VAT review.", 21, GOLD)
    save(root, directory, "engine_comparison.svg")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    render(json.loads(args.report.read_text(encoding="utf-8")), args.output_dir)
    print(f"Generated five SVG figures in {args.output_dir}")


if __name__ == "__main__":
    main()
