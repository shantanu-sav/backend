import pytest
from fastapi.testclient import TestClient
from unittest.mock import patch, Mock
from app.main import app

client = TestClient(app)


@pytest.fixture
def auth_headers():
    """Get authentication headers for testing."""
    response = client.post(
        "/auth/create_token",
        json={"username": "admin", "password": "password123"}
    )
    token = response.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


class TestGenerateAPI:
    """Test suite for generate API functionality."""

    def test_generate_api_requires_authentication(self):
        """Test that generate API requires valid authentication."""
        response = client.post("/api/generate", json={"prompt": "Create a simple website"})
        assert response.status_code == 401
        assert response.json()["detail"] == "Missing Bearer Token"

    @patch('app.api.v1.services.model_service.model_service.generate_website')
    def test_generate_api_success_response(self, mock_generate, auth_headers):
        """Test successful website generation with valid prompt."""
        # Mock successful response
        mock_generate.return_value = Mock(
            success=True,
            content="<html><body><h1>Test Website</h1></body></html>",
            model_used="claude",
            message="Website generated successfully",
            code=200
        )
        
        response = client.post(
            "/api/generate",
            json={"prompt": "Create a simple website for a restaurant"},
            headers=auth_headers
        )
        
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert data["content"] == "<html><body><h1>Test Website</h1></body></html>"
        assert data["model_used"] == "claude"
        assert data["message"] == "Website generated successfully"
        assert data["code"] == 200

    @patch('app.api.v1.services.model_service.model_service.generate_website')
    def test_generate_api_failure_response(self, mock_generate, auth_headers):
        """Test API response when generation fails."""
        # Mock failure response
        mock_generate.return_value = Mock(
            success=False,
            content="",
            model_used="",
            message="No AI models are configured or available",
            code=503
        )
        
        response = client.post(
            "/api/generate",
            json={"prompt": "Create a website"},
            headers=auth_headers
        )
        
        assert response.status_code == 500
        assert "No AI models are configured" in response.json()["detail"]
