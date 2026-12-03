"""multiple images per analysis: per-image results

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-03 10:05:00

"""
from typing import Optional, Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0004'
down_revision: Union[str, None] = '0003'
branch_labels: Optional[Sequence[str]] = None
depends_on: Optional[Sequence[str]] = None


def upgrade() -> None:
    op.add_column('detections', sa.Column('image_id', sa.Integer(), nullable=True))
    op.create_index('ix_detections_image_id', 'detections', ['image_id'])
    op.add_column('analysis_results', sa.Column('fields', sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column('analysis_results', 'fields')
    op.drop_index('ix_detections_image_id', table_name='detections')
    op.drop_column('detections', 'image_id')
