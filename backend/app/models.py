"""SQLAlchemy mappings for the application-owned ``yourads`` schema."""
from sqlalchemy import BigInteger, Boolean, CheckConstraint, Double, ForeignKey, Identity, Index, Integer, Text, UniqueConstraint, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

SCHEMA = "yourads"
TRIAL_END = text("to_char((CURRENT_TIMESTAMP AT TIME ZONE 'UTC') + interval '14 days', 'YYYY-MM-DD HH24:MI:SS')")
UTC_NOW = text("to_char(CURRENT_TIMESTAMP AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS')")


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    __table_args__ = (UniqueConstraint("email", name="uq_users_email"),
                      UniqueConstraint("clerk_user_id", name="uq_users_clerk_user_id"),
                      UniqueConstraint("webhook_key", name="uq_users_webhook_key"),
                      Index("ix_users_stripe_subscription_id", "stripe_subscription_id"),
                      Index("ix_users_stripe_customer_id", "stripe_customer_id"), {"schema": SCHEMA})
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=False), primary_key=True)
    email: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str | None] = mapped_column(Text)
    password_hash: Mapped[str | None] = mapped_column(Text)
    clerk_user_id: Mapped[str | None] = mapped_column(Text)
    webhook_key: Mapped[str] = mapped_column(Text, nullable=False)
    plan: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'prueba'"))   # subscription plan (app/plans.py); set by youradds staff
    trial_ends_at: Mapped[str | None] = mapped_column(Text, server_default=TRIAL_END)               # free trial: 14 days from sign-up
    stripe_customer_id: Mapped[str | None] = mapped_column(Text)
    stripe_subscription_id: Mapped[str | None] = mapped_column(Text)
    plan_status: Mapped[str | None] = mapped_column(Text)                                          # Stripe status: active, past_due, canceled
    plan_period_end: Mapped[str | None] = mapped_column(Text)                                      # current paid period ends (UTC)
    mode: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'self'"))   # 'self' or 'managed' (set by youradds staff)
    activity_notified_id: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))   # last audit row the client was emailed about
    managed_requested_at: Mapped[str | None] = mapped_column(Text)                                  # the client asked youradds to manage their ads
    staff_activation: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))   # client lets youradds staff activate campaigns
    created_at: Mapped[str | None] = mapped_column(Text, server_default=UTC_NOW)


class SessionRecord(Base):
    __tablename__ = "sessions"
    __table_args__ = (Index("ix_sessions_expires_at", "expires_at"), {"schema": SCHEMA})
    token_hash: Mapped[str] = mapped_column(Text, primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey(f"{SCHEMA}.users.id", ondelete="CASCADE"), nullable=False)
    expires_at: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str | None] = mapped_column(Text, server_default=UTC_NOW)


class Credential(Base):
    __tablename__ = "credentials"
    __table_args__ = {"schema": SCHEMA}
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey(f"{SCHEMA}.users.id", ondelete="CASCADE"), primary_key=True)
    service: Mapped[str] = mapped_column(Text, primary_key=True)
    data: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'manual'"))   # manual | oauth | partner
    expires_at: Mapped[str | None] = mapped_column(Text)                                          # token expiry, UTC
    updated_at: Mapped[str | None] = mapped_column(Text, server_default=UTC_NOW)


class ConnectionLink(Base):
    """Which youradds account owns an external account (e.g. a Meta ad account); one owner per external id."""
    __tablename__ = "connection_links"
    __table_args__ = (UniqueConstraint("service", "kind", "external_id", name="uq_connection_links_external"), {"schema": SCHEMA})
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey(f"{SCHEMA}.users.id", ondelete="CASCADE"), primary_key=True)
    service: Mapped[str] = mapped_column(Text, primary_key=True)
    kind: Mapped[str] = mapped_column(Text, primary_key=True)
    external_id: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str | None] = mapped_column(Text, server_default=UTC_NOW)


class AuditLog(Base):
    """What youradds staff did inside a managed customer's account: who, which account, what, when."""
    __tablename__ = "audit_log"
    __table_args__ = (Index("ix_audit_log_account_id", "account_id", "id"), {"schema": SCHEMA})
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=False), primary_key=True)
    at: Mapped[str | None] = mapped_column(Text, server_default=UTC_NOW)
    staff_email: Mapped[str] = mapped_column(Text, nullable=False)
    account_id: Mapped[int] = mapped_column(BigInteger, ForeignKey(f"{SCHEMA}.users.id", ondelete="CASCADE"), nullable=False)
    action: Mapped[str] = mapped_column(Text, nullable=False)


class Approval(Base):
    """A staff request to start spending on a client's campaign; the client decides."""
    __tablename__ = "approvals"
    __table_args__ = (Index("ix_approvals_account_id", "account_id", "id"),
                      CheckConstraint("status IN ('pending', 'approved', 'declined')", name="ck_approvals_status"),
                      CheckConstraint("kind IN ('activate', 'budget')", name="ck_approvals_kind"), {"schema": SCHEMA})
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=False), primary_key=True)
    account_id: Mapped[int] = mapped_column(BigInteger, ForeignKey(f"{SCHEMA}.users.id", ondelete="CASCADE"), nullable=False)
    campaign_id: Mapped[int] = mapped_column(BigInteger, ForeignKey(f"{SCHEMA}.campaigns.id", ondelete="CASCADE"), nullable=False)
    requested_by: Mapped[str] = mapped_column(Text, nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'activate'"))     # 'activate' or 'budget'
    value: Mapped[float | None] = mapped_column(Double)           # activate: the daily budget approved; budget: the new daily budget
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'pending'"))
    requested_at: Mapped[str | None] = mapped_column(Text, server_default=UTC_NOW)
    decided_at: Mapped[str | None] = mapped_column(Text)


class Campaign(Base):
    __tablename__ = "campaigns"
    __table_args__ = (
        Index("ix_campaigns_user_id_id", "user_id", "id"),
        Index("ix_campaigns_user_external_id", "user_id", "external_id"),
        {"schema": SCHEMA},
    )
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=False), primary_key=True)
    platform: Mapped[str] = mapped_column(Text, nullable=False)
    external_id: Mapped[str | None] = mapped_column(Text)
    user_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey(f"{SCHEMA}.users.id", ondelete="CASCADE"))
    demo: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    name: Mapped[str] = mapped_column(Text, nullable=False)
    objective: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'sales'"))
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'active'"))
    daily_budget: Mapped[float] = mapped_column(Double, nullable=False, server_default=text("20"))
    headline: Mapped[str | None] = mapped_column(Text)
    body: Mapped[str | None] = mapped_column(Text)
    cta: Mapped[str | None] = mapped_column(Text)
    landing_url: Mapped[str | None] = mapped_column(Text)
    audience: Mapped[str | None] = mapped_column(Text)
    publish: Mapped[str | None] = mapped_column(Text)        # JSON: options + the ad set / creative / ad ids made in Meta
    created_at: Mapped[str | None] = mapped_column(Text, server_default=UTC_NOW)


class Metric(Base):
    __tablename__ = "metrics"
    __table_args__ = {"schema": SCHEMA}
    campaign_id: Mapped[int] = mapped_column(BigInteger, ForeignKey(f"{SCHEMA}.campaigns.id", ondelete="CASCADE"), primary_key=True)
    day: Mapped[str] = mapped_column(Text, primary_key=True)
    impressions: Mapped[int | None] = mapped_column(BigInteger)
    clicks: Mapped[int | None] = mapped_column(BigInteger)
    spend: Mapped[float | None] = mapped_column(Double)
    conversions: Mapped[int | None] = mapped_column(BigInteger)
    revenue: Mapped[float | None] = mapped_column(Double)


class Lead(Base):
    __tablename__ = "leads"
    __table_args__ = (UniqueConstraint("user_id", "phone", name="uq_leads_user_phone"), Index("ix_leads_user_id_id", "user_id", "id"), {"schema": SCHEMA})
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=False), primary_key=True)
    user_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey(f"{SCHEMA}.users.id", ondelete="CASCADE"))
    phone: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str | None] = mapped_column(Text)
    campaign_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey(f"{SCHEMA}.campaigns.id", ondelete="SET NULL"))
    referral: Mapped[str | None] = mapped_column(Text)
    stage: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'new'"))
    handoff: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    opted_out: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    value: Mapped[float | None] = mapped_column(Double)
    followups: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    last_inbound_at: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[str | None] = mapped_column(Text, server_default=UTC_NOW)


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (UniqueConstraint("wa_id", name="uq_messages_wa_id"), Index("ix_messages_lead_id_id", "lead_id", "id"), {"schema": SCHEMA})
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=False), primary_key=True)
    lead_id: Mapped[int] = mapped_column(BigInteger, ForeignKey(f"{SCHEMA}.leads.id", ondelete="CASCADE"), nullable=False)
    direction: Mapped[str] = mapped_column(Text, nullable=False)
    sender: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'lead'"))
    body: Mapped[str] = mapped_column(Text, nullable=False)
    wa_id: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[str | None] = mapped_column(Text, server_default=UTC_NOW)


class Creative(Base):
    __tablename__ = "creatives"
    __table_args__ = (Index("ix_creatives_user_id_id", "user_id", "id"), {"schema": SCHEMA})
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=False), primary_key=True)
    user_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey(f"{SCHEMA}.users.id", ondelete="CASCADE"))
    platform: Mapped[str] = mapped_column(Text, nullable=False)
    format: Mapped[str] = mapped_column(Text, nullable=False)
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    file: Mapped[str] = mapped_column(Text, nullable=False)
    headline: Mapped[str | None] = mapped_column(Text)
    subheadline: Mapped[str | None] = mapped_column(Text)
    cta: Mapped[str | None] = mapped_column(Text)
    link: Mapped[str | None] = mapped_column(Text)
    language: Mapped[str | None] = mapped_column(Text)
    image_hash: Mapped[str | None] = mapped_column(Text)    # Meta ad-image hash once uploaded
    campaign_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey(f"{SCHEMA}.campaigns.id", ondelete="SET NULL"))
    created_at: Mapped[str | None] = mapped_column(Text, server_default=UTC_NOW)


class Video(Base):
    __tablename__ = "videos"
    __table_args__ = (Index("ix_videos_user_id_id", "user_id", "id"), {"schema": SCHEMA})
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=False), primary_key=True)
    user_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey(f"{SCHEMA}.users.id", ondelete="CASCADE"))
    platform: Mapped[str] = mapped_column(Text, nullable=False)
    format: Mapped[str] = mapped_column(Text, nullable=False)
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    ratio: Mapped[str | None] = mapped_column(Text)
    duration: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'queued'"))
    error: Mapped[str | None] = mapped_column(Text)
    file: Mapped[str | None] = mapped_column(Text)
    headline: Mapped[str | None] = mapped_column(Text)
    cta: Mapped[str | None] = mapped_column(Text)
    cost_usd: Mapped[float | None] = mapped_column(Double)
    created_at: Mapped[str | None] = mapped_column(Text, server_default=UTC_NOW)
    job: Mapped[str | None] = mapped_column(Text)
    request_id: Mapped[str | None] = mapped_column(Text)
    status_url: Mapped[str | None] = mapped_column(Text)
    cancel_url: Mapped[str | None] = mapped_column(Text)
    provider_status: Mapped[str | None] = mapped_column(Text)
    params: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[str | None] = mapped_column(Text)


class Brand(Base):
    """"Mi marca": the brand bible every generator reads. One per user; list fields are JSON text."""
    __tablename__ = "brands"
    __table_args__ = {"schema": SCHEMA}
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey(f"{SCHEMA}.users.id", ondelete="CASCADE"), primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    story: Mapped[str | None] = mapped_column(Text)
    tone: Mapped[str | None] = mapped_column(Text)
    language: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'es'"))
    currency: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'COP'"))
    palette: Mapped[str | None] = mapped_column(Text)          # JSON list of up to 3 hex colors
    fonts: Mapped[str | None] = mapped_column(Text)
    ideal_customer: Mapped[str | None] = mapped_column(Text)
    objections: Mapped[str | None] = mapped_column(Text)
    limits: Mapped[str | None] = mapped_column(Text)           # things the brand never says or shows
    website: Mapped[str | None] = mapped_column(Text)
    whatsapp: Mapped[str | None] = mapped_column(Text)
    products: Mapped[str | None] = mapped_column(Text)        # JSON list of {name, description, price}
    reviews: Mapped[str | None] = mapped_column(Text)          # JSON list of {name, text}; real ones only
    completed_at: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[str | None] = mapped_column(Text, server_default=UTC_NOW)


class Setting(Base):
    __tablename__ = "settings"
    __table_args__ = {"schema": SCHEMA}
    key: Mapped[str] = mapped_column(Text, primary_key=True)
    value: Mapped[str | None] = mapped_column(Text)


class UsageEvent(Base):
    """Monthly allowance ledger for what youradds pays for (Higgsfield on the server key). Positive = reserved,
    negative = refunded after a failed generation. The month's usage is the sum for the user and period."""
    __tablename__ = "usage_events"
    __table_args__ = (Index("ix_usage_events_user_period", "user_id", "period"), Index("ix_usage_events_ref", "ref"),
                      {"schema": SCHEMA})
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=False), primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey(f"{SCHEMA}.users.id", ondelete="CASCADE"), nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)          # video_s | scene | bg
    amount: Mapped[int] = mapped_column(Integer, nullable=False)
    period: Mapped[str] = mapped_column(Text, nullable=False)        # 'YYYY-MM' (UTC)
    ref: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[str | None] = mapped_column(Text, server_default=UTC_NOW)


class CreditGrant(Base):
    """Prepaid top-up packs: allowance that does not reset monthly. `ref` (the payment) is unique so a replayed
    webhook cannot credit twice. Used amount is the sum of the user's `pack:<kind>` usage events."""
    __tablename__ = "credit_grants"
    __table_args__ = (UniqueConstraint("ref", name="uq_credit_grants_ref"), Index("ix_credit_grants_user", "user_id"),
                      {"schema": SCHEMA})
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=False), primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey(f"{SCHEMA}.users.id", ondelete="CASCADE"), nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    amount: Mapped[int] = mapped_column(Integer, nullable=False)
    ref: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str | None] = mapped_column(Text, server_default=UTC_NOW)


class BillingEvent(Base):
    """Stripe webhook events already processed (event id), so redelivery is harmless."""
    __tablename__ = "billing_events"
    __table_args__ = {"schema": SCHEMA}
    id: Mapped[str] = mapped_column(Text, primary_key=True)
    type: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[str | None] = mapped_column(Text, server_default=UTC_NOW)
