"""ocr page usage

An operator-side spend rail for OCR. Uploading costs no quota (that is a
product decision -- see `openlaw.api.artifacts.upload_document`), and a
scanned document is read by the model one paid call per page, so without
this the only bound on OCR is the per-IP burst window: in-memory, reset on
restart, and roughly 30 uploads a minute.

Two budgets share this table, keyed by `scope` -- `'global'` per day, and
`'user:<subject>'`/`'anon:<token>'` per month. See
`openlaw.db.ocr_budget` for why both are needed and why neither is keyed
by IP.

Revision ID: d4a8c1e95f72
Revises: c3f71a2b84d0
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "d4a8c1e95f72"
down_revision: Union[str, Sequence[str], None] = "c3f71a2b84d0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "ocr_page_usage",
        sa.Column("id", sa.String(length=36), primary_key=True, nullable=False),
        sa.Column("scope", sa.String(length=128), nullable=False),
        sa.Column("period", sa.Date(), nullable=False),
        sa.Column("pages_used", sa.Integer(), nullable=False, server_default="0"),
        sa.UniqueConstraint("scope", "period", name="uq_ocr_page_usage_scope_period"),
        sa.CheckConstraint("pages_used >= 0", name="ck_ocr_page_usage_pages_nonnegative"),
    )
    op.create_index("ix_ocr_page_usage_scope", "ocr_page_usage", ["scope"])


def downgrade() -> None:
    # Dropping this removes the only persisted bound on OCR spend; the
    # in-memory burst window is a rate, not a budget.
    op.drop_index("ix_ocr_page_usage_scope", table_name="ocr_page_usage")
    op.drop_table("ocr_page_usage")
