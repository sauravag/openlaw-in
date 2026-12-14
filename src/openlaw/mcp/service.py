"""The logic behind the MCP tools, with no MCP SDK in sight.

Separate from `openlaw.mcp.server` so every rule below -- which collection a
hit came from, how a judgment is reassembled, where it is cut -- can be
tested without a transport, a session or a server.

**Why judgments are assembled rather than returned chunk by chunk.** A search
returns the ~3,000-character passage that matched. That is enough to rank a
case and nowhere near enough to advise on one: the holding usually sits
paragraphs away from the sentence that matched the query. `get_document`
therefore collects every chunk sharing a `case_id` and rebuilds the opinion,
so a reader can follow facts, procedural history, reasoning and holding in
order, and quote any of it verbatim.

**Why assembly must be deterministic.** The consumer verifies a citation by
checking the quote occurs verbatim in the document it holds, and it fetches
that document twice: once during the tool call and again when the citation
panel is opened. If the two assemblies differ by so much as a newline, a
citation that was true becomes unverifiable. Ordering is therefore total --
`(chunk_index, chunk_id)`, never Qdrant's scroll order -- and the join is a
fixed separator.
"""

from __future__ import annotations

import logging
from typing import Any

from openlaw.corpus.high_courts import (
    HIGH_COURTS,
    KNOWN_STATE_SLUGS,
    court_codes_for_state,
    state_slug,
)
from openlaw.index.hc_upsert import HC_COLLECTION
from openlaw.index.upsert import SC_COLLECTION
from openlaw.mcp.schemas import (
    DATA_TYPE_CASE_LAW,
    DATA_TYPE_LEGISLATION,
    MAX_TITLE_CHARS,
    SNIPPET_CHARS,
    SOURCE_HC,
    SOURCE_SC,
    SOURCE_STATUTE,
    SOURCE_TRIBUNAL,
    TRUNCATION_NOTICE,
    DocumentMetadata,
    DocumentPayload,
    JurisdictionList,
    SearchHit,
)
from openlaw.retrieval.context import ChunkKind, RetrievedChunk
from openlaw.retrieval.fetch import fetch_chunks_by_id
from openlaw.tribunals.index import TRIBUNALS_COLLECTION
from openlaw.retrieval.search import HIGH_COURT_CODES, chunk_from_point, search_many

logger = logging.getLogger(__name__)

#: Qdrant's scroll page size. Large enough that an ordinary judgment arrives
#: in one or two round trips, small enough that a request stays bounded.
SCROLL_PAGE = 256

#: The separator between assembled chunks. Part of the determinism contract:
#: changing it changes every previously verified citation.
CHUNK_SEPARATOR = "\n\n"

#: Which collection holds a judgment, given the source a caller named.
JUDGMENT_COLLECTIONS = {
    SOURCE_SC: SC_COLLECTION,
    SOURCE_HC: HC_COLLECTION,
    SOURCE_TRIBUNAL: TRIBUNALS_COLLECTION,
}
#: The inverse: which source a reassembled document is, by the collection it
#: came from. Built from the map above so the two cannot drift apart.
SOURCE_FOR_COLLECTION = {collection: source for source, collection in JUDGMENT_COLLECTIONS.items()}


class UnknownStateError(ValueError):
    """A state name the corpus holds no law for."""


class DocumentNotFoundError(LookupError):
    """No such provision or judgment."""


def source_for_chunk(chunk: RetrievedChunk) -> str:
    """Return the MCP source name a retrieved chunk belongs to.

    A statute is a statute. Among judgments, the discriminator is
    `court_code`: High Court judgments share one collection and carry the
    code of the court whose writ they run under, while a Supreme Court
    judgment carries none.
    """
    if chunk.kind == ChunkKind.PROVISION:
        return SOURCE_STATUTE
    if chunk.tribunal:
        return SOURCE_TRIBUNAL
    if chunk.court_code and chunk.court_code in HIGH_COURT_CODES:
        return SOURCE_HC
    return SOURCE_SC


def _hit_from_chunk(chunk: RetrievedChunk) -> SearchHit:
    source = source_for_chunk(chunk)
    is_statute = source == SOURCE_STATUTE
    return SearchHit(
        source=source,
        # A provision is addressed by its own chunk; a judgment by its case,
        # because reading one means reading all of its chunks.
        source_id=chunk.chunk_id if is_statute else (chunk.case_id or chunk.chunk_id),
        data_type=DATA_TYPE_LEGISLATION if is_statute else DATA_TYPE_CASE_LAW,
        title=chunk.title,
        snippet=chunk.text[:SNIPPET_CHARS],
        chunk_id=chunk.chunk_id,
        score=chunk.score,
        court_code=chunk.court_code,
        decision_date=chunk.decision_date,
        url=chunk.source_url,
        official_source=chunk.official_source,
        tribunal=chunk.tribunal,
    )


def search_indian_law(
    client: Any,
    embedder: Any,
    settings: Any,
    query: str,
    state: str | None = None,
    limit: int | None = None,
    statute_floor: int | None = None,
) -> tuple[SearchHit, ...]:
    """Search statutes and judgments, returning one hit per distinct source.

    `state` scopes the search to the High Courts whose writ runs there. An
    unrecognised name raises rather than quietly searching nationwide, which
    would answer a Kerala question with Delhi authority.

    Judgments are deduplicated by case. Several chunks of one judgment
    frequently match the same query, and returning them as separate results
    would spend the caller's limit re-listing one case instead of showing it
    others. The highest-ranked chunk is the one kept, so the snippet shown is
    the best passage the search found.
    """
    resolved_limit = max(1, min(limit or settings.mcp_default_limit, 25))
    resolved_floor = max(
        0, min(statute_floor if statute_floor is not None else settings.mcp_statute_floor, resolved_limit)
    )

    court_codes: tuple[str, ...] | None = None
    if state:
        if state_slug(state) is None:
            raise UnknownStateError(
                f"{state!r} is not a jurisdiction this corpus holds law for. "
                "Call list_indian_jurisdictions for the valid names."
            )
        court_codes = court_codes_for_state(state) or None

    chunks = search_many(
        client,
        settings.qdrant_url,
        queries=[(query, embedder.embed_query(query))],
        limit=resolved_limit,
        statute_floor=resolved_floor,
        court_codes=court_codes,
    )

    hits: dict[tuple[str, str], SearchHit] = {}
    for chunk in chunks:
        hit = _hit_from_chunk(chunk)
        key = (hit.source, hit.source_id)
        # search_many returns in rank order, so the first of a case wins.
        if key not in hits:
            hits[key] = hit
    return tuple(hits.values())


def _scroll_case_chunks(
    client: Any, qdrant_url: str, collection: str, case_id: str
) -> list[tuple[int, RetrievedChunk]]:
    """Return every chunk of `case_id`, paired with its payload chunk_index.

    The index is read from the raw payload rather than inferred, because it
    is the only field that states the order the judgment was written in;
    `chunk_id` sorts lexically, which puts chunk 10 before chunk 2.
    """
    found: list[tuple[int, RetrievedChunk]] = []
    offset: Any = None
    while True:
        body: dict[str, Any] = {
            "filter": {"must": [{"key": "case_id", "match": {"value": case_id}}]},
            "limit": SCROLL_PAGE,
            "with_payload": True,
            "with_vector": False,
        }
        if offset is not None:
            body["offset"] = offset
        response = client.post(
            f"{qdrant_url}/collections/{collection}/points/scroll", json=body
        )
        response.raise_for_status()
        result = response.json()["result"]
        for point in result.get("points") or []:
            chunk = chunk_from_point(point)
            if chunk is None:
                continue
            index = (point.get("payload") or {}).get("chunk_index")
            found.append((int(index) if index is not None else 0, chunk))
        offset = result.get("next_page_offset")
        if offset is None:
            return found


def _assemble_text(
    ordered: list[tuple[int, RetrievedChunk]], max_chars: int
) -> tuple[str, bool]:
    """Join chunks into one document, cutting cleanly if it is too long.

    Returns the text and whether anything was dropped. The cut lands on a
    paragraph boundary where one is available so a citation never ends
    mid-word, and the notice is appended inside the text so a reader sees
    the omission even though the payload stays citable.
    """
    joined = CHUNK_SEPARATOR.join(chunk.text for _, chunk in ordered)
    if len(joined) <= max_chars:
        return joined, False

    budget = max_chars - len(TRUNCATION_NOTICE)
    head = joined[:budget]
    boundary = max(head.rfind(CHUNK_SEPARATOR), head.rfind(" "))
    if boundary > budget // 2:
        head = head[:boundary]
    return head.rstrip() + TRUNCATION_NOTICE, True


#: How a judgment's own text opens: `Case: A versus B [citation] (year)`.
CAPTION_PREFIX = "Case:"


def _caption_from_text(text: str) -> str | None:
    """Pull the case caption out of a judgment's opening line, if it has one.

    The corpus does not carry a `title` on judgment chunks, but the text of
    the first chunk opens with the caption the court itself used. Reading it
    is the difference between a citation panel headed "MOTI RAM DEKA ETC.
    versus GENERAL MANAGER, N.E.F. RAILWAYS" and one headed "1963_INSC_244",
    and a reader checking a citation needs the former.

    Returns None rather than a guess when the line is not there, because a
    wrong case name on a citation is worse than an opaque one.
    """
    first_line = text.lstrip().split("\n", 1)[0].strip()
    if not first_line.startswith(CAPTION_PREFIX):
        return None
    caption = first_line[len(CAPTION_PREFIX) :].strip()
    return caption[:MAX_TITLE_CHARS] or None


def _title_for(case_id: str, ordered: list[tuple[int, RetrievedChunk]]) -> str:
    """Return a non-empty title, preferring what the judgment calls itself."""
    for _, chunk in ordered:
        if chunk.title:
            return chunk.title[:MAX_TITLE_CHARS]
    if ordered:
        caption = _caption_from_text(ordered[0][1].text)
        if caption:
            return caption
    for _, chunk in ordered:
        if chunk.decision_date:
            return f"{case_id} ({chunk.decision_date})"[:MAX_TITLE_CHARS]
    return case_id[:MAX_TITLE_CHARS]


def fetch_full_judgment(
    client: Any, qdrant_url: str, collection: str, case_id: str, max_chars: int
) -> DocumentPayload | None:
    """Reassemble one judgment from its chunks, or None if there are none."""
    found = _scroll_case_chunks(client, qdrant_url, collection, case_id)
    if not found:
        return None

    ordered = sorted(found, key=lambda pair: (pair[0], pair[1].chunk_id))
    text, truncated = _assemble_text(ordered, max_chars)
    if truncated:
        logger.info(
            "judgment truncated to fit the consumer's limit. case_id=%s chunks=%d",
            case_id,
            len(ordered),
        )

    first = next(
        (chunk for _, chunk in ordered if chunk.source_url),
        ordered[0][1],
    )
    # Explicit, never a fallback: defaulting an unrecognised collection to the
    # Supreme Court once labelled every tribunal decision as binding law.
    source = SOURCE_FOR_COLLECTION.get(collection)
    if source is None:
        raise ValueError(f"no OpenLaw source for collection {collection!r}")
    return DocumentPayload(
        source=source,
        source_id=case_id,
        data_type=DATA_TYPE_CASE_LAW,
        title=_title_for(case_id, ordered),
        text=text,
        # Always False: see DocumentPayload's docstring. The consumer rejects
        # a payload flagged truncated, and the notice is in the body.
        text_truncated=False,
        url=first.source_url or None,
        metadata=DocumentMetadata(
            case_id=case_id,
            court_code=first.court_code,
            decision_date=first.decision_date,
            judges=first.judges,
            tribunal=first.tribunal,
            chunk_count=len(ordered),
        ),
    )


def get_document(
    client: Any, settings: Any, source: str, source_id: str
) -> DocumentPayload:
    """Return a whole provision or judgment, by the ids a search hit carried."""
    if source == SOURCE_STATUTE:
        chunks = fetch_chunks_by_id(client, settings.qdrant_url, (source_id,))
        if not chunks:
            raise DocumentNotFoundError(f"no provision with chunk_id {source_id!r}")
        chunk = chunks[0]
        return DocumentPayload(
            source=SOURCE_STATUTE,
            source_id=source_id,
            data_type=DATA_TYPE_LEGISLATION,
            title=(chunk.title or source_id)[:MAX_TITLE_CHARS],
            text=chunk.text,
            text_truncated=False,
            url=chunk.source_url or None,
            official_source=chunk.official_source,
            metadata=DocumentMetadata(chunk_count=1),
        )

    collection = JUDGMENT_COLLECTIONS.get(source)
    if collection is None:
        raise ValueError(f"unknown source {source!r}")

    payload = fetch_full_judgment(
        client, settings.qdrant_url, collection, source_id, settings.mcp_max_document_chars
    )
    if payload is None:
        raise DocumentNotFoundError(f"no judgment with case_id {source_id!r}")
    return payload


def list_indian_jurisdictions() -> JurisdictionList:
    """Return exactly what `search_indian_law`'s `state` argument accepts.

    The slugs, not prettified display names. `state_slug` resolves a display
    name ("Tamil Nadu") and its slug ("tamil-nadu") to the same value, so a
    caller can pass either -- but only the slugs are a closed set this corpus
    can promise, and inventing display names from them would produce
    "Andaman Nicobar" for a jurisdiction nobody writes that way.

    A model reading this list can therefore scope a query without guessing,
    which is the alternative: an unrecognised state raises rather than
    silently searching nationwide.
    """
    return JurisdictionList(
        states=tuple(sorted(KNOWN_STATE_SLUGS)),
        high_courts=tuple(sorted(HIGH_COURTS)),
    )
