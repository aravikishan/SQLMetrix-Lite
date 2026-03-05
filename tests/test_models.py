"""Model and schema tests for SQLMetrix Lite."""

import datetime

from models.schemas import (
    ConnectionProfile,
    SchemaSnapshot,
    SavedQuery,
    QueryExecution,
    AuditLog,
)


def test_connection_profile_creation(db_session):
    """ConnectionProfile can be created and queried."""
    profile = ConnectionProfile(
        name="Test PG",
        db_type="postgresql",
        host="pg.example.com",
        port=5432,
        database_name="testdb",
        username="admin",
        description="Test PostgreSQL",
    )
    db_session.add(profile)
    db_session.commit()
    db_session.refresh(profile)

    assert profile.id is not None
    assert profile.name == "Test PG"
    assert profile.is_active is True

    d = profile.to_dict()
    assert d["db_type"] == "postgresql"
    assert d["port"] == 5432


def test_saved_query_creation(db_session):
    """SavedQuery stores NL + SQL pairs."""
    conn = ConnectionProfile(name="Q Test", db_type="sqlite")
    db_session.add(conn)
    db_session.commit()

    query = SavedQuery(
        connection_id=conn.id,
        natural_language="Show all customers",
        generated_sql="SELECT * FROM customers",
        llm_model="cloudflare",
        generation_time_ms=150.5,
    )
    db_session.add(query)
    db_session.commit()
    db_session.refresh(query)

    assert query.id is not None
    assert "customers" in query.generated_sql
    d = query.to_dict()
    assert d["generation_time_ms"] == 150.5


def test_query_execution_creation(db_session):
    """QueryExecution records execution results."""
    conn = ConnectionProfile(name="Exec Test", db_type="sqlite")
    db_session.add(conn)
    db_session.commit()

    execution = QueryExecution(
        connection_id=conn.id,
        sql_query="SELECT COUNT(*) FROM orders",
        status="success",
        row_count=1,
        execution_time_ms=5.2,
        columns=["count"],
        results=[[200]],
    )
    db_session.add(execution)
    db_session.commit()

    d = execution.to_dict()
    assert d["status"] == "success"
    assert d["row_count"] == 1
    assert d["results"] == [[200]]


def test_audit_log_creation(db_session):
    """AuditLog entries can be created."""
    log = AuditLog(
        action="test_action",
        entity_type="connection",
        entity_id=1,
        details={"key": "value"},
    )
    db_session.add(log)
    db_session.commit()

    d = log.to_dict()
    assert d["action"] == "test_action"
    assert d["details"]["key"] == "value"


def test_schema_snapshot_creation(db_session):
    """SchemaSnapshot stores column metadata."""
    conn = ConnectionProfile(name="Schema Test", db_type="sqlite")
    db_session.add(conn)
    db_session.commit()

    snap = SchemaSnapshot(
        connection_id=conn.id,
        table_name="customers",
        column_name="email",
        column_type="TEXT",
        is_primary_key=False,
        is_nullable=True,
        ordinal_position=3,
    )
    db_session.add(snap)
    db_session.commit()

    d = snap.to_dict()
    assert d["table_name"] == "customers"
    assert d["column_name"] == "email"
