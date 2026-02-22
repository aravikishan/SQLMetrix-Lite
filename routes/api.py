"""REST API routes for SQLMetrix Lite.

Endpoints
---------
GET  /api/connections           -- list connection profiles
POST /api/connections           -- create a connection profile
GET  /api/connections/{id}      -- get a single connection profile
DELETE /api/connections/{id}    -- delete a connection profile
GET  /api/schema                -- introspect the sample database schema
GET  /api/schema/tables         -- list table names + row counts
POST /api/queries/generate      -- generate SQL from natural language
POST /api/queries/validate      -- validate a SQL query for safety
POST /api/queries/execute       -- execute a validated SQL query
GET  /api/history               -- query execution history
DELETE /api/history/{id}        -- delete a history entry
GET  /api/health                -- health check
"""

import datetime
import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from models.database import get_db
from models.schemas import (
    ConnectionProfile,
    SchemaSnapshot,
    SavedQuery,
    QueryExecution,
    AuditLog,
)
from services.llm_client import CloudflareLLMClient
from services.sql_generator import SQLGenerator
from services.query_engine import QueryEngine, QueryValidationError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["api"])

# Shared service instances
_llm_client = CloudflareLLMClient()
_sql_generator = SQLGenerator(llm_client=_llm_client)
_query_engine = QueryEngine()


# ── Pydantic request/response models ───────────────────────────────────


class ConnectionCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    db_type: str = Field(default="sqlite", max_length=50)
    host: str = Field(default="localhost", max_length=255)
    port: int | None = None
    database_name: str | None = None
    username: str | None = None
    description: str | None = None


class GenerateRequest(BaseModel):
    natural_language: str = Field(..., min_length=3, max_length=2000)
    connection_id: int = Field(default=1)


class ValidateRequest(BaseModel):
    sql: str = Field(..., min_length=1)


class ExecuteRequest(BaseModel):
    sql: str = Field(..., min_length=1)
    connection_id: int = Field(default=1)
    natural_language: str | None = None


# ── Audit helper ────────────────────────────────────────────────────────


def _audit(
    db: Session,
    action: str,
    entity_type: str | None = None,
    entity_id: int | None = None,
    details: dict | None = None,
    request: Request | None = None,
) -> None:
    ip = None
    ua = None
    if request:
        ip = request.client.host if request.client else None
        ua = request.headers.get("user-agent", "")[:255]
    entry = AuditLog(
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        details=details,
        ip_address=ip,
        user_agent=ua,
    )
    db.add(entry)
    db.commit()


# ── Connection endpoints ───────────────────────────────────────────────


@router.get("/connections")
def list_connections(db: Session = Depends(get_db)):
    """Return all connection profiles."""
    profiles = (
        db.query(ConnectionProfile)
        .order_by(ConnectionProfile.created_at.desc())
        .all()
    )
    return {"connections": [p.to_dict() for p in profiles]}


@router.post("/connections", status_code=201)
def create_connection(
    body: ConnectionCreate,
    request: Request,
    db: Session = Depends(get_db),
):
    """Create a new connection profile."""
    existing = (
        db.query(ConnectionProfile)
        .filter(ConnectionProfile.name == body.name)
        .first()
    )
    if existing:
        raise HTTPException(
            status_code=409,
            detail=f"Connection with name '{body.name}' already exists.",
        )
    profile = ConnectionProfile(
        name=body.name,
        db_type=body.db_type,
        host=body.host,
        port=body.port,
        database_name=body.database_name,
        username=body.username,
        description=body.description,
    )
    db.add(profile)
    db.commit()
    db.refresh(profile)
    _audit(
        db, "create_connection", "connection", profile.id,
        {"name": body.name}, request,
    )
    return {"connection": profile.to_dict()}


@router.get("/connections/{connection_id}")
def get_connection(connection_id: int, db: Session = Depends(get_db)):
    """Return a single connection profile."""
    profile = db.query(ConnectionProfile).get(connection_id)
    if not profile:
        raise HTTPException(status_code=404, detail="Connection not found.")
    return {"connection": profile.to_dict()}


@router.delete("/connections/{connection_id}")
def delete_connection(
    connection_id: int,
    request: Request,
    db: Session = Depends(get_db),
):
    """Delete a connection profile."""
    profile = db.query(ConnectionProfile).get(connection_id)
    if not profile:
        raise HTTPException(status_code=404, detail="Connection not found.")
    db.delete(profile)
    db.commit()
    _audit(
        db, "delete_connection", "connection", connection_id,
        {"name": profile.name}, request,
    )
    return {"deleted": True, "id": connection_id}


# ── Schema endpoints ──────────────────────────────────────────────────


@router.get("/schema")
def get_schema(db: Session = Depends(get_db)):
    """Introspect the sample database and return its schema."""
    schema = _query_engine.introspect_schema()

    # Cache in schema_snapshots if empty
    existing = db.query(SchemaSnapshot).first()
    if not existing and schema:
        default_conn = db.query(ConnectionProfile).first()
        conn_id = default_conn.id if default_conn else 1
        for col in schema:
            snap = SchemaSnapshot(
                connection_id=conn_id,
                table_name=col["table_name"],
                column_name=col["column_name"],
                column_type=col["column_type"],
                is_primary_key=col["is_primary_key"],
                is_nullable=col["is_nullable"],
                ordinal_position=col["ordinal_position"],
            )
            db.add(snap)
        db.commit()

    # Group by table for response
    tables: dict[str, list[dict]] = {}
    for col in schema:
        tables.setdefault(col["table_name"], []).append(col)

    return {"schema": tables, "table_count": len(tables)}


@router.get("/schema/tables")
def list_tables():
    """Return table names with row counts."""
    tables = _query_engine.get_table_names()
    counts = _query_engine.get_table_row_counts()
    return {
        "tables": [
            {"name": t, "row_count": counts.get(t, 0)} for t in tables
        ]
    }


# ── Query generation, validation, execution ────────────────────────────


@router.post("/queries/generate")
def generate_query(
    body: GenerateRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    """Generate SQL from a natural-language question."""
    schema = _query_engine.introspect_schema()
    if not schema:
        raise HTTPException(
            status_code=500,
            detail="Sample database schema not available. Restart the app.",
        )

    result = _sql_generator.generate(
        nl_query=body.natural_language,
        schema_info=schema,
    )

    # Validate the generated SQL
    validation = _query_engine.validate(result["sql"])

    # Save to history
    saved = SavedQuery(
        connection_id=body.connection_id,
        natural_language=body.natural_language,
        generated_sql=result["sql"],
        llm_model=result.get("source", "unknown"),
        generation_time_ms=result.get("generation_time_ms"),
    )
    db.add(saved)
    db.commit()
    db.refresh(saved)

    _audit(
        db, "generate_query", "saved_query", saved.id,
        {"nl": body.natural_language[:200], "source": result.get("source")},
        request,
    )

    return {
        "query": saved.to_dict(),
        "validation": validation,
        "generation": {
            "source": result.get("source"),
            "time_ms": result.get("generation_time_ms"),
            "error": result.get("error"),
        },
    }


@router.post("/queries/validate")
def validate_query(body: ValidateRequest):
    """Validate a SQL query for safety without executing."""
    result = _query_engine.validate(body.sql)
    return {"validation": result}


@router.post("/queries/execute")
def execute_query(
    body: ExecuteRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    """Execute a SQL query against the sample database."""
    # First validate
    validation = _query_engine.validate(body.sql)
    if not validation["valid"]:
        execution = QueryExecution(
            connection_id=body.connection_id,
            sql_query=body.sql,
            natural_language=body.natural_language,
            status="rejected",
            error_message="; ".join(validation["errors"]),
        )
        db.add(execution)
        db.commit()
        raise HTTPException(
            status_code=400,
            detail={
                "message": "Query failed safety validation.",
                "errors": validation["errors"],
            },
        )

    try:
        result = _query_engine.execute(body.sql)
    except (QueryValidationError, RuntimeError) as exc:
        execution = QueryExecution(
            connection_id=body.connection_id,
            sql_query=body.sql,
            natural_language=body.natural_language,
            status="error",
            error_message=str(exc),
        )
        db.add(execution)
        db.commit()
        raise HTTPException(status_code=400, detail=str(exc))

    execution = QueryExecution(
        connection_id=body.connection_id,
        sql_query=body.sql,
        natural_language=body.natural_language,
        status="success",
        row_count=result["row_count"],
        execution_time_ms=result["execution_time_ms"],
        columns=result["columns"],
        results=result["rows"],
    )
    db.add(execution)
    db.commit()
    db.refresh(execution)

    _audit(
        db, "execute_query", "query_execution", execution.id,
        {"rows": result["row_count"], "time_ms": result["execution_time_ms"]},
        request,
    )

    return {
        "execution": execution.to_dict(),
        "truncated": result.get("truncated", False),
    }


# ── History ─────────────────────────────────────────────────────────────


@router.get("/history")
def get_history(
    limit: int = 50,
    offset: int = 0,
    db: Session = Depends(get_db),
):
    """Return query execution history, most recent first."""
    total = db.query(QueryExecution).count()
    executions = (
        db.query(QueryExecution)
        .order_by(QueryExecution.executed_at.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    return {
        "history": [e.to_dict() for e in executions],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.delete("/history/{execution_id}")
def delete_history_entry(
    execution_id: int,
    request: Request,
    db: Session = Depends(get_db),
):
    """Delete a single execution history entry."""
    entry = db.query(QueryExecution).get(execution_id)
    if not entry:
        raise HTTPException(status_code=404, detail="History entry not found.")
    db.delete(entry)
    db.commit()
    _audit(db, "delete_history", "query_execution", execution_id, None, request)
    return {"deleted": True, "id": execution_id}


# ── Health ──────────────────────────────────────────────────────────────


@router.get("/health")
def health_check():
    """Simple health-check endpoint."""
    return {
        "status": "healthy",
        "service": "sqlmetrix-lite",
        "version": "1.0.0",
        "timestamp": datetime.datetime.utcnow().isoformat(),
    }
