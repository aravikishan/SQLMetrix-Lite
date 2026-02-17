"""NL-to-SQL generation service.

Builds a context-rich prompt that includes the target database schema,
sends it to the Cloudflare LLM client, and post-processes the response
to extract a clean SQL query.
"""

import logging
import re
import time
from typing import Optional

from services.llm_client import CloudflareLLMClient

logger = logging.getLogger(__name__)


class SQLGenerator:
    """Converts natural-language questions into SQL queries."""

    def __init__(self, llm_client: CloudflareLLMClient | None = None) -> None:
        self.llm = llm_client or CloudflareLLMClient()

    def generate(
        self,
        nl_query: str,
        schema_info: list[dict],
        dialect: str = "sqlite",
    ) -> dict:
        """Generate SQL from a natural-language question.

        Parameters
        ----------
        nl_query : str
            The user's question in plain English.
        schema_info : list[dict]
            Schema rows, each with keys ``table_name``, ``column_name``,
            ``column_type``, ``is_primary_key``.
        dialect : str
            SQL dialect hint (default ``"sqlite"``).

        Returns
        -------
        dict
            ``{"sql": str, "source": str, "generation_time_ms": float,
               "error": str|None}``
        """
        prompt = self._build_prompt(nl_query, schema_info, dialect)

        start = time.time()
        result = self.llm.generate(prompt)
        elapsed_ms = (time.time() - start) * 1000

        raw_sql = result.get("text", "")
        clean_sql = self._clean_sql(raw_sql)

        return {
            "sql": clean_sql,
            "source": result.get("source", "unknown"),
            "generation_time_ms": round(elapsed_ms, 2),
            "error": result.get("error"),
        }

    # ── prompt construction ─────────────────────────────────────────

    @staticmethod
    def _build_prompt(
        nl_query: str, schema_info: list[dict], dialect: str
    ) -> str:
        """Build a detailed prompt with schema context."""
        # Group columns by table
        tables: dict[str, list[dict]] = {}
        for col in schema_info:
            tname = col.get("table_name", "unknown")
            tables.setdefault(tname, []).append(col)

        schema_lines: list[str] = []
        for table, cols in sorted(tables.items()):
            col_defs = []
            for c in sorted(cols, key=lambda x: x.get("ordinal_position", 0)):
                pk = " PRIMARY KEY" if c.get("is_primary_key") else ""
                col_defs.append(
                    f"  {c['column_name']} {c.get('column_type', 'TEXT')}{pk}"
                )
            schema_lines.append(
                f"CREATE TABLE {table} (\n"
                + ",\n".join(col_defs)
                + "\n);"
            )

        schema_block = "\n\n".join(schema_lines)

        return (
            f"Database dialect: {dialect}\n\n"
            f"Schema:\n{schema_block}\n\n"
            f"Question: {nl_query}\n\n"
            "Write a single SELECT query that answers the question. "
            "Return ONLY the SQL, no explanation."
        )

    # ── post-processing ─────────────────────────────────────────────

    @staticmethod
    def _clean_sql(raw: str) -> str:
        """Extract a clean SQL statement from the LLM response."""
        if not raw:
            return ""

        # Remove markdown code fences
        raw = re.sub(r"```sql\s*", "", raw, flags=re.IGNORECASE)
        raw = re.sub(r"```\s*", "", raw)

        # Take only the first statement (up to first semicolon)
        parts = raw.strip().split(";")
        sql = parts[0].strip()

        # Remove leading/trailing quotes
        sql = sql.strip("'\"\'")

        # Ensure it ends without a trailing semicolon (we add our own)
        sql = sql.rstrip(";").strip()

        return sql
