# Vibe Coder Backend

AI-powered website builder backend built with FastAPI.

## Quick Start

```bash
cd server

# Start minimal setup for dev
docker-compose -f docker-compose.dev.yml up --build

# Start with database & tools
docker-compose --profile database --profile tools up -d
```

## Features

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
- `POST /api/generate` - Generate website code (requires valid JWT)
