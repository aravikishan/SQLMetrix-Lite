"""Cloudflare Workers AI client with multi-account rotation.

Rotates across three Cloudflare accounts to avoid per-account rate limits.
Falls back to a simple local keyword-based SQL generator when all
remote accounts are exhausted or unreachable.

Usage
-----
    client = CloudflareLLMClient()
    response_text = client.generate(prompt_text)
"""

import logging
import re
import time
from typing import Optional

import requests

import config

logger = logging.getLogger(__name__)


# ── Local fallback generator ────────────────────────────────────────────


class LocalFallbackGenerator:
    """Extremely simple keyword-matching SQL generator used when all
    Cloudflare accounts are rate-limited or unreachable.

    This is NOT a real NL-to-SQL engine; it handles only a handful of
    common patterns so the demo remains functional offline.
    """

    PATTERNS: list[tuple[str, str]] = [
        # (regex pattern on NL input, SQL template)
        (
            r"(?i)top\s+(\d+)\s+customers?\s+by\s+.*order\s+value",
            "SELECT c.id, c.first_name, c.last_name, "
            "SUM(oi.quantity * oi.unit_price) AS total_value "
            "FROM customers c "
            "JOIN orders o ON o.customer_id = c.id "
            "JOIN order_items oi ON oi.order_id = o.id "
            "GROUP BY c.id, c.first_name, c.last_name "
            "ORDER BY total_value DESC LIMIT {0}",
        ),
        (
            r"(?i)total\s+(?:number\s+of\s+)?orders",
            "SELECT COUNT(*) AS total_orders FROM orders",
        ),
        (
            r"(?i)all\s+products",
            "SELECT * FROM products ORDER BY name",
        ),
        (
            r"(?i)all\s+customers",
            "SELECT * FROM customers ORDER BY last_name, first_name",
        ),
        (
            r"(?i)average\s+order\s+(?:value|amount|total)",
            "SELECT AVG(total_amount) AS avg_order_value FROM orders",
        ),
        (
            r"(?i)(?:revenue|sales)\s+by\s+(?:product|category)",
            "SELECT p.name AS product, p.category, "
            "SUM(oi.quantity * oi.unit_price) AS revenue "
            "FROM products p "
            "JOIN order_items oi ON oi.product_id = p.id "
            "GROUP BY p.name, p.category "
            "ORDER BY revenue DESC",
        ),
        (
            r"(?i)orders?\s+(?:from|in|for)\s+(?:last|past)\s+(\d+)\s+days?",
            "SELECT * FROM orders "
            "WHERE order_date >= date('now', '-{0} days') "
            "ORDER BY order_date DESC",
        ),
        (
            r"(?i)(?:most|best)\s+(?:popular|selling|sold)\s+products?",
            "SELECT p.name, SUM(oi.quantity) AS total_sold "
            "FROM products p "
            "JOIN order_items oi ON oi.product_id = p.id "
            "GROUP BY p.name "
            "ORDER BY total_sold DESC LIMIT 10",
        ),
        (
            r"(?i)customers?\s+(?:who|that)\s+(?:have\s+)?(?:not\s+)?ordered",
            "SELECT c.* FROM customers c "
            "WHERE c.id NOT IN (SELECT DISTINCT customer_id FROM orders)",
        ),
        (
            r"(?i)count\s+(?:of\s+)?customers",
            "SELECT COUNT(*) AS customer_count FROM customers",
        ),
    ]

    def generate(self, nl_query: str) -> Optional[str]:
        """Attempt to match *nl_query* against known patterns.

        Returns generated SQL string or ``None`` if no pattern matches.
        """
        for pattern, sql_template in self.PATTERNS:
            match = re.search(pattern, nl_query)
            if match:
                groups = match.groups()
                if groups:
                    return sql_template.format(*groups)
                return sql_template
        # Generic fallback -- just SELECT everything from the first
        # table name mentioned
        table_guess = self._guess_table(nl_query)
        if table_guess:
            return f"SELECT * FROM {table_guess} LIMIT 100"
        return "SELECT 1 AS fallback_result"

    @staticmethod
    def _guess_table(text: str) -> Optional[str]:
        known = ["customers", "orders", "products", "order_items"]
        lower = text.lower()
        for t in known:
            if t in lower or t.rstrip("s") in lower:
                return t
        return None


# ── Cloudflare Workers AI client ────────────────────────────────────────


class CloudflareLLMClient:
    """Client that rotates requests across multiple Cloudflare accounts.

    On each call to :meth:`generate`, the client tries accounts in
    round-robin order.  If a 429 (rate-limited) or any request error
    occurs it moves to the next account.  If all accounts fail, the
    built-in :class:`LocalFallbackGenerator` is used.
    """

    BASE_URL = (
        "https://api.cloudflare.com/client/v4/accounts"
        "/{account_id}/ai/run/{model}"
    )

    def __init__(
        self,
        accounts: list[dict] | None = None,
        model: str | None = None,
        timeout: int | None = None,
    ) -> None:
        self.accounts = accounts or config.CLOUDFLARE_ACCOUNTS
        self.model = model or config.CLOUDFLARE_MODEL
        self.timeout = timeout or config.CLOUDFLARE_TIMEOUT
        self._current_index = 0
        self._fallback = LocalFallbackGenerator()

    # ── public API ──────────────────────────────────────────────────

    def generate(self, prompt: str) -> dict:
        """Send *prompt* to Cloudflare Workers AI and return a dict.

        Returns
        -------
        dict
            ``{"text": "...", "source": "cloudflare"|"local_fallback",
               "account_index": int|None, "error": str|None}``
        """
        errors: list[str] = []

        for attempt in range(len(self.accounts)):
            account = self.accounts[self._current_index]
            acct_label = f"account[{self._current_index}]"
            try:
                result_text = self._call_api(account, prompt)
                used_index = self._current_index
                self._rotate()
                return {
                    "text": result_text,
                    "source": "cloudflare",
                    "account_index": used_index,
                    "error": None,
                }
            except RateLimitError as exc:
                logger.warning(
                    "Rate-limited on %s, rotating: %s", acct_label, exc
                )
                errors.append(f"{acct_label}: rate-limited")
                self._rotate()
            except CloudflareAPIError as exc:
                logger.warning(
                    "API error on %s, rotating: %s", acct_label, exc
                )
                errors.append(f"{acct_label}: {exc}")
                self._rotate()

        # All accounts failed -- use local fallback
        logger.info("All Cloudflare accounts exhausted; using local fallback.")
        fallback_sql = self._fallback.generate(prompt)
        return {
            "text": fallback_sql or "SELECT 1",
            "source": "local_fallback",
            "account_index": None,
            "error": "; ".join(errors) if errors else "all accounts failed",
        }

    # ── internals ───────────────────────────────────────────────────

    def _rotate(self) -> None:
        self._current_index = (self._current_index + 1) % len(self.accounts)

    def _call_api(self, account: dict, prompt: str) -> str:
        """Make a single HTTP request to Cloudflare Workers AI."""
        url = self.BASE_URL.format(
            account_id=account["account_id"],
            model=self.model,
        )
        headers = {
            "Authorization": f"Bearer {account['api_token']}",
            "Content-Type": "application/json",
        }
        payload = {
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "You are an expert SQL assistant. Given a natural language "
                        "question and a database schema, generate a single valid "
                        "SQLite SELECT query. Return ONLY the SQL query with no "
                        "explanation, no markdown, no code fences."
                    ),
                },
                {"role": "user", "content": prompt},
            ],
        }

        try:
            resp = requests.post(
                url, json=payload, headers=headers, timeout=self.timeout
            )
        except requests.RequestException as exc:
            raise CloudflareAPIError(f"Request failed: {exc}") from exc

        if resp.status_code == 429:
            raise RateLimitError("429 Too Many Requests")

        if resp.status_code != 200:
            raise CloudflareAPIError(
                f"HTTP {resp.status_code}: {resp.text[:300]}"
            )

        try:
            data = resp.json()
        except ValueError as exc:
            raise CloudflareAPIError(f"Invalid JSON response: {exc}") from exc

        # Cloudflare Workers AI returns {"result": {"response": "..."}}
        result = data.get("result", {})
        if isinstance(result, dict):
            text = result.get("response", "")
        else:
            text = str(result)

        if not text:
            raise CloudflareAPIError("Empty response from Cloudflare AI")

        return text.strip()


# ── Custom exceptions ───────────────────────────────────────────────────


class RateLimitError(Exception):
    """Raised when Cloudflare returns a 429 status."""


class CloudflareAPIError(Exception):
    """Raised for any non-rate-limit Cloudflare API error."""
