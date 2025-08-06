import pytest
import os
from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)


@pytest.fixture
def admin_credentials():
    """Provide admin credentials for testing."""
    return {
        "username": os.getenv("ADMIN_USERNAME", "admin"),
        "password": os.getenv("ADMIN_PASSWORD", "password123")
    }


@pytest.fixture
def valid_token(admin_credentials):
    """Create a valid token for testing."""
    response = client.post("/auth/create_token", json=admin_credentials)
    return response.json()["access_token"]


@pytest.fixture
def auth_headers(valid_token):
    """Create authorization headers with valid token."""
    return {"Authorization": f"Bearer {valid_token}"}


class TestGenerateAPI:
    """Test suite for generate API functionality."""

    def test_generate_endpoint_without_token(self):
        """Test that generate endpoint requires authentication."""
        request_data = {
            "prompt": "Create a simple HTML website for a bakery",
            "model": "gemini",
            "use_fallback": True
        }
        response = client.post("/api/generate", json=request_data)
        assert response.status_code == 401
        assert response.json()["detail"] == "Missing Bearer Token"

    def test_generate_endpoint_with_valid_token(self, auth_headers):
        """Test generate endpoint with valid authentication."""
        request_data = {
            "prompt": "Create a simple HTML website for a bakery",
            "model": "gemini",
            "use_fallback": True
        }
        response = client.post("/api/generate", json=request_data, headers=auth_headers)
        
        # Should not return 401 (authentication should pass)
        assert response.status_code != 401
        
        # If the AI models are configured correctly, it should return 200
        # If not configured, it might return 500, but authentication should work
        if response.status_code == 200:
            data = response.json()
            assert "content" in data
            assert "model_used" in data
            assert "success" in data
            assert "message" in data
