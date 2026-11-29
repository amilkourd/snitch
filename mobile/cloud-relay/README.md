# Snitch call hub on Cloudflare

No laptop in the call path. A Cloudflare Worker with one Durable Object sits between Vonage and the
phone app:

```
caller ─▶ Vonage ─(webhooks /answer, /event)─▶ Worker + Durable Object ◀─(wss /phone)─ phone app
                 ─(wss /audio, caller PCM)──▶        │                     (STT + tagger on the phone)
                 ◀─(REST: ring Oma, talk, SMS, hang up)┘
```

The phone app does all the speech-to-text and tagging. The hub only:
- answers Vonage (`/answer` NCCO, `/event`), rings Oma, and opens the audio websocket leg;
- forwards the caller's audio from `/audio` to the app's `/phone` socket, frame by frame (never stored);
- turns the app's 10 probabilities into risk (`src/risk.ts`, a line-by-line port of `server/risk.py`);
- runs the actions: the warning into Oma's leg, the OTP SMS and code check, and the hang-up.

This is the laptop server's phone mode (`server/calls.py` with `ANALYSIS_MODE=phone`), ported to
TypeScript because the account is on the free Workers plan (no Containers). Same `/phone` protocol
as `server/phone.py`. `test/risk.test.ts` checks the risk port against fixtures produced by the
Python original (1,949 steps, identical); `test/otp.test.ts` does the same for the code reader.

Not ported: the laptop fallback (there is no laptop STT here; without a phone app connected a call is
unprotected and the UI says so), local `say` TTS (warnings go through Vonage talk, and in sim calls
to the UI and the app only), ClickHouse logging, Verify v2 (OTP uses the Messages API SMS).

## Deploy
```bash
cd mobile/cloud-relay && npm install
npx wrangler deploy                       # https://snitch-relay.<account>.workers.dev
npx wrangler secret put PHONE_TOKEN       # the phone app's token (pair with ../scripts/pair_qr.py)
npx wrangler secret put UI_TOKEN          # /ui, /sim/*, /calls/{id}/hangup
# real calls:
npx wrangler secret put VONAGE_APPLICATION_ID
npx wrangler secret put VONAGE_PRIVATE_KEY  < private.key
npx wrangler secret put VONAGE_NUMBER
npx wrangler secret put OMA_NUMBER
npx wrangler secret put RELATIVES         # {"Lukas": "+49...", ...}
npx wrangler secret put VONAGE_SIGNATURE_SECRET   # optional: verify signed webhooks
```
Then set the Vonage application's answer URL to `https://<worker>/answer` and its event URL to
`https://<worker>/event`. `GET /status` shows what is configured (no secrets).

## Test without a phone call
`ENABLE_SIM=1` (wrangler.jsonc) enables `/sim/call`, guarded by `UI_TOKEN`. `test/sim_call.py` plays
Vonage: it opens a sim call, streams a fixture WAV to `/audio` in real time, and prints the hub's
decisions from `/ui` (tags and levels, no transcript text):
```bash
uv run --with websockets python mobile/cloud-relay/test/sim_call.py \
  --base https://snitch-relay.<account>.workers.dev --ui-token-file <file> --wav mobile/fixtures/scam_police_bail.wav
```
Locally: `npx wrangler dev` with `PHONE_TOKEN` and `UI_TOKEN` in `.dev.vars` (gitignored).
