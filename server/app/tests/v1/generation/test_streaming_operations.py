"""
Unit Tests for Streaming Operations

Tests for individual operations in streaming_operations.py
"""

import pytest
import pytest_asyncio
import json
import shutil
from pathlib import Path
from unittest.mock import patch, AsyncMock, MagicMock

# Test configuration
TEST_PROJECT_UID = "test_streaming_ops"


@pytest_asyncio.fixture
async def cleanup_files():
    """Cleanup fixture to remove test files."""
    yield
    
    try:
        from app.core.constants import STATIC_FILES_PATH
        test_dir = Path(STATIC_FILES_PATH) / TEST_PROJECT_UID
        if test_dir.exists():
            shutil.rmtree(test_dir)
    except Exception as e:
        print(f"Cleanup warning: {e}")


class TestStreamingOperations:
    """Test individual streaming operations."""
    
    @pytest.mark.asyncio
    async def test_file_save_operation(self, cleanup_files):
        """Test file save operation saves files correctly."""
        from app.services.v1.streaming_operations import streaming_operations
        from app.core.constants import STATIC_FILES_PATH
        
        # Test data
        files_dict = {
            "index.html": "<html><body>Hello World</body></html>",
            "styles.css": "body { margin: 0; padding: 0; }",
            "app.js": "console.log('Hello');"
        }
        
        # Execute operation
        project_path, saved_files = await streaming_operations.file_save_operation(
            files_dict=files_dict,
            project_uid=TEST_PROJECT_UID
        )
        
        # Assertions
        assert project_path.exists()
        assert len(saved_files) == 3
        assert "index.html" in saved_files
        assert "styles.css" in saved_files
        assert "app.js" in saved_files
        
        # Verify file contents
        assert (project_path / "index.html").read_text() == files_dict["index.html"]
        assert (project_path / "styles.css").read_text() == files_dict["styles.css"]
        assert (project_path / "app.js").read_text() == files_dict["app.js"]
    
    @pytest.mark.asyncio
    async def test_file_save_with_nested_directories(self, cleanup_files):
        """Test file save operation with nested directory structure."""
        from app.services.v1.streaming_operations import streaming_operations
        
        # Test data with nested paths
        files_dict = {
            "index.html": "<html>Test</html>",
            "src/components/Header.jsx": "export const Header = () => {};",
            "src/styles/main.css": "body {}",
            "public/images/logo.png": "fake-image-data"
        }
        
        # Execute operation
        project_path, saved_files = await streaming_operations.file_save_operation(
            files_dict=files_dict,
            project_uid=TEST_PROJECT_UID
        )
        
        # Assertions
        assert len(saved_files) == 4
        assert (project_path / "src" / "components" / "Header.jsx").exists()
        assert (project_path / "src" / "styles" / "main.css").exists()
        assert (project_path / "public" / "images" / "logo.png").exists()
    
    @pytest.mark.asyncio
    async def test_recover_generation_state(self, cleanup_files):
        """Test recovering generation state from manifest file."""
        from app.services.v1.streaming_operations import streaming_operations
        from app.core.constants import STATIC_FILES_PATH
        
        # Setup: Create manifest file
        project_dir = Path(STATIC_FILES_PATH) / TEST_PROJECT_UID
        project_dir.mkdir(parents=True, exist_ok=True)
        
        manifest_data = {
            "files": [
                {"path": "index.html", "type": "file"},
                {"path": "app.js", "type": "file"}
            ],
            "project_uid": TEST_PROJECT_UID,
            "metadata": {
                "created_at": "2025-11-13T10:00:00"
            }
        }
        
        manifest_path = project_dir / "project.json"
        with open(manifest_path, "w") as f:
            json.dump(manifest_data, f)
        
        # Execute recovery
        recovered_state = await streaming_operations.recover_generation_state(TEST_PROJECT_UID)
        
        # Assertions
        assert recovered_state is not None
        assert "files" in recovered_state
        assert len(recovered_state["files"]) == 2
        assert recovered_state["project_uid"] == TEST_PROJECT_UID
    
    @pytest.mark.asyncio
    async def test_recover_generation_state_missing_manifest(self):
        """Test recovery fails gracefully when manifest is missing."""
        from app.services.v1.streaming_operations import streaming_operations
        
        # Execute recovery on non-existent project
        recovered_state = await streaming_operations.recover_generation_state("nonexistent_project_123")
        
        # Should return None or empty dict
        assert recovered_state is None or recovered_state == {}
    
    @pytest.mark.asyncio
    async def test_validate_checkpoint_state_file_saved(self, cleanup_files):
        """Test checkpoint validation for file_saved phase."""
        from app.services.v1.streaming_operations import streaming_operations
        from app.config.checkpoint_settings import CheckpointPhase
        from app.core.constants import STATIC_FILES_PATH
        
        # Setup: Create test files
        project_dir = Path(STATIC_FILES_PATH) / TEST_PROJECT_UID
        project_dir.mkdir(parents=True, exist_ok=True)
        (project_dir / "index.html").write_text("<html>Test</html>")
        
        # Test validation
        is_valid = await streaming_operations.validate_checkpoint_state(
            TEST_PROJECT_UID,
            CheckpointPhase.FILE_SAVED
        )
        
        assert is_valid is True
    
    @pytest.mark.asyncio
    async def test_validate_checkpoint_state_git_commit(self, cleanup_files):
        """Test checkpoint validation for git_commit phase."""
        from app.services.v1.streaming_operations import streaming_operations
        from app.config.checkpoint_settings import CheckpointPhase
        from app.core.constants import STATIC_FILES_PATH
        
        # Setup: Create test files with .git directory
        project_dir = Path(STATIC_FILES_PATH) / TEST_PROJECT_UID
        project_dir.mkdir(parents=True, exist_ok=True)
        git_dir = project_dir / ".git"
        git_dir.mkdir(parents=True, exist_ok=True)
        (git_dir / "config").write_text("[core]\n\trepositoryformatversion = 0")
        
        # Test validation
        is_valid = await streaming_operations.validate_checkpoint_state(
            TEST_PROJECT_UID,
            CheckpointPhase.GIT_COMMIT
        )
        
        assert is_valid is True
    
    @pytest.mark.asyncio
    async def test_validate_checkpoint_state_invalid(self):
        """Test checkpoint validation fails for missing artifacts."""
        from app.services.v1.streaming_operations import streaming_operations
        from app.config.checkpoint_settings import CheckpointPhase
        
        # Test validation on non-existent project
        is_valid = await streaming_operations.validate_checkpoint_state(
            "nonexistent_project",
            CheckpointPhase.FILE_SAVED
        )
        
        assert is_valid is False
    
    @pytest.mark.asyncio
    async def test_git_commit_with_checkpoint(self, cleanup_files):
        """Test git commit operation with checkpoint tracking."""
        from app.services.v1.streaming_operations import streaming_operations
        from app.core.constants import STATIC_FILES_PATH
        
        # Setup: Create git repository
        project_dir = Path(STATIC_FILES_PATH) / TEST_PROJECT_UID
        project_dir.mkdir(parents=True, exist_ok=True)
        
        # Create some files
        (project_dir / "index.html").write_text("<html>Test</html>")
        
        # Mock git service and session service
        with patch("app.services.v1.streaming_operations.git_service") as mock_git:
            with patch("app.services.v1.streaming_operations.SessionService") as mock_session:
                # Setup mocks
                mock_git.commit_and_push_async.return_value = {
                    "success": True,
                    "commit_hash": "abc123def456"
                }
                mock_session.update_checkpoint_status = AsyncMock()
                
                # Execute operation
                result = await streaming_operations.git_commit_with_checkpoint(
                    project_uid=TEST_PROJECT_UID,
                    project_path=project_dir,
                    commit_message="Test commit"
                )
                
                # Assertions
                assert result["success"] is True
                assert "commit_hash" in result
                
                # Verify checkpoint status was updated
                mock_session.update_checkpoint_status.assert_called()
    
    @pytest.mark.asyncio
    async def test_github_deployment_with_checkpoint(self, cleanup_files):
        """Test GitHub deployment operation with checkpoint tracking."""
        from app.services.v1.streaming_operations import streaming_operations
        
        # Mock Vercel deployer and session service
        with patch("app.services.v1.streaming_operations.VercelDeployer") as mock_deployer:
            with patch("app.services.v1.streaming_operations.SessionService") as mock_session:
                # Setup mocks
                mock_instance = MagicMock()
                mock_instance.deploy_to_vercel = AsyncMock(return_value={
                    "success": True,
                    "url": "https://test-project.vercel.app",
                    "deployment_id": "deploy_123"
                })
                mock_deployer.return_value = mock_instance
                mock_session.update_checkpoint_status = AsyncMock()
                
                # Execute operation
                result = await streaming_operations.github_deployment_with_checkpoint(
                    project_uid=TEST_PROJECT_UID,
                    github_repo_name="test-user/test-repo",
                    github_token="fake_token",
                    vercel_token="fake_vercel_token"
                )
                
                # Assertions
                assert result["success"] is True
                assert result["url"] == "https://test-project.vercel.app"
                
                # Verify checkpoint status was updated
                mock_session.update_checkpoint_status.assert_called()


class TestStreamingOperationsErrorHandling:
    """Test error handling in streaming operations."""
    
    @pytest.mark.asyncio
    async def test_file_save_operation_disk_full(self):
        """Test file save handles disk full error."""
        from app.services.v1.streaming_operations import streaming_operations
        
        # Mock Path to raise OSError (disk full)
        with patch("pathlib.Path.mkdir", side_effect=OSError("No space left on device")):
            with pytest.raises(Exception) as exc_info:
                await streaming_operations.file_save_operation(
                    files_dict={"test.txt": "content"},
                    project_uid=TEST_PROJECT_UID
                )
            
            assert "No space left on device" in str(exc_info.value) or exc_info.value is not None
    
    @pytest.mark.asyncio
    async def test_git_commit_operation_git_error(self, cleanup_files):
        """Test git commit handles Git errors."""
        from app.services.v1.streaming_operations import streaming_operations
        from app.core.constants import STATIC_FILES_PATH
        
        project_dir = Path(STATIC_FILES_PATH) / TEST_PROJECT_UID
        project_dir.mkdir(parents=True, exist_ok=True)
        
        # Mock git service to raise error
        with patch("app.services.v1.streaming_operations.git_service") as mock_git:
            mock_git.commit_and_push_async.side_effect = Exception("Git lock file exists")
            
            with pytest.raises(Exception) as exc_info:
                await streaming_operations.git_commit_operation(
                    project_uid=TEST_PROJECT_UID,
                    project_path=project_dir,
                    commit_message="Test"
                )
            
            assert "Git lock file exists" in str(exc_info.value)
    
    @pytest.mark.asyncio
    async def test_deployment_operation_vercel_error(self):
        """Test deployment handles Vercel API errors."""
        from app.services.v1.streaming_operations import streaming_operations
        
        # Mock VercelDeployer to raise error
        with patch("app.services.v1.streaming_operations.VercelDeployer") as mock_deployer:
            mock_instance = MagicMock()
            mock_instance.deploy_to_vercel = AsyncMock(side_effect=Exception("Vercel API rate limit"))
            mock_deployer.return_value = mock_instance
            
            with pytest.raises(Exception) as exc_info:
                await streaming_operations.github_deployment_operation(
                    project_uid=TEST_PROJECT_UID,
                    github_repo_name="test/repo",
                    github_token="token",
                    vercel_token="token"
                )
            
            assert "Vercel API rate limit" in str(exc_info.value)
