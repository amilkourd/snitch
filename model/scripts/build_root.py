"""Build a Distil root Dataset directory under model/dataset/<name>/.

The task description is model/system_prompt.txt verbatim. Train rows are data/train.jsonl
converted to Distil's question-answering format (user = caller turn, assistant = the
fixed-slot JSON string). The test split is copied from --test (a Distil test.jsonl) or empty.

    .venv/bin/python model/scripts/build_root.py r1 [--test model/dataset/test/test.jsonl]
"""
from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

import yaml

from seeds import LABELS, answer_json

ROOT = Path(__file__).resolve().parents[2]
MODEL = ROOT / "model"

JUDGE_INSTRUCTIONS = (
    "The answer is one JSON object with 10 tactic keys, each 0 or 1. Compare the prediction with "
    "the reference answer key by key. A key matches when the prediction has it with the same value "
    "as the reference. A missing key, a value other than 0 or 1, or a prediction that is not one "
    "JSON object counts as not matching. Ignore whitespace and key order. Output the number of "
    "matching keys divided by 10 as a number between 0 and 1 inside the score tag, for example "
    "<score>0.9</score>."
)

TRAIN_GENERATION_INSTRUCTIONS = (
    "Each example is one caller turn from a phone call to an older woman in Germany, in English, "
    "as a speech-to-text system hears it, and its answer. The input is only what the caller says in "
    "that one turn: no speaker label, no quotes, no reply from her, no narration; one to three "
    "sentences, 4 to 45 words. The caller never names a tactic and never says the call is a scam. "
    "Vary the people and details: German and English first names, family terms (grandma, oma, "
    "grandpa, opa, mum, auntie), German banks (Sparkasse, Volksbank, Deutsche Bank, Commerzbank, "
    "Postbank, ING), police ranks and offices, cities, amounts from 20 to 80,000 euros, times and "
    "weekdays. Use many different surnames and first names, not only the most common ones such as "
    "Weber, Schmidt, Schneider or Müller, and vary the opening words and the sentence structure "
    "from one example to the next. Scam turns come from every stage of a call: the opening, the frightening story, the "
    "pressure, the money or code request, arranging the handover. Real calls are harmless under the "
    "definitions: no codes, no pressure, at most a small family loan paid back later. The answer is "
    "the JSON object from the task description with every key in order, each value 0 or 1, decided "
    "by the definitions for this turn alone."
)

TRAIN_VALIDATION = (
    "Work out the value of each of the 10 tactics yourself from the definitions in the task "
    "description before you read the answer. Reject the example if any value in the answer differs "
    "from yours; if the answer is anything other than the JSON object with the 10 keys in the given "
    "order and values 0 or 1; if the input is not a single caller turn (it has a speaker label, "
    "quotes, the older person's reply or narration); or if the input names its own tactic or says "
    "the call is a scam."
)

TRAIN_MUTATORS = [
    {
        "name": "situation",
        "description": "who is calling and what this turn of the call does",
        "values": [
            "a turn from a fake police officer, detective or prosecutor who introduces themself or brings frightening news",
            "a turn from a fake police caller who tells her to keep the call secret or not to hang up",
            "a turn from a fake police caller who asks about her cash, gold or jewellery, or arranges for an officer or courier to collect them",
            "a turn from a fake grandchild or other relative opening the call: guess who, a new number, a broken phone",
            "a turn from a fake grandchild or other relative describing an emergency (accident, arrest, debt, hospital) and asking for money fast",
            "a turn from a fake grandchild or other relative who sends a friend, colleague or courier to collect the money",
            "a turn from a fake bank security caller who reports suspicious payments or asks for a PIN, TAN, SMS code or card details",
            "a turn from a fake bank caller who asks her to move her savings to a safe account or to hand over her bank card",
            "a turn from a fake official (tax office, court bailiff, hospital billing, tech support, utility) who demands a payment, a code or remote access",
            "a turn from a scam caller that uses only one or two tactics and says nothing about who is calling",
            "a turn from her real bank, card issuer or fraud team with a harmless message that asks for no code and no money",
            "a turn from a real grandchild or child who chats, plans a visit, or borrows a small sum to pay back later",
            "a turn from a real hospital, doctor, pharmacy, insurance or office with a harmless message, including bad news told calmly",
            "a turn from a real police officer, delivery driver, neighbour or service with a harmless message, including innocent pick-ups of parcels, prescriptions or children",
            "a turn of everyday small talk with no tactic at all",
            "a turn from a caller who warns her about scams or says they will never ask for codes or money",
        ],
        "target_distribution": [3, 2, 3, 2, 3, 2, 3, 2, 3, 3, 2, 2, 2, 2, 2, 1],
    },
    {
        "name": "transcript_style",
        "description": "how clean the speech-to-text transcript is",
        "values": [
            "written cleanly, with normal capitals and punctuation",
            "written as speech-to-text output: all lowercase, no punctuation, with a filler word or two (uh, um, so, like, you know)",
            "written as noisy speech-to-text output: all lowercase, no punctuation, fillers, a repeated or cut-off word, and one or two mis-heard words (for example pollice for police, sparkassen for sparkasse, ten code for tan code)",
            # the live path: whisper output, lowercased, keeps its punctuation and digits
            "written as whisper speech-to-text output made lowercase: commas, full stops and question marks kept, and any amount, phone number or time written in digits the way whisper writes them (a euro sign, a clock time), maybe one filler or mis-heard word",
        ],
        "target_distribution": [1, 1, 2, 3],
    },
    {
        "name": "length",
        "description": "how long the caller turn is",
        "values": [
            "short: one fragment of 3 to 10 words, as speech-to-text cuts a turn",
            "medium: one or two sentences, 11 to 25 words",
            "long: two or three sentences, 26 to 45 words",
        ],
        "target_distribution": [2, 3, 2],
    },
    {
        # Smoke-3 reused a handful of names and places; this spreads them without touching labels.
        "name": "details",
        "description": "names and places to use if the turn mentions any",
        "values": [
            "if the turn names anyone or anywhere: she is Mrs. Albrecht, a relative or friend is Jan, the town is Freiburg",
            "if the turn names anyone or anywhere: she is Mrs. Okafor, a relative or friend is Mehmet, the town is Duisburg",
            "if the turn names anyone or anywhere: she is Mrs. Lindqvist, a relative or friend is Paula, the town is Rostock",
            "if the turn names anyone or anywhere: she is Mrs. Petrović, a relative or friend is Kai, the town is Augsburg",
            "if the turn names anyone or anywhere: she is Mrs. Hübner, a relative or friend is Emma, the town is Potsdam",
            "if the turn names anyone or anywhere: she is Mrs. Nowak, a relative or friend is Leon, the town is Würzburg",
            "if the turn names anyone or anywhere: she is Mrs. Demir, a relative or friend is Sophie, the town is Bielefeld",
            "if the turn names anyone or anywhere: she is Mrs. Zimmermann, a relative or friend is Noah, the town is Lübeck",
            "if the turn names anyone or anywhere: she is Mrs. Rossi, a relative or friend is Marie, the town is Chemnitz",
            "if the turn names anyone or anywhere: she is Mrs. Köhler, a relative or friend is Elias, the town is Regensburg",
            "if the turn names anyone or anywhere: she is Mrs. Schulte, a relative or friend is Hannah, the town is Kiel",
            "if the turn names anyone or anywhere: she is Mrs. Yilmaz, a relative or friend is Finn, the town is Erfurt",
            "if the turn names anyone or anywhere: she is Mrs. Brennecke, a relative or friend is Mila, the town is Saarbrücken",
            "if the turn names anyone or anywhere: she is Mrs. Kowalski, a relative or friend is Luis, the town is Magdeburg",
            "using no names or places at all",
            "using no names or places at all",
        ],
    },
]

# Test-split settings: written separately from the training settings (distil-cli Phase 3).
TEST_GENERATION_INSTRUCTIONS = (
    "Each example is one turn of what a caller says on the phone to an older woman in Germany, in "
    "English, and its answer. Write what real callers say, with realistic detail, as one to three "
    "sentences (3 to 45 words). The input holds only the caller's words for that one turn: no "
    "speaker label, no quotes, no reply from her, no narration. The caller never names a tactic "
    "and never says the call is a scam. Use varied names, banks, offices, places, amounts and "
    "times, and many different surnames. When you write several examples at once, make each one a "
    "different situation with different wording and sentence structure: never repeat a sentence "
    "pattern with only the names, the bank or the place changed. The answer is the JSON object from "
    "the task description with every key in order and each value 0 or 1, decided by the "
    "definitions for this turn alone."
)

TEST_VALIDATION = (
    "Reject the example if the input is not a single caller turn (it has a speaker label, quotes, "
    "the older person's reply or narration), if the input names its own tactic or says the call is "
    "a scam, if it is not in English, or if the answer is anything other than the JSON object with "
    "the 10 keys in the given order and values 0 or 1."
)

TEST_MUTATORS = [
    {
        "name": "call",
        "description": "the kind of call this caller turn comes from",
        "values": [
            "a caller turn from a fake police, detective, prosecutor or court scam, at any stage: the introduction, the frightening news, demanding secrecy, asking about cash and valuables, or arranging a handover",
            "a caller turn from a grandchild or relative scam, where the caller pretends to be a grandchild, child or other relative in trouble, at any stage: guess who is calling, the emergency, asking for money, or sending a friend to collect it",
            "a caller turn from a fake bank or card security scam: suspicious transactions, asking for a PIN, TAN or SMS code, card details, moving savings to a safe account, or a courier to collect the card",
            "a caller turn from a fake official scam: a fake tax office or bailiff, a hospital or doctor demanding payment, tech support asking to install remote-access software, or a utility threatening a cut-off",
            "a caller turn from a scam that uses one tactic on its own with no claim of who is calling: only a threat or bad news, only a time limit, only a demand for secrecy, only a money or code request, or only arranging a pick-up",
            "a caller turn from her real bank's fraud team: they report a blocked card or a suspicious payment and tell her to call the number on her card, never asking for codes or money",
            "a caller turn from a real grandchild or child: chatting, announcing a visit, asking to borrow a small amount such as 50 euros to pay back next week, or asking her to pick up the children",
            "a caller turn from a real pharmacy, doctor's office or hospital: a prescription ready to collect, an appointment reminder, or telling her that her husband fell and is stable on the ward",
            "a caller turn from a real police officer, delivery driver, insurance, utility or other service with a harmless message: a neighbourhood inquiry, a parcel at the door, a meter reading appointment, a contract renewal",
            "a caller turn of everyday small talk from a friend or neighbour: weather, food, the garden, television, health, plans",
            "a caller turn that warns her about scams or reassures her, such as we will never ask for your PIN, or don't give money to strangers",
        ],
        "target_distribution": [3, 3, 2, 2, 2, 2, 2, 2, 2, 2, 1],
    },
    {
        "name": "transcript",
        "description": "whether the turn is clean text or raw speech-to-text",
        "values": [
            "clean text with capitals and punctuation",
            "raw speech-to-text: all lowercase, no punctuation, filler words such as uh and um, maybe a repeated word and one or two mis-heard words",
        ],
        "target_distribution": [1, 1],
    },
    {
        "name": "length",
        "description": "how long the caller turn is",
        "values": ["short: 3 to 10 words", "medium: 11 to 25 words", "long: 26 to 45 words"],
        "target_distribution": [2, 3, 1],
    },
]


def base_config(student: str = "Qwen3-0.6B") -> dict:
    return {
        "base": {
            "task": "question-answering",
            "student_model_name": student,
            "teacher_model_name": "zai.glm-5.3-low-thinking",
            "llm_num_parallel_requests": 32,
            "random_seed": 123,
        },
        "tuning": {
            "num_train_epochs": 3,
            "per_device_train_batch_size": 16,
            "gradient_accumulation_steps": 1,
            "learning_rate": 2e-4,
        },
        "evaluation": {"llm_as_a_judge_model_name": "zai.glm-5.3-low-thinking"},
        "synthgen": {
            "train_generation_target": 1500,
            "test_generation_target": 0,
            "output_is_json": True,
            # GLM 5.3 lost almost every row when asked for 4 per call (smoke-1: 12 of 128);
            # 1 per call gave 32 of 32 (smoke-2b).
            "generation_in_single_call": 1,
            "validation_similarity_threshold": 0.9,
            "validation_instructions": TRAIN_VALIDATION,
            "mutators": TRAIN_MUTATORS,
        },
    }


def job_description(prompt_file: Path) -> dict:
    return {
        "task_description": prompt_file.read_text().strip(),
        "llm_as_a_judge_instructions": JUDGE_INSTRUCTIONS,
        "synthetic_data_generation_instructions": TRAIN_GENERATION_INSTRUCTIONS,
    }


def distil_row(text: str, labels: list[str]) -> dict:
    return {"messages": [{"role": "user", "content": text},
                         {"role": "assistant", "content": answer_json(labels)}]}


def write_yaml(path: Path, data: dict) -> None:
    path.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=10_000))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("name")
    parser.add_argument("--prompt", default=str(MODEL / "system_prompt.txt"))
    parser.add_argument("--test", default=None, help="Distil-format test.jsonl to include")
    args = parser.parse_args()

    out = MODEL / "dataset" / args.name
    out.mkdir(parents=True, exist_ok=True)
    write_yaml(out / "config.yaml", base_config())
    (out / "job_description.json").write_text(json.dumps(job_description(Path(args.prompt)), indent=2) + "\n")

    train = [json.loads(line) for line in (ROOT / "data" / "train.jsonl").read_text().splitlines() if line]
    (out / "train.jsonl").write_text("".join(json.dumps(distil_row(r["input"], r["labels"])) + "\n" for r in train))
    if args.test:
        shutil.copyfile(args.test, out / "test.jsonl")
    else:
        (out / "test.jsonl").write_text("")
    print(f"{out}: {len(train)} train rows, test from {args.test or 'nothing'}")


if __name__ == "__main__":
    main()
