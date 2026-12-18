"""message guidance

Stores the "What you can do" guidance (`openlaw.answers.guidance.Guidance`)
beside each assistant message, so a reloaded conversation shows it again.
A nullable column with no backfill: turns stored before this change simply
have no guidance and render as they always did.

Revision ID: f1c9a3d27b64
Revises: e7b2f4a91c35
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "f1c9a3d27b64"
down_revision: Union[str, Sequence[str], None] = "e7b2f4a91c35"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("messages", sa.Column("guidance", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("messages", "guidance")
