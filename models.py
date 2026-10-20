# models.py
# ---------------------------------------------------------------
# This file defines the SHAPE of our data — what tables exist
# and what columns each table has.
#
# Think of each class here as a template for a row in a spreadsheet:
#   - User = one row per person using our gateway
#   - GatewayAPIKey = one row per API key issued to a user
#
# A user can have MULTIPLE API keys (like one key for dev, one for prod).
# ---------------------------------------------------------------

import hashlib
import datetime

from sqlalchemy import (
    Column,
    BigInteger,
    Integer,
    String,
    Boolean,
    DateTime,
    Numeric,
    ForeignKey,
    Index,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from database import Base  # Base is the blueprint we defined in database.py


class User(Base):
    """
    Represents a person/organization using our gateway.

    Think of this as a "master account" — like having an account
    at a bank. The API keys are like the debit cards attached to it.
    """

    __tablename__ = "users"  # This becomes the actual table name in the DB

    id = Column(Integer, primary_key=True, index=True)
    # primary_key=True → this is the unique ID for each row (1, 2, 3...)
    # index=True → makes searches faster (like an index in a book)

    email = Column(String, unique=True, index=True, nullable=False)
    # unique=True → no two users can share an email

    created_at = Column(DateTime, default=datetime.datetime.utcnow)
    # default= → automatically fills in the current time when a user is created

    # This is a "relationship" — it lets us do things like user.api_keys
    # to get all keys belonging to this user. SQLAlchemy handles the JOIN.
    api_keys = relationship("GatewayAPIKey", back_populates="owner")

    def __repr__(self):
        return f"<User id={self.id} email={self.email}>"


class FirebaseAccount(Base):
    __tablename__ = "firebase_accounts"

    id = Column(Integer, primary_key=True)
    user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    firebase_uid = Column(String, unique=True, nullable=False, index=True)
    created_at = Column(
        DateTime,
        default=lambda: datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None),
        nullable=False,
    )


class GatewayAPIKey(Base):
    """
    Represents a single API key issued to a User.

    IMPORTANT: We NEVER store the raw API key — only a SHA-256 hash of it.
    This means even if someone steals our database, they can't use the keys.
    It's like storing a fingerprint instead of the actual key.

    token_balance is a legacy field and is not used for USD wallet accounting.
    """

    __tablename__ = "gateway_api_keys"

    id = Column(Integer, primary_key=True, index=True)

    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    # ForeignKey("users.id") → this column links to the `id` column of the `users` table
    # Like writing "belongs to User #5" in a row

    hashed_key = Column(String, unique=True, index=True, nullable=False)
    # We only store the HASH — never the raw key

    token_balance = Column(Integer, default=100_000, nullable=False)
    # New keys start with 100,000 tokens by default

    is_active = Column(Boolean, default=True, nullable=False)
    # Lets us disable a key without deleting it (soft disable)

    label = Column(String, nullable=True)
    # Optional human-friendly name, e.g. "Production Key" or "Dev Key"

    created_at = Column(DateTime, default=datetime.datetime.utcnow)

    # The reverse side of the relationship — lets us do api_key.owner
    owner = relationship("User", back_populates="api_keys")

    def __repr__(self):
        return f"<GatewayAPIKey id={self.id} user_id={self.user_id} balance={self.token_balance}>"


class GatewayUsageEvent(Base):
    __tablename__ = "gateway_usage_events"
    __table_args__ = (Index("ix_gateway_usage_key_created", "api_key_id", "created_at"),)

    id = Column(Integer, primary_key=True, index=True)
    api_key_id = Column(Integer, ForeignKey("gateway_api_keys.id"), nullable=False)
    created_at = Column(
        DateTime,
        default=lambda: datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None),
        nullable=False,
        index=True,
    )
    outcome = Column(String, nullable=False)
    model = Column(String, nullable=True)
    complexity = Column(String, nullable=True)
    input_tokens = Column(Integer, nullable=True)
    output_tokens = Column(Integer, nullable=True)
    status_code = Column(Integer, nullable=False)


class GatewayOptimizerBypassEvent(Base):
    __tablename__ = "gateway_optimizer_bypass_events"

    id = Column(Integer, primary_key=True)
    api_key_id = Column(
        Integer, ForeignKey("gateway_api_keys.id"), nullable=False, index=True
    )
    created_at = Column(
        DateTime,
        default=lambda: datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None),
        nullable=False,
        index=True,
    )
    failure_type = Column(String(80), nullable=False)
    failure_stage = Column(String(80), nullable=False)
    status_code = Column(Integer, nullable=True)


class GatewayChargeEstimate(Base):
    __tablename__ = "gateway_charge_estimates"

    id = Column(Integer, primary_key=True)
    api_key_id = Column(Integer, ForeignKey("gateway_api_keys.id"), nullable=False)
    usage_event_id = Column(
        Integer,
        ForeignKey("gateway_usage_events.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    created_at = Column(
        DateTime,
        default=lambda: datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None),
        nullable=False,
        index=True,
    )
    model = Column(String, nullable=False)
    input_tokens = Column(Integer, nullable=False)
    output_tokens = Column(Integer, nullable=False)
    input_price_usd_per_million = Column(Numeric(18, 8), nullable=False)
    output_price_usd_per_million = Column(Numeric(18, 8), nullable=False)
    estimated_fee_nanos = Column(BigInteger, nullable=False)
    is_billable = Column(Boolean, nullable=False, default=False)


class GatewayWallet(Base):
    # Retained for the one-time migration of balances from the former per-key model.
    __tablename__ = "gateway_wallets"

    api_key_id = Column(
        Integer,
        ForeignKey("gateway_api_keys.id", ondelete="CASCADE"),
        primary_key=True,
    )
    balance_nanos = Column(BigInteger, nullable=False, default=0)
    reserved_nanos = Column(BigInteger, nullable=False, default=0)
    updated_at = Column(
        DateTime,
        default=lambda: datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None),
        onupdate=lambda: datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None),
        nullable=False,
    )


class GatewayAccountWallet(Base):
    __tablename__ = "gateway_account_wallets"

    user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    balance_nanos = Column(BigInteger, nullable=False, default=0)
    reserved_nanos = Column(BigInteger, nullable=False, default=0)
    updated_at = Column(
        DateTime,
        default=lambda: datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None),
        onupdate=lambda: datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None),
        nullable=False,
    )


class GatewayWalletReservation(Base):
    __tablename__ = "gateway_wallet_reservations"

    id = Column(String(36), primary_key=True)
    api_key_id = Column(
        Integer,
        ForeignKey("gateway_api_keys.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    created_at = Column(
        DateTime,
        default=lambda: datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None),
        nullable=False,
        index=True,
    )
    state = Column(String, nullable=False, default="pending")
    reserved_nanos = Column(BigInteger, nullable=False)
    input_price_usd_per_million = Column(Numeric(18, 8), nullable=False)
    output_price_usd_per_million = Column(Numeric(18, 8), nullable=False)
    model = Column(String, nullable=True)
    usage_event_id = Column(
        Integer,
        ForeignKey("gateway_usage_events.id", ondelete="SET NULL"),
        nullable=True,
    )


class GatewayDemoKey(Base):
    __tablename__ = "gateway_demo_keys"

    api_key_id = Column(
        Integer,
        ForeignKey("gateway_api_keys.id", ondelete="CASCADE"),
        primary_key=True,
    )
    created_by_email = Column(String, nullable=False)
    max_usage_nanos = Column(BigInteger, nullable=False)
    spent_nanos = Column(BigInteger, nullable=False, default=0)
    reserved_nanos = Column(BigInteger, nullable=False, default=0)
    expires_at = Column(DateTime, nullable=False, index=True)
    created_at = Column(
        DateTime,
        default=lambda: datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None),
        nullable=False,
    )


class GatewayWalletTransaction(Base):
    __tablename__ = "gateway_wallet_transactions"

    id = Column(Integer, primary_key=True)
    api_key_id = Column(
        Integer,
        ForeignKey("gateway_api_keys.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    reservation_id = Column(
        String(36),
        ForeignKey("gateway_wallet_reservations.id", ondelete="SET NULL"),
        unique=True,
        nullable=True,
    )
    created_at = Column(
        DateTime,
        default=lambda: datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None),
        nullable=False,
        index=True,
    )
    kind = Column(String, nullable=False)
    amount_nanos = Column(BigInteger, nullable=False)
    balance_after_nanos = Column(BigInteger, nullable=False)


class GatewayPaddleTopUp(Base):
    __tablename__ = "gateway_paddle_top_ups"

    id = Column(Integer, primary_key=True)
    paddle_transaction_id = Column(String, unique=True, nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    api_key_id = Column(Integer, ForeignKey("gateway_api_keys.id"), nullable=False)
    amount_nanos = Column(BigInteger, nullable=False)
    status = Column(String, nullable=False, default="pending")
    created_at = Column(
        DateTime,
        default=lambda: datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None),
        nullable=False,
    )
    completed_at = Column(DateTime, nullable=True)


class GatewayEnterpriseEntitlement(Base):
    __tablename__ = "gateway_enterprise_entitlements"

    user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    max_active_keys = Column(Integer, nullable=False)
    updated_at = Column(
        DateTime,
        default=lambda: datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None),
        onupdate=lambda: datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None),
        nullable=False,
    )


class GatewayEnterprisePlanPurchase(Base):
    __tablename__ = "gateway_enterprise_plan_purchases"

    paddle_transaction_id = Column(String, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    api_key_id = Column(Integer, ForeignKey("gateway_api_keys.id"), nullable=False)
    amount_nanos = Column(BigInteger, nullable=False)
    max_active_keys = Column(Integer, nullable=False)
    status = Column(String, nullable=False, default="pending")
    created_at = Column(
        DateTime,
        default=lambda: datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None),
        nullable=False,
    )
    completed_at = Column(DateTime, nullable=True)


class GatewayFeedback(Base):
    __tablename__ = "gateway_feedback"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    category = Column(String, nullable=False)
    message = Column(String(4000), nullable=False)
    created_at = Column(
        DateTime,
        default=lambda: datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None),
        nullable=False,
    )


class GatewayRateLimitBucket(Base):
    __tablename__ = "gateway_rate_limit_buckets"
    __table_args__ = (
        UniqueConstraint(
            "api_key_id",
            "window_start",
            name="uq_gateway_rate_limit_key_window",
        ),
        Index("ix_gateway_rate_limit_window", "window_start"),
    )

    id = Column(Integer, primary_key=True, index=True)
    api_key_id = Column(
        Integer,
        ForeignKey("gateway_api_keys.id", ondelete="CASCADE"),
        nullable=False,
    )
    window_start = Column(DateTime, nullable=False)
    request_count = Column(Integer, nullable=False)


class GatewayAccountStatus(Base):
    """Owner-controlled account state. Absence of a row means a normal account."""

    __tablename__ = "gateway_account_statuses"

    user_id = Column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    is_suspended = Column(Boolean, nullable=False, default=False)
    suspension_reason = Column(String(500), nullable=True)
    owner_notes = Column(String(4000), nullable=True)
    updated_at = Column(
        DateTime,
        default=lambda: datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None),
        nullable=False,
    )


class GatewayRateLimitOverride(Base):
    """Per-account requests-per-minute override set by the owner."""

    __tablename__ = "gateway_rate_limit_overrides"

    user_id = Column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    requests_per_minute = Column(Integer, nullable=False)


class GatewayFeedbackStatus(Base):
    __tablename__ = "gateway_feedback_statuses"

    feedback_id = Column(
        Integer,
        ForeignKey("gateway_feedback.id", ondelete="CASCADE"),
        primary_key=True,
    )
    is_resolved = Column(Boolean, nullable=False, default=False)
    updated_at = Column(
        DateTime,
        default=lambda: datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None),
        nullable=False,
    )


class GatewayOwnerAuditLog(Base):
    __tablename__ = "gateway_owner_audit_logs"

    id = Column(Integer, primary_key=True)
    created_at = Column(
        DateTime,
        default=lambda: datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None),
        nullable=False,
        index=True,
    )
    actor_email = Column(String, nullable=False)
    action = Column(String, nullable=False)
    target_user_id = Column(Integer, nullable=True, index=True)
    details = Column(String(2000), nullable=True)


class GroqOptimizerMonthlyBudget(Base):
    __tablename__ = "groq_optimizer_monthly_budgets"

    month_start = Column(DateTime, primary_key=True, nullable=False)
    spent_nanos = Column(BigInteger, nullable=False, default=0)
    reserved_nanos = Column(BigInteger, nullable=False, default=0)


# ---------------------------------------------------------------
# HELPER FUNCTION
# ---------------------------------------------------------------

def hash_api_key(raw_key: str) -> str:
    """
    Converts a raw API key string into a SHA-256 hash.

    SHA-256 is a one-way function — you can turn "abc" into a hash,
    but you CANNOT turn the hash back into "abc". That's what makes
    it safe to store.

    Example:
        hash_api_key("my-secret-key-123")
        → "a3f1c9..." (a 64-character hex string)
    """
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()
