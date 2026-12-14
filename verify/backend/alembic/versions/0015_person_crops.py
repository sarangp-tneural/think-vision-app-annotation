"""projects.identify_people and the person_crops table

Revision ID: 0015
Revises: 0014
Create Date: 2026-11-23 18:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0015'
down_revision: Union[str, Sequence[str], None] = '0014'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('projects', sa.Column('identify_people', sa.Boolean(), server_default=sa.false(), nullable=False))
    op.create_table(
        'person_crops',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('project_id', sa.Integer(), sa.ForeignKey('projects.id', ondelete='CASCADE'), nullable=False),
        sa.Column('video_id', sa.Integer(), sa.ForeignKey('videos.id', ondelete='SET NULL'), nullable=True),
        sa.Column('mark_id', sa.Integer(), sa.ForeignKey('marks.id', ondelete='SET NULL'), nullable=True),
        sa.Column('video_name', sa.String(length=255), nullable=False, server_default=''),
        sa.Column('time_s', sa.Float(), nullable=False, server_default='0'),
        sa.Column('direction', sa.String(length=3), nullable=True),
        sa.Column('marking_label', sa.String(length=60), nullable=True),
        sa.Column('box', sa.JSON(), nullable=False),
        sa.Column('track', sa.JSON(), nullable=False, server_default='[]'),
        sa.Column('source', sa.String(length=8), nullable=False, server_default='auto'),
        sa.Column('overridden', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('file', sa.String(length=500), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint('mark_id', name='uq_person_crops_mark_id'),
    )
    op.create_index('ix_person_crops_project_id', 'person_crops', ['project_id'])
    op.create_index('ix_person_crops_video_id', 'person_crops', ['video_id'])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_person_crops_video_id', table_name='person_crops')
    op.drop_index('ix_person_crops_project_id', table_name='person_crops')
    op.drop_table('person_crops')
    op.drop_column('projects', 'identify_people')
