"""person_crops.clock_at (real time of the picture) and projects.bounce_s (what counts as a bounce)

Revision ID: 0024
Revises: 0023
Create Date: 2026-12-10 15:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0024'
down_revision: Union[str, Sequence[str], None] = '0023'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('person_crops', sa.Column('clock_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('projects', sa.Column('bounce_s', sa.Integer(), server_default='120', nullable=False))
    # existing pictures: the video's real start plus the picture's second, where the video knows when it started
    op.execute("UPDATE person_crops SET clock_at = v.started_at + person_crops.time_s * interval '1 second' "
               "FROM videos v WHERE person_crops.video_id = v.id AND v.started_at IS NOT NULL")


def downgrade() -> None:
    op.drop_column('projects', 'bounce_s')
    op.drop_column('person_crops', 'clock_at')
