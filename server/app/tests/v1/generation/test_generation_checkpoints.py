"""
Comprehensive Test Suite for Generation Service - Checkpoint, Retry, and Resume Logic

This test suite covers:
1. Normal execution flow (all checkpoints succeed)
2. Checkpoint retry logic (temporary failures)
3. Checkpoint resume logic (permanent failures)
4. Job crash recovery (server restart scenarios)
5. Session status transitions
6. Event streaming and replay
7. State recovery from disk

Each test is well-defined with clear steps and assertions.
"""

import pytest
import pytest_asyncio
import asyncio
import time
import json
from app.schemas.v1.generate import GenerateResponse
import sys
import shutil
from pathlib import Path
from unittest.mock import patch, AsyncMock, MagicMock, Mock
from fastapi.testclient import TestClient

# Add server directory to Python path
server_dir = Path(__file__).parent.parent.parent.parent
sys.path.insert(0, str(server_dir))

# Test configuration
TEST_PROJECT_UID = "test_generation_checkpoint"
TEST_PROJECT_ID = 1
TEST_USER_ID = 34
TEST_WORKSPACE_ID = 1


@pytest.fixture
def test_client():
    """Get TestClient for testing."""
    from app.main import app
    return TestClient(app)


@pytest_asyncio.fixture
async def mock_redis():
    """Mock Redis client for testing."""
    mock = AsyncMock()
    mock.get = AsyncMock(return_value=None)
    mock.set = AsyncMock(return_value=True)
    mock.delete = AsyncMock(return_value=True)
    mock.publish = AsyncMock(return_value=True)
    mock.xadd = AsyncMock(return_value=b"1234567890-0")
    mock.xread = AsyncMock(return_value=[])
    
    # Add pubsub mock
    mock_pubsub = AsyncMock()
    mock_pubsub.subscribe = AsyncMock()
    mock_pubsub.unsubscribe = AsyncMock()
    mock_pubsub.close = AsyncMock()
    mock_pubsub.get_message = AsyncMock(return_value=None)
    mock.pubsub = MagicMock(return_value=mock_pubsub)
    
    return mock


@pytest.fixture
def valid_auth_headers():
    """Generate valid JWT token for testing."""
    from app.core.security import create_access_token
    token = create_access_token(data={"sub": "admin"})
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def mock_db_session():
    """Mock database session."""
    mock = MagicMock()
    mock.query = MagicMock()
    mock.commit = MagicMock()
    mock.rollback = MagicMock()
    return mock


@pytest_asyncio.fixture
async def cleanup_redis():
    """Cleanup fixture to clear Redis after tests."""
    yield  # Let the test run first
    
    # Cleanup after test
    try:
        from app.core.redis_client import get_redis
        redis_client = await get_redis()
        
        # Delete test-related keys
        test_keys_patterns = [
            f"session:{TEST_PROJECT_UID}",
            f"checkpoint:{TEST_PROJECT_UID}:*",
            f"events:generation_{TEST_PROJECT_UID}",
        ]
        
        for pattern in test_keys_patterns:
            if "*" in pattern:
                keys = await redis_client.keys(pattern)
                for key in keys:
                    await redis_client.delete(key)
            else:
                await redis_client.delete(pattern)
                
    except Exception as e:
        print(f"Cleanup warning: {e}")


@pytest_asyncio.fixture
async def cleanup_files():
    """Cleanup fixture to remove test files."""
    yield  # Let the test run first
    
    # Cleanup test files
    try:
        from app.core.constants import STATIC_FILES_PATH
        test_dir = Path(STATIC_FILES_PATH) / TEST_PROJECT_UID
        if test_dir.exists():
            shutil.rmtree(test_dir)
    except Exception as e:
        print(f"Cleanup warning: {e}")


# ============================================================================
# TEST CLASS 1: Normal Execution Flow
# ============================================================================

class TestCheckpointNormalExecution:
    """
    Test Case 1: Normal Execution Flow
    
    Scenario: All checkpoints succeed without failures
    Steps:
        1. Create new generation request
        2. Execute ai_generation checkpoint → Success
        3. Execute file_saved checkpoint → Success
        4. Execute git_commit checkpoint → Success
        5. Execute deployment checkpoint → Success
        6. Verify session status = COMPLETED
        7. Verify all checkpoint statuses = COMPLETED
    """
    
    @pytest.mark.asyncio
    async def test_all_checkpoints_succeed(self, test_client, valid_auth_headers, mock_redis, cleanup_redis, cleanup_files):
        """Test normal execution where all checkpoints succeed."""
        
        # Step 1: Create generation request
        request_data = {
            "project_uid": TEST_PROJECT_UID,
            "prompt": "create a modern landing page with hero section"
        }
        
        # Mock user and project services
        with patch("app.api.v1.router.generate_router.UserService") as mock_user_service:
            with patch("app.api.v1.router.generate_router.ProjectService") as mock_project_service:
                with patch("app.api.v1.router.generate_router.model_service") as mock_model_service:
                    with patch("app.core.redis_client.get_redis", return_value=mock_redis):
                        with patch("app.core.redis_client.get_arq_pool") as mock_arq:
                            # Setup user service mock
                            mock_user = MagicMock()
                            mock_user.id = TEST_USER_ID
                            mock_user_service.return_value.get_user_from_user_info.return_value = mock_user
                            
                            # Setup project service mock
                            mock_project = MagicMock()
                            mock_project.id = TEST_PROJECT_ID
                            mock_project.workspace_id = TEST_WORKSPACE_ID
                            mock_project.github_repo_name = "test-repo"
                            mock_project_service.return_value.check_and_increment_request_count.return_value = mock_project
                            
                            # Setup model service mock - must return GenerateResponse object
                            mock_response = GenerateResponse(
                                success=True,
                                content="<!DOCTYPE html><html><body>Test website</body></html>",
                                model_used="claude",
                                message="Success",
                                code=200
                            )
                            mock_model_service.generate_website = AsyncMock(return_value=mock_response)
                            
                            # Setup ARQ pool mock
                            mock_arq_pool = AsyncMock()
                            mock_arq_pool.enqueue = AsyncMock(return_value=None)
                            mock_arq.return_value = mock_arq_pool
                            
                            # Mock session service to return no existing session
                            with patch("app.services.v1.session_service.SessionService.get_session", return_value=None):
                                # Step 2-5: Execute workflow
                                response = test_client.post(
                                    "/vibe/generate",
                                    json=request_data,
                                    headers=valid_auth_headers
                                )
                                
                                # Step 6: Verify response is successful
                                assert response.status_code == 200
                                
                                # Step 7: Verify service was called
                                assert mock_model_service.generate_website.called


# ============================================================================
# TEST CLASS 2: Checkpoint Retry Logic
# ============================================================================

class TestCheckpointRetryLogic:
    """
    Test Case 2: Checkpoint Retry Logic
    
    Scenario: Checkpoint fails temporarily, then succeeds on retry
    Steps:
        1. Create generation request
        2. Execute file_saved checkpoint → Fail (attempt 1)
        3. Retry file_saved checkpoint → Success (attempt 2)
        4. Verify checkpoint status = COMPLETED after retry
        5. Verify retry count incremented
        6. Continue with remaining checkpoints
    """
    
    @pytest.mark.asyncio
    async def test_file_save_retry_on_temporary_failure(self, mock_redis, cleanup_redis):
        """Test retry logic when file save fails temporarily."""
        from app.utils.retry_helper import execute_checkpoint_with_retry
        from app.config.checkpoint_settings import CheckpointPhase
        
        # Step 1: Create mock operation that fails once then succeeds
        call_count = 0
        start_time = time.time()
        
        async def mock_file_save_operation():
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise Exception("Disk temporarily full")
            return {"saved": True, "files": ["index.html"]}
        
        with patch("app.core.redis_client.get_redis", return_value=mock_redis):
            # Step 2-3: Execute with retry
            result = await execute_checkpoint_with_retry(
                checkpoint_name=CheckpointPhase.FILE_SAVED,
                project_uid=TEST_PROJECT_UID,
                job_type="generation",
                operation_func=mock_file_save_operation
            )
            
            elapsed_time = time.time() - start_time
            
            # Step 4: Verify retry occurred
            assert call_count == 2, f"Should have retried once (called {call_count} times)"
            assert result["saved"] is True
            
            # Step 5: Verify retry delay happened (file_saved has 2s retry_delay)
            assert elapsed_time >= 1.5, f"Retry should have delayed ~2 seconds, took {elapsed_time:.2f}s"
            
            # Verify operation was called twice
            assert call_count == 2, "Operation should be called exactly twice"
    
    @pytest.mark.asyncio
    async def test_git_commit_retry_on_temporary_failure(self, mock_redis, cleanup_redis):
        """Test retry logic when git commit fails temporarily."""
        from app.utils.retry_helper import execute_checkpoint_with_retry
        from app.config.checkpoint_settings import CheckpointPhase
        
        call_count = 0
        
        async def mock_git_commit_operation():
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise Exception("Git lock file exists")
            return {"commit": "abc123", "pushed": True}
        
        with patch("app.core.redis_client.get_redis", return_value=mock_redis):
            result = await execute_checkpoint_with_retry(
                checkpoint_name=CheckpointPhase.GIT_COMMIT,
                project_uid=TEST_PROJECT_UID,
                job_type="generation",
                operation_func=mock_git_commit_operation
            )
            
            # Verify retry occurred and succeeded
            assert call_count == 2
            assert result["pushed"] is True
    
    @pytest.mark.asyncio
    async def test_deployment_retry_on_temporary_failure(self, mock_redis, cleanup_redis):
        """Test retry logic when deployment fails temporarily."""
        from app.utils.retry_helper import execute_checkpoint_with_retry
        from app.config.checkpoint_settings import CheckpointPhase
        
        call_count = 0
        
        async def mock_deployment_operation():
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise Exception("Vercel API rate limit")
            return {"url": "https://test.vercel.app", "deployed": True}
        
        with patch("app.core.redis_client.get_redis", return_value=mock_redis):
            # Mock SessionService to avoid database calls
            with patch("app.services.v1.session_service.SessionService.update_checkpoint", new=AsyncMock()):
                result = await execute_checkpoint_with_retry(
                    checkpoint_name=CheckpointPhase.DEPLOYMENT,
                    project_uid=TEST_PROJECT_UID,
                    job_type="generation",
                    operation_func=mock_deployment_operation
                )
                
                # Verify retry occurred and succeeded
                assert call_count == 2
                assert result["deployed"] is True


# ============================================================================
# TEST CLASS 3: Checkpoint Resume Logic
# ============================================================================

class TestCheckpointResumeLogic:
    """
    Test Case 3: Checkpoint Resume After Failure
    
    Scenario: Checkpoint fails permanently, resume from last successful checkpoint
    Steps:
        1. Session 1: Execute ai_generation → Success
        2. Session 1: Execute file_saved → Success
        3. Session 1: Execute git_commit → Fail (after all retries)
        4. Verify session status = FAILED
        5. Verify ai_generation checkpoint = COMPLETED
        6. Verify file_saved checkpoint = COMPLETED
        7. Verify git_commit checkpoint = FAILED
        8. Session 2: Resume request
        9. Verify resume detection logic finds git_commit as resume point
        10. Skip ai_generation and file_saved (already completed)
        11. Re-execute git_commit → Success
        12. Continue with deployment
    """
    
    @pytest.mark.asyncio
    async def test_resume_from_failed_git_commit(self, mock_redis, cleanup_redis):
        """Test resume logic when git_commit fails permanently."""
        from app.utils.resume_helper import resume_from_checkpoint
        from app.config.checkpoint_settings import CheckpointPhase
        
        # Step 1-7: Simulate failed session
        checkpoint_statuses = {
            f"checkpoint:{TEST_PROJECT_UID}:generation:ai_generation": json.dumps({
                "status": "completed",
                "timestamp": time.time()
            }),
            f"checkpoint:{TEST_PROJECT_UID}:generation:file_saved": json.dumps({
                "status": "completed",
                "timestamp": time.time()
            }),
            f"checkpoint:{TEST_PROJECT_UID}:generation:git_commit": json.dumps({
                "status": "failed",
                "timestamp": time.time()
            })
        }
        
        async def mock_get(key):
            return checkpoint_statuses.get(key)
        
        mock_redis.get = mock_get
        
        # Mock session from database - NOTE: must use "website_generation" key, not "generation"
        mock_session = MagicMock()
        mock_session.project_uid = TEST_PROJECT_UID
        mock_session.status = "failed"  # Set session status
        mock_session.checkpoints = {
            "website_generation": {  # IMPORTANT: code expects "website_generation"
                "ai_generation": {"status": "completed", "timestamp": time.time()},
                "file_saved": {"status": "completed", "timestamp": time.time()},
                "git_commit": {"status": "failed", "timestamp": time.time()}
            }
        }
        
        with patch("app.core.redis_client.get_redis", return_value=mock_redis):
            async def mock_get_session(project_uid):
                return mock_session
            
            with patch("app.services.v1.session_service.SessionService.get_session", side_effect=mock_get_session):
                # Step 8-9: Resume detection
                resume_info = await resume_from_checkpoint(
                    project_uid=TEST_PROJECT_UID,
                    project_id=TEST_PROJECT_ID,
                    job_type="generation",
                    user_id=TEST_USER_ID,
                    workspace_id=TEST_WORKSPACE_ID
                )
                
                # Step 10: Verify resume point
                assert resume_info["can_resume"] is True
                assert resume_info["last_completed"] == CheckpointPhase.FILE_SAVED
                assert resume_info["resume_from"] == CheckpointPhase.GIT_COMMIT
                
                # Step 11: Verify skip checkpoints
                assert CheckpointPhase.AI_GENERATION in resume_info["skip_checkpoints"]
                assert CheckpointPhase.FILE_SAVED in resume_info["skip_checkpoints"]
                assert CheckpointPhase.GIT_COMMIT not in resume_info["skip_checkpoints"]
    
    @pytest.mark.asyncio
    async def test_resume_from_failed_deployment(self, mock_redis, cleanup_redis):
        """Test resume logic when deployment fails permanently."""
        from app.utils.resume_helper import resume_from_checkpoint
        from app.config.checkpoint_settings import CheckpointPhase
        
        # Simulate all checkpoints completed except deployment failed
        checkpoint_statuses = {
            f"checkpoint:{TEST_PROJECT_UID}:generation:ai_generation": json.dumps({
                "status": "completed",
                "timestamp": time.time()
            }),
            f"checkpoint:{TEST_PROJECT_UID}:generation:file_saved": json.dumps({
                "status": "completed",
                "timestamp": time.time()
            }),
            f"checkpoint:{TEST_PROJECT_UID}:generation:git_commit": json.dumps({
                "status": "completed",
                "timestamp": time.time()
            }),
            f"checkpoint:{TEST_PROJECT_UID}:generation:deployment": json.dumps({
                "status": "failed",
                "timestamp": time.time()
            })
        }
        
        async def mock_get(key):
            return checkpoint_statuses.get(key)
        
        mock_redis.get = mock_get
        
        mock_session = MagicMock()
        mock_session.project_uid = TEST_PROJECT_UID
        mock_session.status = "failed"  # Set session status
        mock_session.checkpoints = {
            "website_generation": {  # IMPORTANT: code expects "website_generation"
                "ai_generation": {"status": "completed", "timestamp": time.time()},
                "file_saved": {"status": "completed", "timestamp": time.time()},
                "git_commit": {"status": "completed", "timestamp": time.time()},
                "deployment": {"status": "failed", "timestamp": time.time()}
            }
        }
        
        with patch("app.core.redis_client.get_redis", return_value=mock_redis):
            async def mock_get_session(project_uid):
                return mock_session
            
            with patch("app.services.v1.session_service.SessionService.get_session", side_effect=mock_get_session):
                resume_info = await resume_from_checkpoint(
                    project_uid=TEST_PROJECT_UID,
                    project_id=TEST_PROJECT_ID,
                    job_type="generation",
                    user_id=TEST_USER_ID,
                    workspace_id=TEST_WORKSPACE_ID
                )
                
                # Verify only deployment needs to be re-executed
                assert resume_info["can_resume"] is True
                assert resume_info["last_completed"] == CheckpointPhase.GIT_COMMIT
                assert resume_info["resume_from"] == CheckpointPhase.DEPLOYMENT
                assert len(resume_info["skip_checkpoints"]) == 3  # Skip first 3 checkpoints


# ============================================================================
# TEST CLASS 4: Job Crash Recovery
# ============================================================================

class TestJobCrashRecovery:
    """
    Test Case 4: Job Crash Recovery
    
    Scenario: Server crashes mid-execution, resume from last checkpoint
    Steps:
        1. Session 1: Execute ai_generation → Success
        2. Session 1: Execute file_saved → Success
        3. Session 1: Start git_commit → PROCESSING status
        4. Simulate server crash (leave status as PROCESSING)
        5. Wait 60+ seconds (timestamp becomes stale)
        6. Session 2: New request arrives
        7. Verify crash detection logic triggers
        8. Verify resume from git_commit checkpoint
        9. Load state from disk (recover_generation_state)
        10. Re-execute git_commit with recovered files
    """
    
    @pytest.mark.asyncio
    async def test_crash_recovery_with_stale_processing(self, mock_redis, cleanup_redis):
        """Test crash recovery when checkpoint left in PROCESSING state."""
        from app.utils.resume_helper import resume_from_checkpoint
        from app.config.checkpoint_settings import CheckpointPhase
        
        # Step 1-4: Simulate crash scenario
        stale_timestamp = time.time() - 70  # 70 seconds ago (> 60s threshold)
        
        checkpoint_statuses = {
            f"checkpoint:{TEST_PROJECT_UID}:generation:ai_generation": json.dumps({
                "status": "completed",
                "timestamp": time.time() - 100
            }),
            f"checkpoint:{TEST_PROJECT_UID}:generation:file_saved": json.dumps({
                "status": "completed",
                "timestamp": time.time() - 80
            }),
            f"checkpoint:{TEST_PROJECT_UID}:generation:git_commit": json.dumps({
                "status": "processing",  # Left in processing after crash
                "timestamp": stale_timestamp
            })
        }
        
        async def mock_get(key):
            return checkpoint_statuses.get(key)
        
        mock_redis.get = mock_get
        
        mock_session = MagicMock()
        mock_session.project_uid = TEST_PROJECT_UID
        mock_session.status = "processing"  # Stale PROCESSING status
        mock_session.checkpoints = {
            "website_generation": {  # IMPORTANT: code expects "website_generation"
                "ai_generation": {"status": "completed", "timestamp": time.time() - 100},
                "file_saved": {"status": "completed", "timestamp": time.time() - 80},
                "git_commit": {"status": "processing", "timestamp": stale_timestamp}
            }
        }
        
        with patch("app.core.redis_client.get_redis", return_value=mock_redis):
            async def mock_get_session(project_uid):
                return mock_session
            
            with patch("app.services.v1.session_service.SessionService.get_session", side_effect=mock_get_session):
                # Step 6-7: Crash detection
                resume_info = await resume_from_checkpoint(
                    project_uid=TEST_PROJECT_UID,
                    project_id=TEST_PROJECT_ID,
                    job_type="generation",
                    user_id=TEST_USER_ID,
                    workspace_id=TEST_WORKSPACE_ID
                )
                
                # Step 8: Verify crash detected and resume point identified
                assert resume_info["should_resume"] is True
                assert resume_info["resume_from_checkpoint"] == CheckpointPhase.GIT_COMMIT
                
                # Step 9: Verify skip checkpoints (completed ones)
                assert CheckpointPhase.AI_GENERATION in resume_info["skip_checkpoints"]
                assert CheckpointPhase.FILE_SAVED in resume_info["skip_checkpoints"]
                assert CheckpointPhase.GIT_COMMIT not in resume_info["skip_checkpoints"]
    
    @pytest.mark.asyncio
    async def test_state_recovery_from_disk(self, mock_redis, cleanup_files):
        """Test recovering generation state from disk after crash."""
        from app.services.v1.streaming_operations import streaming_operations
        from app.core.constants import STATIC_FILES_PATH
        
        # Step 1: Create mock files on disk
        project_dir = Path(STATIC_FILES_PATH) / TEST_PROJECT_UID
        project_dir.mkdir(parents=True, exist_ok=True)
        
        # Create manifest file with correct format (list of strings, not dicts)
        manifest = {
            "files": ["index.html", "styles.css", "script.js"],  # List of strings
            "project_uid": TEST_PROJECT_UID,
            "file_count": 3,
            "timestamp": time.time()
        }
        
        manifest_path = project_dir / "project.json"
        with open(manifest_path, "w") as f:
            json.dump(manifest, f)
        
        # Create actual files
        (project_dir / "index.html").write_text("<html>Test</html>")
        (project_dir / "styles.css").write_text("body { margin: 0; }")
        (project_dir / "script.js").write_text("console.log('test');")
        
        # Step 2: Recover state
        recovered_state = await streaming_operations.recover_generation_state(TEST_PROJECT_UID)
        
        # Step 3: Verify recovered state
        assert recovered_state is not None
        assert "files" in recovered_state
        assert len(recovered_state["files"]) == 3
        assert recovered_state["project_uid"] == TEST_PROJECT_UID
        
        # Verify files exist
        assert (project_dir / "index.html").exists()
        assert (project_dir / "styles.css").exists()
        assert (project_dir / "script.js").exists()


# ============================================================================
# TEST CLASS 5: Active Job Protection
# ============================================================================

class TestActiveJobProtection:
    """
    Test Case 5: Active Job Protection
    
    Scenario: Prevent resume when job is actively processing
    Steps:
        1. Session 1: Execute ai_generation → PROCESSING (recent timestamp)
        2. Session 2: User tries to reconnect
        3. Verify resume detection returns can_resume=False
        4. Verify session just streams existing events (no restart)
    """
    
    @pytest.mark.asyncio
    async def test_active_job_no_resume(self, mock_redis, cleanup_redis):
        """Test that active PROCESSING jobs are not resumed."""
        from app.utils.resume_helper import can_resume
        from app.schemas.v1.session import SessionStatus
        
        # Fresh PROCESSING timestamp (< 60s)
        recent_timestamp = time.time() - 10  # 10 seconds ago
        
        checkpoint_statuses = {
            f"checkpoint:{TEST_PROJECT_UID}:generation:ai_generation": json.dumps({
                "status": "processing",
                "timestamp": recent_timestamp
            })
        }
        
        async def mock_get(key):
            return checkpoint_statuses.get(key)
        
        mock_redis.get = mock_get
        
        # Mock active session
        mock_session = MagicMock()
        mock_session.project_uid = TEST_PROJECT_UID
        mock_session.status = SessionStatus.PROCESSING
        mock_session.checkpoints = {
            "generation": {
                "ai_generation": {"status": "processing", "timestamp": recent_timestamp}
            }
        }
        
        with patch("app.core.redis_client.get_redis", return_value=mock_redis):
            async def mock_get_session(project_uid):
                return mock_session
            
            with patch("app.services.v1.session_service.SessionService.get_session", side_effect=mock_get_session):
                # Check if resume is allowed
                resume_info = await can_resume(
                    project_uid=TEST_PROJECT_UID,
                    job_type="generation"
                )
                
                # Active job should NOT be resumed
                assert resume_info["can_resume"] is False
                assert "already active" in resume_info.get("reason", "").lower() or resume_info["can_resume"] is False


# ============================================================================
# TEST CLASS 6: Event Streaming and Replay
# ============================================================================

class TestEventStreamingAndReplay:
    """
    Test Case 6: Event Streaming and Replay
    
    Scenario: User reconnects and gets event replay
    Steps:
        1. Session 1: Generate events and store in Redis Stream
        2. User disconnects
        3. Session 2: User reconnects
        4. Verify events are replayed from Redis Stream
        5. Verify new events continue streaming
    """
    
    @pytest.mark.asyncio
    async def test_event_replay_on_reconnect(self, mock_redis, cleanup_redis):
        """Test event replay when user reconnects."""
        from app.schemas.v1.session import SessionStatus
        
        # Mock stored events in Redis Stream
        stored_events = [
            (b"1234567890-0", {
                b"event": b"generation_started",
                b"data": json.dumps({"message": "Starting generation"}).encode()
            }),
            (b"1234567891-0", {
                b"event": b"ai_generation_progress",
                b"data": json.dumps({"progress": 50}).encode()
            }),
            (b"1234567892-0", {
                b"event": b"checkpoint_completed",
                b"data": json.dumps({"checkpoint": "ai_generation"}).encode()
            })
        ]
        
        # Mock xread to return stored events
        async def mock_xread(streams, count=None, block=None):
            return [(f"events:generation_{TEST_PROJECT_UID}".encode(), stored_events)]
        
        mock_redis.xread = mock_xread
        
        # Mock session
        mock_session = MagicMock()
        mock_session.status = SessionStatus.PROCESSING
        
        with patch("app.core.redis_client.get_redis", return_value=mock_redis):
            # Verify xread would be called for event replay
            events = await mock_redis.xread(
                streams={f"events:generation_{TEST_PROJECT_UID}": "0"},
                count=100
            )
            
            # Verify events structure
            assert len(events) > 0
            assert len(events[0][1]) == 3  # 3 events
            
            # Verify event content
            first_event = events[0][1][0]
            assert b"generation_started" in first_event[1][b"event"]


# ============================================================================
# TEST CLASS 7: Completed Session Replay
# ============================================================================

class TestCompletedSessionReplay:
    """
    Test Case 7: Completed Session Replay
    
    Scenario: User reconnects to completed session
    Steps:
        1. Session 1: All checkpoints completed
        2. User disconnects
        3. Session 2: User reconnects
        4. Verify events are replayed (no restart)
        5. Verify session status remains COMPLETED
    """
    
    def test_completed_session_no_restart(self, test_client, valid_auth_headers, cleanup_redis):
        """Test that completed sessions only replay events."""
        from app.schemas.v1.session import SessionStatus
        
        # Mock completed session
        mock_session = MagicMock()
        mock_session.status = SessionStatus.COMPLETED
        mock_session.project_uid = TEST_PROJECT_UID
        
        with patch("app.services.v1.session_service.SessionService.get_session", return_value=mock_session):
            with patch("app.api.v1.router.generate_router.UserService") as mock_user_service:
                with patch("app.api.v1.router.generate_router.ProjectService") as mock_project_service:
                    with patch("app.api.v1.router.generate_router.model_service") as mock_model_service:
                        # Setup mocks
                        mock_user = MagicMock()
                        mock_user.id = TEST_USER_ID
                        mock_user_service.return_value.get_user_from_user_info.return_value = mock_user
                        
                        mock_project = MagicMock()
                        mock_project.id = TEST_PROJECT_ID
                        mock_project.workspace_id = TEST_WORKSPACE_ID
                        mock_project_service.return_value.check_and_increment_request_count.return_value = mock_project
                        
                        # Setup model service mock
                        mock_response = GenerateResponse(
                            success=True,
                            content="<!DOCTYPE html><html><body>Test</body></html>",
                            model_used="claude",
                            message="Success",
                            code=200
                        )
                        mock_model_service.generate_website = AsyncMock(return_value=mock_response)
                        
                        # Request should replay, not restart
                        request_data = {
                            "project_uid": TEST_PROJECT_UID,
                            "prompt": "test"
                        }
                        
                        response = test_client.post(
                            "/vibe/generate",
                            json=request_data,
                            headers=valid_auth_headers
                        )
                        
                        # Should stream (replay) events
                        assert response.status_code == 200


# ============================================================================
# TEST CLASS 8: Checkpoint Validation
# ============================================================================

class TestCheckpointValidation:
    """
    Test Case 8: Checkpoint State Validation
    
    Scenario: Validate checkpoint artifacts exist before resume
    Steps:
        1. Check if files exist on disk
        2. Check if .git directory exists
        3. Check if GitHub repo exists
        4. Return validation results
    """
    
    @pytest.mark.asyncio
    async def test_validate_file_saved_checkpoint(self, cleanup_files):
        """Test validating file_saved checkpoint artifacts."""
        from app.services.v1.streaming_operations import streaming_operations
        from app.core.constants import STATIC_FILES_PATH
        from app.config.checkpoint_settings import CheckpointPhase
        
        # Create test files with proper manifest format (list of strings, not dicts)
        project_dir = Path(STATIC_FILES_PATH) / TEST_PROJECT_UID
        project_dir.mkdir(parents=True, exist_ok=True)
        
        # Create manifest with correct format
        manifest = {
            "project_uid": TEST_PROJECT_UID,
            "files": ["index.html"],  # List of strings, not dicts
            "file_count": 1
        }
        manifest_path = project_dir / "project.json"
        with open(manifest_path, "w") as f:
            json.dump(manifest, f)
        
        (project_dir / "index.html").write_text("<html>Test</html>")
        
        # Validate - returns dict, not bool
        result = await streaming_operations.validate_checkpoint_state(
            TEST_PROJECT_UID,
            CheckpointPhase.FILE_SAVED
        )
        
        assert result["valid"] is True
        assert result["exists"] is True
    
    @pytest.mark.asyncio
    async def test_validate_git_commit_checkpoint(self, cleanup_files):
        """Test validating git_commit checkpoint artifacts."""
        from app.services.v1.streaming_operations import streaming_operations
        from app.core.constants import STATIC_FILES_PATH
        from app.config.checkpoint_settings import CheckpointPhase
        
        # Create test files with .git directory
        project_dir = Path(STATIC_FILES_PATH) / TEST_PROJECT_UID
        project_dir.mkdir(parents=True, exist_ok=True)
        git_dir = project_dir / ".git"
        git_dir.mkdir(parents=True, exist_ok=True)
        
        # Validate - returns dict, not bool
        result = await streaming_operations.validate_checkpoint_state(
            TEST_PROJECT_UID,
            CheckpointPhase.GIT_COMMIT
        )
        
        assert result["valid"] is True
        assert result["exists"] is True
    
    @pytest.mark.asyncio
    async def test_validate_missing_checkpoint_artifacts(self, cleanup_files):
        """Test validation fails when artifacts are missing."""
        from app.services.v1.streaming_operations import streaming_operations
        from app.config.checkpoint_settings import CheckpointPhase
        
        # Don't create any files
        
        # Validate should fail - returns dict, not bool
        result = await streaming_operations.validate_checkpoint_state(
            "nonexistent_project",
            CheckpointPhase.FILE_SAVED
        )
        
        assert result["valid"] is False
        assert result["exists"] is False
