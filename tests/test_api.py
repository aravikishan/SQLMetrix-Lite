"""API endpoint tests for SQLMetrix Lite."""

from unittest.mock import patch, MagicMock


def test_health_check(client):
    """GET /api/health returns healthy status."""
    resp = client.get("/api/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "healthy"
    assert data["service"] == "sqlmetrix-lite"


def test_list_connections(client):
    """GET /api/connections returns connection list."""
    resp = client.get("/api/connections")
    assert resp.status_code == 200
    data = resp.json()
    assert "connections" in data
    assert len(data["connections"]) >= 1


def test_create_connection(client):
    """POST /api/connections creates a new profile."""
    resp = client.post("/api/connections", json={
        "name": "New Test Connection",
        "db_type": "postgresql",
        "host": "db.example.com",
        "description": "A test connection",
    })
    assert resp.status_code == 201
    data = resp.json()
    assert data["connection"]["name"] == "New Test Connection"


def test_create_duplicate_connection(client):
    """POST /api/connections rejects duplicate names."""
    resp = client.post("/api/connections", json={
        "name": "Test DB",
        "db_type": "sqlite",
    })
    assert resp.status_code == 409


def test_get_connection(client):
    """GET /api/connections/{id} returns single profile."""
    resp = client.get("/api/connections/1")
    assert resp.status_code == 200
    assert resp.json()["connection"]["name"] == "Test DB"


def test_delete_connection(client):
    """DELETE /api/connections/{id} removes a profile."""
    # Create one to delete
    create_resp = client.post("/api/connections", json={
        "name": "To Delete",
        "db_type": "sqlite",
    })
    cid = create_resp.json()["connection"]["id"]

    resp = client.delete(f"/api/connections/{cid}")
    assert resp.status_code == 200
    assert resp.json()["deleted"] is True


def test_get_schema(client):
    """GET /api/schema returns table schema information."""
    resp = client.get("/api/schema")
    assert resp.status_code == 200
    data = resp.json()
    assert "schema" in data
    assert "customers" in data["schema"]


def test_list_tables(client):
    """GET /api/schema/tables returns table names and counts."""
    resp = client.get("/api/schema/tables")
    assert resp.status_code == 200
    tables = resp.json()["tables"]
    table_names = [t["name"] for t in tables]
    assert "customers" in table_names
    assert "orders" in table_names
    assert "products" in table_names


def test_validate_safe_query(client):
    """POST /api/queries/validate accepts a safe SELECT."""
    resp = client.post("/api/queries/validate", json={
        "sql": "SELECT * FROM customers"
    })
    assert resp.status_code == 200
    assert resp.json()["validation"]["valid"] is True


def test_validate_dangerous_query(client):
    """POST /api/queries/validate rejects DROP statements."""
    resp = client.post("/api/queries/validate", json={
        "sql": "DROP TABLE customers"
    })
    assert resp.status_code == 200
    assert resp.json()["validation"]["valid"] is False


def test_execute_query(client):
    """POST /api/queries/execute runs a SELECT and returns rows."""
    resp = client.post("/api/queries/execute", json={
        "sql": "SELECT * FROM customers",
        "connection_id": 1,
    })
    assert resp.status_code == 200
    data = resp.json()
    assert data["execution"]["status"] == "success"
    assert data["execution"]["row_count"] >= 1


def test_execute_dangerous_query_rejected(client):
    """POST /api/queries/execute rejects dangerous SQL."""
    resp = client.post("/api/queries/execute", json={
        "sql": "DELETE FROM customers WHERE id=1",
        "connection_id": 1,
    })
    assert resp.status_code == 400


@patch("services.llm_client.requests.post")
def test_generate_query_with_mocked_llm(mock_post, client):
    """POST /api/queries/generate calls Cloudflare AI (mocked)."""
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "result": {"response": "SELECT COUNT(*) AS total FROM customers"}
    }
    mock_post.return_value = mock_resp

    resp = client.post("/api/queries/generate", json={
        "natural_language": "How many customers do we have?",
        "connection_id": 1,
    })
    assert resp.status_code == 200
    data = resp.json()
    assert "query" in data
    assert "SELECT" in data["query"]["generated_sql"].upper()


def test_get_history(client):
    """GET /api/history returns execution history."""
    # Execute a query first
    client.post("/api/queries/execute", json={
        "sql": "SELECT * FROM products",
        "connection_id": 1,
    })
    resp = client.get("/api/history")
    assert resp.status_code == 200
    assert len(resp.json()["history"]) >= 1


def test_delete_history_entry(client):
    """DELETE /api/history/{id} removes a history entry."""
    client.post("/api/queries/execute", json={
        "sql": "SELECT 1",
        "connection_id": 1,
    })
    history = client.get("/api/history").json()["history"]
    if history:
        entry_id = history[0]["id"]
        resp = client.delete(f"/api/history/{entry_id}")
        assert resp.status_code == 200
