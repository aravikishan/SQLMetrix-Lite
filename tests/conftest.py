"""Shared test fixtures for SQLMetrix Lite."""

import os
import sqlite3
import sys
import tempfile
from unittest.mock import patch, MagicMock

import pytest

# Ensure project root is importable
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Override config BEFORE importing app
_tmp_dir = tempfile.mkdtemp()

with patch.dict(os.environ, {
    "SQLMETRIX_PORT": "9999",
    "SQLMETRIX_DEBUG": "false",
}):
    import config
    config.DATABASE_PATH = os.path.join(_tmp_dir, "test_app.db")
    config.SQLALCHEMY_DATABASE_URI = f"sqlite:///{config.DATABASE_PATH}"
    config.SAMPLE_DB_PATH = os.path.join(_tmp_dir, "test_sample.db")
    config.TESTING = True


def _create_test_sample_db(path: str) -> None:
    """Create a minimal sample database for tests."""
    conn = sqlite3.connect(path)
    cursor = conn.cursor()
    cursor.executescript("""
        CREATE TABLE customers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            first_name TEXT NOT NULL,
            last_name TEXT NOT NULL,
            email TEXT,
            city TEXT,
            state TEXT,
            country TEXT DEFAULT 'US',
            created_at TEXT DEFAULT (datetime('now'))
        );
        CREATE TABLE products (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            category TEXT,
            price REAL NOT NULL DEFAULT 0.0,
            stock_quantity INTEGER DEFAULT 0,
            created_at TEXT DEFAULT (datetime('now'))
        );
        CREATE TABLE orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_id INTEGER REFERENCES customers(id),
            order_date TEXT DEFAULT (datetime('now')),
            status TEXT DEFAULT 'pending',
            total_amount REAL DEFAULT 0.0,
            shipping_address TEXT
        );
        CREATE TABLE order_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id INTEGER REFERENCES orders(id),
            product_id INTEGER REFERENCES products(id),
            quantity INTEGER NOT NULL DEFAULT 1,
            unit_price REAL NOT NULL DEFAULT 0.0
        );

        INSERT INTO customers (first_name, last_name, email, city, state)
        VALUES ('Alice', 'Smith', 'alice@example.com', 'New York', 'NY');
        INSERT INTO customers (first_name, last_name, email, city, state)
        VALUES ('Bob', 'Jones', 'bob@example.com', 'Los Angeles', 'CA');

        INSERT INTO products (name, category, price, stock_quantity)
        VALUES ('Widget A', 'Widgets', 29.99, 100);
        INSERT INTO products (name, category, price, stock_quantity)
        VALUES ('Gadget B', 'Gadgets', 49.99, 50);

        INSERT INTO orders (customer_id, order_date, status, total_amount)
        VALUES (1, '2024-01-15', 'completed', 59.98);
        INSERT INTO orders (customer_id, order_date, status, total_amount)
        VALUES (2, '2024-01-16', 'completed', 49.99);

        INSERT INTO order_items (order_id, product_id, quantity, unit_price)
        VALUES (1, 1, 2, 29.99);
        INSERT INTO order_items (order_id, product_id, quantity, unit_price)
        VALUES (2, 2, 1, 49.99);
    """)
    conn.commit()
    conn.close()


@pytest.fixture(autouse=True)
def setup_test_dbs(tmp_path):
    """Create fresh test databases for each test."""
    app_db = str(tmp_path / "test_app.db")
    sample_db = str(tmp_path / "test_sample.db")

    config.DATABASE_PATH = app_db
    config.SQLALCHEMY_DATABASE_URI = f"sqlite:///{app_db}"
    config.SAMPLE_DB_PATH = sample_db

    _create_test_sample_db(sample_db)

    # Re-create engine for the app DB
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from models.database import Base
    import models.database as db_mod

    engine = create_engine(
        config.SQLALCHEMY_DATABASE_URI,
        connect_args={"check_same_thread": False},
    )
    db_mod.engine = engine
    db_mod.SessionLocal = sessionmaker(
        autocommit=False, autoflush=False, bind=engine
    )
    Base.metadata.create_all(bind=engine)

    yield

    engine.dispose()


@pytest.fixture
def db_session(setup_test_dbs):
    """Provide a database session for tests."""
    from models.database import SessionLocal
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def client(setup_test_dbs):
    """Provide a FastAPI TestClient with mocked Cloudflare API."""
    from fastapi.testclient import TestClient
    from models.database import get_db, SessionLocal, Base
    import models.database as db_mod

    Base.metadata.create_all(bind=db_mod.engine)

    def override_get_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    from app import app
    app.dependency_overrides[get_db] = override_get_db

    # Seed a default connection profile
    session = SessionLocal()
    from models.schemas import ConnectionProfile
    if not session.query(ConnectionProfile).first():
        session.add(ConnectionProfile(
            name="Test DB",
            db_type="sqlite",
            host="localhost",
            database_name="test_sample.db",
            description="Test database",
        ))
        session.commit()
    session.close()

    with TestClient(app) as tc:
        yield tc

    app.dependency_overrides.clear()


@pytest.fixture
def mock_cloudflare():
    """Mock Cloudflare API responses for LLM tests."""
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {
        "result": {
            "response": "SELECT * FROM customers ORDER BY last_name"
        }
    }
    with patch("requests.post", return_value=mock_response) as mock_post:
        yield mock_post
