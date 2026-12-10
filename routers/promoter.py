# routers/promoter.py
"""Promoter registration, referral links, promo codes, click/install attribution, and analytics."""

import hashlib
import json
import os
import re
import uuid
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse

from database import get_db, hash_password, db_fetch, db_fetchrow, db_fetchval, db_execute
from schemas.platform_schemas import (
    BindUserAttributionRequest,
    InstallAttributionRequest,
    PromoCodeCreateRequest,
    PromoterRegisterRequest,
    PromoterUpdateRequest,
)
from services.auth_service import create_access_token, create_refresh_token, verify_token
from services.commission_service import get_promoter_balances
from services.notification_service import create_notification, notify_admins

router = APIRouter(tags=["Promoters & Attribution"])

PUBLIC_REFERRAL_BASE = os.getenv("PUBLIC_REFERRAL_BASE", "https://skinsightai.com/r")
PLAY_STORE_URL = os.getenv("PLAY_STORE_URL", "https://play.google.com/store/apps/details?id=com.wafute.skinsightai")
APP_STORE_URL = os.getenv("APP_STORE_URL", "https://apps.apple.com/app/skinsightai")
APK_DOWNLOAD_URL = os.getenv("APK_DOWNLOAD_URL", "https://skinsightai.com/download/skinsightai.apk")


def _generate_code(name: str) -> str:
    prefix = re.sub(r"[^A-Z0-9]", "", name.upper())[:6] or "AGENT"
    suffix = uuid.uuid4().hex[:4].upper()
    return f"{prefix}{suffix}"


async def _get_promoter_for_user(conn, user_id: str):
    promoter = await db_fetchrow(conn, "SELECT * FROM promoters WHERE user_id = $1", user_id)
    if not promoter:
        raise HTTPException(status_code=404, detail="Promoter profile not found")
    return promoter


@router.post("/promoters/register")
async def register_promoter(payload: PromoterRegisterRequest):
    if not payload.agreed_to_terms:
        raise HTTPException(status_code=400, detail="Affiliate agreement acceptance is required")

    async with get_db() as conn:
        existing_user = await db_fetchrow(conn, "SELECT id FROM users WHERE email = $1", payload.email)
        if existing_user:
            raise HTTPException(status_code=400, detail="Email is already registered")

        user_id = str(uuid.uuid4())
        promoter_id = str(uuid.uuid4())
        ref_code = _generate_code(payload.full_name)
        ref_url = f"{PUBLIC_REFERRAL_BASE.rstrip('/')}/{ref_code}"

        await db_execute(
            conn,
            """INSERT INTO users (id, email, password_hash, name, role, is_approved, is_active, phone, address)
               VALUES ($1, $2, $3, $4, 'promoter', 0, 1, $5, $6)""",
            user_id,
            payload.email,
            hash_password(payload.password),
            payload.full_name,
            payload.phone_number,
            payload.country,
        )

        await db_execute(
            conn,
            """INSERT INTO promoters
               (id, user_id, full_name, email, phone_number, country, status, agreed_to_terms)
               VALUES ($1, $2, $3, $4, $5, $6, 'pending', 1)""",
            promoter_id,
            user_id,
            payload.full_name,
            payload.email,
            payload.phone_number,
            payload.country,
        )

        await db_execute(
            conn,
            """INSERT INTO promoter_payment_accounts
               (id, promoter_id, provider, phone_number, account_name, is_default)
               VALUES ($1, $2, $3, $4, $5, 1)""",
            str(uuid.uuid4()),
            promoter_id,
            payload.mobile_money_provider,
            payload.mobile_money_number,
            payload.full_name,
        )

        await db_execute(
            conn,
            """INSERT INTO referral_links (id, promoter_id, code, url, campaign_name)
               VALUES ($1, $2, $3, $4, 'primary')""",
            str(uuid.uuid4()),
            promoter_id,
            ref_code,
            ref_url,
        )

        await db_execute(
            conn,
            """INSERT INTO promo_codes (id, promoter_id, code, discount_percent)
               VALUES ($1, $2, $3, 10.0)""",
            str(uuid.uuid4()),
            promoter_id,
            ref_code,
        )

        await create_notification(
            conn,
            user_id,
            "Promoter Application Received",
            "Your SkinSightAI promoter application is pending admin review.",
            "promoter_pending",
            {"promoter_id": promoter_id},
        )
        await notify_admins(
            conn,
            "New Promoter Application",
            f"{payload.full_name} ({payload.email}) applied to become a SkinSightAI promoter.",
            "promoter_application",
            {"promoter_id": promoter_id},
        )

    access_token = create_access_token({"sub": payload.email, "user_id": user_id, "role": "promoter"})
    refresh_token = create_refresh_token(user_id)

    return {
        "success": True,
        "access_token": access_token,
        "refresh_token": refresh_token,
        "user": {
            "id": user_id,
            "email": payload.email,
            "name": payload.full_name,
            "role": "promoter",
            "is_approved": 0,
        },
        "promoter": {
            "id": promoter_id,
            "status": "pending",
            "referral_code": ref_code,
            "referral_url": ref_url,
        },
    }


@router.get("/promoters/status")
async def get_promoter_status(user_id: str = Depends(verify_token)):
    async with get_db() as conn:
        promoter = await _get_promoter_for_user(conn, user_id)
    return {
        "success": True,
        "status": promoter["status"],
        "rejection_reason": promoter.get("rejection_reason"),
        "promoter_id": promoter["id"],
    }


@router.get("/promoters/me")
async def get_promoter_profile(user_id: str = Depends(verify_token)):
    async with get_db() as conn:
        promoter = await _get_promoter_for_user(conn, user_id)
        links = await db_fetch(
            conn, "SELECT * FROM referral_links WHERE promoter_id = $1 ORDER BY created_at DESC", promoter["id"]
        )
        promo_codes = await db_fetch(
            conn, "SELECT * FROM promo_codes WHERE promoter_id = $1 ORDER BY created_at DESC", promoter["id"]
        )
        accounts = await db_fetch(
            conn, "SELECT * FROM promoter_payment_accounts WHERE promoter_id = $1 ORDER BY is_default DESC", promoter["id"]
        )
    return {
        "success": True,
        "promoter": promoter,
        "referral_links": links,
        "promo_codes": promo_codes,
        "payment_accounts": accounts,
    }


@router.put("/promoters/me")
async def update_promoter_profile(payload: PromoterUpdateRequest, user_id: str = Depends(verify_token)):
    async with get_db() as conn:
        promoter = await _get_promoter_for_user(conn, user_id)
        await db_execute(
            conn,
            """UPDATE promoters
               SET full_name = COALESCE($1, full_name),
                   phone_number = COALESCE($2, phone_number),
                   country = COALESCE($3, country),
                   updated_at = CURRENT_TIMESTAMP
               WHERE id = $4""",
            payload.full_name,
            payload.phone_number,
            payload.country,
            promoter["id"],
        )
        updated = await db_fetchrow(conn, "SELECT * FROM promoters WHERE id = $1", promoter["id"])
    return {"success": True, "promoter": updated}


@router.get("/promoters/links")
async def get_promoter_links(user_id: str = Depends(verify_token)):
    async with get_db() as conn:
        promoter = await _get_promoter_for_user(conn, user_id)
        links = await db_fetch(
            conn, "SELECT * FROM referral_links WHERE promoter_id = $1 ORDER BY created_at DESC", promoter["id"]
        )
        promo_codes = await db_fetch(
            conn, "SELECT * FROM promo_codes WHERE promoter_id = $1 ORDER BY created_at DESC", promoter["id"]
        )
    return {"success": True, "referral_links": links, "promo_codes": promo_codes}


@router.post("/promoters/promo-codes")
async def create_promo_code(payload: PromoCodeCreateRequest, user_id: str = Depends(verify_token)):
    code = re.sub(r"[^A-Z0-9_-]", "", payload.code.upper())
    if len(code) < 3:
        raise HTTPException(status_code=400, detail="Promo code must have at least 3 alphanumeric characters")

    async with get_db() as conn:
        promoter = await _get_promoter_for_user(conn, user_id)
        if promoter["status"] != "approved":
            raise HTTPException(status_code=403, detail="Promoter account must be approved to create promo codes")

        existing = await db_fetchrow(conn, "SELECT id FROM promo_codes WHERE code = $1", code)
        if existing:
            raise HTTPException(status_code=400, detail="Promo code already exists")

        pc_id = str(uuid.uuid4())
        await db_execute(
            conn,
            "INSERT INTO promo_codes (id, promoter_id, code, discount_percent) VALUES ($1, $2, $3, $4)",
            pc_id,
            promoter["id"],
            code,
            payload.discount_percent,
        )
        created = await db_fetchrow(conn, "SELECT * FROM promo_codes WHERE id = $1", pc_id)
    return {"success": True, "promo_code": created}


@router.get("/promoters/dashboard")
async def get_promoter_dashboard(user_id: str = Depends(verify_token)):
    async with get_db() as conn:
        promoter = await _get_promoter_for_user(conn, user_id)
        pid = promoter["id"]

        total_clicks = int(await db_fetchval(conn, "SELECT COUNT(*) FROM referral_clicks WHERE promoter_id = $1", pid, default=0))
        confirmed_installs = int(await db_fetchval(
            conn, "SELECT COUNT(*) FROM app_installs WHERE promoter_id = $1 AND is_confirmed = 1", pid, default=0
        ))
        inferred_installs = int(await db_fetchval(
            conn, "SELECT COUNT(*) FROM app_installs WHERE promoter_id = $1 AND is_confirmed = 0", pid, default=0
        ))
        total_installs = confirmed_installs + inferred_installs
        registrations = int(await db_fetchval(conn, "SELECT COUNT(*) FROM referrals WHERE promoter_id = $1", pid, default=0))
        paying_customers = int(await db_fetchval(
            conn,
            "SELECT COUNT(DISTINCT customer_user_id) FROM commissions WHERE promoter_id = $1 AND status != 'reversed'",
            pid,
            default=0,
        ))
        conversion_rate = round((paying_customers / registrations * 100.0), 2) if registrations > 0 else 0.0
        balances = await get_promoter_balances(conn, pid)

        primary_link = await db_fetchrow(
            conn, "SELECT code, url FROM referral_links WHERE promoter_id = $1 ORDER BY created_at ASC LIMIT 1", pid
        )

    return {
        "success": True,
        "promoter_status": promoter["status"],
        "referral_link": primary_link,
        "metrics": {
            "total_clicks": total_clicks,
            "total_installs": total_installs,
            "confirmed_installs": confirmed_installs,
            "inferred_installs": inferred_installs,
            "registrations": registrations,
            "paying_customers": paying_customers,
            "conversion_rate": conversion_rate,
            **balances,
        },
    }


@router.get("/promoters/referrals")
async def get_promoter_referrals(limit: int = 50, user_id: str = Depends(verify_token)):
    async with get_db() as conn:
        promoter = await _get_promoter_for_user(conn, user_id)
        rows = await db_fetch(
            conn,
            """SELECT r.id, r.referral_code, r.promo_code, r.attribution_source, r.status, r.created_at,
                      u.name AS customer_name, u.email AS customer_email
               FROM referrals r
               LEFT JOIN users u ON u.id = r.customer_user_id
               WHERE r.promoter_id = $1
               ORDER BY r.created_at DESC LIMIT $2""",
            promoter["id"],
            limit,
        )
        for r in rows:
            # Mask customer email for privacy while preserving reference
            email = r.get("customer_email") or ""
            if "@" in email:
                local, dom = email.split("@", 1)
                r["customer_email"] = f"{local[:2]}***@{dom}"
            if hasattr(r.get("created_at"), "isoformat"):
                r["created_at"] = r["created_at"].isoformat()
    return {"success": True, "referrals": rows}


@router.get("/promoters/analytics")
async def get_promoter_analytics(days: int = 30, user_id: str = Depends(verify_token)):
    async with get_db() as conn:
        promoter = await _get_promoter_for_user(conn, user_id)
        pid = promoter["id"]

        clicks = await db_fetch(
            conn,
            "SELECT platform, created_at FROM referral_clicks WHERE promoter_id = $1 ORDER BY created_at DESC LIMIT 500",
            pid,
        )
        installs = await db_fetch(
            conn,
            "SELECT platform, attribution_type, is_confirmed, created_at FROM app_installs WHERE promoter_id = $1 ORDER BY created_at DESC LIMIT 500",
            pid,
        )
        referrals = await db_fetch(
            conn,
            "SELECT status, created_at FROM referrals WHERE promoter_id = $1 ORDER BY created_at DESC LIMIT 500",
            pid,
        )
        commissions = await db_fetch(
            conn,
            "SELECT commission_amount, status, created_at FROM commissions WHERE promoter_id = $1 ORDER BY created_at DESC LIMIT 500",
            pid,
        )

    def _group_by_day(rows, value_key=None):
        buckets = {}
        for row in rows:
            dt = str(row.get("created_at") or "")[:10]
            if not dt:
                continue
            buckets[dt] = buckets.get(dt, 0) + (float(row[value_key]) if value_key else 1)
        return [{"date": k, "value": buckets[k]} for k in sorted(buckets.keys())[-days:]]

    return {
        "success": True,
        "daily_clicks": _group_by_day(clicks),
        "daily_installs": _group_by_day(installs),
        "daily_registrations": _group_by_day(referrals),
        "commission_growth": _group_by_day([c for c in commissions if c["status"] != "reversed"], "commission_amount"),
        "install_breakdown": {
            "confirmed": sum(1 for i in installs if i.get("is_confirmed")),
            "attributed_or_inferred": sum(1 for i in installs if not i.get("is_confirmed")),
        },
    }


@router.get("/r/{code}")
async def handle_referral_redirect(code: str, request: Request, format: str = "html"):
    """Public referral click endpoint: records click and serves store/APK landing page with attribution token."""
    async with get_db() as conn:
        link = await db_fetchrow(
            conn,
            """SELECT rl.*, p.status AS promoter_status
               FROM referral_links rl
               JOIN promoters p ON p.id = rl.promoter_id
               WHERE UPPER(rl.code) = UPPER($1) AND rl.is_active = 1""",
            code,
        )
        if not link:
            raise HTTPException(status_code=404, detail="Referral link not found")

        ua = request.headers.get("user-agent", "")
        ua_low = ua.lower()
        platform = "ios" if ("iphone" in ua_low or "ipad" in ua_low) else ("android" if "android" in ua_low else "web")
        client_ip = request.client.host if request.client else "unknown"
        ip_hash = hashlib.sha256(client_ip.encode("utf-8")).hexdigest()[:24]
        click_token = uuid.uuid4().hex

        await db_execute(
            conn,
            """INSERT INTO referral_clicks
               (id, referral_link_id, promoter_id, referral_code, ip_hash, user_agent, platform, referrer_url, click_token)
               VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)""",
            str(uuid.uuid4()),
            link["id"],
            link["promoter_id"],
            link["code"],
            ip_hash,
            ua[:250],
            platform,
            request.headers.get("referer", ""),
            click_token,
        )

    play_with_ref = f"{PLAY_STORE_URL}&referrer=utm_source%3Dskinsight_ref%26utm_content%3D{link['code']}%26click_token%3D{click_token}"
    apk_with_ref = f"{APK_DOWNLOAD_URL}?ref={link['code']}&click_token={click_token}"

    if format == "json":
        return JSONResponse(
            {
                "success": True,
                "referral_code": link["code"],
                "click_token": click_token,
                "platform": platform,
                "play_store_url": play_with_ref,
                "app_store_url": APP_STORE_URL,
                "apk_url": apk_with_ref,
            }
        )

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width,initial-scale=1" />
  <title>SkinSightAI — Your Personal Skin Assistant</title>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; background: #F6F3FF; color: #1F1B2E; margin: 0; padding: 24px; display: flex; justify-content: center; }}
    .card {{ max-width: 440px; width: 100%; background: #fff; border-radius: 20px; padding: 28px; box-shadow: 0 12px 30px rgba(88, 28, 135, 0.12); text-align: center; }}
    h1 {{ color: #4C1D95; margin-bottom: 8px; }}
    p {{ color: #4B5563; line-height: 1.5; }}
    .code {{ display: inline-block; background: #EDE9FE; color: #5B21B6; font-weight: 700; padding: 8px 14px; border-radius: 999px; margin: 12px 0; }}
    .btn {{ display: block; padding: 14px 18px; border-radius: 12px; text-decoration: none; font-weight: 600; margin-top: 12px; }}
    .primary {{ background: #5B21B6; color: #fff; }}
    .secondary {{ background: #EDE9FE; color: #4C1D95; }}
  </style>
</head>
<body>
  <div class="card">
    <h1>SkinSightAI</h1>
    <p>Your Personal Skin Assistant by WAFUTE Technologies. Get AI skin analysis, ingredient safety checks, and personalized routines.</p>
    <div class="code">Referral Code: {link['code']}</div>
    <a class="btn primary" href="{play_with_ref}">Download on Google Play</a>
    <a class="btn secondary" href="{APP_STORE_URL}">Download on App Store</a>
    <a class="btn secondary" href="{apk_with_ref}">Direct Android APK Download</a>
  </div>
</body>
</html>"""
    return HTMLResponse(content=html)


@router.post("/attribution/install")
async def record_install_attribution(payload: InstallAttributionRequest):
    """Record app install event, explicitly distinguishing confirmed vs inferred attribution."""
    async with get_db() as conn:
        promoter_id = None
        resolved_ref = payload.referral_code
        if resolved_ref:
            rl = await db_fetchrow(conn, "SELECT promoter_id, code FROM referral_links WHERE UPPER(code) = UPPER($1)", resolved_ref)
            if rl:
                promoter_id = rl["promoter_id"]
                resolved_ref = rl["code"]
        if not promoter_id and payload.promo_code:
            pc = await db_fetchrow(conn, "SELECT promoter_id FROM promo_codes WHERE UPPER(code) = UPPER($1)", payload.promo_code)
            if pc:
                promoter_id = pc["promoter_id"]

        install_id = str(uuid.uuid4())
        await db_execute(
            conn,
            """INSERT INTO app_installs
               (id, promoter_id, referral_code, promo_code, click_token, platform, distribution_channel,
                attribution_type, is_confirmed, device_fingerprint, install_referrer_raw)
               VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11)""",
            install_id,
            promoter_id,
            resolved_ref,
            payload.promo_code,
            payload.click_token,
            payload.platform,
            payload.distribution_channel,
            payload.attribution_type,
            1 if payload.is_confirmed else 0,
            payload.device_fingerprint,
            payload.install_referrer_raw,
        )
        await db_execute(
            conn,
            """INSERT INTO attribution_events (id, promoter_id, install_id, event_type, attribution_type, referral_code, metadata)
               VALUES ($1, $2, $3, 'install', $4, $5, $6)""",
            str(uuid.uuid4()),
            promoter_id,
            install_id,
            payload.attribution_type,
            resolved_ref,
            json.dumps({"platform": payload.platform, "channel": payload.distribution_channel}),
        )
    return {"success": True, "install_id": install_id, "attributed_promoter_id": promoter_id, "is_confirmed": payload.is_confirmed}


@router.post("/attribution/bind-user")
async def bind_user_referral(payload: BindUserAttributionRequest, user_id: str = Depends(verify_token)):
    """Bind a registered customer to a promoter once, blocking self-referrals."""
    async with get_db() as conn:
        existing = await db_fetchrow(conn, "SELECT * FROM referrals WHERE customer_user_id = $1", user_id)
        if existing:
            return {"success": True, "referral": existing, "message": "User already attributed"}

        promoter_id = None
        ref_code = payload.referral_code
        promo_code = payload.promo_code
        click_id = None
        source = "link"

        if ref_code:
            rl = await db_fetchrow(conn, "SELECT promoter_id, code FROM referral_links WHERE UPPER(code) = UPPER($1)", ref_code)
            if rl:
                promoter_id = rl["promoter_id"]
                ref_code = rl["code"]
        if not promoter_id and promo_code:
            pc = await db_fetchrow(conn, "SELECT id, promoter_id, code FROM promo_codes WHERE UPPER(code) = UPPER($1) AND is_active = 1", promo_code)
            if pc:
                promoter_id = pc["promoter_id"]
                promo_code = pc["code"]
                source = "promo_code"
                await db_execute(conn, "UPDATE promo_codes SET usage_count = usage_count + 1 WHERE id = $1", pc["id"])
        if payload.click_token:
            clk = await db_fetchrow(conn, "SELECT id, promoter_id, referral_code FROM referral_clicks WHERE click_token = $1", payload.click_token)
            if clk:
                click_id = clk["id"]
                promoter_id = promoter_id or clk["promoter_id"]
                ref_code = ref_code or clk["referral_code"]

        if not promoter_id:
            raise HTTPException(status_code=404, detail="No valid referral or promo code found")

        promoter = await db_fetchrow(conn, "SELECT id, user_id, status FROM promoters WHERE id = $1", promoter_id)
        if not promoter or promoter["status"] != "approved":
            raise HTTPException(status_code=400, detail="Promoter is not active/approved")
        if promoter["user_id"] == user_id:
            raise HTTPException(status_code=400, detail="Self-referral is not permitted")

        referral_id = str(uuid.uuid4())
        await db_execute(
            conn,
            """INSERT INTO referrals
               (id, promoter_id, customer_user_id, referral_code, promo_code, click_id, install_id, attribution_source, status)
               VALUES ($1, $2, $3, $4, $5, $6, $7, $8, 'registered')""",
            referral_id,
            promoter_id,
            user_id,
            ref_code,
            promo_code,
            click_id,
            payload.install_id,
            source,
        )
        await create_notification(
            conn,
            promoter["user_id"],
            "New Referral Registered",
            "A new customer signed up using your referral code.",
            "new_referral",
            {"referral_id": referral_id},
        )
    return {"success": True, "referral_id": referral_id, "promoter_id": promoter_id}
