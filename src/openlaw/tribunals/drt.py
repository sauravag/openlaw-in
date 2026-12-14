"""Debts Recovery Tribunals (DRT) and their Appellate Tribunals (DRAT).

What the public API at https://drt.gov.in/drtapi returns, turned into
`DecisionRecord`s, and where each decision's PDF can be fetched. Pure parsing:
every request goes through `openlaw.tribunals.crawl.PoliteClient`, in the
pilot script, never from here.

**Where the PDF is.** The API's `dailyOrderPdf` link,
`cis.drt.gov.in/drtlive/view-document/<base64 path>`, opens a JavaScript
viewer rather than a file. That viewer fetches the document itself from
`cis.drt.gov.in/drtlive2.0/api/view-pdf?path=<base64 of "/uploads/drt/...">`
(read from the site's own `main-*.js`, 2026-12-13). It is public: no login,
token or CAPTCHA -- the only CAPTCHA in that application guards the filing
login, which this never touches. `pdf_fetch_url` builds that URL, and only
for a path under `/uploads/drt/` on the DRT host, so a tampered API row
cannot point the crawler anywhere else.

**What is cited.** The viewer page (`source_url`), over https: it is the
tribunal's own public page for the decision, and what a reader can open.
"""

from __future__ import annotations

import base64
import binascii
import html
from dataclasses import dataclass
from datetime import date
from typing import Any
from urllib.parse import quote, urlparse

API_BASE = "https://drt.gov.in/drtapi/"
REGISTRY_ENDPOINT = API_BASE + "getDrtDratScheamName"
DRAT_ORDERS_ENDPOINT = API_BASE + "getDratOrderJudgementReportFromToDate"

DOCUMENT_HOST = "cis.drt.gov.in"
_VIEW_PREFIX = "/drtlive/view-document/"
_PDF_ENDPOINT = f"https://{DOCUMENT_HOST}/drtlive2.0/api/view-pdf"
_UPLOAD_ROOT = "/uploads/drt/"

#: `dratDailyFinalOrderId`: 1 is daily orders (procedural order sheets),
#: 2 is final judgments -- the reasoned decisions the plan indexes.
DRAT_DAILY_ORDER = 1
DRAT_FINAL_ORDER = 2

#: Registry ids from 100 up are the five Appellate Tribunals.
_FIRST_APPELLATE_ID = 100


@dataclass(frozen=True)
class Tribunal:
    id: int
    name: str

    @property
    def appellate(self) -> bool:
        return self.id >= _FIRST_APPELLATE_ID


@dataclass(frozen=True)
class DecisionRecord:
    """One tribunal decision, as listed: who, when, and where its PDF is."""

    forum: str
    tribunal_id: int
    tribunal_name: str
    diary_number: str
    case_number: str
    applicant: str
    respondent: str
    pronounced_by: str
    #: ISO date. The API calls the field `dateoffiling`, but for a final
    #: order it is the date of the order (checked against the judgment's own
    #: "pronounced ... on this the 7th Day of October, 2025").
    order_date: str
    source_url: str
    item_no: str


def parse_registry(payload: Any) -> tuple[Tribunal, ...]:
    """The 44 tribunals (39 DRTs, 5 DRATs) the API knows."""
    if not isinstance(payload, list) or not payload:
        raise ValueError("DRT registry response is not a non-empty list")
    return tuple(
        Tribunal(id=int(row["schemeNameDrtId"]), name=str(row["SchemaName"]).strip())
        for row in payload
    )


def parse_final_orders(payload: Any, tribunal_id: int, tribunal_name: str) -> tuple[DecisionRecord, ...]:
    """Decision records from one date-range response. An error or empty response is none."""
    if not isinstance(payload, list):
        return ()
    records = []
    for row in payload:
        view = _clean(row.get("dailyOrderPdf"))
        if not view:
            continue
        records.append(
            DecisionRecord(
                forum="drat" if tribunal_id >= _FIRST_APPELLATE_ID else "drt",
                tribunal_id=tribunal_id,
                tribunal_name=tribunal_name,
                diary_number=_clean(row.get("diaryno")),
                case_number=_clean(row.get("applicantno")),
                applicant=_clean(row.get("applicantName")),
                respondent=_clean(row.get("respondentName")),
                pronounced_by=_clean(row.get("pronouncedBy")),
                order_date=_iso_date(_clean(row.get("dateoffiling"))),
                source_url=_https(view),
                item_no=_clean(row.get("item_no")),
            )
        )
    return tuple(records)


def pdf_fetch_url(view_document_url: str) -> str:
    """The public URL the DRT viewer itself loads the PDF from.

    Raises ValueError unless `view_document_url` is a DRT viewer link whose
    path decodes to a file under `/uploads/drt/`.
    """
    parsed = urlparse(view_document_url)
    if parsed.hostname != DOCUMENT_HOST or not parsed.path.startswith(_VIEW_PREFIX):
        raise ValueError("not a DRT view-document link")
    encoded = parsed.path[len(_VIEW_PREFIX):]
    try:
        path = base64.b64decode(encoded + "=" * (-len(encoded) % 4), validate=True).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError) as error:
        raise ValueError("view-document path is not base64") from error
    if not path.startswith(_UPLOAD_ROOT) or ".." in path.split("/"):
        raise ValueError("view-document path is outside the DRT uploads")
    token = base64.b64encode(path.encode("utf-8")).decode("ascii")
    return f"{_PDF_ENDPOINT}?path={quote(token, safe='')}"


def _clean(value: Any) -> str:
    """Trimmed text with HTML entities decoded (the API returns `&amp;`)."""
    return html.unescape(str(value or "")).strip()


def _iso_date(value: str) -> str:
    """`7/10/2025` (day/month/year) -> `2025-10-07`; anything else -> ``."""
    try:
        day, month, year = (int(part) for part in value.split("/"))
        return date(year, month, day).isoformat()
    except ValueError:
        return ""


def _https(url: str) -> str:
    """The API hands out http links to a host that serves https."""
    return "https://" + url[len("http://"):] if url.startswith("http://") else url
