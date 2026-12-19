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


def test_a_summary_that_states_law_is_replaced_and_the_steps_kept(caplog) -> None:
    """Live check: a summary that mentioned a time limit discarded six good
    steps. The English pass now swaps in a fixed summary instead."""
    import logging

    from openlaw.answers.guidance_guard import NEUTRAL_SUMMARY

    guidance = CLEAN.model_copy(update={"summary": "You have three years to sue."})

    with caplog.at_level(logging.INFO, logger="openlaw.answers.guidance_guard"):
        guarded = guard_guidance(guidance, claim_count=2)

    assert guarded.summary == NEUTRAL_SUMMARY
    assert guarded.steps == CLEAN.steps
    assert "replaced the summary" in caplog.text
    assert "three years" not in caplog.text


def test_after_translation_an_unsafe_summary_still_discards_the_guidance() -> None:
    guidance = CLEAN.model_copy(update={"summary": "धारा 35 के तहत जाना होगा।"})

    assert guard_guidance(guidance, claim_count=2, replace_unsafe_summary=False) is None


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


# --- Final review, Important 1: law written in words, penalties, deadlines --

LAW_IN_WORDS = [
    "File the complaint under the IPC.",
    "Under BNSS the police must give notice.",
    "Ask under the CrPC for a copy.",
    "This can mean up to seven years in jail.",
    "He could be fined heavily.",
    "There is a fine of up to one lakh rupees.",
    "The punishment is severe.",
    "As in Lalita Kumari v State, the police must register it.",
    "Apply under the domestic violence act.",
    "The code of criminal procedure lets you ask for this.",
    "Rely on Section one hundred seventy-nine.",
    "File the 2nd appeal within 30 days.",
    "You have ninety days to reply.",
    "Respond within 24 hours.",
    "इसमें सात साल की जेल हो सकती है।",
    "जुर्माना लग सकता है।",
    "30 दिन के अंदर अपील करें।",
    "कलम 12 नुसार अर्ज करा.",
]


@pytest.mark.parametrize("bad", LAW_IN_WORDS)
def test_law_penalties_and_deadlines_in_words_are_dropped(bad: str) -> None:
    guidance = CLEAN.model_copy(update={"steps": CLEAN.steps + (GuidanceStep(text=bad),)})

    assert guard_guidance(guidance, claim_count=2).steps == CLEAN.steps


@pytest.mark.parametrize(
    "fine",
    [
        "Act quickly and keep every receipt.",
        "It is fine to ask for a written copy.",
        "Keep a diary of every incident.",
        "Ask a lawyer before you sign anything.",
    ],
)
def test_ordinary_advice_is_kept(fine: str) -> None:
    step = GuidanceStep(text=fine)

    assert guard_guidance(CLEAN.model_copy(update={"steps": (step,)}), claim_count=2).steps == (step,)
