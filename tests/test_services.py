"""Service-layer tests for SQLMetrix Lite.

All Cloudflare API calls are mocked -- no real API requests are made.
"""

from unittest.mock import patch, MagicMock

from services.llm_client import (
    CloudflareLLMClient,
    LocalFallbackGenerator,
    RateLimitError,
    CloudflareAPIError,
)
from services.sql_generator import SQLGenerator
from services.query_engine import QueryEngine, QueryValidationError

import config


# ── LocalFallbackGenerator tests ────────────────────────────────────────


class TestLocalFallbackGenerator:
    def test_top_customers_pattern(self):
        gen = LocalFallbackGenerator()
        result = gen.generate("Show top 5 customers by total order value")
        assert result is not None
        assert "customers" in result.lower()
        assert "LIMIT 5" in result

    def test_total_orders_pattern(self):
        gen = LocalFallbackGenerator()
        result = gen.generate("total number of orders")
        assert "COUNT" in result.upper()

    def test_unknown_pattern_with_table(self):
        gen = LocalFallbackGenerator()
        result = gen.generate("something about the products table")
        assert "products" in result.lower()

    def test_completely_unknown_returns_fallback(self):
        gen = LocalFallbackGenerator()
        result = gen.generate("xyz completely unknown gibberish")
        assert result is not None
        assert "SELECT" in result.upper()


# ── CloudflareLLMClient tests ──────────────────────────────────────────


class TestCloudflareLLMClient:
    @patch("services.llm_client.requests.post")
    def test_successful_generation(self, mock_post):
        """Successful API call returns cloudflare source."""
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "result": {"response": "SELECT * FROM customers"}
        }
        mock_post.return_value = mock_resp

        client = CloudflareLLMClient()
        result = client.generate("Show all customers")

        assert result["source"] == "cloudflare"
        assert "customers" in result["text"].lower()
        assert result["error"] is None

    @patch("services.llm_client.requests.post")
    def test_rate_limit_rotates_account(self, mock_post):
        """429 on first account triggers rotation to second."""
        rate_limit_resp = MagicMock()
        rate_limit_resp.status_code = 429

        success_resp = MagicMock()
        success_resp.status_code = 200
        success_resp.json.return_value = {
            "result": {"response": "SELECT 1"}
        }

        mock_post.side_effect = [rate_limit_resp, success_resp]

        client = CloudflareLLMClient()
        result = client.generate("test query")

        assert result["source"] == "cloudflare"
        assert mock_post.call_count == 2

    @patch("services.llm_client.requests.post")
    def test_all_accounts_fail_uses_fallback(self, mock_post):
        """When all 3 accounts fail, local fallback is used."""
        error_resp = MagicMock()
        error_resp.status_code = 500
        error_resp.text = "Internal Server Error"

        mock_post.return_value = error_resp

        client = CloudflareLLMClient()
        result = client.generate("Show all customers")

        assert result["source"] == "local_fallback"
        assert result["error"] is not None
        assert mock_post.call_count == 3

    @patch("services.llm_client.requests.post")
    def test_request_exception_rotates(self, mock_post):
        """Network error triggers rotation."""
        import requests as req_lib

        mock_post.side_effect = [
            req_lib.ConnectionError("timeout"),
            MagicMock(
                status_code=200,
                json=MagicMock(return_value={
                    "result": {"response": "SELECT 1"}
                }),
            ),
        ]

        client = CloudflareLLMClient()
        result = client.generate("test")
        # Should rotate and try the next account
        assert mock_post.call_count >= 2


# ── SQLGenerator tests ─────────────────────────────────────────────────


class TestSQLGenerator:
    @patch("services.llm_client.requests.post")
    def test_generate_with_schema(self, mock_post):
        """SQLGenerator builds prompt with schema and calls LLM."""
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "result": {"response": "SELECT COUNT(*) FROM customers"}
        }
        mock_post.return_value = mock_resp

        gen = SQLGenerator()
        schema = [
            {"table_name": "customers", "column_name": "id",
             "column_type": "INTEGER", "is_primary_key": True,
             "ordinal_position": 0},
            {"table_name": "customers", "column_name": "name",
             "column_type": "TEXT", "is_primary_key": False,
             "ordinal_position": 1},
        ]
        result = gen.generate("How many customers?", schema)
        assert "SELECT" in result["sql"].upper()
        assert result["generation_time_ms"] > 0

    def test_clean_sql_removes_fences(self):
        """_clean_sql strips markdown code fences."""
        gen = SQLGenerator()
        raw = "```sql\nSELECT * FROM foo;\n```"
        clean = gen._clean_sql(raw)
        assert "```" not in clean
        assert "SELECT" in clean


# ── QueryEngine tests ──────────────────────────────────────────────────


class TestQueryEngine:
    def test_validate_safe_select(self):
        engine = QueryEngine()
        result = engine.validate("SELECT * FROM customers")
        assert result["valid"] is True

    def test_validate_rejects_drop(self):
        engine = QueryEngine()
        result = engine.validate("DROP TABLE customers")
        assert result["valid"] is False
        assert any("DROP" in e for e in result["errors"])

    def test_validate_rejects_delete(self):
        engine = QueryEngine()
        result = engine.validate("DELETE FROM customers WHERE id=1")
        assert result["valid"] is False

    def test_validate_rejects_multiple_statements(self):
        engine = QueryEngine()
        result = engine.validate("SELECT 1; SELECT 2")
        assert result["valid"] is False

    def test_validate_empty_query(self):
        engine = QueryEngine()
        result = engine.validate("")
        assert result["valid"] is False

    def test_execute_select(self):
        engine = QueryEngine()
        result = engine.execute("SELECT * FROM customers")
        assert result["row_count"] >= 1
        assert "first_name" in result["columns"]

    def test_execute_with_limit(self):
        engine = QueryEngine()
        result = engine.execute("SELECT * FROM customers LIMIT 1")
        assert result["row_count"] == 1

    def test_introspect_schema(self):
        engine = QueryEngine()
        schema = engine.introspect_schema()
        assert len(schema) > 0
        tables = set(c["table_name"] for c in schema)
        assert "customers" in tables
        assert "orders" in tables

    def test_get_table_names(self):
        engine = QueryEngine()
        tables = engine.get_table_names()
        assert "customers" in tables
        assert "products" in tables

    def test_get_table_row_counts(self):
        engine = QueryEngine()
        counts = engine.get_table_row_counts()
        assert counts["customers"] >= 1
