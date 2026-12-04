# PrismAI pitch video: storyboard, narration and prompt

**File:** `PrismAI_v5_voice.mp4`, 92 s, 1920×1080, 30 fps.
**Sources:**
- `scene3.html`: every frame, drawn from a time `t`.
- `record_desk.py`: the live desk clip.
- `music3.py`: the original music.
- `voice.py`: the narration.
- `render.py`: turns the frames into video.

**Tagline:** Pay the honest ones. Stop the rest.

## Story in one breath

Lena, an accounts-payable clerk, has 600 invoices to pay by Friday evening. Typing and checking them by
hand is slow, and one tired mistake pays a fraudster. She hands the pile to PrismAI: Apertus reads every
field, the company's own books check it, and each invoice is paid or stopped with a reason. A perfect
public score, and Lena goes home on time.

## Scenes

Times are in seconds. Captions are the words shown on screen. Narration is the voice-over (Kokoro TTS, voice `af_heart`).

| # | Time | Scene (`scene3.html`) | What is on screen | Caption | Narration |
|---|---|---|---|---|---|
| 1 | 0–6 | `s1` Friday | Lena at her laptop between two towers of invoices; a wall clock at 5, night outside the window | Friday, 5 pm. 600 invoices still to pay. | Meet Lena. Friday, five p.m. Six hundred invoices still to pay. |
| 2 | 6–16 | `sHard` Why it is hard | Stamped "RECEIVED" scans; "Rechnung / Facture / Fattura / Invoice"; one number written three ways; tiny blurry print, "O or 0? l or 1?" | Scans, stamps, four languages. And tiny print where 0 looks like O. | Some are scans. Some are photos. Four languages. And one was clearly printed by a potato. Is that a zero, or the letter O? Nobody knows. |
| 3 | 16–30 | `sHuman` By hand | Lena types fields one by one; the IBAN on the invoice (…442 **7**) against the IBAN on file (…442 **1**); stamped PAID, then "Wrong account!" | By hand: open, read, type, look up, compare. 600 times. Hours of it. Tired eyes start to slip. One wrong digit, and a fraudster gets paid. | So Lena does it by hand. Open. Read. Type. Check the IBAN. Check the VAT. Six hundred times. By invoice three hundred, her coffee is cold, her eyes are square, and one wrong digit pays a fraudster. |
| 4 | 30–35 | `s3` Hand-off | The PrismAI app: "Drop this month's invoices", 600 PDFs dropped, "All 600 read. Checking them now." | So Lena hands them to PrismAI. | So Lena does something smart. She hands the pile to PrismAI. |
| 5 | 35–53 | `sPrism` The prism | Invoices fly through a 3D glass prism and split into fields. A VAT check fails, "8.1 % of 5'055.00 = 409.46" against a printed VAT of 509.50 ✗, so NOT PAY. Honest invoices come out PAID. | Every invoice goes through the prism. Apertus reads each field. The books check it. 8.1 % of 5'055 is not 509.50. Stopped. Honest invoices paid. Every refusal explained. | Every invoice goes through the prism. The page is read in half a second. Apertus, the Swiss open model, pulls out every field, exactly as printed. Then the company's own books check it. Known vendor? Paid before? Does the VAT add up? This one doesn't. Nice try. Stopped. |
| 6 | 53–75 | `sDesk` Live desk | A real screen recording of the PrismAI desk (`demo/app.py`): real GPU scan time in ms, word boxes, fields marked green (fine) or red (wrong, magnified), checks ticking, a PAY or NOT PAY stamp, the ledger | The PrismAI desk, live. Real GPU scan time, every field checked on the page. | This is the PrismAI desk, live. An invoice lands. Green means checked and fine. Red means somebody got creative. Scan, read, check, decide: a few seconds per invoice. Six hundred of them? Done before Lena's coffee cools down. And she still has the last word. She just stops typing, and starts deciding. |
| 7 | 75–81 | `sScore` Score | Bars: baseline 0.777, rules 0.925, team classifier 0.950, merged 0.952, **PrismAI final 1.000** | From 0.78 to 1.000: a perfect public score, tied for first. | The result? A perfect public score. One point zero. Tied for first. |
| 8 | 81–87 | `sHappy` Done | The invoice towers are gone; Lena high-fives a colleague, with PrismAI on the wall screen | Pay the honest ones. Stop the rest. | Lena goes home on time. The fraudsters? Not so much. |
| 9 | 87–92 | `sEnd` Logo | The PrismAI prism logo on black; "Built on Apertus for Hack Apertus × Artificialy 2026" | — | PrismAI. Pay the honest ones. Stop the rest. |

**Facts behind the numbers:**
- **0.5 s per scanned page:** 469 ms per page measured on an RTX 4060.
- **2.1 s per invoice for Apertus.**
- **The VAT example:** a planted error.
- **The score bars:** real Kaggle public scores.

## Prompt to remake or adapt the video

Use this with any video or animation tool, or give it to a designer:

> A 90-second explainer video for **PrismAI**, an AI accounts-payable clerk built for the Hack Apertus × Artificialy
> challenge. Warm paper-craft look (cream paper, soft shadows, a red stamp colour #D52B1E, the PrismAI rainbow-prism logo),
> 16:9, 1080p, upbeat light music that ducks under a friendly, slightly funny female narrator.
>
> 1. *(0–6 s)* Friday 5 pm. Lena, a tired clerk, sits behind a tower of 600 invoices.
> 2. *(6–16 s)* Why invoices are hard: stamped scans, photos, four languages (Rechnung, Facture, Fattura, Invoice), blurry print where 0 looks like O.
> 3. *(16–30 s)* Lena does it by hand: open, read, type, compare. Her coffee goes cold. One wrong IBAN digit gets stamped PAID: "Wrong account!"
> 4. *(30–35 s)* She drops all 600 PDFs into the PrismAI app.
> 5. *(35–53 s)* The invoices pass through a glowing glass prism and split into fields. Apertus, the Swiss open language model, reads them exactly as printed, and the company's own books check them (known vendor? paid before? does the VAT add up?). One fails the VAT sum and is stamped NOT PAY with its reason. Honest ones are paid.
> 6. *(53–75 s)* A screen recording of the live PrismAI desk: real scan time in milliseconds, green and red marks on the PDF, PAY and NOT PAY stamps.
> 7. *(75–81 s)* A bar chart climbing from 0.777 to a perfect 1.000, tied for first.
> 8. *(81–87 s)* The towers are gone; Lena high-fives a colleague.
> 9. *(87–92 s)* The logo, "Built on Apertus for Hack Apertus × Artificialy 2026". Tagline: "Pay the honest ones. Stop the rest."
>
> Narration: use the lines in the table above. Tone: light, a little cheeky ("printed by a potato", "somebody got creative"), never mocking the clerk. The human keeps the last word.

## Rebuild

See `../README.md`, sections Video and Voice-over (v5). In short:
1. `render.py` turns `scene3.html` into `silent.mp4`.
2. ffmpeg overlays the desk clip (`record_desk.py`) from 53.2 to 74.8 s and adds `music3.wav`.
3. `voice.py` writes `voice.wav`, and ffmpeg mixes it in with the music ducked.
