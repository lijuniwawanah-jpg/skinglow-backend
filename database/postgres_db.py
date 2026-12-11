# database/postgres_db.py
import os
import asyncpg
import logging
import bcrypt
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from database.db_helpers import is_postgres, db_fetchval, db_execute
from database.seed import seed_initial_data

logger = logging.getLogger(__name__)


def hash_password(password: str) -> str:
    """Hash password using bcrypt."""
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify password using bcrypt."""
    try:
        return bcrypt.checkpw(plain_password.encode("utf-8"), hashed_password.encode("utf-8"))
    except Exception:
        return False


DATABASE_URL = os.getenv("DATABASE_URL")
SQLITE_DB_FILE = os.getenv("SQLITE_DB_FILE", "skinglow.db")
MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "migrations"


async def _ensure_core_tables(conn) -> None:
    """Ensure all 10 existing core tables and required columns exist in both PostgreSQL and SQLite."""
    pg = is_postgres(conn)

    core_statements = [
        """CREATE TABLE IF NOT EXISTS users (
            id TEXT PRIMARY KEY,
            email TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            name TEXT,
            role TEXT DEFAULT 'customer',
            is_approved INTEGER DEFAULT 0,
            is_active INTEGER DEFAULT 1,
            deactivated_at TIMESTAMP,
            phone TEXT,
            address TEXT,
            latitude REAL,
            longitude REAL,
            profile_image TEXT,
            fcm_token TEXT,
            email_verified INTEGER DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            last_login TIMESTAMP
        )""",
        """CREATE TABLE IF NOT EXISTS analyses (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            skin_type TEXT NOT NULL,
            skin_name TEXT NOT NULL,
            confidence REAL NOT NULL,
            characteristics TEXT,
            recommendations TEXT,
            recommended_oils TEXT,
            products TEXT,
            method TEXT,
            image_url TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )""",
        """CREATE TABLE IF NOT EXISTS chat_history (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            user_message TEXT NOT NULL,
            assistant_response TEXT NOT NULL,
            provider TEXT,
            skin_context TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )""",
        """CREATE TABLE IF NOT EXISTS stores (
            id TEXT PRIMARY KEY,
            owner_id TEXT NOT NULL,
            name TEXT NOT NULL,
            description TEXT,
            address TEXT NOT NULL,
            latitude REAL NOT NULL,
            longitude REAL NOT NULL,
            phone TEXT,
            logo_url TEXT,
            banner_url TEXT,
            rating REAL DEFAULT 0,
            total_reviews INTEGER DEFAULT 0,
            is_active INTEGER DEFAULT 1,
            is_verified INTEGER DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )""",
        """CREATE TABLE IF NOT EXISTS products (
            id TEXT PRIMARY KEY,
            store_id TEXT NOT NULL,
            name TEXT NOT NULL,
            description TEXT,
            price REAL NOT NULL,
            compare_price REAL,
            category TEXT,
            skin_type TEXT,
            images TEXT,
            stock INTEGER DEFAULT 0,
            rating REAL DEFAULT 0,
            total_reviews INTEGER DEFAULT 0,
            is_active INTEGER DEFAULT 1,
            is_approved INTEGER DEFAULT 0,
            is_sponsored INTEGER DEFAULT 0,
            views INTEGER DEFAULT 0,
            sales_count INTEGER DEFAULT 0,
            tags TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )""",
        """CREATE TABLE IF NOT EXISTS orders (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            store_id TEXT NOT NULL,
            order_number TEXT UNIQUE NOT NULL,
            status TEXT DEFAULT 'pending',
            total_amount REAL NOT NULL,
            subtotal REAL NOT NULL,
            tax REAL DEFAULT 0,
            shipping_cost REAL DEFAULT 0,
            discount REAL DEFAULT 0,
            payment_method TEXT,
            payment_status TEXT DEFAULT 'pending',
            delivery_address TEXT,
            delivery_latitude REAL,
            delivery_longitude REAL,
            tracking_number TEXT,
            notes TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )""",
        """CREATE TABLE IF NOT EXISTS order_items (
            id TEXT PRIMARY KEY,
            order_id TEXT NOT NULL,
            product_id TEXT NOT NULL,
            quantity INTEGER NOT NULL,
            price REAL NOT NULL,
            total REAL NOT NULL
        )""",
        """CREATE TABLE IF NOT EXISTS reviews (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            product_id TEXT NOT NULL,
            rating INTEGER NOT NULL CHECK (rating >= 1 AND rating <= 5),
            comment TEXT,
            images TEXT,
            is_verified_purchase INTEGER DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(user_id, product_id)
        )""",
        """CREATE TABLE IF NOT EXISTS skin_questionnaires (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            self_assessed_skin_type TEXT NOT NULL,
            calculated_skin_type TEXT NOT NULL,
            confidence REAL NOT NULL,
            matching_percentage REAL NOT NULL,
            oiliness INTEGER,
            dryness INTEGER,
            sensitivity INTEGER,
            acne_frequency INTEGER,
            redness INTEGER,
            pores_size INTEGER,
            texture INTEGER,
            uses_sunscreen INTEGER DEFAULT 0,
            questionnaire_data TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )""",
        """CREATE TABLE IF NOT EXISTS notifications (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            title TEXT NOT NULL,
            message TEXT NOT NULL,
            type TEXT DEFAULT 'info',
            is_read INTEGER DEFAULT 0,
            data TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )""",
    ]

    for stmt in core_statements:
        await conn.execute(stmt)

    # Safe column additions for existing databases where users existed before is_active/deactivated_at
    if pg:
        await conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS is_active INTEGER DEFAULT 1")
        await conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS deactivated_at TIMESTAMP")
    else:
        cursor = await conn.execute("PRAGMA table_info(users)")
        cols = {r[1] for r in await cursor.fetchall()}
        if "is_active" not in cols:
            await conn.execute("ALTER TABLE users ADD COLUMN is_active INTEGER DEFAULT 1")
        if "deactivated_at" not in cols:
            await conn.execute("ALTER TABLE users ADD COLUMN deactivated_at TIMESTAMP")

    # Run expansion SQL migration file
    migration_file = MIGRATIONS_DIR / "001_skinsightai_expansion.sql"
    if migration_file.exists():
        sql_text = migration_file.read_text(encoding="utf-8")
        for statement in [s.strip() for s in sql_text.split(";") if s.strip()]:
            await conn.execute(statement)

    # Indexes
    indexes = [
        "CREATE INDEX IF NOT EXISTS idx_users_email ON users(email)",
        "CREATE INDEX IF NOT EXISTS idx_users_role ON users(role)",
        "CREATE INDEX IF NOT EXISTS idx_analyses_user_id ON analyses(user_id)",
        "CREATE INDEX IF NOT EXISTS idx_products_store_id ON products(store_id)",
        "CREATE INDEX IF NOT EXISTS idx_orders_user_id ON orders(user_id)",
        "CREATE INDEX IF NOT EXISTS idx_reviews_product_id ON reviews(product_id)",
        "CREATE INDEX IF NOT EXISTS idx_notifications_user_id ON notifications(user_id)",
        "CREATE INDEX IF NOT EXISTS idx_promoters_user_id ON promoters(user_id)",
        "CREATE INDEX IF NOT EXISTS idx_referral_clicks_promoter ON referral_clicks(promoter_id)",
        "CREATE INDEX IF NOT EXISTS idx_referrals_promoter ON referrals(promoter_id)",
        "CREATE INDEX IF NOT EXISTS idx_commissions_promoter ON commissions(promoter_id)",
        "CREATE INDEX IF NOT EXISTS idx_withdrawals_promoter ON withdrawals(promoter_id)",
        "CREATE INDEX IF NOT EXISTS idx_subscriptions_user ON subscriptions(user_id)",
    ]
    for idx in indexes:
        await conn.execute(idx)

    if not pg:
        await conn.commit()


async def _ensure_default_admin(conn) -> None:
    admin_email = os.getenv("ADMIN_EMAIL", "").strip().lower()
    admin_password = os.getenv("ADMIN_PASSWORD", "")

    if not admin_email or not admin_password:
        logger.warning("ADMIN_EMAIL or ADMIN_PASSWORD is not configured.")
        return
    existing_admin_count = await db_fetchval(
        conn,
        "SELECT COUNT(*) FROM users WHERE LOWER(email) = $1",
        admin_email,
        default=0,
    )

    if existing_admin_count:
        logger.info("Admin account already exists: %s", admin_email)
        return

    admin_id = str(uuid.uuid4())
    password_hash = hash_password(admin_password)

    await db_execute(
        conn,
        """INSERT INTO users
           (id, email, password_hash, name, role, is_approved,
            is_active, email_verified)
           VALUES ($1, $2, $3, $4, 'admin', 1, 1, 1)""",
        admin_id,
        admin_email,
        password_hash,
        "WAFUTE Super Admin",
    )

    logger.info("Admin account created successfully: %s", admin_email)
if not DATABASE_URL:
    import aiosqlite

    logger.warning("DATABASE_URL not set, using local SQLite (%s)", SQLITE_DB_FILE)

    @asynccontextmanager
    async def get_db():
        conn = await aiosqlite.connect(SQLITE_DB_FILE)
        conn.row_factory = aiosqlite.Row
        await conn.execute("PRAGMA journal_mode=WAL")
        try:
            yield conn
        finally:
            await conn.close()

    async def init_db():
        async with get_db() as conn:
            await _ensure_core_tables(conn)
            await _ensure_default_admin(conn)
            await seed_initial_data(conn)
        logger.info("SQLite database initialized with all SkinSightAI tables")

    async def migrate_data():
        pass

else:
    logger.info("Using PostgreSQL database")

    @asynccontextmanager
    async def get_db():
        conn = None
        try:
            conn = await asyncpg.connect(DATABASE_URL)
            yield conn
        except Exception as e:
            logger.error("Database connection error: %s", e)
            raise
        finally:
            if conn:
                await conn.close()

    async def init_db():
        async with get_db() as conn:
            await _ensure_core_tables(conn)
            await _ensure_default_admin(conn)
            await seed_initial_data(conn)
        logger.info("PostgreSQL database initialized with all SkinSightAI tables")

    async def migrate_data():
        """Migrate legacy SQLite data to PostgreSQL if PostgreSQL is empty."""
        import aiosqlite

        if not os.path.exists(SQLITE_DB_FILE):
            return

        async with get_db() as pg_conn:
            user_count = await pg_conn.fetchval("SELECT COUNT(*) FROM users")
            if user_count and user_count > 0:
                return

            sqlite_conn = await aiosqlite.connect(SQLITE_DB_FILE)
            sqlite_conn.row_factory = aiosqlite.Row
            try:
                users_list = await (await sqlite_conn.execute("SELECT * FROM users")).fetchall()
                for user in users_list:
                    u = dict(user)
                    await pg_conn.execute(
                        """INSERT INTO users (id, email, password_hash, name, role, is_approved,
                                              phone, address, profile_image, created_at)
                           VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)
                           ON CONFLICT (id) DO NOTHING""",
                        u["id"], u["email"], u["password_hash"], u.get("name"),
                        u.get("role", "customer"), u.get("is_approved", 0), u.get("phone"),
                        u.get("address"), u.get("profile_image"), u.get("created_at"),
                    )

                analyses_list = await (await sqlite_conn.execute("SELECT * FROM analyses")).fetchall()
                for analysis in analyses_list:
                    a = dict(analysis)
                    await pg_conn.execute(
                        """INSERT INTO analyses (id, user_id, skin_type, skin_name, confidence,
                                                 characteristics, recommendations, recommended_oils, created_at)
                           VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
                           ON CONFLICT (id) DO NOTHING""",
                        a["id"], a["user_id"], a["skin_type"], a["skin_name"], a["confidence"],
                        a.get("characteristics"), a.get("recommendations"), a.get("recommended_oils"),
                        a.get("created_at"),
                    )

                chats_list = await (await sqlite_conn.execute("SELECT * FROM chat_history")).fetchall()
                for chat in chats_list:
                    c = dict(chat)
                    await pg_conn.execute(
                        """INSERT INTO chat_history (id, user_id, user_message, assistant_response, provider, created_at)
                           VALUES ($1, $2, $3, $4, $5, $6)
                           ON CONFLICT (id) DO NOTHING""",
                        c["id"], c["user_id"], c["user_message"], c["assistant_response"],
                        c.get("provider"), c.get("created_at"),
                    )
                logger.info("Legacy SQLite data migration completed")
            except Exception as e:
                logger.error("Migration error: %s", e)
            finally:
                await sqlite_conn.close()
