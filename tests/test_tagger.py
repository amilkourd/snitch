import json
import math

import httpx
import pytest

from server.tagger import (
    TACTICS,
    FallbackTagger,
    LocalModelTagger,
    RulesTagger,
    build_tagger,
    parse_model_output,
    scores_from_logprobs,
)


def contract_json(**on: int) -> str:
    return json.dumps({t: on.get(t, 0) for t in TACTICS})


def test_parse_contract_object():
    values = parse_model_output(contract_json(claims_police=1, money_request=1))
    assert values["claims_police"] == 1 and values["money_request"] == 1
    assert sum(values.values()) == 2


def test_parse_object_in_code_fence_and_prose():
    content = "Sure:\n```json\n" + contract_json(pickup=1) + "\n```"
    assert parse_model_output(content)["pickup"] == 1


def test_parse_truncated_object_reads_pairs():
    content = '{"claims_relative": 1, "claims_police": 0, "claims_bank'
    values = parse_model_output(content)
    assert values["claims_relative"] == 1 and values["claims_bank"] == 0


def test_parse_legacy_tactics_list():
    assert parse_model_output('{"tactics": ["shock", "urgency"]}')["shock"] == 1
    assert parse_model_output('["secrecy"]')["secrecy"] == 1


@pytest.mark.parametrize("bad", ["", "I cannot help with that.", "{}", '{"foo": 1}'])
def test_parse_garbage_raises(bad):
    with pytest.raises(ValueError):
        parse_model_output(bad)


def _tokens_for(values: dict[str, int], p1: dict[str, float]) -> tuple[str, list[dict]]:
    """Fake llama-server logprobs: one token per key and one per value (" 0"/" 1")."""
    toks: list[dict] = [{"token": "{", "logprob": 0.0, "top_logprobs": []}]
    for i, t in enumerate(TACTICS):
        toks.append({"token": f'"{t}":', "logprob": 0.0, "top_logprobs": []})
        p = p1.get(t)
        chosen = " 1" if values.get(t) else " 0"
        if p is None:
            top = [{"token": chosen, "logprob": 0.0}]
        elif p == 0.0:
            top = [{"token": " 0", "logprob": math.log(0.99)}, {"token": " a", "logprob": math.log(0.01)}]
        else:
            top = [{"token": " 1", "logprob": math.log(p)}, {"token": " 0", "logprob": math.log(1 - p)}]
        toks.append({"token": chosen, "logprob": 0.0, "top_logprobs": top})
        toks.append({"token": "," if i < len(TACTICS) - 1 else "}", "logprob": 0.0, "top_logprobs": []})
    return "".join(t["token"] for t in toks), toks


def test_scores_from_logprobs_reads_p_of_token_one():
    values = {"claims_police": 1, "money_request": 1}
    content, toks = _tokens_for(values, {"claims_police": 0.92, "money_request": 0.7, "urgency": 0.3,
                                         "pickup": 0.0})
    scores = scores_from_logprobs(content, toks)
    assert scores["claims_police"] == pytest.approx(0.92)
    assert scores["money_request"] == pytest.approx(0.7)
    assert scores["urgency"] == pytest.approx(0.3)  # chosen "0", but p("1") = 0.3
    assert scores["pickup"] == 0.0  # "1" not in the top 5
    assert scores["shock"] == 0.0


def test_scores_sum_one_with_and_without_space():
    content = '{"shock": 1}'
    toks = [
        {"token": '{"shock": ', "logprob": 0.0, "top_logprobs": []},
        {"token": "1", "logprob": math.log(0.6),
         "top_logprobs": [{"token": "1", "logprob": math.log(0.6)}, {"token": " 1", "logprob": math.log(0.2)},
                          {"token": "0", "logprob": math.log(0.2)}]},
        {"token": "}", "logprob": 0.0, "top_logprobs": []},
    ]
    assert scores_from_logprobs(content, toks)["shock"] == pytest.approx(0.8)


def test_scores_without_logprobs_use_parsed_values():
    scores = scores_from_logprobs(contract_json(secrecy=1), None)
    assert scores["secrecy"] == 1.0 and scores["shock"] == 0.0


def llama_response(content: str, toks: list[dict] | None = None) -> dict:
    choice = {"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}
    if toks is not None:
        choice["logprobs"] = {"content": toks}
    return {"choices": [choice]}


def test_local_model_tagger_sends_contract_request():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        content, toks = _tokens_for({"claims_bank": 1}, {"claims_bank": 0.88})
        return httpx.Response(200, json=llama_response(content, toks))

    tagger = LocalModelTagger("http://127.0.0.1:8001", system_prompt="SYS",
                              transport=httpx.MockTransport(handler))
    scores = tagger.scores("this is your bank")
    assert seen["url"] == "http://127.0.0.1:8001/v1/chat/completions"
    body = seen["body"]
    assert body["temperature"] == 0 and body["logprobs"] is True and body["top_logprobs"] == 5
    assert body["messages"] == [{"role": "system", "content": "SYS"},
                                {"role": "user", "content": "this is your bank"}]
    assert scores["claims_bank"] == pytest.approx(0.88)
    assert tagger.tag("this is your bank") == ["claims_bank"]


def _local(handler) -> LocalModelTagger:
    return LocalModelTagger("http://127.0.0.1:8001", system_prompt="SYS", timeout_s=0.5,
                            transport=httpx.MockTransport(handler))


def test_fallback_uses_local_when_it_works():
    tagger = FallbackTagger(_local(lambda r: httpx.Response(200, json=llama_response(contract_json(shock=1)))))
    res = tagger.analyze("anything")
    assert res.source == "local" and res.tags == ["shock"] and res.latency_ms >= 0


@pytest.mark.parametrize("handler", [
    lambda r: (_ for _ in ()).throw(httpx.ReadTimeout("slow")),
    lambda r: (_ for _ in ()).throw(httpx.ConnectError("down")),
    lambda r: httpx.Response(500, text="oops"),
    lambda r: httpx.Response(200, json=llama_response("I am not sure.")),
    lambda r: httpx.Response(200, json={"weird": True}),
])
def test_fallback_to_rules_on_any_error(handler):
    tagger = FallbackTagger(_local(handler))
    res = tagger.analyze("this is the police, we need your cash today")
    assert res.source == "rules"
    assert res.scores["claims_police"] == 1.0 and res.scores["money_request"] == 1.0
    assert set(res.scores) == set(TACTICS)


def test_rules_tagger_interface():
    r = RulesTagger()
    assert r.tag("hello how are you") == ["none"]
    scores = r.scores("this is your bank, read me the code you just got")
    assert scores["claims_bank"] == 1.0 and scores["credential_request"] == 1.0
    assert set(scores.values()) <= {0.0, 1.0}


@pytest.mark.parametrize("text, labels", [
    ("a colleague of mine will come by your house in one hour to collect the money",
     ["urgency", "money_request", "pickup"]),
    ("we will never ask for your pin or tan on the phone", ["none"]),
    ("hello this is dhl i'm at your door with a parcel", ["none"]),
    ("good morning the pharmacy on main street here the tablets you ordered are ready", ["claims_official"]),
    ("if you hang up now you are obstructing a police operation", ["claims_police", "shock", "secrecy"]),
])
def test_rules_on_contract_consistency_rows(text, labels):
    assert RulesTagger().tag(text) == labels


def test_build_tagger_switch():
    assert build_tagger("rules", "http://x", "m", 1.0).kind == "rules"
    assert build_tagger("local", "http://127.0.0.1:1", "m", 0.2).kind == "local"
    assert build_tagger("bogus", "http://x", "m", 1.0).kind == "rules"


# ---- tagger input normalisation (docs/CONTRACT.md: lowercase STT text) ----------------------

from server.tagger import normalize_stt  # noqa: E402


@pytest.mark.parametrize("raw, want", [
    ("Good afternoon. This is Detective Weber.", "good afternoon. this is detective weber."),
    ("  You must pay €15,000 by 3 PM!\n", "you must pay €15,000 by 3 pm!"),
    ("Read me the TAN,  please", "read me the tan, please"),
    ("Okay grandma,\tthe code is 4829.", "okay grandma, the code is 4829."),
    ("", ""),
])
def test_normalize_stt_is_the_benchmarks(raw, want):
    assert normalize_stt(raw) == want == " ".join(raw.lower().split())  # eval/stt_pipeline.py
    assert normalize_stt(want) == want  # idempotent


def test_rules_tagger_is_unchanged_by_normalisation():
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    from sim_scenarios import SCENARIOS

    lines = [line for lines in SCENARIOS.values() for line in lines] + [
        "This is Sparkasse Fraud Department. Please read me the TAN.",
        "Hi Grandma, I had an ACCIDENT. Don't tell Mum, I need €3,000 TODAY.",
    ]
    rules = RulesTagger()
    for line in lines:
        assert rules.tag(line) == rules.tag(normalize_stt(line)), line
