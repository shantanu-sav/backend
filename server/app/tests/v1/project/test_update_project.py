"""Test cases for PUT /projects/{project_identifier} API endpoint"""
import pytest
import os
import uuid
from fastapi.testclient import TestClient


@pytest.fixture(scope="module")
def test_client():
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
        "project_prompt": "Create a test project for gym website"
    }
    
    flow_response = test_client.post("/flow/initialize", json=flow_data, headers=auth_headers)  # Removed trailing slash
    assert flow_response.status_code in [200, 201]
    flow_data = flow_response.json()
    
    # Create project
    project_data = {
        "name": f"Test Project {unique_id}",
        "description": "Test description", 
        "workspace_id": flow_data["data"]["workspace_id"],
        "project_type": "website",
        "tags": ["test"]
    }
    
    response = test_client.post("/projects/", json=project_data, headers=auth_headers)
    assert response.status_code in [200, 201]
    project = response.json()
    
    yield project
    
    # Simple cleanup - delete project and workspace
    try:
        from app.models.database import SessionLocal
        from sqlalchemy import text
        with SessionLocal() as session:
            session.execute(text("DELETE FROM projects WHERE workspace_id = :id"), {"id": flow_data["data"]["workspace_id"]})
            session.execute(text("DELETE FROM workspace_members WHERE workspace_id = :id"), {"id": flow_data["data"]["workspace_id"]})
            session.execute(text("DELETE FROM workspaces WHERE id = :id"), {"id": flow_data["data"]["workspace_id"]})
            session.execute(text("DELETE FROM users WHERE id = :id"), {"id": flow_data["data"]["user_id"]})
            session.commit()
    except Exception:
        pass


class TestUpdateProjectAPI:
    """Test suite for PUT /projects/{project_identifier} API endpoint."""

    def test_update_project_by_id_success(self, test_client, auth_headers, created_project):
        """Test updating project by ID."""
        update_data = {
            "name": f"Updated Name {uuid.uuid4().hex[:6]}",
            "description": "Updated description",
            "project_type": "landing_page"
        }
        
        response = test_client.put(f"/projects/{created_project['id']}", json=update_data, headers=auth_headers)
        assert response.status_code == 200
        
        data = response.json()
        assert data["name"] == update_data["name"]
        assert data["description"] == update_data["description"]
        assert data["project_type"] == update_data["project_type"]

    def test_update_project_by_uid_success(self, test_client, auth_headers, created_project):
        """Test updating project by UID."""
        update_data = {"name": f"Updated via UID {uuid.uuid4().hex[:6]}"}
        
        response = test_client.put(f"/projects/{created_project['project_uid']}", json=update_data, headers=auth_headers)
        assert response.status_code == 200
        assert response.json()["name"] == update_data["name"]

    @pytest.mark.parametrize("project_id,expected_status", [
        ("99999", 401),  # Non-existent ID
        ("XXXXXX", 404)  # Non-existent UID
    ])
    def test_update_nonexistent_project(self, test_client, auth_headers, project_id, expected_status):
        """Test updating non-existent projects."""
        response = test_client.put(f"/projects/{project_id}", json={"name": "Updated"}, headers=auth_headers)
        assert response.status_code == expected_status

    def test_update_project_unauthorized(self, test_client, created_project):
        """Test updating without authorization."""
        response = test_client.put(f"/projects/{created_project['id']}", json={"name": "Unauthorized"})
        assert response.status_code == 401

    def test_update_project_invalid_data(self, test_client, auth_headers, created_project):
        """Test updating with invalid data."""
        response = test_client.put(f"/projects/{created_project['id']}", json={"name": ""}, headers=auth_headers)
        assert response.status_code == 422

    @pytest.mark.parametrize("status", ["in_progress", "completed", "published", "archived", "draft"])
    def test_update_project_status(self, test_client, auth_headers, created_project, status):
        """Test updating project status."""
        response = test_client.put(f"/projects/{created_project['id']}", json={"status": status}, headers=auth_headers)
        assert response.status_code == 200
        assert response.json()["status"] == status

    @pytest.mark.parametrize("project_type", ["website", "landing_page", "blog", "ecommerce", "portfolio"])
    def test_update_project_type(self, test_client, auth_headers, created_project, project_type):
        """Test updating project type."""
        response = test_client.put(f"/projects/{created_project['id']}", json={"project_type": project_type}, headers=auth_headers)
        assert response.status_code == 200
        assert response.json()["project_type"] == project_type
        
    def test_update_original_prompt(self, test_client, auth_headers, created_project):
        """Test updating original_prompt field."""
        update_data = {"original_prompt": "I want to create a modern gym website"}
        response = test_client.put(f"/projects/{created_project['id']}", json=update_data, headers=auth_headers)
        assert response.status_code == 200
        assert response.json()["original_prompt"] == update_data["original_prompt"]

    def test_update_current_content(self, test_client, auth_headers, created_project):
        """Test updating current_content field."""
        update_data = {"current_content": "This is my updated gym content with new features"}
        response = test_client.put(f"/projects/{created_project['id']}", json=update_data, headers=auth_headers)
        assert response.status_code == 200
        assert response.json()["current_content"] == update_data["current_content"]

    def test_update_project_metadata(self, test_client, auth_headers, created_project):
        """Test updating project_metadata field."""
        update_data = {
            "project_metadata": {
                "theme": "dark",
                "features": ["membership", "booking"],
                "version": "1.0"
            }
        }
        response = test_client.put(f"/projects/{created_project['id']}", json=update_data, headers=auth_headers)
        assert response.status_code == 200
        assert response.json()["project_metadata"] == update_data["project_metadata"]

    @pytest.mark.parametrize("is_published", [True, False])
    def test_update_is_published(self, test_client, auth_headers, created_project, is_published):
        """Test updating is_published field."""
        update_data = {"is_published": is_published}
        response = test_client.put(f"/projects/{created_project['id']}", json=update_data, headers=auth_headers)
        assert response.status_code == 200
        assert response.json()["is_published"] == is_published

    def test_update_published_url(self, test_client, auth_headers, created_project):
        """Test updating published_url field."""
        update_data = {"published_url": "https://mygym.example.com"}
        response = test_client.put(f"/projects/{created_project['id']}", json=update_data, headers=auth_headers)
        assert response.status_code == 200
        assert response.json()["published_url"] == update_data["published_url"]

    def test_update_tags(self, test_client, auth_headers, created_project):
        """Test updating tags field."""
        update_data = {"tags": ["gym", "fitness", "health", "membership"]}
        response = test_client.put(f"/projects/{created_project['id']}", json=update_data, headers=auth_headers)
        assert response.status_code == 200
        assert response.json()["tags"] == update_data["tags"]

    def test_update_multiple_fields_comprehensive(self, test_client, auth_headers, created_project):
        """Test updating multiple fields at once."""
        unique_id = uuid.uuid4().hex[:6]
        update_data = {
            "name": f"Comprehensive Update {unique_id}",
            "description": "Updated with all fields",
            "project_type": "custom",
            "status": "published",
            "original_prompt": "Create a comprehensive gym management system",
            "current_content": "Full-featured gym website with booking system",
            "tags": ["gym", "booking", "modern"],
            "project_metadata": {
                "version": "2.0",
                "features": ["online-booking", "payment-integration"]
            },
            "is_published": True,
            "published_url": f"https://gym-{unique_id}.example.com"
        }
        
        response = test_client.put(f"/projects/{created_project['id']}", json=update_data, headers=auth_headers)
        assert response.status_code == 200
        
        data = response.json()
        for key, value in update_data.items():
            assert data[key] == value

    def test_update_empty_metadata(self, test_client, auth_headers, created_project):
        """Test updating with empty metadata."""
        update_data = {"project_metadata": {}}
        response = test_client.put(f"/projects/{created_project['id']}", json=update_data, headers=auth_headers)
        assert response.status_code == 200
        assert response.json()["project_metadata"] == {}
