// Pitch deck: node deck/build_deck.js  ->  deck/Elsinore_AP_pitch.pptx
// Every figure comes from the repo: README results, outputs/*.csv, robustness/stress/results.json,
// deck/agent_run.json, and timings measured on the team laptop (see speaker notes for sources).
const path = require("path");
const fs = require("fs");
const pptxgen = require("pptxgenjs");
const React = require("react");
const RDS = require("react-dom/server");
const sharp = require("sharp");
const Fi = require("react-icons/fi");
const { applyTheme } = require(path.join(process.env.PPTX_SKILL, "scripts", "apply_theme.js"));

const ROOT = path.resolve(__dirname, "..");
const A = (f) => path.join(__dirname, "assets", f);
const STATIC = process.argv.includes("--static");          // PNG stills instead of GIFs, for the PDF export
const OUT = path.join(__dirname, STATIC ? "Elsinore_AP_pitch_static.pptx" : "Elsinore_AP_pitch.pptx");

const THEME = {
  name: "Elsinore",
  headFontFace: "Cambria",
  bodyFontFace: "Calibri",
  colors: {
    dk1: "111827", lt1: "FFFFFF", dk2: "1E1B4B", lt2: "F4F5F8",
    accent1: "4F46E5",   // Apertus
    accent2: "15803D",   // pay
    accent3: "B91C1C",   // do not pay
    accent4: "6B7280",   // muted text
    accent5: "0E7490",   // TabPFN
    accent6: "C7D2FE",   // light indigo, text on dark
    hlink: "4F46E5", folHlink: "6B7280",
  },
};
const HEX = THEME.colors;

const pres = new pptxgen();
pres.layout = "LAYOUT_WIDE";            // 13.333 x 7.5 in
pres.title = "To pay, or not to pay: Elsinore AP";
pres.author = "Elsinore AP team";
pres.theme = { headFontFace: THEME.headFontFace, bodyFontFace: THEME.bodyFontFace };
const C = pres.SchemeColor;
const INK = C.text1, NAVY = C.text2, WHITE = C.background1, TINT = C.background2;
const APE = C.accent1, PAY = C.accent2, STOP = C.accent3, MUTED = C.accent4, PFN = C.accent5, ICE = C.accent6;

const SW = 13.333, M = 0.6, CW = SW - 2 * M;

// ------------------------------------------------------------------ layouts
pres.defineSlideMaster({
  title: "Dark",
  background: { color: NAVY },
  objects: [
    { placeholder: { options: { name: "kicker", type: "body", x: M, y: 0.55, w: 9, h: 0.35, fontSize: 13, bold: true,
      color: ICE, charSpacing: 2, margin: 0 }, text: "" } },
    { placeholder: { options: { name: "title", type: "title", x: M, y: 1.0, w: 8.2, h: 1.6, fontSize: 54, color: WHITE,
      margin: 0, valign: "top", align: "left" }, text: "" } },
  ],
});
pres.defineSlideMaster({
  title: "Content",
  background: { color: WHITE },
  objects: [
    { placeholder: { options: { name: "kicker", type: "body", x: M, y: 0.36, w: 9, h: 0.3, fontSize: 12, bold: true,
      color: APE, charSpacing: 2, margin: 0 }, text: "" } },
    { placeholder: { options: { name: "title", type: "title", x: M, y: 0.66, w: CW, h: 0.7, fontSize: 30, color: INK,
      margin: 0, valign: "top", align: "left" }, text: "" } },
    { text: { text: "Elsinore AP  ·  Hack Apertus 2026", options: { x: M, y: 7.08, w: 5, h: 0.25, fontSize: 10,
      color: MUTED, margin: 0 } } },
  ],
  slideNumber: { x: 12.33, y: 7.08, w: 0.4, h: 0.25, fontSize: 10, color: MUTED, align: "right", margin: 0 },
});

// ------------------------------------------------------------------ helpers
async function icon(Comp, hex, size = 256) {
  const svg = RDS.renderToStaticMarkup(React.createElement(Comp, { color: "#" + hex, size, strokeWidth: 2 }));
  const png = await sharp(Buffer.from(svg)).png().toBuffer();
  return "image/png;base64," + png.toString("base64");
}
const shadow = () => ({ type: "outer", color: "1E1B4B", opacity: 0.12, blur: 8, offset: 2, angle: 90 });
function T(slide, text, o) { slide.addText(text, { isTextBox: true, margin: 0, valign: "top", ...o }); }
function card(slide, x, y, w, h, fill = TINT, name) {
  slide.addShape(pres.ShapeType.roundRect, { x, y, w, h, rectRadius: 0.12, fill: { color: fill },
    line: { color: fill, width: 0 }, objectName: name });
}
function pill(slide, x, y, text, fill, color = WHITE, w) {
  const ww = w || 0.16 + text.length * 0.085;
  slide.addShape(pres.ShapeType.roundRect, { x, y, w: ww, h: 0.28, rectRadius: 0.14, fill: { color: fill },
    line: { color: fill, width: 0 } });
  T(slide, text, { x, y, w: ww, h: 0.28, fontSize: 11, bold: true, color, align: "center", valign: "middle" });
  return ww;
}
async function iconDot(slide, x, y, d, Comp, fill, fg = "FFFFFF") {
  slide.addShape(pres.ShapeType.ellipse, { x, y, w: d, h: d, fill: { color: fill }, line: { color: fill, width: 0 } });
  slide.addImage({ data: await icon(Comp, fg), x: x + d * 0.24, y: y + d * 0.24, w: d * 0.52, h: d * 0.52 });
}
function media(slide, gif, png, o) { slide.addImage({ path: A(STATIC ? png : gif), ...o }); }
function newSlide(master, section, kicker, title) {
  const s = pres.addSlide({ masterName: master, sectionTitle: section });
  if (kicker) s.addText(kicker, { placeholder: "kicker" });
  if (title) s.addText(title, { placeholder: "title" });
  return s;
}

const stress = JSON.parse(fs.readFileSync(path.join(ROOT, "robustness", "stress", "results.json"), "utf8"));
const stressExp = JSON.parse(fs.readFileSync(path.join(ROOT, "robustness", "stress", "expected.json"), "utf8"));

(async () => {
  // ================================================================ 1. title
  pres.addSection({ title: "Opening" });
  {
    const s = newSlide("Dark", "Opening", "HACK APERTUS 2026  ·  ARTIFICIALY CHALLENGE", "To pay, or not to pay");
    T(s, "Elsinore AP reads every vendor invoice, checks it against the company's books, and tells the accounts team what to pay, what to stop, and why.",
      { x: M, y: 2.75, w: 7.3, h: 1.3, fontSize: 20, color: ICE, lineSpacingMultiple: 1.15 });
    // three invoices from the stress set, fanned
    const shots = [["rb-steiner-de-digital.png", -7, 8.35, 1.15], ["rb-steiner-fr-scan.png", 3, 9.5, 0.85],
                   ["rb-steiner-it-photo.png", 8, 10.5, 1.25]];
    for (const [f, rot, x, y] of shots)
      s.addImage({ path: path.join(ROOT, "robustness", "stress", f), x, y, w: 2.45, h: 3.46, rotate: rot,
        shadow: { type: "outer", color: "000000", opacity: 0.35, blur: 14, offset: 4, angle: 90 } });
    const stats = [["1.000", "public leaderboard score"], ["400 / 400", "training invoices read with\nevery field right"],
                   ["0", "good invoices stopped\nby mistake (train)"]];
    stats.forEach(([n, l], i) => {
      const x = M + i * 2.75;
      T(s, n, { x, y: 5.15, w: 2.6, h: 0.75, fontSize: 40, fontFace: "Cambria", color: WHITE });
      T(s, l, { x, y: 5.92, w: 2.6, h: 0.6, fontSize: 13, color: ICE });
    });
    T(s, "Apertus-70B  ·  PaddleOCR  ·  TabPFN v2  ·  built to run on-prem", { x: M, y: 6.9, w: 8, h: 0.3, fontSize: 12, color: ICE });
    s.addNotes(`(20 s) Every month a finance team gets hundreds of invoices in four languages: clean PDFs, scans, phone photos. Most are fine, some are mistakes and some are fraud. We built Elsinore AP: it reads each invoice, checks it against the company's own records, and says pay or don't pay, with the reason. Public leaderboard 1.000, every training invoice read field-perfect, and not one good invoice stopped by mistake.`);
  }

  // ================================================================ 2. EDA
  pres.addSection({ title: "Data" });
  {
    const s = newSlide("Content", "Data", "01  ·  THE DATA", "We studied the data before we wrote a single rule");
    const tiles = [["400", "labelled invoices.\n232 refused (58 %)", Fi.FiFileText],
                   ["358", "are images: scans and phone\nphotos. 42 have a text layer", Fi.FiCamera],
                   ["4", "languages: EN 151, DE 95,\nIT 89, FR 65", Fi.FiGlobe],
                   ["72 %", "of vendor-master fields are\nempty. Only the UID never is", Fi.FiDatabase]];
    for (let i = 0; i < 4; i++) {
      const [n, l, I] = tiles[i];
      const x = M + (i % 2) * 2.9, y = 1.6 + Math.floor(i / 2) * 1.72;
      card(s, x, y, 2.75, 1.55, TINT, `tile${i}`);
      await iconDot(s, x + 0.22, y + 0.22, 0.42, I, HEX.accent1);
      T(s, n, { x: x + 0.78, y: y + 0.17, w: 1.9, h: 0.55, fontSize: 28, fontFace: "Cambria", color: INK });
      T(s, l, { x: x + 0.22, y: y + 0.8, w: 2.45, h: 0.65, fontSize: 12.5, color: INK });
    }
    // why refused: first rule that explains each refused invoice
    const reasons = [["Missing mandatory field", 58], ["Vendor UID not on file", 38], ["Already paid (duplicate)", 31],
      ["IBAN belongs to another vendor", 19], ["VAT does not add up", 18], ["IBAN differs from vendor master", 15],
      ["Blacklisted name", 13], ["Blacklisted UID", 13], ["Blacklisted IBAN", 11], ["Total shifted by a decimal", 8],
      ["Invalid IBAN checksum", 8]].reverse();
    T(s, "Why the 232 refused invoices were refused", { x: 6.55, y: 1.55, w: 6.2, h: 0.35, fontSize: 15, bold: true, color: INK });
    T(s, "Labels say only pay or not pay. We traced each refusal to the first fact that explains it.",
      { x: 6.55, y: 1.88, w: 6.2, h: 0.3, fontSize: 12, color: MUTED });
    s.addChart(pres.ChartType.bar, [{ name: "Refused invoices", labels: reasons.map(r => r[0]), values: reasons.map(r => r[1]) }], {
      x: 6.45, y: 2.18, w: 6.3, h: 2.95, barDir: "bar", chartColors: [HEX.accent3], barGapWidthPct: 45,
      showValue: true, dataLabelPosition: "outEnd", dataLabelFontSize: 10, dataLabelColor: HEX.dk1, dataLabelFontFace: "+mn-lt",
      catAxisLabelFontSize: 10.5, catAxisLabelColor: HEX.dk1, catAxisLabelFontFace: "+mn-lt", catAxisLineShow: false,
      valAxisHidden: true, valGridLine: { style: "none" }, catGridLine: { style: "none" }, showLegend: false,
      objectName: "refusal reasons chart" });
    // what it told us to build
    T(s, "What the data told us to build", { x: M, y: 5.17, w: 6, h: 0.32, fontSize: 15, bold: true, color: INK });
    const lessons = [["232 of 232 refusals trace to a fact we can check.", "Deterministic rules first. A model only for what is left."],
                     ["The UID is the only vendor field that is always filled.", "Match vendors on UID and IBAN, never on name alone."],
                     ["Typos are planted, and the score wants them as printed.", "Apertus copies text spans. Code does the formatting."]];
    lessons.forEach(([a, b], i) => {
      const x = M + i * 4.1;
      card(s, x, 5.55, 3.92, 1.35, WHITE, `lesson${i}`);
      s.addShape(pres.ShapeType.roundRect, { x, y: 5.55, w: 3.92, h: 1.35, rectRadius: 0.12, fill: { color: WHITE },
        line: { color: "E5E7EB", width: 1 } });
      T(s, a, { x: x + 0.2, y: 5.66, w: 3.55, h: 0.5, fontSize: 12.5, color: MUTED });
      T(s, [{ text: "→  ", options: { color: APE, bold: true } }, { text: b, options: { bold: true, color: INK } }],
        { x: x + 0.2, y: 6.2, w: 3.6, h: 0.6, fontSize: 13 });
    });
    s.addNotes(`(35 s) Before building anything we read the data. 400 labelled invoices, 58 percent refused, and the labels never say why. 358 are images, so OCR matters more than anything. Four languages. And the vendor master is mostly empty: only the UID is always there. We went through every refused invoice until each one was explained by a fact we can check, the first matching rule shown on the right. All 232 were. That gave us the design: rules first, a model for the rest, match vendors on UID, and let Apertus copy what is printed instead of rewriting it.`);
  }

  // ================================================================ 3. architecture
  pres.addSection({ title: "System" });
  {
    const s = newSlide("Content", "System", "02  ·  HOW IT WORKS", "Apertus runs the desk. Code checks every word it says.");
    // agent envelope
    s.addShape(pres.ShapeType.roundRect, { x: M - 0.1, y: 1.55, w: CW + 0.2, h: 2.55, rectRadius: 0.14,
      fill: { color: WHITE }, line: { color: HEX.accent1, width: 1.25, dashType: "dash" } });
    pill(s, M + 0.1, 1.42, "Apertus agent: calls each step as a tool, then writes the rationale", APE, WHITE, 5.6);
    const steps = [["Read the paper", "Code", TINT, INK, "Text layer, PP-OCRv6 and a Tesseract rescue pass. Swiss QR-bills decoded."],
      ["Extract", "Apertus-70B", APE, WHITE, "Copies the 15 fields as verbatim spans, under a strict JSON schema."],
      ["Check the books", "Code + SQLite", TINT, INK, "Vendor master, blacklist, paid invoices, VAT maths, checksums. 15 hard rules."],
      ["Score the risk", "TabPFN v2", PFN, WHITE, "Probability of not paying, from 61 audit features, in context."],
      ["Decide", "Apertus judge", APE, WHITE, "Hard rule: stop. Risk < 0.15: pay. > 0.85: stop. Between: Apertus-70B-thinking."]];
    const bw = 2.22, gap = (CW - 5 * bw) / 4;
    steps.forEach(([h, who, fill, fg, body], i) => {
      const x = M + i * (bw + gap), y = 1.9;
      s.addShape(pres.ShapeType.roundRect, { x, y, w: bw, h: 2.0, rectRadius: 0.12, fill: { color: fill },
        line: { color: fill === TINT ? "E5E7EB" : fill, width: 1 }, objectName: `step${i + 1}` });
      T(s, `${i + 1}`, { x: x + 0.18, y: y + 0.14, w: 0.4, h: 0.4, fontSize: 22, fontFace: "Cambria", color: fg });
      T(s, who.toUpperCase(), { x: x + 0.55, y: y + 0.2, w: bw - 0.65, h: 0.28, fontSize: 10, bold: true, charSpacing: 1,
        color: fill === TINT ? MUTED : ICE });
      T(s, h, { x: x + 0.18, y: y + 0.56, w: bw - 0.3, h: 0.35, fontSize: 15, bold: true, color: fg });
      T(s, body, { x: x + 0.18, y: y + 0.95, w: bw - 0.32, h: 1.0, fontSize: 12, color: fg });
      if (i < 4) s.addShape(pres.ShapeType.rightArrow ?? "rightArrow", { x: x + bw + gap / 2 - 0.09, y: y + 0.85, w: 0.18, h: 0.3,
        fill: { color: HEX.accent4 }, line: { color: HEX.accent4, width: 0 } });
    });
    // four jobs
    T(s, "Apertus has four jobs. None of them is trusted blindly.", { x: M, y: 4.35, w: CW, h: 0.35, fontSize: 16, bold: true, color: INK });
    const jobs = [[Fi.FiEye, "Reads", "Finds each field in the OCR text, in four languages, wherever it sits on the page."],
      [Fi.FiShuffle, "Orchestrates", "Calls ingest, extract, audit and risk as tools, in order. Tool results are facts it cannot edit."],
      [Fi.FiHelpCircle, "Judges the grey zone", "Gets the evidence for cases TabPFN is unsure about. None in our test set needed it."],
      [Fi.FiMessageSquare, "Explains", "Writes the short reason the clerk reads before approving or overriding."]];
    for (let i = 0; i < 4; i++) {
      const [I, h, b] = jobs[i];
      const x = M + i * 3.07;
      card(s, x, 4.85, 2.9, 1.95, TINT, `job${i}`);
      await iconDot(s, x + 0.22, x ? 5.05 : 5.05, 0.46, I, HEX.accent1);
      T(s, h, { x: x + 0.82, y: 5.1, w: 2.0, h: 0.4, fontSize: 15, bold: true, color: INK });
      T(s, b, { x: x + 0.22, y: 5.65, w: 2.5, h: 1.1, fontSize: 12.5, color: INK });
    }
    s.addNotes(`(35 s) Five steps. Code reads the paper. Apertus-70B extracts the fields, but only as exact copies of the text, under a JSON schema. Code checks those against the company database with 15 hard rules. TabPFN scores the risk. Then the decision: a hard rule stops it, a clear score decides, and anything in between goes to Apertus thinking as a judge. In agent mode Apertus drives all of this itself with tool calls. So Apertus reads, orchestrates, judges and explains, and every one of those outputs is checked by code.`);
  }

  // ================================================================ 4. reliability + agent gif
  {
    const s = newSlide("Content", "System", "03  ·  RELIABILITY", "LLMs read brilliantly. Payments need proof.");
    media(s, "agent.gif", "agent.png", { x: M, y: 1.55, w: 6.6, h: 6.6 * 640 / 1000 });
    T(s, "A real agent run on the stress invoice with a new bank account. Apertus picks each tool, reads the result and stops the invoice with a reason.",
      { x: M, y: 5.95, w: 6.5, h: 0.6, fontSize: 12, color: MUTED });
    const x0 = 7.5, w0 = SW - M - x0;
    T(s, "Three mistakes Apertus made in testing, and the guard each one became",
      { x: x0, y: 1.55, w: w0, h: 0.62, fontSize: 15, bold: true, color: INK });
    const cases = [["Wrote 13.07.2025 as 1307-07-20.", "Apertus returns the printed text. Code parses every date and amount."],
      ["Vision mode “corrected” the planted typo Auttomatisme.", "Text mode only, and every span must be found on the page."],
      ["Read the IBAN GR61 … as CH91 …", "The IBAN must be printed on the page and pass its checksum."]];
    cases.forEach(([seen, now], i) => {
      const y = 2.35 + i * 1.22;
      card(s, x0, y, w0, 1.07, TINT, `guard${i}`);
      pill(s, x0 + 0.18, y + 0.15, "SEEN", STOP, WHITE, 0.62);
      T(s, seen, { x: x0 + 0.95, y: y + 0.14, w: w0 - 1.1, h: 0.35, fontSize: 13, color: INK });
      pill(s, x0 + 0.18, y + 0.58, "NOW", PAY, WHITE, 0.62);
      T(s, now, { x: x0 + 0.95, y: y + 0.57, w: w0 - 1.1, h: 0.45, fontSize: 13, bold: true, color: INK });
    });
    T(s, [{ text: "The rule of the house: ", options: { bold: true, color: APE } },
          { text: "the 15 hard rules never need the LLM to be right. Each one was 100 % precise on the 400 training invoices.", options: { color: INK } }],
      { x: x0, y: 6.1, w: w0, h: 0.7, fontSize: 13 });
    s.addNotes(`(30 s) This is the challenge's message and we took it literally. On the left is a real recorded run: Apertus calls each tool, sees the hard rule, sees TabPFN at 0.9999, and stops the invoice with a reason. On the right, three mistakes Apertus actually made during development. Each became a deterministic guard. Apertus is allowed to read and to reason, but the money only moves on facts that code has verified.`);
  }

  // ================================================================ 5. robustness gif
  pres.addSection({ title: "Robustness" });
  {
    const s = newSlide("Content", "Robustness", "04  ·  ROBUSTNESS", "One invoice, six disguises, nothing retrained");
    const gh = 4.68, gw = gh * 1600 / 760;
    s.addShape(pres.ShapeType.roundRect, { x: (SW - gw) / 2 - 0.05, y: 1.45, w: gw + 0.1, h: gh + 0.1, rectRadius: 0.1,
      fill: { color: WHITE }, line: { color: "E5E7EB", width: 1 }, shadow: shadow() });
    media(s, "robustness.gif", "robustness.png", { x: (SW - gw) / 2, y: 1.5, w: gw, h: gh });
    const short = { "rb-steiner-de-digital": "German · digital", "rb-steiner-fr-scan": "French · scan",
      "rb-steiner-it-photo": "Italian · photo", "rb-steiner-en-flip": "English · flipped",
      "rb-steiner-de-fax": "German · fax", "rb-steiner-en-newiban": "English · new IBAN" };
    const gx = (SW - gw) / 2, ids = Object.keys(stressExp), cw = (gw - 5 * 0.12) / 6;
    ids.forEach((id, i) => {
      const r = stress[id], ok = r.decision === r.expected, pay = r.decision === "pay";
      const x = gx + i * (cw + 0.12), y = 6.36;
      card(s, x, y, cw, 0.58, pay ? "ECFDF3" : "FEF2F2", `chip${i}`);
      T(s, short[id], { x: x + 0.1, y: y + 0.06, w: cw - 0.15, h: 0.25, fontSize: 11, bold: true, color: INK });
      T(s, `${r.fields_ok}/15  ·  ${pay ? "pay" : "do not pay"}${ok ? "" : "  (wrong)"}`,
        { x: x + 0.1, y: y + 0.3, w: cw - 0.15, h: 0.25, fontSize: 11, color: pay ? PAY : STOP });
    });
    s.addNotes(`(35 s) The judges asked how robust this is. We generated a new invoice from a vendor in the company database and printed it six ways: German born-digital, French with totals first and a sidebar, Italian with every block thrown to a random position and photographed on a desk, English scanned upside down, German as a fax. All five give the same 15 fields and pay. The sixth is identical except for a new bank account, and it is stopped. No retraining and no new rules: these invoices did not exist when we built the system. One honest note: the French scan needed our rescue pass, a second OCR engine, because the IBAN wraps across two lines in the sidebar.`);
  }

  // ================================================================ 6. TabPFN in-context
  {
    const s = newSlide("Content", "Robustness", "05  ·  WHY NOTHING IS RETRAINED", "The examples are the model's prompt");
    // context table drawing
    const x0 = M, y0 = 1.7, cols = 7, rows = 7, cw = 0.52, rh = 0.34;
    T(s, "400 labelled invoices × 61 audit features", { x: x0, y: y0 - 0.02, w: 5, h: 0.3, fontSize: 13, bold: true, color: INK });
    T(s, "the context TabPFN reads on every call", { x: x0, y: y0 + 0.26, w: 5, h: 0.3, fontSize: 12, color: MUTED });
    const labels = ["pay", "not pay", "pay", "not pay", "not pay", "pay", "not pay"];
    const heads = ["UID known", "IBAN = master", "VAT adds up", "paid before", "on blacklist", "fields missing", "…"];
    for (let r = 0; r < rows; r++) for (let c = 0; c < cols; c++) {
      const v = (r * 3 + c * 5) % 4 === 0;
      s.addShape(pres.ShapeType.rect, { x: x0 + c * cw, y: y0 + 0.7 + r * rh, w: cw - 0.04, h: rh - 0.05,
        fill: { color: v ? "E0E7FF" : "F4F5F8" }, line: { color: "FFFFFF", width: 0 } });
    }
    for (let r = 0; r < rows; r++) {
      const np = labels[r] === "not pay";
      s.addShape(pres.ShapeType.roundRect, { x: x0 + cols * cw + 0.06, y: y0 + 0.7 + r * rh, w: 0.82, h: rh - 0.05, rectRadius: 0.05,
        fill: { color: np ? "FEE2E2" : "DCFCE7" }, line: { color: "FFFFFF", width: 0 } });
      T(s, labels[r], { x: x0 + cols * cw + 0.06, y: y0 + 0.7 + r * rh, w: 0.82, h: rh - 0.05, fontSize: 10.5, bold: true,
        color: np ? STOP : PAY, align: "center", valign: "middle" });
    }
    const qy = y0 + 0.7 + rows * rh + 0.22;
    for (let c = 0; c < cols; c++) s.addShape(pres.ShapeType.rect, { x: x0 + c * cw, y: qy, w: cw - 0.04, h: rh - 0.05,
      fill: { color: c === 1 ? "FECACA" : "EEF2FF" }, line: { color: HEX.accent1, width: 1 } });
    s.addShape(pres.ShapeType.roundRect, { x: x0 + cols * cw + 0.06, y: qy, w: 0.82, h: rh - 0.05, rectRadius: 0.05,
      fill: { color: HEX.accent1 }, line: { color: HEX.accent1, width: 0 } });
    T(s, "?", { x: x0 + cols * cw + 0.06, y: qy, w: 0.82, h: rh - 0.05, fontSize: 12, bold: true, color: WHITE, align: "center", valign: "middle" });
    T(s, "new invoice, never seen before", { x: x0, y: qy + 0.36, w: 4, h: 0.3, fontSize: 12, color: APE, bold: true });
    // arrow to model to output
    const ax = x0 + cols * cw + 1.0;
    s.addShape("rightArrow", { x: ax, y: qy - 0.95, w: 0.45, h: 0.4, fill: { color: HEX.accent4 }, line: { color: HEX.accent4, width: 0 } });
    s.addShape(pres.ShapeType.roundRect, { x: ax + 0.55, y: qy - 1.35, w: 1.3, h: 1.2, rectRadius: 0.12, fill: { color: PFN },
      line: { color: PFN, width: 0 } });
    T(s, "TabPFN v2\none forward pass", { x: ax + 0.55, y: qy - 1.35, w: 1.3, h: 1.2, fontSize: 12.5, bold: true, color: WHITE,
      align: "center", valign: "middle" });
    T(s, "P(not pay)\n0.9999", { x: ax + 0.55, y: qy - 0.05, w: 1.3, h: 0.6, fontSize: 12.5, bold: true, color: STOP, align: "center" });
    // right column
    const rx = 7.3, rw = SW - M - rx;
    const pts = [[Fi.FiZap, "No training step.", "The labelled invoices travel with every prediction. Add or change rows and the model changes at once."],
      [Fi.FiLayout, "Layout never reaches the model.", "It sees facts (is this the vendor's IBAN, does the VAT add up), not where they were printed."],
      [Fi.FiUserCheck, "It learns from the clerk.", "A confirmed review becomes one more labelled row in the context. No retraining job, no downtime."],
      [Fi.FiUsers, "It holds on unseen vendors.", "Cross-validated by vendor group: 100 % accuracy, log-loss 0.0007. Peak GPU memory 167 MB."]];
    for (let i = 0; i < 4; i++) {
      const [I, h, b] = pts[i];
      const y = 1.62 + i * 1.33;
      await iconDot(s, rx, y, 0.5, I, HEX.accent5);
      T(s, h, { x: rx + 0.72, y: y + 0.02, w: rw - 0.72, h: 0.35, fontSize: 15, bold: true, color: INK });
      T(s, b, { x: rx + 0.72, y: y + 0.38, w: rw - 0.72, h: 0.8, fontSize: 13, color: INK });
    }
    s.addNotes(`(30 s) Why did nothing need retraining? TabPFN is a foundation model for tables. It doesn't learn weights from our data. Our 400 labelled invoices are its prompt, and each new invoice is scored in one forward pass. And it never sees the layout. It sees facts: is this the vendor's IBAN, does the VAT add up. A new layout changes the OCR, not the facts. When a clerk confirms a decision in the desk, that becomes one more row in the context. Validated on vendors it has never seen: still 100 percent.`);
  }

  // ================================================================ 7. evaluation
  pres.addSection({ title: "Evidence" });
  {
    const s = newSlide("Content", "Evidence", "06  ·  HOW WE MEASURED", "Every change had to hold on all 400 invoices first");
    T(s, "Public leaderboard, three submissions", { x: M, y: 1.55, w: 5.8, h: 0.35, fontSize: 15, bold: true, color: INK });
    s.addChart(pres.ChartType.bar, [{ name: "Public score", labels: ["v1", "v2", "v3"], values: [0.98426, 0.99884, 1.0] }], {
      x: M - 0.1, y: 1.9, w: 5.9, h: 2.9, barDir: "col", chartColors: [HEX.accent1], barGapWidthPct: 70,
      valAxisMinVal: 0.975, valAxisMaxVal: 1.0, valAxisMajorUnit: 0.005, valAxisLabelFormatCode: "0.000",
      showValue: true, dataLabelPosition: "inEnd", dataLabelFormatCode: "0.00000", dataLabelFontSize: 11,
      dataLabelColor: HEX.lt1, dataLabelFontFace: "+mn-lt", catAxisLabelFontSize: 12, catAxisLabelColor: HEX.dk1,
      catAxisLabelFontFace: "+mn-lt", valAxisLabelFontSize: 10, valAxisLabelColor: HEX.accent4, valAxisLabelFontFace: "+mn-lt",
      valGridLine: { color: "E5E7EB", size: 0.75 }, catGridLine: { style: "none" }, showLegend: false,
      objectName: "leaderboard chart" });
    const notes = [["v1", "first full pipeline run"], ["v2", "OCR orientation fix, 13 field fixes found by the dual-OCR check"],
                   ["v3", "IBAN country-prefix guard (one invoice)"]];
    notes.forEach(([v, t], i) => T(s, [{ text: v + "   ", options: { bold: true, color: APE } }, { text: t, options: { color: INK } }],
      { x: M, y: 4.95 + i * 0.34, w: 5.8, h: 0.32, fontSize: 12.5 }));
    T(s, "The axis starts at 0.975 so the steps are visible.", { x: M, y: 6.0, w: 5.8, h: 0.3, fontSize: 11, color: MUTED });
    // model comparison table
    const rx = 6.95, rw = SW - M - rx;
    T(s, "Decision model, 5-fold cross-validation on train", { x: rx, y: 1.55, w: rw, h: 0.35, fontSize: 15, bold: true, color: INK });
    const hdr = { bold: true, color: "6B7280", fontSize: 11.5, fill: { color: "F4F5F8" } };
    const rowsT = [["Model", "Accuracy", "Log-loss"], ["Rules only", "100 %", "0.0202"], ["Rules + LightGBM (baseline)", "99.75 %", "0.0063"],
                   ["Rules + TabPFN v2", "100 %", "0.0009"], ["Rules + TabPFN, unseen vendors", "100 %", "0.0007"]];
    s.addTable(rowsT.map((r, i) => r.map((c, j) => ({ text: c, options: i === 0 ? { ...hdr, align: j ? "right" : "left" } :
      { fontSize: 12.5, color: "111827", bold: i >= 3 && j === 0, align: j ? "right" : "left" } }))),
      { x: rx, y: 1.98, w: rw, colW: [rw - 2.3, 1.15, 1.15], rowH: 0.34, border: { type: "solid", color: "E5E7EB", pt: 0.75 },
        margin: [0.04, 0.1, 0.04, 0.1], fontFace: "Calibri" });
    const proc = [[Fi.FiTrendingUp, "Baseline first.", "Rules alone, then LightGBM, then TabPFN. We kept the lowest log-loss."],
      [Fi.FiCopy, "A second reader.", "Tesseract re-reads every scan. Each disagreement became a general rule, retested on all 400."],
      [Fi.FiRepeat, "Same answer twice.", "Apertus replies are cached by request hash. One command goes from PDFs to submission.csv."]];
    for (let i = 0; i < 3; i++) {
      const [I, h, b] = proc[i];
      const y = 3.95 + i * 0.95;
      await iconDot(s, rx, y, 0.42, I, HEX.accent1);
      T(s, [{ text: h + " ", options: { bold: true } }, { text: b }], { x: rx + 0.6, y: y - 0.02, w: rw - 0.6, h: 0.8, fontSize: 13, color: INK });
    }
    s.addNotes(`(30 s) How we measured. Three public submissions: 0.984, 0.999, then 1.000. Every fix was a general rule, and it had to keep all 400 training invoices correct before it shipped. For the decision we started with rules alone, tried LightGBM as a baseline, then TabPFN, and kept the lowest log-loss, also when we hold out whole vendors. And it is reproducible: every Apertus answer is cached by request hash, so one command rebuilds the submission.`);
  }

  // ================================================================ 8. product
  pres.addSection({ title: "Product" });
  {
    const s = newSlide("Content", "Product", "07  ·  IN PRACTICE", "What the accounts team sees on Monday morning");
    const gw = 8.15, gh = gw * 750 / 1200;
    s.addShape(pres.ShapeType.roundRect, { x: M - 0.05, y: 1.5, w: gw + 0.1, h: gh + 0.1, rectRadius: 0.08,
      fill: { color: WHITE }, line: { color: "E5E7EB", width: 1 }, shadow: shadow() });
    media(s, "desk.gif", "desk.png", { x: M, y: 1.55, w: gw, h: gh });
    const rx = M + gw + 0.45, rw = SW - M - rx;
    const pts = [[Fi.FiInbox, "Inbox to paid", "Clear states: to review, approved, paid, stopped. Batch upload and ZIP."],
      [Fi.FiCrosshair, "Evidence on the page", "Every field boxed where it was read. Every check listed, passed or failed."],
      [Fi.FiShield, "People stay in charge", "An override needs a reason. Every action is logged with a name."],
      [Fi.FiFileText, "Ready for the auditor", "Ledger export and a printable audit report per invoice."]];
    for (let i = 0; i < 4; i++) {
      const [I, h, b] = pts[i];
      const y = 1.55 + i * 1.12;
      await iconDot(s, rx, y, 0.44, I, HEX.accent1);
      T(s, h, { x: rx + 0.6, y: y + 0.02, w: rw - 0.6, h: 0.32, fontSize: 14, bold: true, color: INK });
      T(s, b, { x: rx + 0.6, y: y + 0.36, w: rw - 0.6, h: 0.7, fontSize: 12.5, color: INK });
    }
    T(s, "A clean invoice costs the clerk one click. They read only the ones that were stopped.",
      { x: rx, y: 6.1, w: rw, h: 0.7, fontSize: 13, italic: true, color: APE });
    s.addNotes(`(30 s) This is the product, recorded live. The clerk uploads the phone photo, the desk reads it, boxes every field on the page, and the IBAN lights up red: not the one on file. The decision comes with the failed check and the Apertus explanation. A clean invoice is one click. A stopped one shows exactly why. Overrides need a reason and are logged, and everything exports for the auditor.`);
  }

  // ================================================================ 9. deployment
  {
    const s = newSlide("Content", "Product", "08  ·  DEPLOYMENT", "Fits in one server room. Nothing leaves it.");
    // on-prem diagram
    const bx = M, by = 1.55, bw = 6.0, bh = 4.65;
    s.addShape(pres.ShapeType.roundRect, { x: bx, y: by, w: bw, h: bh, rectRadius: 0.12, fill: { color: "F8F9FB" },
      line: { color: HEX.accent4, width: 1.25, dashType: "dash" } });
    await iconDot(s, bx + 0.2, by + 0.18, 0.4, Fi.FiLock, HEX.dk1);
    T(s, "Company network", { x: bx + 0.7, y: by + 0.23, w: 3, h: 0.32, fontSize: 14, bold: true, color: INK });
    const box = (x, y, w, h, title, body, fill, fg) => {
      s.addShape(pres.ShapeType.roundRect, { x, y, w, h, rectRadius: 0.1, fill: { color: fill },
        line: { color: fill === WHITE ? "E5E7EB" : fill, width: 1 } });
      T(s, title, { x: x + 0.15, y: y + 0.1, w: w - 0.3, h: 0.3, fontSize: 13, bold: true, color: fg });
      T(s, body, { x: x + 0.15, y: y + 0.42, w: w - 0.3, h: h - 0.5, fontSize: 11.5, color: fg });
    };
    box(bx + 0.25, by + 0.8, 2.1, 1.15, "Intake", "Mail inbox, scanner, upload or ZIP", WHITE, INK);
    box(bx + 0.25, by + 2.1, 2.1, 1.05, "ERP data", "Vendor master, blacklist, paid invoices", WHITE, INK);
    box(bx + 2.85, by + 0.8, 2.9, 2.35, "Elsinore AP server", "OCR on CPU\nRules and SQLite audit\nTabPFN on GPU (0.2 GB)\nReview desk and audit log", TINT, INK);
    box(bx + 0.25, by + 3.6, 5.5, 0.85, "Apertus-70B on vLLM", "Open weights, served in-house. One 80 GB GPU in FP8.", APE, WHITE);
    const ar = { fill: { color: HEX.accent4 }, line: { color: HEX.accent4, width: 0 } };
    s.addShape("rightArrow", { x: bx + 2.42, y: by + 1.22, w: 0.38, h: 0.32, ...ar });
    s.addShape("leftRightArrow", { x: bx + 2.4, y: by + 2.47, w: 0.42, h: 0.32, ...ar });
    s.addShape("upDownArrow", { x: bx + 4.14, y: by + 3.17, w: 0.32, h: 0.42, ...ar });
    T(s, "For the hackathon, Apertus ran at CSCS in Switzerland through the Keera gateway: the same open model a customer hosts in-house.",
      { x: M, y: 6.35, w: 6.0, h: 0.6, fontSize: 11.5, color: MUTED });
    // Q&A
    const rx = 7.05, rw = SW - M - rx;
    const qa = [["How much VRAM?", "Apertus-70B: one 80 GB GPU in FP8, two in BF16. TabPFN peaks at 167 MB. OCR runs on CPU."],
      ["How long for one invoice?", "About 40 s for a phone photo: OCR 7 s, Apertus 24 to 32 s, checks and TabPFN under 2 s. Born-digital PDFs skip OCR."],
      ["1,000 invoices an hour?", "On one laptop, 600 invoices took 40 min to OCR (6 workers) and 35 min to read with Apertus (10 parallel calls). Both stages run side by side, so it is about 900 an hour today. More CPU cores clear 1,000."],
      ["Same answer twice?", "Yes. Cached Apertus replies and fixed seeds: a rerun from the PDFs gives the same submission."]];
    qa.forEach(([q, a], i) => {
      const y = 1.55 + i * 1.3;
      T(s, q, { x: rx, y, w: rw, h: 0.32, fontSize: 14, bold: true, color: APE });
      T(s, a, { x: rx, y: y + 0.34, w: rw, h: 0.92, fontSize: 12.5, color: INK });
    });
    s.addNotes(`(30 s) Deployment answers the organisers' questions directly. Everything runs inside the company network: OCR on CPU, rules and the audit, TabPFN using 167 megabytes of GPU memory, and Apertus-70B on vLLM, one 80 gigabyte GPU in FP8. A phone photo takes about 40 seconds end to end, most of it the Apertus call. Throughput: on one laptop we processed 600 invoices at roughly 900 an hour. OCR scales with CPU cores, so a modest server clears a thousand.`);
  }

  // ================================================================ 10. close
  pres.addSection({ title: "Close" });
  {
    const s = newSlide("Dark", "Close", "09  ·  WHAT COMES NEXT", "Built to be sold");
    const cols = [[Fi.FiBriefcase, "Who buys", "Finance teams at Swiss companies handling 500 to 5,000 supplier invoices a month, in more than one language."],
      [Fi.FiAlertTriangle, "Why they pay", "One redirected payment or paid duplicate costs more than a year of licence. Data stays in-house, which banks, insurers and public bodies require."],
      [Fi.FiMap, "What we add next", "ISO 20022 pain.001 payment files, Bexio and Abacus connectors, email intake, roles with four-eyes approval, and a test of Apertus-8B on smaller GPUs."]];
    for (let i = 0; i < 3; i++) {
      const [I, h, b] = cols[i];
      const x = M + i * 4.1;
      s.addShape(pres.ShapeType.roundRect, { x, y: 2.75, w: 3.85, h: 2.6, rectRadius: 0.12, fill: { color: "2A2766" },
        line: { color: "3B3880", width: 1 } });
      await iconDot(s, x + 0.25, 2.98, 0.5, I, HEX.accent6, HEX.dk2);
      T(s, h, { x: x + 0.9, y: 3.05, w: 2.8, h: 0.4, fontSize: 17, bold: true, color: WHITE });
      T(s, b, { x: x + 0.25, y: 3.68, w: 3.4, h: 1.6, fontSize: 13.5, color: ICE });
    }
    T(s, "Pay what is right. Stop what isn't. Show why.", { x: M, y: 5.85, w: CW, h: 0.7, fontSize: 30, fontFace: "Cambria", color: WHITE });
    s.addNotes(`(25 s) Who buys this: Swiss finance teams with hundreds to thousands of invoices a month in several languages. Why they pay: a single redirected payment costs more than the licence, and the data never leaves their building. Next we add Swiss payment files, ERP connectors and four-eyes approval. Pay what is right, stop what isn't, and show why. Thank you.`);
  }

  await pres.writeFile({ fileName: OUT });
  await applyTheme(OUT, THEME);
  console.log("wrote", OUT);
})().catch((e) => { console.error(e); process.exit(1); });
