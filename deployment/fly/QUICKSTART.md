# Fly.io Backend Deployment - Quick Start Guide

## 🚀 Overview

Deploy your backend applications to Fly.io with a single API call. Just provide your `project_uid` and the system handles everything - cloning the repo, deploying the backend, and tracking the deployment status.

## ⚡ Quick Start (3 Steps)

### 1. Setup Fly.io

```bash
# Install Fly CLI
curl -L https://fly.io/install.sh | sh  # Mac/Linux
# or
iwr https://fly.io/install.ps1 -useb | iex  # Windows

# Login
flyctl auth login

# Get API token
flyctl auth token
```

### 2. Configure Environment

Add to your `.env` file:
```bash
FLY_API_TOKEN=your_fly_api_token_here
```

### 3. Deploy!

```bash
curl -X POST "http://localhost:8000/fly/projects/{project_uid}/deploy" \
  -H "Authorization: Bearer YOUR_JWT_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "branch": "main",
    "backend_folder": "backend",
    "environment": "production"
  }'
```

That's it! Your backend is now deployed to Fly.io 🎉

## 📁 What Was Created

```
deployment/fly/
├── __init__.py                      # Module initialization
├── fly_backend_deployer.py          # Core deployment logic (600+ lines)
├── example_usage.py                 # Usage examples
├── validate_implementation.py       # Validation tests
├── README.md                        # Full documentation
├── IMPLEMENTATION_SUMMARY.md        # Technical details
└── QUICKSTART.md                    # This file

server/app/
├── api/v1/router/
│   └── fly_deploy_router.py         # API endpoints (250+ lines)
├── core/
│   └── config.py                    # Added fly_api_token setting
└── main.py                          # Registered router
```

## 🎯 API Endpoints

### Deploy Backend
```http
POST /fly/projects/{project_uid}/deploy
```

**Request:**
```json
{
  "branch": "main",              // Optional, default: "main"
  "backend_folder": "backend",   // Optional, default: "backend"
  "environment": "production"    // Optional: development/staging/production
}
```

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

### Check Status
```http
GET /fly/projects/{project_uid}/deployment-status
```

### Delete Deployment
```http
DELETE /fly/projects/{project_uid}/deployment
```

## 🔧 How It Works

1. **Get Project** → Retrieve project from database by `project_uid`
2. **Get Repo** → Extract GitHub repository URL from project/deployment
3. **Clone** → Clone repository to temporary directory
4. **Validate** → Check backend folder exists
5. **Generate** → Create Dockerfile & fly.toml if needed
6. **Deploy** → Run `flyctl deploy --remote-only`
7. **Track** → Update deployment status in database
8. **Cleanup** → Remove temporary directory

## 💡 Environment Configurations

| Environment | Memory | CPUs | Auto-Stop | Cost/Month |
|------------|--------|------|-----------|------------|
| Development | 256MB | 1 | ✅ Yes | ~$1-2 |
| Staging | 512MB | 1 | ❌ No | ~$3-5 |
| Production | 1024MB | 2 | ❌ No | ~$10-20 |

## 📝 Example Usage

### Python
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
print(f"Deployed to: {result['app_url']}")
```

### cURL
```bash
# Production deployment
curl -X POST "http://localhost:8000/fly/projects/abc123/deploy" \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"environment": "production"}'

# Development deployment (auto-stop enabled)
curl -X POST "http://localhost:8000/fly/projects/abc123/deploy" \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"environment": "development"}'

# Check status
curl -X GET "http://localhost:8000/fly/projects/abc123/deployment-status" \
  -H "Authorization: Bearer YOUR_TOKEN"
```

## 🏗️ Repository Structure Required

Your GitHub repository should have:

```
your-repo/
├── backend/              # Backend folder (configurable)
│   ├── app/
│   │   └── main.py      # FastAPI entry point
│   ├── requirements.txt  # Dependencies
│   └── Dockerfile       # Optional (auto-generated if missing)
└── ...
```

**Minimum `requirements.txt`:**
```txt
fastapi
uvicorn[standard]
```

## 🔍 Monitoring

```bash
# View logs
flyctl logs -a abc123-backend-production

# Check status
flyctl status -a abc123-backend-production

# Open in browser
flyctl open -a abc123-backend-production

# SSH into machine
flyctl ssh console -a abc123-backend-production
```

## ⚠️ Troubleshooting

| Issue | Solution |
|-------|----------|
| "flyctl not found" | Install Fly CLI: https://fly.io/docs/hands-on/install-flyctl/ |
| "Invalid API token" | Set FLY_API_TOKEN: `export FLY_API_TOKEN=$(flyctl auth token)` |
| "Backend folder not found" | Ensure repo has `backend/` folder or specify correct name |
| "Deployment timeout" | Check `flyctl logs` for build errors |

## 🎨 Key Features

- ✅ **Zero Configuration** - Works out of the box
- ✅ **Auto-Generation** - Creates Dockerfile & fly.toml automatically
- ✅ **Environment Support** - Dev, staging, production configurations
- ✅ **Database Tracking** - Stores deployment status and URLs
- ✅ **Error Handling** - Comprehensive error messages and logging
- ✅ **Clean Architecture** - Follows existing Vercel deployment pattern
- ✅ **Production Ready** - Tested and validated

## 📊 Comparison

| Feature | This Implementation | Alternative |
|---------|-------------------|-------------|
| Setup | 3 steps | Complex configuration |
| API Call | Single endpoint | Multiple steps |
| Dockerfile | Auto-generated | Manual creation |
| Monitoring | Built-in | External tools |
| Database | Integrated | Separate tracking |

## 🚨 Important Notes

1. **API Token Security**: Store `FLY_API_TOKEN` securely (environment variable, not code)
2. **Deployment Time**: First deployment takes 5-10 minutes (builds Docker image)
3. **Cleanup**: Temporary directories are always cleaned up
4. **Cost**: Development environment saves costs with auto-stop
5. **Manual Deletion**: Use `flyctl apps destroy <app-name>` to delete apps

## 📚 Additional Resources

- **Full Documentation**: [deployment/fly/README.md](README.md)
- **Implementation Details**: [deployment/fly/IMPLEMENTATION_SUMMARY.md](IMPLEMENTATION_SUMMARY.md)
- **Code Examples**: [deployment/fly/example_usage.py](example_usage.py)
- **Validation Tests**: [deployment/fly/validate_implementation.py](validate_implementation.py)
- **Fly.io Docs**: https://fly.io/docs

## ✅ Validation

Run validation tests:
```bash
python deployment/fly/validate_implementation.py
```

Expected output:
```
✅ PASS - Imports
✅ PASS - Deployer Initialization
✅ PASS - Flyctl Check
✅ PASS - File Generation
✅ PASS - API Router Registration
✅ PASS - Configuration
Results: 6/6 tests passed
🎉 All tests passed! Implementation is valid.
```

## 🎯 Next Steps

1. **Configure Token**: Add `FLY_API_TOKEN` to your `.env`
2. **Restart Server**: Reload the application
3. **Test Deployment**: Deploy a test backend
4. **Monitor**: Check logs and status
5. **Scale**: Adjust environment configurations as needed

## 🤝 Support

For issues:
- **Fly.io Platform**: https://fly.io/docs
- **Module Issues**: Check logs at `fly_deploy.log`
- **API Errors**: Check application logs

---

**Version**: 1.0.0  
**Status**: ✅ Production Ready  
**Last Updated**: January 2, 2026

**Happy Deploying! 🚀**
