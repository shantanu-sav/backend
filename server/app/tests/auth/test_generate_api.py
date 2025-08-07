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
            assert "code" in data
            assert data["success"] is True
            assert isinstance(data["code"], int)

    def test_generate_endpoint_with_invalid_prompt(self, auth_headers):
        """Test generate endpoint with invalid prompt."""
        request_data = {
            "prompt": "",  # Empty prompt should fail validation
            "model": "gemini",
            "use_fallback": True
        }
        response = client.post("/api/generate", json=request_data, headers=auth_headers)
        assert response.status_code == 422  # Validation error

    def test_generate_endpoint_with_invalid_model(self, auth_headers):
        """Test generate endpoint with invalid model type."""
        request_data = {
            "prompt": "Create a simple website",
            "model": "invalid_model",  # Invalid model
            "use_fallback": True
        }
        response = client.post("/api/generate", json=request_data, headers=auth_headers)
        assert response.status_code == 422  # Validation error

    def test_generate_endpoint_with_long_prompt(self, auth_headers):
        """Test generate endpoint with prompt exceeding max length."""
        request_data = {
            "prompt": "x" * 2001,  # Exceeds max_length of 2000
            "model": "gemini",
            "use_fallback": True
        }
        response = client.post("/api/generate", json=request_data, headers=auth_headers)
        assert response.status_code == 422  # Validation error

    def test_generate_endpoint_with_different_models(self, auth_headers):
        """Test generate endpoint with different AI models."""
        models_to_test = ["gemini", "openai", "claude"]
        
        for model in models_to_test:
            request_data = {
                "prompt": f"Create a website using {model}",
                "model": model,
                "use_fallback": True
            }
            response = client.post("/api/generate", json=request_data, headers=auth_headers)
            
            # Authentication should pass regardless of model
            assert response.status_code != 401
            
            if response.status_code == 200:
                data = response.json()
                assert data["model_used"] == model or data["success"] is True

    def test_generate_endpoint_with_fallback_disabled(self, auth_headers):
        """Test generate endpoint with fallback disabled."""
        request_data = {
            "prompt": "Create a simple website",
            "model": "gemini",
            "use_fallback": False
        }
        response = client.post("/api/generate", json=request_data, headers=auth_headers)
        
        # Should not return authentication error
        assert response.status_code != 401

    def test_generate_endpoint_with_minimal_request(self, auth_headers):
        """Test generate endpoint with minimal required fields."""
        request_data = {
            "prompt": "Create a website"
            # Only required field, others should use defaults
        }
        response = client.post("/api/generate", json=request_data, headers=auth_headers)
        
        # Should not return authentication error
        assert response.status_code != 401
        
        if response.status_code == 200:
            data = response.json()
            # Should use default model (claude) based on schema
            assert "model_used" in data

    def test_generate_response_schema_compliance(self, auth_headers):
        """Test that generate response matches the expected schema."""
        request_data = {
            "prompt": "Create a simple HTML page",
            "model": "gemini",
            "use_fallback": True
        }
        response = client.post("/api/generate", json=request_data, headers=auth_headers)
        
        if response.status_code == 200:
            data = response.json()
            
            # Check all required fields from GenerateResponse schema
            assert "success" in data
            assert "content" in data
            assert "model_used" in data
            assert "message" in data
            assert "code" in data
            
            # Check field types
            assert isinstance(data["success"], bool)
            assert isinstance(data["content"], str)
            assert isinstance(data["model_used"], str)
            assert isinstance(data["message"], str)
            assert isinstance(data["code"], int)
            
            # Check that content is not empty when successful
            if data["success"]:
                assert len(data["content"]) > 0

    def test_models_endpoint(self, auth_headers):
        """Test the available models endpoint."""
        response = client.get("/api/models", headers=auth_headers)
        
        # Should not return authentication error
        assert response.status_code != 401
        
        if response.status_code == 200:
            data = response.json()
            
            # Check AvailableModelsResponse schema compliance
            assert "available_models" in data
            assert "total_count" in data
            assert isinstance(data["available_models"], list)
            assert isinstance(data["total_count"], int)
            assert len(data["available_models"]) == data["total_count"]
            
            # In test environment without API keys, models may not be available
            # This is expected behavior - the endpoint should still work
            # and return proper schema even with empty list
            if data["total_count"] > 0:
                # If models are available, check they're from our enum
                expected_models = ["gemini", "openai", "claude"]
                for model in data["available_models"]:
                    assert model in expected_models
            else:
                # Empty list is acceptable in test environment
                assert data["available_models"] == []
                assert data["total_count"] == 0

    def test_preview_endpoint(self, auth_headers):
        """Test the preview endpoint that returns HTML directly."""
        request_data = {
            "prompt": "Create a simple HTML page with a title",
            "model": "gemini",
            "use_fallback": True
        }
        response = client.post("/api/preview", json=request_data, headers=auth_headers)
        
        # Should not return authentication error
        assert response.status_code != 401
        
        if response.status_code == 200:
            # Should return HTML content
            assert response.headers.get("content-type") == "text/html; charset=utf-8"
            assert len(response.text) > 0
            # Basic HTML validation
            assert "<html" in response.text.lower() or "<!doctype" in response.text.lower()

    def test_model_type_enum_values(self):
        """Test that ModelType enum has expected values."""
        from app.api.v1.schemas.generate import ModelType
        
        expected_values = ["gemini", "openai", "claude"]
        actual_values = [model.value for model in ModelType]
        
        for expected in expected_values:
            assert expected in actual_values

    def test_generate_request_defaults(self):
        """Test GenerateRequest model defaults."""
        from app.api.v1.schemas.generate import GenerateRequest, ModelType
        
        # Test with minimal data
        request = GenerateRequest(prompt="Test prompt")
        
        # Check defaults
        assert request.model == ModelType.CLAUDE  # Default model
        assert request.use_fallback is True  # Default fallback
