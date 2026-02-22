"""SQLMetrix Lite -- FastAPI application entry point.

Natural Language to SQL query tool with Cloudflare AI integration.
Provides NL-to-SQL generation, SQL safety validation, query execution,
and a React SPA frontend for interactive data exploration.
"""

import json
import logging
import os
import sqlite3
import sys

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

import config
from models.database import create_tables, SessionLocal
from models.schemas import ConnectionProfile
from routes.api import router as api_router
from routes.views import router as views_router

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


# ── Application factory ────────────────────────────────────────────────

app = FastAPI(
    title=config.APP_NAME,
    description=config.APP_DESCRIPTION,
    version=config.APP_VERSION,
    docs_url="/docs",
    redoc_url="/redoc",
)

# Static files
static_dir = os.path.join(os.path.dirname(__file__), "frontend", "static")
os.makedirs(static_dir, exist_ok=True)
app.mount("/static", StaticFiles(directory=static_dir), name="static")

# Routers
app.include_router(api_router)
app.include_router(views_router)


# ── Sample database initialisation ─────────────────────────────────────


def _create_sample_database() -> None:
    """Create and populate the sample target database with realistic data."""
    os.makedirs(os.path.dirname(config.SAMPLE_DB_PATH), exist_ok=True)

    if os.path.exists(config.SAMPLE_DB_PATH):
        conn = sqlite3.connect(config.SAMPLE_DB_PATH)
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table'")
        if cursor.fetchone()[0] > 0:
            conn.close()
            logger.info("Sample database already exists, skipping init.")
            return
        conn.close()

    logger.info("Creating sample target database at %s", config.SAMPLE_DB_PATH)
    conn = sqlite3.connect(config.SAMPLE_DB_PATH)
    cursor = conn.cursor()

    # Load and execute the SQL seed script
    seed_path = os.path.join(
        os.path.dirname(__file__), "seed_data", "sample_db.sql"
    )
    if os.path.exists(seed_path):
        with open(seed_path, "r", encoding="utf-8") as fh:
            cursor.executescript(fh.read())
        logger.info("Sample database seeded from %s", seed_path)
    else:
        logger.warning("Seed SQL file not found at %s, creating minimal schema.", seed_path)
        cursor.executescript(_minimal_seed_sql())

    conn.commit()
    conn.close()


def _minimal_seed_sql() -> str:
    """Fallback minimal seed SQL if the seed file is missing."""
    return """
    CREATE TABLE IF NOT EXISTS customers (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        first_name TEXT NOT NULL,
        last_name TEXT NOT NULL,
        email TEXT UNIQUE,
        city TEXT,
        state TEXT,
        country TEXT DEFAULT 'US',
        created_at TEXT DEFAULT (datetime('now'))
    );
    CREATE TABLE IF NOT EXISTS products (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        category TEXT,
        price REAL NOT NULL DEFAULT 0.0,
        stock_quantity INTEGER DEFAULT 0,
        created_at TEXT DEFAULT (datetime('now'))
    );
    CREATE TABLE IF NOT EXISTS orders (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        customer_id INTEGER REFERENCES customers(id),
        order_date TEXT DEFAULT (datetime('now')),
        status TEXT DEFAULT 'pending',
        total_amount REAL DEFAULT 0.0,
        shipping_address TEXT
    );
    CREATE TABLE IF NOT EXISTS order_items (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        order_id INTEGER REFERENCES orders(id),
        product_id INTEGER REFERENCES products(id),
        quantity INTEGER NOT NULL DEFAULT 1,
        unit_price REAL NOT NULL DEFAULT 0.0
    );
    INSERT INTO customers (first_name, last_name, email, city, state)
    VALUES ('Demo', 'User', 'demo@example.com', 'New York', 'NY');
    INSERT INTO products (name, category, price, stock_quantity)
    VALUES ('Widget A', 'Widgets', 29.99, 100);
    """


def seed_connection_profiles() -> int:
    """Create default connection profiles if the app DB is empty."""
    db = SessionLocal()
    try:
        if db.query(ConnectionProfile).first() is not None:
            return 0

        seed_path = os.path.join(
            os.path.dirname(__file__), "seed_data", "data.json"
        )
        if os.path.exists(seed_path):
            with open(seed_path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
        else:
            data = {
                "connections": [
                    {
                        "name": "Sample E-Commerce DB",
                        "db_type": "sqlite",
                        "host": "localhost",
                        "database_name": "sample_target.db",
                        "description": "Built-in demo database with customers, orders, and products.",
                    }
                ]
            }

        count = 0
        for conn_data in data.get("connections", []):
            profile = ConnectionProfile(
                name=conn_data.get("name", f"Connection {count + 1}"),
                db_type=conn_data.get("db_type", "sqlite"),
                host=conn_data.get("host", "localhost"),
                port=conn_data.get("port"),
                database_name=conn_data.get("database_name"),
                username=conn_data.get("username"),
                description=conn_data.get("description"),
            )
            db.add(profile)
            count += 1

        db.commit()
        logger.info("Seeded %d connection profiles.", count)
        return count

    finally:
        db.close()


# ── Startup event ──────────────────────────────────────────────────────


@app.on_event("startup")
def on_startup() -> None:
    """Initialise databases and seed data on first run."""
    create_tables()
    _create_sample_database()
    seeded = seed_connection_profiles()
    if seeded:
        logger.info("First-run setup complete: %d profiles created.", seeded)
    logger.info(
        "SQLMetrix Lite is ready -- docs at http://0.0.0.0:%d/docs", 8022
    )
