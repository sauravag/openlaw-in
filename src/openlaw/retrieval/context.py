"""The retrieval context — the set of chunks a turn is allowed to cite.

`RetrievalContext.chunk_ids` is the authority the citation validator checks
against. A chunk cannot enter the context without a government source URL, so
anything the model is permitted to cite is provably attributable.
"""

from enum import Enum, StrEnum

from pydantic import BaseModel, ConfigDict, Field


class ChunkKind(Enum):
    """What kind of legal material a chunk holds."""

    PROVISION = "provision"
    JUDGMENT = "judgment"


class Authority(StrEnum):
    """Whether a chunk BINDS the jurisdiction asked about, or only persuades it.

    Authority is RELATIONAL, not intrinsic: one Karnataka High Court judgment
    binds a reader in Karnataka and is persuasive for a reader in Haryana. It
    is therefore a property of the pair (chunk, querying jurisdiction), which
    is why it is computed per query in `openlaw.retrieval.search` and never
    stored in a payload -- the corpus is 25.6M chunks, and nothing here needs
    re-embedding for this distinction to exist.

    A persuasive judgment is real authority, not a weaker search hit: where a
    question has no local ruling, another High Court's reasoning is often the
    only authority there is, and advocates argue from it daily. What it must
    never be is presented as governing law, which is why this label travels
    all the way into the generator's prompt and not merely into the interface.
    """

    BINDING = "binding"
    PERSUASIVE = "persuasive"


class RetrievedChunk(BaseModel):
    """One retrieved chunk, with everything needed to render a citation.

    The optional fields are the ones only some payloads carry: `title` on a
    provision, `case_id`/`court_code`/`decision_date`/`judges`/`headnote` on
    a judgment. An absent value stays absent (`None`, or an empty tuple for
    `judges`) and is never filled in with a placeholder — a renderer must be
    able to tell "the corpus does not record this" from a real value.
    """

    model_config = ConfigDict(frozen=True)

    chunk_id: str = Field(min_length=1)
    text: str = Field(min_length=1)
    source_url: str = Field(min_length=1)
    score: float
    kind: ChunkKind
    title: str | None = None
    case_id: str | None = None
    court_code: str | None = None
    decision_date: str | None = None
    judges: tuple[str, ...] = ()
    headnote: str | None = None
    #: False when `source_url` is the copy Vaquill hosts rather than a
    #: government page (`openlaw.index.validation.citation_url`), so the
    #: reader is told so rather than shown a private mirror as the official text.
    #: The tribunal that decided it, for a decision from `tribunals_v1`;
    #: None for every other chunk. A tribunal decision is a JUDGMENT that never
    #: binds the reader (`openlaw.retrieval.search.authority_for`).
    tribunal: str | None = None
    #: Who issued a regulator instrument, in full ("Central Administrative
    #: Tribunal"), for `category: regulatory` provisions; None otherwise. See
    #: `openlaw.corpus.issuers`.
    issuer: str | None = None
    official_source: bool = True
    #: Defaults to BINDING because every chunk retrieval can produce without
    #: knowing a jurisdiction genuinely binds: statutes are already scoped by
    #: `state`, the Supreme Court binds nationwide, and an unscoped query
    #: returns no High Court judgment at all. Only the second, `must_not`
    #: request `openlaw.retrieval.search` sends to the judgments collection
    #: produces a PERSUASIVE chunk, and it tags them itself.
    authority: Authority = Authority.BINDING


class RetrievalContext(BaseModel):
    """Everything retrieved for one turn."""

    model_config = ConfigDict(frozen=True)

    query: str
    chunks: tuple[RetrievedChunk, ...] = ()

    @property
    def chunk_ids(self) -> frozenset[str]:
        """The set of chunk ids a claim may legitimately cite this turn."""
        return frozenset(chunk.chunk_id for chunk in self.chunks)

    @property
    def binding_chunks(self) -> tuple[RetrievedChunk, ...]:
        """The chunks that bind the jurisdiction asked about, in rank order."""
        return tuple(
            chunk for chunk in self.chunks if chunk.authority is Authority.BINDING
        )

    @property
    def persuasive_chunks(self) -> tuple[RetrievedChunk, ...]:
        """Other High Courts' judgments, in rank order; empty when none was
        retrieved.

        A VIEW of `chunks`, not a second stored field: `chunks` stays the one
        ordered source of truth that `chunk_ids` -- and therefore the citation
        validator -- is computed from, so no chunk can be citable in one
        grouping and invisible in the other.
        """
        return tuple(
            chunk for chunk in self.chunks if chunk.authority is Authority.PERSUASIVE
        )

    def by_id(self, chunk_id: str) -> RetrievedChunk | None:
        """Return the chunk with `chunk_id`, or None when it was not retrieved."""
        for chunk in self.chunks:
            if chunk.chunk_id == chunk_id:
                return chunk
        return None
