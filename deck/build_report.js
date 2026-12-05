// Technical report as a 6-page A4 PowerPoint: node deck/build_report.js -> deck/report/PrismAI_technical_report.pptx
// Needs PPTX_SKILL (apply_theme.js) and NODE_PATH=deck/node_modules. Figures: outputs/tabpfn_robustness.json,
// outputs/cv_results.csv, outputs/features_pred.csv; screenshots in deck/report/fig are from the running desk.
const path = require("path");
const fs = require("fs");
const pptxgen = require("pptxgenjs");
const { applyTheme } = require(path.join(process.env.PPTX_SKILL, "scripts", "apply_theme.js"));

const ROOT = path.resolve(__dirname, "..");
const FIG = (f) => path.join(__dirname, "report", "fig", f);
const STATIC = process.argv.includes("--static");   // the PDF is exported from the static copy: a PDF cannot animate
const OUT = path.join(__dirname, "report", STATIC ? "PrismAI_technical_report_static.pptx" : "PrismAI_technical_report.pptx");
const GIF = (f) => path.join(__dirname, "prismai", "assets", f);
const ROB = JSON.parse(fs.readFileSync(path.join(ROOT, "outputs", "tabpfn_robustness.json"), "utf8"));

const THEME = { name: "PrismAI report", headFontFace: "Arial", bodyFontFace: "Arial",
  colors: { dk1: "16181D", lt1: "FFFFFF", dk2: "3D4350", lt2: "F4F1E9", accent1: "0D7680", accent2: "1F8A4C",
            accent3: "D52B1E", accent4: "5D636E", accent5: "A86A12", accent6: "E1F0F0", hlink: "0D7680", folHlink: "5D636E" } };
const INK = "16181D", INK2 = "3D4350", SOFT = "5D636E", FAINT = "9AA0AA", LINE = "DCD6C9", LINE2 = "ECE7DC",
      TINT = "F4F1E9", TEAL = "0D7680", TEALT = "E1F0F0", RED = "D52B1E", GREEN = "1F8A4C", AMBER = "A86A12", AMBT = "FBF1DE";

const pres = new pptxgen();
pres.defineLayout({ name: "A4P", width: 8.27, height: 11.69 });
pres.layout = "A4P";
pres.title = "PrismAI technical report";
pres.author = "Team PrismAI";
pres.theme = { headFontFace: "Arial", bodyFontFace: "Arial" };
const W = 8.27, M = 0.55, CW = W - 2 * M;
const FONT = "Arial", MONO = "Consolas";

pres.defineSlideMaster({
  title: "Page", background: { color: "FFFFFF" },
  objects: [{ text: { text: "PrismAI  ·  technical report  ·  Hack Apertus 2026", options: { x: M, y: 11.25, w: 5, h: 0.2,
    fontSize: 7, color: FAINT, margin: 0, fontFace: FONT } } }],
  slideNumber: { x: W - M - 0.6, y: 11.25, w: 0.6, h: 0.2, fontSize: 7, color: FAINT, align: "right", margin: 0, fontFace: FONT },
});

// ------------------------------------------------------------ text helpers
// markup: **bold**  `code`  _italic_
function runs(s, base = {}) {
  const out = [];
  const re = /(\*\*[^*]+\*\*|`[^`]+`|_[^_]+_)/g;
  let last = 0, m;
  while ((m = re.exec(s))) {
    if (m.index > last) out.push({ text: s.slice(last, m.index), options: { ...base } });
    const t = m[0];
    if (t.startsWith("**")) out.push({ text: t.slice(2, -2), options: { ...base, bold: true, color: base.boldColor || INK } });
    else if (t.startsWith("`")) out.push({ text: t.slice(1, -1), options: { ...base, fontFace: MONO, color: INK } });
    else out.push({ text: t.slice(1, -1), options: { ...base, italic: true } });
    last = m.index + t.length;
  }
  if (last < s.length) out.push({ text: s.slice(last), options: { ...base } });
  return out;
}
const plain = (s) => s.replace(/\*\*|`|_(?=\S)|(?<=\S)_/g, "");
const LH = 1.22;
function lines(s, w, size, k = 0.5) {
  const cpl = Math.max(8, (w * 72) / (size * k));
  return plain(s).split("\n").reduce((n, part) => n + Math.max(1, Math.ceil((part.length * 1.04) / cpl)), 0);
}
const hOf = (s, w, size, k) => (lines(s, w, size, k) * size * LH) / 72;

function P(sl, s, x, y, w, o = {}) {
  const size = o.size || 9.1;
  const h = o.h || hOf(s, w, size) + 0.03;
  sl.addText(runs(s, { color: o.color || INK2 }), { x, y, w, h, fontSize: size, fontFace: FONT, margin: 0, valign: "top",
    isTextBox: true, lineSpacingMultiple: 1.05, bold: o.bold, align: o.align || "left" });
  return h;
}
function H2(sl, n, s, x, y, w = CW) {
  sl.addText([{ text: n + "  ", options: { color: TEAL } }, { text: s, options: { color: INK } }],
    { x, y, w, h: 0.3, fontSize: 12.5, bold: true, fontFace: FONT, margin: 0, isTextBox: true });
  return 0.36;
}
function H3(sl, s, x, y, w) {
  sl.addText(s, { x, y, w, h: 0.2, fontSize: 9, bold: true, color: INK, fontFace: FONT, margin: 0, isTextBox: true });
  return 0.24;
}
function bullets(sl, items, x, y, w, o = {}) {
  const size = o.size || 8.9, gap = o.gap ?? 0.05;
  let h = 0;
  const arr = [];
  items.forEach((s, i) => {
    const rs = runs(s, { color: INK2 });
    rs[rs.length - 1].options.breakLine = i < items.length - 1;
    rs[0].options.bullet = o.numbered ? { type: "number" } : { indent: 9 };
    rs[0].options.paraSpaceAfter = gap * 72;
    arr.push(...rs);
    h += hOf(s, w - 0.16, size) + gap;
  });
  sl.addText(arr, { x, y, w, h: h + 0.02, fontSize: size, fontFace: FONT, margin: 0, valign: "top", isTextBox: true, lineSpacingMultiple: 1.05 });
  return h + 0.02;
}
function box(sl, s, x, y, w, fill = TEALT, size = 8.4) {
  const h = hOf(s, w - 0.3, size) + 0.24;
  sl.addShape(pres.ShapeType.roundRect, { x, y, w, h, rectRadius: 0.08, fill: { color: fill }, line: { color: fill, width: 0 } });
  P(sl, s, x + 0.15, y + 0.11, w - 0.3, { size });
  return h;
}
function cap(sl, s, x, y, w) { return P(sl, s, x, y, w, { size: 7.2, color: SOFT }) + 0.04; }
function img(sl, f, x, y, w, ratio, frame = true, gif = null) {
  if (gif && !STATIC) ratio = gif[1];
  const h = w / ratio;
  if (frame) sl.addShape(pres.ShapeType.roundRect, { x: x - 0.02, y: y - 0.02, w: w + 0.04, h: h + 0.04, rectRadius: 0.06,
    fill: { color: "FFFFFF" }, line: { color: LINE, width: 0.6 } });
  sl.addImage({ path: gif && !STATIC ? GIF(gif[0]) : FIG(f), x, y, w, h, altText: gif && !STATIC ? "Desk recording: " + gif[0] : f });
  return h + 0.04;
}
// table with estimated row heights; cells are strings with markup, or {t, o}
function table(sl, rows, x, y, colW, o = {}) {
  const size = o.size || 7.6, pad = 0.035;
  const hs = rows.map((r, i) => Math.max(...r.map((c, j) => {
    const t = typeof c === "string" ? c : c.t;
    return hOf(t, colW[j] - 0.12, size, 0.46);
  })) + 2 * pad + 0.02);
  const data = rows.map((r, i) => r.map((c, j) => {
    const t = typeof c === "string" ? c : c.t, co = typeof c === "string" ? {} : c.o;
    const head = i === 0 && !o.noHead;
    return { text: runs(t, { color: head ? SOFT : INK2 }), options: { bold: head, fontSize: head ? size - 0.4 : size,
      fill: { color: (o.fills && o.fills[i]) || "FFFFFF" }, align: (o.right || []).includes(j) ? "right" : "left",
      valign: "top", ...co } };
  }));
  sl.addTable(data, { x, y, w: colW.reduce((a, b) => a + b, 0), colW, rowH: hs, fontFace: FONT, margin: [pad * 72, 0.06 * 72, pad * 72, 0.06 * 72],
    border: { type: "solid", pt: 0.5, color: LINE2 }, autoPage: false });
  return hs.reduce((a, b) => a + b, 0) + 0.06;
}
const axis = { catAxisLabelColor: SOFT, valAxisLabelColor: SOFT, catAxisLabelFontFace: FONT, valAxisLabelFontFace: FONT,
  catAxisLabelFontSize: 7, valAxisLabelFontSize: 7, valGridLine: { color: "E8E4DA", size: 0.5 }, catGridLine: { style: "none" },
  dataLabelFontFace: FONT, legendFontFace: FONT, legendFontSize: 7, legendColor: INK2, titleFontFace: FONT, titleFontSize: 8,
  titleColor: INK, showTitle: true };
function lineChart(sl, title, series, x, y, w, h, o = {}) {
  sl.addChart(pres.ChartType.line, series, { x, y, w, h, title, chartColors: series.map(s => s.color), lineSize: 1.75,
    lineDataSymbol: "circle", lineDataSymbolSize: 5, showLegend: true, legendPos: "b", valAxisLabelFormatCode: '0"%"',
    showCatAxisTitle: true, catAxisTitleFontSize: 7, catAxisTitleColor: SOFT, ...axis, ...o, objectName: title, altText: title });
}
const page = (title) => { pres.addSection({ title }); return pres.addSlide({ masterName: "Page", sectionTitle: title }); };

// ============================================================ PAGE 1
{
  const s = page("Summary and data");
  s.addImage({ path: FIG("prismai-logo.png"), x: M, y: 0.5, w: 1.55, h: 1.55 / 4.14, altText: "PrismAI" });
  P(s, "Technical report\nHack Apertus 2026, Basel · artificialy challenge\n5 December 2026", W - M - 3, 0.45, 3, { size: 7.4, color: SOFT, align: "right", h: 0.45 });
  let y = 1.12;
  s.addText("PrismAI: deciding which supplier invoices to pay, with Apertus, the company's own books and in-context learning",
    { x: M, y, w: CW, h: 0.72, fontSize: 18, bold: true, color: INK, fontFace: FONT, margin: 0, valign: "top", isTextBox: true });
  y += 0.8;
  y += P(s, "Team PrismAI: Ahmad Tabsho, Tacdin Özmen, Roya Salehi, Yunie Lee, Vinayak Kashyap  ·  code: github.com/ahmadtabsho/basel-artificialy", M, y, CW, { size: 7.8, color: SOFT }) + 0.1;
  y += P(s, "PrismAI reads supplier invoices (born-digital PDFs, scans and phone photos, in German, French, Italian and English), extracts the 15 fields the challenge asks for, checks them against the buyer's ERP data and decides **pay** or **not pay**, with the reason written next to every decision. Apertus-70B does the reading and the explaining. Plain code checks the facts. TabPFN v2 scores what the rules leave open, and it is never trained: the labelled invoices are given to it as context. Everything runs inside the customer's network.", M, y, CW, { size: 9.4 }) + 0.12;
  const K = [["1.00000", "public leaderboard score (baseline 0.777)"], ["400 / 400", "training invoices with all 15 fields right"],
             ["100 %", "5-fold CV accuracy, log-loss 0.0009; same on unseen vendors"], ["6 / 6", "disguised invoices decided right, 90 / 90 fields"],
             ["0.25 %", "wrong automatic decisions with 20 % of audit facts blanked"]];
  const kw = (CW - 4 * 0.1) / 5;
  K.forEach(([v, l], i) => {
    const x = M + i * (kw + 0.1);
    s.addShape(pres.ShapeType.roundRect, { x, y, w: kw, h: 0.82, rectRadius: 0.07, fill: { color: "FFFFFF" }, line: { color: LINE, width: 0.6 } });
    s.addText(v, { x: x + 0.09, y: y + 0.08, w: kw - 0.18, h: 0.27, fontSize: 13, bold: true, color: INK, fontFace: FONT, margin: 0, isTextBox: true });
    P(s, l, x + 0.09, y + 0.38, kw - 0.18, { size: 6.8, color: SOFT, h: 0.4 });
  });
  y += 0.98;
  y += H2(s, "1", "The task and what the data told us", M, y);
  const L = 4.25, RX = M + L + 0.25, RW = CW - L - 0.25;
  let yl = y;
  yl += P(s, "The organisers gave us 600 invoices addressed to Elsinore Research AG in Basel: 400 labelled with the 15 fields and a disposition, 200 to predict. Next to them sits an SQLite extract of the ERP with the vendor master, a blacklist and the invoices already paid. The score multiplies the weighted field accuracy by the balanced accuracy of the pay / not pay decision, so a misread field and a wrong decision both cost points.", M, yl, L) + 0.07;
  yl += P(s, "We spent the first day reading invoices before writing any rule. Four findings shaped the whole design:", M, yl, L) + 0.05;
  yl += bullets(s, [
    "**Most invoices are pictures.** 358 of the 400 training PDFs have no text layer (scans, faxes, phone photos), so OCR quality sets the ceiling for the field score.",
    "**Every refusal has a checkable cause.** 232 invoices (58 %) are refused. The labels only say pay or not pay, so we traced each refusal to the first fact that explains it (Fig. 1). All 232 trace to something we can test against the ERP data or with arithmetic. None needed judgement.",
    "**The UID is the only reliable vendor key.** 72 % of vendor-master fields are empty, but every vendor has its Swiss UID. Vendors are matched on UID and IBAN, never on the name alone.",
    "**The noise is deliberate.** Typos such as _Auttomatisme_ are planted and must be returned as printed; blacked-out fields must come back empty. A model that helpfully corrects text loses points."],
    M, yl, L, { numbered: true, gap: 0.05 }) + 0.06;
  yl += box(s, "**Design consequence.** Deterministic checks decide wherever a fact decides. A learned model only covers what the rules leave open. The language model reads and explains, but never decides a payment on its own.", M, yl, L) + 0.07;
  yl += H3(s, "What is in the repository", M, yl, L);
  table(s, [["`elsinore/`", "the pipeline: ingest, extract, audit, classify, orchestrate; one `run.py` command per stage"],
    ["`ui/`", "the review desk: queue, field correction, approvals with a reason, four-eyes IBAN changes, dashboard, audit report"],
    ["`scripts/`", "dual-OCR cross-check, rescue pass, six-disguise stress set, TabPFN robustness experiments"],
    ["`outputs/`", "submission, `audit_trail.jsonl` with the evidence for every test invoice, CV results"]],
    M, yl, [0.75, L - 0.75], { size: 7.6, noHead: true });

  let yr = y;
  const R = [["Missing mandatory field", 58], ["Vendor UID not on file", 38], ["Already paid (duplicate)", 31], ["IBAN of another vendor", 19],
    ["VAT does not add up", 18], ["IBAN differs from master", 15], ["Blacklisted name", 13], ["Blacklisted UID", 13], ["Blacklisted IBAN", 11],
    ["Total shifted by a decimal", 8], ["Invalid IBAN checksum", 8]].reverse();
  s.addChart(pres.ChartType.bar, [{ name: "Refused invoices", labels: R.map(r => r[0]), values: R.map(r => r[1]) }], {
    x: RX - 0.05, y: yr, w: RW + 0.05, h: 3.7, barDir: "bar", chartColors: [RED], barGapWidthPct: 40, showValue: true,
    dataLabelPosition: "outEnd", dataLabelColor: INK, dataLabelFontSize: 7, showLegend: false, valAxisHidden: true,
    ...axis, valGridLine: { style: "none" }, title: "Why 232 invoices were refused", objectName: "refusal reasons",
    altText: "Refusal reasons: missing field 58, unknown UID 38, duplicate 31, IBAN of another vendor 19, VAT 18, IBAN differs 15, blacklisted name 13, UID 13, IBAN 11, decimal shift 8, invalid IBAN 8" });
  yr += 3.73;
  yr += cap(s, "**Fig. 1.** First fact that explains each refused training invoice, traced in code and checked by hand.", RX, yr, RW) + 0.06;
  yr += table(s, [["Training invoices", "n", "share"], ["Image only (scan, fax, photo)", "358", "90 %"], ["Born-digital text layer", "42", "10 %"],
    ["Carry a Swiss QR-bill", "235", "59 %"], ["Refused (not pay)", "232", "58 %"], ["English / German / Italian / French", { t: "151 / 95 / 89 / 65", o: { colspan: 2 } }]],
    RX, yr, [RW - 1.05, 0.55, 0.5], { right: [1, 2], size: 8 });
}

// ============================================================ PAGE 2
{
  const s = page("Architecture");
  let y = 0.5;
  y += H2(s, "2", "Architecture and data flow", M, y);
  y += P(s, "Five steps run one after the other for each invoice. Every step writes what it did to the audit trail, so the reason for a decision can always be traced back to a line on the page.", M, y, CW) + 0.08;
  // diagram in native shapes, laid out on a 760 x 292 grid
  const k = CW / 760, X = (v) => M + v * k, Y = (v) => y + v * k;
  const rect = (x, yy, w, h, fill, line, dash) => s.addShape(pres.ShapeType.roundRect, { x: X(x), y: Y(yy), w: w * k, h: h * k,
    rectRadius: 0.06, fill: { color: fill }, line: { color: line, width: 0.9, dashType: dash || "solid" } });
  const txt = (x, yy, w, t, o = {}) => s.addText(runs(t, { color: o.color || INK2 }), { x: X(x), y: Y(yy), w: w * k, h: (o.h || 14) * k,
    fontSize: o.size || 7, bold: o.bold, fontFace: FONT, margin: 0, valign: "top", isTextBox: true });
  const ln = (x1, y1, x2, y2, color = INK2, o = {}) => s.addShape(pres.ShapeType.line, { x: X(Math.min(x1, x2)), y: Y(Math.min(y1, y2)),
    w: Math.abs(x2 - x1) * k || 0.001, h: Math.abs(y2 - y1) * k || 0.001, flipV: y2 < y1, flipH: x2 < x1,
    line: { color, width: 1, endArrowType: o.end ? "triangle" : undefined, beginArrowType: o.begin ? "triangle" : undefined, dashType: o.dash || "solid" } });
  rect(6, 6, 748, 236, "FAF8F3", TEAL, "dash");
  txt(20, 14, 600, "Company network: everything in this box runs on the customer's own servers", { bold: true, color: TEAL, size: 7.6 });
  rect(20, 44, 122, 66, "FFFFFF", LINE); txt(30, 52, 110, "**Intake**\nmail inbox, scanner, upload, batch or ZIP", { h: 54 });
  rect(20, 140, 122, 80, "FFFFFF", LINE); txt(30, 148, 110, "**ERP extract**\nvendor master, blacklist, paid invoices (SQLite)", { h: 66 });
  const steps = [[162, "1 Read", "text layer, PP-OCRv6, Tesseract, QR-bill · CPU", "FFFFFF", INK],
    [278, "2 Extract", "verbatim spans in a JSON schema · Apertus", TEALT, TEAL],
    [394, "3 Check", "15 hard rules, 63 audit facts · CPU, SQLite", "FFFFFF", INK],
    [510, "4 Score", "TabPFN v2, 400 rows in context · GPU 0.2 GB", AMBT, AMBER],
    [626, "5 Decide", "rule hit: stop. P<0.15 pay, >0.85 stop, else judge + person", "FFFFFF", INK]];
  steps.forEach(([x, t, d, f, c], i) => {
    rect(x, 44, i === 4 ? 116 : 104, 66, f, c);
    txt(x + 8, 51, i === 4 ? 104 : 92, `**${t}**`, { color: c, size: 7.6 });
    txt(x + 8, 66, i === 4 ? 104 : 92, d, { h: 42, size: 6.6 });
  });
  [[142, 160], [266, 276], [382, 392], [498, 508], [614, 624]].forEach(([a, b]) => ln(a, 77, b, 77, INK2, { end: true }));
  ln(142, 200, 446, 200); ln(446, 200, 446, 112, INK2, { end: true });
  ln(684, 110, 684, 146, INK2, { end: true });
  rect(162, 140, 212, 56, TEALT, TEAL);
  txt(172, 147, 196, "**Apertus-70B on vLLM**", { color: TEAL, size: 7.6 });
  txt(172, 162, 196, "open weights, served in-house, replies cached by request hash", { h: 30, size: 6.6 });
  ln(330, 138, 330, 112, TEAL, { end: true, begin: true });
  ln(356, 138, 356, 124, TEAL, { dash: "dash" }); ln(356, 124, 648, 124, TEAL, { dash: "dash" }); ln(648, 124, 648, 112, TEAL, { end: true, dash: "dash" });
  txt(452, 127, 200, "grey zone only: Apertus-70B-thinking", { color: TEAL, size: 6.4 });
  rect(520, 148, 222, 72, "FFFFFF", LINE);
  txt(530, 155, 206, "**Review desk and audit log**\nFastAPI, SQLite: every field, check, model call and human action, with name and reason; ledger export", { h: 62, size: 6.6 });
  txt(20, 250, 730, "**Outside the network at run time: nothing.** No external API, no telemetry. OCR, TabPFN and Apertus weights are files on disk.", { size: 7.2, h: 14, color: INK2 });
  txt(20, 268, 730, "Hackathon set-up: the Apertus endpoint was the Swiss national supercomputing centre (CSCS) behind the Keera gateway. Same open model, same code; only the URL in .env changes.", { size: 6.8, color: SOFT, h: 20 });
  y += 292 * k + 0.05;
  y += cap(s, "**Fig. 2.** Data flow. Invoice content goes to two places only: local files and the Apertus endpoint, which in production is a server inside the network.", M, y, CW) + 0.05;
  y += table(s, [["Step", "What runs", "What it produces", "Code"],
    ["**1 Read**", "PyMuPDF text layer if present; otherwise PP-OCRv6 with page-orientation search, lines rebuilt after deskewing; zoomed re-read of header and footer; Swiss QR-bill decoding", "page text with word boxes; QR payload (IBAN, amount, creditor, reference) with zero OCR error", "`ingest.py`, `qrbill.py`"],
    ["**2 Extract**", "Apertus-70B returns where each field is printed, as verbatim spans in a strict JSON schema; Python parses dates, amounts and IBANs", "the 15 fields, each with its source (span, QR, regex) and whether it was found on the page", "`extract.py`, `normalize.py`"],
    ["**3 Check**", "SQL lookups and arithmetic against the ERP extract", "63 audit facts, plain-language findings, the hard-rule hits", "`audit.py`"],
    ["**4 Score**", "TabPFN v2 with the labelled invoices as in-context examples", "P(not pay), calibrated", "`classify.py`"],
    ["**5 Decide**", "routing; in the grey zone Apertus-70B-thinking reads the evidence, a person confirms", "pay / not pay, route and reason in `audit_trail.jsonl` and on the desk", "`orchestrator.py`, `ui/`"]],
    M, y, [0.75, 2.75, 2.45, 1.22], { size: 8.6 }) + 0.14;
  const L = 3.0, RX = M + L + 0.25, RW = CW - L - 0.25;
  let yl = y;
  yl += H3(s, "How we know nothing leaves the premises", M, yl, L);
  bullets(s, [
    "**One outbound address.** The only network client in the pipeline is the Apertus client (`apertus.py`); its base URL comes from `.env`. Point it at an in-house vLLM server and no invoice byte crosses the firewall.",
    "**Local models.** PP-OCRv6 (ONNX), Tesseract and TabPFN v2 load from disk. The installed TabPFN package contains no telemetry code (we searched it).",
    "**Local state.** OCR, extraction and model-reply caches, the audit trail and the desk database are files on the server. The ERP extract is only ever opened read-only.",
    "**What Apertus sees.** One invoice's text, the schema, and in agent mode the results of five fixed tools. It never sees other invoices or the ERP tables (section 3)."], M, yl, L, { size: 9 });
  let yr = y + 0.04;
  yr += img(s, "desk_live.jpg", RX, yr, RW, 1800 / 1125, true, ["live_full.gif", 1120 / 700]);
  cap(s, "**Fig. 3.** The review desk on a laptop: an Italian phone photo after the five steps, fields boxed where they were read, decision and Apertus's reason on the right.", RX, yr + 0.02, RW);
}

// ============================================================ PAGE 3
{
  const s = page("Apertus");
  let y = 0.5;
  y += H2(s, "3", "Apertus: what it does, and how it is kept honest", M, y);
  y += P(s, "Apertus is at the centre of PrismAI, but in a role it can be trusted with. Language models read invoices remarkably well: they find the invoice date in four languages wherever it is printed and tell a customer number from an invoice number. They are also willing to fill gaps. For payments that is the one thing we cannot allow, so every Apertus output is either a quotation from the page or a piece of text a person reads.", M, y, CW) + 0.1;
  const L = 4.45, RX = M + L + 0.25, RW = CW - L - 0.25;
  let yl = y;
  yl += H3(s, "Four jobs", M, yl, L);
  yl += table(s, [["Job", "Model", "Input", "Output"],
    ["**Reads**", "70B", "OCR text of one invoice (+ QR payload)", "verbatim spans for the 15 fields, JSON schema enforced by guided decoding"],
    ["**Orchestrates**", "70B", "tool results (agent mode)", "the next call among five fixed tools, then a rationale"],
    ["**Judges**", "70B-thinking", "findings, P(not pay), fields", "a recommendation when 0.15 < P < 0.85; a person confirms"],
    ["**Explains**", "70B", "decision, failed checks", "the two-line reason the clerk reads (Fig. 4)"]], M, yl, [0.88, 0.78, 1.24, 1.55], { size: 8 });
  yl += P(s, "All calls use temperature 0 and seed 0 and are cached by a hash of the full request (model, prompt, schema). A rerun returns the same answers without calling the model.", M, yl, L, { size: 8, color: SOFT }) + 0.14;
  yl += H3(s, "Guardrails: every one came from a mistake we saw", M, yl, L);
  s._yl = yl + table(s, [["What went wrong in testing", "Guard in code"],
    ["Asked for a date, Apertus wrote 13.07.2025 as `1307-07-20`.", "Apertus returns the printed text only; Python parses every date, amount and IBAN."],
    ["With page images, it corrected the planted typo _Auttomatisme_ and invented digits.", "Text input only. Each span is re-anchored to the page text; a span that cannot be found is marked unverified."],
    ["For a blacked-out total it returned a plausible amount.", "Amounts must literally appear in the document."],
    ["It read `GR61 0161 …` as `CH91 0161 …`.", "The IBAN must be printed on the page and pass ISO 13616 mod 97; otherwise the printed token with the same account part is used."],
    ["Values in the wrong shape (an order number as invoice number, a postcode as UID).", "Validators from the data's own formats: invoice-number patterns, RF references (ISO 11649), IBAN length per country, UID `CHE-ddd.ddd.ddd` with its mod-11 check digit."],
    ["A field missed on a poor scan; a false empty field would trigger the missing-field rule.", "Rescue pass: a second OCR engine (Tesseract) re-reads the page and Apertus is asked again before an empty field is accepted."],
    ["Risk that the model talks itself into paying.", "Apertus never sets the decision. Rules and TabPFN do; the judge only runs inside the uncertainty band, its output is schema-constrained and a person signs off."]],
    M, yl, [1.75, 2.7], { size: 8 });
  yl = s._yl + 0.08;
  yl += H3(s, "One real call, end to end", M, yl, L);
  yl += P(s, "Invoice from Risorse umane Pagani SA, an Italian-language PDF, as stored by the desk. Request: `apertus-v1-5-70b`, temperature 0, at most 1,200 tokens, strict JSON schema with 23 span fields, a 2,198-character system prompt and the OCR text of this one invoice.", M, yl, L, { size: 8 }) + 0.05;
  table(s, [["Field", "Apertus returned (verbatim)", "After the Python guards"],
    ["issue_date", "`21.01.2026`", "`2026-01-21`"], ["issuer_country", "`Svizzera`", "`CH`"],
    ["issuer_uid", "`CHE-666.415.435`", "kept: mod-11 check digit passes"], ["subtotal", "`1’727.25`", "`1727.25`, found on the page"],
    ["payment_reference", "`CH16 2138 6626 0821 2743 4`", "dropped: that is the IBAN, not a QR or RF reference"]],
    M, yl, [1.2, 1.7, 1.55], { size: 7.8 });
  let yr = y + 0.02;
  yr += img(s, "panel_apertus.jpg", RX, yr, RW, 760 / 1155);
  yr += cap(s, "**Fig. 4.** The Apertus tab: the explanation for a flagged invoice, marked as written by Apertus under a schema. The tab also lists every call with its request and cache status.", RX, yr + 0.02, RW) + 0.08;
  yr += H3(s, "Context restriction", RX, yr, RW);
  bullets(s, [
    "**One invoice per call.** The prompt holds the text of exactly one document: no other invoice, no vendor list, no history.",
    "**No ERP access.** Apertus never queries the database. In agent mode it calls `ingest_pdf`, `extract_fields`, `audit_against_sqlite`, `predict_risk` and `finalize`; their results are facts it can read but not edit.",
    "**Fixed output shape.** Guided decoding (vLLM JSON schema) makes free text impossible where structure is expected.",
    "**The customer is not the vendor.** The prompt names the buyer as never being the issuer, and the code drops the buyer's UID if it comes back anyway.",
    "**Instructions printed on an invoice** cannot move money: they only reach the span extractor, and payment details are checked against the vendor master."],
    RX, yr, RW, { size: 8.6 });
}

// ============================================================ PAGE 4
{
  const s = page("Hard rules");
  let y = 0.5;
  y += H2(s, "4", "Checks against the books: 15 hard rules", M, y);
  const L = 4.45, RX = M + L + 0.25, RW = CW - L - 0.25;
  let yl = y;
  yl += P(s, "The audit turns each invoice into 63 facts and a list of findings in plain language. Fifteen of the facts are hard rules: if one fires, the invoice is not paid, whatever any model says. We kept a rule only if it was 100 % precise on the 400 labelled invoices. Together they stop all 232 refused training invoices on their own and none of the 168 payable ones.", M, yl, L) + 0.08;
  const g = (t) => [{ t: `**${t}**`, o: { colspan: 3, fill: { color: TINT } } }];
  yl += table(s, [["Rule", "hits on train", "precision"],
    g("Do we know this vendor?"), ["UID not in the vendor master", "87", "1.00"], ["Blacklisted UID / IBAN / name", "13 / 11 / 13", "1.00"],
    g("Is the invoice complete and valid?"), ["Mandatory field missing", "71", "1.00"], ["IBAN check digits (ISO 13616) / UID check digit (mod 11)", "10 / 11", "1.00"],
    ["Due date before issue date", "0", "n/a"],
    g("Did we pay it already?"), ["Same number paid before / same after normalising", "31 / 31", "1.00"],
    g("Is the money going to the right place?"), ["IBAN differs from the vendor master", "15", "1.00"], ["IBAN registered to another vendor", "19", "1.00"],
    g("Does it add up?"), ["Subtotal + VAT differs from the total by more than 1 cent", "26", "1.00"], ["Implied VAT rate is not a Swiss rate", "12", "1.00"],
    ["Total shifted by a decimal (ratio over 5 or under 0.2)", "8", "1.00"]], M, yl, [3.0, 0.85, 0.6], { size: 7.5, right: [1, 2] });
  yl += P(s, "From the pipeline's own extractions; one invoice can trigger several rules. The rest of the 63 facts (name similarity, amount against the vendor's history, QR-bill consistency, OCR quality and more) go to TabPFN as soft evidence.", M, yl, L, { size: 7.3, color: SOFT });
  let yr = y + 0.02;
  yr += img(s, "panel_checks.jpg", RX, yr, RW, 760 / 1155);
  cap(s, "**Fig. 5.** Checks tab for a known vendor's invoice with a new bank account: one hard rule fails, everything else passes. Overriding it needs a written reason.", RX, yr + 0.02, RW);
  let y2 = Math.max(yl, yr + 0.5) + 0.2;
  const fw = Math.min(CW, (10.75 - y2 - 0.45) * 1800 / 1119);
  const fh = img(s, "desk_fraud.jpg", M, y2, fw, 1800 / 1119, true, ["fraud_crop.gif", 960 / 608]);
  y2 += fh;
  cap(s, "**Fig. 6.** The same invoice on the desk. The changed IBAN is boxed in red on the photo, the decision is Do not pay, decided by a hard rule, and Apertus wrote the sentence under it. Payment redirection like this is one of the most common invoice frauds in practice.", M, y2 + 0.02, CW);
}

// ============================================================ PAGE 5
{
  const s = page("TabPFN and robustness");
  let y = 0.5;
  y += H2(s, "5", "TabPFN: a decision model that is never trained", M, y);
  const L = 4.95, RX = M + L + 0.22, RW = CW - L - 0.22;
  let yl = y;
  yl += P(s, "TabPFN v2 is a transformer pre-trained by its authors on millions of synthetic tables. We give it the labelled invoices as rows (61 numeric audit facts plus the label) and the new invoice as a query row; one forward pass returns P(not pay). There is no fitting step on our side, no hyperparameter search and no model file of ours to version.", M, yl, L, { size: 8.3 }) + 0.05;
  yl += bullets(s, [
    "**Facts, not layout.** Rows hold answers such as: is this the vendor's IBAN, how far is the amount from this vendor's median, does the QR-bill agree with the printed total. Where a field was printed never reaches the model.",
    "**Routing.** A hard rule sets P to 1. P under 0.15 pays, over 0.85 stops, anything between goes to Apertus-70B-thinking and a person. Test set: 108 stopped by a hard rule, 92 paid with P at most 0.002, none in the band.",
    "**Learning from the clerk.** An invoice a person approves or rejects on the desk becomes a new labelled row at once."], M, yl, L, { size: 8.1 }) + 0.04;
  yl += table(s, [["Decision model, 400 labelled invoices", "Accuracy", "Log-loss"], ["Hard rules only", "100 %", "0.0202"],
    ["Rules + LightGBM (trained baseline)", "99.75 %", "0.0063"], ["**Rules + TabPFN v2, 5-fold CV**", "**100 %**", "**0.0009**"],
    ["Rules + TabPFN v2, folds grouped by vendor", "100 %", "0.0007"]], M, yl, [3.35, 0.8, 0.8], { size: 7.5, right: [1, 2], fills: [null, null, null, AMBT] });
  let yr = y + 0.02;
  yr += img(s, "panel_risk.jpg", RX, yr, RW, 760 / 1155);
  yr += cap(s, "**Fig. 7.** Risk tab: P(not pay) on the routing scale and the context it came from.", RX, yr + 0.02, RW);
  y = Math.max(yl, yr) + 0.12;
  y += H2(s, "6", "Robustness, and why a new format needs no retraining", M, y);
  y += P(s, "**6.1 One invoice, six disguises.** We rebuilt a real Steiner AG invoice from the vendor master in layouts and capture qualities the system had never seen (`scripts/make_stress_pdfs.py`) and ran the unchanged pipeline (`scripts/robustness_check.py`): **90 of 90 fields and 6 of 6 decisions right.** The sixth copy differs only by a new bank account and is stopped.", M, y, CW, { size: 8.3 }) + 0.06;
  const st = [["de-digital", "German, born-digital", 1], ["fr-scan", "French, totals first, scan", 1], ["it-photo", "Italian, phone photo", 1],
              ["en-flip", "English, upside down", 1], ["de-fax", "German, fax", 1], ["en-newiban", "Same invoice, new IBAN", 0]];
  const tw = (CW - 5 * 0.1) / 6, th = 1.2;
  st.forEach(([f, l, ok], i) => {
    const x = M + i * (tw + 0.1);
    s.addImage({ path: FIG(`stress-${f}.jpg`), x, y, w: tw, h: th, sizing: { type: "crop", x: 0, y: 0, w: tw, h: th }, altText: l });
    s.addShape(pres.ShapeType.rect, { x, y, w: tw, h: th, fill: { color: "FFFFFF", transparency: 100 }, line: { color: LINE, width: 0.5 } });
    const pw = ok ? 0.36 : 0.6;
    s.addShape(pres.ShapeType.roundRect, { x: x + tw - pw - 0.05, y: y + 0.05, w: pw, h: 0.17, rectRadius: 0.05, fill: { color: ok ? GREEN : RED }, line: { color: ok ? GREEN : RED, width: 0 } });
    s.addText(ok ? "PAY" : "NOT PAY", { x: x + tw - pw - 0.05, y: y + 0.05, w: pw, h: 0.17, fontSize: 6.5, bold: true, color: "FFFFFF", align: "center", valign: "middle", fontFace: FONT, margin: 0, isTextBox: true });
    P(s, l, x, y + th + 0.03, tw, { size: 6.6, color: SOFT, h: 0.2 });
  });
  y += th + 0.28;
  y += P(s, "**6.2 Context size and missing reads.** Model alone (no hard rules) on held-out folds, 5-fold CV repeated 3 times, against LightGBM with the same features (`scripts/tabpfn_robustness.py`). With only **80 labelled invoices** TabPFN is right 98.4 % of the time (LightGBM 92.8 %); from 160 it makes no mistakes. Then we blanked a share of the audit facts, as a new layout or a bad scan would. TabPFN **becomes unsure and hands the invoice to a person** (42 % to review at 20 % blanked) while almost never being wrong on its own (0.25 %). LightGBM stays confident and is wrong on its own for 18.6 %.", M, y, CW, { size: 8.3 }) + 0.05;
  const sz = Object.keys(ROB.curve.tabpfn), B = Object.keys(ROB.blank.tabpfn), BL = B.map(b => Math.round(b * 100) + " %");
  const ser = (src, key, labels, keys) => [
    { name: "TabPFN v2", labels, values: keys.map(n => +(src.tabpfn[n][key] * 100).toFixed(2)), color: AMBER },
    { name: "LightGBM", labels, values: keys.map(n => +(src.lgbm[n][key] * 100).toFixed(2)), color: "9AA0AA" }];
  const cw = (CW - 0.15) / 2, ch = 1.85;
  lineChart(s, "Accuracy vs labelled examples", ser(ROB.curve, "acc", sz, sz), M, y, cw, ch, { valAxisMinVal: 60, valAxisMaxVal: 100, catAxisTitle: "labelled invoices given to the model" });
  lineChart(s, "Wrong and decided automatically, facts blanked", ser(ROB.blank, "auto_wrong", BL, B), M + cw + 0.15, y, cw, ch, { valAxisMinVal: 0, catAxisTitle: "share of audit facts blanked" });
  y += ch + 0.02;
  y += cap(s, "**Fig. 8.** Left: accuracy by context size. Right: invoices decided automatically (P under 0.15 or over 0.85) and wrongly, as reads get worse. At 20 % blanked TabPFN sends 42 % to a person, LightGBM 2 %.", M, y, CW) + 0.04;
  box(s, "**Why nothing has to be retrained when formats change.** Layout is absorbed by OCR and by Apertus reading spans, so a new layout produces the same facts. If it does not, TabPFN sees unfamiliar facts and routes the invoice to a person instead of guessing (Fig. 8). The person's decision is added as a row and the next invoice from that vendor is decided with it: no training job, no downtime, nothing to roll back except a row. What does need work is a genuinely new kind of fraud that none of the 63 facts measures; that is a new fact in code, not a training run.", M, y, CW, TEALT, 8.1);
}

// ============================================================ PAGE 6
{
  const s = page("Evaluation, models, deployment");
  let y = 0.5;
  y += H2(s, "7", "Evaluation procedure and reproducibility", M, y);
  const L = 4.35, RX = M + L + 0.2, RW = CW - L - 0.2;
  let yl = y;
  yl += bullets(s, [
    "**Fields.** Exact match per field against `train.csv` under the dataset's conventions (typos kept, blacked-out fields empty, due = issue + terms when no due date is printed): `run.py eval-extract`.",
    "**Decision.** 5-fold stratified CV of rules + model, and a second CV with folds grouped by vendor: `run.py cv`. Features come from our own extractions, not the ground truth, so the model meets the same noise as at test time.",
    "**Acceptance rule.** A change shipped only if the training set stayed at 400 / 400 fields and CV did not get worse. Fixes were general rules (for example: the per-line orientation classifier flips short numbers, so it is off), never per-invoice patches.",
    "**Second opinion.** A dual-OCR cross-check re-extracted every scan from Tesseract text alone; each disagreement became a rule or was explained (`scripts/crosscheck.py`).",
    "**Leaderboard.** 14 public submissions (Fig. 9). The final pipeline went 0.98426, then 0.99884 (orientation fix, 13 fields from the cross-check), then 1.00000 (IBAN country-prefix guard, one invoice)."],
    M, yl, L, { size: 7.9, gap: 0.03 });
  const SUB = [[.777, "b"], [.886, "h"], [.905, "h"], [.908, "h"], [.912, "f"], [.922, "h"], [.925, "h"], [.939, "c"], [.947, "f"], [.950, "c"], [.951, "c"], [.98426, "f"], [.99884, "f"], [1.0, "f"]];
  const sers = [["Baseline", "b", "9AA0AA"], ["Hand rules", "h", SOFT], ["Classifier", "c", AMBER], ["Final pipeline", "f", TEAL]];
  s.addChart(pres.ChartType.bar, sers.map(([n, k2]) => ({ name: n, labels: SUB.map((_, i) => String(i + 1)), values: SUB.map(d => d[1] === k2 ? d[0] : 0) })), {
    x: RX - 0.05, y, w: RW + 0.05, h: 2.3, barDir: "col", barGrouping: "stacked", barGapWidthPct: 35, chartColors: sers.map(x => x[2]),
    valAxisMinVal: 0.75, valAxisMaxVal: 1.0, valAxisMajorUnit: 0.05, valAxisLabelFormatCode: "0.00", showLegend: true, legendPos: "b",
    ...axis, title: "Every public submission, sorted", objectName: "submissions", altText: "14 public submissions from 0.777 to 1.000" });
  const yr = y + 2.32 + cap(s, "**Fig. 9.** Public scores, lowest to highest. Grey: hand rules; amber: classifier; teal: final pipeline.", RX, y + 2.32, RW);
  y = Math.max(yl, yr) + 0.04;
  y += P(s, "Caveat: the rules were found while studying the same 400 invoices, so CV on them is optimistic. The vendor-grouped CV, the six disguised invoices and the public score are the fairer evidence.", M, y, CW, { size: 7.5, color: SOFT }) + 0.05;
  y += box(s, "**Rerun from scratch.** `pip install -r requirements.txt`; put `KEERA_API_KEY`, `KEERA_BASE_URL` and `DATA_DIR` in `.env`; then `run.py ingest`, `extract`, `scripts/rescue_missing.py`, `eval-extract`, `cv`, `predict --adjudicate`. Apertus replies are cached by request hash and seeds are fixed (Apertus seed 0, TabPFN random_state 0, CV seeds 0 to 2), so a rerun gives the same `submission.csv` byte for byte. Desk: `python -m ui.server`.", M, y, CW, TINT, 7.7) + 0.1;
  y += H2(s, "8", "Every model we used, with versions", M, y);
  y += table(s, [["Model", "Version", "Role", "Runs on", "When"],
    ["**Apertus 70B Instruct** (Swiss AI Initiative, open weights)", "`apertus-v1-5-70b`", "span extraction, agent orchestration, explanations", "vLLM; in Basel CSCS via Keera", "runtime"],
    ["**Apertus 70B thinking**", "`apertus-v1-5-70b-thinking`", "grey-zone judge (no test invoice needed it)", "same", "runtime"],
    ["**TabPFN v2** classifier (Prior Labs, open weights)", "tabpfn 10.3.0, v2 weights", "P(not pay) in context over 61 audit facts", "local GPU, torch 2.14.1+cu130", "runtime"],
    ["**PP-OCRv6** det + rec, small (PaddleOCR)", "ONNX; rapidocr 3.10.0, onnxruntime 1.26.0", "text on scans, faxes, photos", "local CPU", "runtime"],
    ["**Tesseract** LSTM", "5.5.0", "rescue pass; cross-check in development", "local CPU", "runtime, dev"],
    ["**LightGBM**", "4.7.0", "baseline for comparison, not in the decision path", "local CPU", "dev"],
    ["Apertus with page images", "tested, dropped", "invented digits and fixed planted typos", "n/a", "dev"],
    ["Claude (Anthropic), coding assistant", "Claude Code", "help writing code and documents; not part of PrismAI, takes no decision", "external", "dev only"]],
    M, y, [1.85, 1.5, 1.95, 1.27, 0.6], { size: 7.1 });
  y += P(s, "Other components (not models): PyMuPDF 2.2, zxing-cpp 3.2.1 (QR-bills), SQLite, scikit-learn 1.8.0, FastAPI 0.136.1, Python 3.14.5. Development hardware: one laptop, RTX 3060 Laptop GPU (6 GB).", M, y, CW, { size: 7.2, color: SOFT }) + 0.1;
  const L2 = 3.5, RX2 = M + L2 + 0.22, RW2 = CW - L2 - 0.22;
  let y1 = y + H2(s, "9", "Memory, latency, throughput", M, y, L2);
  table(s, [
    ["**GPU memory**", "TabPFN peaks at 167 MB with 400 rows. Apertus-70B needs about 70 GB in FP8 (one 80 GB card) or two cards in BF16; sizing from the weights, we did not host it ourselves."],
    ["**One invoice**", "About 40 s for a phone photo: OCR 7 s, Apertus 24 to 32 s, checks 20 ms, TabPFN 2 to 3 s. Born-digital PDFs skip OCR."],
    ["**Throughput**", "600 invoices: OCR 40 min on 6 CPU workers and Apertus 35 min with 10 parallel calls, overlapping. About 900 an hour today; more CPU cores clear 1,000."]],
    M, y1, [0.85, L2 - 0.85], { size: 7.2, noHead: true });
  let y3 = y + H2(s, "10", "Trade-offs and limits", RX2, y, RW2);
  bullets(s, [
    "**Spans instead of free extraction:** more Python to write, but no invented values.",
    "**Rules before models:** auditable and exact; a fraud nobody wrote a fact for is only caught if TabPFN finds it odd.",
    "**TabPFN over a trained model:** seconds instead of milliseconds per call, in exchange for no training and honest uncertainty. Documented for up to 10,000 rows; beyond that, context is sampled per vendor.",
    "**Swiss-first:** the vendor key is the Swiss UID, as in the challenge. Foreign VAT numbers (34 countries, with check digits) are read and shown to people; without a Swiss UID the rate rule uses that country's rates. The model never sees these facts.",
    "**Least tested path:** no test invoice reached the grey zone, so the judge ran on training cases only. Apertus-8B is not benchmarked yet."],
    RX2, y3, RW2, { size: 7.2, gap: 0.02 });
}

(async () => {
  await pres.writeFile({ fileName: OUT });
  await applyTheme(OUT, THEME);
  console.log("wrote", OUT);
})().catch((e) => { console.error(e); process.exit(1); });
