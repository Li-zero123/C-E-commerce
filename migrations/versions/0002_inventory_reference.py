"""Add stock availability reference quantities.

Revision ID: 0002
Revises: 0001
"""
from alembic import op
import sqlalchemy as sa

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("inventory_lots", sa.Column(
        "reserved", sa.Numeric(20, 6), server_default="0", nullable=False))
    op.add_column("inventory_lots", sa.Column(
        "unavailable_other", sa.Numeric(20, 6), nullable=True))


def downgrade():
    op.drop_column("inventory_lots", "unavailable_other")
    op.drop_column("inventory_lots", "reserved")

