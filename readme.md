# Vibe Coder Backend

AI-powered website builder backend built with FastAPI.

## Quick Start

```bash
cd server
cp .env.example .env
# Edit .env with your API keys

# Start minimal setup
docker-compose up backend -d

# Start with database & tools
docker-compose --profile database --profile tools up -d
```

## API Endpoints

### Public Endpoints (No Auth Required)
- **Health**: `GET http://localhost:8000/health`
- **Docs**: `GET http://localhost:8000/docs`
- **Login**: `POST http://localhost:8000/auth/login`
- **Refresh**: `POST http://localhost:8000/auth/refresh`

### API Key Protected Endpoints
- **Generate**: `GET http://localhost:8000/api/generate`
- **Preview**: `GET http://localhost:8000/api/preview`

### JWT Protected Endpoints
- **User Info**: `GET http://localhost:8000/auth/me`
- **Verify Token**: `POST http://localhost:8000/auth/verify`

## Authentication Examples

### API Key Authentication
```bash
# Set your API key in .env file: API_KEY=your-secret-key

# Call generate endpoint
curl -H "x-api-key: your-secret-key" \
     http://localhost:8000/api/generate

# Call preview endpoint
curl -H "x-api-key: your-secret-key" \
     http://localhost:8000/api/preview

# Example Response:
# {
#   "message": "This is a protected endpoint"
# }
```

### JWT Token Authentication
```bash
# 1. Login to get access token
curl -X POST http://localhost:8000/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username": "admin", "password": "password123"}'

# Response:
# {
#   "access_token": "eyJhbGciOiJIUzI1NiIs...",
#   "token_type": "bearer",
#   "expires_in": 1800
# }

# 2. Use token for protected endpoints
curl -H "Authorization: Bearer eyJhbGciOiJIUzI1NiIs..." \
     http://localhost:8000/auth/me

# 3. Refresh token when expired
curl -X POST http://localhost:8000/auth/refresh \
  -H "Content-Type: application/json" \
  -d '{"refresh_token": "your_refresh_token"}'
```

### Testing with curl

```bash
# Health check (no auth)
curl http://localhost:8000/health

# Generate endpoint (API key required)
curl -H "x-api-key: your-secret-key" \
     http://localhost:8000/api/generate

# Login for JWT
curl -X POST http://localhost:8000/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username": "admin", "password": "password123"}'

# Use JWT token
curl -H "Authorization: Bearer YOUR_ACCESS_TOKEN" \
     http://localhost:8000/auth/me
```

## Error Responses

```bash
# Missing API key
curl http://localhost:8000/api/generate
# Response: {"detail": "Invalid API Key"}

# Invalid API key
curl -H "x-api-key: wrong-key" \
     http://localhost:8000/api/generate
# Response: {"detail": "Invalid API Key"}

# Invalid JWT token
curl -H "Authorization: Bearer invalid-token" \
     http://localhost:8000/auth/me
# Response: {"detail": "Invalid authentication credentials"}
```

## Environment Setup

Create `.env` file:
```env
API_KEY=your-secret-api-key-here
SECRET_KEY=your-jwt-secret-key
DEBUG=true
```

## Project Structure
```
server/
├── app/
│   ├── main.py
│   ├── api/v1/
│   │   ├── router/         # API endpoints
│   │   ├── schemas/        # Pydantic models
│   │   └── helper/         # Middleware
│   ├── core/               # Config & security
│   └── utils/              # Utilities
```
└── README.md                      # This file
