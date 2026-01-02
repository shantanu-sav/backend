# Fly.io Backend Deployment

Simple backend deployment module for deploying FastAPI applications to Fly.io from GitHub repositories.

## Overview

This module provides:
- **Simple API endpoint** to deploy backend applications
- **GitHub integration** - automatically clones and deploys from GitHub
- **Flexible configuration** - supports development, staging, and production environments
- **Automatic Dockerfile generation** - creates Dockerfile if not present
- **Database tracking** - stores deployment status in the database

## Architecture

```
User Request (project_uid)
    ↓
API Endpoint (/fly/projects/{project_uid}/deploy)
    ↓
Get GitHub Repository URL from project
    ↓
Clone Repository to Temporary Directory
    ↓
Extract Backend Folder
    ↓
Generate Dockerfile & fly.toml (if needed)
    ↓
Deploy to Fly.io using flyctl
    ↓
Update Database with Deployment Status
    ↓
Return App URL & Status
```

## Setup

### 1. Install Fly CLI (flyctl)

```bash
# Install on Linux/Mac
curl -L https://fly.io/install.sh | sh

# Install on Windows
iwr https://fly.io/install.ps1 -useb | iex
```

### 2. Authenticate with Fly.io

```bash
flyctl auth login
```

### 3. Get Fly.io API Token

```bash
flyctl auth token
```

### 4. Configure Environment Variables

Add to your `.env` file:

```bash
# Fly.io Configuration
FLY_API_TOKEN=your_fly_api_token_here
```

## API Endpoints

### 1. Deploy Backend

**POST** `/fly/projects/{project_uid}/deploy`

Deploy backend application to Fly.io.

**Request Body:**
```json
{
  "branch": "main",
  "backend_folder": "backend",
  "environment": "production"
}
```

**Parameters:**
- `branch` (optional): Git branch to deploy (default: "main")
- `backend_folder` (optional): Folder containing backend code (default: "backend")
- `environment` (optional): Deployment environment - "development", "staging", or "production" (default: "production")

**Response:**
```json
{
  "success": true,
  "message": "Backend deployed successfully to Fly.io",
  "app_name": "abc123-backend-production",
  "app_url": "https://abc123-backend-production.fly.dev",
  "deployment_id": 1
}
```

**Example:**
```bash
curl -X POST "http://localhost:8000/fly/projects/abc123/deploy" \
  -H "Authorization: Bearer YOUR_JWT_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "branch": "main",
    "backend_folder": "backend",
    "environment": "production"
  }'
```

### 2. Get Deployment Status

**GET** `/fly/projects/{project_uid}/deployment-status`

Get current deployment status for a project.

**Response:**
```json
{
  "success": true,
  "deployment_exists": true,
  "deployment_id": 1,
  "status": "deployed",
  "deployment_type": "production",
  "github_repo_url": "https://github.com/user/repo.git",
  "dev_url": null,
  "prod_url": "https://abc123-backend-production.fly.dev",
  "last_commit": "Updated API endpoints",
  "git_status": "clean"
}
```

### 3. Delete Deployment

**DELETE** `/fly/projects/{project_uid}/deployment`

Mark deployment as inactive in database. Note: This doesn't delete the Fly.io app itself.

**Response:**
```json
{
  "success": true,
  "message": "Deployment marked as inactive",
  "note": "To delete the Fly.io app, run: flyctl apps destroy <app-name>"
}
```

## Project Structure Requirements

Your GitHub repository should have this structure:

```
your-repo/
├── backend/              # Backend folder (configurable)
│   ├── app/
│   │   ├── main.py      # FastAPI app entry point
│   │   ├── config.py
│   │   └── ...
│   ├── requirements.txt  # Python dependencies
│   └── Dockerfile       # Optional (auto-generated if missing)
└── ...
```

### Backend Requirements

1. **requirements.txt** - Must include at minimum:
```txt
fastapi
uvicorn[standard]
```

2. **FastAPI Entry Point** - Should be in `app/main.py` or similar location

3. **Port** - Application should listen on port 8000 (configurable)

## Dockerfile Generation

If your backend doesn't have a Dockerfile, one will be automatically generated:

```dockerfile
FROM python:3.11-slim

WORKDIR /app

# Copy requirements and install dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY . .

# Expose port
EXPOSE 8000

# Run the application
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
```

## fly.toml Configuration

A `fly.toml` configuration is automatically generated with environment-specific settings:

**Development:**
- Memory: 256MB
- CPUs: 1
- Auto-stop: Enabled (to save costs)
- Min machines: 0

**Staging:**
- Memory: 512MB
- CPUs: 1
- Auto-stop: Disabled
- Min machines: 1

**Production:**
- Memory: 1024MB
- CPUs: 2
- Auto-stop: Disabled
- Min machines: 2

## Usage Examples

### Deploy Production Backend

```python
import requests

response = requests.post(
    "http://localhost:8000/fly/projects/abc123/deploy",
    headers={"Authorization": "Bearer YOUR_TOKEN"},
    json={
        "branch": "main",
        "backend_folder": "backend",
        "environment": "production"
    }
)

result = response.json()
if result['success']:
    print(f"Deployed to: {result['app_url']}")
```

### Deploy Staging Backend

```python
response = requests.post(
    "http://localhost:8000/fly/projects/abc123/deploy",
    headers={"Authorization": "Bearer YOUR_TOKEN"},
    json={
        "branch": "develop",
        "backend_folder": "backend",
        "environment": "staging"
    }
)
```

### Check Deployment Status

```python
response = requests.get(
    "http://localhost:8000/fly/projects/abc123/deployment-status",
    headers={"Authorization": "Bearer YOUR_TOKEN"}
)

status = response.json()
print(f"Status: {status['status']}")
print(f"URL: {status['prod_url']}")
```

## Database Schema

Deployment information is stored in the `deployments` table:

```python
class Deployment:
    id: int
    project_id: int
    deployment_type: DeploymentType  # DEVELOPMENT, STAGING, PRODUCTION
    status: DeploymentStatus  # PENDING, BUILDING, DEPLOYED, FAILED, INACTIVE
    github_repo_url: str
    prod_connection_string: str  # Fly.io app URL
    dev_connection_string: str
    last_commit_hash: str
    last_commit_message: str
```

## Error Handling

Common errors and solutions:

### 1. flyctl not installed
```
Error: "flyctl is not installed"
Solution: Install Fly CLI - https://fly.io/docs/hands-on/install-flyctl/
```

### 2. Invalid API token
```
Error: "Fly.io deployer not available"
Solution: Set FLY_API_TOKEN environment variable
```

### 3. Backend folder not found
```
Error: "Backend folder 'backend' not found in repository"
Solution: Specify correct backend_folder in request or ensure folder exists
```

### 4. GitHub clone failed
```
Error: "Failed to clone repository"
Solution: Check GitHub URL and ensure repository is accessible
```

## Deployment Flow

1. **Validation**: Check flyctl is installed and API token is configured
2. **Clone**: Clone GitHub repository to temporary directory
3. **Validate**: Check backend folder exists
4. **Generate**: Create Dockerfile and fly.toml if needed
5. **App Creation**: Create Fly.io app or verify it exists
6. **Deploy**: Run `flyctl deploy --remote-only`
7. **Update DB**: Store deployment status and URL
8. **Cleanup**: Remove temporary directory

## Monitoring

View your deployed applications:

```bash
# List all apps
flyctl apps list

# View app status
flyctl status -a <app-name>

# View logs
flyctl logs -a <app-name>

# Open app in browser
flyctl open -a <app-name>
```

## Cost Management

Fly.io pricing is usage-based:

- **Development**: Auto-stop enabled - costs only when running
- **Staging**: Minimal resources - ~$3-5/month
- **Production**: Higher resources - ~$10-20/month

To minimize costs:
- Use development environment for testing
- Set appropriate auto-stop/auto-start settings
- Monitor with `flyctl status`

## Limitations

1. **No Automatic Deletions**: API doesn't delete Fly.io apps (use `flyctl apps destroy`)
2. **Single Backend Folder**: Only supports one backend folder per deployment
3. **Synchronous Deployment**: Deployment blocks until complete (5-10 minutes)
4. **No Rollback**: No built-in rollback mechanism (redeploy previous branch)

## Future Enhancements

- [ ] Async deployment with status polling
- [ ] Automatic rollback on failed deployments
- [ ] Multi-region deployments
- [ ] Custom domain configuration
- [ ] Environment variable management
- [ ] Database integration (Postgres)
- [ ] Health check configuration

## Support

For issues related to:
- **Fly.io platform**: https://fly.io/docs
- **This module**: Check logs at `fly_deploy.log`
- **API errors**: Check application logs

## License

Part of Vibe Coder Backend - Internal use only
