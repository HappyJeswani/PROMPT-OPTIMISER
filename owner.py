# owner.py
# ---------------------------------------------------------------
# Operator ("owner") back-office logic. Every function takes an open
# SQLAlchemy session so routes in main.py stay thin and tests can inject a
# database. Nothing here is imported by the client request path except
# `is_suspended`, which is a single indexed primary-key lookup.
# ---------------------------------------------------------------

import os
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

from sqlalchemy import case, func, or_

from models import (
    FirebaseAccount,
    GatewayAccountStatus,
    GatewayAccountWallet,
    GatewayAPIKey,
    GatewayChargeEstimate,
    GatewayDemoKey,
    GatewayEnterpriseEntitlement,
    GatewayEnterprisePlanPurchase,
    GatewayFeedback,
    GatewayFeedbackStatus,
    GatewayOptimizerBypassEvent,
    GatewayOwnerAuditLog,
    GatewayPaddleTopUp,
    GatewayRateLimitOverride,
    GatewayUsageEvent,
    GatewayWallet,
    GatewayWalletTransaction,
    GroqOptimizerMonthlyBudget,
    User,
)

NANOS_PER_USD = 1_000_000_000
DEFAULT_KEY_LIMIT = 10
MAX_KEY_LIMIT = 10_000
MAX_ADJUSTMENT_USD = Decimal("10000")
MAX_RATE_LIMIT = 100_000


class OwnerActionError(Exception):
    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() + "Z" if value else None


def _usd(nanos: int | None) -> str:
    return format(Decimal(nanos or 0) / NANOS_PER_USD, "f")


def _legacy_wallet_totals(db, user_ids: list[int] | None = None) -> dict[int, tuple[int, int]]:
    query = (
        db.query(
            GatewayAPIKey.user_id,
            func.coalesce(func.sum(GatewayWallet.balance_nanos), 0),
            func.coalesce(func.sum(GatewayWallet.reserved_nanos), 0),
        )
        .join(GatewayWallet, GatewayWallet.api_key_id == GatewayAPIKey.id)
        .outerjoin(
            GatewayAccountWallet, GatewayAccountWallet.user_id == GatewayAPIKey.user_id
        )
        .filter(GatewayAccountWallet.user_id.is_(None))
    )
    if user_ids is not None:
        if not user_ids:
            return {}
        query = query.filter(GatewayAPIKey.user_id.in_(user_ids))
    return {
        user_id: (int(balance), int(reserved))
        for user_id, balance, reserved in query.group_by(GatewayAPIKey.user_id).all()
    }


def owner_emails() -> set[str]:
    raw = os.getenv("OWNER_EMAILS", "")
    return {item.strip().lower() for item in raw.replace("\n", ",").split(",") if item.strip()}


def is_suspended(db, user_id: int) -> bool:
    row = (
        db.query(GatewayAccountStatus.is_suspended)
        .filter(GatewayAccountStatus.user_id == user_id)
        .one_or_none()
    )
    return bool(row and row[0])


def record_audit(
    db, actor: str, action: str, target_user_id: int | None, details: str = ""
) -> None:
    db.add(
        GatewayOwnerAuditLog(
            actor_email=actor,
            action=action,
            target_user_id=target_user_id,
            details=details[:2000] or None,
        )
    )


def _get_user(db, user_id: int) -> User:
    user = db.query(User).filter(User.id == user_id).one_or_none()
    if user is None:
        raise OwnerActionError(404, "User not found.")
    return user


def _status_row(db, user_id: int) -> GatewayAccountStatus:
    row = (
        db.query(GatewayAccountStatus)
        .filter(GatewayAccountStatus.user_id == user_id)
        .with_for_update()
        .one_or_none()
    )
    if row is None:
        row = GatewayAccountStatus(user_id=user_id, is_suspended=False)
        db.add(row)
    row.updated_at = _now()
    return row


def _key_limit(db, user_id: int) -> int:
    entitlement = (
        db.query(GatewayEnterpriseEntitlement)
        .filter(GatewayEnterpriseEntitlement.user_id == user_id)
        .one_or_none()
    )
    return entitlement.max_active_keys if entitlement else DEFAULT_KEY_LIMIT


# ---------------------------------------------------------------
# Overview
# ---------------------------------------------------------------
def overview(db, days: int = 14) -> dict:
    now = _now()
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    since = today - timedelta(days=days - 1)
    week_ago = now - timedelta(days=7)

    def count_events(start: datetime, failed_only: bool = False) -> int:
        query = db.query(func.count(GatewayUsageEvent.id)).filter(
            GatewayUsageEvent.created_at >= start
        )
        if failed_only:
            query = query.filter(GatewayUsageEvent.status_code >= 400)
        return query.scalar() or 0

    requests_7d = count_events(week_ago)
    failed_7d = count_events(week_ago, failed_only=True)

    daily = {
        str(day)[:10]: (total, failed or 0)
        for day, total, failed in db.query(
            func.date(GatewayUsageEvent.created_at),
            func.count(GatewayUsageEvent.id),
            func.sum(case((GatewayUsageEvent.status_code >= 400, 1), else_=0)),
        )
        .filter(GatewayUsageEvent.created_at >= since)
        .group_by(func.date(GatewayUsageEvent.created_at))
        .all()
    }
    series = []
    for offset in range(days):
        day = (since + timedelta(days=offset)).date().isoformat()
        total, failed = daily.get(day, (0, 0))
        series.append({"date": day, "requests": total, "errors": failed})

    wallet_totals = db.query(
        func.coalesce(func.sum(GatewayAccountWallet.balance_nanos), 0),
        func.coalesce(func.sum(GatewayAccountWallet.reserved_nanos), 0),
    ).one()
    legacy_wallets = _legacy_wallet_totals(db)
    wallet_balance = int(wallet_totals[0]) + sum(
        balance for balance, _ in legacy_wallets.values()
    )
    wallet_reserved = int(wallet_totals[1]) + sum(
        reserved for _, reserved in legacy_wallets.values()
    )
    revenue_all = (
        db.query(func.coalesce(func.sum(GatewayPaddleTopUp.amount_nanos), 0))
        .filter(GatewayPaddleTopUp.status == "completed")
        .scalar()
    )
    revenue_30d = (
        db.query(func.coalesce(func.sum(GatewayPaddleTopUp.amount_nanos), 0))
        .filter(
            GatewayPaddleTopUp.status == "completed",
            GatewayPaddleTopUp.completed_at >= now - timedelta(days=30),
        )
        .scalar()
    )
    fees_30d = (
        db.query(func.coalesce(func.sum(GatewayChargeEstimate.estimated_fee_nanos), 0))
        .filter(
            GatewayChargeEstimate.is_billable.is_(True),
            GatewayChargeEstimate.created_at >= now - timedelta(days=30),
        )
        .scalar()
    )

    top_users = (
        db.query(User.id, User.email, func.count(GatewayUsageEvent.id).label("n"))
        .join(GatewayAPIKey, GatewayAPIKey.user_id == User.id)
        .join(GatewayUsageEvent, GatewayUsageEvent.api_key_id == GatewayAPIKey.id)
        .filter(GatewayUsageEvent.created_at >= week_ago)
        .group_by(User.id, User.email)
        .order_by(func.count(GatewayUsageEvent.id).desc())
        .limit(5)
        .all()
    )
    recent_users = db.query(User).order_by(User.id.desc()).limit(5).all()

    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    budget = (
        db.query(GroqOptimizerMonthlyBudget)
        .filter(GroqOptimizerMonthlyBudget.month_start == month_start)
        .one_or_none()
    )
    configured_budget = os.getenv("GROQ_OPTIMIZER_MONTHLY_BUDGET_USD", "").strip()
    optimizer_bypass_since = now - timedelta(hours=24)
    optimizer_bypass_count = (
        db.query(func.count(GatewayOptimizerBypassEvent.id))
        .filter(GatewayOptimizerBypassEvent.created_at >= optimizer_bypass_since)
        .scalar()
        or 0
    )
    latest_optimizer_bypass = (
        db.query(GatewayOptimizerBypassEvent)
        .filter(GatewayOptimizerBypassEvent.created_at >= optimizer_bypass_since)
        .order_by(
            GatewayOptimizerBypassEvent.created_at.desc(),
            GatewayOptimizerBypassEvent.id.desc(),
        )
        .first()
    )

    return {
        "users": {
            "total": db.query(func.count(User.id)).scalar() or 0,
            "new_7d": db.query(func.count(User.id))
            .filter(User.created_at >= week_ago)
            .scalar()
            or 0,
            "suspended": db.query(func.count(GatewayAccountStatus.user_id))
            .filter(GatewayAccountStatus.is_suspended.is_(True))
            .scalar()
            or 0,
        },
        "keys": {
            "active": db.query(func.count(GatewayAPIKey.id))
            .filter(GatewayAPIKey.is_active.is_(True))
            .scalar()
            or 0,
            "total": db.query(func.count(GatewayAPIKey.id)).scalar() or 0,
        },
        "requests": {
            "today": count_events(today),
            "last_7d": requests_7d,
            "errors_7d": failed_7d,
            "error_rate_7d": round(failed_7d / requests_7d, 4) if requests_7d else 0,
            "series": series,
        },
        "money": {
            "customer_balances_usd": _usd(wallet_balance),
            "reserved_usd": _usd(wallet_reserved),
            "topups_total_usd": _usd(revenue_all),
            "topups_30d_usd": _usd(revenue_30d),
            "billable_usage_30d_usd": _usd(fees_30d),
            "pending_topups": db.query(func.count(GatewayPaddleTopUp.id))
            .filter(GatewayPaddleTopUp.status == "pending")
            .scalar()
            or 0,
        },
        "optimizer_budget": {
            "monthly_budget_usd": configured_budget or None,
            "spent_usd": _usd(budget.spent_nanos if budget else 0),
            "reserved_usd": _usd(budget.reserved_nanos if budget else 0),
        },
        "optimizer_bypasses_24h": {
            "count": optimizer_bypass_count,
            "latest": (
                {
                    "at": _iso(latest_optimizer_bypass.created_at),
                    "failure_type": latest_optimizer_bypass.failure_type,
                    "failure_stage": latest_optimizer_bypass.failure_stage,
                    "status_code": latest_optimizer_bypass.status_code,
                }
                if latest_optimizer_bypass
                else None
            ),
        },
        "feedback_unresolved": _unresolved_feedback_count(db),
        "models_30d": model_breakdown(db),
        "top_users_7d": [
            {"id": uid, "email": email, "requests": n} for uid, email, n in top_users
        ],
        "recent_signups": [
            {"id": u.id, "email": u.email, "created_at": _iso(u.created_at)}
            for u in recent_users
        ],
    }


def _unresolved_feedback_count(db) -> int:
    return (
        db.query(func.count(GatewayFeedback.id))
        .outerjoin(
            GatewayFeedbackStatus, GatewayFeedbackStatus.feedback_id == GatewayFeedback.id
        )
        .filter(func.coalesce(GatewayFeedbackStatus.is_resolved, False).is_(False))
        .scalar()
        or 0
    )


# ---------------------------------------------------------------
# Users
# ---------------------------------------------------------------
def list_users(
    db,
    search: str = "",
    status: str = "all",
    sort: str = "newest",
    limit: int = 25,
    offset: int = 0,
) -> dict:
    query = db.query(User).outerjoin(
        GatewayAccountStatus, GatewayAccountStatus.user_id == User.id
    )
    term = search.strip().lower()
    if term:
        escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        filters = [func.lower(User.email).like(f"%{escaped}%", escape="\\")]
        if term.isdigit():
            filters.append(User.id == int(term))
        query = query.filter(or_(*filters))
    if status == "suspended":
        query = query.filter(GatewayAccountStatus.is_suspended.is_(True))
    elif status == "active":
        query = query.filter(
            func.coalesce(GatewayAccountStatus.is_suspended, False).is_(False)
        )
    total = query.count()
    order = {
        "oldest": (User.id.asc(),),
        "email": (func.lower(User.email).asc(),),
    }.get(sort, (User.id.desc(),))
    users = query.order_by(*order).offset(offset).limit(limit).all()
    ids = [user.id for user in users]
    since = _now() - timedelta(days=30)

    keys = {uid: (0, 0) for uid in ids}
    usage = {uid: (0, None) for uid in ids}
    balances: dict[int, int] = {}
    suspended: dict[int, bool] = {}
    if ids:
        for uid, total_keys, active_keys in (
            db.query(
                GatewayAPIKey.user_id,
                func.count(GatewayAPIKey.id),
                func.sum(case((GatewayAPIKey.is_active.is_(True), 1), else_=0)),
            )
            .outerjoin(GatewayDemoKey, GatewayDemoKey.api_key_id == GatewayAPIKey.id)
            .filter(GatewayAPIKey.user_id.in_(ids))
            .filter(GatewayDemoKey.api_key_id.is_(None))
            .group_by(GatewayAPIKey.user_id)
            .all()
        ):
            keys[uid] = (total_keys, active_keys or 0)
        for uid, n, last in (
            db.query(
                GatewayAPIKey.user_id,
                func.count(GatewayUsageEvent.id),
                func.max(GatewayUsageEvent.created_at),
            )
            .join(GatewayUsageEvent, GatewayUsageEvent.api_key_id == GatewayAPIKey.id)
            .outerjoin(GatewayDemoKey, GatewayDemoKey.api_key_id == GatewayAPIKey.id)
            .filter(GatewayAPIKey.user_id.in_(ids), GatewayUsageEvent.created_at >= since)
            .filter(GatewayDemoKey.api_key_id.is_(None))
            .group_by(GatewayAPIKey.user_id)
            .all()
        ):
            usage[uid] = (n, last)
        balances = {
            uid: balance - reserved
            for uid, balance, reserved in db.query(
                GatewayAccountWallet.user_id,
                GatewayAccountWallet.balance_nanos,
                GatewayAccountWallet.reserved_nanos,
            )
            .filter(GatewayAccountWallet.user_id.in_(ids))
            .all()
        }
        balances.update(
            {
                uid: balance - reserved
                for uid, (balance, reserved) in _legacy_wallet_totals(db, ids).items()
            }
        )
        suspended = {
            uid: flag
            for uid, flag in db.query(
                GatewayAccountStatus.user_id, GatewayAccountStatus.is_suspended
            )
            .filter(GatewayAccountStatus.user_id.in_(ids))
            .all()
        }
    return {
        "total": total,
        "users": [
            {
                "id": user.id,
                "email": user.email,
                "created_at": _iso(user.created_at),
                "is_suspended": bool(suspended.get(user.id)),
                "total_keys": keys[user.id][0],
                "active_keys": keys[user.id][1],
                "available_balance_usd": _usd(balances.get(user.id, 0)),
                "requests_30d": usage[user.id][0],
                "last_request_at": _iso(usage[user.id][1]),
            }
            for user in users
        ],
    }


def user_detail(db, user_id: int) -> dict:
    user = _get_user(db, user_id)
    status = (
        db.query(GatewayAccountStatus)
        .filter(GatewayAccountStatus.user_id == user_id)
        .one_or_none()
    )
    keys = (
        db.query(GatewayAPIKey)
        .filter(GatewayAPIKey.user_id == user_id)
        .outerjoin(GatewayDemoKey, GatewayDemoKey.api_key_id == GatewayAPIKey.id)
        .filter(GatewayDemoKey.api_key_id.is_(None))
        .order_by(GatewayAPIKey.id.desc())
        .all()
    )
    key_ids = [key.id for key in keys]
    since30 = _now() - timedelta(days=30)
    per_key = {}
    daily: dict[str, int] = {}
    outcomes: dict[str, int] = {}
    if key_ids:
        per_key = {
            kid: (n, last)
            for kid, n, last in db.query(
                GatewayUsageEvent.api_key_id,
                func.count(GatewayUsageEvent.id),
                func.max(GatewayUsageEvent.created_at),
            )
            .filter(GatewayUsageEvent.api_key_id.in_(key_ids))
            .group_by(GatewayUsageEvent.api_key_id)
            .all()
        }
        daily = {
            str(day)[:10]: n
            for day, n in db.query(
                func.date(GatewayUsageEvent.created_at), func.count(GatewayUsageEvent.id)
            )
            .filter(
                GatewayUsageEvent.api_key_id.in_(key_ids),
                GatewayUsageEvent.created_at >= since30,
            )
            .group_by(func.date(GatewayUsageEvent.created_at))
            .all()
        }
        outcomes = {
            outcome: n
            for outcome, n in db.query(
                GatewayUsageEvent.outcome, func.count(GatewayUsageEvent.id)
            )
            .filter(
                GatewayUsageEvent.api_key_id.in_(key_ids),
                GatewayUsageEvent.created_at >= since30,
            )
            .group_by(GatewayUsageEvent.outcome)
            .all()
        }
    wallet = (
        db.query(GatewayAccountWallet)
        .filter(GatewayAccountWallet.user_id == user_id)
        .one_or_none()
    )
    balance_nanos, reserved_nanos = (
        (wallet.balance_nanos, wallet.reserved_nanos)
        if wallet
        else _legacy_wallet_totals(db, [user_id]).get(user_id, (0, 0))
    )
    transactions = (
        db.query(GatewayWalletTransaction)
        .filter(GatewayWalletTransaction.api_key_id.in_(key_ids or [-1]))
        .order_by(GatewayWalletTransaction.id.desc())
        .limit(30)
        .all()
    )
    top_ups = (
        db.query(GatewayPaddleTopUp)
        .filter(GatewayPaddleTopUp.user_id == user_id)
        .order_by(GatewayPaddleTopUp.id.desc())
        .limit(20)
        .all()
    )
    enterprise_purchases = (
        db.query(GatewayEnterprisePlanPurchase)
        .filter(GatewayEnterprisePlanPurchase.user_id == user_id)
        .order_by(GatewayEnterprisePlanPurchase.created_at.desc())
        .limit(20)
        .all()
    )
    feedback = (
        db.query(GatewayFeedback)
        .filter(GatewayFeedback.user_id == user_id)
        .order_by(GatewayFeedback.id.desc())
        .limit(20)
        .all()
    )
    audit = (
        db.query(GatewayOwnerAuditLog)
        .filter(GatewayOwnerAuditLog.target_user_id == user_id)
        .order_by(GatewayOwnerAuditLog.id.desc())
        .limit(30)
        .all()
    )
    firebase = (
        db.query(FirebaseAccount).filter(FirebaseAccount.user_id == user_id).one_or_none()
    )
    today = _now().date()
    return {
        "id": user.id,
        "email": user.email,
        "created_at": _iso(user.created_at),
        "has_login": firebase is not None,
        "is_suspended": bool(status and status.is_suspended),
        "suspension_reason": status.suspension_reason if status else None,
        "owner_notes": status.owner_notes if status else "",
        "max_active_keys": _key_limit(db, user_id),
        "rate_limit_override": rate_limit_override(db, user_id),
        "wallet": {
            "balance_usd": _usd(balance_nanos),
            "reserved_usd": _usd(reserved_nanos),
            "available_usd": _usd(balance_nanos - reserved_nanos),
        },
        "keys": [
            {
                "id": key.id,
                "label": key.label,
                "is_active": key.is_active,
                "created_at": _iso(key.created_at),
                "total_requests": per_key.get(key.id, (0, None))[0],
                "last_used_at": _iso(per_key.get(key.id, (0, None))[1]),
            }
            for key in keys
        ],
        "usage_30d": {
            "daily": [
                {
                    "date": (today - timedelta(days=offset)).isoformat(),
                    "requests": daily.get((today - timedelta(days=offset)).isoformat(), 0),
                }
                for offset in range(29, -1, -1)
            ],
            "outcomes": outcomes,
        },
        "transactions": [
            {
                "id": tx.id,
                "kind": tx.kind,
                "amount_usd": _usd(tx.amount_nanos),
                "balance_after_usd": _usd(tx.balance_after_nanos),
                "created_at": _iso(tx.created_at),
            }
            for tx in transactions
        ],
        "top_ups": [
            {
                "id": item.id,
                "amount_usd": _usd(item.amount_nanos),
                "status": item.status,
                "created_at": _iso(item.created_at),
            }
            for item in top_ups
        ],
        "enterprise_purchases": [
            {
                "transaction_id": item.paddle_transaction_id,
                "amount_usd": _usd(item.amount_nanos),
                "max_active_keys": item.max_active_keys,
                "status": item.status,
                "created_at": _iso(item.created_at),
                "completed_at": _iso(item.completed_at),
            }
            for item in enterprise_purchases
        ],
        "feedback": [
            {
                "id": item.id,
                "category": item.category,
                "message": item.message,
                "created_at": _iso(item.created_at),
            }
            for item in feedback
        ],
        "audit": [_audit_dict(item) for item in audit],
    }


def _audit_dict(item: GatewayOwnerAuditLog) -> dict:
    return {
        "id": item.id,
        "created_at": _iso(item.created_at),
        "actor": item.actor_email,
        "action": item.action,
        "target_user_id": item.target_user_id,
        "details": item.details,
    }


# ---------------------------------------------------------------
# Mutations. Each commits and writes an audit entry atomically.
# ---------------------------------------------------------------
def set_suspension(db, actor: str, user_id: int, suspended: bool, reason: str) -> None:
    _get_user(db, user_id)
    row = _status_row(db, user_id)
    row.is_suspended = suspended
    row.suspension_reason = reason.strip()[:500] or None if suspended else None
    record_audit(
        db, actor, "suspend" if suspended else "unsuspend", user_id, reason.strip()
    )
    db.commit()


def set_notes(db, actor: str, user_id: int, notes: str) -> None:
    _get_user(db, user_id)
    row = _status_row(db, user_id)
    row.owner_notes = notes.strip() or None
    record_audit(db, actor, "update_notes", user_id)
    db.commit()


def adjust_balance(
    db,
    actor: str,
    user_id: int,
    wallet: GatewayAccountWallet,
    direction: str,
    amount_usd: Decimal,
    reason: str,
) -> dict:
    """`wallet` must be a locked wallet row for `user_id` (see main)."""
    try:
        amount = Decimal(amount_usd)
    except (InvalidOperation, TypeError):
        raise OwnerActionError(400, "Amount is invalid.")
    if not amount.is_finite() or amount <= 0 or amount > MAX_ADJUSTMENT_USD:
        raise OwnerActionError(
            400, f"Amount must be greater than 0 and at most {MAX_ADJUSTMENT_USD} USD."
        )
    nanos = int(amount * NANOS_PER_USD)
    if nanos <= 0:
        raise OwnerActionError(400, "Amount is too small.")
    key = (
        db.query(GatewayAPIKey)
        .filter(GatewayAPIKey.user_id == user_id)
        .order_by(GatewayAPIKey.id.desc())
        .first()
    )
    if key is None:
        raise OwnerActionError(
            409, "The ledger needs an API key; this user has not created one yet."
        )
    if direction == "debit":
        if wallet.balance_nanos - wallet.reserved_nanos < nanos:
            raise OwnerActionError(
                409, "Debit exceeds the available (unreserved) balance."
            )
        wallet.balance_nanos -= nanos
        kind, signed = "owner_debit", -nanos
    else:
        wallet.balance_nanos += nanos
        kind, signed = "owner_credit", nanos
    wallet.updated_at = _now()
    db.add(
        GatewayWalletTransaction(
            api_key_id=key.id,
            kind=kind,
            amount_nanos=signed,
            balance_after_nanos=wallet.balance_nanos,
        )
    )
    record_audit(db, actor, kind, user_id, f"{direction} {amount} USD: {reason.strip()}")
    db.commit()
    return {"balance_usd": _usd(wallet.balance_nanos)}


def set_key_limit(db, actor: str, user_id: int, limit: int) -> None:
    _get_user(db, user_id)
    if limit < 1 or limit > MAX_KEY_LIMIT:
        raise OwnerActionError(400, f"Key limit must be between 1 and {MAX_KEY_LIMIT}.")
    row = (
        db.query(GatewayEnterpriseEntitlement)
        .filter(GatewayEnterpriseEntitlement.user_id == user_id)
        .with_for_update()
        .one_or_none()
    )
    if row is None:
        db.add(GatewayEnterpriseEntitlement(user_id=user_id, max_active_keys=limit))
    else:
        row.max_active_keys = limit
    record_audit(db, actor, "set_key_limit", user_id, str(limit))
    db.commit()


def set_key_active(db, actor: str, user_id: int, key_id: int, active: bool) -> None:
    _get_user(db, user_id)
    key = (
        db.query(GatewayAPIKey)
        .filter(GatewayAPIKey.id == key_id, GatewayAPIKey.user_id == user_id)
        .with_for_update()
        .one_or_none()
    )
    if key is None:
        raise OwnerActionError(404, "API key not found.")
    if (
        db.query(GatewayDemoKey.api_key_id)
        .filter(GatewayDemoKey.api_key_id == key_id)
        .one_or_none()
        is not None
    ):
        raise OwnerActionError(409, "Manage demo keys from the dedicated demo-key page.")
    if active and not key.is_active:
        active_count = (
            db.query(func.count(GatewayAPIKey.id))
            .outerjoin(GatewayDemoKey, GatewayDemoKey.api_key_id == GatewayAPIKey.id)
            .filter(GatewayAPIKey.user_id == user_id, GatewayAPIKey.is_active.is_(True))
            .filter(GatewayDemoKey.api_key_id.is_(None))
            .scalar()
        )
        if active_count >= _key_limit(db, user_id):
            raise OwnerActionError(409, "Restoring this key would exceed the key limit.")
    key.is_active = active
    record_audit(
        db, actor, "restore_key" if active else "revoke_key", user_id, f"key {key_id}"
    )
    db.commit()


def rate_limit_override(db, user_id: int) -> int | None:
    row = (
        db.query(GatewayRateLimitOverride.requests_per_minute)
        .filter(GatewayRateLimitOverride.user_id == user_id)
        .one_or_none()
    )
    return row[0] if row else None


def list_demo_keys(db, user_id: int) -> list[dict]:
    rows = (
        db.query(GatewayDemoKey, GatewayAPIKey)
        .join(GatewayAPIKey, GatewayAPIKey.id == GatewayDemoKey.api_key_id)
        .filter(GatewayAPIKey.user_id == user_id)
        .order_by(GatewayDemoKey.created_at.desc())
        .all()
    )
    now = _now()
    return [
        {
            "api_key_id": key.id,
            "label": key.label,
            "is_active": key.is_active and now < demo.expires_at,
            "created_at": _iso(demo.created_at),
            "expires_at": _iso(demo.expires_at),
            "max_usage_usd": _usd(demo.max_usage_nanos),
            "spent_usage_usd": _usd(demo.spent_nanos),
            "reserved_usage_usd": _usd(demo.reserved_nanos),
            "remaining_usage_usd": _usd(
                max(0, demo.max_usage_nanos - demo.spent_nanos - demo.reserved_nanos)
            ),
        }
        for demo, key in rows
    ]


def revoke_demo_key(db, actor: str, user_id: int, api_key_id: int) -> None:
    key = (
        db.query(GatewayAPIKey)
        .filter(
            GatewayAPIKey.id == api_key_id,
            GatewayAPIKey.user_id == user_id,
        )
        .with_for_update()
        .one_or_none()
    )
    demo = (
        db.query(GatewayDemoKey)
        .filter(GatewayDemoKey.api_key_id == api_key_id)
        .with_for_update()
        .one_or_none()
    )
    if key is None or demo is None:
        raise OwnerActionError(404, "Demo key not found.")
    if key.is_active:
        key.is_active = False
        record_audit(
            db, actor, "revoke_demo_key", user_id, f"demo key {api_key_id}"
        )
        db.commit()


def set_rate_limit(db, actor: str, user_id: int, limit: int | None) -> None:
    _get_user(db, user_id)
    if limit is not None and not 1 <= limit <= MAX_RATE_LIMIT:
        raise OwnerActionError(
            400, f"Rate limit must be between 1 and {MAX_RATE_LIMIT} per minute."
        )
    row = (
        db.query(GatewayRateLimitOverride)
        .filter(GatewayRateLimitOverride.user_id == user_id)
        .with_for_update()
        .one_or_none()
    )
    if limit is None:
        if row is not None:
            db.delete(row)
    elif row is None:
        db.add(GatewayRateLimitOverride(user_id=user_id, requests_per_minute=limit))
    else:
        row.requests_per_minute = limit
    record_audit(
        db, actor, "set_rate_limit", user_id, "default" if limit is None else str(limit)
    )
    db.commit()


def list_payments(db, status: str = "all", limit: int = 50, offset: int = 0) -> dict:
    topups = db.query(GatewayPaddleTopUp, User.email).join(
        User, User.id == GatewayPaddleTopUp.user_id
    )
    if status in ("pending", "completed"):
        topups = topups.filter(GatewayPaddleTopUp.status == status)
    purchases = db.query(GatewayEnterprisePlanPurchase, User.email).join(
        User, User.id == GatewayEnterprisePlanPurchase.user_id
    )
    if status in ("pending", "completed"):
        purchases = purchases.filter(GatewayEnterprisePlanPurchase.status == status)
    total = topups.count() + purchases.count()
    fetch_limit = offset + limit
    rows = [
        (
            item.created_at,
            item.paddle_transaction_id,
            {
                "id": f"topup-{item.id}",
                "user_id": item.user_id,
                "email": email,
                "type": "wallet_top_up",
                "type_label": "Wallet top-up",
                "amount_usd": _usd(item.amount_nanos),
                "status": item.status,
                "transaction_id": item.paddle_transaction_id,
                "created_at": _iso(item.created_at),
                "completed_at": _iso(item.completed_at),
            },
        )
        for item, email in topups.order_by(
            GatewayPaddleTopUp.created_at.desc(), GatewayPaddleTopUp.id.desc()
        )
        .limit(fetch_limit)
        .all()
    ]
    rows.extend(
        (
            item.created_at,
            item.paddle_transaction_id,
            {
                "id": f"enterprise-{item.paddle_transaction_id}",
                "user_id": item.user_id,
                "email": email,
                "type": "enterprise_plan",
                "type_label": f"Enterprise plan ({item.max_active_keys} keys)",
                "amount_usd": _usd(item.amount_nanos),
                "status": item.status,
                "transaction_id": item.paddle_transaction_id,
                "created_at": _iso(item.created_at),
                "completed_at": _iso(item.completed_at),
            },
        )
        for item, email in purchases.order_by(
            GatewayEnterprisePlanPurchase.created_at.desc(),
            GatewayEnterprisePlanPurchase.paddle_transaction_id.desc(),
        )
        .limit(fetch_limit)
        .all()
    )
    rows.sort(key=lambda row: (row[0], row[1]), reverse=True)
    return {
        "total": total,
        "items": [row[2] for row in rows[offset : offset + limit]],
    }


def list_activity(
    db, errors_only: bool = False, user_id: int | None = None, limit: int = 100, offset: int = 0
) -> dict:
    query = (
        db.query(GatewayUsageEvent, GatewayAPIKey.label, User.id, User.email)
        .join(GatewayAPIKey, GatewayAPIKey.id == GatewayUsageEvent.api_key_id)
        .join(User, User.id == GatewayAPIKey.user_id)
    )
    if errors_only:
        query = query.filter(GatewayUsageEvent.status_code >= 400)
    if user_id is not None:
        query = query.filter(User.id == user_id)
    total = query.count()
    rows = query.order_by(GatewayUsageEvent.id.desc()).offset(offset).limit(limit).all()
    return {
        "total": total,
        "items": [
            {
                "id": event.id,
                "created_at": _iso(event.created_at),
                "user_id": uid,
                "email": email,
                "key_label": label,
                "outcome": event.outcome,
                "status_code": event.status_code,
                "model": event.model,
                "complexity": event.complexity,
                "input_tokens": event.input_tokens,
                "output_tokens": event.output_tokens,
            }
            for event, label, uid, email in rows
        ],
    }


def model_breakdown(db, days: int = 30) -> list[dict]:
    since = _now() - timedelta(days=days)
    rows = (
        db.query(
            GatewayUsageEvent.model,
            func.count(GatewayUsageEvent.id),
            func.coalesce(func.sum(GatewayUsageEvent.input_tokens), 0),
            func.coalesce(func.sum(GatewayUsageEvent.output_tokens), 0),
        )
        .filter(GatewayUsageEvent.created_at >= since)
        .group_by(GatewayUsageEvent.model)
        .order_by(func.count(GatewayUsageEvent.id).desc())
        .limit(15)
        .all()
    )
    return [
        {
            "model": model or "(none)",
            "requests": n,
            "input_tokens": int(inp),
            "output_tokens": int(out),
        }
        for model, n, inp, out in rows
    ]


def _csv_cell(value) -> str:
    text = "" if value is None else str(value)
    if text[:1] in ("=", "+", "-", "@", "\t", "\r"):
        text = "'" + text
    return '"' + text.replace('"', '""') + '"'


def users_csv(db) -> str:
    header = [
        "id", "email", "created_at", "suspended", "total_keys", "active_keys",
        "available_balance_usd", "requests_30d", "last_request_at",
    ]
    lines = [",".join(header)]
    offset = 0
    while True:
        page = list_users(db, limit=100, offset=offset, sort="oldest")["users"]
        if not page:
            break
        for user in page:
            lines.append(
                ",".join(
                    _csv_cell(user[column] if column != "suspended" else user["is_suspended"])
                    for column in header
                )
            )
        offset += 100
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------
# Feedback inbox and audit log
# ---------------------------------------------------------------
def list_feedback(db, resolved: str = "open", limit: int = 50, offset: int = 0) -> dict:
    query = (
        db.query(GatewayFeedback, User.email, GatewayFeedbackStatus.is_resolved)
        .join(User, User.id == GatewayFeedback.user_id)
        .outerjoin(
            GatewayFeedbackStatus, GatewayFeedbackStatus.feedback_id == GatewayFeedback.id
        )
    )
    flag = func.coalesce(GatewayFeedbackStatus.is_resolved, False)
    if resolved == "open":
        query = query.filter(flag.is_(False))
    elif resolved == "resolved":
        query = query.filter(flag.is_(True))
    total = query.count()
    rows = query.order_by(GatewayFeedback.id.desc()).offset(offset).limit(limit).all()
    return {
        "total": total,
        "items": [
            {
                "id": item.id,
                "user_id": item.user_id,
                "email": email,
                "category": item.category,
                "message": item.message,
                "created_at": _iso(item.created_at),
                "is_resolved": bool(is_resolved),
            }
            for item, email, is_resolved in rows
        ],
    }


def set_feedback_resolved(db, actor: str, feedback_id: int, resolved: bool) -> None:
    feedback = (
        db.query(GatewayFeedback).filter(GatewayFeedback.id == feedback_id).one_or_none()
    )
    if feedback is None:
        raise OwnerActionError(404, "Feedback not found.")
    row = (
        db.query(GatewayFeedbackStatus)
        .filter(GatewayFeedbackStatus.feedback_id == feedback_id)
        .one_or_none()
    )
    if row is None:
        row = GatewayFeedbackStatus(feedback_id=feedback_id)
        db.add(row)
    row.is_resolved = resolved
    row.updated_at = _now()
    record_audit(
        db,
        actor,
        "resolve_feedback" if resolved else "reopen_feedback",
        feedback.user_id,
        f"feedback {feedback_id}",
    )
    db.commit()


def list_audit(db, limit: int = 100, offset: int = 0) -> dict:
    query = db.query(GatewayOwnerAuditLog)
    return {
        "total": query.count(),
        "items": [
            _audit_dict(item)
            for item in query.order_by(GatewayOwnerAuditLog.id.desc())
            .offset(offset)
            .limit(limit)
            .all()
        ],
    }
