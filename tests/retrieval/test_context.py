import pytest
from pydantic import ValidationError

from openlaw.retrieval.context import (
    Authority,
    ChunkKind,
    RetrievalContext,
    RetrievedChunk,
)


def _chunk(chunk_id: str, score: float = 0.9) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=chunk_id,
        text="text",
        source_url=f"https://www.indiacode.nic.in/{chunk_id}",
        score=score,
        kind=ChunkKind.PROVISION,
    )


def test_chunk_requires_a_source_url() -> None:
    """The core guarantee: nothing without a government URL enters the context."""
    with pytest.raises(ValidationError):
        RetrievedChunk(
            chunk_id="c1", text="t", source_url="", score=0.5,
            kind=ChunkKind.PROVISION,
        )


def test_chunk_requires_non_empty_text() -> None:
    with pytest.raises(ValidationError):
        RetrievedChunk(
            chunk_id="c1", text="", source_url="https://x.gov.in",
            score=0.5, kind=ChunkKind.PROVISION,
        )


def test_chunk_is_immutable() -> None:
    chunk = _chunk("c1")
    with pytest.raises(ValidationError):
        chunk.score = 0.1


def test_context_exposes_its_chunk_ids_as_a_set() -> None:
    context = RetrievalContext(query="q", chunks=(_chunk("a"), _chunk("b")))
    assert context.chunk_ids == frozenset({"a", "b"})


def test_context_looks_up_a_chunk_by_id() -> None:
    found = RetrievalContext(query="q", chunks=(_chunk("a"),)).by_id("a")
    assert found is not None
    assert found.chunk_id == "a"


def test_context_returns_none_for_an_unknown_chunk_id() -> None:
    assert RetrievalContext(query="q", chunks=()).by_id("missing") is None


def test_empty_context_has_no_chunk_ids() -> None:
    assert RetrievalContext(query="q", chunks=()).chunk_ids == frozenset()


def test_authority_distinguishes_binding_from_persuasive() -> None:
    """A High Court judgment binds only within its own state(s). Everywhere
    else it is real authority, but persuasive only."""
    assert Authority.BINDING == "binding"
    assert Authority.PERSUASIVE == "persuasive"


def test_a_chunk_is_binding_unless_retrieval_says_otherwise() -> None:
    """Statutes are state-scoped, the Supreme Court binds nationwide, and an
    unscoped query returns no High Court judgment at all -- so every chunk
    built without an explicit authority genuinely binds."""
    chunk = RetrievedChunk(
        chunk_id="c1",
        text="text",
        source_url="https://indiacode.nic.in/c1",
        score=1.0,
        kind=ChunkKind.PROVISION,
    )
    assert chunk.authority is Authority.BINDING


def test_a_context_groups_its_chunks_by_authority_without_reordering() -> None:
    """`chunks` stays the single ordered source of truth; the groupings are
    views of it, each keeping fused rank order."""
    binding = RetrievedChunk(
        chunk_id="b1", text="binds", source_url="https://x/b1", score=0.9,
        kind=ChunkKind.JUDGMENT, case_id="case-b1", court_code="3_22",
    )
    persuasive = RetrievedChunk(
        chunk_id="p1", text="persuades", source_url="https://x/p1", score=0.8,
        kind=ChunkKind.JUDGMENT, case_id="case-p1", court_code="29_3",
        authority=Authority.PERSUASIVE,
    )
    context = RetrievalContext(query="q", chunks=(binding, persuasive))

    assert context.binding_chunks == (binding,)
    assert context.persuasive_chunks == (persuasive,)
    assert context.chunks == (binding, persuasive)


def test_a_context_with_no_persuasive_authority_reports_none() -> None:
    context = RetrievalContext(
        query="q",
        chunks=(
            RetrievedChunk(
                chunk_id="a1", text="t", source_url="https://x/a1", score=1.0,
                kind=ChunkKind.PROVISION,
            ),
        ),
    )
    assert context.persuasive_chunks == ()
    assert len(context.binding_chunks) == 1
