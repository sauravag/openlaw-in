"""Tests for the final retrieval pool: statute floor, dedupe, and caps.

The pool is what reaches the generator. Before this module existed the
cross-collection merge kept 10 chunks, interleaved roughly 5 statutes and 5
judgments, and the statute half was routinely spent on near-identical copies
of one section (central and state copies of the Parsi Marriage and Divorce
Act s.32). See `openlaw.retrieval.pool`'s module docstring.
"""

from openlaw.retrieval.context import Authority, ChunkKind, RetrievedChunk
from openlaw.retrieval.pool import (
    PERSUASIVE_CEILING,
    drop_duplicate_persuasive_cases,
    provision_dedupe_key,
    select_pool,
)


def _provision(
    chunk_id: str, score: float, body: str | None = None, header: str = "Act: Some Act | India | Central | In Force"
) -> RetrievedChunk:
    text = f"{header}\nSection 1: Heading\n\n{body if body is not None else f'body of {chunk_id}'}"
    return RetrievedChunk(
        chunk_id=chunk_id,
        text=text,
        source_url=f"https://indiacode.nic.in/{chunk_id}",
        score=score,
        kind=ChunkKind.PROVISION,
    )


def _judgment(chunk_id: str, score: float, text: str | None = None) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=chunk_id,
        text=text if text is not None else f"judgment text {chunk_id}",
        source_url=f"https://s3.amazonaws.com/{chunk_id}",
        score=score,
        kind=ChunkKind.JUDGMENT,
        case_id=f"case-{chunk_id}",
    )


def _ranked(*chunks: RetrievedChunk) -> tuple[RetrievedChunk, ...]:
    return tuple(sorted(chunks, key=lambda chunk: chunk.score, reverse=True))


def _kinds(pool: tuple[RetrievedChunk, ...]) -> tuple[int, int]:
    statutes = sum(1 for chunk in pool if chunk.kind == ChunkKind.PROVISION)
    return statutes, len(pool) - statutes


def test_statute_floor_is_honoured_when_every_judgment_outranks_every_statute() -> None:
    # Arrange
    judgments = [_judgment(f"j{i}", 1.0 - i * 0.01) for i in range(20)]
    statutes = [_provision(f"s{i}", 0.5 - i * 0.01) for i in range(10)]

    # Act
    pool = select_pool(_ranked(*judgments, *statutes), limit=16, statute_floor=8)

    # Assert
    assert _kinds(pool) == (8, 8)
    assert [c.chunk_id for c in pool if c.kind == ChunkKind.PROVISION] == [
        f"s{i}" for i in range(8)
    ]


def test_judgments_fill_the_pool_when_statutes_run_short() -> None:
    ranked = _ranked(
        *(_provision(f"s{i}", 0.9 - i * 0.01) for i in range(3)),
        *(_judgment(f"j{i}", 0.8 - i * 0.01) for i in range(20)),
    )

    pool = select_pool(ranked, limit=16, statute_floor=8)

    assert _kinds(pool) == (3, 13)


def test_statutes_fill_the_pool_when_judgments_run_short() -> None:
    ranked = _ranked(
        *(_provision(f"s{i}", 0.9 - i * 0.01) for i in range(20)),
        *(_judgment(f"j{i}", 0.95 - i * 0.01) for i in range(2)),
    )

    pool = select_pool(ranked, limit=16, statute_floor=8)

    assert _kinds(pool) == (14, 2)


def test_the_pool_never_exceeds_the_total_cap() -> None:
    ranked = _ranked(
        *(_provision(f"s{i}", 0.9 - i * 0.001) for i in range(40)),
        *(_judgment(f"j{i}", 0.9 - i * 0.001) for i in range(40)),
    )

    pool = select_pool(ranked, limit=16, statute_floor=8)

    assert len(pool) == 16


def test_duplicate_sections_collapse_to_the_best_ranked_copy() -> None:
    """Central and state copies of one section differ only in the header
    line ("| State |" vs "| Central |", a trailing full stop on the title)
    and in whitespace -- the live Parsi s.32 triple looks exactly like this."""
    body = "Provided that in every suit for divorce on this ground it shall be..."
    ranked = _ranked(
        _provision("IND_state_14003_s032_p2", 0.9, body, "Act: The Parsi Act, 1936 | India | State | In Force"),
        _provision("IND_central_2476_s032_p2", 0.8, body.replace(" ", "  "), "Act: The Parsi Act, 1936. | India | Central | In Force"),
        _provision("IND_state_17290_s032_p2", 0.7, body, "Act: The Parsi Act, 1936 | India | State | In Force"),
        _provision("IND_central_1560_s21B", 0.6, "trial to be concluded within six months"),
    )

    pool = select_pool(ranked, limit=16, statute_floor=8)

    assert [c.chunk_id for c in pool] == ["IND_state_14003_s032_p2", "IND_central_1560_s21B"]


def test_dedupe_happens_before_the_floor_so_duplicates_do_not_eat_statute_slots() -> None:
    ranked = _ranked(
        *(_provision(f"dup{i}", 0.99 - i * 0.001, "same body") for i in range(8)),
        *(_provision(f"s{i}", 0.5 - i * 0.01) for i in range(8)),
        *(_judgment(f"j{i}", 0.9 - i * 0.01) for i in range(20)),
    )

    pool = select_pool(ranked, limit=16, statute_floor=8)

    statute_ids = [c.chunk_id for c in pool if c.kind == ChunkKind.PROVISION]
    assert statute_ids == ["dup0", *(f"s{i}" for i in range(7))]


def test_different_parts_of_one_long_section_are_not_duplicates() -> None:
    first = _provision("act_s005_p0", 0.9, "first part of the section")
    second = _provision("act_s005_p1", 0.8, "second part of the section")

    assert provision_dedupe_key(first) != provision_dedupe_key(second)


def test_judgments_are_never_deduplicated() -> None:
    ranked = _ranked(_judgment("j1", 0.9, "same"), _judgment("j2", 0.8, "same"))

    pool = select_pool(ranked, limit=16, statute_floor=8)

    assert [c.chunk_id for c in pool] == ["j1", "j2"]


def test_the_pool_keeps_fused_rank_order() -> None:
    ranked = _ranked(
        _judgment("j1", 0.9), _provision("s1", 0.8), _judgment("j2", 0.7), _provision("s2", 0.6)
    )

    pool = select_pool(ranked, limit=16, statute_floor=8)

    assert [c.chunk_id for c in pool] == ["j1", "s1", "j2", "s2"]


def test_a_character_budget_trims_judgments_first_and_never_below_the_floor() -> None:
    big = "x" * 1_000
    ranked = _ranked(
        *(_judgment(f"j{i}", 0.99 - i * 0.01, big) for i in range(8)),
        *(_provision(f"s{i}", 0.5 - i * 0.01, f"{big}{i}") for i in range(10)),
    )

    # Room for roughly 9 chunks of ~1k chars: every judgment has to go
    # before any statute does, and the 8-statute floor is never breached.
    pool = select_pool(ranked, limit=16, statute_floor=8, max_chars=9_500)

    statutes, judgments = _kinds(pool)
    assert statutes == 8
    assert judgments <= 1
    assert sum(len(c.text) for c in pool) <= 9_500


def test_the_character_budget_trims_statutes_above_the_floor_once_judgments_are_gone() -> None:
    big = "x" * 1_000
    ranked = _ranked(*(_provision(f"s{i}", 0.9 - i * 0.01, f"{big}{i}") for i in range(16)))

    pool = select_pool(ranked, limit=16, statute_floor=8, max_chars=10_700)

    assert len(pool) == 10
    assert [c.chunk_id for c in pool] == [f"s{i}" for i in range(10)]


def test_no_budget_means_no_character_trimming() -> None:
    big = "x" * 50_000
    ranked = _ranked(*(_judgment(f"j{i}", 0.9 - i * 0.01, big) for i in range(4)))

    pool = select_pool(ranked, limit=16, statute_floor=8)

    assert len(pool) == 4


# --- fix round 1 -------------------------------------------------------------


def test_header_only_chunks_are_not_collapsed_into_one() -> None:
    first = RetrievedChunk(
        chunk_id="a", text="Act: A | India | Central | In Force", source_url="https://x/a",
        score=0.9, kind=ChunkKind.PROVISION,
    )
    second = first.model_copy(update={"chunk_id": "b", "text": "Act: B | India | Central | In Force"})

    pool = select_pool((first, second), limit=16, statute_floor=8)

    assert [c.chunk_id for c in pool] == ["a", "b"]


def test_an_in_force_copy_beats_a_higher_ranked_repealed_copy() -> None:
    ranked = _ranked(
        _provision("repealed_copy", 0.9, "same words", "Act: P | India | State | Repealed"),
        _provision("in_force_copy", 0.8, "same words", "Act: P | India | Central | In Force"),
        _provision("other", 0.7, "other words"),
    )

    pool = select_pool(ranked, limit=16, statute_floor=8)

    assert [c.chunk_id for c in pool] == ["in_force_copy", "other"]


def test_the_best_ranked_copy_wins_when_no_copy_is_in_force() -> None:
    ranked = _ranked(
        _provision("first", 0.9, "same words", "Act: P | India | State | Repealed"),
        _provision("second", 0.8, "same words", "Act: P | India | Central | Repealed"),
    )

    assert [c.chunk_id for c in select_pool(ranked, limit=16, statute_floor=8)] == ["first"]


def _carried(chunk_id: str, chars: int = 100) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=chunk_id, text="c" * chars, source_url=f"https://x/{chunk_id}",
        score=0.0, kind=ChunkKind.PROVISION,
    )


def test_fit_around_reserved_keeps_every_reserved_chunk_within_both_bounds() -> None:
    from openlaw.retrieval.pool import fit_around_reserved

    fresh = _ranked(
        *(_provision(f"s{i}", 0.5 - i * 0.01, f"statute {i}") for i in range(8)),
        *(_judgment(f"j{i}", 0.9 - i * 0.01) for i in range(8)),
    )
    reserved = tuple(_carried(f"c{i}") for i in range(8))

    chunks = fit_around_reserved(
        fresh, reserved, max_chunks=20, max_chars=60_000, statute_floor=8
    )

    ids = [c.chunk_id for c in chunks]
    assert len(chunks) <= 20
    assert all(f"c{i}" in ids for i in range(8))
    # Judgments gave way, the statute floor did not.
    assert sum(1 for c in chunks if c.chunk_id.startswith("s")) == 8
    assert sum(1 for c in chunks if c.chunk_id.startswith("j")) == 4


def test_fit_around_reserved_makes_room_in_characters_too() -> None:
    from openlaw.retrieval.pool import fit_around_reserved

    fresh = _ranked(
        *(_provision(f"s{i}", 0.5 - i * 0.01, f"{'x' * 3_000}{i}") for i in range(8)),
        *(_judgment(f"j{i}", 0.9 - i * 0.01, "y" * 3_000) for i in range(8)),
    )
    reserved = (_carried("c0", 20_000),)

    chunks = fit_around_reserved(
        fresh, reserved, max_chunks=20, max_chars=60_000, statute_floor=8
    )

    assert "c0" in [c.chunk_id for c in chunks]
    assert sum(len(c.text) for c in chunks) <= 60_000


def test_a_reserved_chunk_fresh_search_also_found_keeps_its_fresh_copy() -> None:
    from openlaw.retrieval.pool import fit_around_reserved

    fresh = (_provision("shared", 0.9),)
    chunks = fit_around_reserved(
        fresh, (_carried("shared"),), max_chunks=20, max_chars=60_000, statute_floor=8
    )

    assert [(c.chunk_id, c.score) for c in chunks] == [("shared", 0.9)]


# --- persuasive authority: a ceiling, by the logic statute_floor already uses -


def _persuasive(
    chunk_id: str, score: float, case_id: str | None = None, text: str | None = None
) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=chunk_id,
        text=text if text is not None else f"judgment text {chunk_id}",
        source_url=f"https://s3.amazonaws.com/{chunk_id}",
        score=score,
        kind=ChunkKind.JUDGMENT,
        case_id=case_id if case_id is not None else f"case-{chunk_id}",
        court_code="29_3",
        authority=Authority.PERSUASIVE,
    )


def _authorities(pool: tuple[RetrievedChunk, ...]) -> tuple[int, int]:
    persuasive = sum(
        1 for chunk in pool if chunk.authority is Authority.PERSUASIVE
    )
    return len(pool) - persuasive, persuasive


def test_persuasive_authority_is_capped_by_the_ceiling() -> None:
    """The mirror of `statute_floor`: rank-interleaving starved statutes until
    they got guaranteed slots, and persuasive authority carries the opposite
    risk -- 24 other High Courts can outvote the reader's own."""
    ranked = _ranked(
        *(_provision(f"a{i}", 0.9 - i / 100, body=f"section {i}") for i in range(6)),
        *(_persuasive(f"p{i}", 0.5 - i / 100) for i in range(6)),
    )

    pool = select_pool(ranked, limit=8, statute_floor=4, persuasive_ceiling=2)

    assert _authorities(pool) == (6, 2)


def test_persuasive_authority_never_displaces_a_binding_judgment() -> None:
    """The anti-goal that would make this feature a failure even if it worked:
    the reader's own court's rulings pushed out by another state's."""
    binding = tuple(_judgment(f"b{i}", 0.9 - i / 100) for i in range(8))
    persuasive = tuple(_persuasive(f"p{i}", 0.89 - i / 100) for i in range(8))
    ranked = _ranked(*binding, *persuasive)

    pool = select_pool(ranked, limit=8, statute_floor=2, persuasive_ceiling=2)

    assert {chunk.chunk_id for chunk in pool} == {chunk.chunk_id for chunk in binding}
    assert _authorities(pool) == (8, 0)


def test_persuasive_authority_never_displaces_binding_at_any_ceiling() -> None:
    """A mis-set ceiling must not be able to crowd binding authority out."""
    binding = tuple(_judgment(f"b{i}", 0.9 - i / 100) for i in range(6))
    persuasive = tuple(_persuasive(f"p{i}", 0.95 - i / 100) for i in range(6))
    ranked = _ranked(*binding, *persuasive)

    for ceiling in range(0, 12):
        pool = select_pool(
            ranked, limit=6, statute_floor=0, persuasive_ceiling=ceiling
        )
        seated = {chunk.chunk_id for chunk in pool}
        assert {chunk.chunk_id for chunk in binding} <= seated, ceiling


def test_persuasive_authority_fills_the_room_binding_authority_leaves() -> None:
    """The case this feature exists for: a Haryana question whose own Act is
    damaged and whose own High Court has no ruling -- another court's reasoning
    is then the only usable authority the corpus holds."""
    ranked = _ranked(
        _provision("a1", 0.9),
        *(_persuasive(f"p{i}", 0.5 - i / 100) for i in range(4)),
    )

    pool = select_pool(ranked, limit=8, statute_floor=4, persuasive_ceiling=2)

    assert _authorities(pool) == (1, 2)


def test_duplicate_persuasive_chunks_of_one_case_collapse_to_one() -> None:
    """Three chunks of one Karnataka judgment would otherwise spend every
    persuasive slot on a single authority, when the point of the section is
    breadth: what OTHER courts have held."""
    ranked = _ranked(
        _persuasive("p1", 0.9, case_id="KAR-1"),
        _persuasive("p2", 0.8, case_id="KAR-1"),
        _persuasive("p3", 0.7, case_id="KAR-1"),
        _persuasive("p4", 0.6, case_id="KER-2"),
    )

    pool = select_pool(ranked, limit=8, statute_floor=0, persuasive_ceiling=2)

    assert [chunk.chunk_id for chunk in pool] == ["p1", "p4"]


def test_binding_judgments_of_one_case_are_not_collapsed() -> None:
    """Deliberately asymmetric: for the court that BINDS the reader, several
    chunks of one judgment are the reasoning they need in full."""
    ranked = _ranked(
        _judgment("b1", 0.9),
        _judgment("b2", 0.8),
    )
    same_case = tuple(
        chunk.model_copy(update={"case_id": "PH-1"}) for chunk in ranked
    )

    pool = select_pool(same_case, limit=8, statute_floor=0, persuasive_ceiling=2)

    assert len(pool) == 2


def test_the_statute_floor_still_holds_with_persuasive_authority_present() -> None:
    ranked = _ranked(
        *(_provision(f"a{i}", 0.5 - i / 100, body=f"section {i}") for i in range(4)),
        *(_persuasive(f"p{i}", 0.9 - i / 100) for i in range(6)),
    )

    pool = select_pool(ranked, limit=6, statute_floor=4, persuasive_ceiling=2)

    statutes, _ = _kinds(pool)
    assert statutes == 4
    assert _authorities(pool) == (4, 2)


def test_a_pool_with_no_persuasive_authority_is_unchanged() -> None:
    """An unscoped question must behave exactly as it does today."""
    ranked = _ranked(
        *(_provision(f"a{i}", 0.9 - i / 100, body=f"section {i}") for i in range(6)),
        *(_judgment(f"b{i}", 0.5 - i / 100) for i in range(6)),
    )

    with_ceiling = select_pool(ranked, limit=10, statute_floor=4, persuasive_ceiling=2)
    without = select_pool(ranked, limit=10, statute_floor=4)

    assert with_ceiling == without


def test_the_character_budget_drops_persuasive_authority_first() -> None:
    """When the context budget bites, the authority that does not bind the
    reader is the first thing to go."""
    ranked = _ranked(
        _provision("a1", 0.95, body="x" * 100),
        _judgment("b1", 0.9, text="y" * 100),
        _persuasive("p1", 0.85, text="z" * 100),
    )

    # 163 + 100 + 100 = 363 characters in all; 263 without the persuasive one.
    pool = select_pool(
        ranked, limit=3, statute_floor=1, max_chars=300, persuasive_ceiling=2
    )

    assert {chunk.chunk_id for chunk in pool} == {"a1", "b1"}


def test_a_statute_is_never_treated_as_a_persuasive_case() -> None:
    """Statutes are scoped by `state` and are never widened to other states,
    so no statute can legitimately be persuasive. This guard is what keeps
    that true: a mislabelled provision must not be run through case
    deduplication, which keys on `case_id` -- a field no provision carries."""
    mislabelled = tuple(
        _provision(f"a{i}", 0.9 - i / 100, body=f"section {i}").model_copy(
            update={"authority": Authority.PERSUASIVE}
        )
        for i in range(3)
    )

    kept = drop_duplicate_persuasive_cases(mislabelled)

    assert len(kept) == 3


# --- repeat excerpts of a binding case give way to persuasive authority -----


def _case_chunk(chunk_id: str, case_id: str, score: float, authority: Authority = Authority.BINDING) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=chunk_id,
        text=f"text {chunk_id}",
        source_url=f"https://s3.amazonaws.com/{chunk_id}",
        score=score,
        kind=ChunkKind.JUDGMENT,
        case_id=case_id,
        authority=authority,
    )


def _distinct_binding_cases(pool: tuple[RetrievedChunk, ...]) -> set[str]:
    return {c.case_id for c in pool if c.kind == ChunkKind.JUDGMENT and c.authority is Authority.BINDING}


def test_a_second_excerpt_of_a_binding_case_gives_way_to_a_persuasive_source() -> None:
    """Seen live: the pool kept the same Supreme Court case twice, three
    times over, and left out a tribunal decision ranked third that was
    directly on the point asked."""
    ranked = _ranked(
        _case_chunk("sc1-a", "SC1", 0.9),
        _case_chunk("drat-a", "DRAT1", 0.85, Authority.PERSUASIVE),
        _case_chunk("sc2-a", "SC2", 0.8),
        _case_chunk("sc1-b", "SC1", 0.7),
        _case_chunk("sc2-b", "SC2", 0.6),
    )

    pool = select_pool(ranked, limit=3, statute_floor=0)

    assert {c.chunk_id for c in pool} == {"sc1-a", "sc2-a", "drat-a"}


def test_no_distinct_binding_authority_is_ever_displaced() -> None:
    ranked = _ranked(
        *(_case_chunk(f"sc{i}", f"SC{i}", 0.9 - i * 0.01) for i in range(5)),
        _case_chunk("drat-a", "DRAT1", 0.95, Authority.PERSUASIVE),
    )

    pool = select_pool(ranked, limit=5, statute_floor=0)

    assert _distinct_binding_cases(pool) == {f"SC{i}" for i in range(5)}
    assert "drat-a" not in {c.chunk_id for c in pool}, "first excerpts of binding cases still come first"


def test_repeats_still_fill_slots_persuasive_authority_does_not_need() -> None:
    ranked = _ranked(
        _case_chunk("sc1-a", "SC1", 0.9),
        _case_chunk("sc1-b", "SC1", 0.8),
        _case_chunk("sc1-c", "SC1", 0.7),
    )

    pool = select_pool(ranked, limit=3, statute_floor=0)

    assert len(pool) == 3, "with nothing persuasive, the binding case's full reasoning is kept"


def test_persuasive_authority_still_never_exceeds_its_ceiling() -> None:
    ranked = _ranked(
        _case_chunk("sc1-a", "SC1", 0.9),
        _case_chunk("sc1-b", "SC1", 0.5),
        *(_case_chunk(f"p{i}", f"P{i}", 0.8 - i * 0.01, Authority.PERSUASIVE) for i in range(4)),
    )

    pool = select_pool(ranked, limit=6, statute_floor=0)

    assert sum(1 for c in pool if c.authority is Authority.PERSUASIVE) == PERSUASIVE_CEILING
    assert "sc1-b" in {c.chunk_id for c in pool}, "the repeat takes the slot the ceiling leaves"
