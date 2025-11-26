"""
Test cases for PUT /projects/{project_uid}/devmode API endpoint
Tests dev mode enable/disable functionality with comprehensive coverage
"""
import pytest
import os
import uuid
from fastapi.testclient import TestClient
from unittest.mock import patch, MagicMock


@pytest.fixture(scope="module")
def test_client():
    """Create test client for API testing."""
    from app.main import app
    return TestClient(app)


@pytest.fixture(scope="module") 
def auth_headers(test_client):
    """Create authorization headers with valid token."""
    credentials = {
        "username": os.getenv("ADMIN_USERNAME", "admin"),
        "password": os.getenv("ADMIN_PASSWORD", "password123"),
    }
    response = test_client.post("/auth/create_token", json=credentials)
    token = response.json()["access_token"] if response.status_code == 200 else "mock-token"
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def created_project(test_client, auth_headers):
    """Create a test project with cleanup."""
    # Create user/workspace flow
    unique_id = uuid.uuid4().hex[:8]
    flow_data = {
        "display_name": f"Test User {unique_id}",
        "email": f"test_{unique_id}@example.com",
        "parent_user_id": "admin",
        "parent_username": "admin_user",
        "parent_role": "admin",
        "project_prompt": "Create a test project for dev mode testing"
    }
    
    flow_response = test_client.post("/flow/initialize", json=flow_data, headers=auth_headers)
    assert flow_response.status_code in [200, 201]
    flow_data_response = flow_response.json()
    
    # Create project
    project_data = {
        "name": f"Dev Mode Test Project {unique_id}",
        "description": "Test project for dev mode testing", 
        "workspace_id": flow_data_response["data"]["workspace_id"],
        "project_type": "website",
        "tags": ["test", "devmode"]
    }
    
    response = test_client.post("/projects/", json=project_data, headers=auth_headers)
    assert response.status_code in [200, 201]
    project = response.json()
    
    yield project
    
    # Cleanup - delete project and workspace
    try:
        from app.models.database import SessionLocal
        from sqlalchemy import text
        with SessionLocal() as session:
            session.execute(text("DELETE FROM projects WHERE workspace_id = :id"), 
                          {"id": flow_data_response["data"]["workspace_id"]})
            session.execute(text("DELETE FROM workspace_members WHERE workspace_id = :id"), 
                          {"id": flow_data_response["data"]["workspace_id"]})
            session.execute(text("DELETE FROM workspaces WHERE id = :id"), 
                          {"id": flow_data_response["data"]["workspace_id"]})
            session.execute(text("DELETE FROM users WHERE id = :id"), 
                          {"id": flow_data_response["data"]["user_id"]})
            session.commit()
    except Exception:
        pass


class TestDevModeAPI:
    """Test suite for PUT /projects/{project_uid}/devmode API endpoint."""

    def test_enable_dev_mode_success(self, test_client, auth_headers, created_project):
        """
        Test Case 1: Successfully enable dev mode
        Happy path: Enable dev mode on a project
        Expected: 200 status, dev_mode=True, success message
        """
        project_uid = created_project["project_uid"]
        update_data = {"dev_mode": True}
        
        response = test_client.put(
            f"/projects/{project_uid}/devmode", 
            json=update_data, 
            headers=auth_headers
        )
        
        assert response.status_code == 200
        data = response.json()
        assert data["project_uid"] == project_uid
        assert data["dev_mode"] is True
        assert "enabled" in data["message"].lower()
        assert "updated_at" in data
        
    def test_disable_dev_mode_success(self, test_client, auth_headers, created_project):
        """
        Test Case 2: Successfully disable dev mode
        Happy path: Disable dev mode on a project
        Expected: 200 status, dev_mode=False, success message
        """
        project_uid = created_project["project_uid"]
        
        # First enable dev mode
        test_client.put(
            f"/projects/{project_uid}/devmode", 
            json={"dev_mode": True}, 
            headers=auth_headers
        )
        
        # Now disable it
        update_data = {"dev_mode": False}
        response = test_client.put(
            f"/projects/{project_uid}/devmode", 
            json=update_data, 
            headers=auth_headers
        )
        
        assert response.status_code == 200
        data = response.json()
        assert data["project_uid"] == project_uid
        assert data["dev_mode"] is False
        assert "disabled" in data["message"].lower()

    def test_dev_mode_project_not_found(self, test_client, auth_headers):
        """
        Test Case 3: Dev mode update with non-existent project
        Sad path: Try to update dev mode for a project that doesn't exist
        Expected: 404 status with appropriate error message
        """
        fake_project_uid = f"non-existent-{uuid.uuid4()}"
        update_data = {"dev_mode": True}
        
        response = test_client.put(
            f"/projects/{fake_project_uid}/devmode", 
            json=update_data, 
            headers=auth_headers
        )
        
        assert response.status_code == 404
        assert "not found" in response.json()["detail"].lower()

    def test_dev_mode_unauthorized_access(self, test_client, auth_headers, created_project):
        """
        Test Case 4: Dev mode update without authentication
        Sad path: Try to update dev mode without valid authentication
        Expected: 401 status (unauthorized)
        """
        project_uid = created_project["project_uid"]
        update_data = {"dev_mode": True}
        
        # Use invalid auth headers
        invalid_headers = {"Authorization": "Bearer invalid-token"}
        
        response = test_client.put(
            f"/projects/{project_uid}/devmode", 
            json=update_data, 
            headers=invalid_headers
        )
        
        assert response.status_code == 401

    def test_dev_mode_missing_required_field(self, test_client, auth_headers, created_project):
        """
        Test Case 5: Dev mode update with missing required field
        Sad path: Try to update dev mode without providing dev_mode field
        Expected: 422 status (validation error)
        """
        project_uid = created_project["project_uid"]
        
        # Send request without dev_mode field
        response = test_client.put(
            f"/projects/{project_uid}/devmode", 
            json={}, 
            headers=auth_headers
        )
        
        assert response.status_code == 422
        assert "dev_mode" in str(response.json()).lower()
