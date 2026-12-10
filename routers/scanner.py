# routers/scanner.py
"""Ingredient scanner endpoints (OCR text / manual / barcode / label image)."""

import os
from typing import Optional
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from database import get_db, db_fetch, db_fetchrow
from schemas.platform_schemas import IngredientScanRequest
from services.auth_service import verify_token
from services.ingredient_service import analyze_ingredients_against_db

router = APIRouter(prefix="/scanner", tags=["Ingredient Scanner"])


async def _extract_ingredients_from_image(image_bytes: bytes) -> str:
    """Use OpenAI Vision if configured, otherwise raise informative fallback error."""
    api_key = os.getenv("OPENAI_API_KEY", "")
    if not api_key:
        return ""
    try:
        import base64
        import requests

        b64 = base64.b64encode(image_bytes).decode("utf-8")
        resp = requests.post(
            "https://api.openai.com/v1/chat/completions",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json={
                "model": "gpt-4o-mini",
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "text",
                                "text": "Extract ONLY the cosmetic ingredient list as a comma-separated string. No explanation.",
                            },
                            {
                                "type": "image_url",
                                "image_url": {"url": f"data:image/jpeg;base64,{b64}"},
                            },
                        ],
                    }
                ],
                "max_tokens": 400,
            },
            timeout=20,
        )
        data = resp.json()
        return data.get("choices", [{}])[0].get("message", {}).get("content", "").strip()
    except Exception:
        return ""


@router.get("/ingredients")
async def list_ingredient_catalog(search: Optional[str] = None, limit: int = 50):
    async with get_db() as conn:
        if search:
            rows = await db_fetch(
                conn,
                """SELECT * FROM ingredients
                   WHERE LOWER(name) LIKE $1 OR LOWER(COALESCE(inci_name, '')) LIKE $1
                   ORDER BY name ASC LIMIT $2""",
                f"%{search.lower()}%",
                limit,
            )
        else:
            rows = await db_fetch(
                conn, "SELECT * FROM ingredients ORDER BY name ASC LIMIT $1", limit
            )
    return {"success": True, "ingredients": rows}


@router.post("/analyze")
async def analyze_ingredient_list(
    payload: IngredientScanRequest,
    user_id: str = Depends(verify_token),
):
    raw_text = (payload.raw_text or "").strip()
    if not raw_text and payload.barcode:
        async with get_db() as conn:
            product = await db_fetchrow(
                conn,
                "SELECT id, name FROM products WHERE id = $1 OR LOWER(tags) LIKE $2 LIMIT 1",
                payload.barcode,
                f"%{payload.barcode.lower()}%",
            )
            if product:
                ings = await db_fetch(
                    conn,
                    """SELECT i.name FROM product_ingredients pi
                       JOIN ingredients i ON i.id = pi.ingredient_id
                       WHERE pi.product_id = $1 ORDER BY pi.position ASC""",
                    product["id"],
                )
                if ings:
                    raw_text = ", ".join(r["name"] for r in ings)

    if not raw_text:
        raise HTTPException(
            status_code=400,
            detail="Provide ingredient text (from OCR or manual input) to analyze.",
        )

    async with get_db() as conn:
        skin_type = payload.skin_type
        if not skin_type:
            latest = await db_fetchrow(
                conn,
                "SELECT skin_type FROM analyses WHERE user_id = $1 ORDER BY created_at DESC LIMIT 1",
                user_id,
            )
            skin_type = latest["skin_type"] if latest else "normal"

        result = await analyze_ingredients_against_db(
            conn,
            user_id=user_id,
            raw_text=raw_text,
            skin_type=skin_type,
            product_name=payload.product_name,
            barcode=payload.barcode,
        )
    return {"success": True, **result}


@router.post("/analyze-image")
async def analyze_ingredient_image(
    file: UploadFile = File(...),
    product_name: Optional[str] = Form(None),
    skin_type: Optional[str] = Form(None),
    extracted_text: Optional[str] = Form(None),
    user_id: str = Depends(verify_token),
):
    if not file.content_type or not file.content_type.startswith("image/"):
        raise HTTPException(status_code=400, detail="File must be an image")

    contents = await file.read()
    raw_text = (extracted_text or "").strip() or await _extract_ingredients_from_image(contents)
    if not raw_text:
        raise HTTPException(
            status_code=422,
            detail="Could not extract ingredients from label image automatically. Please paste or edit ingredients manually.",
        )

    async with get_db() as conn:
        if not skin_type:
            latest = await db_fetchrow(
                conn,
                "SELECT skin_type FROM analyses WHERE user_id = $1 ORDER BY created_at DESC LIMIT 1",
                user_id,
            )
            skin_type = latest["skin_type"] if latest else "normal"

        result = await analyze_ingredients_against_db(
            conn,
            user_id=user_id,
            raw_text=raw_text,
            skin_type=skin_type,
            product_name=product_name,
        )
    return {"success": True, "extracted_text": raw_text, **result}


@router.get("/history")
async def get_scan_history(limit: int = 30, user_id: str = Depends(verify_token)):
    async with get_db() as conn:
        scans = await db_fetch(
            conn,
            "SELECT * FROM ingredient_scans WHERE user_id = $1 ORDER BY created_at DESC LIMIT $2",
            user_id,
            limit,
        )
        for s in scans:
            if hasattr(s.get("created_at"), "isoformat"):
                s["created_at"] = s["created_at"].isoformat()
    return {"success": True, "scans": scans}


@router.get("/history/{scan_id}")
async def get_scan_detail(scan_id: str, user_id: str = Depends(verify_token)):
    async with get_db() as conn:
        scan = await db_fetchrow(
            conn,
            "SELECT * FROM ingredient_scans WHERE id = $1 AND user_id = $2",
            scan_id,
            user_id,
        )
        if not scan:
            raise HTTPException(status_code=404, detail="Scan not found")
        items = await db_fetch(
            conn, "SELECT * FROM scan_results WHERE scan_id = $1", scan_id
        )
    return {"success": True, "scan": scan, "ingredients": items}
