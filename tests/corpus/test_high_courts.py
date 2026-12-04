import pytest

from openlaw.api.jurisdictions import INDIAN_STATES_AND_UTS
from openlaw.corpus.high_courts import (
    COURT_STATES,
    KNOWN_STATE_SLUGS,
    court_codes_for_state,
    state_slug,
    states_for_court_codes,
)
from openlaw.corpus.high_courts import (
    DELHI,
    HIGH_COURTS,
    PUNJAB_AND_HARYANA,
    HighCourt,
    get_high_court,
)


def test_punjab_and_haryana_carries_the_measured_court_codes() -> None:
    """vaquill spells the court `3_22`; KanoonGPT spells the same court `3~22`."""
    assert PUNJAB_AND_HARYANA.slug == "punjab-and-haryana"
    assert PUNJAB_AND_HARYANA.vaquill_court_code == "3_22"
    assert PUNJAB_AND_HARYANA.kanoongpt_court_code == "3~22"
    assert PUNJAB_AND_HARYANA.source_file == "in_punjab-and-haryana_judgments.parquet"


def test_punjab_and_haryana_is_registered() -> None:
    assert HIGH_COURTS["punjab-and-haryana"] == PUNJAB_AND_HARYANA


def test_delhi_carries_the_measured_court_codes() -> None:
    """vaquill spells the court `7_26`; KanoonGPT spells the same court `7~26`."""
    assert DELHI.slug == "delhi"
    assert DELHI.vaquill_court_code == "7_26"
    assert DELHI.kanoongpt_court_code == "7~26"
    assert DELHI.source_file == "in_delhi_judgments.parquet"


def test_delhi_is_registered() -> None:
    assert HIGH_COURTS["delhi"] == DELHI


def test_both_registered_courts_have_distinct_slugs_and_codes() -> None:
    """Two courts must never collide on slug or either court-code spelling --
    a collision would silently merge two jurisdictions' points/checkpoints."""
    assert PUNJAB_AND_HARYANA.slug != DELHI.slug
    assert PUNJAB_AND_HARYANA.vaquill_court_code != DELHI.vaquill_court_code
    assert PUNJAB_AND_HARYANA.kanoongpt_court_code != DELHI.kanoongpt_court_code


def test_get_high_court_returns_the_registered_entry() -> None:
    assert get_high_court("punjab-and-haryana") is PUNJAB_AND_HARYANA
    assert get_high_court("delhi") is DELHI


def test_get_high_court_raises_a_helpful_error_for_an_unknown_slug() -> None:
    # Was "bombay", which is now a registered court. The assertion is about
    # the error naming what IS available, so the example only has to be a
    # slug no court will ever have -- not merely one not yet onboarded.
    with pytest.raises(KeyError, match="punjab-and-haryana"):
        get_high_court("not-a-real-court")


def test_every_registered_court_has_unique_codes_and_a_matching_spelling() -> None:
    """The two datasets spell the same court differently; a wrong code does
    not fail loudly, it silently drops every row as unresolved."""
    slugs = [c.slug for c in HIGH_COURTS.values()]
    vaquill = [c.vaquill_court_code for c in HIGH_COURTS.values()]
    assert len(set(slugs)) == len(slugs)
    assert len(set(vaquill)) == len(vaquill)
    for court in HIGH_COURTS.values():
        assert court.kanoongpt_court_code == court.vaquill_court_code.replace("_", "~")
        assert court.source_file.endswith(".parquet")


def test_high_court_is_frozen() -> None:
    with pytest.raises(Exception):
        PUNJAB_AND_HARYANA.slug = "changed"  # type: ignore[misc]


def test_high_court_dataclass_holds_all_four_fields() -> None:
    court = HighCourt(
        slug="x", source_file="f.parquet", vaquill_court_code="1_1",
        kanoongpt_court_code="1~1",
    )
    assert (court.slug, court.source_file, court.vaquill_court_code, court.kanoongpt_court_code) == (
        "x", "f.parquet", "1_1", "1~1",
    )


def test_every_registered_court_declares_its_states() -> None:
    assert set(COURT_STATES) == set(HIGH_COURTS)


def test_every_mapped_state_is_a_real_corpus_state_slug() -> None:
    """A typo here would silently exclude that state's Acts from every answer
    in its own jurisdiction -- the exact failure this mapping exists to stop."""
    for slug, states in COURT_STATES.items():
        assert states, slug
        for state in states:
            assert state in KNOWN_STATE_SLUGS, (slug, state)


def test_states_for_court_codes_unions_the_named_courts() -> None:
    assert states_for_court_codes(("3_22",)) == frozenset(
        {"punjab", "haryana", "chandigarh"}
    )
    assert states_for_court_codes(None) == frozenset()
    assert states_for_court_codes(("SCI",)) == frozenset()


def test_state_slug_normalises_the_api_display_names() -> None:
    """`AskRequest.state` is a display name ("Jammu and Kashmir"); the corpus
    keys statutes by slug ("jammu-kashmir"). Three of the 36 allowlist values
    do not slugify to their corpus slug, and a mismatch fails SILENTLY -- the
    state filter matches nothing and the answer loses every statute."""
    assert state_slug("Haryana") == "haryana"
    assert state_slug("Tamil Nadu") == "tamil-nadu"
    assert state_slug("Jammu and Kashmir") == "jammu-kashmir"
    assert state_slug("Andaman and Nicobar Islands") == "andaman-nicobar"
    assert state_slug("Dadra and Nagar Haveli and Daman and Diu") == (
        "dadra-nagar-haveli"
    )
    assert state_slug(None) is None
    assert state_slug("Atlantis") is None


def test_every_api_allowlist_value_resolves_to_a_corpus_state_slug() -> None:
    """The silent-failure guard the design names as its top risk: every value
    `AskRequest.state` accepts must map to a slug the corpus actually uses."""
    for display in INDIAN_STATES_AND_UTS:
        slug = state_slug(display)
        assert slug is not None, display
        assert slug in KNOWN_STATE_SLUGS, (display, slug)


def test_every_api_allowlist_value_maps_to_at_least_one_high_court() -> None:
    """Every state and union territory falls within some High Court's writ, so
    no allowlisted state can leave a reader with no binding court at all."""
    for display in INDIAN_STATES_AND_UTS:
        assert court_codes_for_state(display), display


def test_court_codes_for_state_returns_the_courts_covering_that_state() -> None:
    assert court_codes_for_state("Haryana") == ("3_22",)
    assert court_codes_for_state("Punjab") == ("3_22",)
    assert court_codes_for_state("Chandigarh") == ("3_22",)
    assert court_codes_for_state("Delhi") == ("7_26",)
    assert court_codes_for_state("Ladakh") == ("1_12",)
    assert court_codes_for_state("Lakshadweep") == ("32_4",)


def test_court_codes_for_state_is_empty_when_no_state_is_given() -> None:
    """No state means no jurisdiction, which must leave retrieval exactly as
    it is today: the High Court collection stays excluded."""
    assert court_codes_for_state(None) == ()
    assert court_codes_for_state("Atlantis") == ()


def test_court_codes_for_state_round_trips_with_states_for_court_codes() -> None:
    """The two directions must agree: the courts a state maps to must all
    claim that state back."""
    for display in INDIAN_STATES_AND_UTS:
        codes = court_codes_for_state(display)
        slug = state_slug(display)
        assert slug in states_for_court_codes(codes), display
