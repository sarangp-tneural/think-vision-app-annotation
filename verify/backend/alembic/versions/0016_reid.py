"""person_crops: appearance vector and the confirmed IN match of an OUT picture

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-07 15:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0016'
down_revision: Union[str, Sequence[str], None] = '0015'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('person_crops', sa.Column('embedding', sa.LargeBinary(), nullable=True))
    op.add_column('person_crops', sa.Column('matched_crop_id', sa.Integer(), nullable=True))
    op.add_column('person_crops', sa.Column('match_source', sa.String(length=8), nullable=True))
    op.add_column('person_crops', sa.Column('match_rank', sa.Integer(), nullable=True))
    op.create_foreign_key('fk_person_crops_matched', 'person_crops', 'person_crops', ['matched_crop_id'], ['id'], ondelete='SET NULL')


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint('fk_person_crops_matched', 'person_crops', type_='foreignkey')
    op.drop_column('person_crops', 'match_rank')
    op.drop_column('person_crops', 'match_source')
    op.drop_column('person_crops', 'matched_crop_id')
    op.drop_column('person_crops', 'embedding')
