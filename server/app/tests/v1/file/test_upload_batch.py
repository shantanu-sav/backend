"""Test cases for POST /vibe/upload-batch API endpoint"""
import pytest
import os
import io
import json
from unittest.mock import patch, AsyncMock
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
def mock_cloudinary():
    """Mock Cloudinary upload to avoid real API calls during testing."""
    with patch('cloudinary.uploader.upload') as mock_upload:
        # Mock successful upload response
        mock_upload.return_value = {
            'secure_url': 'https://res.cloudinary.com/test-cloud/raw/upload/test_file_id.pdf',
            'public_id': 'vibe_files/test_project/20241224_143022_test_file_id_filename',
            'resource_type': 'raw',
            'format': 'pdf',
            'bytes': 1024
        }
        yield mock_upload


@pytest.fixture
def test_project(test_client, auth_headers):
    """Create a test project and return project_uid."""
    import uuid
    
    # Create user/workspace
    unique_id = uuid.uuid4().hex[:8]
    flow_data = {
        "display_name": f"File Test User {unique_id}",
        "email": f"filetest_{unique_id}@example.com",
        "parent_user_id": "admin",
        "parent_username": "admin_user",
        "parent_role": "admin",
        "project_prompt": "Create a test project for file uploads"
    }
    
    flow_response = test_client.post("/flow/initialize", json=flow_data, headers=auth_headers)
    assert flow_response.status_code in [200, 201]
    flow_result = flow_response.json()
    
    # Create project
    project_data = {
        "name": f"File Upload Test Project {unique_id}",
        "description": "Test project for file uploads",
        "workspace_id": flow_result["data"]["workspace_id"],
        "project_type": "website",
        "prompt": "Test project for file uploads"
    }
    
    response = test_client.post("/projects/", json=project_data, headers=auth_headers)
    assert response.status_code in [200, 201]
    project = response.json()
    
    yield project["project_uid"]
    
    # Cleanup
    try:
        from app.models.database import SessionLocal
        from sqlalchemy import text
        with SessionLocal() as session:
            session.execute(text("DELETE FROM files_uploads WHERE project_id = (SELECT id FROM projects WHERE project_uid = :uid)"), {"uid": project["project_uid"]})
            session.execute(text("DELETE FROM projects WHERE workspace_id = :id"), {"id": flow_result["data"]["workspace_id"]})
            session.execute(text("DELETE FROM workspace_members WHERE workspace_id = :id"), {"id": flow_result["data"]["workspace_id"]})
            session.execute(text("DELETE FROM workspaces WHERE id = :id"), {"id": flow_result["data"]["workspace_id"]})
            session.execute(text("DELETE FROM users WHERE id = :id"), {"id": flow_result["data"]["user_id"]})
            session.commit()
    except Exception:
        pass


class TestUploadBatchAPI:
    """Test suite for POST /vibe/upload-batch API endpoint."""

    def test_upload_single_file_success(self, test_client, auth_headers, test_project, mock_cloudinary):
        """Test uploading a single file successfully."""
        # Create test file
        file_content = b"Test file content"
        files = [("files", ("test.txt", io.BytesIO(file_content), "text/plain"))]
        
        # File permissions
        permissions = {"test.txt": {"public": True}}
        
        data = {
            "file_permissions": json.dumps(permissions),
            "project_uid": test_project
        }
        
        response = test_client.post("/vibe/upload-batch", files=files, data=data, headers=auth_headers)
        
        assert response.status_code == 200
        result = response.json()
        
        assert result["success"] is True
        assert result["count"] == 1
        assert result["project_uid"] == test_project
        assert len(result["files"]) == 1
        
        file_info = result["files"][0]
        assert file_info["original_name"] == "test.txt"
        assert file_info["public"] is True
        
        # Verify Cloudinary was called for public file
        mock_cloudinary.assert_called_once()

    def test_upload_multiple_files_success(self, test_client, auth_headers, test_project, mock_cloudinary):
        """Test uploading multiple files successfully."""
        files = [
            ("files", ("file1.txt", io.BytesIO(b"Content 1"), "text/plain")),
            ("files", ("file2.pdf", io.BytesIO(b"PDF content"), "application/pdf"))
        ]
        
        permissions = {
            "file1.txt": {"public": True},
            "file2.pdf": {"public": False}
        }
        
        data = {
            "file_permissions": json.dumps(permissions),
            "project_uid": test_project
        }
        
        response = test_client.post("/vibe/upload-batch", files=files, data=data, headers=auth_headers)
        
        assert response.status_code == 200
        result = response.json()
        
        assert result["success"] is True
        assert result["count"] == 2
        assert len(result["files"]) == 2
        
        # Verify Cloudinary was called only once for the public file
        mock_cloudinary.assert_called_once()

    def test_upload_missing_files(self, test_client, auth_headers, test_project):
        """Test upload fails when no files provided."""
        data = {
            "file_permissions": json.dumps({}),
            "project_uid": test_project
        }
        
        response = test_client.post("/vibe/upload-batch", data=data, headers=auth_headers)
        
        assert response.status_code == 422  # Validation error

    def test_upload_missing_project_uid(self, test_client, auth_headers):
        """Test upload fails when project_uid is missing."""
        files = [("files", ("test.txt", io.BytesIO(b"content"), "text/plain"))]
        
        data = {
            "file_permissions": json.dumps({"test.txt": {"public": True}})
        }
        
        response = test_client.post("/vibe/upload-batch", files=files, data=data, headers=auth_headers)
        
        assert response.status_code == 422  # Validation error

    def test_upload_invalid_permissions_json(self, test_client, auth_headers, test_project):
        """Test upload fails with invalid permissions JSON."""
        files = [("files", ("test.txt", io.BytesIO(b"content"), "text/plain"))]
        
        data = {
            "file_permissions": "invalid json",
            "project_uid": test_project
        }
        
        response = test_client.post("/vibe/upload-batch", files=files, data=data, headers=auth_headers)
        
        assert response.status_code == 400
        assert "Invalid file_permissions format" in response.json()["detail"]

    def test_upload_unauthorized(self, test_client, test_project):
        """Test upload fails without authentication."""
        files = [("files", ("test.txt", io.BytesIO(b"content"), "text/plain"))]
        
        data = {
            "file_permissions": json.dumps({"test.txt": {"public": True}}),
            "project_uid": test_project
        }
        
        response = test_client.post("/vibe/upload-batch", files=files, data=data)
        
        assert response.status_code == 401

    def test_upload_invalid_project_uid(self, test_client, auth_headers):
        """Test upload fails with non-existent project_uid."""
        files = [("files", ("test.txt", io.BytesIO(b"content"), "text/plain"))]
        
        data = {
            "file_permissions": json.dumps({"test.txt": {"public": True}}),
            "project_uid": "nonexistent"
        }
        
        response = test_client.post("/vibe/upload-batch", files=files, data=data, headers=auth_headers)
        
        assert response.status_code == 401
        assert "Authentication error" in response.json()["detail"]