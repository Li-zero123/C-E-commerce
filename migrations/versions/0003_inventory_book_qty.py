"""Separate inventory ledger quantity from canonical sellable on-hand.

Revision ID: 0003
Revises: 0002
"""
from alembic import op
import sqlalchemy as sa

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("inventory_lots", sa.Column("book_qty", sa.Numeric(20, 6), nullable=True))
    op.execute(
        "UPDATE inventory_lots SET book_qty = on_hand, "
        "reserved = GREATEST(on_hand - available, 0), on_hand = available"
    )
    op.alter_column("inventory_lots", "book_qty", nullable=False)


def downgrade():
    op.drop_column("inventory_lots", "book_qty")
