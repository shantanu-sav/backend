# Robust Vercel Deployer

A clean, well-tested Python module for automating Vercel deployments with GitHub integration. This module provides essential functionality for creating projects, deploying code, and monitoring deployments with comprehensive error handling and logging.

## 🚀 Features

- **Project Management**: Create Vercel projects with GitHub repository integration
- **Automated Deployments**: Deploy code to Vercel with branch and target control
- **Status Monitoring**: Real-time deployment status checking and waiting
- **Git Integration**: Automatic Git repository detection and branch handling
- **Error Handling**: Comprehensive error handling with custom exceptions
- **Logging**: Detailed logging for debugging and monitoring
- **Testing**: Full test suite with unit and integration tests
- **Configuration**: Flexible configuration via environment variables or files

## 📁 Module Structure

```
deployment/vcl/
├── robust_vercel_deployer.py  # Main deployment module
├── test_vercel_deployer.py    # Comprehensive test suite
├── vercel_config.py           # Configuration management
├── enhanced_auto_deploy.py    # Legacy module (deprecated)
└── README.md                  # This documentation
```

## 🛠 Setup

### 1. Install Dependencies

```bash
pip install requests
```

### 2. Set Environment Variables

**Required:**
```bash
export VERCEL_TOKEN='your_vercel_api_token'
```

**Optional:**
```bash
export VERCEL_TEAM_ID='your_team_id'
export VERCEL_FRAMEWORK='nextjs'
export VERCEL_ROOT_DIR='client'
export VERCEL_BRANCH='main'
```

### 3. Get Your Vercel Token

1. Go to [Vercel Account Tokens](https://vercel.com/account/tokens)
2. Create a new token
3. Set it as the `VERCEL_TOKEN` environment variable

## 📖 Usage

### Command Line Interface

```bash
# Test the module
python robust_vercel_deployer.py test

# List all projects
python robust_vercel_deployer.py list

# Create a new project with repository
python robust_vercel_deployer.py create my-project owner/repo

# Deploy a project
python robust_vercel_deployer.py deploy my-project

# Check deployment status
python robust_vercel_deployer.py status dpl_abc123

# List project deployments
python robust_vercel_deployer.py deployments my-project
```

### Python API

```python
from robust_vercel_deployer import VercelDeployer
import os

# Initialize deployer
token = os.getenv("VERCEL_TOKEN")
team_id = os.getenv("VERCEL_TEAM_ID")  # Optional
deployer = VercelDeployer(token, team_id)

# Create project with repository
project = deployer.create_project_with_repository(
    project_name="my-nextjs-app",
    repo_owner="myusername",
    repo_name="my-repo",
    framework="nextjs",
    root_directory="client"
)

# Create deployment
deployment = deployer.create_deployment(
    project_name="my-nextjs-app",
    branch="main",
    target="production"
)

# Wait for deployment to complete
final_status = deployer.wait_for_deployment(deployment["id"])
print(f"Deployment completed: {final_status['status']}")
print(f"Live at: {final_status['url']}")
```

## 🧪 Testing

### Run All Tests

```bash
python test_vercel_deployer.py
```

### Test Categories

1. **Unit Tests**: Test individual functions with mocked dependencies
2. **Integration Tests**: Test with real Git repositories (if available)
3. **Environment Tests**: Test with actual Vercel API (if token provided)

### Test Coverage

- ✅ Initialization and configuration
- ✅ URL building with team parameters
- ✅ Git repository information extraction
- ✅ API request handling and error cases
- ✅ Project creation and retrieval
- ✅ Deployment creation and monitoring
- ✅ Status checking and waiting
- ✅ Error handling and custom exceptions

## ⚙️ Configuration

### Using Environment Variables

```bash
# Check current configuration
python vercel_config.py check

# Show setup guide
python vercel_config.py setup

# Create sample config file
python vercel_config.py sample
```

### Using Configuration File

```python
from vercel_config import load_config

# Load from file (if exists) or environment
config = load_config("my_config.json")

# Use with deployer
deployer = VercelDeployer(config.token, config.team_id)
```

## 🔧 Core Classes

### VercelDeployer

Main class for Vercel operations.

**Key Methods:**
- `create_project_with_repository()` - Create project with GitHub integration
- `create_deployment()` - Create new deployment
- `get_deployment_status()` - Check deployment status
- `wait_for_deployment()` - Wait for deployment completion
- `list_projects()` - List all projects
- `get_deployments()` - Get project deployments

### VercelConfig

Configuration management class.

**Features:**
- Environment variable loading
- JSON file configuration
- Validation and defaults
- Secure token handling

## 🚨 Error Handling

### Custom Exceptions

- `VercelAPIError` - API request failures
- `GitRepositoryError` - Git operation failures

### Error Recovery

- Automatic retries for transient failures
- Detailed error messages with context
- Graceful degradation for optional features

## 📊 Logging

The module includes comprehensive logging:

```python
import logging

# Configure logging level
logging.getLogger('robust_vercel_deployer').setLevel(logging.DEBUG)

# Logs are also written to 'vercel_deploy.log'
```

## 🔍 Monitoring

### Deployment Status

```python
# Get current status
status = deployer.get_deployment_status("dpl_abc123")
print(status['status'])  # BUILDING, READY, ERROR, etc.

# Wait for completion
final_status = deployer.wait_for_deployment("dpl_abc123", timeout=600)
```

### Project Information

```python
# List all projects
projects = deployer.list_projects()

# Get recent deployments
deployments = deployer.get_deployments("my-project", limit=10)
```

## 🛡️ Security

- **Token Security**: Tokens are never logged or exposed
- **Environment Variables**: Sensitive data via environment variables
- **Request Timeouts**: Prevent hanging requests
- **Input Validation**: All inputs are validated

## 🎯 Best Practices

1. **Environment Variables**: Always use environment variables for tokens
2. **Error Handling**: Wrap API calls in try/catch blocks
3. **Logging**: Enable appropriate logging levels for your environment
4. **Testing**: Run tests before deploying to production
5. **Configuration**: Use configuration files for complex setups

## 📈 Performance

- **Request Pooling**: Efficient HTTP connection handling
- **Timeouts**: Configurable timeouts for all operations
- **Polling**: Intelligent polling intervals for status checking
- **Caching**: Project information caching where appropriate

## 🔄 Migration from Enhanced Auto Deploy

If migrating from the larger `enhanced_auto_deploy.py`:

```python
# Old way (deprecated)
from enhanced_auto_deploy import EnhancedVercelDeployer

# New way (recommended)
from robust_vercel_deployer import VercelDeployer

# API is similar but cleaner
deployer = VercelDeployer(token, team_id)
```

## 🐛 Troubleshooting

### Common Issues

1. **Token Invalid**: Check your Vercel token and permissions
2. **Repository Access**: Ensure Vercel has access to your GitHub repository
3. **Build Failures**: Check `rootDirectory` and `framework` settings
4. **Timeout Issues**: Increase `deployment_timeout` for large builds

### Debug Mode

```python
import logging
logging.basicConfig(level=logging.DEBUG)

# Now all API calls will be logged
```

## 📚 Examples

### Complete Deployment Workflow

```python
from robust_vercel_deployer import VercelDeployer
from vercel_config import load_config

# Load configuration
config = load_config()
deployer = VercelDeployer(config.token, config.team_id)

try:
    # Create or get project
    project = deployer.create_project_with_repository(
        "my-app", "myuser", "my-repo", "nextjs", "client"
    )
    
    # Deploy to production
    deployment = deployer.create_deployment(
        "my-app", "main", "production"
    )
    
    # Wait for completion
    result = deployer.wait_for_deployment(deployment["id"])
    
    if result["status"] == "READY":
        print(f"🎉 Deployment successful!")
        print(f"🌐 Live at: {result['url']}")
    else:
        print(f"❌ Deployment failed: {result['status']}")
        
except Exception as e:
    print(f"Error: {e}")
```

## 🤝 Contributing

1. Fork the repository
2. Create a feature branch
3. Add tests for new functionality
4. Ensure all tests pass
5. Submit a pull request

## 📄 License

This module is part of the Vibe Coder Backend project.

---

**Happy Deploying! 🚀**
