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
npx wrangler secret put VONAGE_SIGNATURE_SECRET   # the account's signature secret (required, see below)
npx wrangler secret put VONAGE_API_KEY            # optional: the webhook JWT's api_key must match
```
Then set the Vonage application's answer URL to `https://<worker>/answer` and its event URL to
`https://<worker>/event`, and turn on **Use signed webhooks** (Voice capability, advanced; on by
default for new applications). `GET /status` with `Authorization: Bearer <UI_TOKEN>` shows what is
configured (no secrets): `set` lists the config names the running hub sees. A running Durable
Object keeps its old config after `wrangler secret` changes (even across a redeploy of the same
code), so check `set` and redeploy with a code change if a new name is missing.

From the repo root, `mobile/scripts/cloud_secrets.py` uploads the Vonage values from `.env` and a
random `WEBHOOK_KEY` (kept in `.webhook-key`, gitignored), and `mobile/scripts/vonage_webhooks.py
point|restore|show` switches the application's answer/event URLs to the Worker and back.

## Security
- **Webhooks fail closed.** `/answer` and `/event` need Vonage's signed JWT (HS256 with
  `VONAGE_SIGNATURE_SECRET`, `iss` "Vonage", `iat` within 10 minutes, `application_id` equal to
  `VONAGE_APPLICATION_ID` when present, `api_key` equal to `VONAGE_API_KEY` when set). Fallback when
  signed webhooks can't be used: `WEBHOOK_KEY` as a secret and `?key=<it>` on both URLs (the hub adds
  it to the event URLs of the legs it creates). With neither set, every webhook gets 401, so nobody
  can start a call, and so nobody can make the hub ring Oma.
- **Outbound calls and SMS** happen only after a verified `/answer` (ring `OMA_NUMBER`, open the audio
  leg to this hub), and the OTP SMS goes only to `RELATIVES`, after a turn from the authenticated
  phone app on such a call. Sim calls (`ENABLE_SIM=1`, `UI_TOKEN`) never call or text anyone.
- **Tokens:** `/audio` accepts only the per-call random token the hub put in the websocket leg's URL,
  for a live call. `/phone` takes `PHONE_TOKEN` (Authorization header or a first `auth` message,
  never in the URL). `/ui`, `/status`, `/sim/*` and `/calls/{id}/hangup` take `UI_TOKEN`.
- **No call data kept.** There is no Durable Object storage. Audio is forwarded frame by frame and
  turn text lives in memory for the current call only (cleared when it ends). Logs carry call ids,
  leg ids, statuses, tags and levels. Cloudflare's request logs include the `/audio` URL with its
  per-call token, which is useless once the call has ended.
- **Not protected, said out loud.** When no phone app is connected, or it drops out mid-call (a
  closed socket, or no ping for 30 s), `/ui` gets `{"type":"call","status":"unprotected","detail":
  "Not protected: phone disconnected"}` (or "no phone app connected") and an `analyser` event with
  the same reason. When the app is back, it gets `call_start` for the running call plus the level so
  far, and `/ui` gets `status: "protected"`. The app shows "Not protected" itself whenever its link
  to the hub is down.

## Test without a phone call
`ENABLE_SIM=1` (wrangler.jsonc) enables `/sim/call`, guarded by `UI_TOKEN`. `test/sim_call.py` plays
Vonage: it opens a sim call, streams a fixture WAV to `/audio` in real time, and prints the hub's
decisions from `/ui` (tags and levels, no transcript text):
```bash
uv run --with websockets python mobile/cloud-relay/test/sim_call.py \
  --base https://snitch-relay.<account>.workers.dev --ui-token-file <file> --wav mobile/fixtures/scam_police_bail.wav
```
Locally: `npx wrangler dev` with `PHONE_TOKEN` and `UI_TOKEN` in `.dev.vars` (gitignored).
`npx vitest run` checks the risk port, the code reader and the webhook verifier.
