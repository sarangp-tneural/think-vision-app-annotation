"""counting_sessions and counting_session_videos: cameras counted together, saved, with an IN / OUT / both role each

Revision ID: 0025
Revises: 0024
Create Date: 2026-12-10 18:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0025'
down_revision: Union[str, Sequence[str], None] = '0024'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'counting_sessions',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('project_id', sa.Integer(), sa.ForeignKey('projects.id', ondelete='CASCADE'), nullable=False, index=True),
        sa.Column('name', sa.String(length=100), nullable=False),
        sa.Column('nudges', sa.JSON(), server_default='{}', nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        'counting_session_videos',
        sa.Column('session_id', sa.Integer(), sa.ForeignKey('counting_sessions.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('video_id', sa.Integer(), sa.ForeignKey('videos.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('role', sa.String(length=4), server_default='both', nullable=False),
        sa.UniqueConstraint('video_id', name='uq_counting_session_videos_video'),
    )


def downgrade() -> None:
    op.drop_table('counting_session_videos')
    op.drop_table('counting_sessions')
