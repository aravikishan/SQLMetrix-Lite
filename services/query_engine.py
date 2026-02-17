"""SQL validation and execution engine.

Validates that queries are safe (SELECT-only, no dangerous keywords,
single statement) and executes them against the sample SQLite database.
"""

import logging
import os
import re
import sqlite3
import time
from typing import Optional

import config

logger = logging.getLogger(__name__)


class QueryValidationError(Exception):
    """Raised when a SQL query fails safety validation."""

    def __init__(self, message: str, violation_type: str = "unknown") -> None:
        super().__init__(message)
        self.violation_type = violation_type


class QueryEngine:
    """Validates and executes SQL queries against the sample database."""

    def __init__(self, db_path: str | None = None) -> None:
        self.db_path = db_path or config.SAMPLE_DB_PATH
        self.max_rows = config.MAX_RESULT_ROWS

    # ── Validation ──────────────────────────────────────────────────

    def validate(self, sql: str) -> dict:
        """Validate a SQL query for safety.

        Returns
        -------
        dict
            ``{"valid": bool, "errors": list[str], "warnings": list[str]}``
        """
        errors: list[str] = []
        warnings: list[str] = []

        if not sql or not sql.strip():
            errors.append("Query is empty.")
            return {"valid": False, "errors": errors, "warnings": warnings}

        normalized = sql.strip().upper()

        # Must start with SELECT
        if not normalized.startswith("SELECT"):
            errors.append(
                "Only SELECT queries are allowed. "
                f"Query starts with: {normalized.split()[0]}"
            )

        # Check for multiple statements
        # Split on semicolons, ignore empty parts
        statements = [
            s.strip() for s in sql.split(";") if s.strip()
        ]
        if len(statements) > 1:
            errors.append(
                "Multiple statements detected. Only a single SELECT is allowed."
            )

        # Check for dangerous keywords
        for kw in config.DANGEROUS_KEYWORDS:
            # Use word boundary matching to avoid false positives
            pattern = r"\b" + re.escape(kw) + r"\b"
            if re.search(pattern, normalized):
                errors.append(f"Dangerous keyword detected: {kw}")

        # Check for comments that might hide dangerous operations
        if "--" in sql or "/*" in sql:
            warnings.append(
                "SQL comments detected. Comments are allowed but reviewed."
            )

        # Check for subquery with write operations
        subquery_pattern = r"\(\s*(?:INSERT|UPDATE|DELETE|DROP|ALTER)"
        if re.search(subquery_pattern, normalized):
            errors.append("Write operations inside subqueries are not allowed.")

        return {
            "valid": len(errors) == 0,
            "errors": errors,
            "warnings": warnings,
        }

    # ── Execution ───────────────────────────────────────────────────

    def execute(self, sql: str) -> dict:
        """Execute a validated SQL query against the sample database.

        Parameters
        ----------
        sql : str
            A validated SELECT query.

        Returns
        -------
        dict
            ``{"columns": list[str], "rows": list[list], "row_count": int,
               "execution_time_ms": float, "truncated": bool}``

        Raises
        ------
        QueryValidationError
            If the query fails safety checks.
        RuntimeError
            If execution fails for a database-level reason.
        """
        validation = self.validate(sql)
        if not validation["valid"]:
            raise QueryValidationError(
                "; ".join(validation["errors"]),
                violation_type="validation",
            )

        if not os.path.exists(self.db_path):
            raise RuntimeError(
                f"Sample database not found at {self.db_path}. "
                "Run the application startup to initialise it."
            )

        start = time.time()
        try:
            conn = sqlite3.connect(self.db_path)
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()

            # Add LIMIT if not already present
            normalized = sql.strip().upper()
            if "LIMIT" not in normalized:
                exec_sql = f"{sql.rstrip(';')} LIMIT {self.max_rows}"
            else:
                exec_sql = sql

            cursor.execute(exec_sql)
            rows_raw = cursor.fetchall()
            columns = (
                [desc[0] for desc in cursor.description]
                if cursor.description
                else []
            )
            rows = [list(row) for row in rows_raw]
            elapsed_ms = (time.time() - start) * 1000

            truncated = len(rows) >= self.max_rows

            conn.close()

            return {
                "columns": columns,
                "rows": rows,
                "row_count": len(rows),
                "execution_time_ms": round(elapsed_ms, 2),
                "truncated": truncated,
            }

        except sqlite3.Error as exc:
            elapsed_ms = (time.time() - start) * 1000
            logger.error("SQL execution error: %s | Query: %s", exc, sql)
            raise RuntimeError(f"Database error: {exc}") from exc

    # ── Schema introspection ────────────────────────────────────────

    def introspect_schema(self) -> list[dict]:
        """Read schema information from the sample SQLite database.

        Returns a list of dicts with keys: table_name, column_name,
        column_type, is_primary_key, is_nullable, ordinal_position.
        """
        if not os.path.exists(self.db_path):
            return []

        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()

        # Get all user tables
        cursor.execute(
            "SELECT name FROM sqlite_master "
            "WHERE type='table' AND name NOT LIKE 'sqlite_%' "
            "ORDER BY name"
        )
        tables = [row[0] for row in cursor.fetchall()]

        schema: list[dict] = []
        for table in tables:
            cursor.execute(f"PRAGMA table_info('{table}')")
            for col in cursor.fetchall():
                # col: (cid, name, type, notnull, dflt_value, pk)
                schema.append(
                    {
                        "table_name": table,
                        "column_name": col[1],
                        "column_type": col[2] or "TEXT",
                        "is_primary_key": bool(col[5]),
                        "is_nullable": not bool(col[3]),
                        "ordinal_position": col[0],
                    }
                )

        conn.close()
        return schema

    def get_table_names(self) -> list[str]:
        """Return a list of table names in the sample database."""
        if not os.path.exists(self.db_path):
            return []
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        cursor.execute(
            "SELECT name FROM sqlite_master "
            "WHERE type='table' AND name NOT LIKE 'sqlite_%' "
            "ORDER BY name"
        )
        tables = [row[0] for row in cursor.fetchall()]
        conn.close()
        return tables

    def get_table_row_counts(self) -> dict[str, int]:
        """Return row counts for every table in the sample database."""
        if not os.path.exists(self.db_path):
            return {}
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        tables = self.get_table_names()
        counts: dict[str, int] = {}
        for table in tables:
            cursor.execute(f"SELECT COUNT(*) FROM [{table}]")
            counts[table] = cursor.fetchone()[0]
        conn.close()
        return counts
