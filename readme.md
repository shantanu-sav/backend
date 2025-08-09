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
    "files_saved": 3,
    "files": [...]
  }
}
```
