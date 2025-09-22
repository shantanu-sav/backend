import pytest
import os
from fastapi.testclient import TestClient


@pytest.fixture
def test_client():
    """Get TestClient for testing."""
    from app.main import app

    return TestClient(app)


@pytest.fixture
def admin_credentials():
    """Provide admin credentials for testing."""
    return {
        "username": os.getenv("ADMIN_USERNAME", "admin"),
        "password": os.getenv("ADMIN_PASSWORD", "password123"),
    }


@pytest.fixture
def valid_token(admin_credentials, test_client):
    """Create a valid token for testing."""
    response = test_client.post("/auth/create_token", json=admin_credentials)
    return response.json()["access_token"]


@pytest.fixture
def auth_headers(valid_token):
    """Create authorization headers with valid token."""
    return {"Authorization": f"Bearer {valid_token}"}


class TestAuthentication:
    """Test suite for authentication functionality."""

    def test_health_endpoint_no_token(self, test_client):
        """Test that health endpoint works without token (excluded from JWT)."""
        response = test_client.get("/health")
        assert response.status_code == 200
        assert response.json()["status"] == "healthy"

    def test_create_token_success(self, admin_credentials, test_client):
        """Test successful token creation."""
        response = test_client.post("/auth/create_token", json=admin_credentials)
        assert response.status_code == 200
        data = response.json()
        assert "access_token" in data
        assert data["token_type"] == "bearer"
        assert "expires_in" in data

    def test_create_token_invalid_credentials(self, test_client):
        """Test token creation with invalid credentials."""
        response = test_client.post(
            "/auth/create_token", json={"username": "wrong", "password": "wrong"}
        )
        assert response.status_code == 401
        assert response.json()["detail"] == "Invalid username or password"

    def test_protected_endpoint_without_token(self, test_client):
        """Test that protected endpoints require JWT token."""
        response = test_client.post("/vibe/generate", json={"prompt": "test"})
        assert response.status_code == 401
        assert response.json()["detail"] == "Missing Bearer Token"

    def test_protected_endpoint_with_invalid_token(self, test_client):
        """Test that invalid JWT token is rejected."""
        headers = {"Authorization": "Bearer invalid-token"}
        response = test_client.post(
            "/vibe/generate", json={"prompt": "test"}, headers=headers
        )
        assert response.status_code == 401
        assert response.json()["detail"] == "Invalid Bearer Token"

    def test_protected_endpoint_with_valid_token(self, test_client, auth_headers):
        """Test that valid JWT token allows access."""
        response = test_client.post(
            "/vibe/generate", json={"prompt": "test"}, headers=auth_headers
        )
        # Note: This might return 500 if models aren't configured,
        # but it should not be 401
        assert response.status_code != 401

    def test_docs_endpoint_no_token(self, test_client):
        """Test that docs endpoint is excluded from token requirement."""
        response = test_client.get("/docs")
        assert response.status_code == 200

    @pytest.mark.parametrize("endpoint", ["/vibe/generate", "/vibe/models"])
    def test_multiple_protected_endpoints_require_auth(self, test_client, endpoint):
        """Test multiple protected endpoints require authentication."""
        response = (
            test_client.get(endpoint)
            if endpoint == "/vibe/models"
            else test_client.post(endpoint, json={"prompt": "test"})
        )
        assert response.status_code == 401

    def test_token_verification_endpoint(self, test_client, auth_headers):
        """Test token verification endpoint."""
        response = test_client.post("/auth/verify", headers=auth_headers)
        assert response.status_code == 200
        data = response.json()
        assert data["valid"] is True
        assert data["username"] == "admin"
