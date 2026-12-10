# routers/store.py
"""Store, product catalog, reviews, and customer orders endpoints."""

import json
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from database import get_db, db_fetch, db_fetchrow, db_fetchval, db_execute
from schemas.platform_schemas import OrderCreatePayload
from services.auth_service import verify_token
from services.notification_service import create_notification

router = APIRouter(tags=["Store & Orders"])


class ReviewInput(BaseModel):
    rating: int = Field(..., ge=1, le=5)
    comment: Optional[str] = None
    images: Optional[List[str]] = None


def _hydrate_product(p: Dict[str, Any]) -> Dict[str, Any]:
    for field in ("images", "tags"):
        val = p.get(field)
        if isinstance(val, str):
            try:
                p[field] = json.loads(val)
            except Exception:
                p[field] = []
        elif val is None:
            p[field] = []
    if hasattr(p.get("created_at"), "isoformat"):
        p["created_at"] = p["created_at"].isoformat()
    if hasattr(p.get("updated_at"), "isoformat"):
        p["updated_at"] = p["updated_at"].isoformat()
    return p


@router.get("/stores")
async def list_stores():
    async with get_db() as conn:
        stores = await db_fetch(
            conn,
            "SELECT * FROM stores WHERE is_active = 1 ORDER BY is_verified DESC, name ASC",
        )
    return {"success": True, "stores": stores}


@router.get("/products")
async def get_products(
    category: Optional[str] = None,
    skin_type: Optional[str] = None,
    search: Optional[str] = None,
    min_price: Optional[float] = None,
    max_price: Optional[float] = None,
    limit: int = 20,
    offset: int = 0,
):
    conditions = ["is_approved = 1", "is_active = 1"]
    params: List[Any] = []

    if category:
        params.append(category.lower())
        conditions.append(f"LOWER(category) = ${len(params)}")
    if skin_type:
        params.append(skin_type.lower())
        conditions.append(f"LOWER(skin_type) = ${len(params)}")
    if search:
        params.append(f"%{search.lower()}%")
        conditions.append(f"(LOWER(name) LIKE ${len(params)} OR LOWER(COALESCE(description, '')) LIKE ${len(params)})")
    if min_price is not None:
        params.append(min_price)
        conditions.append(f"price >= ${len(params)}")
    if max_price is not None:
        params.append(max_price)
        conditions.append(f"price <= ${len(params)}")

    where_sql = " AND ".join(conditions)
    params.extend([limit, offset])
    limit_idx = len(params) - 1
    offset_idx = len(params)

    async with get_db() as conn:
        rows = await db_fetch(
            conn,
            f"""SELECT * FROM products
                WHERE {where_sql}
                ORDER BY is_sponsored DESC, sales_count DESC, created_at DESC
                LIMIT ${limit_idx} OFFSET ${offset_idx}""",
            *params,
        )
    return {"success": True, "products": [_hydrate_product(r) for r in rows]}


@router.get("/products/categories")
async def get_categories():
    return {
        "success": True,
        "categories": ["cleanser", "moisturizer", "sunscreen", "serum", "mask", "toner"],
    }


@router.get("/products/{product_id}")
async def get_product_detail(product_id: str):
    async with get_db() as conn:
        product = await db_fetchrow(conn, "SELECT * FROM products WHERE id = $1", product_id)
        if not product:
            raise HTTPException(status_code=404, detail="Product not found")
        await db_execute(conn, "UPDATE products SET views = views + 1 WHERE id = $1", product_id)
        store = await db_fetchrow(conn, "SELECT id, name, address, phone, is_verified FROM stores WHERE id = $1", product["store_id"])
        reviews = await db_fetch(
            conn,
            """SELECT r.*, u.name AS user_name
               FROM reviews r
               LEFT JOIN users u ON u.id = r.user_id
               WHERE r.product_id = $1
               ORDER BY r.created_at DESC LIMIT 30""",
            product_id,
        )
        ingredients = await db_fetch(
            conn,
            """SELECT i.id, i.name, i.safety_level, i.benefits
               FROM product_ingredients pi
               JOIN ingredients i ON i.id = pi.ingredient_id
               WHERE pi.product_id = $1
               ORDER BY pi.position ASC""",
            product_id,
        )
    return {
        "success": True,
        "product": _hydrate_product(product),
        "store": store,
        "reviews": reviews,
        "ingredients": ingredients,
    }


@router.post("/products/{product_id}/reviews")
async def create_product_review(
    product_id: str,
    payload: ReviewInput,
    user_id: str = Depends(verify_token),
):
    async with get_db() as conn:
        product = await db_fetchrow(conn, "SELECT id FROM products WHERE id = $1", product_id)
        if not product:
            raise HTTPException(status_code=404, detail="Product not found")

        existing = await db_fetchrow(
            conn,
            "SELECT id FROM reviews WHERE user_id = $1 AND product_id = $2",
            user_id,
            product_id,
        )
        if existing:
            await db_execute(
                conn,
                """UPDATE reviews SET rating = $1, comment = $2, images = $3, updated_at = CURRENT_TIMESTAMP
                   WHERE id = $4""",
                payload.rating,
                payload.comment,
                json.dumps(payload.images or []),
                existing["id"],
            )
            review_id = existing["id"]
        else:
            review_id = str(uuid.uuid4())
            await db_execute(
                conn,
                """INSERT INTO reviews (id, user_id, product_id, rating, comment, images)
                   VALUES ($1, $2, $3, $4, $5, $6)""",
                review_id,
                user_id,
                product_id,
                payload.rating,
                payload.comment,
                json.dumps(payload.images or []),
            )

        avg_rating = float(await db_fetchval(conn, "SELECT AVG(rating) FROM reviews WHERE product_id = $1", product_id, default=0))
        total_reviews = int(await db_fetchval(conn, "SELECT COUNT(*) FROM reviews WHERE product_id = $1", product_id, default=0))
        await db_execute(
            conn,
            "UPDATE products SET rating = $1, total_reviews = $2 WHERE id = $3",
            round(avg_rating, 2),
            total_reviews,
            product_id,
        )
    return {"success": True, "review_id": review_id, "rating": round(avg_rating, 2), "total_reviews": total_reviews}


@router.post("/orders")
async def create_order(payload: OrderCreatePayload, user_id: str = Depends(verify_token)):
    if not payload.items:
        raise HTTPException(status_code=400, detail="Order must include at least one item")

    async with get_db() as conn:
        subtotal = 0.0
        resolved_store_id = payload.store_id
        order_items_data = []

        for item in payload.items:
            product = await db_fetchrow(
                conn,
                "SELECT id, store_id, name, price, stock, is_active, is_approved FROM products WHERE id = $1",
                item.product_id,
            )
            if not product or not product.get("is_active") or not product.get("is_approved"):
                raise HTTPException(status_code=404, detail=f"Product {item.product_id} unavailable")
            if int(product.get("stock") or 0) < item.quantity:
                raise HTTPException(status_code=400, detail=f"Insufficient stock for {product['name']}")

            if not resolved_store_id:
                resolved_store_id = product["store_id"]

            line_total = round(float(product["price"]) * item.quantity, 2)
            subtotal += line_total
            order_items_data.append((product, item.quantity, float(product["price"]), line_total))

        shipping_cost = 5000.0 if subtotal < 100000 else 0.0
        total_amount = round(subtotal + shipping_cost, 2)
        order_id = str(uuid.uuid4())
        order_number = f"SS-{datetime.utcnow().strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"

        await db_execute(
            conn,
            """INSERT INTO orders
               (id, user_id, store_id, order_number, status, total_amount, subtotal, shipping_cost,
                payment_method, payment_status, delivery_address, delivery_latitude, delivery_longitude, notes)
               VALUES ($1, $2, $3, $4, 'pending', $5, $6, $7, $8, 'pending', $9, $10, $11, $12)""",
            order_id,
            user_id,
            resolved_store_id,
            order_number,
            total_amount,
            subtotal,
            shipping_cost,
            payload.payment_method,
            payload.delivery_address,
            payload.delivery_latitude,
            payload.delivery_longitude,
            payload.notes,
        )

        for product, qty, unit_price, line_total in order_items_data:
            await db_execute(
                conn,
                """INSERT INTO order_items (id, order_id, product_id, quantity, price, total)
                   VALUES ($1, $2, $3, $4, $5, $6)""",
                str(uuid.uuid4()),
                order_id,
                product["id"],
                qty,
                unit_price,
                line_total,
            )
            await db_execute(
                conn,
                "UPDATE products SET stock = stock - $1, sales_count = sales_count + $2 WHERE id = $3",
                qty,
                qty,
                product["id"],
            )

        await create_notification(
            conn,
            user_id,
            "Order Placed",
            f"Your order {order_number} ({total_amount:,.0f} TZS) has been received.",
            "order_created",
            {"order_id": order_id, "order_number": order_number},
        )

    return {
        "success": True,
        "order": {
            "id": order_id,
            "order_number": order_number,
            "status": "pending",
            "subtotal": subtotal,
            "shipping_cost": shipping_cost,
            "total_amount": total_amount,
        },
    }


@router.get("/orders")
async def list_user_orders(user_id: str = Depends(verify_token)):
    async with get_db() as conn:
        orders = await db_fetch(
            conn,
            "SELECT * FROM orders WHERE user_id = $1 ORDER BY created_at DESC",
            user_id,
        )
        for o in orders:
            o["items"] = await db_fetch(
                conn,
                """SELECT oi.*, p.name AS product_name
                   FROM order_items oi
                   LEFT JOIN products p ON p.id = oi.product_id
                   WHERE oi.order_id = $1""",
                o["id"],
            )
            if hasattr(o.get("created_at"), "isoformat"):
                o["created_at"] = o["created_at"].isoformat()
    return {"success": True, "orders": orders}


@router.get("/orders/{order_id}")
async def get_order_detail(order_id: str, user_id: str = Depends(verify_token)):
    async with get_db() as conn:
        order = await db_fetchrow(
            conn, "SELECT * FROM orders WHERE id = $1 AND user_id = $2", order_id, user_id
        )
        if not order:
            raise HTTPException(status_code=404, detail="Order not found")
        order["items"] = await db_fetch(
            conn,
            """SELECT oi.*, p.name AS product_name
               FROM order_items oi
               LEFT JOIN products p ON p.id = oi.product_id
               WHERE oi.order_id = $1""",
            order_id,
        )
    return {"success": True, "order": order}
