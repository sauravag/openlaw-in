"""Practical guidance generated from an answer's validated claims."""

from __future__ import annotations

import json
import threading

from openlaw.answers.contacts import CONTACTS
from openlaw.answers.guidance import (
    FALLBACK_GUIDANCE,
    GUIDANCE_QUESTION_CHARS,
    GUIDANCE_SYSTEM_PROMPT,
    MAX_GUIDANCE_STEPS,
    MAX_LAWYER_QUESTIONS,
    Guidance,
    generate_guidance,
)
from openlaw.answers.models import Completion, ModelRegistry, ModelRole, StubAdapter
from openlaw.answers.schema import Claim
from openlaw.answers.validate import ValidatedAnswer

QUESTION = "Police came to take my brother for questioning. What are my rights?"
CLAIMS = (
    Claim(text="A woman cannot be required to attend anywhere other than her residence.", chunk_ids=("c1",)),
    Claim(text="Police must give a written notice to appear.", chunk_ids=("c2",)),
)
ANSWER = ValidatedAnswer(unverified_summary="x", claims=CLAIMS, is_answerable=True)


def _reply(**overrides: object) -> str:
    body = {
        "summary": "You do not have to go with them on a verbal request.",
        "steps": [{"text": "Ask the officers for a written notice.", "claim_refs": [2]}],
        "contacts": ["legal_aid"],
        "ask_a_lawyer": ["Can they question him at home?"],
    }
    body.update(overrides)
    return json.dumps(body)


def _user_text(adapter: StubAdapter) -> str:
    return adapter.calls[0]["messages"][0]["content"][0]["text"]


def test_the_prompt_carries_every_claim_numbered_from_one() -> None:
    adapter = StubAdapter([_reply()])

    generate_guidance(QUESTION, ANSWER, adapter, ModelRegistry())

    text = _user_text(adapter)
    assert f"1. {CLAIMS[0].text}" in text
    assert f"2. {CLAIMS[1].text}" in text
    assert QUESTION in text


def test_a_long_question_is_cut_but_the_claims_are_kept_whole() -> None:
    adapter = StubAdapter([_reply()])
    long_question = "q" * 10_000

    generate_guidance(long_question, ANSWER, adapter, ModelRegistry())

    text = _user_text(adapter)
    assert "q" * GUIDANCE_QUESTION_CHARS in text
    assert "q" * (GUIDANCE_QUESTION_CHARS + 1) not in text
    assert CLAIMS[1].text in text


def test_the_system_prompt_sets_the_rules_and_lists_the_contacts() -> None:
    for rule in ("Do not cite", "phone number", "contradict"):
        assert rule in GUIDANCE_SYSTEM_PROMPT
    for key in CONTACTS:
        assert key in GUIDANCE_SYSTEM_PROMPT


def test_uses_the_generator_role() -> None:
    adapter = StubAdapter([_reply()])
    registry = ModelRegistry()

    generate_guidance(QUESTION, ANSWER, adapter, registry)

    assert adapter.calls[0]["model"] == registry.for_role(ModelRole.GENERATOR)


def test_a_valid_reply_becomes_guidance() -> None:
    guidance = generate_guidance(QUESTION, ANSWER, StubAdapter([_reply()]), ModelRegistry())

    assert isinstance(guidance, Guidance)
    assert guidance.steps[0].claim_refs == (2,)
    assert guidance.contacts == ("legal_aid",)


def test_steps_and_lawyer_questions_are_capped() -> None:
    reply = _reply(
        steps=[{"text": f"step {i}", "claim_refs": []} for i in range(10)],
        ask_a_lawyer=[f"q{i}" for i in range(10)],
    )

    guidance = generate_guidance(QUESTION, ANSWER, StubAdapter([reply]), ModelRegistry())

    assert len(guidance.steps) == MAX_GUIDANCE_STEPS
    assert len(guidance.ask_a_lawyer) == MAX_LAWYER_QUESTIONS


def test_malformed_output_gives_no_guidance() -> None:
    for bad in ("not json", json.dumps({"summary": "x"}), json.dumps([1])):
        assert generate_guidance(QUESTION, ANSWER, StubAdapter([bad]), ModelRegistry()) is None


class _Raises:
    def complete(self, **_: object) -> Completion:
        raise RuntimeError("provider down")


def test_a_failed_call_gives_no_guidance() -> None:
    assert generate_guidance(QUESTION, ANSWER, _Raises(), ModelRegistry()) is None


class _Hangs:
    def __init__(self) -> None:
        self.release = threading.Event()

    def complete(self, **_: object) -> Completion:
        self.release.wait(5)
        raise RuntimeError("released")


def test_a_hung_call_gives_no_guidance_within_the_timeout() -> None:
    adapter = _Hangs()
    try:
        result = generate_guidance(QUESTION, ANSWER, adapter, ModelRegistry(), timeout_seconds=0.2)
    finally:
        adapter.release.set()

    assert result is None


def test_an_answer_with_no_claims_gets_the_fallback_without_a_call() -> None:
    adapter = StubAdapter([])
    empty = ValidatedAnswer(unverified_summary=None)

    assert generate_guidance(QUESTION, empty, adapter, ModelRegistry()) == FALLBACK_GUIDANCE
    assert adapter.calls == []
    assert FALLBACK_GUIDANCE.contacts == ("legal_aid",)


# --- Live check (Task 8): a real model's six steps overran 700 tokens -------


def test_the_token_budget_fits_six_full_steps() -> None:
    from openlaw.answers.guidance import GUIDANCE_MAX_TOKENS

    assert GUIDANCE_MAX_TOKENS == 1500
    assert "under 30 words" in GUIDANCE_SYSTEM_PROMPT


# --- Final review (regraded): a blank item must not lose all the guidance ---


def test_blank_steps_and_lawyer_questions_are_dropped_not_fatal() -> None:
    reply = _reply(
        steps=[{"text": "  ", "claim_refs": []}, {"text": "Ask in writing.", "claim_refs": []}],
        ask_a_lawyer=["", "Can they do this?"],
    )

    guidance = generate_guidance(QUESTION, ANSWER, StubAdapter([reply]), ModelRegistry())

    assert [s.text for s in guidance.steps] == ["Ask in writing."]
    assert guidance.ask_a_lawyer == ("Can they do this?",)


def test_an_invalid_reply_logs_which_field_failed_but_not_the_text(caplog) -> None:
    import logging

    reply = _reply(steps=[{"text": "Call the clinic at the court.", "claim_refs": ["first"]}])

    with caplog.at_level(logging.WARNING, logger="openlaw.answers.guidance"):
        assert generate_guidance(QUESTION, ANSWER, StubAdapter([reply]), ModelRegistry()) is None

    assert "steps.0.claim_refs.0" in caplog.text
    assert "clinic" not in caplog.text
