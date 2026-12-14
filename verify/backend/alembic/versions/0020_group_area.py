"""camera_groups.area / recording_groups.area: the place a group of cameras watches

Revision ID: 0020
Revises: 0019
Create Date: 2026-12-09 16:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0020'
down_revision: Union[str, Sequence[str], None] = '0019'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('camera_groups', sa.Column('area', sa.String(length=100), nullable=True))
    op.add_column('recording_groups', sa.Column('area', sa.String(length=100), nullable=True))


def downgrade() -> None:
    op.drop_column('recording_groups', 'area')
    op.drop_column('camera_groups', 'area')
