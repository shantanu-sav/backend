import pytest
import os
from fastapi.testclient import TestClient
from ..main import app

client = TestClient(app)


def test_health_endpoint_no_token():
    """Test that health endpoint works without token (excluded from JWT)."""
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "healthy"


def test_protected_endpoint_without_token():
    """Test that protected endpoints require JWT token."""
    response = client.get("/api/generate")
    assert response.status_code == 401
    assert response.json()["detail"] == "Missing Bearer Token"


def test_protected_endpoint_with_invalid_token():
    """Test that invalid JWT token is rejected."""
    headers = {"Authorization": "Bearer invalid-token"}
    response = client.get("/api/generate", headers=headers)
    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid Bearer Token"


def test_protected_endpoint_with_valid_token():
    """Test that valid JWT token allows access."""
    # First get a token
    login_response = client.post(
        "/auth/create_token", json={"username": os.getenv("ADMIN_USERNAME"), "password": os.getenv("ADMIN_PASSWORD")}
    )
    assert login_response.status_code == 200
    token = login_response.json()["access_token"]

    # Test protected endpoint with token
    headers = {"Authorization": f"Bearer {token}"}
    response = client.get("/api/generate", headers=headers)
    assert response.status_code == 200


def test_docs_endpoint_no_token():
    """Test that docs endpoint is excluded from token requirement."""
    response = client.get("/docs")
    assert response.status_code == 200


def test_create_token_endpoint():
    """Test create token endpoint returns valid token."""
    response = client.post(
        "/auth/create_token", json={"username": os.getenv("ADMIN_USERNAME"), "password": os.getenv("ADMIN_PASSWORD")}
    )
    assert response.status_code == 200
    data = response.json()
    assert "access_token" in data
    assert data["token_type"] == "bearer"
def test_create_token_endpoint():
    """Test create token endpoint returns valid token."""
    response = client.post(
        "/auth/create_token", json={"username": os.getenv("ADMIN_USERNAME"), "password": os.getenv("ADMIN_PASSWORD")}
    )
    assert response.status_code == 200
    data = response.json()
    assert "access_token" in data
    assert data["token_type"] == "bearer"
    data = response.json()
    assert "access_token" in data
    assert data["token_type"] == "bearer"
