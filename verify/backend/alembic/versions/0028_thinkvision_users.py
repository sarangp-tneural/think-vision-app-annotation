"""users.external_id: sign in as a ThinkVision user; password_hash no longer required

Revision ID: 0028
Revises: 0027
Create Date: 2026-12-14 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0028'
down_revision: Union[str, Sequence[str], None] = '0027'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('users', sa.Column('external_id', sa.String(length=64), nullable=True))
    op.create_unique_constraint('uq_users_external_id', 'users', ['external_id'])
    op.alter_column('users', 'password_hash', existing_type=sa.String(length=255), nullable=True)


def downgrade() -> None:
    # accounts created from ThinkVision have no password: they cannot exist in the old schema
    op.execute("DELETE FROM users WHERE password_hash IS NULL AND external_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM projects WHERE owner_id = users.id)")
    op.alter_column('users', 'password_hash', existing_type=sa.String(length=255), nullable=False)
    op.drop_constraint('uq_users_external_id', 'users', type_='unique')
    op.drop_column('users', 'external_id')
