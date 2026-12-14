"""camera_groups.same_event / recording_groups.same_event: cameras that watch the same moment

Revision ID: 0021
Revises: 0020
Create Date: 2026-12-09 18:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0021'
down_revision: Union[str, Sequence[str], None] = '0020'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    for t in ('camera_groups', 'recording_groups'):
        op.add_column(t, sa.Column('same_event', sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    for t in ('recording_groups', 'camera_groups'):
        op.drop_column(t, 'same_event')
