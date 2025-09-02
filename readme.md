# Vibe Coder Backend

AI-powered website builder backend built with FastAPI.

## 🚀 Quick Start

### Option 1: Docker (Recommended)
```bash
# Navigate to server directory
cd server

# Build and run the container
docker build -t vibe-coder-backend .
docker run -p 8000:8000 vibe-coder-backend

# Or if you have docker-compose in the server directory
docker-compose up --build
```

## 🔧 Development Setup

### First Time Setup
```bash
# Linux/Mac
chmod +x setup-dev.sh && ./setup-dev.sh

# Windows
setup-dev.bat
```

This will install:
- Pre-commit hooks for code quality
- All development dependencies
- Linting and formatting tools

### Quality Gates
All code must pass these checks before merging:

#### ✅ Required (Blocking):
- **Coverage**: ≥95% test coverage
- **Formatting**: Black code formatting
- **Linting**: Flake8 (no errors allowed)
- **Type Checking**: MyPy validation
- **Security**: No high/critical vulnerabilities
- **Tests**: All tests must pass

#### ⚠️ Pre-commit Hooks:
- Code formatting (black, isort)
- Linting (flake8)
- Type checking (mypy)
- Security scanning (bandit)
- File validation (trailing whitespace, large files, etc.)

### Running Quality Checks Manually
```bash
# Run all pre-commit hooks
pre-commit run --all-files

# Run tests with coverage
cd server
pytest --cov=app --cov-fail-under=95

# Format code
black app/

# Check types
mypy app/
```

### Option 2: Local Development (Without Docker)
```bash
cd server

# Create virtual environment
python -m venv venv

# Activate virtual environment
# Windows
venv\Scripts\activate
# Mac/Linux
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt

# Copy environment file
cp .env

# Edit .env file with your configuration
# Set required environment variables:
# LOG_LEVEL=DEBUG
# ENV=development
# DEBUG=true
export PYTHONPATH="<root/projects/vibe_coder_backend>:$PYTHONPATH
# Run the server
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload

# Or alternatively
python app/main.py
```

### Prerequisites for Local Development
- Python 3.10 or higher
- pip package manager
- Virtual environment (recommended)

## Features

### Streaming Generation
- Real-time streaming with Server-Sent Events (SSE)
- Efficient content parsing with state management
- Automatic file storage in organized project structure
- Support for thought process, reasoning, and code sections

### Error Handling
- Standardized error responses with request IDs
- Custom exception classes for common scenarios
- Global exception handler for unexpected errors
- Clean error format: `{"error": {"code": "...", "message": "...", "request_id": "..."}}`

### Logging
- Structured JSON logging for production
- Human-readable format for development
- Request tracking with unique IDs
- Automatic log rotation (10MB per file, 3 backups)
- Separate error log file

### Middleware Stack
1. **Request ID**: Generates unique ID for each request
2. **CORS**: Handles cross-origin requests
3. **JWT Auth**: Validates authentication tokens

## Configuration

### Environment Variables
```bash
# Required
LOG_LEVEL=INFO          # DEBUG, INFO, WARNING, ERROR
LOG_DIR=logs           # Directory for log files
ENV=production         # production or development
PORT=8000             # Server port

# Optional
DEBUG=false           # Enable debug mode

# For local development, also set:
ANTHROPIC_API_KEY=your_claude_api_key  # For Claude model
OPENAI_API_KEY=your_openai_api_key     # For OpenAI models
```

## API Documentation

When running in debug mode, API docs are available at:
- Swagger UI: `http://localhost:8000/docs`
- ReDoc: `http://localhost:8000/redoc`

## API Endpoints

### Public Endpoints (No Auth Required)
- `GET /health` - Health check
- `POST /auth/create_token` - Generate JWT token
- `POST /auth/refresh` - Refresh JWT token

### Protected Endpoints
- `POST /api/generate` - Generate website code (standard response)
- `POST /api/generate/stream` - Stream website generation (SSE)
- `GET /api/projects/{project_id}/files` - Get project files
- `GET /api/preview/{project_id}` - Get preview URL for generated project

### Preview Generated Sites

After generation, you can preview your site directly in the browser:
- The streaming response includes a `preview_url` and `direct_link`
- Access directly: `http://localhost:8000/preview/{project_folder}/static/index.html`
- Example: `http://localhost:8000/preview/20240115_123456_abc12345/static/index.html`

### Streaming API Example

```javascript
// Frontend example for consuming SSE
const eventSource = new EventSource('/api/generate/stream', {
  headers: {
    'Authorization': 'Bearer YOUR_TOKEN'
  }
});

eventSource.onmessage = (event) => {
  const data = JSON.parse(event.data);
  
  switch(data.type) {
    case 'thought':
      console.log('AI thinking:', data.content);
      break;
    case 'code':
      console.log('Generated code:', data.content);
      break;
    case 'files_saved':
      console.log('Files saved to:', data.data.project_path);
      break;
    case 'end':
      eventSource.close();
      break;
  }
};
```

## Generated Files Structure

```
generated_sites/
├── 20240115_123456_abc12345/
│   ├── metadata.json
│   └── static/
│       ├── index.html    # Access via: /preview/20240115_123456_abc12345/static/index.html
│       ├── style.css
│       └── script.js
```

### Example Response with Preview URL

```json
{
  "type": "files_saved",
  "data": {
    "project_path": "generated_sites/20240115_123456_abc12345",
    "preview_url": "/preview/20240115_123456_abc12345/static/index.html",
    "direct_link": "http://localhost:8000/preview/20240115_123456_abc12345/static/index.html",
    "number_of_files_saved": 3,
    "files": [...]
  }
}
```
