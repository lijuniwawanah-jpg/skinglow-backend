# services/ingredient_service.py
"""Ingredient parsing, alias matching, and skin-compatibility analysis."""

import json
import re
import uuid
from typing import Any, Dict, List, Optional

from database import db_fetch, db_execute


def parse_ingredient_tokens(raw_text: str) -> List[str]:
    """Split an OCR/manual ingredient label string into normalized ingredient tokens."""
    cleaned = re.sub(r"^(ingredients?|contains|active ingredients?)[:\s-]*", "", raw_text.strip(), flags=re.IGNORECASE)
    cleaned = re.sub(r"\([^)]*\)", "", cleaned)
    parts = re.split(r"[,;\n•/|]+", cleaned)
    tokens: List[str] = []
    seen = set()
    for part in parts:
        token = re.sub(r"\s+", " ", part).strip(" .:-*")
        if len(token) < 2:
            continue
        key = token.lower()
        if key not in seen:
            seen.add(key)
            tokens.append(token)
    return tokens


async def analyze_ingredients_against_db(
    conn: Any,
    user_id: str,
    raw_text: str,
    skin_type: str = "normal",
    product_name: Optional[str] = None,
    barcode: Optional[str] = None,
) -> Dict[str, Any]:
    tokens = parse_ingredient_tokens(raw_text)
    all_ingredients = await db_fetch(conn, "SELECT * FROM ingredients")
    aliases = await db_fetch(conn, "SELECT ingredient_id, alias FROM ingredient_aliases")

    by_name: Dict[str, Dict[str, Any]] = {}
    by_id: Dict[str, Dict[str, Any]] = {}
    for ing in all_ingredients:
        by_id[ing["id"]] = ing
        by_name[ing["name"].lower()] = ing
        if ing.get("inci_name"):
            by_name[ing["inci_name"].lower()] = ing

    alias_map: Dict[str, Dict[str, Any]] = {}
    for al in aliases:
        ing = by_id.get(al["ingredient_id"])
        if ing:
            alias_map[al["alias"].lower()] = ing

    matched_items: List[Dict[str, Any]] = []
    benefits: List[str] = []
    irritants: List[str] = []
    scores: List[int] = []
    avoid_flags = 0
    caution_flags = 0

    for tok in tokens:
        t_low = tok.lower()
        ing = by_name.get(t_low) or alias_map.get(t_low)
        if not ing:
            # Substring match for phrases like "niacinamide 10%" or "fragrance/parfum"
            for key, candidate in {**by_name, **alias_map}.items():
                if key in t_low or t_low in key:
                    ing = candidate
                    break

        if ing:
            compat_dict = {}
            try:
                compat_dict = json.loads(ing.get("skin_compatibility") or "{}")
            except Exception:
                compat_dict = {}
            compat_note = compat_dict.get(skin_type, "neutral")
            level = ing["safety_level"]
            score = int(ing.get("safety_score") or 80)
            scores.append(score)

            if level in ("irritant", "restricted") or compat_note in ("avoid", "avoid_high"):
                avoid_flags += 1
                irritants.append(f"{ing['name']}: {ing.get('irritant_risk') or 'Potential irritant'}")
            elif level == "caution" or compat_note == "caution":
                caution_flags += 1
                if ing.get("irritant_risk"):
                    irritants.append(f"{ing['name']}: {ing['irritant_risk']}")

            if ing.get("benefits"):
                benefits.append(f"{ing['name']}: {ing['benefits']}")

            matched_items.append(
                {
                    "ingredient_id": ing["id"],
                    "matched_name": ing["name"],
                    "input_token": tok,
                    "inci_name": ing.get("inci_name"),
                    "category": ing.get("category"),
                    "safety_level": level,
                    "safety_score": score,
                    "benefits": ing.get("benefits"),
                    "irritants": ing.get("irritant_risk"),
                    "compatibility_note": compat_note,
                    "explanation": ing.get("explanation"),
                    "comedogenic_rating": ing.get("comedogenic_rating", 0),
                }
            )
        else:
            scores.append(80)
            matched_items.append(
                {
                    "ingredient_id": None,
                    "matched_name": tok,
                    "input_token": tok,
                    "inci_name": tok,
                    "category": "Unclassified",
                    "safety_level": "unknown",
                    "safety_score": 80,
                    "benefits": "No known concern flagged in current catalog.",
                    "irritants": None,
                    "compatibility_note": "neutral",
                    "explanation": "Ingredient not yet in curated database; patch test recommended for sensitive skin.",
                    "comedogenic_rating": 0,
                }
            )

    overall_score = int(sum(scores) / len(scores)) if scores else 80
    if avoid_flags > 0:
        compatibility_status = "not_recommended" if avoid_flags >= 2 or overall_score < 60 else "use_with_caution"
    elif caution_flags > 0:
        compatibility_status = "use_with_caution"
    else:
        compatibility_status = "compatible"

    summary = (
        f"Analyzed {len(matched_items)} ingredients for {skin_type} skin. "
        f"Overall safety score: {overall_score}/100 ({compatibility_status.replace('_', ' ')})."
    )

    scan_id = str(uuid.uuid4())
    await db_execute(
        conn,
        """INSERT INTO ingredient_scans
           (id, user_id, product_name, barcode, raw_text, skin_type_used, overall_safety_score, compatibility_status, summary)
           VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)""",
        scan_id,
        user_id,
        product_name,
        barcode,
        raw_text,
        skin_type,
        overall_score,
        compatibility_status,
        summary,
    )

    for item in matched_items:
        await db_execute(
            conn,
            """INSERT INTO scan_results
               (id, scan_id, ingredient_id, matched_name, safety_level, benefits, irritants, compatibility_note)
               VALUES ($1, $2, $3, $4, $5, $6, $7, $8)""",
            str(uuid.uuid4()),
            scan_id,
            item["ingredient_id"],
            item["matched_name"],
            item["safety_level"],
            item["benefits"],
            item["irritants"],
            item["compatibility_note"],
        )

    return {
        "scan_id": scan_id,
        "product_name": product_name,
        "barcode": barcode,
        "skin_type": skin_type,
        "overall_safety_score": overall_score,
        "compatibility_status": compatibility_status,
        "summary": summary,
        "benefits": benefits,
        "possible_irritants": irritants,
        "ingredients": matched_items,
    }
