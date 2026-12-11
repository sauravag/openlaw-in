"""The OCR page budget: an operator spend rail, charged before the spend.

Uploading costs no quota, by design. The consequence is that paid OCR needs
its own bound, because a scan is read one model call per page and the per-IP
burst window is a rate rather than a budget -- in-memory, reset on restart,
roughly 30 uploads a minute. At 100 pages each that is real money a minute
from one caller.

These tests pin the two properties that make the rail worth having: pages
are reserved from the count that was actually rendered BEFORE anything is
read, and a document no budget can cover is refused whole rather than read
in part.
"""

import io
from datetime import date

import pytest
from pypdf import PdfWriter
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from openlaw.config import Settings
from openlaw.db.conversations import Owner
from openlaw.db.models import Base, OcrPageUsage
from openlaw.db.ocr_budget import (
    GLOBAL_SCOPE,
    ocr_budgets,
    owner_scope,
    reserve_ocr_pages,
)
from openlaw.documents.extract import ExtractionError
from openlaw.api.turns import durable_ocr_reserve
from openlaw.documents.store import _pages_for
from openlaw.documents.vision_ocr import VisionOcr


@pytest.fixture
def session() -> Session:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as open_session:
        yield open_session


def _settings(**overrides) -> Settings:
    return Settings(vaquill_root="/tmp/v", kanoongpt_root="/tmp/k", **overrides)


def _used(session: Session, scope: str) -> int:
    return session.execute(
        select(OcrPageUsage.pages_used).where(OcrPageUsage.scope == scope)
    ).scalar_one_or_none() or 0


def _blank_pdf() -> bytes:
    """A real PDF with no text layer -- what a scan looks like to `pypdf`.

    Fake bytes like `b"%PDF-scan"` raise `corrupt` instead, which never
    reaches the OCR fallback: only `no_text` does.
    """
    writer = PdfWriter()
    writer.add_blank_page(width=595, height=842)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


TODAY = date.today()


class TestReserving:
    def test_pages_within_budget_are_charged(self, session: Session) -> None:
        assert reserve_ocr_pages(session, {GLOBAL_SCOPE: (100, TODAY)}, 30) is True
        assert _used(session, GLOBAL_SCOPE) == 30

    def test_a_request_over_the_budget_is_refused_whole(self, session: Session) -> None:
        # Not partially charged, and not partially served: half a legal
        # document read confidently is worse than one not read at all.
        reserve_ocr_pages(session, {GLOBAL_SCOPE: (100, TODAY)}, 90)

        assert reserve_ocr_pages(session, {GLOBAL_SCOPE: (100, TODAY)}, 20) is False
        assert _used(session, GLOBAL_SCOPE) == 90, "nothing was consumed by the refusal"

    def test_exactly_filling_the_budget_is_allowed(self, session: Session) -> None:
        assert reserve_ocr_pages(session, {GLOBAL_SCOPE: (100, TODAY)}, 100) is True
        assert reserve_ocr_pages(session, {GLOBAL_SCOPE: (100, TODAY)}, 1) is False

    def test_a_failing_scope_leaks_nothing_from_the_scopes_that_passed(
        self, session: Session
    ) -> None:
        """The reason reserving is all-or-nothing across scopes.

        Charging the global ceiling and then failing the per-owner one would
        leak pages from the deployment's budget on every refusal. Over a day
        of refusals that is itself a denial of service -- the global budget
        drained by uploads nobody was ever allowed to read.
        """
        budgets = {GLOBAL_SCOPE: (1_000, TODAY), "anon:tok": (10, TODAY)}

        assert reserve_ocr_pages(session, budgets, 50) is False
        assert _used(session, GLOBAL_SCOPE) == 0, "the global budget was not touched"
        assert _used(session, "anon:tok") == 0

    def test_zero_pages_touches_nothing(self, session: Session) -> None:
        # Nothing rendered, so nothing will be read and nothing is owed.
        assert reserve_ocr_pages(session, {GLOBAL_SCOPE: (100, TODAY)}, 0) is True
        assert _used(session, GLOBAL_SCOPE) == 0

    def test_separate_periods_have_separate_budgets(self, session: Session) -> None:
        yesterday = date(2026, 1, 1)
        reserve_ocr_pages(session, {GLOBAL_SCOPE: (100, yesterday)}, 100)

        assert reserve_ocr_pages(session, {GLOBAL_SCOPE: (100, TODAY)}, 100) is True


class TestScopes:
    def test_a_subject_and_a_cookie_token_cannot_collide(self) -> None:
        # Prefixed by kind, so an anonymous token that happens to equal a
        # Supabase subject cannot share that account's budget.
        assert owner_scope("abc", None) != owner_scope(None, "abc")

    def test_both_budgets_apply_to_one_caller(self) -> None:
        budgets = ocr_budgets(Owner(user_id="u1", anon_token=None), _settings())

        assert set(budgets) == {GLOBAL_SCOPE, "user:u1"}
        global_limit, global_period = budgets[GLOBAL_SCOPE]
        owner_limit, owner_period = budgets["user:u1"]
        assert global_period == date.today(), "the global ceiling is per DAY"
        assert owner_period == date.today().replace(day=1), "per owner it is monthly"
        assert global_limit == 2_000
        assert owner_limit == 300


class TestReadingIsNeverPaidForBeforeItIsReserved:
    """The ordering, proved by whether the model was asked to read."""

    OWNER = Owner(user_id=None, anon_token="tok")

    @staticmethod
    def _ocr(reads: list[int]) -> VisionOcr:
        return VisionOcr(
            render=lambda data, content_type: (b"p",) * 40,
            read=lambda images: reads.append(len(images)) or (),
        )

    def test_an_unaffordable_scan_is_never_read(self) -> None:
        reads: list[int] = []

        with pytest.raises(ExtractionError) as exc_info:
            _pages_for(
                self.OWNER,
                _blank_pdf(),
                "application/pdf",
                _settings(),
                self._ocr(reads),
                reserve_ocr=lambda owner, pages: False,
            )

        assert exc_info.value.reason == "ocr_budget_exhausted"
        assert reads == [], "40 pages were rendered locally but never read"

    def test_an_affordable_scan_is_read_and_reserved_for_what_rendered(self) -> None:
        reads: list[int] = []
        reserved: list[int] = []

        with pytest.raises(ExtractionError):
            # Reading returns nothing, so the original `no_text` refusal
            # stands -- but the pages were reserved and the read happened.
            _pages_for(
                self.OWNER,
                _blank_pdf(),
                "application/pdf",
                _settings(),
                self._ocr(reads),
                reserve_ocr=lambda owner, pages: reserved.append(pages) or True,
            )

        assert reserved == [40], "charged the count that actually rendered"
        assert reads == [40], "and only then read them"


class TestAReservationOutlivesTheUploadThatPaidForIt:
    """`durable_audit`'s ruling, applied to money.

    The first version of this budget reserved pages on the request's own
    session. That reservation is discarded whenever the upload is -- and the
    upload most likely to be rolled back is a scan the model could not read,
    which is exactly the one that already cost money. The budget forgets the
    spend precisely when it matters, and the same file can be uploaded
    forever.

    Proved by INDEPENDENCE -- a concurrent session seeing the reservation
    before the request has committed anything -- rather than by rolling the
    request back and looking afterwards. Two earlier attempts at this test
    were worthless: the first read `pages_used` from the same uncommitted
    session that would later discard it, and the second was masked by
    `Session.begin_nested()` autobeginning (and so committing) a transaction
    on a session that had none, which is never the case in production, where
    `store_document` has already read rows before it reserves anything.
    """

    @staticmethod
    def _factory(tmp_path):
        from contextlib import contextmanager

        engine = create_engine(f"sqlite:///{tmp_path / 'budget.sqlite'}")
        Base.metadata.create_all(engine)

        @contextmanager
        def session_factory():
            with Session(engine) as open_session:
                yield open_session

        return engine, session_factory

    def test_the_reservation_is_committed_independently_of_the_request(
        self, tmp_path
    ) -> None:
        engine, session_factory = self._factory(tmp_path)
        reserve = durable_ocr_reserve(session_factory, _settings())
        owner = Owner(user_id=None, anon_token="tok")

        with session_factory() as request_session:
            # Production shape: the request's transaction is already live,
            # because the conversation was read before any OCR happened.
            request_session.execute(select(OcrPageUsage.id)).all()

            assert reserve(owner, 25) is True

            with Session(engine) as concurrent:
                assert _used(concurrent, GLOBAL_SCOPE) == 25, (
                    "another connection must see the spend already, or it is "
                    "riding on the request's transaction"
                )
            request_session.rollback()

        with Session(engine) as fresh:
            assert _used(fresh, GLOBAL_SCOPE) == 25
            assert _used(fresh, "anon:tok") == 25

    def test_the_charge_is_visible_at_once_which_is_why_it_needs_its_own_session(
        self, tmp_path
    ) -> None:
        """The contract, written down because getting it wrong costs money.

        `reserve_ocr_pages` commits. That is what makes the spend durable,
        and it is also why it must never be handed the session an upload is
        running on -- it would commit that upload's partial work. The
        alternative (a SAVEPOINT, caller commits) was tried and was wrong
        both ways round: releasing the savepoint committed the caller's
        transaction anyway, and where it did not, the reservation vanished
        with the request that paid for it.
        """
        engine, session_factory = self._factory(tmp_path)
        owner = Owner(user_id=None, anon_token="tok")

        with session_factory() as budget_session:
            assert reserve_ocr_pages(
                budget_session, ocr_budgets(owner, _settings()), 25
            ) is True

            with Session(engine) as concurrent:
                assert _used(concurrent, GLOBAL_SCOPE) == 25, (
                    "committed, so no later rollback can forget the spend"
                )

    def test_a_refused_reservation_is_not_committed_either(self, tmp_path) -> None:
        _engine, session_factory = self._factory(tmp_path)
        reserve = durable_ocr_reserve(session_factory, _settings(ocr_pages_per_day=10))

        assert reserve(Owner(user_id=None, anon_token="tok"), 40) is False

        with session_factory() as fresh:
            assert _used(fresh, GLOBAL_SCOPE) == 0, "a refusal charges nothing"


class TestTheLogsDoNotCarryAnIdentity:
    """A budget refusal must not write who was refused into the logs.

    `scope` is an identity: `anon:<token>` is the cookie that ties a person
    to the documents they uploaded. Logging it would let anyone reading the
    logs correlate uploads to one person, which is the same reason
    `openlaw.answers.document_analysis` logs an error's type rather than the
    error itself.
    """

    def test_a_refusal_logs_the_kind_and_never_the_token(
        self, session: Session, caplog
    ) -> None:
        import logging

        token = "s3cr3t-anon-cookie-value"
        reserve_ocr_pages(session, {f"anon:{token}": (5, TODAY)}, 1)

        with caplog.at_level(logging.WARNING):
            assert reserve_ocr_pages(session, {f"anon:{token}": (5, TODAY)}, 99) is False

        logged = " ".join(record.getMessage() for record in caplog.records)
        assert "ocr budget exhausted" in logged, "the refusal is still recorded"
        assert token not in logged, "the identity must not reach the logs"
        assert "scope_kind=anon" in logged, "but its kind is useful and safe"
