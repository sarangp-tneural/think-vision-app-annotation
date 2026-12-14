"""recording_groups: cameras recorded together

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-09 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0017'
down_revision: Union[str, Sequence[str], None] = '0016'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('recording_groups',
                    sa.Column('id', sa.Integer(), nullable=False),
                    sa.Column('project_id', sa.Integer(), nullable=False),
                    sa.Column('minutes', sa.Integer(), nullable=False),
                    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
                    sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
                    sa.PrimaryKeyConstraint('id'))
    op.create_index('ix_recording_groups_project_id', 'recording_groups', ['project_id'])
    op.add_column('videos', sa.Column('group_id', sa.Integer(), nullable=True))
    op.create_index('ix_videos_group_id', 'videos', ['group_id'])
    op.create_foreign_key('fk_videos_group', 'videos', 'recording_groups', ['group_id'], ['id'], ondelete='SET NULL')


def downgrade() -> None:
    op.drop_constraint('fk_videos_group', 'videos', type_='foreignkey')
    op.drop_index('ix_videos_group_id', table_name='videos')
    op.drop_column('videos', 'group_id')
    op.drop_index('ix_recording_groups_project_id', table_name='recording_groups')
    op.drop_table('recording_groups')
