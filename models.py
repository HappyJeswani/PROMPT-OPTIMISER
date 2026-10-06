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
    Integer,
    String,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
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


class GatewayAPIKey(Base):
    """
    Represents a single API key issued to a User.

    IMPORTANT: We NEVER store the raw API key — only a SHA-256 hash of it.
    This means even if someone steals our database, they can't use the keys.
    It's like storing a fingerprint instead of the actual key.

    token_balance tracks how many tokens this key has left to spend.
    When it hits 0, we block further requests.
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
