# PrismAI pitch video: storyboard, dialogue and prompt

**Current version:** `PrismAI_v9_laughs.mp4` (v8 plus five laughs and chuckles, lines in `dialogue5.json`). Before it, `PrismAI_v8_elsinore.mp4`: expressive Chatterbox voices, lines in `dialogue5.json`, bubbles over the desk, and an opening that shows Lena works in accounts payable at Elsinore Research AG and gets the 600 invoices from her boss. Same story as `PrismAI_v6_prism_agent.mp4`, 97 s, 1920×1080, 30 fps.
**Sources:** `scene4.html` (frames), `dialogue.json` (the lines), `voice4.py` (the voices), `music4.py` (the music), `record_desk.py` (the desk clip), `render.py`.
The earlier narrated version is `PrismAI_v5_voice.mp4` (92 s, one narrator; sources `scene3.html`, `voice.py`, `music3.py`).

**Tagline:** Pay the honest ones. Stop the rest.

## Story in one breath

Lena, an accounts-payable clerk, grumbles through 600 invoices on a Friday evening and wishes for a robot.
**Prism**, a small cheerful agent, pops out of her laptop, takes the pile and explains what it does as it goes.
It reads each page, Apertus copies every field, and the company's books check them. An invoice whose VAT
doesn't add up is stopped with a reason, and Lena keeps the last word. Then the score, and Lena goes home on time.

## Characters

| Character | Look | Voice (Kokoro TTS, open source) |
| --- | --- | --- |
| Lena | Clerk with brown hair and a yellow jumper | `af_heart`, warm and a little fed up |
| Prism | Rounded rainbow prism, big eyes, pink cheeks, little arms, a sparkle on top; floats and bobs; mouth moves when it talks | `am_puck` pitched up 1.22×, small and cheerful |

Subtitles are speech bubbles with a name tag: orange for Lena, rainbow for Prism.

## Scenes and dialogue

| # | Time (s) | Scene | What is on screen | Dialogue |
| --- | --- | --- | --- | --- |
| 1 | 0–6 | `s1` Friday | Lena between two towers of invoices at Elsinore Research AG (nameplate: Accounts Payable, Basel); at 5 pm an e-mail from her boss slides in: "Please check and pay all 600 invoices before Monday. Thanks!" and her face drops | **Lena:** Ugh. Friday, five p.m. Six hundred invoices. Who even invented invoices? |
| 2 | 6–16 | `sHard` Why it is hard | Stamped scans, four languages, blurry print: O or 0? | **Lena:** This one is a photo. This one is in Italian. And this one was printed by a potato. Is that a zero, or an O? |
| 3 | 16–30 | `sHuman` By hand | Lena types and compares; a wrong IBAN digit gets stamped PAID: "Wrong account!" | **Lena:** Open. Read. Type. Check the IBAN. Check the VAT. Again. And again. And again.<br>**Lena:** Wait. Did I just pay the wrong account? I need a robot. |
| 4 | 30–35 | `sMeet` Prism arrives | A flash from the laptop: Prism, a small glowing prism with big eyes and little arms, pops out and waves; Lena's frown turns into a smile | **Prism:** Did someone say robot? Hi Lena, I'm Prism! Give me the pile. |
| 5 | 35–40 | `s3` Hand-off | The PrismAI app swallows the 600 PDFs; Prism sits beside the screen | **Lena:** You're a triangle.<br>**Prism:** A prism! Six hundred PDFs? Easy. |
| 6 | 40–58 | `sPrism` The prism | Invoices pass through the prism and split into checked fields; the VAT sum fails (8.1 % of 5'055.00 = 409.46, printed 509.50) and it is stamped NOT PAY; Prism explains from the corner | **Prism:** Watch. I read each page in half a second. Apertus, my Swiss brain, copies every field.<br>**Prism:** Then I check your books. Known vendor? Paid before?<br>**Prism:** Does the VAT add up? Not on this one. Stopped!<br>**Lena:** Just like that?<br>**Prism:** Honest ones paid. Every no explained. |
| 7 | 58–80 | `sDesk` Live desk | Screen recording of the real PrismAI desk: GPU scan time, green and red marks, PAY / NOT PAY stamps; Prism in the corner | **Prism:** Here's my desk, live. Green means fine. Red means somebody got creative.<br>**Lena:** Why did you stop that one?<br>**Prism:** Blacklisted vendor. I always say why, and you keep the last word.<br>**Lena:** A few seconds per invoice? Okay. I could get used to this.<br>**Prism:** All six hundred, done before your coffee gets cold. |
| 8 | 80–86 | `sScore` Score | Bars climb from 0.777 to 1.000; Prism beams with closed happy eyes | **Prism:** Oh, and the score? A perfect one point zero!<br>**Lena:** Show-off. |
| 9 | 86–92 | `sHappy` Done | Lena high-fives a colleague; Prism celebrates beside the desk | **Lena:** I'm going home on time!<br>**Prism:** And the fraudsters? Not today. |
| 10 | 92–97 | `sEnd` Logo | The PrismAI logo; Prism waves goodbye | **Prism:** PrismAI. Pay the honest ones. Stop the rest. |

**Facts behind the lines:**
- **"Half a second" per page:** 469 ms measured on an RTX 4060.
- **"A few seconds per invoice":** OCR, plus Apertus at about 2.1 s, plus the checks.
- **"Every no explained":** each refusal names the rule that fired.
- **"A perfect one point zero":** the Kaggle public score of v14.
- **The VAT stop:** a planted error from the challenge data.

## Prompt to remake or adapt the video

> A 95-second, funny explainer for **PrismAI**, an AI accounts-payable agent built on the Swiss open model Apertus
> (Hack Apertus × Artificialy). Warm paper-craft look, cream paper, soft shadows, a red stamp colour, 16:9 1080p,
> light upbeat music that ducks under the dialogue.
>
> Two characters: **Lena**, a tired, sarcastic clerk, and **Prism**, a tiny, cheerful rainbow-prism agent with big
> eyes, rosy cheeks and little arms that floats beside her.
>
> 1. Friday 5 pm at Elsinore Research AG, accounts payable. Her boss e-mails: pay all 600 invoices before Monday. Lena: "And my boss just sent me... six hundred invoices."
> 2. She complains about photos, four languages, and an invoice "printed by a potato": is that a zero or an O?
> 3. By hand: open, read, type, check the IBAN and the VAT, again and again; she pays a wrong account and sighs, "I need a robot."
> 4. Prism pops out of her laptop: "Did someone say robot? Give me the pile." Lena: "You're a triangle." Prism: "A prism!"
> 5. Inside the prism, Prism explains: it reads each page in half a second, Apertus copies every field, and the company's books
>    check vendor, past payments and VAT. One invoice fails the VAT sum and is stamped NOT PAY. "Honest ones paid. Every no explained."
> 6. The real PrismAI desk, live: green and red marks on the invoice, stamps. Lena asks why one was stopped: "Blacklisted vendor.
>    I always say why, and you keep the last word."
> 7. The score climbs to a perfect 1.000. Lena: "Show-off."
> 8. Lena goes home on time. Prism: "And the fraudsters? Not today."
> 9. Logo and tagline: "Pay the honest ones. Stop the rest."
>
> Tone: playful and warm, never mocking Lena; the human keeps the last word.

## Rebuild

```bash
video/.tts/bin/python voice4.py              # voice4.wav + dialogue_timed.json (subtitle timings)
python3 music4.py                            # music4.wav, 97 s
uv run --with playwright python render.py ../prismAILogo.jpeg 1.0 video - scene4.html   # silent.mp4
# overlay the desk clip from 58.2 to 79.8 s, then mix music (ducked) and voices: see README, Video v6
```
Each pronunciation was checked by transcribing the mix with Whisper. Fixes: IBAN → "eye-ban", VAT spelled out,
Apertus by phonemes, and "Oh, and the score".
