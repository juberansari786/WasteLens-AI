"""SQLite helpers and schema for the food-waste operations dashboard."""

from __future__ import annotations

import os
import shutil
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator


_PROJECT_DB_PATH = Path(__file__).resolve().with_name("foodwaste.db")
_VERCEL = bool(os.environ.get("VERCEL"))
DB_PATH = Path(
    os.environ.get(
        "WASTELENS_DB_PATH",
        str(Path("/tmp") / "foodwaste.db") if _VERCEL else str(_PROJECT_DB_PATH),
    )
).expanduser()

if _VERCEL and not DB_PATH.exists() and _PROJECT_DB_PATH.is_file():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(_PROJECT_DB_PATH, DB_PATH)


def get_connection() -> sqlite3.Connection:
    """Return a connection configured consistently for every request."""
    conn = sqlite3.connect(DB_PATH, timeout=15, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 15000")
    return conn


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Run a write operation atomically, acquiring a write lock up front."""
    try:
        conn.execute("BEGIN IMMEDIATE")
        yield conn
    except Exception:
        conn.rollback()
        raise
    else:
        conn.commit()


def init_db() -> None:
    """Create the complete schema. It is safe to call at every application start."""
    conn = get_connection()
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS system_state (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                "current_date" TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS raw_materials (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                category TEXT NOT NULL CHECK (category IN ('Vegetables', 'Meat & Poultry', 'Dairy', 'Grains & Spices')),
                opening_qty REAL NOT NULL DEFAULT 0,
                purchased_qty REAL NOT NULL DEFAULT 0,
                current_qty REAL NOT NULL,
                physical_qty REAL NULL,
                unit TEXT NOT NULL CHECK (unit IN ('kg', 'L', 'pcs')),
                unit_cost REAL NOT NULL,
                expiry_date TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'FRESH' CHECK (status IN ('FRESH', 'EXPIRING_SOON', 'EXPIRED')),
                operational_date TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS menu_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                selling_price REAL NOT NULL,
                planned_portions INTEGER NOT NULL,
                sold_portions INTEGER NOT NULL DEFAULT 0,
                operational_date TEXT NOT NULL,
                is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1))
            );

            CREATE TABLE IF NOT EXISTS recipes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                menu_item_id INTEGER NOT NULL REFERENCES menu_items(id) ON DELETE CASCADE,
                raw_material_id INTEGER NOT NULL REFERENCES raw_materials(id),
                qty_per_portion REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_number TEXT NOT NULL UNIQUE,
                table_or_customer TEXT NOT NULL,
                total_amount REAL NOT NULL,
                status TEXT NOT NULL DEFAULT 'SERVED' CHECK (status IN ('SERVED', 'AUDITED')),
                operational_date TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS order_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
                menu_item_id INTEGER NOT NULL REFERENCES menu_items(id),
                quantity INTEGER NOT NULL,
                subtotal REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS waste_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                bucket_type TEXT NOT NULL CHECK (bucket_type IN ('EXPIRY_WASTE', 'KITCHEN_OVERPREP', 'PLATE_LEFTOVER')),
                reference_name TEXT NOT NULL,
                order_id INTEGER NULL REFERENCES orders(id) ON DELETE SET NULL,
                raw_material_id INTEGER NULL REFERENCES raw_materials(id) ON DELETE SET NULL,
                menu_item_id INTEGER NULL REFERENCES menu_items(id) ON DELETE SET NULL,
                wasted_qty REAL NOT NULL,
                unit TEXT NOT NULL,
                cost_loss REAL NOT NULL,
                reason_tag TEXT NOT NULL,
                operational_date TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS daily_reports (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                report_date TEXT UNIQUE NOT NULL,
                total_orders INTEGER NOT NULL,
                total_revenue REAL NOT NULL,
                expiry_waste_cost REAL NOT NULL,
                overprep_waste_cost REAL NOT NULL,
                plate_waste_cost REAL NOT NULL,
                total_waste_cost REAL NOT NULL,
                efficiency_score REAL NOT NULL,
                carried_forward_json TEXT NOT NULL,
                expired_items_json TEXT NOT NULL,
                waste_breakdown_json TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_materials_date ON raw_materials(operational_date);
            CREATE INDEX IF NOT EXISTS idx_menu_date ON menu_items(operational_date, is_active);
            CREATE INDEX IF NOT EXISTS idx_orders_date ON orders(operational_date);
            CREATE INDEX IF NOT EXISTS idx_waste_date ON waste_logs(operational_date);
            CREATE INDEX IF NOT EXISTS idx_recipes_menu ON recipes(menu_item_id);
            """
        )
    finally:
        conn.close()


def rows_to_dicts(rows: list[sqlite3.Row]) -> list[dict]:
    return [dict(row) for row in rows]
