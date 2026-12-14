"""projects.cleanup_days: Storage & Cleanup rule (video files older than this many days may be cleared)

Revision ID: 0027
Revises: 0026
Create Date: 2026-12-10 20:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0027'
down_revision: Union[str, Sequence[str], None] = '0026'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('projects', sa.Column('cleanup_days', sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column('projects', 'cleanup_days')
