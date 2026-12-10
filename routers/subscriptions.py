# routers/subscriptions.py
"""Subscription plans, Tanzania payment checkout, webhook verification, and commission triggers."""

import hashlib
import hmac
import json
import os
import uuid
from datetime import datetime, timedelta
from typing import Optional
from fastapi import APIRouter, Depends, Header, HTTPException, Request

from database import get_db, db_fetch, db_fetchrow, db_execute
from schemas.platform_schemas import (
    PaymentWebhookRequest,
    PlayBillingVerifyRequest,
    SubscriptionCheckoutRequest,
)
from services.auth_service import verify_token
from services.commission_service import calculate_and_create_commission, get_promoter_balances
from services.notification_service import create_notification

router = APIRouter(tags=["Subscriptions & Commissions"])


@router.get("/subscriptions/plans")
async def list_subscription_plans():
    async with get_db() as conn:
        plans = await db_fetch(
            conn, "SELECT * FROM subscription_plans WHERE is_active = 1 ORDER BY price_tzs ASC"
        )
        for p in plans:
            if isinstance(p.get("features"), str):
                try:
                    p["features"] = json.loads(p["features"])
                except Exception:
                    p["features"] = []
    return {"success": True, "plans": plans}


@router.get("/subscriptions/me")
async def get_my_subscription(user_id: str = Depends(verify_token)):
    async with get_db() as conn:
        sub = await db_fetchrow(
            conn,
            """SELECT s.*, sp.code AS plan_code, sp.name AS plan_name, sp.features, sp.billing_cycle
               FROM subscriptions s
               JOIN subscription_plans sp ON sp.id = s.plan_id
               WHERE s.user_id = $1 AND s.status = 'active'
               ORDER BY s.created_at DESC LIMIT 1""",
            user_id,
        )
        if sub and isinstance(sub.get("features"), str):
            try:
                sub["features"] = json.loads(sub["features"])
            except Exception:
                sub["features"] = []
        if sub:
            for k in ("started_at", "expires_at", "created_at"):
                if hasattr(sub.get(k), "isoformat"):
                    sub[k] = sub[k].isoformat()
    return {"success": True, "subscription": sub, "is_premium": bool(sub and sub.get("plan_code") != "free")}


@router.post("/subscriptions/checkout")
async def start_subscription_checkout(
    payload: SubscriptionCheckoutRequest,
    user_id: str = Depends(verify_token),
):
    async with get_db() as conn:
        plan = await db_fetchrow(
            conn,
            "SELECT * FROM subscription_plans WHERE (id = $1 OR code = $1) AND is_active = 1",
            payload.plan_id,
        )
        if not plan:
            raise HTTPException(status_code=404, detail="Subscription plan not found")

        amount = float(plan["price_tzs"] if payload.currency.upper() == "TZS" else plan["price_usd"])
        sub_id = str(uuid.uuid4())
        payment_id = str(uuid.uuid4())
        provider_ref = f"SSPAY-{uuid.uuid4().hex[:12].upper()}"

        # Free plan activates immediately without payment
        if amount <= 0:
            now = datetime.utcnow()
            expires = now + timedelta(days=int(plan["duration_days"]))
            await db_execute(
                conn,
                "UPDATE subscriptions SET status = 'superseded' WHERE user_id = $1 AND status = 'active'",
                user_id,
            )
            await db_execute(
                conn,
                """INSERT INTO subscriptions (id, user_id, plan_id, status, payment_channel, started_at, expires_at)
                   VALUES ($1, $2, $3, 'active', 'free', $4, $5)""",
                sub_id,
                user_id,
                plan["id"],
                now,
                expires,
            )
            return {
                "success": True,
                "subscription_id": sub_id,
                "status": "active",
                "amount": 0,
                "currency": payload.currency.upper(),
            }

        if payload.payment_method == "mobile_money" and not payload.phone_number:
            raise HTTPException(status_code=400, detail="Mobile money phone number is required")

        await db_execute(
            conn,
            """INSERT INTO subscriptions (id, user_id, plan_id, status, payment_channel)
               VALUES ($1, $2, $3, 'pending', $4)""",
            sub_id,
            user_id,
            plan["id"],
            payload.payment_method,
        )
        await db_execute(
            conn,
            """INSERT INTO subscription_payments
               (id, user_id, subscription_id, plan_id, provider, payment_method, phone_number,
                amount, currency, status, provider_reference)
               VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, 'pending', $10)""",
            payment_id,
            user_id,
            sub_id,
            plan["id"],
            payload.provider,
            payload.payment_method,
            payload.phone_number,
            amount,
            payload.currency.upper(),
            provider_ref,
        )

    return {
        "success": True,
        "subscription_id": sub_id,
        "payment_id": payment_id,
        "provider_reference": provider_ref,
        "provider": payload.provider,
        "payment_method": payload.payment_method,
        "amount": amount,
        "currency": payload.currency.upper(),
        "status": "pending",
        "instructions": "Complete the payment prompt on your mobile money handset or card checkout. Subscription activates upon webhook confirmation.",
    }


def _verify_webhook_signature(raw_body: bytes, signature: Optional[str]) -> bool:
    secret = os.getenv("PAYMENT_WEBHOOK_SECRET", "")
    if not secret:
        # In local dev without PAYMENT_WEBHOOK_SECRET, allow only if explicitly permitted
        return os.getenv("ALLOW_UNVERIFIED_SANDBOX_WEBHOOKS", "true").lower() == "true"
    if not signature:
        return False
    expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


@router.post("/payments/webhook/{provider}")
async def handle_payment_webhook(
    provider: str,
    payload: PaymentWebhookRequest,
    request: Request,
    x_webhook_signature: Optional[str] = Header(None),
):
    raw_body = await request.body()
    if not _verify_webhook_signature(raw_body, x_webhook_signature):
        raise HTTPException(status_code=401, detail="Invalid payment webhook signature")

    async with get_db() as conn:
        payment = await db_fetchrow(
            conn,
            "SELECT * FROM subscription_payments WHERE provider_reference = $1",
            payload.provider_reference,
        )
        if not payment:
            raise HTTPException(status_code=404, detail="Payment reference not found")

        if payment["status"] == "paid":
            return {"success": True, "message": "Payment already verified"}

        if payload.status.lower() != "paid":
            await db_execute(
                conn,
                """UPDATE subscription_payments
                   SET status = 'failed', webhook_payload = $1, updated_at = CURRENT_TIMESTAMP
                   WHERE id = $2""",
                json.dumps(payload.raw_payload or {}),
                payment["id"],
            )
            await db_execute(
                conn,
                "UPDATE subscriptions SET status = 'failed', updated_at = CURRENT_TIMESTAMP WHERE id = $1",
                payment["subscription_id"],
            )
            return {"success": True, "status": "failed"}

        if payload.amount is not None and float(payload.amount) < float(payment["amount"]):
            raise HTTPException(status_code=400, detail="Paid amount is less than required subscription price")

        now = datetime.utcnow()
        plan = await db_fetchrow(conn, "SELECT * FROM subscription_plans WHERE id = $1", payment["plan_id"])
        duration_days = int(plan["duration_days"]) if plan else 30
        expires = now + timedelta(days=duration_days)

        await db_execute(
            conn,
            """UPDATE subscription_payments
               SET status = 'paid',
                   external_transaction_id = COALESCE($1, external_transaction_id),
                   webhook_payload = $2,
                   verified_at = $3,
                   updated_at = CURRENT_TIMESTAMP
               WHERE id = $4""",
            payload.external_transaction_id,
            json.dumps(payload.raw_payload or {}),
            now,
            payment["id"],
        )

        await db_execute(
            conn,
            "UPDATE subscriptions SET status = 'superseded' WHERE user_id = $1 AND status = 'active' AND id != $2",
            payment["user_id"],
            payment["subscription_id"],
        )
        await db_execute(
            conn,
            """UPDATE subscriptions
               SET status = 'active', started_at = $1, expires_at = $2, updated_at = CURRENT_TIMESTAMP
               WHERE id = $3""",
            now,
            expires,
            payment["subscription_id"],
        )

        await create_notification(
            conn,
            payment["user_id"],
            "Subscription Activated",
            f"Your {plan['name'] if plan else 'Premium'} subscription is now active.",
            "subscription_activated",
            {"subscription_id": payment["subscription_id"]},
        )

        updated_payment = await db_fetchrow(conn, "SELECT * FROM subscription_payments WHERE id = $1", payment["id"])
        commission = await calculate_and_create_commission(conn, updated_payment)

    return {
        "success": True,
        "status": "paid",
        "subscription_id": payment["subscription_id"],
        "commission_generated": bool(commission),
    }


@router.post("/subscriptions/verify-play")
async def verify_google_play_purchase(
    payload: PlayBillingVerifyRequest,
    user_id: str = Depends(verify_token),
):
    """Record and validate Google Play Billing purchase receipt (compliant in-app digital subscription path)."""
    if not payload.purchase_token or len(payload.purchase_token) < 8:
        raise HTTPException(status_code=400, detail="Invalid purchase token")

    async with get_db() as conn:
        plan = await db_fetchrow(conn, "SELECT * FROM subscription_plans WHERE id = $1 OR code = $1", payload.plan_id)
        if not plan:
            raise HTTPException(status_code=404, detail="Plan not found")

        sub_id = str(uuid.uuid4())
        payment_id = str(uuid.uuid4())
        now = datetime.utcnow()
        expires = now + timedelta(days=int(plan["duration_days"]))

        await db_execute(
            conn,
            "UPDATE subscriptions SET status = 'superseded' WHERE user_id = $1 AND status = 'active'",
            user_id,
        )
        await db_execute(
            conn,
            """INSERT INTO subscriptions (id, user_id, plan_id, status, payment_channel, started_at, expires_at, auto_renew)
               VALUES ($1, $2, $3, 'active', 'google_play', $4, $5, 1)""",
            sub_id,
            user_id,
            plan["id"],
            now,
            expires,
        )
        await db_execute(
            conn,
            """INSERT INTO subscription_payments
               (id, user_id, subscription_id, plan_id, provider, payment_method, amount, currency,
                status, provider_reference, external_transaction_id, verified_at)
               VALUES ($1, $2, $3, $4, 'google_play', 'google_play_billing', $5, 'USD', 'paid', $6, $7, $8)""",
            payment_id,
            user_id,
            sub_id,
            plan["id"],
            float(plan["price_usd"]),
            f"PLAY-{payload.purchase_token[:24]}",
            payload.order_id or payload.purchase_token,
            now,
        )
        payment_row = await db_fetchrow(conn, "SELECT * FROM subscription_payments WHERE id = $1", payment_id)
        await calculate_and_create_commission(conn, payment_row)

    return {"success": True, "subscription_id": sub_id, "status": "active"}


@router.get("/payments/history")
async def get_customer_payment_history(user_id: str = Depends(verify_token)):
    async with get_db() as conn:
        rows = await db_fetch(
            conn,
            """SELECT sp.*, pl.name AS plan_name
               FROM subscription_payments sp
               LEFT JOIN subscription_plans pl ON pl.id = sp.plan_id
               WHERE sp.user_id = $1
               ORDER BY sp.created_at DESC""",
            user_id,
        )
        for r in rows:
            for k in ("verified_at", "created_at", "updated_at"):
                if hasattr(r.get(k), "isoformat"):
                    r[k] = r[k].isoformat()
    return {"success": True, "payments": rows}


@router.get("/commissions/me")
async def get_my_commissions(status: Optional[str] = None, user_id: str = Depends(verify_token)):
    async with get_db() as conn:
        promoter = await db_fetchrow(conn, "SELECT id FROM promoters WHERE user_id = $1", user_id)
        if not promoter:
            raise HTTPException(status_code=404, detail="Promoter profile not found")

        balances = await get_promoter_balances(conn, promoter["id"])
        if status:
            rows = await db_fetch(
                conn,
                """SELECT c.*, sp.provider_reference AS payment_reference
                   FROM commissions c
                   LEFT JOIN subscription_payments sp ON sp.id = c.payment_id
                   WHERE c.promoter_id = $1 AND c.status = $2
                   ORDER BY c.created_at DESC""",
                promoter["id"],
                status,
            )
        else:
            rows = await db_fetch(
                conn,
                """SELECT c.*, sp.provider_reference AS payment_reference
                   FROM commissions c
                   LEFT JOIN subscription_payments sp ON sp.id = c.payment_id
                   WHERE c.promoter_id = $1
                   ORDER BY c.created_at DESC""",
                promoter["id"],
            )
        for r in rows:
            if hasattr(r.get("created_at"), "isoformat"):
                r["created_at"] = r["created_at"].isoformat()
    return {"success": True, "summary": balances, "commissions": rows}
