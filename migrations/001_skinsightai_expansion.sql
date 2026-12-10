-- SkinSightAI Platform Database Expansion Migration (PostgreSQL / SQLite compatible DDL)
-- Safe and idempotent: creates new tables and indexes without dropping existing data.

CREATE TABLE IF NOT EXISTS promoters (
    id TEXT PRIMARY KEY,
    user_id TEXT UNIQUE NOT NULL,
    full_name TEXT NOT NULL,
    email TEXT NOT NULL,
    phone_number TEXT NOT NULL,
    country TEXT NOT NULL DEFAULT 'Tanzania',
    status TEXT NOT NULL DEFAULT 'pending',
    rejection_reason TEXT,
    agreed_to_terms INTEGER NOT NULL DEFAULT 1,
    approved_by TEXT,
    approved_at TIMESTAMP,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS referral_links (
    id TEXT PRIMARY KEY,
    promoter_id TEXT NOT NULL,
    code TEXT UNIQUE NOT NULL,
    url TEXT NOT NULL,
    campaign_name TEXT DEFAULT 'default',
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS referral_clicks (
    id TEXT PRIMARY KEY,
    referral_link_id TEXT NOT NULL,
    promoter_id TEXT NOT NULL,
    referral_code TEXT NOT NULL,
    ip_hash TEXT,
    user_agent TEXT,
    platform TEXT,
    referrer_url TEXT,
    click_token TEXT UNIQUE NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS promo_codes (
    id TEXT PRIMARY KEY,
    promoter_id TEXT NOT NULL,
    code TEXT UNIQUE NOT NULL,
    discount_percent REAL DEFAULT 10.0,
    is_active INTEGER NOT NULL DEFAULT 1,
    usage_count INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS app_installs (
    id TEXT PRIMARY KEY,
    promoter_id TEXT,
    referral_code TEXT,
    promo_code TEXT,
    click_token TEXT,
    platform TEXT NOT NULL DEFAULT 'android',
    distribution_channel TEXT DEFAULT 'play_store',
    attribution_type TEXT NOT NULL DEFAULT 'inferred',
    is_confirmed INTEGER NOT NULL DEFAULT 0,
    device_fingerprint TEXT,
    install_referrer_raw TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS attribution_events (
    id TEXT PRIMARY KEY,
    promoter_id TEXT,
    user_id TEXT,
    install_id TEXT,
    event_type TEXT NOT NULL,
    attribution_type TEXT NOT NULL DEFAULT 'inferred',
    referral_code TEXT,
    metadata TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS referrals (
    id TEXT PRIMARY KEY,
    promoter_id TEXT NOT NULL,
    customer_user_id TEXT UNIQUE NOT NULL,
    referral_code TEXT,
    promo_code TEXT,
    click_id TEXT,
    install_id TEXT,
    attribution_source TEXT NOT NULL DEFAULT 'link',
    status TEXT NOT NULL DEFAULT 'registered',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS commission_rules (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    plan_id TEXT,
    percentage REAL NOT NULL DEFAULT 15.0,
    duration_days INTEGER DEFAULT 365,
    is_recurring INTEGER NOT NULL DEFAULT 1,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_by TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS subscription_plans (
    id TEXT PRIMARY KEY,
    code TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    description TEXT,
    price_tzs REAL NOT NULL,
    price_usd REAL NOT NULL,
    billing_cycle TEXT NOT NULL DEFAULT 'monthly',
    duration_days INTEGER NOT NULL DEFAULT 30,
    features TEXT,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS subscriptions (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    plan_id TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    payment_channel TEXT DEFAULT 'mobile_money',
    started_at TIMESTAMP,
    expires_at TIMESTAMP,
    auto_renew INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS subscription_payments (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    subscription_id TEXT NOT NULL,
    plan_id TEXT NOT NULL,
    provider TEXT NOT NULL,
    payment_method TEXT NOT NULL,
    phone_number TEXT,
    amount REAL NOT NULL,
    currency TEXT NOT NULL DEFAULT 'TZS',
    status TEXT NOT NULL DEFAULT 'pending',
    provider_reference TEXT UNIQUE,
    external_transaction_id TEXT,
    webhook_payload TEXT,
    verified_at TIMESTAMP,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS commissions (
    id TEXT PRIMARY KEY,
    promoter_id TEXT NOT NULL,
    referral_id TEXT,
    customer_user_id TEXT NOT NULL,
    subscription_id TEXT NOT NULL,
    payment_id TEXT UNIQUE NOT NULL,
    rule_id TEXT,
    gross_amount REAL NOT NULL,
    commission_rate REAL NOT NULL,
    commission_amount REAL NOT NULL,
    currency TEXT NOT NULL DEFAULT 'TZS',
    status TEXT NOT NULL DEFAULT 'pending',
    notes TEXT,
    approved_by TEXT,
    approved_at TIMESTAMP,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS promoter_payment_accounts (
    id TEXT PRIMARY KEY,
    promoter_id TEXT NOT NULL,
    provider TEXT NOT NULL,
    phone_number TEXT NOT NULL,
    account_name TEXT NOT NULL,
    is_default INTEGER NOT NULL DEFAULT 1,
    is_verified INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS withdrawals (
    id TEXT PRIMARY KEY,
    promoter_id TEXT NOT NULL,
    payment_account_id TEXT,
    amount REAL NOT NULL,
    currency TEXT NOT NULL DEFAULT 'TZS',
    payment_method TEXT NOT NULL,
    phone_number TEXT NOT NULL,
    account_name TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'requested',
    transaction_reference TEXT,
    rejection_reason TEXT,
    reviewed_by TEXT,
    reviewed_at TIMESTAMP,
    paid_at TIMESTAMP,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS ingredients (
    id TEXT PRIMARY KEY,
    name TEXT UNIQUE NOT NULL,
    inci_name TEXT,
    category TEXT,
    safety_level TEXT NOT NULL DEFAULT 'safe',
    safety_score INTEGER NOT NULL DEFAULT 85,
    benefits TEXT,
    irritant_risk TEXT,
    skin_compatibility TEXT,
    explanation TEXT,
    comedogenic_rating INTEGER DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS ingredient_aliases (
    id TEXT PRIMARY KEY,
    ingredient_id TEXT NOT NULL,
    alias TEXT UNIQUE NOT NULL
);

CREATE TABLE IF NOT EXISTS ingredient_scans (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    product_name TEXT,
    barcode TEXT,
    raw_text TEXT NOT NULL,
    skin_type_used TEXT,
    overall_safety_score INTEGER NOT NULL DEFAULT 80,
    compatibility_status TEXT NOT NULL DEFAULT 'compatible',
    summary TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS scan_results (
    id TEXT PRIMARY KEY,
    scan_id TEXT NOT NULL,
    ingredient_id TEXT,
    matched_name TEXT NOT NULL,
    safety_level TEXT NOT NULL,
    benefits TEXT,
    irritants TEXT,
    compatibility_note TEXT
);

CREATE TABLE IF NOT EXISTS product_ingredients (
    id TEXT PRIMARY KEY,
    product_id TEXT NOT NULL,
    ingredient_id TEXT NOT NULL,
    position INTEGER DEFAULT 1
);

CREATE TABLE IF NOT EXISTS admin_audit_logs (
    id TEXT PRIMARY KEY,
    admin_user_id TEXT NOT NULL,
    action TEXT NOT NULL,
    target_type TEXT NOT NULL,
    target_id TEXT NOT NULL,
    details TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS password_reset_tokens (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    token TEXT UNIQUE NOT NULL,
    expires_at TIMESTAMP NOT NULL,
    used INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS email_verification_tokens (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    token TEXT UNIQUE NOT NULL,
    expires_at TIMESTAMP NOT NULL,
    used INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
