# React+Node.js Deployment Module

Universal deployment solution for React+Node.js applications to Fly.io with zero code modifications.

## Features

- 🚀 **Zero Code Modifications**: Deploys existing projects without changing your code
- 🐳 **Docker-based**: Uses multi-stage builds for optimized deployments
- 🌍 **Multi-environment**: Preview, development, staging, and production configurations
- 🔧 **TypeScript Support**: Handles both JavaScript and TypeScript React projects
- 📦 **Universal**: Works with Vite, Create React App, and other React setups
- 🔄 **Auto-scaling**: Configurable auto-start/stop machines
- 🛡️ **Production Ready**: Nginx proxy, health checks, and error handling

## Quick Start

### Command Line Usage

```bash
# Deploy to preview environment (quick testing)
python3 deploy.py /path/to/project my-app-name --env preview

# Deploy to production
python3 deploy.py /path/to/project my-app-name --env production

# Generate files only (no deployment)
python3 deploy.py /path/to/project my-app-name --env preview --generate-only
```

### Programmatic Usage

```python
from deploy import ReactNodeDeployer

# Initialize deployer
deployer = ReactNodeDeployer()

# Deploy application
result = deployer.deploy(
    project_path="/path/to/project",
    app_name="my-app",
    environment="preview"
)

if result['success']:
    print(f"Deployed to: {result['urls']['app_url']}")
```

## Project Structure Requirements

Your project should have this structure:

```
your-project/
├── package.json          # Root dependencies
├── client/               # React frontend
│   ├── package.json      # Frontend dependencies
│   ├── src/              # React source code
│   └── ...
└── server/               # Node.js backend
    ├── package.json      # Backend dependencies (optional)
    ├── server.js         # Main server file
    └── ...
```

## Environment Configurations

| Environment | Memory | CPUs | Machines | Auto-stop | Use Case |
|-------------|--------|------|----------|-----------|----------|
| `preview`   | 256MB  | 1    | 0-1      | ✅        | Quick testing |
| `development` | 256MB | 1   | 0-1      | ✅        | Development |
| `staging`   | 512MB  | 1    | 1-2      | ❌        | Pre-production |
| `production` | 1024MB | 2   | 2-10     | ❌        | Live applications |

## Files Generated

- **`Dockerfile`**: Multi-stage build configuration
  - Stage 1: Build React frontend
  - Stage 2: Production server with nginx proxy
- **`fly.toml`**: Fly.io deployment configuration

## API Endpoints

The deployed application provides:
- **Frontend**: `https://your-app.fly.dev` (React app)
- **Backend**: `https://your-app.fly.dev/vibe/*` (Node.js API)

## Examples

See [`example_usage.py`](./example_usage.py) for comprehensive examples including:
- Basic deployment
- File generation only
- Multi-environment deployment
- Custom validation

## Troubleshooting

### Common Issues

1. **502 Bad Gateway**: Backend dependencies missing
   - Check if server has `package.json` with Express
   - Ensure server file exists (`server.js`, `index.js`, or `app.js`)

2. **Build Failures**: Frontend build issues
   - Check for TypeScript errors
   - Ensure all dependencies are in `package.json`

3. **API Connection Errors**: Hardcoded localhost URLs
   - Script automatically replaces `localhost:5000` with relative URLs

### Debug Tips

```bash
# Check deployment logs
fly logs -a your-app-name

# SSH into running container
fly ssh console -a your-app-name

# Check app status
fly status -a your-app-name
```

## Prerequisites

- [Fly.io CLI](https://fly.io/docs/hands-on/install-flyctl/) installed
- Fly.io account and API token (`FLY_API_TOKEN` environment variable)
- Docker (for local testing)

## License

This deployment module is part of the vibe_coder_backend project.
