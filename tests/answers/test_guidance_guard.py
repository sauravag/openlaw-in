"""The guard that keeps law and contact details out of the guidance."""

from __future__ import annotations

import pytest

from openlaw.answers.guidance import Guidance, GuidanceStep
from openlaw.answers.guidance_guard import guard_guidance

CLEAN = Guidance(
    summary="You do not have to go with them on a verbal request.",
    steps=(
        GuidanceStep(text="Ask the officers for a written notice.", claim_refs=(2,)),
        GuidanceStep(text="Keep a note of the officers' names and the time."),
    ),
    contacts=("legal_aid",),
    ask_a_lawyer=("Can they question him at home?",),
)

LAW_OR_CONTACT = [
    "File under section 12 of the Act.",
    "Rely on Section 179(2).",
    "This breaches Article 21.",
    "See Rule 139.",
    "As held in Lalita Kumari v. State of UP, the police must act.",
    "Apply under the Domestic Violence Act, 2005.",
    "The Bharatiya Nyaya Sanhita covers this.",
    "The Code of Civil Procedure lets you sue.",
    "He could be fined Rs 5000.",
    "He could be fined ₹5,000.",
    "This carries imprisonment.",
    "Call 15100 now.",
    "Report it at https://cybercrime.gov.in.",
    "Visit www.example.org.",
    "Email help@example.org.",
]


@pytest.mark.parametrize("bad", LAW_OR_CONTACT)
def test_a_step_that_states_law_or_a_contact_is_dropped(bad: str) -> None:
    guidance = CLEAN.model_copy(update={"steps": CLEAN.steps + (GuidanceStep(text=bad),)})

    guarded = guard_guidance(guidance, claim_count=2)

    assert guarded.steps == CLEAN.steps


@pytest.mark.parametrize("bad", LAW_OR_CONTACT)
def test_a_lawyer_question_that_states_law_or_a_contact_is_dropped(bad: str) -> None:
    guidance = CLEAN.model_copy(update={"ask_a_lawyer": CLEAN.ask_a_lawyer + (bad,)})

    assert guard_guidance(guidance, claim_count=2).ask_a_lawyer == CLEAN.ask_a_lawyer


def test_a_clean_guidance_passes_unchanged() -> None:
    assert guard_guidance(CLEAN, claim_count=2) == CLEAN


def test_claim_refs_outside_the_answer_are_removed() -> None:
    step = GuidanceStep(text="Ask for it in writing.", claim_refs=(0, 2, 3))
    guidance = CLEAN.model_copy(update={"steps": (step,)})

    assert guard_guidance(guidance, claim_count=2).steps[0].claim_refs == (2,)


def test_a_step_whose_only_refs_were_invalid_is_dropped() -> None:
    step = GuidanceStep(text="Rely on this point.", claim_refs=(7,))
    guidance = CLEAN.model_copy(update={"steps": CLEAN.steps + (step,)})

    assert guard_guidance(guidance, claim_count=2).steps == CLEAN.steps


def test_unknown_contact_keys_are_removed() -> None:
    guidance = CLEAN.model_copy(update={"contacts": ("legal_aid", "made_up", "legal_aid")})

    assert guard_guidance(guidance, claim_count=2).contacts == ("legal_aid",)


def test_a_summary_that_states_law_discards_the_whole_guidance() -> None:
    guidance = CLEAN.model_copy(update={"summary": "Under section 35 you must go."})

    assert guard_guidance(guidance, claim_count=2) is None


def test_ordinary_words_like_act_quickly_are_kept() -> None:
    step = GuidanceStep(text="Act quickly and keep every receipt.")
    guidance = CLEAN.model_copy(update={"steps": (step,)})

    assert guard_guidance(guidance, claim_count=2).steps == (step,)


def test_the_fixed_fallback_survives_the_guard() -> None:
    from openlaw.answers.guidance import FALLBACK_GUIDANCE

    assert guard_guidance(FALLBACK_GUIDANCE, claim_count=0) == FALLBACK_GUIDANCE


# --- Security review: translated guidance must be guarded too --------------

HINDI_LAW_OR_CONTACT = [
    "धारा 35 के तहत नोटिस माँगें।",
    "घरेलू हिंसा अधिनियम के तहत आवेदन करें।",
    "अनुच्छेद के अनुसार आपके अधिकार हैं।",
    "भारतीय न्याय संहिता लागू होती है।",
    "इसमें कारावास हो सकता है।",
    "१५१०० पर कॉल करें।",
]


@pytest.mark.parametrize("bad", HINDI_LAW_OR_CONTACT)
def test_a_hindi_step_that_states_law_or_a_number_is_dropped(bad: str) -> None:
    guidance = CLEAN.model_copy(update={"steps": CLEAN.steps + (GuidanceStep(text=bad),)})

    assert guard_guidance(guidance, claim_count=2).steps == CLEAN.steps


def test_an_ordinary_hindi_step_is_kept() -> None:
    step = GuidanceStep(text="अधिकारियों से लिखित नोटिस माँगें।", claim_refs=(2,))
    guidance = CLEAN.model_copy(update={"steps": (step,)})

    assert guard_guidance(guidance, claim_count=2).steps == (step,)


def test_the_guard_logs_how_much_it_dropped_without_the_text(caplog) -> None:
    import logging

    guidance = CLEAN.model_copy(
        update={
            "steps": CLEAN.steps + (GuidanceStep(text="Call 15100 now."),),
            "ask_a_lawyer": CLEAN.ask_a_lawyer + ("Is section 12 relevant?",),
        }
    )

    with caplog.at_level(logging.INFO, logger="openlaw.answers.guidance_guard"):
        guard_guidance(guidance, claim_count=2)

    assert "dropped 1 of 3 steps and 1 of 2 lawyer questions" in caplog.text
    assert "15100" not in caplog.text
