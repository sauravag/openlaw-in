"""Who issued a regulator instrument, named in full.

The CAT's procedure rules are titled "211 Procedure Rules 1987" with no
issuer anywhere in their text; the only clue is the payload code
`trib-cat`. A model shown that rule for a question about the DRT read it as
the DRT's own rule. Naming the issuer is what stops one tribunal's or
regulator's rule being presented as another's.
"""

from __future__ import annotations

import pytest

from openlaw.corpus.issuers import ISSUERS, issuer_name

#: Every department code in acts_india_v1's regulator instruments (2026-12-14).
CORPUS_CODES = (
    "moefcc", "rbi", "sebi", "law-commission", "mca", "trai", "trib-ibbi", "dfs",
    "irdai", "trib-gst-aar", "cpcb", "cbic", "dgft", "trib-cat", "trib-aptel", "trib-tdsat",
)


def test_every_code_in_the_corpus_has_a_name() -> None:
    assert set(CORPUS_CODES) <= set(ISSUERS)


def test_the_cat_rules_are_named_for_the_cat() -> None:
    payload = {"category": "regulatory", "department": "trib-cat", "ministry": "TRIB-CAT"}
    assert issuer_name(payload) == "Central Administrative Tribunal"


@pytest.mark.parametrize("payload", [
    {"category": "state", "department": ""},
    {"category": "central"},
    {"category": "regulatory", "department": "something-new"},
    {},
])
def test_no_name_is_guessed(payload: dict) -> None:
    assert issuer_name(payload) is None


def test_the_code_is_matched_case_insensitively() -> None:
    assert issuer_name({"category": "regulatory", "department": "RBI"}) == "Reserve Bank of India"
