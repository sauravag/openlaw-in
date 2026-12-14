"""Reasoned decision or procedural order: the filter that keeps order sheets out."""

from __future__ import annotations

from openlaw.tribunals.reasoned import MIN_REASONED_CHARS, is_reasoned_decision

_REASONING = (
    "Learned counsel for the appellant contended that the sale notice was defective under Section 13(2) "
    "of the SARFAESI Act. The respondent bank submitted that the notice complied with Rule 8. On perusal "
    "of the record, and having considered the submissions, this Tribunal observes that the Supreme Court "
    "held in ITC Limited that a prima facie case and the balance of convenience must both be shown. "
)


def _long(body: str, ending: str) -> str:
    text = body
    while len(text) < MIN_REASONED_CHARS + 500:
        text += body
    return text + ending


def test_a_reasoned_judgment_is_kept() -> None:
    assert is_reasoned_decision(_long(_REASONING, " In view of the above, the appeal is allowed and the matter is remanded."))


def test_a_short_order_sheet_is_not() -> None:
    assert not is_reasoned_decision("None appears for the appellant. List on 29.01.2027. Sd/- Chairperson")


def test_a_long_history_ending_in_withdrawal_is_procedural() -> None:
    # The pattern behind most false positives in the pilot: paragraphs of
    # recited history, then "dismissed as withdrawn" -- no ruling at all.
    assert not is_reasoned_decision(_long(_REASONING, " The appellant seeks leave to withdraw. The appeal is dismissed as withdrawn."))


def test_long_text_without_legal_reasoning_is_not() -> None:
    filler = "The parties appeared and the matter was taken up through hybrid hearing on the date fixed. " * 40
    assert not is_reasoned_decision(filler + "The appeal is disposed of.")


def test_ocr_noise_does_not_crash_it() -> None:
    assert is_reasoned_decision("") is False
    assert is_reasoned_decision("I-hror_rgh Ilybricl hcar-ing ~~ ;;" * 10) is False
