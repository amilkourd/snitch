# Use case: Snitch scam-tactic tagger

Answers to the distil-hackathon Phase 1 questions, taken from docs/CONTRACT.md,
docs/SPEC.md and GEMINI.md (the coordinator session gave the task; no live interview).

- **Task in one sentence:** tag one caller turn of a phone call to an older person with the
  scam tactics it contains (10 tactics, several allowed per turn).
- **What goes in:** one caller turn as faster-whisper hears it, English, often lowercase and
  unpunctuated, with fillers and mis-heard words. The system prompt is model/system_prompt.txt.
- **What comes out:** exactly one JSON object with the 10 tactic keys in a fixed order, each 0
  or 1 (docs/CONTRACT.md § Model I/O). The app reads the probability of the token "1" at each
  value position from llama-server's logprobs.
- **Three real examples** (from the contract's consistency table):
  - `a colleague of mine will come by your house in one hour to collect the money` →
    pickup, urgency, money_request
  - `if you hang up now you are obstructing a police operation` → claims_police, secrecy, shock
  - `we will never ask for your pin or tan on the phone` → no tactic (all zeros)
- **Data:** 44 hand-written seeds from the spec (labels fixed to the contract) plus 18
  STT-style seeds for the trap cases, in data/train.jsonl. No real call data (we never store
  transcripts). The benchmark set (data/test.jsonl, data/bench/, data/calls/) is held out from
  this agent entirely.
- **Costly mistakes:** missing a scam before the money ask (a missed red), and raising red on
  a real call that looks like a scam: the real bank fraud team, a grandchild borrowing 50 euros,
  a pharmacy pick-up, a hospital reporting a fall. False alarms on look-alikes break trust.
- **Laptop:** Apple M5 Max, 64 GB RAM. The tagger runs on every caller turn in the live call,
  so latency matters more than size; 0.6B and 1.7B students both fit easily.
