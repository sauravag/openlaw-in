"""user provider keys

A Mode B user's own OpenRouter key, encrypted, plus the model they chose.
Past their free questions every question is billed to this key, so the
operator pays nothing for it. See `openlaw.db.models.UserProviderKey` for
why the ciphertext is bound to the user and the purpose, and why only the
last four characters are kept in the clear.

Revision ID: e7b2f4a91c35
Revises: d4a8c1e95f72
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "e7b2f4a91c35"
down_revision: Union[str, Sequence[str], None] = "d4a8c1e95f72"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "user_provider_keys",
        sa.Column(
            "user_id",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
            nullable=False,
        ),
        sa.Column("ciphertext", sa.LargeBinary(), nullable=False),
        sa.Column("nonce", sa.LargeBinary(), nullable=False),
        sa.Column("key_id", sa.String(length=64), nullable=False),
        sa.Column("key_hint", sa.String(length=8), nullable=False),
        sa.Column("model", sa.String(length=200), nullable=False),
        sa.Column(
            "supports_reasoning", sa.Boolean(), nullable=False, server_default=sa.true()
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    # Users who supplied a key would have to supply it again.
    op.drop_table("user_provider_keys")
