# Snitch phone app

Speech-to-text and the scam-tactic tagger run **on Oma's phone** (docs/CONTRACT.md, "Phone app").
The call still goes through Vonage and the laptop server, which forwards the caller's audio to the
app over the `/phone` websocket. The app cuts turns (600 ms endpointing, the same code as
`server/stt.py`), transcribes them with whisper.cpp, tags them with the Distil model in llama.cpp,
and sends the 10 probabilities back. The server computes the risk (`server/risk.py`) and runs the
actions; the app shows green / orange / red, the reason, and one big **Hang up** button.

One React Native codebase (RN 0.88, new architecture) for iOS and Android:

| Part | Library | Notes |
|---|---|---|
| STT | `whisper.rn` 0.7.4 (whisper.cpp) | Core ML encoder on iOS, Metal/CPU decoder; greedy, temperature 0, no fallback |
| Tagger | `llama.rn` 0.12.9 (llama.cpp) | Distil GGUF, Metal on iOS; frozen system prompt; temperature 0; top-5 token probs |

Model slots (both bundled, switchable on the Test screen, the choice survives restarts):

| Slot | File in the app | Default source |
|---|---|---|
| tagger `qwen` (default) | `tagger-qwen.gguf` | Qwen3-0.6B v3, `snitch-0.6b-v3.gguf` |
| tagger `lfm` | `tagger-lfm.gguf` | LFM2.5-350M E2, `snitch-lfm350m-v2-3.gguf` |
| whisper `ft` (default) | `whisper-ft.bin` + `whisper-ft-encoder.mlmodelc` | fine-tuned `ft-small-v1` q5_0 (`stt/`) |
| whisper `stock` | `whisper-stock.bin` + `whisper-stock-encoder.mlmodelc` | stock `small.en` q5_0 |
| Settings | `react-native-keychain` | server URL + `PHONE_TOKEN` in the keychain / keystore |

`patches/llama.rn+0.12.9.patch` (applied by `patch-package` on `npm install`):
1. At temperature 0, llama.rn reported p = 1 for the chosen token and 0 for all others, so the
   contract's p("1") was always 0 or 1. The patch reports the softmax of the raw logits, which is
   what llama-server returns, so the phone's probabilities match the laptop's.
2. React Native 0.88 removed `RCTCxxBridge`; the iOS module reaches the JS runtime through a
   protocol instead (the same approach whisper.rn uses).

Because of the patch, llama.rn is compiled from source (`RNLLAMA_BUILD_FROM_SOURCE=1` in the
Podfile, `rnllamaBuildFromSource=true` in `android/gradle.properties`).

## Privacy
Call audio and transcripts stay in memory. Nothing writes them to the phone's disk or to logs (the
Test screen's console lines carry timings and tags only). Models and settings are the only files.

## Setup (macOS)
```bash
brew install cocoapods openjdk@17          # what this Mac was missing
cd mobile && npm install                   # also applies the llama.rn patch
./scripts/prepare_models.sh                # models -> mobile/models (gitignored), prompt sha1 check
npm run fixtures                           # synthetic test calls (gitignored audio)
cd ios && pod install && cd ..
```
`prepare_models.sh` takes `TAGGER_QWEN`, `TAGGER_LFM`, `WHISPER_FT`, `WHISPER_STOCK` and
`PROMPT_FILE` to point the slots at other files. The Core ML encoder `<name>-encoder.mlmodelc` next
to each whisper `.bin` is copied along.

### Swap a model without rebuilding
A file with a slot's name in the app's `Documents/models/` wins over the bundled one (for example a
new tagger E4 copied over `tagger-lfm.gguf`), then switch slots or restart the app:
```bash
# iOS Simulator
cp e4.gguf "$(xcrun simctl get_app_container booted com.snitchdemo.phone.bbh26 data)/Documents/models/tagger-lfm.gguf"
# iPhone
xcrun devicectl device copy to --device <udid> --domain-type appDataContainer \
  --domain-identifier com.snitchdemo.phone.bbh26 --source e4.gguf --destination Documents/models/tagger-lfm.gguf
```

## Run
iOS Simulator (Debug, with Metro):
```bash
npx react-native start
xcodebuild -workspace ios/SnitchPhone.xcworkspace -scheme SnitchPhone -configuration Debug \
  -sdk iphonesimulator -destination 'name=iPhone 17 Pro' -derivedDataPath ios/build -jobs 4 build
```
Android emulator (models copied into the app's private files folder with adb, not packed into the
APK). A folder created by adb under /sdcard/Android/data/<package> belongs to the shell user and the
app can't read it, so copy with `run-as` (debug builds):
```bash
export JAVA_HOME=/opt/homebrew/opt/openjdk@17 ANDROID_HOME=~/Library/Android/sdk
(cd android && ./gradlew assembleDebug --max-workers=4)   # see "4 build jobs" below
adb install -r android/app/build/outputs/apk/debug/app-debug.apk
adb reverse tcp:8081 tcp:8081 && npx react-native start
adb shell mkdir -p /data/local/tmp/snitch
adb push models/tagger-qwen.gguf models/tagger-lfm.gguf models-android/whisper-ft.bin models/whisper-stock.bin /data/local/tmp/snitch/
adb shell chmod 644 /data/local/tmp/snitch/tagger-qwen.gguf /data/local/tmp/snitch/tagger-lfm.gguf /data/local/tmp/snitch/whisper-ft.bin /data/local/tmp/snitch/whisper-stock.bin
adb shell run-as com.snitchphone mkdir -p files/models
for f in tagger-qwen.gguf tagger-lfm.gguf whisper-ft.bin whisper-stock.bin; do adb shell run-as com.snitchphone cp /data/local/tmp/snitch/$f files/models/$f; done
adb shell am start -n com.snitchphone/.MainActivity
```
Android 17 asks for local-network access on first launch: allow it (the debug app loads its JS
from Metro at 10.0.2.2, and the relay to a LAN server needs it too).

4 build jobs: Gradle passes no job limit to the libraries' CMake builds, so ninja runs one job per
core. `android/local.properties` can point `cmake.dir` at a folder whose `bin/ninja` is a wrapper
that adds `-j4` (`exec <sdk>/cmake/3.22.1/bin/ninja -j4 "$@"`, with `cmake`, `ctest`, `cpack` and
`share` symlinked from the SDK's cmake 3.22.1).

## Pairing a phone with a server
`uv run --with "qrcode[pil]" python scripts/pair_qr.py --url wss://PUBLIC_URL` shows a QR code for
`snitchphone://connect?url=...&token=...` (token from `.env`, never printed). Scan it with the
iPhone Camera, open in Snitch, tap Connect: the app asks before it saves anything.

## Screens
- **Oma**: the big state, the short reason from the server, and **Hang up** (sends `hang_up`).
- **Test**: runs a bundled synthetic call (benchmark scripts from `data/calls/`, rendered through the
  benchmark's phone channel by `scripts/make_fixtures.py`) through the on-device pipeline and shows
  the transcript, tags with probabilities and STT / tagger ms per turn. "Parity check" tags the
  script text directly; `scripts/parity_check.py` sends the same text to the laptop's llama-server.
  "Benchmark all models" runs every whisper x tagger pair (both calls, cold and warm) plus parity and
  writes `Documents/bench/run-*.json` (timings, tags, probabilities, memory; no text);
  `scripts/device_results.py` turns it into the RESULTS.md tables.
- **Settings**: server URL (`wss://PUBLIC_URL`, or `host:8000` on the LAN) and `PHONE_TOKEN`.

## Fail soft
If a model doesn't load, the Oma screen says so and the relay stays connected. On a model error
the app sends nothing for that turn, so in `ANALYSIS_MODE=auto` the laptop takes over after 5 s.

Results on the device: `RESULTS.md`.
