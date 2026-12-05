// PrismAI pitch, 10 slides: node deck/build_prismai.js  ->  deck/prismai/PrismAI_pitch.pptx
// Needs PPTX_SKILL (path of the pptx skill, for apply_theme.js).
// Figures come from the repo: README, outputs/cv_results.csv, outputs/tabpfn_robustness.json,
// robustness/stress/results.json. GIFs are screen recordings of the running desk (ui/), made on 2026-12-05.
const path = require("path");
const fs = require("fs");
const pptxgen = require("pptxgenjs");
const React = require("react");
const RDS = require("react-dom/server");
const sharp = require("sharp");
const Fi = require("react-icons/fi");
const { applyTheme } = require(path.join(process.env.PPTX_SKILL, "scripts", "apply_theme.js"));

const ROOT = path.resolve(__dirname, "..");
const DIR = path.join(__dirname, "prismai");
const A = (f) => path.join(DIR, "assets", f);
const STATIC = process.argv.includes("--static");   // stills instead of GIFs, for the PDF
const OUT = path.join(DIR, STATIC ? "PrismAI_pitch_static.pptx" : "PrismAI_pitch.pptx");

const THEME = {
  name: "PrismAI",
  headFontFace: "Arial",
  bodyFontFace: "Arial",
  colors: {
    dk1: "16181D", lt1: "FFFFFF", dk2: "3D4350", lt2: "F4F1E9",
    accent1: "0D7680",   // teal: Apertus and the machine
    accent2: "1F8A4C",   // pay
    accent3: "D52B1E",   // stop
    accent4: "5D636E",   // muted text
    accent5: "A86A12",   // review
    accent6: "CFE7E8",   // light teal, text on dark
    hlink: "0D7680", folHlink: "5D636E",
  },
};
const HEX = THEME.colors;

const pres = new pptxgen();
pres.layout = "LAYOUT_WIDE";            // 13.333 x 7.5 in
pres.title = "PrismAI: to pay, or not to pay";
pres.author = "Team PrismAI";
pres.company = "Team PrismAI";
pres.theme = { headFontFace: THEME.headFontFace, bodyFontFace: THEME.bodyFontFace };
const C = pres.SchemeColor;
const INK = C.text1, INK2 = C.text2, WHITE = C.background1, TINT = C.background2;
const TEAL = C.accent1, PAY = C.accent2, STOP = C.accent3, MUTED = C.accent4, AMBER = C.accent5, ICE = C.accent6;

const SW = 13.333, M = 0.6, CW = SW - 2 * M, TOP = 1.55;

// ------------------------------------------------------------------ layouts
pres.defineSlideMaster({
  title: "Dark",
  background: { color: INK },
  objects: [
    { placeholder: { options: { name: "title", type: "title", x: M, y: 1.35, w: 6.4, h: 0.75, fontSize: 38, bold: true,
      color: WHITE, margin: 0, valign: "top", align: "left" }, text: "" } },
  ],
});
pres.defineSlideMaster({
  title: "Content",
  background: { color: WHITE },
  objects: [
    { placeholder: { options: { name: "kicker", type: "body", x: M, y: 0.36, w: 9, h: 0.3, fontSize: 13, bold: true,
      color: TEAL, margin: 0 }, text: "" } },
    { placeholder: { options: { name: "title", type: "title", x: M, y: 0.68, w: 11.2, h: 0.7, fontSize: 32, bold: true,
      color: INK, margin: 0, valign: "top", align: "left" }, text: "" } },
    { image: { path: A("prismai-mark.png"), x: 12.2, y: 0.4, w: 0.55, h: 0.425 } },
    { text: { text: "PrismAI  ·  Hack Apertus 2026, Basel", options: { x: M, y: 7.05, w: 5, h: 0.25, fontSize: 10,
      color: MUTED, margin: 0 } } },
  ],
  slideNumber: { x: 12.33, y: 7.05, w: 0.4, h: 0.25, fontSize: 10, color: MUTED, align: "right", margin: 0 },
});

// ------------------------------------------------------------------ helpers
async function icon(Comp, hex, size = 256) {
  const svg = RDS.renderToStaticMarkup(React.createElement(Comp, { color: "#" + hex, size, strokeWidth: 2 }));
  const png = await sharp(Buffer.from(svg)).png().toBuffer();
  return "image/png;base64," + png.toString("base64");
}
const shadow = () => ({ type: "outer", color: "16181D", opacity: 0.14, blur: 10, offset: 3, angle: 90 });
function T(slide, text, o) { slide.addText(text, { isTextBox: true, margin: 0, valign: "top", fontFace: "Arial", ...o }); }
function card(slide, x, y, w, h, fill = TINT, name, line) {
  slide.addShape(pres.ShapeType.roundRect, { x, y, w, h, rectRadius: 0.1, fill: { color: fill },
    line: line ? { color: line, width: 0.75 } : { color: fill, width: 0 }, objectName: name });
}
function pill(slide, x, y, text, fill, color = WHITE, w) {
  const ww = w || 0.22 + text.length * 0.085;
  slide.addShape(pres.ShapeType.roundRect, { x, y, w: ww, h: 0.28, rectRadius: 0.14, fill: { color: fill },
    line: { color: fill, width: 0 } });
  T(slide, text, { x, y, w: ww, h: 0.28, fontSize: 11, bold: true, color, align: "center", valign: "middle" });
  return ww;
}
async function iconDot(slide, x, y, d, Comp, fill, fg = "FFFFFF") {
  slide.addShape(pres.ShapeType.ellipse, { x, y, w: d, h: d, fill: { color: fill }, line: { color: fill, width: 0 } });
  slide.addImage({ data: await icon(Comp, fg), x: x + d * 0.24, y: y + d * 0.24, w: d * 0.52, h: d * 0.52 });
}
function numDot(slide, x, y, n, fill = INK) {
  slide.addShape(pres.ShapeType.ellipse, { x, y, w: 0.36, h: 0.36, fill: { color: fill }, line: { color: fill, width: 0 } });
  T(slide, String(n), { x, y, w: 0.36, h: 0.36, fontSize: 12, bold: true, color: WHITE, align: "center", valign: "middle" });
}
// a screen recording in a white frame with a soft shadow
function screen(slide, file, x, y, w, ratio, name) {
  const h = w / ratio;
  slide.addShape(pres.ShapeType.roundRect, { x: x - 0.06, y: y - 0.06, w: w + 0.12, h: h + 0.12, rectRadius: 0.08,
    fill: { color: "FFFFFF" }, line: { color: "DCD6C9", width: 0.75 }, shadow: shadow(), objectName: name + " frame" });
  slide.addImage({ path: A(STATIC ? file.replace(".gif", ".jpg") : file), x, y, w, h, objectName: name, altText: name });
  return h;
}
function newSlide(master, section, kicker, title) {
  const s = pres.addSlide({ masterName: master, sectionTitle: section });
  if (kicker) s.addText(kicker, { placeholder: "kicker" });
  if (title) s.addText(title, { placeholder: "title" });
  return s;
}
const axis = { catAxisLabelColor: HEX.accent4, valAxisLabelColor: HEX.accent4, catAxisLabelFontFace: "Arial",
  valAxisLabelFontFace: "Arial", catAxisLabelFontSize: 11, valAxisLabelFontSize: 11, valGridLine: { color: "E8E4DA", size: 0.5 },
  catGridLine: { style: "none" }, catAxisLineShow: true, valAxisLineShow: false, dataLabelFontFace: "Arial",
  legendFontFace: "Arial", legendFontSize: 11, legendColor: HEX.dk2 };

const ROB = JSON.parse(fs.readFileSync(path.join(ROOT, "outputs", "tabpfn_robustness.json"), "utf8"));
const LIVE = 1440 / 900, CROP = 1090 / 690;

(async () => {
  // ================================================================ 1. opening
  pres.addSection({ title: "Opening" });
  {
    const s = newSlide("Dark", "Opening", null, "To pay, or not to pay");
    s.addImage({ path: A("prismai-logo-white.png"), x: M, y: 0.55, w: 2.4, h: 0.58, altText: "PrismAI" });
    T(s, "PrismAI reads every vendor invoice with Apertus, checks it against the company's own books, and tells the accounts team what to pay, what to stop, and why.",
      { x: M, y: 2.35, w: 6.1, h: 1.35, fontSize: 18, color: ICE, lineSpacingMultiple: 1.12 });
    const stats = [["1.00000", "public Kaggle score,\nup from a 0.777 baseline"], ["400 / 400", "training invoices with\nall 15 fields right"],
                   ["0 / 400", "wrong decisions in\n5-fold cross-validation"], ["6 / 6", "disguised invoices decided\nright, nothing retrained"]];
    stats.forEach(([n, l], i) => {
      const x = M + (i % 2) * 3.1, y = 4.0 + Math.floor(i / 2) * 1.35;
      T(s, n, { x, y, w: 2.9, h: 0.6, fontSize: 30, bold: true, color: WHITE });
      T(s, l, { x, y: y + 0.6, w: 2.9, h: 0.6, fontSize: 12, color: ICE });
    });
    const h = screen(s, "live_full.gif", 7.15, 1.45, 5.6, LIVE, "The desk, live run of an Italian phone photo");
    T(s, "The desk, running: an Italian phone photo is read, checked against the books and approved. Real recording, Apertus replies from cache.",
      { x: 7.15, y: 1.45 + h + 0.2, w: 5.6, h: 0.5, fontSize: 11, color: ICE });
    T(s, "Team PrismAI  ·  Hack Apertus 2026, Basel  ·  Apertus-70B  ·  TabPFN v2  ·  runs on-prem",
      { x: M, y: 6.85, w: 9, h: 0.3, fontSize: 11, color: ICE });
    s.addNotes(`(25 s) Every month an accounts-payable team gets hundreds of invoices in four languages: clean PDFs, scans, phone photos. Most are fine. Some carry mistakes, some are fraud. PrismAI reads each one with Apertus, checks it against the company's own records, and says pay or do not pay, with the reason. The numbers: 1.00000 on the public board, every training invoice read with all fields right, no wrong decision in cross-validation, and six disguised versions of one invoice all decided right without retraining anything. On the right is the real desk, not a mock-up.`);
  }

  // ================================================================ 2. data
  pres.addSection({ title: "Data" });
  {
    const s = newSlide("Content", "Data", "01  ·  The data", "We read the data before we wrote a single rule");
    const tiles = [["400", "labelled invoices,\n232 of them refused (58 %)", Fi.FiFileText],
                   ["358", "are scans or phone photos.\nOnly 42 have a text layer", Fi.FiCamera],
                   ["4", "languages: EN 151, DE 95,\nIT 89, FR 65", Fi.FiGlobe],
                   ["72 %", "of vendor-master fields are\nempty. The UID never is", Fi.FiDatabase]];
    for (let i = 0; i < 4; i++) {
      const [n, l, I] = tiles[i];
      const x = M + (i % 2) * 2.95, y = TOP + Math.floor(i / 2) * 1.68;
      card(s, x, y, 2.8, 1.52, TINT, `tile ${i + 1}`);
      await iconDot(s, x + 0.22, y + 0.24, 0.42, I, INK);
      T(s, n, { x: x + 0.8, y: y + 0.2, w: 1.9, h: 0.5, fontSize: 26, bold: true, color: INK });
      T(s, l, { x: x + 0.22, y: y + 0.8, w: 2.5, h: 0.62, fontSize: 12, color: INK2 });
    }
    const ins = [["Every refusal traces to a fact we can check.", "So: deterministic rules first, a model only for what is left."],
                 ["The UID is the only vendor field always filled.", "So: match vendors on UID and IBAN, never on the name alone."],
                 ["Typos are planted, and the score wants them as printed.", "So: Apertus copies text spans, code does the formatting."]];
    ins.forEach(([a, b], i) => {
      const y = 5.05 + i * 0.62;
      numDot(s, M, y + 0.04, i + 1, TEAL);
      T(s, [{ text: a + " ", options: { bold: true, color: INK } }, { text: b, options: { color: INK2 } }],
        { x: M + 0.5, y, w: 5.4, h: 0.58, fontSize: 12.5 });
    });
    const R = [["Missing mandatory field", 58], ["Vendor UID not on file", 38], ["Already paid (duplicate)", 31],
      ["IBAN belongs to another vendor", 19], ["VAT does not add up", 18], ["IBAN differs from vendor master", 15],
      ["Blacklisted name", 13], ["Blacklisted UID", 13], ["Blacklisted IBAN", 11], ["Total shifted by a decimal", 8], ["Invalid IBAN checksum", 8]].reverse();
    T(s, "Why 232 invoices were refused", { x: 6.75, y: TOP, w: 6, h: 0.32, fontSize: 15, bold: true, color: INK });
    T(s, "First fact that explains each refusal. The labels only say pay or not pay; we traced all 232.",
      { x: 6.75, y: TOP + 0.36, w: 6, h: 0.5, fontSize: 12, color: MUTED });
    s.addChart(pres.ChartType.bar, [{ name: "Refused invoices", labels: R.map(r => r[0]), values: R.map(r => r[1]) }], {
      x: 6.6, y: TOP + 0.85, w: 6.15, h: 4.45, barDir: "bar", chartColors: [HEX.accent3], barGapWidthPct: 45,
      showValue: true, dataLabelPosition: "outEnd", dataLabelColor: HEX.dk1, dataLabelFontSize: 11,
      showLegend: false, valAxisHidden: true, valGridLine: { style: "none" }, ...axis, valGridLine: { style: "none" },
      catAxisLabelFontSize: 11, objectName: "refusal reasons chart", altText: "Bar chart of refusal reasons: missing mandatory field 58, vendor UID not on file 38, duplicate 31, IBAN of another vendor 19, VAT 18, IBAN differs from master 15, blacklisted name 13, UID 13, IBAN 11, decimal shift 8, invalid IBAN checksum 8" });
    s.addNotes(`(35 s) Before writing a rule we went through the 400 labelled invoices. 232 are refused, 358 are images, four languages. The labels only say pay or not pay, so we traced every refusal to the first fact that explains it, and all 232 trace to something checkable: a missing field, an unknown vendor, a duplicate, a bank account that is not theirs, VAT that does not add up. That decided the architecture: rules first, a model only for what is left. Two more findings: the UID is the only vendor field that is always filled, and typos are planted on purpose, so the extraction must copy them as printed.`);
  }

  // ================================================================ 3. pipeline
  pres.addSection({ title: "Pipeline" });
  {
    const s = newSlide("Content", "Pipeline", "02  ·  The pipeline", "Five steps. Apertus reads, the books decide");
    const steps = [["Read the paper", "Text layer, PP-OCRv6 with deskewed lines, Tesseract second pass. Swiss QR-bills decoded.", "Code · OCR", INK2],
      ["Extract", "Apertus-70B copies the 15 fields as verbatim spans under a strict JSON schema.", "Apertus", TEAL],
      ["Check the books", "Vendor master, blacklist, paid invoices, VAT arithmetic, IBAN and UID check digits.", "Code · SQLite", INK2],
      ["Score the risk", "P(not pay) from 61 audit features, learned in context from 400 labelled invoices.", "TabPFN v2", AMBER],
      ["Decide", "Hard rule: stop. Risk under 0.15: pay. Over 0.85: stop. In between: Apertus judges, a person confirms.", "Rules + Apertus", INK2]];
    steps.forEach(([t, d, who, col], i) => {
      const y = TOP + i * 0.98;
      numDot(s, M, y + 0.05, i + 1, INK);
      T(s, t, { x: M + 0.52, y, w: 3.2, h: 0.32, fontSize: 15, bold: true, color: INK });
      pill(s, M + 4.35, y + 0.02, who, col, WHITE, 1.55);
      T(s, d, { x: M + 0.52, y: y + 0.36, w: 5.4, h: 0.55, fontSize: 12.5, color: INK2 });
    });
    const h = screen(s, "live_crop.gif", 6.95, TOP + 0.05, 5.78, CROP, "Desk recording: pipeline steps on a phone photo");
    T(s, "Each step lights up as it runs; every field is boxed where it was read.", { x: 6.95, y: TOP + h + 0.2, w: 5.8, h: 0.3, fontSize: 11, color: MUTED });
    const jobs = [["Reads", "each field, in four languages"], ["Orchestrates", "calls every step as a tool"],
                  ["Judges", "the grey zone, with evidence"], ["Explains", "the reason the clerk reads"]];
    T(s, "Apertus has four jobs. None is trusted blindly.", { x: 6.95, y: 5.72, w: 5.8, h: 0.3, fontSize: 13, bold: true, color: INK });
    jobs.forEach(([a, b], i) => {
      const x = 6.95 + (i % 2) * 2.95, y = 6.06 + Math.floor(i / 2) * 0.42;
      T(s, [{ text: a + "  ", options: { bold: true, color: TEAL } }, { text: b, options: { color: INK2 } }], { x, y, w: 2.85, h: 0.38, fontSize: 11.5 });
    });
    s.addNotes(`(35 s) Five steps. We read the paper with OCR and decode the Swiss QR-bill, which gives IBAN and amount without OCR error. Apertus-70B extracts the fields, but only as verbatim spans under a JSON schema; Python does every date and amount. Then plain code checks the company's books in SQLite. TabPFN turns 61 audit facts into a probability. The last step routes: a hard rule stops the invoice, low risk pays, high risk stops, and the grey zone goes to Apertus with the evidence and then to a person. On the right, the same thing running on the desk.`);
  }

  // ================================================================ 4. checks and guardrails
  pres.addSection({ title: "Guardrails" });
  {
    const s = newSlide("Content", "Guardrails", "03  ·  Checks and guardrails", "LLMs read brilliantly. Payments need proof");
    T(s, "15 hard rules, asked as five questions", { x: M, y: TOP, w: 5.9, h: 0.32, fontSize: 15, bold: true, color: INK });
    const q = [["Do we know them?", "UID not in the vendor master. Blacklisted UID, IBAN or name."],
               ["Is it complete and valid?", "A mandatory field missing, bad IBAN or UID check digits, due before issue."],
               ["Did we pay it already?", "Same invoice number paid before, also when it was reformatted."],
               ["Is the money going to the right place?", "IBAN not on the vendor master, or registered to another vendor."],
               ["Does it add up?", "Net plus VAT differs from the total, not a Swiss VAT rate, a shifted decimal."]];
    q.forEach(([a, b], i) => {
      const y = TOP + 0.45 + i * 0.53;
      numDot(s, M, y + 0.02, i + 1, STOP);
      T(s, a, { x: M + 0.5, y, w: 5.4, h: 0.26, fontSize: 13, bold: true, color: INK });
      T(s, b, { x: M + 0.5, y: y + 0.26, w: 5.4, h: 0.3, fontSize: 11.5, color: INK2 });
    });
    card(s, M, 4.82, 5.95, 2.05, TINT, "three guards");
    T(s, "Three mistakes Apertus made, three guards", { x: M + 0.22, y: 4.93, w: 5.5, h: 0.3, fontSize: 13, bold: true, color: INK });
    const g = [["Wrote 13.07.2025 as 1307-07-20.", "Apertus returns printed text; code parses dates and amounts."],
               ["Vision mode “corrected” the planted typo Auttomatisme.", "Text mode only; every span must be found on the page."],
               ["Read the IBAN GR61 … as CH91 …", "The IBAN must be printed on the page and pass its checksum."]];
    g.forEach(([a, b], i) => {
      const y = 5.3 + i * 0.5;
      T(s, [{ text: "Mistake  ", options: { bold: true, color: STOP } }, { text: a, options: { color: INK } }], { x: M + 0.22, y, w: 5.6, h: 0.24, fontSize: 11.5 });
      T(s, [{ text: "Guard  ", options: { bold: true, color: PAY } }, { text: b, options: { color: INK2 } }], { x: M + 0.22, y: y + 0.22, w: 5.6, h: 0.24, fontSize: 11.5 });
    });
    const h = screen(s, "fraud_crop.gif", 6.95, TOP + 0.05, 5.78, CROP, "Desk recording: invoice with a changed IBAN stopped");
    T(s, "A known vendor sends its usual invoice, with a new bank account. Stopped by a hard rule, the IBAN boxed in red, Apertus writes the reason.",
      { x: 6.95, y: TOP + h + 0.2, w: 5.8, h: 0.5, fontSize: 11, color: MUTED });
    card(s, 6.95, 6.0, 5.8, 0.85, "E8F3F3", "rule precision");
    T(s, [{ text: "Every rule was 100 % precise on the 400 training invoices. ", options: { bold: true, color: INK } },
          { text: "None needs the LLM to be right. Apertus sees one invoice's text, one schema, and tool results it cannot edit.", options: { color: INK2 } }],
      { x: 7.15, y: 6.1, w: 5.45, h: 0.7, fontSize: 11.5, valign: "middle" });
    s.addNotes(`(35 s) The organisers' message was: LLMs do an impressive job on documents, but payments need deterministic checks. That is exactly how we split it. Fifteen hard rules, grouped as five questions a controller would ask, each one 100 % precise on the training set. Apertus never decides alone, and we kept a list of what it got wrong: it reformatted a date into nonsense, its vision mode fixed a typo that was planted on purpose, and once it read a Greek IBAN as Swiss. Each mistake became a guard in code. On the right: a vendor we know, the usual invoice, but a new bank account. That is the classic payment fraud, and it is stopped with the reason on screen.`);
  }

  // ================================================================ 5. TabPFN
  pres.addSection({ title: "TabPFN" });
  {
    const s = newSlide("Content", "TabPFN", "04  ·  The decision model", "TabPFN learns in context. Nothing is trained");
    const pts = [[Fi.FiList, "Facts, not pixels", "61 audit features: is this the vendor's IBAN, does the VAT add up, was the number paid before. Layout never reaches the model."],
                 [Fi.FiLayers, "The examples are the prompt", "The 400 labelled invoices travel with every prediction. A confirmed review adds a row. No training job, no downtime."],
                 [Fi.FiShield, "Rules override, people decide the grey zone", "A hard rule sets P to 1. Between 0.15 and 0.85 the invoice goes to Apertus and a person."],
                 [Fi.FiCpu, "Small", "Peak GPU memory 167 MB, about 3 s per invoice with the full context."]];
    for (let i = 0; i < pts.length; i++) {
      const [I, a, b] = pts[i];
      const y = TOP + i * 1.0;
      await iconDot(s, M, y + 0.02, 0.44, I, AMBER);
      T(s, a, { x: M + 0.6, y, w: 4.6, h: 0.3, fontSize: 13.5, bold: true, color: INK });
      T(s, b, { x: M + 0.6, y: y + 0.3, w: 4.5, h: 0.62, fontSize: 11.5, color: INK2 });
    }
    const sizes = Object.keys(ROB.curve.tabpfn);
    T(s, "How many labelled invoices does the model need?", { x: 6.0, y: TOP, w: 6.75, h: 0.3, fontSize: 15, bold: true, color: INK });
    T(s, "Accuracy of the model alone (no hard rules) on held-out invoices, given n labelled examples. 5-fold CV, 3 repeats.",
      { x: 6.0, y: TOP + 0.34, w: 6.75, h: 0.45, fontSize: 11.5, color: MUTED });
    s.addChart(pres.ChartType.line, [
      { name: "TabPFN v2 (in context)", labels: sizes, values: sizes.map(n => +(ROB.curve.tabpfn[n].acc * 100).toFixed(1)) },
      { name: "LightGBM (trained)", labels: sizes, values: sizes.map(n => +(ROB.curve.lgbm[n].acc * 100).toFixed(1)) }], {
      x: 5.9, y: TOP + 0.75, w: 6.85, h: 2.95, chartColors: [HEX.accent5, "9AA0AA"], lineSize: 2.5, lineDataSymbol: "circle", lineDataSymbolSize: 7,
      showLegend: true, legendPos: "b", valAxisMinVal: 60, valAxisMaxVal: 100, valAxisMajorUnit: 10, valAxisLabelFormatCode: "0\"%\"",
      showValue: false, catAxisTitle: "labelled invoices in context", showCatAxisTitle: true, catAxisTitleFontSize: 11, catAxisTitleColor: HEX.accent4,
      ...axis, objectName: "learning curve", altText: "Line chart: TabPFN accuracy reaches 98 % with 80 examples and 100 % with 160; LightGBM needs more" });
    const rows = [["Decision model, 5-fold CV on 400", "Accuracy", "Log-loss"], ["Rules only", "100 %", "0.0202"], ["Rules + LightGBM", "99.75 %", "0.0063"],
                  ["Rules + TabPFN v2", "100 %", "0.0009"], ["Rules + TabPFN, unseen vendors", "100 %", "0.0007"]];
    s.addTable(rows.map((r, i) => r.map((c, j) => ({ text: c, options: { bold: i === 0 || (i === 3), color: i === 0 ? MUTED : INK,
      fill: { color: i === 3 ? "FBF1DE" : "FFFFFF" }, align: j ? "right" : "left", fontSize: 11.5 } }))), {
      x: 6.0, y: 5.38, w: 6.75, colW: [3.95, 1.4, 1.4], rowH: 0.29, fontFace: "Arial", margin: [0.03, 0.08, 0.03, 0.08],
      border: { type: "solid", pt: 0.5, color: "E8E4DA" }, objectName: "cv table" });
    const t80 = (ROB.curve.tabpfn["80"].acc * 100).toFixed(1), l80 = (ROB.curve.lgbm["80"].acc * 100).toFixed(1);
    s.addNotes(`(35 s) TabPFN is a transformer that was pre-trained on millions of synthetic tables. You give it labelled rows as context and it predicts new rows in one forward pass, so nothing is trained on our side. It sees facts from the audit, never the layout. We measured how many examples it needs: with 80 labelled invoices it is right ${t80} % of the time, LightGBM ${l80} %; from 160 it is perfect. In the full pipeline, with the rules, cross-validation is 100 % with log-loss 0.0009, and 100 % on vendors it never saw. Source: scripts/tabpfn_robustness.py and outputs/cv_results.csv.`);
  }

  // ================================================================ 6. robustness
  pres.addSection({ title: "Robustness" });
  {
    const s = newSlide("Content", "Robustness", "05  ·  Robustness", "One invoice, six disguises. Nothing retrained");
    const st = [["de-digital", "German, born-digital", "PAY"], ["fr-scan", "French, scan", "PAY"], ["it-photo", "Italian, phone photo", "PAY"],
                ["en-flip", "English, upside down", "PAY"], ["de-fax", "German, fax", "PAY"], ["en-newiban", "New bank account", "NOT PAY"]];
    st.forEach(([f, l, d], i) => {
      const x = M + (i % 3) * 1.98, y = TOP + Math.floor(i / 3) * 2.68;
      const w = 1.62, h = w * 1.4;
      s.addImage({ path: A(`stress-${f}.jpg`), x, y, w, h, sizing: { type: "cover", w, h }, shadow: shadow(), altText: l });
      T(s, l, { x, y: y + h + 0.06, w: 1.9, h: 0.24, fontSize: 11, color: INK2 });
      pill(s, x + w - (d === "PAY" ? 0.55 : 0.95), y + 0.08, d, d === "PAY" ? PAY : STOP, WHITE, d === "PAY" ? 0.5 : 0.88);
    });
    T(s, [{ text: "90 / 90", options: { bold: true, color: INK, fontSize: 30 } }, { text: "  fields right     ", options: { color: INK2, fontSize: 13 } },
          { text: "6 / 6", options: { bold: true, color: INK, fontSize: 30 } }, { text: "  decisions right", options: { color: INK2, fontSize: 13 } }],
      { x: 6.75, y: TOP - 0.05, w: 6.0, h: 0.6 });
    T(s, "Same invoice rebuilt in new layouts and capture qualities the system never saw, run through the real pipeline.",
      { x: 6.75, y: TOP + 0.6, w: 6.0, h: 0.45, fontSize: 11.5, color: MUTED });
    const B = Object.keys(ROB.blank.tabpfn);
    T(s, "When reads get worse, it asks a person", { x: 6.75, y: 2.85, w: 6.0, h: 0.3, fontSize: 15, bold: true, color: INK });
    T(s, "Share of audit facts blanked on held-out invoices. Wrong decisions taken automatically (P under 0.15 or over 0.85).",
      { x: 6.75, y: 3.17, w: 6.0, h: 0.45, fontSize: 11.5, color: MUTED });
    s.addChart(pres.ChartType.line, [
      { name: "TabPFN v2", labels: B.map(b => Math.round(b * 100) + " %"), values: B.map(b => +(ROB.blank.tabpfn[b].auto_wrong * 100).toFixed(1)) },
      { name: "LightGBM", labels: B.map(b => Math.round(b * 100) + " %"), values: B.map(b => +(ROB.blank.lgbm[b].auto_wrong * 100).toFixed(1)) }], {
      x: 6.65, y: 3.55, w: 6.1, h: 2.15, chartColors: [HEX.accent5, "9AA0AA"], lineSize: 2.5, lineDataSymbol: "circle", lineDataSymbolSize: 7,
      showLegend: true, legendPos: "r", valAxisMinVal: 0, valAxisMaxVal: 35, valAxisMajorUnit: 10, valAxisLabelFormatCode: "0\"%\"", showValue: false, catAxisTitle: "audit facts blanked", showCatAxisTitle: true,
      catAxisTitleFontSize: 11, catAxisTitleColor: HEX.accent4, ...axis, objectName: "blanked reads chart", altText: "Line chart of wrong automatic decisions as audit facts are blanked, TabPFN versus LightGBM" });
    const b2 = ROB.blank.tabpfn["0.2"], l2 = ROB.blank.lgbm["0.2"];
    T(s, [{ text: "At 20 % blanked: ", options: { bold: true, color: INK } },
          { text: `TabPFN is wrong on its own for ${(b2.auto_wrong * 100).toFixed(1)} % and sends ${(b2.review * 100).toFixed(0)} % to a person. LightGBM is wrong on its own for ${(l2.auto_wrong * 100).toFixed(1)} %.`, options: { color: INK2 } }],
      { x: 6.75, y: 5.72, w: 6.0, h: 0.5, fontSize: 11.5 });
    card(s, 6.75, 6.27, 6.0, 0.62, "E8F3F3", "new formats");
    T(s, [{ text: "A new layout or language? ", options: { bold: true, color: INK } },
          { text: "Layout never reaches TabPFN. Corrected reviews join its context as rows: no retraining, no downtime.", options: { color: INK2 } }],
      { x: 6.92, y: 6.3, w: 5.7, h: 0.56, fontSize: 11.5, valign: "middle" });
    s.addNotes(`(40 s) Judges will ask: what if the invoices change? We took one Steiner AG invoice and rebuilt it six ways: German born-digital, a French scan with the totals first, an Italian phone photo, an English page scanned upside down, a German fax, and the same invoice with a new bank account. All 90 fields right, all six decisions right, nothing retrained. Then we stressed the decision model itself: we blanked a share of the audit facts, as a bad scan or a new layout would. TabPFN stays calibrated: at 20 % blanked it takes a wrong automatic decision on ${(b2.auto_wrong * 100).toFixed(1)} % of invoices and sends ${(b2.review * 100).toFixed(0)} % to a person; LightGBM is wrong automatically on ${(l2.auto_wrong * 100).toFixed(1)} %. Because TabPFN learns in context, a corrected review is just a new row, so new formats need examples, not a training run.`);
  }

  // ================================================================ 7. evaluation
  pres.addSection({ title: "Evaluation" });
  {
    const s = newSlide("Content", "Evaluation", "06  ·  How we measured", "Every change had to hold on all 400 invoices");
    const SUB = [["Baseline", .777, "base"], ["Rules v1", .886, "hand"], ["Rules v3", .905, "hand"], ["Rules v2", .908, "hand"], ["Final draft 1", .912, "fin"],
      ["Rules v4", .922, "hand"], ["Rules v5", .925, "hand"], ["Classifier rerun", .939, "cls"], ["Final draft 2", .947, "fin"], ["Classifier v1", .950, "cls"],
      ["Classifier v2", .951, "cls"], ["Final v1", .98426, "fin"], ["Final v2", .99884, "fin"], ["Final v3", 1.0, "fin"]];
    const ser = [["Baseline", "base", "9AA0AA"], ["Hand rules", "hand", "5D636E"], ["Classifier", "cls", HEX.accent5], ["Final pipeline", "fin", HEX.accent1]];
    T(s, "Every public submission, lowest to highest", { x: M, y: TOP, w: 7.4, h: 0.3, fontSize: 15, bold: true, color: INK });
    s.addChart(pres.ChartType.bar, ser.map(([n, k]) => ({ name: n, labels: SUB.map((d, i) => String(i + 1)), values: SUB.map(d => d[2] === k ? d[1] : 0) })), {
      x: M - 0.1, y: TOP + 0.35, w: 7.5, h: 3.45, barDir: "col", barGrouping: "stacked", barGapWidthPct: 35, chartColors: ser.map(x => x[2]),
      valAxisMinVal: 0.75, valAxisMaxVal: 1.0, valAxisMajorUnit: 0.05, valAxisLabelFormatCode: "0.00", showLegend: true, legendPos: "b",
      showValue: true, dataLabelPosition: "inEnd", dataLabelFormatCode: "0.000;;", dataLabelColor: "FFFFFF", dataLabelFontSize: 9, dataLabelFontBold: true,
      ...axis, objectName: "submissions chart", altText: "Column chart of 14 public submissions from 0.777 to 1.000" });
    const tries = [["Hand rules", "0.925", "Quick to write. Broke on invoices it had not seen.", "5D636E"],
                   ["Classifier", "0.951", "Learned from 400 invoices. Could not explain its no.", HEX.accent5],
                   ["Final pipeline", "1.00000", "Reads like a person, decides like an auditor, explains every no.", HEX.accent1]];
    tries.forEach(([a, n, b, c], i) => {
      const y = 5.55 + 0;
      const x = M + i * 2.5;
      T(s, n, { x, y, w: 2.35, h: 0.45, fontSize: 22, bold: true, color: c });
      T(s, a, { x, y: y + 0.45, w: 2.35, h: 0.26, fontSize: 12, bold: true, color: INK });
      T(s, b, { x, y: y + 0.72, w: 2.35, h: 0.6, fontSize: 11, color: INK2 });
    });
    T(s, "The final pipeline, public board", { x: 8.45, y: TOP, w: 4.3, h: 0.3, fontSize: 15, bold: true, color: INK });
    const v = [["v1", "0.98426", "First full pipeline run"], ["v2", "0.99884", "OCR orientation fix, a second OCR engine"], ["v3", "1.00000", "IBAN country-prefix guard, one invoice"]];
    v.forEach(([a, n, b], i) => {
      const y = TOP + 0.45 + i * 0.86;
      card(s, 8.45, y, 4.3, 0.76, i === 2 ? "E8F3F3" : TINT, `version ${a}`);
      T(s, a, { x: 8.62, y: y + 0.12, w: 0.5, h: 0.3, fontSize: 13, bold: true, color: MUTED });
      T(s, n, { x: 9.1, y: y + 0.08, w: 1.6, h: 0.36, fontSize: 17, bold: true, color: i === 2 ? TEAL : INK });
      T(s, b, { x: 8.62, y: y + 0.44, w: 4.0, h: 0.34, fontSize: 11, color: INK2 });
    });
    const how = [["Measured on all 400", "Field accuracy and 5-fold CV after every change; a fix that cost one invoice was dropped."],
                 ["Same answer twice", "Apertus replies cached by request hash, fixed seeds, one command from PDFs to submission.csv."]];
    how.forEach(([a, b], i) => {
      const y = 4.72 + i * 1.12;
      T(s, a, { x: 8.45, y, w: 4.3, h: 0.28, fontSize: 13, bold: true, color: INK });
      T(s, b, { x: 8.45, y: y + 0.3, w: 4.3, h: 0.75, fontSize: 11.5, color: INK2 });
    });
    s.addNotes(`(35 s) This is the part the brief calls the most important metric: how we moved from a baseline to the final system. Fourteen public submissions, from 0.777 to 1.00000. Hand rules got us to 0.925 and broke on new invoices. A classifier reached 0.951 but could not say why it refused. The final pipeline combines both and adds Apertus. From there every change was a general rule, checked on all 400 labelled invoices before it shipped: v2 fixed an OCR orientation bug and 13 fields found by a second OCR engine, v3 fixed one IBAN prefix. Apertus answers are cached by request hash, so a rerun gives the same file.`);
  }

  // ================================================================ 8. in practice
  pres.addSection({ title: "In practice" });
  {
    const s = newSlide("Content", "In practice", "07  ·  Monday morning", "The clerk only reads the invoices that need a person");
    const h = screen(s, "review_crop.gif", M + 0.06, TOP + 0.05, 6.2, CROP, "Desk recording: review, risk, Apertus, approval with a note");
    T(s, "Real recording: a flagged invoice, its checks, TabPFN's risk and context rows, Apertus's note, then approval with a reason.",
      { x: M, y: TOP + h + 0.2, w: 6.3, h: 0.5, fontSize: 11, color: MUTED });
    const f = [[Fi.FiInbox, "Clear states", "To review, approved, paid, stopped. One PDF, a batch, or a ZIP."],
               [Fi.FiCrosshair, "Every field boxed where it was read", "Every check listed, passed or failed, next to the page."],
               [Fi.FiEdit3, "Overrides need a reason", "Logged with a name. IBAN changes need two people."],
               [Fi.FiRefreshCw, "It learns from the clerk", "A confirmed review joins TabPFN's context at once."],
               [Fi.FiFileText, "Proof for the auditor", "Ledger export and a printable audit report per invoice."]];
    for (let i = 0; i < f.length; i++) {
      const [I, a, b] = f[i];
      const y = TOP + i * 0.72;
      await iconDot(s, 7.3, y, 0.4, I, TEAL);
      T(s, a, { x: 7.85, y: y - 0.02, w: 4.9, h: 0.28, fontSize: 13, bold: true, color: INK });
      T(s, b, { x: 7.85, y: y + 0.26, w: 4.9, h: 0.4, fontSize: 11.5, color: INK2 });
    }
    const biz = [["Who buys", "Swiss finance teams with 500 to 5,000 supplier invoices a month, in four languages."],
                 ["Why they pay", "One redirected payment or paid duplicate costs more than a year of licence."]];
    biz.forEach(([a, b], i) => {
      const x = 7.3 + i * 2.75;
      card(s, x, 5.45, 2.6, 1.3, TINT, a);
      T(s, a, { x: x + 0.18, y: 5.57, w: 2.3, h: 0.28, fontSize: 13, bold: true, color: INK });
      T(s, b, { x: x + 0.18, y: 5.9, w: 2.3, h: 0.8, fontSize: 11, color: INK2 });
    });
    s.addNotes(`(30 s) This is what a clerk does on Monday. Most invoices are paid or stopped without anyone touching them; on the training set 73 % went straight through on the desk. The clerk opens the review queue, sees the flagged invoice with every field boxed on the page, the failed check, TabPFN's risk and the rows it compared against, and Apertus's short note. Approving against the machine needs a reason, and the approval immediately becomes a new labelled row in TabPFN's context. IBAN changes need a second person. Everything ends in an audit report.`);
  }

  // ================================================================ 9. deployment
  pres.addSection({ title: "Deployment" });
  {
    const s = newSlide("Content", "Deployment", "08  ·  On-prem", "Fits in one server room. Nothing leaves it");
    // diagram
    card(s, M, TOP, 7.25, 4.4, "F7F5F0", "company network", "DCD6C9");
    T(s, "Company network", { x: M + 0.2, y: TOP + 0.12, w: 3, h: 0.28, fontSize: 12, bold: true, color: MUTED });
    const box = (x, y, w, h, t, d, fill = "FFFFFF", line = "DCD6C9", tc = INK) => {
      card(s, x, y, w, h, fill, t, line);
      T(s, t, { x: x + 0.15, y: y + 0.12, w: w - 0.3, h: 0.28, fontSize: 12.5, bold: true, color: tc });
      if (d) T(s, d, { x: x + 0.15, y: y + 0.42, w: w - 0.3, h: h - 0.5, fontSize: 11, color: INK2 });
    };
    box(M + 0.2, TOP + 0.55, 1.9, 1.35, "Intake", "Mail inbox, scanner, upload or ZIP");
    box(M + 0.2, TOP + 2.1, 1.9, 1.5, "ERP data", "Vendor master, blacklist, paid invoices");
    box(M + 2.45, TOP + 0.55, 2.35, 3.05, "PrismAI server", null, "FFFFFF", HEX.dk1);
    const parts = [["OCR", "CPU"], ["15 rules, SQLite", "CPU"], ["TabPFN v2", "GPU 0.2 GB"], ["Desk, audit log", "web"]];
    parts.forEach(([a, b], i) => {
      const y = TOP + 1.0 + i * 0.64;
      card(s, M + 2.6, y, 2.05, 0.52, TINT, a);
      T(s, a, { x: M + 2.72, y: y + 0.13, w: 1.2, h: 0.26, fontSize: 11, bold: true, color: INK });
      T(s, b, { x: M + 3.75, y: y + 0.13, w: 0.82, h: 0.26, fontSize: 10, color: MUTED, align: "right" });
    });
    box(M + 5.15, TOP + 0.55, 1.9, 3.05, "Apertus-70B", "Open weights on vLLM, served in-house. One 80 GB GPU in FP8.", "E8F3F3", HEX.accent1, TEAL);
    const arrow = (x1, y1, x2, y2) => s.addShape(pres.ShapeType.line, { x: x1, y: y1, w: x2 - x1, h: y2 - y1,
      line: { color: HEX.dk2, width: 1.5, endArrowType: "triangle" } });
    arrow(M + 2.12, TOP + 1.22, M + 2.43, TOP + 1.22);
    arrow(M + 2.12, TOP + 2.85, M + 2.43, TOP + 2.85);
    s.addShape(pres.ShapeType.line, { x: M + 4.82, y: TOP + 2.08, w: 0.31, h: 0, line: { color: HEX.accent1, width: 1.5, beginArrowType: "triangle", endArrowType: "triangle" } });
    T(s, [{ text: "Leaves the building: ", options: { bold: true, color: INK } }, { text: "nothing.  ", options: { color: INK2 } },
          { text: "External APIs at run time: ", options: { bold: true, color: INK } }, { text: "none.  ", options: { color: INK2 } },
          { text: "Every call: ", options: { bold: true, color: INK } }, { text: "in the audit log.", options: { color: INK2 } }],
      { x: M + 0.2, y: TOP + 3.75, w: 6.9, h: 0.6, fontSize: 11.5 });
    T(s, "In Basel, Apertus ran at CSCS through the Keera gateway: the same open model a customer hosts in-house, same code.",
      { x: M, y: 6.1, w: 7.25, h: 0.5, fontSize: 11, color: MUTED });
    const qa = [["How much GPU?", "One 80 GB card", "Apertus-70B in FP8, two cards in BF16. TabPFN peaks at 167 MB. OCR runs on CPU."],
                ["One invoice?", "About 40 s", "Phone photo: OCR 7 s, Apertus 24 to 32 s, checks and TabPFN under 2 s. Digital PDFs skip OCR."],
                ["1,000 an hour?", "About 900 today", "600 invoices: OCR 40 min on 6 workers, Apertus 35 min on 10 calls, side by side. More cores clear 1,000."],
                ["Smaller servers?", "Apertus-8B next", "Same code and guards; the 8B model fits a 24 GB card. Measured on train before we switch."]];
    qa.forEach(([q, a, d], i) => {
      const x = 8.2 + (i % 2) * 2.32, y = TOP + Math.floor(i / 2) * 2.4;
      card(s, x, y, 2.2, 2.25, TINT, q);
      T(s, q, { x: x + 0.15, y: y + 0.15, w: 1.9, h: 0.26, fontSize: 11, color: MUTED });
      T(s, a, { x: x + 0.15, y: y + 0.42, w: 1.95, h: 0.4, fontSize: 15, bold: true, color: INK });
      T(s, d, { x: x + 0.15, y: y + 0.88, w: 1.95, h: 1.3, fontSize: 10.5, color: INK2 });
    });
    s.addNotes(`(30 s) The organisers asked about VRAM, latency and throughput. Everything runs inside the company network: OCR and the rules on CPU, TabPFN on a GPU using 167 MB at peak, and Apertus-70B served with vLLM on one 80 GB card in FP8. One phone photo takes about 40 seconds end to end, most of it Apertus. Today that gives roughly 900 invoices an hour with 10 parallel calls; more CPU cores for OCR clear 1,000. In Basel we called Apertus at CSCS through the Keera gateway, which is the same open model a customer would host. The 8B model is our next step for smaller servers; we have not benchmarked it yet.`);
  }

  // ================================================================ 10. close
  pres.addSection({ title: "Close" });
  {
    const s = newSlide("Dark", "Close", null, "Pay the honest ones.");
    s.addImage({ path: A("prismai-logo-white.png"), x: M, y: 0.55, w: 2.4, h: 0.58, altText: "PrismAI" });
    T(s, "Stop the rest. Show why.", { x: M, y: 2.1, w: 6.4, h: 0.6, fontSize: 30, bold: true, color: ICE });
    const team = ["Ahmad Tabsho", "Tacdin Özmen", "Roya Salehi", "Yunie Lee", "Vinayak Kashyap"];
    T(s, "Team PrismAI", { x: M, y: 3.55, w: 4, h: 0.3, fontSize: 13, bold: true, color: ICE });
    team.forEach((n, i) => T(s, n, { x: M + (i % 2) * 3.0, y: 3.95 + Math.floor(i / 2) * 0.42, w: 2.9, h: 0.36, fontSize: 16, color: WHITE }));
    T(s, "Code and report: github.com/ahmadtabsho/basel-artificialy", { x: M, y: 5.45, w: 6.4, h: 0.3, fontSize: 12, color: ICE });
    T(s, "Apertus-70B  ·  PP-OCRv6  ·  Tesseract  ·  TabPFN v2  ·  SQLite  ·  FastAPI", { x: M, y: 5.8, w: 6.4, h: 0.3, fontSize: 12, color: ICE });
    const h = screen(s, "dash_full.gif", 7.15, 1.45, 5.6, LIVE, "Dashboard recording");
    T(s, "The dashboard: straight-through rate, what was stopped and why, compute per invoice, rows learned from reviews.",
      { x: 7.15, y: 1.45 + h + 0.2, w: 5.6, h: 0.5, fontSize: 11, color: ICE });
    s.addNotes(`(15 s) PrismAI pays the honest invoices, stops the rest, and shows why for every single one. Apertus does the reading and the explaining, the company's books and fifteen rules do the deciding, and TabPFN covers what the rules leave open without ever being trained. Thank you, we are happy to take questions.`);
  }

  await pres.writeFile({ fileName: OUT });
  await applyTheme(OUT, THEME);
  console.log("wrote", OUT);
})().catch((e) => { console.error(e); process.exit(1); });
