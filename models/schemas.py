"""SQLAlchemy ORM models for SQLMetrix Lite.

Tables
------
- ConnectionProfile  -- target database connection metadata
- SchemaSnapshot     -- cached schema introspection results
- SavedQuery         -- user-saved NL+SQL pairs
- QueryExecution     -- execution history with results
- AuditLog           -- audit trail for all operations
"""

import datetime

from sqlalchemy import (
    Column, Integer, String, Text, DateTime, Float, Boolean,
    ForeignKey, JSON,
)
from sqlalchemy.orm import relationship

from models.database import Base


class ConnectionProfile(Base):
    """Target database connection metadata.

    For the demo, every profile actually uses the built-in sample SQLite DB,
    but the metadata (host, port, db name) is stored as-if it were a real
    remote database.
    """

    __tablename__ = "connection_profiles"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(120), nullable=False, unique=True)
    db_type = Column(String(50), nullable=False, default="sqlite")
    host = Column(String(255), nullable=True, default="localhost")
    port = Column(Integer, nullable=True)
    database_name = Column(String(255), nullable=True)
    username = Column(String(120), nullable=True)
    description = Column(Text, nullable=True)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)
    updated_at = Column(
        DateTime,
        default=datetime.datetime.utcnow,
        onupdate=datetime.datetime.utcnow,
    )

    # Relationships
    snapshots = relationship(
        "SchemaSnapshot", back_populates="connection", cascade="all, delete-orphan"
    )
    queries = relationship(
        "SavedQuery", back_populates="connection", cascade="all, delete-orphan"
    )
    executions = relationship(
        "QueryExecution", back_populates="connection", cascade="all, delete-orphan"
    )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "db_type": self.db_type,
            "host": self.host,
            "port": self.port,
            "database_name": self.database_name,
            "username": self.username,
            "description": self.description,
            "is_active": self.is_active,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class SchemaSnapshot(Base):
    """Cached schema introspection result for a connection profile."""

    __tablename__ = "schema_snapshots"

    id = Column(Integer, primary_key=True, autoincrement=True)
    connection_id = Column(
        Integer, ForeignKey("connection_profiles.id"), nullable=False
    )
    table_name = Column(String(255), nullable=False)
    column_name = Column(String(255), nullable=False)
    column_type = Column(String(100), nullable=False)
    is_primary_key = Column(Boolean, default=False)
    is_nullable = Column(Boolean, default=True)
    ordinal_position = Column(Integer, default=0)
    captured_at = Column(DateTime, default=datetime.datetime.utcnow)

    connection = relationship("ConnectionProfile", back_populates="snapshots")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "connection_id": self.connection_id,
            "table_name": self.table_name,
            "column_name": self.column_name,
            "column_type": self.column_type,
            "is_primary_key": self.is_primary_key,
            "is_nullable": self.is_nullable,
            "ordinal_position": self.ordinal_position,
            "captured_at": (
                self.captured_at.isoformat() if self.captured_at else None
            ),
        }


class SavedQuery(Base):
    """A user-saved NL question + generated SQL pair."""

    __tablename__ = "saved_queries"

    id = Column(Integer, primary_key=True, autoincrement=True)
    connection_id = Column(
        Integer, ForeignKey("connection_profiles.id"), nullable=False
    )
    natural_language = Column(Text, nullable=False)
    generated_sql = Column(Text, nullable=False)
    title = Column(String(255), nullable=True)
    notes = Column(Text, nullable=True)
    is_favorite = Column(Boolean, default=False)
    llm_model = Column(String(100), nullable=True)
    generation_time_ms = Column(Float, nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)

    connection = relationship("ConnectionProfile", back_populates="queries")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "connection_id": self.connection_id,
            "natural_language": self.natural_language,
            "generated_sql": self.generated_sql,
            "title": self.title,
            "notes": self.notes,
            "is_favorite": self.is_favorite,
            "llm_model": self.llm_model,
            "generation_time_ms": self.generation_time_ms,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class QueryExecution(Base):
    """Record of a SQL query execution against the sample DB."""

    __tablename__ = "query_executions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    connection_id = Column(
        Integer, ForeignKey("connection_profiles.id"), nullable=False
    )
    sql_query = Column(Text, nullable=False)
    natural_language = Column(Text, nullable=True)
    status = Column(String(20), nullable=False, default="pending")
    row_count = Column(Integer, nullable=True)
    execution_time_ms = Column(Float, nullable=True)
    columns = Column(JSON, nullable=True)
    results = Column(JSON, nullable=True)
    error_message = Column(Text, nullable=True)
    executed_at = Column(DateTime, default=datetime.datetime.utcnow)

    connection = relationship("ConnectionProfile", back_populates="executions")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "connection_id": self.connection_id,
            "sql_query": self.sql_query,
            "natural_language": self.natural_language,
            "status": self.status,
            "row_count": self.row_count,
            "execution_time_ms": self.execution_time_ms,
            "columns": self.columns,
            "results": self.results,
            "error_message": self.error_message,
            "executed_at": (
                self.executed_at.isoformat() if self.executed_at else None
            ),
        }


class AuditLog(Base):
    """Audit trail entry for tracking all operations."""

    __tablename__ = "audit_logs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    action = Column(String(50), nullable=False)
    entity_type = Column(String(50), nullable=True)
    entity_id = Column(Integer, nullable=True)
    details = Column(JSON, nullable=True)
    ip_address = Column(String(45), nullable=True)
    user_agent = Column(String(255), nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "action": self.action,
            "entity_type": self.entity_type,
            "entity_id": self.entity_id,
            "details": self.details,
            "ip_address": self.ip_address,
            "user_agent": self.user_agent,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
