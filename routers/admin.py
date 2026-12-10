# routers/admin.py
"""Admin Dashboard management endpoints with role-based auth and audit logs."""

import json
import uuid
from datetime import datetime
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException

from database import get_db, db_fetch, db_fetchrow, db_fetchval, db_execute
from schemas.platform_schemas import (
    AdminActionReasonRequest,
    AdminProductUpsertRequest,
    AdminRoleUpdateRequest,
    AdminStoreCreateRequest,
    CommissionRuleCreateRequest,
    WithdrawalMarkPaidRequest,
)
from services.auth_service import require_admin, log_admin_action
from services.notification_service import create_notification

router = APIRouter(prefix="/admin", tags=["Admin Management"])


def _serialize_dates(row: dict) -> dict:
    for k, v in list(row.items()):
        if hasattr(v, "isoformat"):
            row[k] = v.isoformat()
    return row


@router.get("/overview")
async def admin_overview(admin_id: str = Depends(require_admin)):
    async with get_db() as conn:
        total_customers = int(await db_fetchval(conn, "SELECT COUNT(*) FROM users WHERE role = 'customer'", default=0))
        total_promoters = int(await db_fetchval(conn, "SELECT COUNT(*) FROM promoters", default=0))
        pending_promoters = int(await db_fetchval(conn, "SELECT COUNT(*) FROM promoters WHERE status = 'pending'", default=0))
        active_subscribers = int(await db_fetchval(
            conn,
            """SELECT COUNT(*) FROM subscriptions s
               JOIN subscription_plans sp ON sp.id = s.plan_id
               WHERE s.status = 'active' AND sp.price_tzs > 0""",
            default=0,
        ))
        revenue_tzs = float(await db_fetchval(
            conn, "SELECT COALESCE(SUM(amount), 0) FROM subscription_payments WHERE status = 'paid' AND currency = 'TZS'", default=0
        ))
        total_referrals = int(await db_fetchval(conn, "SELECT COUNT(*) FROM referrals", default=0))
        total_commissions = float(await db_fetchval(
            conn, "SELECT COALESCE(SUM(commission_amount), 0) FROM commissions WHERE status != 'reversed'", default=0
        ))
        pending_withdrawals_count = int(await db_fetchval(
            conn, "SELECT COUNT(*) FROM withdrawals WHERE status IN ('requested', 'under_review', 'approved')", default=0
        ))
        pending_withdrawals_amount = float(await db_fetchval(
            conn, "SELECT COALESCE(SUM(amount), 0) FROM withdrawals WHERE status IN ('requested', 'under_review', 'approved')", default=0
        ))
        total_products = int(await db_fetchval(conn, "SELECT COUNT(*) FROM products WHERE is_active = 1", default=0))
        total_orders = int(await db_fetchval(conn, "SELECT COUNT(*) FROM orders", default=0))

    return {
        "success": True,
        "overview": {
            "total_customers": total_customers,
            "total_promoters": total_promoters,
            "pending_promoters": pending_promoters,
            "active_subscribers": active_subscribers,
            "revenue_tzs": round(revenue_tzs, 2),
            "total_referrals": total_referrals,
            "total_commissions": round(total_commissions, 2),
            "pending_withdrawals_count": pending_withdrawals_count,
            "pending_withdrawals_amount": round(pending_withdrawals_amount, 2),
            "total_products": total_products,
            "total_orders": total_orders,
        },
    }


@router.get("/users")
async def admin_list_users(
    search: Optional[str] = None,
    role: Optional[str] = None,
    limit: int = 100,
    admin_id: str = Depends(require_admin),
):
    async with get_db() as conn:
        conditions = []
        params = []
        if search:
            params.append(f"%{search.lower()}%")
            conditions.append(f"(LOWER(email) LIKE ${len(params)} OR LOWER(COALESCE(name, '')) LIKE ${len(params)})")
        if role:
            params.append(role)
            conditions.append(f"role = ${len(params)}")
        where_sql = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        params.append(limit)

        users = await db_fetch(
            conn,
            f"""SELECT u.id, u.email, u.name, u.role, u.is_approved, u.is_active, u.phone, u.created_at, u.last_login,
                       (SELECT sp.name FROM subscriptions s JOIN subscription_plans sp ON sp.id = s.plan_id
                        WHERE s.user_id = u.id AND s.status = 'active' ORDER BY s.created_at DESC LIMIT 1) AS active_plan
                FROM users u
                {where_sql}
                ORDER BY u.created_at DESC LIMIT ${len(params)}""",
            *params,
        )
    return {"success": True, "users": [_serialize_dates(u) for u in users]}


@router.patch("/users/{target_user_id}/role")
async def admin_update_user_role(
    target_user_id: str,
    payload: AdminRoleUpdateRequest,
    admin_id: str = Depends(require_admin),
):
    if payload.role not in ("customer", "promoter", "vendor", "admin"):
        raise HTTPException(status_code=400, detail="Invalid role")
    async with get_db() as conn:
        user = await db_fetchrow(conn, "SELECT id FROM users WHERE id = $1", target_user_id)
        if not user:
            raise HTTPException(status_code=404, detail="User not found")
        await db_execute(conn, "UPDATE users SET role = $1, updated_at = CURRENT_TIMESTAMP WHERE id = $2", payload.role, target_user_id)
        await log_admin_action(conn, admin_id, "update_user_role", "user", target_user_id, {"role": payload.role})
    return {"success": True, "message": "User role updated"}


@router.post("/users/{target_user_id}/suspend")
async def admin_suspend_user(target_user_id: str, admin_id: str = Depends(require_admin)):
    async with get_db() as conn:
        await db_execute(conn, "UPDATE users SET is_active = 0, updated_at = CURRENT_TIMESTAMP WHERE id = $1", target_user_id)
        await log_admin_action(conn, admin_id, "suspend_user", "user", target_user_id)
    return {"success": True, "message": "User suspended"}


@router.post("/users/{target_user_id}/restore")
async def admin_restore_user(target_user_id: str, admin_id: str = Depends(require_admin)):
    async with get_db() as conn:
        await db_execute(conn, "UPDATE users SET is_active = 1, deactivated_at = NULL, updated_at = CURRENT_TIMESTAMP WHERE id = $1", target_user_id)
        await log_admin_action(conn, admin_id, "restore_user", "user", target_user_id)
    return {"success": True, "message": "User restored"}


@router.get("/promoters")
async def admin_list_promoters(status: Optional[str] = None, admin_id: str = Depends(require_admin)):
    async with get_db() as conn:
        if status:
            rows = await db_fetch(conn, "SELECT * FROM promoters WHERE status = $1 ORDER BY created_at DESC", status)
        else:
            rows = await db_fetch(conn, "SELECT * FROM promoters ORDER BY created_at DESC")

        for p in rows:
            p["total_clicks"] = int(await db_fetchval(conn, "SELECT COUNT(*) FROM referral_clicks WHERE promoter_id = $1", p["id"], default=0))
            p["total_referrals"] = int(await db_fetchval(conn, "SELECT COUNT(*) FROM referrals WHERE promoter_id = $1", p["id"], default=0))
            p["total_earnings"] = float(await db_fetchval(
                conn, "SELECT COALESCE(SUM(commission_amount), 0) FROM commissions WHERE promoter_id = $1 AND status IN ('approved', 'paid')", p["id"], default=0
            ))
            _serialize_dates(p)
    return {"success": True, "promoters": rows}


async def _set_promoter_status(conn, admin_id: str, promoter_id: str, status: str, reason: Optional[str] = None):
    promoter = await db_fetchrow(conn, "SELECT * FROM promoters WHERE id = $1", promoter_id)
    if not promoter:
        raise HTTPException(status_code=404, detail="Promoter not found")

    is_approved = 1 if status == "approved" else 0
    is_active = 0 if status == "suspended" else 1
    await db_execute(
        conn,
        """UPDATE promoters
           SET status = $1, rejection_reason = $2, approved_by = $3, approved_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP
           WHERE id = $4""",
        status,
        reason,
        admin_id,
        promoter_id,
    )
    await db_execute(
        conn,
        "UPDATE users SET is_approved = $1, is_active = $2, updated_at = CURRENT_TIMESTAMP WHERE id = $3",
        is_approved,
        is_active,
        promoter["user_id"],
    )
    await log_admin_action(conn, admin_id, f"promoter_{status}", "promoter", promoter_id, {"reason": reason})
    await create_notification(
        conn,
        promoter["user_id"],
        f"Promoter Account {status.title()}",
        f"Your SkinSightAI promoter application status is now: {status}." + (f" Note: {reason}" if reason else ""),
        f"promoter_{status}",
        {"promoter_id": promoter_id, "status": status},
    )


@router.post("/promoters/{promoter_id}/approve")
async def admin_approve_promoter(promoter_id: str, admin_id: str = Depends(require_admin)):
    async with get_db() as conn:
        await _set_promoter_status(conn, admin_id, promoter_id, "approved")
    return {"success": True, "status": "approved"}


@router.post("/promoters/{promoter_id}/reject")
async def admin_reject_promoter(
    promoter_id: str,
    payload: AdminActionReasonRequest,
    admin_id: str = Depends(require_admin),
):
    async with get_db() as conn:
        await _set_promoter_status(conn, admin_id, promoter_id, "rejected", payload.reason)
    return {"success": True, "status": "rejected"}


@router.post("/promoters/{promoter_id}/suspend")
async def admin_suspend_promoter(
    promoter_id: str,
    payload: AdminActionReasonRequest,
    admin_id: str = Depends(require_admin),
):
    async with get_db() as conn:
        await _set_promoter_status(conn, admin_id, promoter_id, "suspended", payload.reason)
    return {"success": True, "status": "suspended"}


@router.get("/commission-rules")
async def admin_list_commission_rules(admin_id: str = Depends(require_admin)):
    async with get_db() as conn:
        rules = await db_fetch(conn, "SELECT * FROM commission_rules ORDER BY created_at DESC")
    return {"success": True, "rules": [_serialize_dates(r) for r in rules]}


@router.post("/commission-rules")
async def admin_create_commission_rule(
    payload: CommissionRuleCreateRequest,
    admin_id: str = Depends(require_admin),
):
    async with get_db() as conn:
        rule_id = str(uuid.uuid4())
        await db_execute(
            conn,
            """INSERT INTO commission_rules (id, name, plan_id, percentage, duration_days, is_recurring, is_active, created_by)
               VALUES ($1, $2, $3, $4, $5, $6, $7, $8)""",
            rule_id,
            payload.name,
            payload.plan_id,
            payload.percentage,
            payload.duration_days,
            1 if payload.is_recurring else 0,
            1 if payload.is_active else 0,
            admin_id,
        )
        await log_admin_action(conn, admin_id, "create_commission_rule", "commission_rule", rule_id, payload.model_dump())
        rule = await db_fetchrow(conn, "SELECT * FROM commission_rules WHERE id = $1", rule_id)
    return {"success": True, "rule": _serialize_dates(rule)}


@router.get("/commissions")
async def admin_list_commissions(status: Optional[str] = None, admin_id: str = Depends(require_admin)):
    async with get_db() as conn:
        where_sql = "WHERE c.status = $1" if status else ""
        params = [status] if status else []
        rows = await db_fetch(
            conn,
            f"""SELECT c.*, p.full_name AS promoter_name, sp.provider_reference AS payment_reference
                FROM commissions c
                LEFT JOIN promoters p ON p.id = c.promoter_id
                LEFT JOIN subscription_payments sp ON sp.id = c.payment_id
                {where_sql}
                ORDER BY c.created_at DESC LIMIT 200""",
            *params,
        )
    return {"success": True, "commissions": [_serialize_dates(r) for r in rows]}


@router.post("/commissions/{commission_id}/{action}")
async def admin_update_commission_status(
    commission_id: str,
    action: str,
    payload: Optional[AdminActionReasonRequest] = None,
    admin_id: str = Depends(require_admin),
):
    status_map = {"approve": "approved", "reject": "rejected", "reverse": "reversed"}
    if action not in status_map:
        raise HTTPException(status_code=400, detail="Action must be approve, reject, or reverse")
    new_status = status_map[action]

    async with get_db() as conn:
        comm = await db_fetchrow(conn, "SELECT * FROM commissions WHERE id = $1", commission_id)
        if not comm:
            raise HTTPException(status_code=404, detail="Commission not found")
        await db_execute(
            conn,
            """UPDATE commissions
               SET status = $1, notes = COALESCE($2, notes), approved_by = $3, approved_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP
               WHERE id = $4""",
            new_status,
            payload.reason if payload else None,
            admin_id,
            commission_id,
        )
        promoter = await db_fetchrow(conn, "SELECT user_id FROM promoters WHERE id = $1", comm["promoter_id"])
        if promoter:
            await create_notification(
                conn,
                promoter["user_id"],
                f"Commission {new_status.title()}",
                f"Your commission of {comm['commission_amount']:,.0f} {comm['currency']} is now {new_status}.",
                f"commission_{new_status}",
                {"commission_id": commission_id},
            )
        await log_admin_action(conn, admin_id, f"commission_{action}", "commission", commission_id)
    return {"success": True, "status": new_status}


@router.get("/payments")
async def admin_list_payments(status: Optional[str] = None, admin_id: str = Depends(require_admin)):
    async with get_db() as conn:
        where_sql = "WHERE sp.status = $1" if status else ""
        params = [status] if status else []
        rows = await db_fetch(
            conn,
            f"""SELECT sp.*, u.email AS user_email, u.name AS user_name, pl.name AS plan_name
                FROM subscription_payments sp
                LEFT JOIN users u ON u.id = sp.user_id
                LEFT JOIN subscription_plans pl ON pl.id = sp.plan_id
                {where_sql}
                ORDER BY sp.created_at DESC LIMIT 200""",
            *params,
        )
    return {"success": True, "payments": [_serialize_dates(r) for r in rows]}


@router.post("/payments/{payment_id}/refund")
async def admin_refund_payment(payment_id: str, admin_id: str = Depends(require_admin)):
    async with get_db() as conn:
        payment = await db_fetchrow(conn, "SELECT * FROM subscription_payments WHERE id = $1", payment_id)
        if not payment:
            raise HTTPException(status_code=404, detail="Payment not found")
        await db_execute(
            conn, "UPDATE subscription_payments SET status = 'refunded', updated_at = CURRENT_TIMESTAMP WHERE id = $1", payment_id
        )
        await db_execute(
            conn, "UPDATE subscriptions SET status = 'cancelled', updated_at = CURRENT_TIMESTAMP WHERE id = $1", payment["subscription_id"]
        )
        await db_execute(
            conn, "UPDATE commissions SET status = 'reversed', notes = 'Payment refunded', updated_at = CURRENT_TIMESTAMP WHERE payment_id = $1", payment_id
        )
        await log_admin_action(conn, admin_id, "refund_payment", "payment", payment_id)
    return {"success": True, "status": "refunded"}


@router.get("/withdrawals")
async def admin_list_withdrawals(status: Optional[str] = None, admin_id: str = Depends(require_admin)):
    async with get_db() as conn:
        where_sql = "WHERE w.status = $1" if status else ""
        params = [status] if status else []
        rows = await db_fetch(
            conn,
            f"""SELECT w.*, p.full_name AS promoter_name, p.email AS promoter_email
                FROM withdrawals w
                LEFT JOIN promoters p ON p.id = w.promoter_id
                {where_sql}
                ORDER BY w.created_at DESC LIMIT 200""",
            *params,
        )
    return {"success": True, "withdrawals": [_serialize_dates(r) for r in rows]}


@router.post("/withdrawals/{withdrawal_id}/approve")
async def admin_approve_withdrawal(withdrawal_id: str, admin_id: str = Depends(require_admin)):
    async with get_db() as conn:
        w = await db_fetchrow(conn, "SELECT * FROM withdrawals WHERE id = $1", withdrawal_id)
        if not w:
            raise HTTPException(status_code=404, detail="Withdrawal not found")
        await db_execute(
            conn,
            "UPDATE withdrawals SET status = 'approved', reviewed_by = $1, reviewed_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP WHERE id = $2",
            admin_id,
            withdrawal_id,
        )
        promoter = await db_fetchrow(conn, "SELECT user_id FROM promoters WHERE id = $1", w["promoter_id"])
        if promoter:
            await create_notification(
                conn,
                promoter["user_id"],
                "Withdrawal Approved",
                f"Your withdrawal request of {w['amount']:,.0f} TZS has been approved for payout.",
                "withdrawal_approved",
                {"withdrawal_id": withdrawal_id},
            )
        await log_admin_action(conn, admin_id, "approve_withdrawal", "withdrawal", withdrawal_id)
    return {"success": True, "status": "approved"}


@router.post("/withdrawals/{withdrawal_id}/reject")
async def admin_reject_withdrawal(
    withdrawal_id: str,
    payload: AdminActionReasonRequest,
    admin_id: str = Depends(require_admin),
):
    async with get_db() as conn:
        w = await db_fetchrow(conn, "SELECT * FROM withdrawals WHERE id = $1", withdrawal_id)
        if not w:
            raise HTTPException(status_code=404, detail="Withdrawal not found")
        await db_execute(
            conn,
            """UPDATE withdrawals
               SET status = 'rejected', rejection_reason = $1, reviewed_by = $2, reviewed_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP
               WHERE id = $3""",
            payload.reason,
            admin_id,
            withdrawal_id,
        )
        promoter = await db_fetchrow(conn, "SELECT user_id FROM promoters WHERE id = $1", w["promoter_id"])
        if promoter:
            await create_notification(
                conn,
                promoter["user_id"],
                "Withdrawal Rejected",
                f"Your withdrawal of {w['amount']:,.0f} TZS was rejected." + (f" Reason: {payload.reason}" if payload.reason else ""),
                "withdrawal_rejected",
                {"withdrawal_id": withdrawal_id},
            )
        await log_admin_action(conn, admin_id, "reject_withdrawal", "withdrawal", withdrawal_id, {"reason": payload.reason})
    return {"success": True, "status": "rejected"}


@router.post("/withdrawals/{withdrawal_id}/mark-paid")
async def admin_mark_withdrawal_paid(
    withdrawal_id: str,
    payload: WithdrawalMarkPaidRequest,
    admin_id: str = Depends(require_admin),
):
    async with get_db() as conn:
        w = await db_fetchrow(conn, "SELECT * FROM withdrawals WHERE id = $1", withdrawal_id)
        if not w:
            raise HTTPException(status_code=404, detail="Withdrawal not found")
        await db_execute(
            conn,
            """UPDATE withdrawals
               SET status = 'paid', transaction_reference = $1, paid_at = CURRENT_TIMESTAMP, reviewed_by = $2, updated_at = CURRENT_TIMESTAMP
               WHERE id = $3""",
            payload.transaction_reference,
            admin_id,
            withdrawal_id,
        )
        promoter = await db_fetchrow(conn, "SELECT user_id FROM promoters WHERE id = $1", w["promoter_id"])
        if promoter:
            await create_notification(
                conn,
                promoter["user_id"],
                "Withdrawal Paid",
                f"{w['amount']:,.0f} TZS has been sent to {w['phone_number']}. Ref: {payload.transaction_reference}",
                "withdrawal_paid",
                {"withdrawal_id": withdrawal_id, "transaction_reference": payload.transaction_reference},
            )
        await log_admin_action(conn, admin_id, "mark_withdrawal_paid", "withdrawal", withdrawal_id, {"tx_ref": payload.transaction_reference})
    return {"success": True, "status": "paid", "transaction_reference": payload.transaction_reference}


@router.get("/stores")
async def admin_list_stores(admin_id: str = Depends(require_admin)):
    async with get_db() as conn:
        stores = await db_fetch(conn, "SELECT * FROM stores ORDER BY created_at DESC")
    return {"success": True, "stores": [_serialize_dates(s) for s in stores]}


@router.post("/stores")
async def admin_create_store(payload: AdminStoreCreateRequest, admin_id: str = Depends(require_admin)):
    async with get_db() as conn:
        store_id = str(uuid.uuid4())
        await db_execute(
            conn,
            """INSERT INTO stores (id, owner_id, name, description, address, latitude, longitude, phone, is_active, is_verified)
               VALUES ($1, $2, $3, $4, $5, $6, $7, $8, 1, 1)""",
            store_id,
            admin_id,
            payload.name,
            payload.description,
            payload.address,
            payload.latitude,
            payload.longitude,
            payload.phone,
        )
        await log_admin_action(conn, admin_id, "create_store", "store", store_id, {"name": payload.name})
        store = await db_fetchrow(conn, "SELECT * FROM stores WHERE id = $1", store_id)
    return {"success": True, "store": _serialize_dates(store)}


@router.get("/products")
async def admin_list_products(admin_id: str = Depends(require_admin)):
    async with get_db() as conn:
        rows = await db_fetch(conn, "SELECT * FROM products ORDER BY created_at DESC")
    return {"success": True, "products": [_serialize_dates(r) for r in rows]}


@router.post("/products")
async def admin_create_product(payload: AdminProductUpsertRequest, admin_id: str = Depends(require_admin)):
    async with get_db() as conn:
        store_id = payload.store_id
        if not store_id:
            s = await db_fetchrow(conn, "SELECT id FROM stores LIMIT 1")
            if not s:
                raise HTTPException(status_code=400, detail="Create a store before adding products")
            store_id = s["id"]
        pid = str(uuid.uuid4())
        await db_execute(
            conn,
            """INSERT INTO products
               (id, store_id, name, description, price, compare_price, category, skin_type, images, stock, is_active, is_approved, tags)
               VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13)""",
            pid,
            store_id,
            payload.name,
            payload.description,
            payload.price,
            payload.compare_price,
            payload.category,
            payload.skin_type,
            json.dumps(payload.images or []),
            payload.stock,
            1 if payload.is_active else 0,
            1 if payload.is_approved else 0,
            json.dumps(payload.tags or []),
        )
        await log_admin_action(conn, admin_id, "create_product", "product", pid, {"name": payload.name})
        prod = await db_fetchrow(conn, "SELECT * FROM products WHERE id = $1", pid)
    return {"success": True, "product": _serialize_dates(prod)}


@router.put("/products/{product_id}")
async def admin_update_product(
    product_id: str,
    payload: AdminProductUpsertRequest,
    admin_id: str = Depends(require_admin),
):
    async with get_db() as conn:
        existing = await db_fetchrow(conn, "SELECT id FROM products WHERE id = $1", product_id)
        if not existing:
            raise HTTPException(status_code=404, detail="Product not found")
        await db_execute(
            conn,
            """UPDATE products
               SET name = $1, description = $2, price = $3, compare_price = $4, category = $5,
                   skin_type = $6, images = $7, stock = $8, is_active = $9, is_approved = $10,
                   tags = $11, updated_at = CURRENT_TIMESTAMP
               WHERE id = $12""",
            payload.name,
            payload.description,
            payload.price,
            payload.compare_price,
            payload.category,
            payload.skin_type,
            json.dumps(payload.images or []),
            payload.stock,
            1 if payload.is_active else 0,
            1 if payload.is_approved else 0,
            json.dumps(payload.tags or []),
            product_id,
        )
        await log_admin_action(conn, admin_id, "update_product", "product", product_id, {"name": payload.name})
        prod = await db_fetchrow(conn, "SELECT * FROM products WHERE id = $1", product_id)
    return {"success": True, "product": _serialize_dates(prod)}


@router.delete("/products/{product_id}")
async def admin_delete_product(product_id: str, admin_id: str = Depends(require_admin)):
    async with get_db() as conn:
        await db_execute(conn, "DELETE FROM products WHERE id = $1", product_id)
        await log_admin_action(conn, admin_id, "delete_product", "product", product_id)
    return {"success": True, "message": "Product deleted"}


@router.get("/orders")
async def admin_list_orders(admin_id: str = Depends(require_admin)):
    async with get_db() as conn:
        orders = await db_fetch(
            conn,
            """SELECT o.*, u.name AS customer_name, u.email AS customer_email
               FROM orders o
               LEFT JOIN users u ON u.id = o.user_id
               ORDER BY o.created_at DESC LIMIT 200""",
        )
    return {"success": True, "orders": [_serialize_dates(o) for o in orders]}


@router.get("/audit-logs")
async def admin_audit_logs(limit: int = 100, admin_id: str = Depends(require_admin)):
    async with get_db() as conn:
        logs = await db_fetch(
            conn,
            """SELECT l.*, u.email AS admin_email
               FROM admin_audit_logs l
               LEFT JOIN users u ON u.id = l.admin_user_id
               ORDER BY l.created_at DESC LIMIT $1""",
            limit,
        )
    return {"success": True, "logs": [_serialize_dates(l) for l in logs]}
