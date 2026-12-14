"""recording_groups.source_group_id: which saved group a together-recording was started from

Revision ID: 0022
Revises: 0021
Create Date: 2026-12-09 20:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0022'
down_revision: Union[str, Sequence[str], None] = '0021'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('recording_groups', sa.Column('source_group_id', sa.Integer(), nullable=True))
    op.create_index('ix_recording_groups_source_group_id', 'recording_groups', ['source_group_id'])
    op.create_foreign_key('fk_recording_groups_source', 'recording_groups', 'camera_groups', ['source_group_id'], ['id'], ondelete='SET NULL')


def downgrade() -> None:
    op.drop_constraint('fk_recording_groups_source', 'recording_groups', type_='foreignkey')
    op.drop_index('ix_recording_groups_source_group_id', table_name='recording_groups')
    op.drop_column('recording_groups', 'source_group_id')
