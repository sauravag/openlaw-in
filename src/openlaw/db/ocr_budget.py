"""OCR page budgets: the operator's spend rail for reading scans.

Uploading costs no quota. That is a product decision -- metering two
different things from one counter made the balance on screen unreadable, and
charging for an upload taxed the one action this product exists to support
(`openlaw.api.artifacts.upload_document`). The consequence is that paid OCR
needs a bound of its own, because a scanned document is read by the model
page by page and the per-IP burst window is a rate, not a budget: in-memory,
reset on restart, and roughly 30 uploads a minute.

Two budgets, one mechanism (`openlaw.db.models.OcrPageUsage`):

- **Global, per day.** The ceiling that actually bounds spend. No caller can
  escape it by clearing a cookie or signing out.
- **Per identity, per month.** Not a spend ceiling, because an anonymous
  cookie is cheap to discard. It exists so one caller cannot drain the
  global budget and refuse everybody else -- the availability failure a
  global-only cap invites.

**Pages are reserved from the count that was actually rendered, before any
model call.** That ordering is the whole point and it is why rendering and
reading are separate steps in `openlaw.documents.vision_ocr`: an earlier
attempt at this priced pages by reading the count ahead of time with pypdf
while OCR rendered with pymupdf, which is a parser differential -- a PDF the
two libraries count differently bills the smaller number and renders the
larger. Rendering IS the count here, so there is nothing to disagree with.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from datetime import date
from typing import TYPE_CHECKING

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from openlaw.db.models import OcrPageUsage

if TYPE_CHECKING:  # pragma: no cover
    from openlaw.config import Settings
    from openlaw.db.conversations import Owner

logger = logging.getLogger(__name__)

#: The scope key for the deployment-wide daily ceiling.
GLOBAL_SCOPE = "global"


def owner_scope(user_id: str | None, anon_token: str | None) -> str:
    """Return the per-identity budget scope for one caller.

    Prefixed by kind so a Supabase subject and an anonymous cookie token can
    never collide in the same key space, and keyed by identity rather than IP
    for the reason `openlaw.api.routes`'s module docstring gives: shared
    addresses are the norm here, and an IP-keyed budget would have one person
    exhaust a cybercafe's.
    """
    if user_id is not None:
        return f"user:{user_id}"
    return f"anon:{anon_token}"


def _scope_kind(scope: str) -> str:
    """Return a scope's KIND, which is all a log line may say about it.

    `scope` carries an identity: `anon:<token>` is the cookie that ties a
    person to the documents they uploaded, and logging it would let anybody
    reading the logs correlate uploads to one person -- the same rule
    `openlaw.answers.document_analysis` follows when it logs an error's type
    instead of the error, because the value carried document text.

    The kind is what a log reader actually needs: whether the deployment's
    own ceiling was hit, or one caller's.
    """
    return scope.split(":", 1)[0]


def _ensure_row(session: Session, scope: str, period: date) -> None:
    """Create `scope`'s row for `period` if it is missing.

    Mirrors `openlaw.db.quota._ensure_usage_row`, including why the
    `IntegrityError` is swallowed: two concurrent first-reads of the period
    can both find no row, only one can win the unique constraint, and the
    loser's row now exists anyway. Correctness lives in the conditional
    UPDATE below, not here.
    """
    existing = session.execute(
        select(OcrPageUsage.id).where(
            OcrPageUsage.scope == scope, OcrPageUsage.period == period
        )
    ).first()
    if existing is not None:
        return

    # A SAVEPOINT so a lost insert race does not discard the scopes this
    # call has already charged: a bare `session.rollback()` here would.
    try:
        with session.begin_nested():
            session.add(OcrPageUsage(scope=scope, period=period, pages_used=0))
    except IntegrityError:
        # The row the insert wanted now exists, put there by the concurrent
        # writer that won the unique constraint. The conditional UPDATE is
        # what enforces the limit, not this function.
        pass


def _charge(session: Session, scope: str, period: date, pages: int, limit: int) -> bool:
    """Add `pages` to one scope's counter, or return False.

    One conditional UPDATE with the limit in the WHERE clause, exactly as
    `openlaw.db.quota.consume_quota` does it, so the check and the increment
    cannot be separated by another transaction and a budget can never be
    half-consumed.
    """
    _ensure_row(session, scope, period)
    result = session.execute(
        update(OcrPageUsage)
        .where(
            OcrPageUsage.scope == scope,
            OcrPageUsage.period == period,
            OcrPageUsage.pages_used + pages <= limit,
        )
        .values(pages_used=OcrPageUsage.pages_used + pages)
        .returning(OcrPageUsage.pages_used)
    )
    return result.first() is not None


def reserve_ocr_pages(
    session: Session,
    budgets: Mapping[str, tuple[int, date]],
    pages: int,
) -> bool:
    """Reserve `pages` against every budget, commit, and say whether it fit.

    **This commits, so it must be given a session of its own.** Use
    `openlaw.api.turns.durable_ocr_reserve`, which is the only intended
    caller, and never hand it the session an upload is running on.

    Committing here rather than leaving it to the caller is deliberate, and
    it is `durable_audit`'s ruling applied to money. A reservation that
    lives on the request's transaction is discarded whenever the upload is
    -- and the upload most likely to be rolled back is a scan the model
    could not read, which is exactly the one that already cost money. The
    budget would forget the spend precisely when it mattered, and the same
    file could be uploaded forever.

    An earlier version took a SAVEPOINT instead and let the caller commit.
    That was wrong twice over: releasing the savepoint turned out to commit
    the caller's whole transaction, so a function whose job is to count
    pages was silently committing an upload's partial work; and when it did
    not, the reservation rode on the request's transaction and vanished
    with it.

    Every budget must have room. A document nobody can afford to read is
    refused whole rather than read in part, because a legal document
    summarised from half its pages is worse than one not read at all. On a
    refusal nothing is charged -- charging the global ceiling and then
    failing the per-owner budget would leak pages from the deployment's
    allowance on every refusal, which over a day of refusals is a denial of
    service in itself.

    `pages <= 0` is True without touching the database: nothing was
    rendered, so nothing will be read and nothing is owed.
    """
    if pages <= 0:
        return True

    try:
        for scope, (limit, period) in budgets.items():
            if not _charge(session, scope, period, pages, limit):
                session.rollback()
                logger.warning(
                    "ocr budget exhausted. scope_kind=%s pages=%d limit=%d",
                    _scope_kind(scope),
                    pages,
                    limit,
                )
                return False
    except Exception:
        session.rollback()
        raise

    session.commit()
    return True


def ocr_budgets(owner: "Owner", settings: "Settings") -> dict[str, tuple[int, date]]:
    """Return the budgets one caller's OCR must fit inside.

    Two, for two different failures. The global daily ceiling bounds what
    this deployment can spend and nobody can escape it. The per-identity
    monthly figure is not a spend ceiling -- an anonymous cookie is cheap to
    discard -- but without it one caller could drain the global budget and
    refuse everybody else, turning a cost problem into an availability one.
    """
    today = date.today()
    return {
        GLOBAL_SCOPE: (settings.ocr_pages_per_day, today),
        owner_scope(owner.user_id, owner.anon_token): (
            settings.ocr_pages_per_month_per_owner,
            today.replace(day=1),
        ),
    }
