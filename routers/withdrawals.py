# routers/withdrawals.py
"""Promoter payment accounts and withdrawal requests."""

import uuid
from fastapi import APIRouter, Depends, HTTPException

from database import get_db, db_fetch, db_fetchrow, db_execute
from schemas.platform_schemas import PaymentAccountCreateRequest, WithdrawalCreateRequest
from services.auth_service import verify_token
from services.commission_service import get_promoter_balances
from services.notification_service import create_notification, notify_admins

router = APIRouter(prefix="/withdrawals", tags=["Withdrawals"])


async def _require_promoter(conn, user_id: str):
    promoter = await db_fetchrow(conn, "SELECT * FROM promoters WHERE user_id = $1", user_id)
    if not promoter:
        raise HTTPException(status_code=404, detail="Promoter profile not found")
    return promoter


@router.get("/accounts")
async def list_payment_accounts(user_id: str = Depends(verify_token)):
    async with get_db() as conn:
        promoter = await _require_promoter(conn, user_id)
        accounts = await db_fetch(
            conn,
            "SELECT * FROM promoter_payment_accounts WHERE promoter_id = $1 ORDER BY is_default DESC, created_at DESC",
            promoter["id"],
        )
    return {"success": True, "accounts": accounts}


@router.post("/accounts")
async def add_payment_account(payload: PaymentAccountCreateRequest, user_id: str = Depends(verify_token)):
    async with get_db() as conn:
        promoter = await _require_promoter(conn, user_id)
        if payload.is_default:
            await db_execute(
                conn, "UPDATE promoter_payment_accounts SET is_default = 0 WHERE promoter_id = $1", promoter["id"]
            )
        acc_id = str(uuid.uuid4())
        await db_execute(
            conn,
            """INSERT INTO promoter_payment_accounts
               (id, promoter_id, provider, phone_number, account_name, is_default)
               VALUES ($1, $2, $3, $4, $5, $6)""",
            acc_id,
            promoter["id"],
            payload.provider,
            payload.phone_number,
            payload.account_name,
            1 if payload.is_default else 0,
        )
        acc = await db_fetchrow(conn, "SELECT * FROM promoter_payment_accounts WHERE id = $1", acc_id)
    return {"success": True, "account": acc}


@router.get("/me")
async def list_my_withdrawals(user_id: str = Depends(verify_token)):
    async with get_db() as conn:
        promoter = await _require_promoter(conn, user_id)
        balances = await get_promoter_balances(conn, promoter["id"])
        withdrawals = await db_fetch(
            conn,
            "SELECT * FROM withdrawals WHERE promoter_id = $1 ORDER BY created_at DESC",
            promoter["id"],
        )
        for w in withdrawals:
            for k in ("reviewed_at", "paid_at", "created_at", "updated_at"):
                if hasattr(w.get(k), "isoformat"):
                    w[k] = w[k].isoformat()
    return {"success": True, "available_balance": balances["available_balance"], "withdrawals": withdrawals}


@router.post("/request")
async def request_withdrawal(payload: WithdrawalCreateRequest, user_id: str = Depends(verify_token)):
    async with get_db() as conn:
        promoter = await _require_promoter(conn, user_id)
        if promoter["status"] != "approved":
            raise HTTPException(status_code=403, detail="Only approved promoters can request withdrawals")

        balances = await get_promoter_balances(conn, promoter["id"])
        if payload.amount > balances["available_balance"]:
            raise HTTPException(
                status_code=400,
                detail=f"Requested amount exceeds available balance ({balances['available_balance']:,.2f} TZS)",
            )

        wid = str(uuid.uuid4())
        await db_execute(
            conn,
            """INSERT INTO withdrawals
               (id, promoter_id, payment_account_id, amount, currency, payment_method, phone_number, account_name, status)
               VALUES ($1, $2, $3, $4, 'TZS', $5, $6, $7, 'requested')""",
            wid,
            promoter["id"],
            payload.payment_account_id,
            payload.amount,
            payload.payment_method,
            payload.phone_number,
            payload.account_name,
        )

        await create_notification(
            conn,
            user_id,
            "Withdrawal Requested",
            f"Your withdrawal request of {payload.amount:,.0f} TZS via {payload.payment_method} is under review.",
            "withdrawal_requested",
            {"withdrawal_id": wid, "amount": payload.amount},
        )
        await notify_admins(
            conn,
            "New Withdrawal Request",
            f"Promoter {promoter['full_name']} requested {payload.amount:,.0f} TZS ({payload.payment_method}).",
            "withdrawal_request",
            {"withdrawal_id": wid, "promoter_id": promoter["id"]},
        )
        row = await db_fetchrow(conn, "SELECT * FROM withdrawals WHERE id = $1", wid)
    return {"success": True, "withdrawal": row}
