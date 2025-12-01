# Generation Service Checkpoint Tests

Comprehensive test suite for streaming generation service checkpoint, retry, and resume functionality.

## Quick Start (Docker)

```bash
# 1. Start Docker services
docker-compose up -d

# 2. Run all generation tests
docker-compose exec app pytest app/tests/v1/generation/ -v

# 3. Run specific test class
docker-compose exec app pytest app/tests/v1/generation/test_generation_checkpoints.py::TestCheckpointRetryLogic -v

# 4. Run with coverage
docker-compose exec app pytest app/tests/v1/generation/ --cov --cov-report=term-missing

# 5. Cleanup
docker-compose down
```

## Quick Start (Local)

```bash
# 1. Ensure Redis and PostgreSQL are running
redis-cli ping  # Should return: PONG

# 2. Install dependencies
cd server && pip install -r requirements.txt

# 3. Run tests
pytest app/tests/v1/generation/ -v

# 4. Run with coverage
pytest app/tests/v1/generation/ --cov --cov-report=html
```

## Test Files

### 1. `test_generation_checkpoints.py`
Integration tests for checkpoint functionality:
- **Normal Execution Flow**: All checkpoints succeed
- **Retry Logic**: Temporary failures with automatic retry
- **Resume Logic**: Resume from failed checkpoints
- **Crash Recovery**: Recover from worker crashes
- **Active Job Protection**: Prevent duplicate processing
- **Event Streaming**: Event replay on reconnect
- **Checkpoint Validation**: Validate checkpoint artifacts

### 2. `test_streaming_operations.py`
Unit tests for individual operations:
- File save operations
- Git commit operations
- GitHub deployment operations
- State recovery from disk
- Checkpoint validation
- Error handling

## Running Tests

### Option 1: Run Tests Inside Docker Container (Recommended)

#### Step 1: Start Docker Services
```bash
# Start all services (Redis, PostgreSQL, App)
docker-compose up -d

# Wait for services to be healthy (check logs)
docker-compose logs -f app
```

#### Step 2: Run Tests in Docker Container
```bash
# Run all generation tests
docker-compose exec app pytest app/tests/v1/generation/ -v

# Run with coverage
docker-compose exec app pytest app/tests/v1/generation/ --cov=app.services.v1.streaming_service --cov=app.services.v1.streaming_operations --cov-report=term-missing

# Run specific test class
docker-compose exec app pytest app/tests/v1/generation/test_generation_checkpoints.py::TestCheckpointRetryLogic -v

# Run specific test
docker-compose exec app pytest app/tests/v1/generation/test_generation_checkpoints.py::TestJobCrashRecovery::test_crash_recovery_with_stale_processing -v -s
```

#### Step 3: View Test Results
```bash
# Follow test execution with detailed output
docker-compose exec app pytest app/tests/v1/generation/ -v -s

# Generate HTML coverage report
docker-compose exec app pytest app/tests/v1/generation/ --cov=app.services.v1.streaming_service --cov=app.services.v1.streaming_operations --cov-report=html

# Copy coverage report to host (if needed)
docker cp vibe-app:/app/htmlcov ./htmlcov
```

#### Step 4: Cleanup After Tests
```bash
# View test cleanup logs
docker-compose exec app pytest app/tests/v1/generation/ -v --log-cli-level=INFO

# Stop services
docker-compose down

# Remove test data volumes (optional)
docker-compose down -v
```

### Option 2: Run Tests Locally (Without Docker)

#### Prerequisites
- Python 3.11+
- Redis running on localhost:6379
- PostgreSQL running on localhost:5432

#### Install Dependencies
```bash
cd server
pip install -r requirements.txt
```

#### Run Tests Locally
```bash
# Run all generation tests
pytest app/tests/v1/generation/ -v

# Run specific test class
pytest app/tests/v1/generation/test_generation_checkpoints.py::TestCheckpointNormalExecution -v

# Run specific test
pytest app/tests/v1/generation/test_generation_checkpoints.py::TestCheckpointRetryLogic::test_file_save_retry_on_temporary_failure -v

# Run with coverage
pytest app/tests/v1/generation/ --cov=app.services.v1.streaming_service --cov=app.services.v1.streaming_operations --cov-report=html
```

### Option 3: Run Tests in Separate Docker Container

```bash
# Build test container
docker build -t vibe-tests -f Dockerfile .

# Run tests in isolated container
docker run --rm \
  --network vibebuilder-network \
  -e REDIS_HOST=redis \
  -e DATABASE_URL=postgresql://user:pass@db:5432/vibebuilder \
  vibe-tests \
  pytest app/tests/v1/generation/ -v

# Run with volume mount for live code changes
docker run --rm \
  --network vibebuilder-network \
  -v $(pwd)/server/app:/app/app \
  -e REDIS_HOST=redis \
  vibe-tests \
  pytest app/tests/v1/generation/ -v
```

## Test Coverage

### Checkpoint Phases Tested
- ✅ `ai_generation` - AI website generation
- ✅ `file_saved` - File save to disk (with retry)
- ✅ `git_commit` - Git commit and push (with retry)
- ✅ `deployment` - Vercel deployment (with retry)

### Scenarios Covered
1. **Normal Flow**
   - All checkpoints succeed sequentially
   - Session status: QUEUED → PROCESSING → COMPLETED

2. **Retry Scenarios**
   - File save failure → Retry 2 times → Success
   - Git commit failure → Retry 2 times → Success
   - Deployment failure → Retry 1 time → Success

3. **Resume Scenarios**
   - Fail at `git_commit` → Resume from `git_commit`
   - Fail at `deployment` → Resume from `deployment`
   - Skip completed checkpoints (`ai_generation`, `file_saved`)

4. **Crash Recovery**
   - Worker crashes during `git_commit` (PROCESSING status)
   - Stale timestamp detected (> 60s)
   - Resume from `git_commit` checkpoint
   - Recover files from disk via manifest

5. **Edge Cases**
   - Active job protection (fresh PROCESSING)
   - Completed session replay (no restart)
   - Event streaming and replay
   - Missing checkpoint artifacts

## Test Data

### Test Project Configuration
```python
TEST_PROJECT_UID = "test_generation_checkpoint"
TEST_PROJECT_ID = 1
TEST_USER_ID = 34
TEST_WORKSPACE_ID = 1
```

### Mock Redis Events
Events stored in Redis Stream for replay:
- `generation_started`
- `ai_generation_progress`
- `checkpoint_completed`
- `file_saved`
- `git_committed`
- `deployment_completed`

## Fixtures

### `test_client`
FastAPI TestClient for API endpoint testing

### `mock_redis`
Mock Redis client with pub/sub support

### `valid_auth_headers`
JWT authentication headers for API requests

### `cleanup_redis`
Auto-cleanup Redis keys after tests

### `cleanup_files`
Auto-cleanup test files from disk

## Expected Test Results

All tests should pass with:
- ✅ Checkpoint retry logic working
- ✅ Resume detection accurate
- ✅ Crash recovery functional
- ✅ State recovery from disk successful
- ✅ Event replay on reconnect
- ✅ Active job protection enabled

## Debugging Failed Tests

### Debug Tests in Docker

#### 1. Check Container Logs
```bash
# View app container logs
docker-compose logs -f app

# View Redis logs
docker-compose logs -f redis

# View all logs
docker-compose logs -f
```

#### 2. Access Docker Container Shell
```bash
# Open bash in running container
docker-compose exec app bash

# Inside container, run tests with debugging
pytest app/tests/v1/generation/ -v -s --pdb

# Check Python environment
python --version
pip list | grep pytest

# Check Redis connection from container
redis-cli -h redis ping
```

#### 3. Check Test Files Created in Docker
```bash
# List test files in container
docker-compose exec app ls -la /app/app/core/static/test_generation_checkpoint/

# Check manifest file
docker-compose exec app cat /app/app/core/static/test_generation_checkpoint/project.json

# Check git directory
docker-compose exec app ls -la /app/app/core/static/test_generation_checkpoint/.git/
```

#### 4. Check Checkpoint Status in Redis
```bash
# Connect to Redis in Docker
docker-compose exec redis redis-cli

# Inside redis-cli:
get "checkpoint:test_generation_checkpoint:generation:file_saved"
keys "checkpoint:test_generation_checkpoint:*"
keys "session:test_generation_checkpoint"
```

### Debug Tests Locally

### Check Redis Connection
```bash
redis-cli ping
# Should return: PONG
```

### Check Test Files Created
```bash
ls -la app/core/static/test_generation_checkpoint/
# Should show: index.html, project.json, .git/
```

### Check Checkpoint Status in Redis
```bash
redis-cli get "checkpoint:test_generation_checkpoint:generation:file_saved"
# Should return: {"status": "completed", "timestamp": ...}
```

### Enable Debug Logging
```python
import logging
logging.basicConfig(level=logging.DEBUG)
```

## Troubleshooting Common Issues

### Issue 1: Tests Fail with "Connection Refused" to Redis

**Symptoms:**
```
redis.exceptions.ConnectionError: Error connecting to redis:6379
```

**Solution:**
```bash
# Check if Redis is running
docker-compose ps

# Restart Redis
docker-compose restart redis

# Check Redis health
docker-compose exec redis redis-cli ping

# In tests, verify Redis host
docker-compose exec app env | grep REDIS
```

### Issue 2: Import Errors (pytest_asyncio, fastapi)

**Symptoms:**
```
Import "pytest_asyncio" could not be resolved
```

**Solution:**
These are IDE warnings only. Tests run fine in Docker:
```bash
# Verify packages installed in Docker
docker-compose exec app pip list | grep pytest
docker-compose exec app pip list | grep fastapi

# Reinstall if needed
docker-compose exec app pip install -r requirements.txt
```

### Issue 3: Test Files Not Cleaned Up

**Symptoms:**
```
FileExistsError: Directory already exists
```

**Solution:**
```bash
# Manually clean test files in Docker
docker-compose exec app rm -rf /app/app/core/static/test_*

# Or restart container (clears non-volume data)
docker-compose restart app
```

### Issue 4: Checkpoint Tests Timeout

**Symptoms:**
```
TimeoutError: Test exceeded maximum duration
```

**Solution:**
```bash
# Check container resources
docker stats vibe-app

# Increase timeout in pytest.ini
docker-compose exec app bash -c "echo 'timeout = 300' >> pytest.ini"

# Run with longer timeout
docker-compose exec app pytest app/tests/v1/generation/ -v --timeout=300
```

### Issue 5: Database Connection Errors

**Symptoms:**
```
sqlalchemy.exc.OperationalError: could not connect to server
```

**Solution:**
```bash
# Check database service
docker-compose ps db

# Check database logs
docker-compose logs db

# Restart database
docker-compose restart db

# Wait for database to be ready
docker-compose exec app bash -c "until pg_isready -h db; do sleep 1; done"
```

### Issue 6: Permission Denied When Writing Files

**Symptoms:**
```
PermissionError: [Errno 13] Permission denied: '/app/app/core/static/...'
```

**Solution:**
```bash
# Check directory permissions in container
docker-compose exec app ls -la /app/app/core/

# Fix permissions
docker-compose exec app chmod -R 777 /app/app/core/static/

# Or run as root (temporary)
docker-compose exec -u root app pytest app/tests/v1/generation/ -v
```

### Issue 7: Stale Test Data Causing Failures

**Symptoms:**
```
AssertionError: Expected status='completed' but got 'failed'
```

**Solution:**
```bash
# Clear Redis test data
docker-compose exec redis redis-cli FLUSHDB

# Clear test files
docker-compose exec app rm -rf /app/app/core/static/test_*

# Restart services
docker-compose restart

# Re-run tests
docker-compose exec app pytest app/tests/v1/generation/ -v
```

### Issue 8: Docker Compose Network Issues

**Symptoms:**
```
docker: network vibebuilder-network not found
```

**Solution:**
```bash
# Remove old networks
docker network prune

# Recreate network
docker-compose down
docker-compose up -d

# Verify network
docker network ls | grep vibebuilder
```

## Integration with CI/CD

### Docker Compose in CI/CD

#### GitHub Actions Example
```yaml
name: Run Tests

on: [push, pull_request]

jobs:
  test:
    runs-on: ubuntu-latest
    
    steps:
      - uses: actions/checkout@v3
      
      - name: Create .env file
        run: |
          echo "DATABASE_URL=postgresql://postgres:postgres@db:5432/vibebuilder" > .env
          echo "REDIS_HOST=redis" >> .env
          echo "REDIS_PORT=6379" >> .env
      
      - name: Build Docker images
        run: docker-compose build
      
      - name: Start services
        run: docker-compose up -d
      
      - name: Wait for services
        run: |
          docker-compose exec -T app bash -c "until redis-cli -h redis ping; do sleep 1; done"
          sleep 10
      
      - name: Run tests
        run: |
          docker-compose exec -T app pytest app/tests/v1/generation/ -v --cov --cov-report=xml
      
      - name: Upload coverage
        uses: codecov/codecov-action@v3
        with:
          file: ./coverage.xml
      
      - name: Cleanup
        run: docker-compose down -v
```

### GitLab CI Example
```yaml
test:
  image: docker:latest
  services:
    - docker:dind
  script:
    - docker-compose up -d
    - docker-compose exec -T app pytest app/tests/v1/generation/ -v
    - docker-compose down -v
```

### Jenkins Pipeline Example
```groovy
pipeline {
    agent any
    
    stages {
        stage('Test') {
            steps {
                sh 'docker-compose up -d'
                sh 'docker-compose exec -T app pytest app/tests/v1/generation/ -v --cov'
            }
        }
    }
    
    post {
        always {
            sh 'docker-compose down -v'
        }
    }
}
```

## Manual Testing Scenarios

After automated tests pass, manually test:

1. **Start Generation → Kill Worker → Resume**
   ```bash
   # Terminal 1: Start generation
   curl -X POST http://localhost:8000/vibe/generate \
     -H "Authorization: Bearer $TOKEN" \
     -d '{"project_uid": "test123", "prompt": "landing page"}'
   
   # Terminal 2: Kill worker
   ps aux | grep generation_worker
   kill -9 <PID>
   
   # Terminal 1: Reconnect (should resume)
   curl -X POST http://localhost:8000/vibe/generate \
     -H "Authorization: Bearer $TOKEN" \
     -d '{"project_uid": "test123", "prompt": "landing page"}'
   ```

2. **Simulate Network Error During Git Push**
   - Disconnect network
   - Trigger generation
   - Watch retry logic attempt 2 times
   - Reconnect network
   - Should succeed on retry

3. **Simulate Vercel Deployment Failure**
   - Use invalid Vercel token
   - Trigger generation
   - Watch deployment fail after 1 retry
   - Fix token and resume
   - Should deploy successfully

## Related Tests

- `app/tests/v1/context/test_context_checkpoints.py` - Context service checkpoint tests (similar pattern)
- `app/tests/v1/project/` - Project service tests
- `app/tests/v1/workspace/` - Workspace tests

## Contributing

When adding new checkpoint phases:
1. Add test in `TestCheckpointNormalExecution`
2. Add retry test in `TestCheckpointRetryLogic`
3. Add resume test in `TestCheckpointResumeLogic`
4. Add crash recovery test in `TestJobCrashRecovery`
5. Update this README

## Questions?

Contact the backend team or check:
- `CHECKPOINT_OPERATIONS_REFACTOR.md` - Refactoring documentation
- `checkpoint_settings.py` - Checkpoint configuration
- `retry_helper.py` - Retry logic implementation
- `resume_helper.py` - Resume detection logic
