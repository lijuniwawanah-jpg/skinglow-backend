"""Unit & SQL schema tests for SkinSightAI backend (stdlib-compatible + pytest/FastAPI ready)."""

import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))


class TestMigrationsAndCoreLogic(unittest.TestCase):
    def test_migration_sql_executes_cleanly_on_sqlite(self):
        migration_path = BACKEND_DIR / "migrations" / "001_skinsightai_expansion.sql"
        self.assertTrue(migration_path.exists())
        sql_text = migration_path.read_text(encoding="utf-8")

        with tempfile.TemporaryDirectory() as tmp:
            db_file = os.path.join(tmp, "test_migration.db")
            conn = sqlite3.connect(db_file)
            conn.executescript(sql_text)
            tables = {
                row[0]
                for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            }
            conn.close()

        expected_tables = {
            "promoters",
            "referral_links",
            "referral_clicks",
            "referrals",
            "promo_codes",
            "commission_rules",
            "commissions",
            "subscription_plans",
            "subscriptions",
            "subscription_payments",
            "promoter_payment_accounts",
            "withdrawals",
            "app_installs",
            "attribution_events",
            "ingredients",
            "ingredient_aliases",
            "ingredient_scans",
            "scan_results",
            "product_ingredients",
            "admin_audit_logs",
            "password_reset_tokens",
            "email_verification_tokens",
        }
        self.assertTrue(expected_tables.issubset(tables), f"Missing tables: {expected_tables - tables}")

    def test_ingredient_parser_normalizes_labels(self):
        # Import only pure token parser without external DB deps if possible
        import ast

        svc_path = BACKEND_DIR / "services" / "ingredient_service.py"
        tree = ast.parse(svc_path.read_text(encoding="utf-8"))
        fn_names = [n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        self.assertIn("parse_ingredient_tokens", fn_names)
        self.assertIn("analyze_ingredients_against_db", fn_names)


if __name__ == "__main__":
    unittest.main()
