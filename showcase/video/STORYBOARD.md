# PrismAI pitch video: storyboard, dialogue and prompt

**Current version:** `PrismAI_v9_laughs.mp4`, 97 s, 1920×1080, 30 fps.

**Sources:**
- `scene4.html`: the frames.
- `dialogue5.json`: the lines, with `[laugh]`/`[chuckle]` tags.
- `voice5.py`: the voices.
- `music4.py`: the music.
- `record_desk.py`: the desk clip.
- `render.py`: turns the frames into video.

**Earlier cuts, kept for comparison:**
- v8: the same story without laughs.
- v7: before the Elsinore opening.
- v6: Kokoro voices.
- v5: a single narrator.

**Tagline:** Pay the honest ones. Stop the rest.

## Story in one breath

Lena works in accounts payable at Elsinore Research AG in Basel. At 5 pm on a Friday her boss e-mails her 600
invoices to pay before Monday. She laughs it off, grumbles through photos, four languages and an invoice "printed by
a potato", and wishes for a robot. **Prism**, a small cheerful agent, pops out of her laptop and takes the pile,
explaining as it goes:
- It reads each page in half a second.
- Apertus copies every field.
- The company's books check them.

An invoice whose VAT doesn't add up is stopped with a reason, and Lena keeps the last word. A perfect score,
a "Show-off!", and Lena goes home on time, laughing.

## Characters

| Character | Look | Voice |
| --- | --- | --- |
| Lena | Clerk with brown hair and a yellow jumper, Elsinore Research AG, Accounts Payable | Chatterbox, cloned from `lena_ref.wav`, emotion 0.6: warm, a little fed up |
| Prism | Rounded rainbow prism, big eyes, pink cheeks, little arms, a sparkle on top; floats and bobs, mouth moves when it talks | Chatterbox, cloned from `prism_ref.wav` (a playful voice, pitched up), emotion 0.9: small and excited |

- **Voices:** lines with a laugh or chuckle use Chatterbox-Turbo with the same voice samples. All voice models are open source and run locally on the GPU.
- **Subtitles:** speech bubbles with a name tag, orange for Lena and rainbow for Prism, drawn on top of every scene, the live desk included.

## Scenes and dialogue

| # | Time (s) | Scene | What is on screen | Dialogue |
| --- | --- | --- | --- | --- |
| 1 | 0–6 | `s1` Friday | Lena between two towers of invoices at **Elsinore Research AG** (wall nameplate: Accounts Payable · Basel). At 5 pm an e-mail from her boss slides in with a "pling": *"Please check and pay all 600 invoices before Monday. Thanks! 🙂"*. Her face drops. | **Lena:** Elsinore Research. Friday, five p.m. And my boss just sent me... six hundred invoices. *(laughs)* |
| 2 | 6–16 | `sHard` Why it is hard | Stamped scans; "Rechnung / Facture / Fattura / Invoice"; one number written three ways; blurry print: O or 0? | **Lena:** Ugh. Who even invented invoices?<br>**Lena:** This one's a photo. This one's in Italian. And this one... was printed by a potato. *(laughs)* |
| 3 | 16–30 | `sHuman` By hand | Lena types and compares fields; a wrong IBAN digit gets stamped PAID: "Wrong account!" | **Lena:** Open. Read. Type. Check the IBAN. Check the VAT. Again. And again. And... again.<br>**Lena:** Wait. Did I just pay the wrong account? Okay. I need a robot. |
| 4 | 30–35 | `sMeet` Prism arrives | A flash and a "bloop" from the laptop: **Prism**, a small glowing prism with big eyes and little arms, pops out and waves; Lena's frown turns into a smile. | **Prism:** Did somebody say robot? *(chuckles)* Hi Lena! I'm Prism. Hand me the pile! |
| 5 | 35–40 | `s3` Hand-off | The PrismAI app swallows the 600 PDFs; Prism sits beside the screen. | **Lena:** You're... a triangle.<br>**Prism:** A prism! Six hundred? Easy peasy. |
| 6 | 40–58 | `sPrism` The prism | Invoices pass through the prism and split into checked fields; the VAT sum fails (8.1 % of 5'055.00 = 409.46, printed 509.50) and it is stamped NOT PAY; Prism explains from the corner. | **Prism:** Watch this. I read each page in half a second. Apertus, my Swiss brain, copies every field.<br>**Prism:** Then I check your books. Known vendor? Paid before?<br>**Prism:** Does the VAT add up? Nope! Stopped.<br>**Lena:** Just like that?<br>**Prism:** Honest ones paid. Every no explained. |
| 7 | 58–80 | `sDesk` Live desk | Screen recording of the real PrismAI desk: GPU scan time, green and red marks on the page, PAY / NOT PAY stamps. Speech bubbles sit on top of the recording; Prism in the corner. | **Prism:** Here's my desk, live. Green means fine. Red means... somebody got creative.<br>**Lena:** Why did you stop that one?<br>**Prism:** Blacklisted vendor. I always say why. And you keep the last word.<br>**Lena:** A few seconds per invoice? Okay... I could get used to this.<br>**Prism:** All six hundred, done before your coffee gets cold. |
| 8 | 80–86 | `sScore` Score | Bars climb from 0.777 to 1.000; Prism beams with closed happy eyes. | **Prism:** Oh, and the score? A perfect one point zero!<br>**Lena:** Show-off! *(chuckles)* |
| 9 | 86–92 | `sHappy` Done | The towers are gone; Lena high-fives a colleague; Prism celebrates beside the desk. | **Lena:** I'm going home on time! *(laughs)*<br>**Prism:** And the fraudsters? Not today. |
| 10 | 92–97 | `sEnd` Logo | The PrismAI logo, "Built on Apertus for Hack Apertus × Artificialy 2026"; Prism waves goodbye. | **Prism:** PrismAI. Pay the honest ones. Stop the rest. |

**Facts behind the lines:**
- **The company:** Elsinore Research AG is the company in the challenge data. Its vendor register, blacklist and 632 paid invoices are what the checks use.
- **"Half a second" per page:** 469 ms measured on an RTX 4060.
- **"A few seconds per invoice":** OCR, plus Apertus at about 2.1 s, plus the checks.
- **"Every no explained":** each refusal names the rule that fired.
- **"A perfect one point zero":** the Kaggle public score of v14.
- **The VAT stop:** a planted error from the challenge data.

## How the voices were checked

- **Takes:** each line is generated up to four times.
- **Choosing:** Whisper transcribes each take. The kept take says the words best and fits its time slot, sped up by at most 1.25×.
- **Laughs:** a take with a `[laugh]`/`[chuckle]` tag is kept only if there is real sound with no words where the tag is.
- **Cache:** kept takes are stored in `voice_cache/`, so changing one line regenerates only that line.
- **Pronunciation fixes:** IBAN → "eye-ban"; VAT spelled out; "Oh, and the score".

## Prompt to remake or adapt the video

> A 95-second, funny explainer for **PrismAI**, an AI accounts-payable agent built on the Swiss open model Apertus
> (Hack Apertus × Artificialy). Warm paper-craft look, cream paper, soft shadows, a red stamp colour, 16:9 1080p,
> light upbeat music that ducks under the dialogue.
>
> Two characters: **Lena**, a tired, sarcastic accounts-payable clerk at Elsinore Research AG in Basel, and **Prism**,
> a tiny, cheerful rainbow-prism agent with big eyes, rosy cheeks and little arms that floats beside her.
>
> 1. Friday 5 pm. Her boss e-mails: "Please check and pay all 600 invoices before Monday." Lena, with a sarcastic laugh: "And my boss just sent me... six hundred invoices."
> 2. "Ugh. Who even invented invoices?" Photos, four languages, and one "printed by a potato" (she laughs).
> 3. By hand: open, read, type, check the IBAN and the VAT, again and again; she pays a wrong account: "Okay. I need a robot."
> 4. Prism pops out of her laptop: "Did somebody say robot?" (chuckles) "Hand me the pile!" Lena: "You're... a triangle." Prism: "A prism!"
> 5. Inside the prism, Prism explains:
>    - it reads each page in half a second;
>    - Apertus copies every field;
>    - the company's books check vendor, past payments and VAT.
>
>    One invoice fails the VAT sum and is stamped NOT PAY. "Honest ones paid. Every no explained."
> 6. The real PrismAI desk, live: green and red marks, stamps. "Why did you stop that one?" "Blacklisted vendor. I always say why. And you keep the last word."
> 7. The score climbs to a perfect 1.000. Lena: "Show-off!" (chuckles)
> 8. "I'm going home on time!" (laughs) Prism: "And the fraudsters? Not today."
> 9. Logo and tagline: "Pay the honest ones. Stop the rest."
>
> Tone: playful and warm, never mocking Lena; the human keeps the last word.

## Rebuild

The exact commands, including the transparent subtitle layer over the desk clip, are in `../README.md`,
under "Video v7". Use `PrismAI_v9_laughs.mp4` as the output name.
