# services/commission_service.py
"""Verified-payment commission calculation and promoter balance helpers."""

import uuid
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from database import db_fetchrow, db_fetchval, db_execute
from services.notification_service import create_notification


def _parse_dt(val: Any) -> Optional[datetime]:
    if not val:
        return None
    if isinstance(val, datetime):
        return val.replace(tzinfo=None)
    try:
        return datetime.fromisoformat(str(val).replace("Z", "")).replace(tzinfo=None)
    except Exception:
        return None


async def calculate_and_create_commission(
    conn: Any,
    payment_row: Dict[str, Any],
) -> Optional[Dict[str, Any]]:
    """
    Create a commission ONLY for a verified paid subscription payment
    where the customer was validly referred by an approved promoter.
    Idempotent on payment_id.
    """
    if payment_row.get("status") != "paid":
        return None

    existing = await db_fetchrow(
        conn, "SELECT id FROM commissions WHERE payment_id = $1", payment_row["id"]
    )
    if existing:
        return existing

    customer_id = payment_row["user_id"]
    referral = await db_fetchrow(
        conn, "SELECT * FROM referrals WHERE customer_user_id = $1", customer_id
    )
    if not referral:
        return None

    promoter = await db_fetchrow(
        conn, "SELECT * FROM promoters WHERE id = $1", referral["promoter_id"]
    )
    if not promoter or promoter.get("status") != "approved":
        return None

    # Fraud check: never generate commission for self-referral
    if promoter["user_id"] == customer_id:
        return None

    # Find active commission rule (plan-specific first, then global default)
    rule = await db_fetchrow(
        conn,
        """SELECT * FROM commission_rules
           WHERE is_active = 1 AND (plan_id = $1 OR plan_id IS NULL)
           ORDER BY CASE WHEN plan_id = $1 THEN 0 ELSE 1 END, created_at DESC
           LIMIT 1""",
        payment_row["plan_id"],
    )
    if not rule:
        return None

    # Check duration eligibility from referral date
    duration_days = rule.get("duration_days")
    ref_dt = _parse_dt(referral.get("created_at"))
    if duration_days and ref_dt:
        if (datetime.utcnow() - ref_dt).days > int(duration_days):
            return None

    # If non-recurring, allow only one non-reversed commission per referral
    if not rule.get("is_recurring"):
        prior_count = await db_fetchval(
            conn,
            "SELECT COUNT(*) FROM commissions WHERE referral_id = $1 AND status != 'reversed'",
            referral["id"],
            default=0,
        )
        if prior_count > 0:
            return None

    gross = float(payment_row["amount"])
    rate = float(rule["percentage"])
    commission_amount = round((gross * rate) / 100.0, 2)
    if commission_amount <= 0:
        return None

    commission_id = str(uuid.uuid4())
    await db_execute(
        conn,
        """INSERT INTO commissions
           (id, promoter_id, referral_id, customer_user_id, subscription_id, payment_id, rule_id,
            gross_amount, commission_rate, commission_amount, currency, status)
           VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, 'pending')""",
        commission_id,
        promoter["id"],
        referral["id"],
        customer_id,
        payment_row["subscription_id"],
        payment_row["id"],
        rule["id"],
        gross,
        rate,
        commission_amount,
        payment_row.get("currency", "TZS"),
    )

    # Mark referral as converted
    await db_execute(
        conn,
        "UPDATE referrals SET status = 'converted' WHERE id = $1 AND status != 'converted'",
        referral["id"],
    )

    await create_notification(
        conn,
        promoter["user_id"],
        "New Commission Earned",
        f"You earned {commission_amount:,.0f} {payment_row.get('currency', 'TZS')} ({rate:.0f}%) from a verified subscription payment.",
        "commission_created",
        {"commission_id": commission_id, "amount": commission_amount},
    )

    return await db_fetchrow(conn, "SELECT * FROM commissions WHERE id = $1", commission_id)


async def get_promoter_balances(conn: Any, promoter_id: str) -> Dict[str, float]:
    """Compute promoter commission totals and withdrawable balance."""
    pending = float(await db_fetchval(
        conn,
        "SELECT COALESCE(SUM(commission_amount), 0) FROM commissions WHERE promoter_id = $1 AND status = 'pending'",
        promoter_id,
        default=0,
    ))
    approved = float(await db_fetchval(
        conn,
        "SELECT COALESCE(SUM(commission_amount), 0) FROM commissions WHERE promoter_id = $1 AND status = 'approved'",
        promoter_id,
        default=0,
    ))
    paid_commissions = float(await db_fetchval(
        conn,
        "SELECT COALESCE(SUM(commission_amount), 0) FROM commissions WHERE promoter_id = $1 AND status = 'paid'",
        promoter_id,
        default=0,
    ))
    rejected = float(await db_fetchval(
        conn,
        "SELECT COALESCE(SUM(commission_amount), 0) FROM commissions WHERE promoter_id = $1 AND status = 'rejected'",
        promoter_id,
        default=0,
    ))
    reversed_amt = float(await db_fetchval(
        conn,
        "SELECT COALESCE(SUM(commission_amount), 0) FROM commissions WHERE promoter_id = $1 AND status = 'reversed'",
        promoter_id,
        default=0,
    ))

    locked_withdrawals = float(await db_fetchval(
        conn,
        """SELECT COALESCE(SUM(amount), 0) FROM withdrawals
           WHERE promoter_id = $1 AND status IN ('requested', 'under_review', 'approved', 'processing', 'paid')""",
        promoter_id,
        default=0,
    ))
    paid_withdrawals = float(await db_fetchval(
        conn,
        "SELECT COALESCE(SUM(amount), 0) FROM withdrawals WHERE promoter_id = $1 AND status = 'paid'",
        promoter_id,
        default=0,
    ))

    total_earned = approved + paid_commissions
    available_balance = max(0.0, round(total_earned - locked_withdrawals, 2))
    return {
        "total_earnings": round(total_earned + pending, 2),
        "pending_commission": round(pending, 2),
        "approved_commission": round(approved, 2),
        "paid_commission": round(paid_withdrawals, 2),
        "rejected_commission": round(rejected, 2),
        "reversed_commission": round(reversed_amt, 2),
        "available_balance": available_balance,
    }
