# database/seed.py
"""Idempotent seed data for SkinSightAI (plans, commission rules, ingredients, initial store/products)."""

import json
import uuid
import logging
from database.db_helpers import db_fetchval, db_execute, db_fetchrow

logger = logging.getLogger(__name__)

DEFAULT_PLANS = [
    {
        "code": "free",
        "name": "Free Starter",
        "description": "Essential skin check, weather UV index, and community store access.",
        "price_tzs": 0.0,
        "price_usd": 0.0,
        "billing_cycle": "monthly",
        "duration_days": 3650,
        "features": [
            "2 skin analyses per month",
            "Basic weather & UV guidance",
            "Skincare store access",
            "5 AI assistant messages per day",
        ],
    },
    {
        "code": "monthly_glow",
        "name": "Monthly Glow",
        "description": "Unlimited AI skin analyses, ingredient scanner, and 24/7 bilingual skincare assistant.",
        "price_tzs": 12000.0,
        "price_usd": 4.99,
        "billing_cycle": "monthly",
        "duration_days": 30,
        "features": [
            "Unlimited AI & hybrid skin analyses",
            "Unlimited Ingredient Scanner & safety breakdown",
            "Unlimited AI Skincare Assistant (EN & SW)",
            "Personalized morning & evening routines",
            "Full analysis history & progress reports",
        ],
    },
    {
        "code": "quarterly_glow",
        "name": "Quarterly Glow",
        "description": "3 months of full SkinSightAI premium care at 17% savings.",
        "price_tzs": 30000.0,
        "price_usd": 12.49,
        "billing_cycle": "quarterly",
        "duration_days": 90,
        "features": [
            "Everything in Monthly Glow",
            "Priority AI routine updates",
            "17% savings compared to monthly",
        ],
    },
    {
        "code": "annual_glow",
        "name": "Annual Glow",
        "description": "Full year of SkinSightAI premium skincare intelligence at 30% savings.",
        "price_tzs": 100000.0,
        "price_usd": 39.99,
        "billing_cycle": "annual",
        "duration_days": 365,
        "features": [
            "Everything in Monthly Glow",
            "Annual skin progress insights",
            "30% savings compared to monthly",
        ],
    },
]

DEFAULT_INGREDIENTS = [
    ("Niacinamide", "Niacinamide", "Vitamin B3", "safe", 95,
     "Strengthens skin barrier, minimizes pores, balances oil, and brightens dark spots.",
     "Rare mild flushing at >10% concentration.",
     {"dry": "beneficial", "oily": "highly_recommended", "combination": "highly_recommended", "sensitive": "beneficial", "normal": "beneficial"},
     "Well-tolerated multitasking vitamin suitable for almost all skin types.", 0,
     ["vitamin b3", "nicotinamide"]),
    ("Salicylic Acid", "Salicylic Acid", "BHA Exfoliant", "caution", 82,
     "Unclogs pores, reduces blackheads and acne, and gently exfoliates oily skin.",
     "Can cause dryness or stinging if overused or paired with strong retinoids.",
     {"dry": "caution", "oily": "highly_recommended", "combination": "beneficial", "sensitive": "caution", "normal": "beneficial"},
     "Oil-soluble beta hydroxy acid ideal for acne-prone and oily skin.", 0,
     ["bha", "beta hydroxy acid", "2% salicylic acid"]),
    ("Hyaluronic Acid", "Sodium Hyaluronate", "Humectant", "safe", 98,
     "Attracts and retains moisture, plumps fine lines, and hydrates without heaviness.",
     "Very low irritation risk; apply on damp skin.",
     {"dry": "highly_recommended", "oily": "beneficial", "combination": "beneficial", "sensitive": "highly_recommended", "normal": "beneficial"},
     "Gentle hydration booster suitable for every skin type, including sensitive skin.", 0,
     ["sodium hyaluronate", "hydrolyzed hyaluronic acid"]),
    ("Centella Asiatica", "Centella Asiatica Extract", "Soothing", "safe", 97,
     "Calms redness, supports wound healing, and reinforces sensitive skin barrier.",
     "Virtually non-irritating.",
     {"dry": "beneficial", "oily": "beneficial", "combination": "beneficial", "sensitive": "highly_recommended", "normal": "beneficial"},
     "Traditional soothing botanical extract ideal for reactive or redness-prone skin.", 0,
     ["cica", "madecassoside", "asiaticoside", "gotu kola"]),
    ("Ascorbic Acid", "L-Ascorbic Acid", "Antioxidant", "caution", 85,
     "Brightens hyperpigmentation, boosts collagen, and protects against UV free radicals.",
     "Low pH formulas may tingle or irritate very sensitive skin.",
     {"dry": "beneficial", "oily": "beneficial", "combination": "beneficial", "sensitive": "caution", "normal": "highly_recommended"},
     "Potent Vitamin C antioxidant best paired with daily sunscreen.", 0,
     ["vitamin c", "l-ascorbic acid", "sodium ascorbyl phosphate"]),
    ("Retinol", "Retinol", "Retinoid", "caution", 76,
     "Accelerates cell turnover, smooths wrinkles, and helps clear stubborn acne.",
     "Causes dryness, peeling, and sun sensitivity; avoid during pregnancy.",
     {"dry": "caution", "oily": "beneficial", "combination": "beneficial", "sensitive": "avoid_high", "normal": "beneficial"},
     "Effective night-time anti-aging active; introduce slowly with SPF 50 during the day.", 0,
     ["vitamin a", "retinyl palmitate", "retinaldehyde"]),
    ("Fragrance", "Parfum", "Fragrance", "irritant", 45,
     "Adds scent to cosmetics.",
     "Common trigger for contact dermatitis, stinging, and redness in sensitive skin.",
     {"dry": "caution", "oily": "neutral", "combination": "caution", "sensitive": "avoid", "normal": "neutral"},
     "Unnecessary for skin health and best avoided if you have sensitive or eczema-prone skin.", 0,
     ["parfum", "aroma", "essential oil blend", "linalool", "limonene"]),
    ("Alcohol Denat", "Alcohol Denat.", "Solvent", "irritant", 42,
     "Creates quick-dry lightweight texture.",
     "Strips natural lipids, worsens dryness, and disrupts the skin barrier.",
     {"dry": "avoid", "oily": "caution", "combination": "caution", "sensitive": "avoid", "normal": "caution"},
     "Drying denatured alcohol that can dehydrate and sensitize skin over time.", 0,
     ["sd alcohol", "denatured alcohol", "isopropyl alcohol"]),
    ("Sodium Lauryl Sulfate", "Sodium Lauryl Sulfate", "Surfactant", "irritant", 40,
     "Creates rich foaming lather in cleansers.",
     "Harsh surfactant known to strip moisture and irritate sensitive skin.",
     {"dry": "avoid", "oily": "caution", "combination": "caution", "sensitive": "avoid", "normal": "caution"},
     "Strong detergent surfactant; gentler alternatives like coco-glucoside are preferred.", 1,
     ["sls", "sodium laureth sulfate", "sles"]),
    ("Ceramides", "Ceramide NP", "Barrier Lipid", "safe", 98,
     "Restores skin barrier lipids and prevents moisture loss.",
     "Non-irritating and skin-identical.",
     {"dry": "highly_recommended", "oily": "beneficial", "combination": "beneficial", "sensitive": "highly_recommended", "normal": "beneficial"},
     "Essential barrier-repair lipid for dry, compromised, or sensitive skin.", 0,
     ["ceramide np", "ceramide ap", "ceramide eop", "ceramide 3"]),
    ("Zinc Oxide", "Zinc Oxide", "Mineral UV Filter", "safe", 96,
     "Broad-spectrum UVA/UVB protection and mild skin soothing.",
     "Non-irritating; may leave a slight cast depending on particle size.",
     {"dry": "beneficial", "oily": "beneficial", "combination": "beneficial", "sensitive": "highly_recommended", "normal": "beneficial"},
     "Gold-standard mineral sunscreen active safe for reactive and acne-prone skin.", 0,
     ["non-nano zinc oxide", "ci 77947"]),
    ("Hydroquinone", "Hydroquinone", "Depigmenting Agent", "restricted", 25,
     "Strong melanin inhibitor used medically for stubborn melasma.",
     "Risk of ochronosis, rebound pigmentation, and irritation without medical supervision.",
     {"dry": "avoid", "oily": "avoid", "combination": "avoid", "sensitive": "avoid", "normal": "avoid"},
     "Restricted bleaching agent in many jurisdictions; use only under dermatologist supervision.", 0,
     ["1,4-dihydroxybenzene", "quinol"]),
    ("Glycolic Acid", "Glycolic Acid", "AHA Exfoliant", "caution", 78,
     "Exfoliates dead surface cells, improves glow, and fades dark marks.",
     "Can sting or cause post-inflammatory hyperpigmentation if overused without SPF.",
     {"dry": "caution", "oily": "beneficial", "combination": "beneficial", "sensitive": "avoid_high", "normal": "beneficial"},
     "Small-molecule AHA effective for texture and dullness when used 1-3x weekly.", 0,
     ["aha", "alpha hydroxy acid"]),
    ("Shea Butter", "Butyrospermum Parkii Butter", "Emollient", "safe", 90,
     "Deeply nourishes dry patches and locks in hydration.",
     "Rich emollient; heavy textures may feel occlusive for very oily skin.",
     {"dry": "highly_recommended", "oily": "caution", "combination": "neutral", "sensitive": "beneficial", "normal": "beneficial"},
     "Natural African emollient rich in fatty acids for dry and flaky skin.", 2,
     ["butyrospermum parkii", "butyrospermum parkii butter"]),
    ("Azelaic Acid", "Azelaic Acid", "Dicarboxylic Acid", "safe", 93,
     "Calms redness, targets acne bacteria, and fades post-acne dark spots safely.",
     "Mild tingling on initial application.",
     {"dry": "beneficial", "oily": "highly_recommended", "combination": "highly_recommended", "sensitive": "beneficial", "normal": "beneficial"},
     "Gentle multi-benefit active ideal for melanin-rich skin with acne or dark spots.", 0,
     ["azeloyl", "potassium azeloyl diglycinate"]),
]


async def seed_initial_data(conn) -> None:
    """Populate initial plans, commission rule, ingredients, and starter catalog if empty."""
    # 1. Subscription plans
    plan_count = await db_fetchval(conn, "SELECT COUNT(*) FROM subscription_plans", default=0)
    if plan_count == 0:
        for p in DEFAULT_PLANS:
            await db_execute(
                conn,
                """INSERT INTO subscription_plans
                   (id, code, name, description, price_tzs, price_usd, billing_cycle, duration_days, features, is_active)
                   VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, 1)""",
                str(uuid.uuid4()),
                p["code"],
                p["name"],
                p["description"],
                p["price_tzs"],
                p["price_usd"],
                p["billing_cycle"],
                p["duration_days"],
                json.dumps(p["features"]),
            )
        logger.info("Seeded default subscription plans")

    # 2. Default commission rule
    rule_count = await db_fetchval(conn, "SELECT COUNT(*) FROM commission_rules", default=0)
    if rule_count == 0:
        await db_execute(
            conn,
            """INSERT INTO commission_rules (id, name, plan_id, percentage, duration_days, is_recurring, is_active)
               VALUES ($1, $2, NULL, $3, $4, 1, 1)""",
            str(uuid.uuid4()),
            "Default Tanzania Affiliate Commission (15%)",
            15.0,
            365,
        )
        logger.info("Seeded default commission rule")

    # 3. Ingredients & aliases
    ing_count = await db_fetchval(conn, "SELECT COUNT(*) FROM ingredients", default=0)
    if ing_count == 0:
        for item in DEFAULT_INGREDIENTS:
            (name, inci, cat, level, score, benefits, risk, compat, expl, comedogenic, aliases) = item
            ing_id = str(uuid.uuid4())
            await db_execute(
                conn,
                """INSERT INTO ingredients
                   (id, name, inci_name, category, safety_level, safety_score, benefits, irritant_risk,
                    skin_compatibility, explanation, comedogenic_rating)
                   VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11)""",
                ing_id,
                name,
                inci,
                cat,
                level,
                score,
                benefits,
                risk,
                json.dumps(compat),
                expl,
                comedogenic,
            )
            for alias in aliases:
                await db_execute(
                    conn,
                    """INSERT INTO ingredient_aliases (id, ingredient_id, alias) VALUES ($1, $2, $3)""",
                    str(uuid.uuid4()),
                    ing_id,
                    alias.lower(),
                )
        logger.info("Seeded skincare ingredient knowledge base")

    # 4. Default store & starter products (only if stores & products are both empty)
    store_count = await db_fetchval(conn, "SELECT COUNT(*) FROM stores", default=0)
    product_count = await db_fetchval(conn, "SELECT COUNT(*) FROM products", default=0)
    if store_count == 0 and product_count == 0:
        admin_row = await db_fetchrow(conn, "SELECT id FROM users WHERE role = 'admin' LIMIT 1")
        owner_id = admin_row["id"] if admin_row else str(uuid.uuid4())
        store_id = str(uuid.uuid4())
        await db_execute(
            conn,
            """INSERT INTO stores (id, owner_id, name, description, address, latitude, longitude, phone, is_active, is_verified)
               VALUES ($1, $2, $3, $4, $5, $6, $7, $8, 1, 1)""",
            store_id,
            owner_id,
            "SkinSightAI Official Store",
            "Dermatologist-curated skincare essentials in Tanzania.",
            "Masaki, Dar es Salaam, Tanzania",
            -6.7500,
            39.2767,
            "+255700000001",
        )
        starter_products = [
            ("Niacinamide 10% + Zinc Balancing Serum", "Helps minimize pores, regulate sebum, and fade post-acne marks.", 38000.0, 45000.0, "serum", "oily", 40, ["niacinamide", "oil-control", "brightening"]),
            ("HydraBarrier Hyaluronic Gel Cleanser", "Gentle sulfate-free foaming cleanser with hyaluronic acid and ceramides.", 28000.0, 32000.0, "cleanser", "sensitive", 55, ["gentle", "hydrating", "fragrance-free"]),
            ("SunShield Mineral SPF 50+ Fluid", "Zero-white-cast broad-spectrum sunscreen formulated for East African UV levels.", 42000.0, 48000.0, "sunscreen", "combination", 60, ["spf50", "mineral", "daily"]),
            ("Centella Calm Barrier Moisturizer", "Deeply soothing cica and shea ceramide cream for dry and sensitive skin.", 35000.0, 40000.0, "moisturizer", "dry", 35, ["cica", "ceramides", "barrier"]),
            ("GlowC 15% Antioxidant Serum", "Stabilized vitamin C serum for uneven tone and radiant complexion.", 46000.0, 52000.0, "serum", "normal", 30, ["vitamin-c", "glow", "dark-spots"]),
        ]
        for pname, desc, price, cmp_price, cat, stype, stock, tags in starter_products:
            await db_execute(
                conn,
                """INSERT INTO products
                   (id, store_id, name, description, price, compare_price, category, skin_type, images, stock, is_active, is_approved, tags)
                   VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, 1, 1, $11)""",
                str(uuid.uuid4()),
                store_id,
                pname,
                desc,
                price,
                cmp_price,
                cat,
                stype,
                json.dumps([]),
                stock,
                json.dumps(tags),
            )
        logger.info("Seeded starter official store and products")
