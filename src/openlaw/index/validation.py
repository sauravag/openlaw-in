"""Validation of indexed point payloads.

Enforces the product's core guarantee against the live index: every chunk carries
a government source URL and the corpus snapshot version.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse


@dataclass(frozen=True)
class ValidationReport:
    """The outcome of validating a set of indexed points."""

    checked: int
    missing_url: list[str] = field(default_factory=list)
    missing_version: list[str] = field(default_factory=list)

    @property
    def is_clean(self) -> bool:
        """True when no point is missing a URL or a corpus version."""
        return not self.missing_url and not self.missing_version


#: The host Vaquill serves its copy of each statute and regulator instrument
#: from (`pdf_url` in every `acts_india` payload). Trusted as a citation only
#: when no government URL exists, and always marked unofficial.
VAQUILL_HOSTED_HOST = "acts-india.vaquill.ai"


@dataclass(frozen=True)
class CitationUrl:
    """The link a passage cites, and whether it is the government's own page."""

    url: str
    official: bool


def _is_http_url(value: object) -> bool:
    """An absolute http(s) URL with a host -- not an id, not a script."""
    text = str(value or "").strip()
    try:
        parsed = urlparse(text)
    except ValueError:
        return False
    return parsed.scheme in ("http", "https") and bool(parsed.hostname)


def citation_url(payload: dict[str, Any]) -> CitationUrl | None:
    """What `payload` cites: its government URL, else Vaquill's hosted copy.

    Order matters. A real government page is always preferred and is the
    only thing called official. Failing that -- every MCA notification
    carries a bare id like "14300" as its `source_url`, and some regulator
    instruments have none at all -- the `pdf_url` Vaquill hosts is cited,
    but only from Vaquill's own https host, so a payload cannot smuggle an
    arbitrary link into a citation. Otherwise nothing is citable.
    """
    source = str(payload.get("source_url") or "").strip()
    if _is_http_url(source):
        return CitationUrl(source, official=True)
    hosted = str(payload.get("pdf_url") or "").strip()
    parsed = urlparse(hosted) if hosted else None
    if parsed and parsed.scheme == "https" and parsed.hostname == VAQUILL_HOSTED_HOST:
        return CitationUrl(hosted, official=False)
    return None


def has_source_url(payload: dict[str, Any]) -> bool:
    """True when `payload` has something a reader can follow (`citation_url`).

    The single definition of "citable", shared by the validation gate and by the
    sparse rebuild, which excludes un-citable provisions from the retrieval
    collection entirely. It used to accept any non-blank `source_url`, which
    let 46,480 MCA passages through with a bare id for a link.
    """
    return citation_url(payload) is not None


def validate_payloads(points: Iterable[dict[str, Any]]) -> ValidationReport:
    """Validate that every point in `points` carries a URL and corpus version."""
    checked = 0
    missing_url: list[str] = []
    missing_version: list[str] = []

    for point in points:
        checked += 1
        payload = point.get("payload") or {}
        identifier = str(payload.get("chunk_id") or point.get("id") or "<unknown>")

        if not has_source_url(payload):
            missing_url.append(identifier)

        version = payload.get("corpus_version")
        if not version or not str(version).strip():
            missing_version.append(identifier)

    return ValidationReport(
        checked=checked, missing_url=missing_url, missing_version=missing_version
    )
