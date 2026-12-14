"""cameras.door: which door a camera watches (in / out / both), the starting role of its videos in a counting session

Revision ID: 0026
Revises: 0025
Create Date: 2026-12-10 19:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0026'
down_revision: Union[str, Sequence[str], None] = '0025'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('cameras', sa.Column('door', sa.String(length=4), server_default='both', nullable=False))


def downgrade() -> None:
    op.drop_column('cameras', 'door')
