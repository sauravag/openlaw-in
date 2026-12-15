"""Tribunal decisions in search, in the prompt, in the API and over MCP.

A tribunal decision is a judgment (an adjudicated decision with a `case_id`)
that carries the `tribunal` it came from. It never binds the reader: it is
always PERSUASIVE, and it is never described to the model as a High Court.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from openlaw.answers.prompts import (
    PERSUASIVE_HEADING_PREFIX,
    TRIBUNAL_HEADING,
    TRIBUNAL_INSTRUCTION,
    build_context_message,
)
from openlaw.answers.validate import _build_sources
from openlaw.answers.schema import Claim
from openlaw.api.schemas import SourceCard
from openlaw.mcp.schemas import SOURCE_TRIBUNAL
from openlaw.mcp.service import source_for_chunk
from openlaw.retrieval.context import Authority, ChunkKind, RetrievalContext, RetrievedChunk
from openlaw.retrieval.search import authority_for, chunk_from_point, search
from openlaw.tribunals.index import TRIBUNALS_COLLECTION

VIEW = "https://cis.drt.gov.in/drtlive/view-document/L3VwbG9hZHMvZHJ0L3gucGRm"


def _tribunal_payload(**extra: Any) -> dict[str, Any]:
    return {
        "chunk_id": "drat:abababababababab:0",
        "case_id": "drat:abababababababab",
        "text": "The pre-deposit under Section 18 is mandatory; it can be reduced, not waived.",
        "source_url": VIEW,
        "title": "PC JEWELLER LTD v. STATE BANK OF INDIA & ORS.",
        "tribunal_name": "DEBT RECOVERY APPELLATE TRIBUNAL - DELHI",
        "forum": "drat",
        "decision_date": "2025-10-07",
        "judges": ["Justice Anil Kumar Srivastava"],
        **extra,
    }


def _tribunal_chunk() -> RetrievedChunk:
    chunk = chunk_from_point({"score": 0.9, "payload": _tribunal_payload()})
    assert chunk is not None
    return chunk


class TestChunk:
    def test_a_tribunal_point_is_a_judgment_that_names_its_tribunal(self) -> None:
        chunk = _tribunal_chunk()

        assert chunk.kind is ChunkKind.JUDGMENT
        assert chunk.tribunal == "DEBT RECOVERY APPELLATE TRIBUNAL - DELHI"
        assert chunk.official_source is True, "the tribunal's own public page"

    def test_it_never_binds_whatever_the_jurisdiction(self) -> None:
        # Without this, a tribunal chunk (no court_code) would be taken for a
        # Supreme Court judgment, which binds nationwide.
        chunk = _tribunal_chunk()

        assert authority_for(chunk, None) is Authority.PERSUASIVE
        assert authority_for(chunk, ("7_26",)) is Authority.PERSUASIVE

    def test_a_high_court_chunk_has_no_tribunal(self) -> None:
        hc = chunk_from_point({"score": 0.5, "payload": {"chunk_id": "h", "case_id": "H1", "text": "t", "source_url": "https://x.gov.in/h", "court_code": "3_22"}})
        assert hc is not None and hc.tribunal is None


class _Client:
    def __init__(self, missing: set[str] = frozenset()) -> None:
        self.missing = missing
        self.urls: list[str] = []

    def post(self, url: str, json: dict[str, Any], timeout: float) -> Any:
        self.urls.append(url)
        collection = url.split("/collections/")[1].split("/")[0]
        if collection in self.missing:
            request = httpx.Request("POST", url)
            return _Response(404, request)
        points = [{"score": 0.8, "payload": _tribunal_payload()}] if collection == TRIBUNALS_COLLECTION else []
        return _Response(200, None, points)


class _Response:
    def __init__(self, status: int, request: Any, points: list | None = None) -> None:
        self.status_code = status
        self._request = request
        self._points = points or []

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise httpx.HTTPStatusError("missing", request=self._request, response=httpx.Response(self.status_code, request=self._request))

    def json(self) -> dict[str, Any]:
        return {"result": {"points": self._points}}


class TestSearch:
    def test_tribunals_are_searched_and_come_back_persuasive(self) -> None:
        client = _Client()

        hits = search(client, "http://q", "pre-deposit under section 18", [0.1] * 4, limit=5)

        assert any(TRIBUNALS_COLLECTION in url for url in client.urls)
        tribunal = [h for h in hits if h.tribunal]
        assert tribunal and all(h.authority is Authority.PERSUASIVE for h in tribunal)

    def test_a_deployment_without_the_collection_still_searches(self) -> None:
        client = _Client(missing={TRIBUNALS_COLLECTION})

        hits = search(client, "http://q", "pre-deposit", [0.1] * 4, limit=5)

        assert not [h for h in hits if h.tribunal]

    def test_a_missing_core_collection_still_fails_loudly(self) -> None:
        from openlaw.retrieval.search import ACTS_INDIA_V1

        with pytest.raises(httpx.HTTPStatusError):
            search(_Client(missing={ACTS_INDIA_V1}), "http://q", "x", [0.1] * 4, limit=5)


class TestPrompt:
    def test_tribunal_decisions_get_their_own_block_never_the_high_court_one(self) -> None:
        context = RetrievalContext(query="q", chunks=(_tribunal_chunk().model_copy(update={"authority": Authority.PERSUASIVE}),))

        message = str(build_context_message(context))

        assert TRIBUNAL_HEADING in message and TRIBUNAL_INSTRUCTION in message
        assert PERSUASIVE_HEADING_PREFIX not in message, "a tribunal is not another State's High Court"
        assert "DEBT RECOVERY APPELLATE TRIBUNAL - DELHI" in message


class TestApi:
    def test_the_source_card_names_the_tribunal(self) -> None:
        chunk = _tribunal_chunk().model_copy(update={"authority": Authority.PERSUASIVE})
        context = RetrievalContext(query="q", chunks=(chunk,))

        source = _build_sources((Claim(text="Pre-deposit is mandatory.", chunk_ids=(chunk.chunk_id,)),), context)[0]
        card = SourceCard(**{k: v for k, v in source.model_dump().items() if k in SourceCard.model_fields})

        assert source.tribunal == card.tribunal == "DEBT RECOVERY APPELLATE TRIBUNAL - DELHI"
        assert card.authority is Authority.PERSUASIVE


class TestMcp:
    def test_a_tribunal_chunk_is_its_own_mcp_source(self) -> None:
        assert source_for_chunk(_tribunal_chunk()) == SOURCE_TRIBUNAL == "openlaw_tribunal"


class TestIssuer:
    CAT_RULE = {
        "chunk_id": "REG_TRIB_CAT_211procedurerules1987_s015",
        "text": "Act: 211 Procedure Rules 1987 (1987) | India | Regulatory | In Force\nSection 15: Action on application for default.",
        "source_url": "https://acts-india.vaquill.ai/REG_TRIB_CAT_211procedurerules1987/act.pdf",
        "title": "211 Procedure Rules 1987",
        "category": "regulatory",
        "department": "trib-cat",
        "ministry": "TRIB-CAT",
    }

    def test_a_regulator_chunk_carries_its_issuer(self) -> None:
        chunk = chunk_from_point({"score": 0.5, "payload": self.CAT_RULE})
        assert chunk is not None and chunk.issuer == "Central Administrative Tribunal"

    def test_the_model_is_told_who_issued_the_rule(self) -> None:
        chunk = chunk_from_point({"score": 0.5, "payload": self.CAT_RULE})
        message = str(build_context_message(RetrievalContext(query="q", chunks=(chunk,))))
        assert "(Central Administrative Tribunal: 211 Procedure Rules 1987)" in message

    def test_the_source_card_carries_the_issuer(self) -> None:
        chunk = chunk_from_point({"score": 0.5, "payload": self.CAT_RULE})
        context = RetrievalContext(query="q", chunks=(chunk,))
        source = _build_sources((Claim(text="Restoration within 30 days.", chunk_ids=(chunk.chunk_id,)),), context)[0]
        assert source.issuer == "Central Administrative Tribunal"
        assert SourceCard(chunk_id="x", source_url="https://x.gov.in", kind=ChunkKind.PROVISION, issuer=source.issuer).issuer == source.issuer
