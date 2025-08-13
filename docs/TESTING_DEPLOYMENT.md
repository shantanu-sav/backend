# 🧪 Testing Deployment Guide

This guide covers how to test the CD workflow and deployment process for both staging and production environments.

## 🚀 Prerequisites

Before testing deployments, ensure you have:

1. **GitHub Secrets configured** (see DEPLOYMENT.md)
2. **Fly.io CLI installed and authenticated**
3. **Production app created**: `vibe-coder-backend`

## 🔧 Setup for Testing

### 1. Verify GitHub Secrets

Check that these secrets are set in your repository:

```bash
# In GitHub repo: Settings → Secrets and variables → Actions
FLY_API_TOKEN
SECRET_KEY
ADMIN_USERNAME
ADMIN_PASSWORD
OPENAI_API_KEY
ANTHROPIC_API_KEY
GOOGLE_API_KEY
```

### 2. Create Production App (if needed)

```bash
cd server
flyctl apps create vibe-coder-backend --org personal
```

### 3. Verify Local Environment

```bash
# Check you're in the right directory
pwd  # Should show: /root/projects/vibe_coder_backend

# Check current branch
git branch --show-current

# Check git status
git status
```

## 🧪 Testing Staging Deployment

### Test 1: Feature Branch → Staging

1. **Create a test feature branch**:
```bash
git checkout dev
git pull origin dev
git checkout -b test/staging-deployment
```

2. **Make a simple test change**:
```bash
# Edit a file to trigger deployment
echo "# Test deployment $(date)" >> server/app/test_deployment.md
git add .
git commit -m "test: staging deployment verification"
git push origin test/staging-deployment
```

3. **Create Pull Request to dev**:
   - Go to GitHub repository
   - Create PR from `test/staging-deployment` → `dev`
   - Title: "Test: Staging Deployment"
   - Merge the PR

4. **Monitor Deployment**:
   - Go to **Actions** tab in GitHub
   - Watch the **🚀 Deploy to Fly.io** workflow
   - Should see **🧪 Deploy to Staging** job running

5. **Verify Staging Deployment**:
```bash
# Check if staging app was created
flyctl apps list | grep staging

# Test staging health endpoint
curl https://vibe-coder-backend-staging.fly.dev/health

# Test staging API docs
curl https://vibe-coder-backend-staging.fly.dev/docs
```

### Test 2: Manual Staging Deployment

1. **Trigger Manual Deployment**:
   - Go to **Actions** tab
   - Click **🚀 Deploy to Fly.io**
   - Click **Run workflow**
   - Select `staging` environment
   - Click **Run workflow**

2. **Monitor and Verify** (same as above)

## 🚀 Testing Production Deployment

### Test 3: Release → Production

1. **Create release branch**:
```bash
git checkout main
git pull origin main
git checkout -b release/test-deployment
git merge dev  # Merge latest dev changes
git push origin release/test-deployment
```

2. **Create Pull Request to main**:
   - Create PR from `release/test-deployment` → `main`
   - Title: "Release: Production Deployment Test"
   - Merge the PR

3. **Monitor Production Deployment**:
   - Watch **🚀 Deploy to Production** job in Actions
   - Should deploy to `vibe-coder-backend` app

4. **Verify Production Deployment**:
```bash
# Test production health
curl https://vibe-coder-backend.fly.dev/health

# Test production API
curl https://vibe-coder-backend.fly.dev/docs

# Check production app status
flyctl status --app vibe-coder-backend
```

## 🔍 Monitoring and Debugging

### Check Deployment Status

```bash
# View apps
flyctl apps list

# Check app status
flyctl status --app vibe-coder-backend-staging
flyctl status --app vibe-coder-backend

# View logs
flyctl logs --app vibe-coder-backend-staging
flyctl logs --app vibe-coder-backend

# Check recent deployments
flyctl releases --app vibe-coder-backend-staging
flyctl releases --app vibe-coder-backend
```

### GitHub Actions Debugging

1. **View Workflow Runs**:
   - Go to **Actions** tab
   - Click on specific workflow run
   - Expand job steps to see details

2. **Common Issues**:
   - **Secrets not set**: Check repository secrets
   - **App not found**: Verify app names in Fly.io
   - **Health check fails**: Check application logs
   - **Permission errors**: Verify FLY_API_TOKEN

## 🧪 Test Scenarios

### Scenario 1: Test Health Check Failure

1. **Temporarily break health endpoint**:
```bash
# Create branch that breaks health endpoint
git checkout -b test/health-failure
# Make a change that would break the /health endpoint
# Push and create PR to dev
```

2. **Expected Result**: Deployment should fail and show logs

### Scenario 2: Test Environment Variables

1. **Add new environment variable**:
```bash
# Add to fly.toml
[env]
  TEST_ENV = "staging"
```

2. **Verify in deployment**:
```bash
flyctl ssh console --app vibe-coder-backend-staging
echo $TEST_ENV  # Should show "staging"
```

### Scenario 3: Test Rollback

```bash
# If deployment fails, rollback to previous release
flyctl releases --app vibe-coder-backend-staging
flyctl rollback --app vibe-coder-backend-staging v2  # Replace v2 with actual version
```

## ✅ Deployment Checklist

Before considering deployment testing complete:

- [ ] Staging app created automatically
- [ ] Staging deployment triggered on PR merge to dev
- [ ] Production deployment triggered on PR merge to main
- [ ] Health checks pass for both environments
- [ ] Manual deployment works via GitHub Actions
- [ ] Applications accessible at correct URLs
- [ ] API documentation available at `/docs`
- [ ] Logs are accessible via Fly CLI
- [ ] Environment variables properly set

## 🚨 Troubleshooting

### Common Issues and Solutions

1. **"App not found" error**:
```bash
flyctl apps create vibe-coder-backend --org personal
```

2. **Health check timeout**:
```bash
# Check if app is starting properly
flyctl logs --app <app-name>
flyctl status --app <app-name>
```

3. **Secrets not accessible**:
```bash
flyctl secrets list --app <app-name>
flyctl secrets set --app <app-name> KEY=value
```

4. **Workflow not triggering**:
   - Verify PR is merged (not just closed)
   - Check branch protection rules
   - Ensure workflow file is in `.github/workflows/`

### Emergency Commands

```bash
# Scale app to zero (stop)
flyctl scale count 0 --app <app-name>

# Scale app back up
flyctl scale count 1 --app <app-name>

# Destroy staging app (if needed)
flyctl apps destroy vibe-coder-backend-staging

# View all secrets
flyctl secrets list --app <app-name>
```

## 📊 Success Metrics

Your deployment is working correctly when:

- ✅ Staging deploys automatically on dev PR merges
- ✅ Production deploys automatically on main PR merges  
- ✅ Health checks pass consistently
- ✅ Applications are accessible via HTTPS
- ✅ API documentation loads properly
- ✅ Logs are available and readable
- ✅ Manual deployments work when needed

## 🔄 Cleanup After Testing

```bash
# Remove test branches
git branch -D test/staging-deployment
git branch -D release/test-deployment
git branch -D test/health-failure

# Remove test file
git checkout dev
rm server/app/test_deployment.md
git add .
git commit -m "cleanup: remove test deployment file"
git push origin dev
```
