"""Scoring for the OCR bake-off: the numbers a backend decision rests on."""

from __future__ import annotations

import pytest

from scripts.ocr_bakeoff import (
    character_error_rate,
    is_garbled_text_layer,
    normalise,
    summarise,
    word_scores,
)


class TestNormalise:
    def test_layout_whitespace_does_not_count_as_an_error(self) -> None:
        # OCRia-nano pads columns with spaces; an LLM does not. Neither is
        # a reading mistake.
        assert normalise("  Desh Raj      Appellant\n\n Versus ") == "Desh Raj Appellant Versus"

    def test_devanagari_is_compared_in_one_canonical_form(self) -> None:
        decomposed = "क़"  # KA + NUKTA
        composed = "क़"  # QA, its canonical equivalent
        assert normalise(decomposed) == normalise(composed)


class TestCharacterErrorRate:
    def test_identical_text_is_zero(self) -> None:
        assert character_error_rate("Section 138", "Section 138") == 0.0

    def test_one_wrong_character_in_ten(self) -> None:
        assert character_error_rate("Section 13", "Section 18") == pytest.approx(0.1)

    def test_reading_nothing_is_total_failure(self) -> None:
        assert character_error_rate("Section 138", "") == 1.0

    def test_an_empty_reference_scores_against_whatever_was_invented(self) -> None:
        assert character_error_rate("", "") == 0.0
        assert character_error_rate("", "hallucinated") == 1.0


class TestWordScores:
    def test_reordered_words_are_still_found(self) -> None:
        # Retrieval scores excerpts by word overlap, so a column read in a
        # different order loses nothing downstream.
        scores = word_scores("State of Haryana Appellant", "Appellant State of Haryana")
        assert scores == {"precision": 1.0, "recall": 1.0, "f1": 1.0}

    def test_a_missed_word_lowers_recall_only(self) -> None:
        scores = word_scores("cheque was dishonoured", "cheque dishonoured")
        assert scores["precision"] == 1.0
        assert scores["recall"] == pytest.approx(2 / 3)

    def test_repeated_words_are_counted_not_just_present(self) -> None:
        scores = word_scores("no no no", "no")
        assert scores["recall"] == pytest.approx(1 / 3)

    def test_nothing_read_scores_zero(self) -> None:
        assert word_scores("some text", "") == {"precision": 0.0, "recall": 0.0, "f1": 0.0}


class TestSummarise:
    def test_averages_per_backend_and_condition(self) -> None:
        rows = [
            {"backend": "ocria", "condition": "clean", "cer": 0.1, "f1": 0.9, "seconds": 1.0, "failed": False},
            {"backend": "ocria", "condition": "clean", "cer": 0.3, "f1": 0.7, "seconds": 3.0, "failed": False},
            {"backend": "llm", "condition": "clean", "cer": 0.0, "f1": 1.0, "seconds": 5.0, "failed": True},
        ]
        summary = summarise(rows)
        assert summary[("ocria", "clean")] == {
            "pages": 2, "failed": 0, "cer": pytest.approx(0.2), "f1": pytest.approx(0.8), "seconds": pytest.approx(2.0)
        }
        assert summary[("llm", "clean")]["failed"] == 1


class TestGarbledTextLayer:
    def test_unmapped_glyph_ids_are_not_ground_truth(self) -> None:
        # Verbatim shape of the Punjab & Haryana HC text layer pypdf returns.
        assert is_garbled_text_layer("\u25a1 /1 /2 /3 /4 /5 /4 /6 /7 /8 /9 /4 /5 /10")

    def test_real_text_is_kept(self) -> None:
        assert not is_garbled_text_layer("IN THE HIGH COURT OF PUNJAB & HARYANA AT CHANDIGARH")

    def test_a_fraction_reference_in_real_text_is_not_garbled(self) -> None:
        assert not is_garbled_text_layer("Section 13/2 of the Act read with Order 7 Rule 11")

    def test_an_empty_layer_has_nothing_to_score_against(self) -> None:
        assert is_garbled_text_layer("   ")
