"""Subscription plan per user and a monthly usage ledger for Higgsfield spent on the server key."""
from alembic import op
import sqlalchemy as sa

revision = "0013_plans_usage"
down_revision = "0012_activity_digest"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("plan", sa.Text(), nullable=False, server_default=sa.text("'prueba'")), schema="yourads")
    op.create_table(
        "usage_events",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), primary_key=True),
        sa.Column("user_id", sa.BigInteger(), sa.ForeignKey("yourads.users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("amount", sa.Integer(), nullable=False),
        sa.Column("period", sa.Text(), nullable=False),
        sa.Column("ref", sa.Text()),
        sa.Column("created_at", sa.Text(), server_default=sa.text("to_char(CURRENT_TIMESTAMP AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS')")),
        schema="yourads",
    )
    op.create_index("ix_usage_events_user_period", "usage_events", ["user_id", "period"], schema="yourads")
    op.create_index("ix_usage_events_ref", "usage_events", ["ref"], schema="yourads")


def downgrade():
    op.drop_table("usage_events", schema="yourads")
    op.drop_column("users", "plan", schema="yourads")
