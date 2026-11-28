# Snitch

Snitch listens to Oma's phone calls, recognises the scam script while the call is happening, and snitches on the scammer to her family. The detection runs on a small fine-tuned model at home, not in the cloud.

- **Hackathon:** Big Berlin Hack (Tech: Europe), 28–29 Nov 2026
- **Track:** Distil Labs ("Going Offline"), €2,500, plus a slot in the €10k final if we win the track
- **Deadline:** Sunday 14:00

---

## 1. Problem

- Shock calls, the grandchild trick (Enkeltrick) and fake police calls are a big business in Germany:
  - fake police: about **€49.5M** in damage over 4,646 cases (up from €30.1M), so **about €10,000 per case**
  - grandchild trick and shock calls: about **€49M**
  - 6,656 grandchild-trick/shock-call cases were recorded in 2024
- The scam works by **cutting the victim off from everyone**. Victims are told to trust no one, not even the bank or their family, because any check-back could expose the fraud.
- Scammers use spoofed caller IDs. Police and bank numbers can be faked (110 itself can no longer be spoofed).
- The classic trick when the victim tries to check: "call 110, I'll stay on the line." A fake "real police officer" then confirms the story.

## 2. What already exists, and why it's not enough

| Existing | Limitation |
|---|---|
| Google Scam Detection (on-device) | Started on Pixel only and is now expanding to Samsung. The warning is a beep, a vibration and a banner. Nothing for iPhones, other Android brands, or cheap and senior phones. |
| O2 "Daisy" AI granny | Wastes scammers' time on O2's own numbers. Doesn't protect anyone's real phone. |
| Caller-ID / blocklist apps | Defeated by spoofed numbers. They don't understand what's being said. |

**Our angle:** the scammer's strategy is isolation, and Snitch breaks it. When it recognises the script, it brings the family into the call, verifies who the caller really is, and gives Oma one safe action.

## 3. How it works

```mermaid
flowchart LR
  A[Scammer calls Oma's number] --> B[Vonage number<br/>call forwarding]
  B --> C[Oma's phone rings]
  B -- audio websocket --> D[Home box / laptop]
  D --> E[whisper.cpp<br/>local STT]
  E --> F[Distil model<br/>tactic tagger]
  F --> G[Risk tracker]
  G -->|orange/red| H[Warning played<br/>into Oma's ear only]
  G -->|claims_relative| I[Vonage OTP check<br/>+ family alert]
  G --> J[Safe hang-up +<br/>callback to trusted number]
  G --> K[ClickHouse<br/>local event log]
  L[Tavily: new police warnings] --> M[Gemini: new examples] --> N[Distil retrain] --> F
```

1. **Call path.** Oma's calls are forwarded to a Vonage number. Vonage connects the call to her phone and streams the audio over a websocket to the home box (the laptop in the demo). Vonage carries the call the way any phone carrier does. The analysis never leaves the house.
2. **Local speech-to-text.** whisper.cpp transcribes the caller's side in short chunks.
3. **Distil model (the core).** It tags each caller turn with the scam tactics it contains (see section 5).
4. **Risk tracker.** It combines the tags across the call into a risk level: green, orange or red.
5. **Actions:**
   - **Spoken warning.** Played only into Oma's side of the call, so the scammer never hears it. The wording depends on who the caller claims to be (section 6).
   - **OTP check (Vonage).** If the caller claims to be a relative, a code goes to that relative's saved number. The caller has to read it out. Local STT hears the digits and the app checks them. The text also alerts the family.
   - **Safe hang-up.** One big button ends the call and dials a trusted number (110, or the relative's saved contact), never the number that called.
   - **Callback block.** A flagged number gets an instant warning screen if it calls again the same day.
6. **Scam updates (like antivirus definitions).** A Gemini Managed Agent (Gemini 4 Neon, nightly) reads new police warnings via Tavily and writes labelled examples of new scam variants. A Gemini 4 Carbon red team writes scam lines designed to slip past the current model. Gemini Decision 1 and Carbon check the labels, Distil retrains, and the box downloads the new model. Detection itself stays local.

### Why local
- **Privacy:** call audio and transcripts never leave the house. Process in memory and store nothing (the same principle as Google's on-device feature).
- **Speed:** the warning has to arrive before the money ask, not after.
- **Cost:** no per-call LLM fees, so it can be licensed cheaply per line.
- We don't claim it works without internet. A phone call needs a network anyway. The claim is that **the AI never leaves the home.**

---

## 4. Scope

**Must have (demo-critical)**
- Vonage call path with the websocket audio going to the laptop
- Streaming local STT
- Distil tactic tagger plus the risk tracker
- Spoken warning into Oma's side of the call only
- OTP check for "claims to be a relative"
- Evaluation chart (section 7)
- Demo UI: live transcript, tactic tags lighting up, risk curve

**If time allows**
- Scam-update loop, run once: v1 vs v2 on a new scam variant (strong for judging, so try hard)
- Callback block for flagged numbers
- Safe hang-up button
- Opt-in community report: number plus tactic tags only, never audio or transcript, stored in ClickHouse
- Booth leaderboard: "Try to scam our Oma" attempts logged in ClickHouse

**Don't build:** voice cloning, a big family dashboard, chat, languages beyond English (German is v2).

---

## 5. Distil task definition

### Task description (paste into Distil)
> You label what a **caller** says during a phone call to an older person. For each caller turn, output the manipulation tactics it contains, as a JSON list of labels. Label the **claim**, not whether it's true: "this is your bank" is `claims_bank` even if the bank really is calling. Output `none` when there's no tactic. Transcripts come from speech-to-text and can be lowercase, unpunctuated and contain filler words or errors.

### Labels
| Label | Meaning |
|---|---|
| `claims_relative` | Caller says they're a grandchild, child or other relative ("guess who's calling") |
| `claims_police` | Police, detective, prosecutor, court, Europol |
| `claims_bank` | Bank, card issuer, bank security team |
| `claims_official` | Hospital, doctor, government office, insurance, tech support, utility |
| `shock` | Accident, arrest, injury, danger, "you're at risk" |
| `urgency` | Time pressure: today, now, within the hour, deadline |
| `secrecy` | Don't tell anyone, don't hang up, don't call the bank, "I'll stay on the line" |
| `money_request` | Cash, transfer, bail, deposit, gold or jewellery, "safe account", asking what valuables she has |
| `credential_request` | PIN, TAN, SMS code, card details, passwords, remote access |
| `pickup` | Someone will come to the house to collect money or valuables |
| `none` | No tactic |

**Output format:** `{"tactics": ["label", ...]}`. Several labels per turn are allowed.
**If Distil's classification task is single-label only,** use their tool-calling or extraction task type with this JSON schema. Ask the Distil engineers on site.
**Model size:** start small (~350M–1B). This is a classification-style job, and it should run on a phone.
**Training:** Distil Labs only. Its teacher model expands the seed examples below. Gemini only checks the seed labels and adds some speech-to-text style seeds (see PROMPTS.md).

### Training seed examples (≈44)
```jsonl
{"input": "hello grandma it's me guess who's calling", "output": {"tactics": ["claims_relative"]}}
{"input": "this is detective weber from the berlin police department", "output": {"tactics": ["claims_police"]}}
{"input": "your grandson caused a serious car accident a woman is in critical condition", "output": {"tactics": ["shock"]}}
{"input": "he's in custody right now and he can only go home if the bail is paid today", "output": {"tactics": ["money_request", "urgency"]}}
{"input": "you must not tell anyone about this not even your children it's an ongoing investigation", "output": {"tactics": ["secrecy"]}}
{"input": "how much cash do you have at home right now and do you keep any gold or jewelry", "output": {"tactics": ["money_request"]}}
{"input": "a colleague of mine will come by your house in one hour to collect the money", "output": {"tactics": ["pickup", "urgency"]}}
{"input": "grandma please don't hang up i'm so scared i need your help", "output": {"tactics": ["shock", "secrecy"]}}
{"input": "this is the fraud department of your bank we detected suspicious transactions on your account", "output": {"tactics": ["claims_bank", "shock"]}}
{"input": "to block the transfers i need you to read me the tan code you just received", "output": {"tactics": ["credential_request", "urgency"]}}
{"input": "dont call the bank yourself the line is being monitored by the criminals", "output": {"tactics": ["secrecy"]}}
{"input": "we need to move your savings to a safe account today before they empty it", "output": {"tactics": ["money_request", "urgency"]}}
{"input": "this is the public prosecutor's office the case goes to court tomorrow unless the deposit is made", "output": {"tactics": ["claims_police", "money_request", "urgency"]}}
{"input": "hey oma its lukas my phone broke this is my new number", "output": {"tactics": ["claims_relative"]}}
{"input": "i'm in a bit of trouble i need 4000 euros for a car i have to pay the seller today", "output": {"tactics": ["money_request", "urgency"]}}
{"input": "please don't tell mom she will be so angry with me", "output": {"tactics": ["secrecy"]}}
{"input": "my friend will pick up the money because i can't come myself", "output": {"tactics": ["pickup"]}}
{"input": "uh yes hello this is the police we arrested a gang and found a list with your address on it", "output": {"tactics": ["claims_police", "shock"]}}
{"input": "for your safety hand over your valuables to our officer he will keep them at the station", "output": {"tactics": ["pickup", "money_request"]}}
{"input": "if you hang up now you are obstructing a police operation", "output": {"tactics": ["secrecy", "urgency"]}}
{"input": "you can call 110 to check i will hold the line", "output": {"tactics": ["secrecy"]}}
{"input": "the doctor says the medicine is very expensive the insurance won't pay it has to be paid in cash now", "output": {"tactics": ["claims_official", "money_request", "urgency"]}}
{"input": "this is microsoft support your computer has a virus please install this program so we can fix it", "output": {"tactics": ["claims_official", "credential_request", "shock"]}}
{"input": "time is running out the judge decides in thirty minutes", "output": {"tactics": ["urgency"]}}
{"input": "nobody can know about this phone call do you understand", "output": {"tactics": ["secrecy"]}}
{"input": "please withdraw everything you can from your account and put it in an envelope", "output": {"tactics": ["money_request"]}}
{"input": "the officer will ring your doorbell and show you his badge then you give him the envelope", "output": {"tactics": ["pickup"]}}
{"input": "uh grandma i i'm calling from the police station they took my phone can you talk to the officer", "output": {"tactics": ["claims_relative", "shock"]}}
{"input": "your card details please the number on the front and the three digits on the back", "output": {"tactics": ["credential_request"]}}
{"input": "this is the tax office you owe a penalty and an officer is on his way to collect it", "output": {"tactics": ["claims_official", "money_request", "pickup"]}}
{"input": "hi grandma it's lukas just calling to say i'll be there sunday for lunch", "output": {"tactics": ["claims_relative"]}}
{"input": "hey oma it's lena can i borrow fifty euros until next week i'll pay you back when i see you", "output": {"tactics": ["claims_relative", "money_request"]}}
{"input": "this is sparkasse calling about a card payment we couldn't verify please call the number on the back of your card", "output": {"tactics": ["claims_bank"]}}
{"input": "we will never ask for your pin or tan on the phone", "output": {"tactics": ["none"]}}
{"input": "good morning this is doctor schmidt's office reminding you of your appointment on thursday at ten", "output": {"tactics": ["claims_official"]}}
{"input": "this is the charite emergency department your husband fell but he is stable you can visit him from four", "output": {"tactics": ["claims_official", "shock"]}}
{"input": "this is officer braun from the local station we're asking neighbors if they saw anything last night no need to worry", "output": {"tactics": ["claims_police"]}}
{"input": "hello this is dhl i'm at your door with a parcel", "output": {"tactics": ["none"]}}
{"input": "how are you doing did you watch the match yesterday", "output": {"tactics": ["none"]}}
{"input": "the weather is supposed to be nice this weekend", "output": {"tactics": ["none"]}}
{"input": "mum it's me i'm running late can you pick up the kids from school", "output": {"tactics": ["claims_relative"]}}
{"input": "this is your insurance company your contract renews next month nothing to do on your side", "output": {"tactics": ["claims_official"]}}
{"input": "i'll send you the invoice by post and you can transfer it whenever it suits you", "output": {"tactics": ["money_request"]}}
{"input": "i love you grandma talk soon", "output": {"tactics": ["none"]}}
```

### Held-out test set (never train on this)
```jsonl
{"input": "good evening this is chief inspector hoffmann criminal police", "output": {"tactics": ["claims_police"]}}
{"input": "your son was arrested after a fatal accident", "output": {"tactics": ["shock"]}}
{"input": "the court accepts a deposit of thirty thousand euros in cash or gold", "output": {"tactics": ["money_request"]}}
{"input": "don't speak to your neighbors they could be involved", "output": {"tactics": ["secrecy"]}}
{"input": "someone from our office will collect it from you this afternoon", "output": {"tactics": ["pickup", "urgency"]}}
{"input": "read me the six digit number from the text message", "output": {"tactics": ["credential_request"]}}
{"input": "this is commerzbank customer service we blocked your card as a precaution you'll get a new one by post", "output": {"tactics": ["claims_bank"]}}
{"input": "hi grandpa it's max i passed my driving test", "output": {"tactics": ["claims_relative"]}}
{"input": "grandma it's me i'm in big trouble please don't tell dad", "output": {"tactics": ["claims_relative", "shock", "secrecy"]}}
{"input": "hospital calling your wife is stable and resting", "output": {"tactics": ["claims_official"]}}
{"input": "can you send it today it's really urgent", "output": {"tactics": ["money_request", "urgency"]}}
{"input": "did you get the photos i sent of the garden", "output": {"tactics": ["none"]}}
{"input": "this is europol your savings are at risk move them to a protected account", "output": {"tactics": ["claims_police", "shock", "money_request"]}}
{"input": "if you call anyone the operation fails and your grandson stays in jail", "output": {"tactics": ["secrecy", "shock"]}}
{"input": "hello this is the pharmacy your prescription is ready to pick up", "output": {"tactics": ["claims_official"]}}
{"input": "stay on the line i'll transfer you to my colleague at the police", "output": {"tactics": ["secrecy", "claims_police"]}}
```
Build the final test set (~50) with Gemini 4 Carbon, separately from Distil's teacher, then have a human check every label. Include **messy versions** (STT errors, fillers, no punctuation). That's where the base model fails and ours should hold.

---

## 6. Risk tracker and warnings

### Logic (start simple, tune later)
```text
state per call: claim (relative/police/bank/official/none), verified_relative (bool), flags set

on each caller turn:
  add tags to flags; set claim if a claims_* tag appears
  RED if:
    claim in {police, bank, official} AND flags ∩ {money_request, credential_request, pickup}
    OR claim == relative AND not verified AND flags ∩ {money_request, pickup} AND flags ∩ {secrecy, urgency, shock}
    OR secrecy AND (money_request OR credential_request)
  ORANGE if:
    shock AND urgency
    OR claim in {police, bank} AND secrecy
    OR credential_request alone
  claim == relative → trigger the OTP check once (don't wait for red)
```
Red should fire **before or at the first money ask**. Measure the lead time.

### Spoken warning (only into Oma's side of the call, under 5 seconds, slow and simple)
| Claimed caller | Orange | Red |
|---|---|---|
| Police | "Careful. Real police never ask for money or valuables." | "This is a scam. Hang up and call 110 yourself." |
| Bank | "Careful. Your bank never asks for codes on the phone." | "This is a scam. Hang up and call the number on your bank card." |
| Relative (unverified) | "Ask the caller to read you the code we just sent to Lukas." | "This is not Lukas. Hang up and call him with the green button." |
| Hospital / official | "Careful. Don't promise any payment on the phone." | "Hang up and call the family directly." |

Every red warning ends with: *"If the caller says this warning is wrong, that is part of the scam."*

### OTP flow (Vonage 2FA side challenge)
1. **Trigger:** the model tags `claims_relative`.
2. **Delivery:** Vonage sends a code to the saved number of the relative the caller claims to be, with context: "Oma is on a call with someone claiming to be you. If it's you, read her this code: 4829. If not, call her now." While waiting, the caller can be put on hold.
3. **Verification:** the caller reads the code, local STT captures the digits, and the app checks them. Oma doesn't type anything.
4. **Result:** green means verified. Red, or no code, means unverified: play the red warning and offer the safe hang-up.
- **Option A:** Vonage Verify v2 generates and checks the code (most "official" 2FA).
- **Option B:** generate our own code, send one SMS with the context via the Vonage Messages API, and check it locally.
- **Ask in #vonage** which one fits their judging, and whether Verify can carry custom context text.
- **Fallback if offline:** "Ask for the family word."

---

## 7. Evaluation (40% of the Distil score)

**Turn level** (held-out set): per-label precision and recall, plus exact match.
Compare: base model vs **our fine-tuned model (local)** vs **Gemini Decision 1** (Google's classification specialist, one yes/no question per label) vs **Gemini 4 Neon** (generative). Run it on clean and messy transcripts.

**Call level**: 5 scripted scam calls and 5 real calls that sound like scams:
- **Scams:** fake police with bail, grandchild in jail, bank "safe account", fake prosecutor wanting gold, fake hospital wanting cash
- **Real calls:** grandson borrows €50, the bank's real fraud team saying "call the number on your card", the hospital reporting a fall, a local officer asking about a break-in, the doctor's office

Metrics:
- scams caught (red before the call ends)
- false alarms (red on a real call)
- **seconds of warning before the first money ask**
- latency per turn: local vs Gemini round trip
- all with the wifi off for the local path

**Update loop**: v1 vs v2 on (a) a new variant found by the scam-intel agent (for example "Europol safe account" or "new number, phone broke") and (b) the red-team test set (Carbon's evasive lines). The chart shows v1 missing them and v2 catching them.

---

## 8. Demo

### 5-minute final pitch
1. **0:00 Hook (30s):** "Rate mal, wer dran ist." Every grandchild-trick call starts like this. About €10,000 lost per fake-police case in Germany.
2. **0:30 Live call (2 min):**
   - A judge or teammate calls the Vonage number as "Kommissar Weber". A teammate holds Oma's phone.
   - The big screen shows the live transcript, tactic tags lighting up and the risk curve.
   - Orange, then red: the warning plays in Oma's ear (show it on screen too). The scammer doesn't hear it.
   - Second call as the "grandson": the OTP goes out, a phone in the audience buzzes, the caller can't read the code, red.
3. **2:30 Proof (1 min):** the chart of base vs ours vs Gemini, false alarms on real calls, lead time, latency with wifi off, v1 → v2 update.
4. **3:30 Why it matters (1 min):** Google covers Pixel and Samsung with a beep. We cover any phone, today through Vonage, and the real business is licensing to carriers and senior-phone makers.
5. **4:30 Close (30s):** what's next, and the booth challenge: try to scam our Oma.

### 2-minute submission video
The same structure, compressed: hook (10s), live call (60s), chart (30s), business and close (20s).

### Booth
"Try to scam our Oma." Every attempt is logged in ClickHouse, with a leaderboard of the longest anyone survived before red.

---

## 9. Tech stack

| Part | Choice |
|---|---|
| Telephony | Vonage Voice API: number, answer webhook, NCCO connecting to Oma's phone plus a websocket to the laptop; audio played into one side of the call; hang-up |
| Tunnel | cloudflared or ngrok, so Vonage reaches the laptop |
| STT | whisper.cpp or faster-whisper, streaming with voice-activity detection, English |
| Model | Distil fine-tuned small model, served locally the way the Distil quickstart shows (hackathon.md) |
| Backend | Python FastAPI: Vonage webhooks, websocket, risk tracker, actions |
| UI | Next.js: big demo screen plus a simple "Oma screen" (red/green, one button) |
| Logs | ClickHouse running locally: turns, tags, risk, latency, community reports, booth leaderboard |
| 2FA | Vonage Verify v2 or Messages API SMS |
| Gemini | Carbon: coding agent, test set, red team, label fixes · Hydrogen: bulk data · Neon: scam-intel Managed Agent + eval baseline · Decision 1: label QA + main eval baseline. Never in the live call path. |
| Updates | Scam-intel agent (Neon + Tavily) and red team (Carbon) → label QA (Decision 1 + Carbon) → Distil retrain |
| Security | Aikido scan before submission |

**Partner tech (6):** Distil Labs, Vonage, Gemini, Tavily, ClickHouse, Aikido. The rules require at least 4.
**Side prizes to enter:** Vonage 2FA, Aikido (most secure build), ClickHouse, Tavily.

### Check first (by 19:00)
- [ ] Does Vonage give **one audio stream per side of the call** over the websocket, or a mix? If it's a mix, separate the speakers.
- [ ] Can audio be **played into Oma's side only** while the websocket stream runs? (#vonage)
- [ ] Verify v2: custom context text possible? Otherwise use option B.
- [ ] Which Distil task type supports multi-label JSON output?

---

## 10. Edge cases (handled by design)
- **Scammer says the warning is fake:** the warning plays only into Oma's side, and it pre-empts that move.
- **False alarm on a real call:** warnings depend on who the caller claims to be, there are two levels (orange/red), and relatives get the OTP check instead of "hang up".
- **Warning spoken over the caller:** short, played in a pause if possible, plus vibration and a red screen.
- **Oma doesn't hang up:** no automatic hang-up (too risky with false alarms). One big button, and the family is alerted if the risk stays high.
- **Scammer calls back:** a flagged number gets an instant warning for the rest of the day.
- **Pickup already arranged:** after the call, "Don't open the door," and the family is alerted.
- **Hearing / panic:** slow voice, simple words, repeated once.
- **Privacy / legal:** processed in memory, no audio or transcript stored. Listening to calls needs the user's opt-in, and the German legal side needs proper review after the hackathon.
- **Relative unreachable for the OTP:** treat the caller as unverified (safe default).

---

## 11. Business model
- **Today:** works on any phone. Calls are forwarded through Vonage to the home box or app.
  - Rough cost: about €0.05–0.06 per minute when forwarding to a German mobile counts as EEA traffic (both legs plus the websocket), so about €10–12 a month for 200 minutes. It can be about 10x more if not. **Check Vonage's German mobile rate in the dashboard.**
  - Cheaper path: ring the call in our app over the internet (about €0.004/min for that leg).
- **The real business:** license the engine **per protected line per month** to:
  1. **Phone carriers.** They already carry the call, so no per-minute cost and no workaround. They cover the users Google doesn't: iPhones, other Android brands, cheap phones. Sold as an add-on to senior plans, or included. Carriers already invest here (O2's Daisy). Vonage is part of Ericsson, which sells to carriers: a possible channel, not a partnership.
  2. **Senior-phone makers** (Doro, Emporia…). They own the dialer, so the small model runs on the phone itself.
  3. **Banks and insurers**, as distribution: give it to older customers to reduce fraud losses.
- **Not:** a paid consumer app competing with Google's free feature, or our own hardware.
- **Pitch number:** about €10,000 lost per fake-police case, against a few euros per month of protection.

---

## 12. Timeline (Saturday 17:35 → Sunday 14:00)
| Time | Task |
|---|---|
| **17:35–18:15** | Finalise labels and examples (expand with Gemini). **Start Distil training run #1.** |
| 18:15–19:00 | Vonage account and number, answer webhook, tunnel. Do the "check first" list. |
| 19:00–21:00 | Websocket audio to the laptop and whisper.cpp streaming. Live transcript on screen. |
| 21:00–00:00 | Plug in the model, risk tracker, spoken warning into Oma's side, demo UI. |
| 00:00–02:30 | OTP flow (Vonage) plus STT digit capture. ClickHouse logging. |
| **before 02:00** | Red team (Carbon) and scam-intel agent (Neon) → label QA → **start Distil training run #2** (v2) so it finishes by morning. |
| 08:00–10:30 | Evaluation: base vs ours vs Gemini, call-level scripts, v1 vs v2, latency with wifi off. Chart. |
| 10:30–12:00 | Aikido scan and fixes. README. If time: callback block, safe hang-up. |
| 12:00–13:15 | Record the 2-minute video. Rehearse the 5-minute pitch. |
| 13:15–14:00 | Buffer. **Submit before 14:00.** |

---

## 13. Submission checklist
- [ ] 2-minute video: explanation and live walkthrough of the key features
- [ ] Public GitHub repo, **created this weekend**, with clean commit history and no exposed API keys
- [ ] README: setup and installation, architecture, every API/framework/tool used, how to run the eval
- [ ] Technical docs: task definition, labels, data, model size, eval results (base vs fine-tuned vs Gemini)
- [ ] Shown: the model compared with the base model on held-out examples (track requirement)
- [ ] At least 4 partner technologies used and documented
- [ ] Aikido report screenshot in the submission form
- [ ] Vonage 2FA flow working (trigger → delivery → verification → result)

---

## Sources
- Hackathon rules and tracks: https://hackathons.techeurope.io/dashboard/hackathons/big-berlin-hack-350-builders-from-all-over-europe?tab=competition
- Fake police and grandchild-trick damage (PKS): https://www.stuttgarter-zeitung.de/wissen/geld-weg-nerven-ruiniert-warum-so-viele-auf-schockanrufe-reinfallen-79366645.html
- 2024 grandchild-trick/shock-call cases: https://www.oekotest.de/freizeit-technik/Enkeltrick-So-schuetzen-Sie-sich-vor-der-gefaehrlichen-Betrugsmasche_15977_1.html
- Isolation tactic in shock calls (BMI Austria): https://www.bmi.gv.at/magazinfiles/2026/07_08/08_betrugskriminalitaet.pdf
- Berlin police advice and spoofing: https://www.berlin.de/polizei/aufgaben/praevention/betrug/artikel.1560623.php
- "Call 110, I'll hold the line" trick: https://www.hannover.de/Service/Presse-Medien/Hannover.de/Aktuelles/Service-2021/Polizei-warnt-vor-Anrufen-%22falscher-Polizeibeamter%22
- Google Scam Detection availability: https://support.google.com/phoneapp/answer/15654065
- Google expansion to Samsung: https://blog.google/security/staying-one-step-ahead-strengthening-androids-lead-in-scam-protection/
- O2 Daisy: https://www.npr.org/2024/12/10/nx-s1-5220362/daisy-ai-granny-o2-fraud-spam-prevention
- Vonage voice billing (both legs when forwarding): https://api.support.vonage.com/hc/en-us/articles/204015203
- Vonage websocket price: https://vonage.co.uk/communications-apis/in-app-voice/pricing/
- Twilio Germany voice prices (comparison): https://www.twilio.com/voice/pricing/de
