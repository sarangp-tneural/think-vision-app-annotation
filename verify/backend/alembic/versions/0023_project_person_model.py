"""projects.person_model: which detector finds the people in this project

Revision ID: 0023
Revises: 0022
Create Date: 2026-12-10 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0023'
down_revision: Union[str, Sequence[str], None] = '0022'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('projects', sa.Column('person_model', sa.String(length=40), nullable=True))


def downgrade() -> None:
    op.drop_column('projects', 'person_model')
