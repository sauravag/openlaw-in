"""deleted accounts tombstone

A deleted account could be recreated by a token that was still valid: the
`users` row was gone, and `openlaw.api.auth.upsert_user` creates one when it
finds none (test-suite review 2026-12-05, finding 3.5). This table records
the erased subject so the create path can refuse.

Holds the opaque Supabase subject id and a timestamp, nothing else -- see
`openlaw.db.models.DeletedAccount` for why keeping an email here would
defeat the erasure it exists to protect.

Revision ID: c3f71a2b84d0
Revises: 58ac69b73a39
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c3f71a2b84d0"
down_revision: Union[str, Sequence[str], None] = "58ac69b73a39"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "deleted_accounts",
        sa.Column("user_id", sa.String(length=36), primary_key=True, nullable=False),
        sa.Column(
            "deleted_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    # Dropping this re-opens finding 3.5 for any token still unexpired at
    # the time of the downgrade.
    op.drop_table("deleted_accounts")
