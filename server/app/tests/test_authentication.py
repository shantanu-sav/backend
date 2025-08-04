import pytest
from fastapi.testclient import TestClient
from ..main import app
from ..core.config import settings

client = TestClient(app)


def test_health_endpoint_no_api_key():
    """Test that health endpoint works without API key."""
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "healthy"


def test_protected_endpoint_without_api_key():
    """Test that protected endpoints require API key."""
    response = client.get("/api/generate")  # Updated endpoint
    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid API Key"


def test_protected_endpoint_with_invalid_api_key():
    """Test that invalid API key is rejected."""
    headers = {"x-api-key": "invalid-key"}
    response = client.get("/api/generate", headers=headers)  # Updated endpoint
    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid API Key"


def test_protected_endpoint_with_valid_api_key():
    """Test that valid API key allows access."""
    headers = {"x-api-key": settings.api_key}
    response = client.get("/api/generate", headers=headers)  # Updated endpoint
    assert response.status_code == 200


def test_docs_endpoint_no_api_key():
    """Test that docs endpoint is excluded from API key requirement."""
    response = client.get("/docs")
    assert response.status_code == 200
