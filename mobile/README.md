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
| Tagger | `llama.rn` 0.12.9 (llama.cpp) | LFM2.5-350M GGUF, Metal on iOS; frozen system prompt; temperature 0; top-5 token probs |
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
`prepare_models.sh` takes `TAGGER_GGUF`, `WHISPER_BIN` and `PROMPT_FILE` to swap models. The Core
ML encoder `<name>-encoder.mlmodelc` next to `WHISPER_BIN` is copied along.

### Swap a model without rebuilding
A file in the app's `Documents/models/` (`tagger.gguf`, `whisper.bin`) wins over the bundled one:
```bash
# iOS Simulator
cp new.gguf "$(xcrun simctl get_app_container booted com.snitchdemo.phone.bbh26 data)/Documents/models/tagger.gguf"
# iPhone
xcrun devicectl device copy to --device <udid> --domain-type appDataContainer \
  --domain-identifier com.snitchdemo.phone.bbh26 --source new.gguf --destination Documents/models/tagger.gguf
```

## Run
iOS Simulator (Debug, with Metro):
```bash
npx react-native start
xcodebuild -workspace ios/SnitchPhone.xcworkspace -scheme SnitchPhone -configuration Debug \
  -sdk iphonesimulator -destination 'name=iPhone 17 Pro' -derivedDataPath ios/build -jobs 4 build
```
Android emulator (models pushed with adb, not packed into the APK):
```bash
export JAVA_HOME=/opt/homebrew/opt/openjdk@17 ANDROID_HOME=~/Library/Android/sdk
adb shell mkdir -p /sdcard/Android/data/com.snitchphone/files/models
adb push models/tagger.gguf models/whisper.bin /sdcard/Android/data/com.snitchphone/files/models/
npx react-native run-android
```

## Screens
- **Oma**: the big state, the short reason from the server, and **Hang up** (sends `hang_up`).
- **Test**: runs a bundled synthetic call (benchmark scripts from `data/calls/`, rendered through the
  benchmark's phone channel by `scripts/make_fixtures.py`) through the on-device pipeline and shows
  the transcript, tags with probabilities and STT / tagger ms per turn. "Parity check" tags the
  script text directly; `scripts/parity_check.py` sends the same text to the laptop's llama-server.
- **Settings**: server URL (`wss://PUBLIC_URL`, or `host:8000` on the LAN) and `PHONE_TOKEN`.

## Fail soft
If a model doesn't load, the Oma screen says so and the relay stays connected. On a model error
the app sends nothing for that turn, so in `ANALYSIS_MODE=auto` the laptop takes over after 5 s.

Results on the device: `RESULTS.md`.
