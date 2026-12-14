"""projects.keep_format: new projects convert videos to H.264 by default (existing projects keep their setting)

Revision ID: 0029
Revises: 0028
Create Date: 2026-12-14 18:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0029'
down_revision: Union[str, Sequence[str], None] = '0028'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column('projects', 'keep_format', server_default=sa.false())


def downgrade() -> None:
    op.alter_column('projects', 'keep_format', server_default=sa.true())
