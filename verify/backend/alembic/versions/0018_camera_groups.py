"""camera_groups: saved sets of cameras to record together

Revision ID: 0018
Revises: 0017
Create Date: 2026-12-09 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0018'
down_revision: Union[str, Sequence[str], None] = '0017'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('camera_groups',
                    sa.Column('id', sa.Integer(), nullable=False),
                    sa.Column('project_id', sa.Integer(), nullable=False),
                    sa.Column('name', sa.String(length=100), nullable=False),
                    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
                    sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
                    sa.PrimaryKeyConstraint('id'))
    op.create_index('ix_camera_groups_project_id', 'camera_groups', ['project_id'])
    op.create_table('camera_group_members',
                    sa.Column('group_id', sa.Integer(), nullable=False),
                    sa.Column('camera_id', sa.Integer(), nullable=False),
                    sa.ForeignKeyConstraint(['group_id'], ['camera_groups.id'], ondelete='CASCADE'),
                    sa.ForeignKeyConstraint(['camera_id'], ['cameras.id'], ondelete='CASCADE'),
                    sa.PrimaryKeyConstraint('group_id', 'camera_id'))


def downgrade() -> None:
    op.drop_table('camera_group_members')
    op.drop_index('ix_camera_groups_project_id', table_name='camera_groups')
    op.drop_table('camera_groups')
