import pytest
import os
from fastapi.testclient import TestClient
from unittest.mock import patch, AsyncMock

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

class TestContextAPI:
    """Test suite for context API functionality following actual schema."""
    
    def test_context_endpoint_without_token(self, test_client):
        """Test that context endpoint requires JWT token."""
        request_data = {
            "prompt": "Create a todo app"
        }
        response = test_client.post("/vibe/gencontext", json=request_data)
        assert response.status_code == 401

    def test_context_endpoint_with_invalid_token(self, test_client):
        """Test that invalid JWT token is rejected."""
        headers = {"Authorization": "Bearer invalid-token"}
        request_data = {
            "prompt": "Create a todo app"
        }
        response = test_client.post("/vibe/gencontext", json=request_data, headers=headers)
        assert response.status_code == 401

    @patch('app.api.v1.services.context_service.context_service.generate_business_context')
    def test_generate_context_success_status(self, mock_context_service, test_client, auth_headers):
        """Test successful context generation returns 200."""
        # Mock the context service to return proper ContextGenerationResponse structure
        mock_context_service.return_value = {
            "success": True,
            "project_uid": "test123",
            "questions": {"follow_up_questions": ["What features do you need?", "Which technology stack?"]},
            "message": "Context and questions generated successfully",
            "type": "business_context"
        }
        
        # Request matching ContextGenerationRequest schema
        request_data = {
            "prompt": "Create a todo app with user authentication",
            "project_uid": "test123",
            "isqa": False,
            "qa": "optional qa context"
        }
        
        response = test_client.post("/vibe/gencontext", json=request_data, headers=auth_headers)
        assert response.status_code == 200
        
        # Verify response matches ContextGenerationResponse schema
        data = response.json()
        assert data["success"] is True
        assert "project_uid" in data
        assert "questions" in data
        assert "message" in data
        assert data["type"] == "business_context"

    @patch('app.api.v1.services.context_service.context_service.generate_business_context')
    def test_generate_context_service_error_fallback(self, mock_context_service, test_client, auth_headers):
        """Test service error returns 200 with fallback response."""
        # Mock service to raise an exception
        mock_context_service.side_effect = Exception("Model service unavailable")
        
        request_data = {
            "prompt": "Create a blog app with authentication"
        }
        
        response = test_client.post("/vibe/gencontext", json=request_data, headers=auth_headers)
        assert response.status_code == 200
        
        # Verify fallback response structure from context_router.py
        data = response.json()
        assert data["success"] is False
        assert data["type"] == "fallback"
        assert "Unable to generate context" in data["response"]
        assert "project_uid" in data

    def test_generate_context_qa_mode_success(self, test_client, auth_headers):
        """Test Q&A mode returns 200 with proper response."""
        # Request matching ContextGenerationRequest schema for QA mode
        qa_request = {
            "prompt": "How to implement authentication?",
            "project_uid": "qa123",
            "isqa": True,
            "qa": "Which auth method? JWT. Database choice? PostgreSQL"
        }
        
        response = test_client.post("/vibe/gencontext", json=qa_request, headers=auth_headers)
        assert response.status_code == 200
        
        data = response.json()
        assert data["success"] is True
        assert data["type"] == "business_context"
        assert "questions" in data
        assert "message" in data

    def test_context_endpoint_invalid_data(self, test_client, auth_headers):
        """Test endpoint with invalid data returns 422."""
        # Schema violation: missing required 'prompt' field
        invalid_request = {
            "project_uid": "test123",
            "isqa": "not_boolean",  # Should be boolean
            "qa": 123  # Should be string or None
        }
        
        response = test_client.post("/vibe/gencontext", json=invalid_request, headers=auth_headers)
        assert response.status_code == 422

    def test_minimal_valid_request(self, test_client, auth_headers):
        """Test minimal valid request with only required fields."""
        # Only prompt is required according to schema
        minimal_request = {
            "prompt": "Build a restaurant website"
        }
        
        response = test_client.post("/vibe/gencontext", json=minimal_request, headers=auth_headers)
        assert response.status_code == 200
        
        data = response.json()
        assert "success" in data
        assert "project_uid" in data
        assert "type" in data

    @pytest.mark.parametrize("prompt,project_uid,isqa,qa", [
        ("Create a todo app", None, False, None),
        ("Build e-commerce", "proj123", False, "some qa context"),
        ("How to add auth?", "qa_proj", True, "Auth method: JWT"),
        ("Restaurant website", "rest456", False, None),
    ])
    def test_multiple_valid_requests(self, prompt, project_uid, isqa, qa, test_client, auth_headers):
        """Test multiple valid request formats according to schema."""
        request_data = {
            "prompt": prompt
        }
        
        # Add optional fields only if provided
        if project_uid:
            request_data["project_uid"] = project_uid
        if isqa is not None:
            request_data["isqa"] = isqa
        if qa:
            request_data["qa"] = qa
        
        response = test_client.post("/vibe/gencontext", json=request_data, headers=auth_headers)
        assert response.status_code == 200
        
        data = response.json()
        assert "success" in data
        assert "type" in data
        # Auto-generated project_uid should be 8 characters if not provided
        if not project_uid:
            assert isinstance(data["project_uid"], str) and data["project_uid"], "project_uid should be a non-empty string"

    def test_schema_field_validation(self, test_client, auth_headers):
        """Test schema field type and length validation."""
        # Test prompt length validation (max 2000 chars according to schema)
        long_prompt = "a" * 2001
        request_data = {
            "prompt": long_prompt
        }
        
        response = test_client.post("/vibe/gencontext", json=request_data, headers=auth_headers)
        assert response.status_code == 422

    def test_schema_extra_forbid(self, test_client, auth_headers):
        """Test that extra fields are forbidden by schema."""
        request_data = {
            "prompt": "Build a website",
            "extra_field": "this should not be allowed"  # Schema has extra="forbid"
        }
        
        response = test_client.post("/vibe/gencontext", json=request_data, headers=auth_headers)
        assert response.status_code == 422
