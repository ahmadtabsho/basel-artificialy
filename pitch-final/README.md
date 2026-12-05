# PrismAI pitch deck (final, 10 slides)

Open `index.html` in Chrome. Keep `assets/` and `demo/` next to it: they hold the team photo, the icon and the demo GIFs.

`PrismAI-pitch-final.pdf` is the same deck exported for the submission. It is 16:9 (960 × 540 pt) and shows the last frame of every animation.

## Presenting

Press **P** or click **Present ▶** in the top bar. Each slide then fills the screen, and its animations play again every time you open it.

| Key | Action |
| --- | --- |
| → · Space · Enter · click on the right | next slide |
| ← · click on the left third | previous slide |
| Home · End | first · last slide |
| Esc or P | leave presentation mode |

- `index.html?present` opens directly in presentation mode.
- Add a slide id to start on that slide, for example `index.html?present#proof`.
- A presenter remote that sends the arrow keys works as well.
- Fonts load from Google Fonts. Offline, the browser uses system fonts instead.

## Where the numbers come from

- **Score and extraction:** `technical_report.md`.
  - Public 1.00000.
  - Extraction 0.9985 on the 400 training invoices.
- **Speed:** `technical_report.md`, "Speed and deployment", 2× H100 server column.
- **Rule ladder (326 → 400):** `src/invoice_analysis/FINAL_REPORT.md`, benchmark evolution.
- **92 pay / 108 not pay:** the final test submission.

**Editing:** the final score is set once in `FINAL` at the top of the script, and the speed figures once in `OPS`.
