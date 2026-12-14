"""The shapes the MCP tools return.

Kept in their own module, and as Pydantic models rather than loose dicts,
because the consuming workspace validates these payloads strictly: it
compares the JSON text block against the structured content and rejects the
call if they differ, so there must be exactly one definition of each shape to
serialise twice from.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

#: A statutory provision, addressed by its own `chunk_id`.
SOURCE_STATUTE = "openlaw_statute"
#: A Supreme Court judgment, addressed by `case_id`.
SOURCE_SC = "openlaw_sc"
#: A High Court judgment, addressed by `case_id`.
SOURCE_HC = "openlaw_hc"
#: A tribunal decision (e.g. a DRAT final order), addressed by `case_id`.
#: Persuasive only: a tribunal binds no court.
SOURCE_TRIBUNAL = "openlaw_tribunal"

SOURCES: tuple[str, ...] = (SOURCE_STATUTE, SOURCE_SC, SOURCE_HC, SOURCE_TRIBUNAL)

#: The consumer's vocabulary, not ours: it maps these onto its own citation
#: kinds, so the strings are a contract rather than a description.
DATA_TYPE_LEGISLATION = "legislation"
DATA_TYPE_CASE_LAW = "case_law"

#: How much of a matched chunk a search hit carries. Enough for a model to
#: tell which judgment is worth reading in full, short enough that sixteen of
#: them do not crowd out the answer.
SNIPPET_CHARS = 600

#: A title the consumer will reject above this length.
MAX_TITLE_CHARS = 500

#: Appended when a judgment is longer than the consumer can hold.
TRUNCATION_NOTICE = (
    "\n\n[Judgment truncated due to size limit; refer to the official source "
    "URL for the complete PDF.]"
)


class SearchHit(BaseModel):
    """One result from `search_indian_law`.

    Carries `source` and `source_id` because those two values are exactly
    what `get_document` takes: a model that wants to read a hit in full needs
    nothing else from this object.
    """

    model_config = ConfigDict(frozen=True)

    source: str
    source_id: str
    data_type: str
    title: str | None = None
    snippet: str
    #: The chunk that actually matched, so a reader can tell which part of a
    #: long judgment the search was responding to.
    chunk_id: str
    score: float
    court_code: str | None = None
    decision_date: str | None = None
    url: str | None = None
    #: False when `url` is Vaquill's hosted copy of an instrument that has no
    #: government page. A client must not present it as the official text.
    official_source: bool = True
    #: The tribunal that decided it, for `openlaw_tribunal`; None for courts.
    #: A tribunal decision is persuasive only: it binds no court.
    tribunal: str | None = None


class DocumentMetadata(BaseModel):
    """What is known about an assembled document besides its text."""

    model_config = ConfigDict(frozen=True)

    case_id: str | None = None
    court_code: str | None = None
    decision_date: str | None = None
    judges: tuple[str, ...] = ()
    #: The tribunal that decided it, for `openlaw_tribunal`; None for courts.
    #: A tribunal decision is persuasive only: it binds no court.
    tribunal: str | None = None
    #: How many chunks were assembled. A reader comparing this against a
    #: suspiciously short `text` can tell that something was dropped.
    chunk_count: int = 0


class DocumentPayload(BaseModel):
    """A whole statutory provision or judgment, ready to cite.

    `text_truncated` reports whether the consumer may treat this as a citable
    unit, NOT whether anything was omitted. The consumer rejects a payload
    flagged truncated, so an over-long judgment is delivered with the text it
    could fit plus `TRUNCATION_NOTICE` in the body, where a reader sees it.
    Quotes verify verbatim against whatever `text` holds either way, which is
    the property the consumer actually checks.
    """

    model_config = ConfigDict(frozen=True)

    source: str
    source_id: str
    data_type: str
    title: str = Field(min_length=1, max_length=MAX_TITLE_CHARS)
    text: str = Field(min_length=1)
    text_truncated: bool = False
    url: str | None = None
    #: False when `url` is Vaquill's hosted copy of an instrument that has no
    #: government page. A client must not present it as the official text.
    official_source: bool = True
    metadata: DocumentMetadata = DocumentMetadata()


class JurisdictionList(BaseModel):
    """What `list_indian_jurisdictions` returns."""

    model_config = ConfigDict(frozen=True)

    states: tuple[str, ...]
    high_courts: tuple[str, ...]
