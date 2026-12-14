"""14-day trial, Stripe subscription fields, prepaid top-up packs and processed billing events."""
from alembic import op
import sqlalchemy as sa

revision = "0014_billing"
down_revision = "0013_plans_usage"
branch_labels = None
depends_on = None
NOW = "to_char(CURRENT_TIMESTAMP AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS')"


def upgrade():
    # existing accounts get 14 days from the migration, so nobody is cut off when billing ships
    op.add_column("users", sa.Column("trial_ends_at", sa.Text(), server_default=sa.text(
        "to_char((CURRENT_TIMESTAMP AT TIME ZONE 'UTC') + interval '14 days', 'YYYY-MM-DD HH24:MI:SS')")), schema="yourads")
    for name in ("stripe_customer_id", "stripe_subscription_id", "plan_status", "plan_period_end"):
        op.add_column("users", sa.Column(name, sa.Text()), schema="yourads")
    op.create_index("ix_users_stripe_subscription_id", "users", ["stripe_subscription_id"], schema="yourads")
    op.create_index("ix_users_stripe_customer_id", "users", ["stripe_customer_id"], schema="yourads")
    op.create_table(
        "credit_grants",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), primary_key=True),
        sa.Column("user_id", sa.BigInteger(), sa.ForeignKey("yourads.users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("amount", sa.Integer(), nullable=False),
        sa.Column("ref", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), server_default=sa.text(NOW)),
        sa.UniqueConstraint("ref", name="uq_credit_grants_ref"),
        schema="yourads",
    )
    op.create_index("ix_credit_grants_user", "credit_grants", ["user_id"], schema="yourads")
    op.create_table(
        "billing_events",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("type", sa.Text()),
        sa.Column("created_at", sa.Text(), server_default=sa.text(NOW)),
        schema="yourads",
    )


def downgrade():
    op.drop_table("billing_events", schema="yourads")
    op.drop_table("credit_grants", schema="yourads")
    op.drop_index("ix_users_stripe_customer_id", table_name="users", schema="yourads")
    op.drop_index("ix_users_stripe_subscription_id", table_name="users", schema="yourads")
    for name in ("plan_period_end", "plan_status", "stripe_subscription_id", "stripe_customer_id", "trial_ends_at"):
        op.drop_column("users", name, schema="yourads")
