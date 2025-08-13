# 🚀 Deployment Guide

## Overview

This project uses automated Continuous Deployment (CD) with Fly.io for both staging and production environments.

## 🏗️ Infrastructure

- **Staging**: `vibe-coder-backend-staging.fly.dev` (auto-deployed from `dev` branch)
- **Production**: `vibe-coder-backend.fly.dev` (auto-deployed from `main` branch)

## 📋 Prerequisites

### Required GitHub Secrets

Set these in your repository settings (Settings → Secrets and variables → Actions):

#### Essential Secrets
```
FLY_API_TOKEN              # Fly.io API token for deployments
SECRET_KEY                 # FastAPI secret key for JWT tokens
ADMIN_USERNAME            # Admin user credentials
ADMIN_PASSWORD            # Admin user credentials
```

#### LLM API Keys
```
OPENAI_API_KEY            # OpenAI API access
ANTHROPIC_API_KEY         # Anthropic Claude API access
GOOGLE_API_KEY            # Google AI API access
```

#### Optional Staging-Specific Secrets
```
STAGING_SECRET_KEY        # Dedicated staging secret (falls back to SECRET_KEY)
STAGING_ADMIN_USERNAME    # Staging admin credentials
STAGING_ADMIN_PASSWORD    # Staging admin credentials
STAGING_OPENAI_API_KEY    # Staging OpenAI key
STAGING_ANTHROPIC_API_KEY # Staging Anthropic key
STAGING_GOOGLE_API_KEY    # Staging Google key
```

### Fly.io Setup

1. **Install Fly CLI**:
   ```bash
   curl -L https://fly.io/install.sh | sh
   ```

2. **Login to Fly.io**:
   ```bash
   flyctl auth login
   ```

3. **Create Production App** (if not exists):
   ```bash
   cd server
   flyctl apps create vibe-coder-backend --org personal
   ```

4. **Set Production Secrets**:
   ```bash
   flyctl secrets set --app vibe-coder-backend \
     SECRET_KEY="your-secret-key" \
     ADMIN_USERNAME="admin" \
     ADMIN_PASSWORD="secure-password" \
     OPENAI_API_KEY="your-openai-key" \
     ANTHROPIC_API_KEY="your-anthropic-key" \
     GOOGLE_API_KEY="your-google-key"
   ```

## 🔄 Automated Deployments

### 🧪 Staging Deployment

**Trigger**: Pull Request merge to `dev` branch

```bash
# Create feature branch
git checkout dev
git pull origin dev
git checkout -b feature/new-feature

# Make changes and commit
git add .
git commit -m "feat: new feature"
git push origin feature/new-feature

# Create PR to dev branch and merge it
# Deployment will trigger automatically on PR merge
```

- **App**: `vibe-coder-backend-staging`
- **URL**: https://vibe-coder-backend-staging.fly.dev
- **Auto-creation**: Creates staging app if it doesn't exist
- **Health Check**: Automatic verification after deployment

### 🚀 Production Deployment

**Trigger**: Pull Request merge to `main` branch

```bash
# Create release PR from dev to main
git checkout main
git pull origin main
git checkout -b release/v1.0.0
git merge dev
git push origin release/v1.0.0

# Create PR to main branch and merge it
# Production deployment will trigger automatically on PR merge
```

- **App**: `vibe-coder-backend`
- **URL**: https://vibe-coder-backend.fly.dev
- **Requirements**: Production app must exist
- **Health Check**: Automatic verification after deployment

### 🎯 Manual Deployment

You can trigger manual deployments via GitHub Actions:

1. Go to **Actions** tab in your repository
2. Select **🚀 Deploy to Fly.io** workflow
3. Click **Run workflow**
4. Choose environment: `staging` or `production`

## 🏥 Health Checks

All deployments include automatic health checks:

- **Endpoint**: `/health`
- **Wait Time**: 30 seconds for app startup
- **Failure Action**: Shows logs and fails deployment

### Manual Health Check

```bash
# Staging
curl https://vibe-coder-backend-staging.fly.dev/health

# Production
curl https://vibe-coder-backend.fly.dev/health
```

## 📊 Monitoring

### View Logs

```bash
# Staging
flyctl logs --app vibe-coder-backend-staging

# Production
flyctl logs --app vibe-coder-backend
```

### App Status

```bash
# Staging
flyctl status --app vibe-coder-backend-staging

# Production
flyctl status --app vibe-coder-backend
```

## 🛠️ Manual Deployment

If you need to deploy manually:

```bash
cd server

# Deploy to staging
flyctl deploy --app vibe-coder-backend-staging

# Deploy to production
flyctl deploy --app vibe-coder-backend
```

## 🔧 Troubleshooting

### Common Issues

1. **Health Check Fails**
   - Check application logs: `flyctl logs --app <app-name>`
   - Verify environment variables are set
   - Ensure database connections are working

2. **Secrets Not Set**
   ```bash
   flyctl secrets list --app <app-name>
   flyctl secrets set --app <app-name> KEY=value
   ```

3. **App Not Found**
   ```bash
   flyctl apps list
   flyctl apps create <app-name> --org personal
   ```

### Debug Commands

```bash
# Check app configuration
flyctl config show --app <app-name>

# SSH into running instance
flyctl ssh console --app <app-name>

# View recent deployments
flyctl releases --app <app-name>
```

## 📱 Quick Reference

| Environment | Branch | App Name | URL |
|-------------|--------|----------|-----|
| Staging | `dev` | `vibe-coder-backend-staging` | https://vibe-coder-backend-staging.fly.dev |
| Production | `main` | `vibe-coder-backend` | https://vibe-coder-backend.fly.dev |

### Useful URLs

- **Staging Docs**: https://vibe-coder-backend-staging.fly.dev/docs
- **Production Docs**: https://vibe-coder-backend.fly.dev/docs
- **Fly.io Dashboard**: https://fly.io/dashboard