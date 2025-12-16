# Backend Generation Prompting Strategy

## Executive Summary

LLM prompting strategy for generating FastAPI backend code when `dev_mode=true` and user explicitly requests backend functionality. This document outlines the approach for dependency management, secret handling, CI/CD migration, and required safety tests.

**Key Principles:**
- Backend generation only when dev_mode=true AND explicitly requested
- Production-ready FastAPI with Docker containerization
- Secure JWT authentication by default
- Clean architecture with proper separation of concerns
- Automated dependency and secret management

---

## 1. Backend Generation Trigger Logic

### 1.1 Activation Conditions

Backend code generates ONLY when BOTH conditions met:

**Condition 1: dev_mode=true**
```python
if not dev_mode:
    # Skip backend generation entirely
    # Show <savdevmode> message if user requests backend features
```

**Condition 2: User Request Contains Backend Keywords**
- "backend", "API", "database", "server"
- "authentication", "auth system", "user login"
- "PostgreSQL", "MySQL", "MongoDB", "Redis"
- "REST API", "GraphQL", "endpoints"
- External integrations requiring server-side logic

### 1.2 Detection Flow

```
User Prompt → Parse for backend keywords
              ↓
        Keywords found?
              ↓
         No → Frontend only (static website)
              ↓
        Yes → Check dev_mode
              ↓
         dev_mode=false → Show dev mode message
              ↓
         dev_mode=true → Generate backend + frontend
```

---

## 2. LLM Prompting Strategy

### 2.1 Prompt Structure for Backend

**System Instructions:**
```
When dev_mode=true AND backend requested:

1. Generate FastAPI backend with clean architecture
2. Include JWT authentication system (MANDATORY)
3. Docker containerization with docker-compose
4. PostgreSQL database with SQLAlchemy ORM
5. Proper CORS configuration for frontend
6. Environment-based configuration (.env)
7. API documentation (FastAPI automatic OpenAPI)
8. Security best practices (password hashing, token validation)
```

**Architecture Pattern:**
```
backend/
├── app/
│   ├── __init__.py
│   ├── main.py           # FastAPI app entry
│   ├── config.py         # Settings & environment
│   ├── database.py       # Database connection
│   ├── models/           # SQLAlchemy models
│   ├── schemas/          # Pydantic validation
│   ├── routes/           # API endpoints
│   ├── services/         # Business logic
│   └── utils/            # JWT, password hashing
├── requirements.txt
├── Dockerfile
└── .env.example
```

### 2.2 Code Quality Requirements

**Python Standards:**
- Strict 4-space indentation (NO TABS)
- PEP 8 compliance
- Type hints for all functions
- Async/await patterns for database operations
- Proper error handling with HTTP status codes

**API Design:**
- RESTful endpoint naming
- Consistent response formats
- Proper HTTP methods (GET, POST, PUT, DELETE)
- API versioning (optional)
- Rate limiting considerations

---

## 3. Dependency Management

### 3.1 Python Dependencies (requirements.txt)

**Core Dependencies:**
```txt
fastapi==0.104.1           # Web framework
uvicorn[standard]==0.24.0  # ASGI server
sqlalchemy==2.0.23         # ORM
pydantic==2.5.0            # Data validation
pydantic-settings==2.0.3   # Environment config
python-jose[cryptography]==3.3.0  # JWT handling
passlib[bcrypt]==1.7.4     # Password hashing
psycopg2-binary==2.9.9     # PostgreSQL driver
email-validator==2.1.0     # Email validation
```

**Version Pinning Strategy:**
- Pin exact versions for production stability
- Use `==` not `>=` to prevent breaking changes
- Regular security audits with `pip-audit`
- Test upgrades in staging before production

**Generated File Example:**
```python
# requirements.txt
fastapi==0.104.1
uvicorn[standard]==0.24.0
sqlalchemy==2.0.23
pydantic==2.5.0
python-jose[cryptography]==3.3.0
passlib[bcrypt]==1.7.4
psycopg2-binary==2.9.9
```

### 3.2 Frontend Dependencies (package.json)

**Additional Packages for Backend Integration:**
```json
{
  "dependencies": {
    "axios": "^1.6.0",           // API calls
    "react-hook-form": "^7.48.0" // Form handling
  }
}
```

### 3.3 Security Scanning

**Automated Checks:**
- `pip-audit` for Python vulnerabilities
- `npm audit` for Node.js packages
- GitHub Dependabot alerts
- Regular dependency updates (monthly)

---

## 4. Secret Management

### 4.1 Environment Variables Strategy

**Generated .env.example:**
```bash
# Database Configuration
DATABASE_URL=postgresql://user:password@localhost:5432/dbname

# JWT Secret (MUST be changed in production)
SECRET_KEY=your-secret-key-min-32-chars

# CORS Origins (comma-separated)
ALLOWED_ORIGINS=http://localhost:3000,https://yourdomain.com

# API Configuration
API_V1_PREFIX=/api/v1
DEBUG=false
```

**Generated .env (for development):**
```bash
DATABASE_URL=postgresql://fullstack_user:fullstack_password@postgres:5432/fullstack_db
SECRET_KEY=dev-secret-key-change-in-production-min-32-characters
ALLOWED_ORIGINS=http://localhost:3000
API_V1_PREFIX=/api/v1
DEBUG=true
```

### 4.2 Secret Handling Best Practices

**Generated Code Pattern:**
```python
# app/config.py
from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    database_url: str
    secret_key: str
    allowed_origins: str = "http://localhost:3000"
    
    class Config:
        env_file = ".env"
        case_sensitive = False

settings = Settings()
```

**Security Rules:**
1. NEVER commit .env to version control
2. Different secrets for dev/staging/production
3. Minimum 32-character SECRET_KEY
4. Rotate secrets every 90 days (production)
5. Use environment-specific .env files

### 4.3 Production Secret Management

**Recommendations in Generated README:**
```markdown
## Production Secrets

1. Use cloud provider secret managers:
   - AWS Secrets Manager
   - Google Cloud Secret Manager
   - Azure Key Vault

2. Rotate secrets regularly:
   - DATABASE_URL: Every 90 days
   - SECRET_KEY: Every 90 days
   - API keys: Per service guidelines

3. Never store secrets in:
   - Git repositories
   - Docker images
   - CI/CD logs
```

---

## 5. Docker & CI/CD Strategy

### 5.1 Docker Containerization

**Generated Dockerfile:**
```dockerfile
FROM python:3.11-slim

WORKDIR /app

# Install dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application
COPY . .

EXPOSE 8000

# Run with uvicorn
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--reload"]
```

**Generated docker-compose.yml:**
```yaml
version: '3.8'

services:
  postgres:
    image: postgres:15-alpine
    environment:
      POSTGRES_USER: fullstack_user
      POSTGRES_PASSWORD: fullstack_password
      POSTGRES_DB: fullstack_db
    volumes:
      - postgres_data:/var/lib/postgresql/data
    ports:
      - "5432:5432"
  
  backend:
    build: ./backend
    ports:
      - "8000:8000"
    environment:
      - DATABASE_URL=postgresql://fullstack_user:fullstack_password@postgres:5432/fullstack_db
      - SECRET_KEY=${SECRET_KEY}
    volumes:
      - ./backend:/app
    depends_on:
      - postgres

volumes:
  postgres_data:
```

### 5.2 CI/CD Pipeline Strategy

**Generated .github/workflows/backend-ci.yml:**
```yaml
name: Backend CI

on: [push, pull_request]

jobs:
  test:
    runs-on: ubuntu-latest
    
    services:
      postgres:
        image: postgres:15
        env:
          POSTGRES_PASSWORD: test_password
        options: >-
          --health-cmd pg_isready
          --health-interval 10s
    
    steps:
      - uses: actions/checkout@v3
      
      - name: Set up Python
        uses: actions/setup-python@v4
        with:
          python-version: '3.11'
      
      - name: Install dependencies
        run: |
          cd backend
          pip install -r requirements.txt
          pip install pytest pytest-cov
      
      - name: Run tests
        run: |
          cd backend
          pytest --cov=app tests/
      
      - name: Security audit
        run: |
          cd backend
          pip install pip-audit
          pip-audit
```

### 5.3 Database Migration Strategy

**Generated Alembic Configuration:**
```python
# Generated in README.md

## Database Migrations

1. Initialize Alembic:
   ```bash
   cd backend
   alembic init alembic
   ```

2. Create migration:
   ```bash
   alembic revision --autogenerate -m "description"
   ```

3. Apply migration:
   ```bash
   alembic upgrade head
   ```

4. CI/CD: Auto-run migrations on deploy
```

---

## 6. Authentication & Security

### 6.1 JWT Authentication (Generated by Default)

**Token Generation:**
```python
# app/utils/security.py
from jose import jwt
from datetime import datetime, timedelta
from passlib.context import CryptContext
import hashlib

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

def _preprocess_password(password: str) -> str:
    # SHA256 to handle bcrypt 72-byte limit
    return hashlib.sha256(password.encode('utf-8')).hexdigest()

def hash_password(password: str) -> str:
    return pwd_context.hash(_preprocess_password(password))

def verify_password(plain: str, hashed: str) -> bool:
    return pwd_context.verify(_preprocess_password(plain), hashed)

def create_access_token(data: dict, expires_delta: timedelta = None):
    to_encode = data.copy()
    expire = datetime.utcnow() + (expires_delta or timedelta(hours=24))
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, settings.secret_key, algorithm="HS256")
```

**Authentication Routes:**
```python
# app/routes/auth.py
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

router = APIRouter()

@router.post("/register")
async def register(user: UserCreate, db: Session = Depends(get_db)):
    # Check if user exists
    # Hash password
    # Create user
    # Return success

@router.post("/login")
async def login(credentials: UserLogin, db: Session = Depends(get_db)):
    # Validate credentials
    # Generate JWT token
    # Return token

@router.get("/me")
async def get_current_user(token: str = Depends(oauth2_scheme)):
    # Verify token
    # Return user info
```

### 6.2 CORS Configuration

**Generated in main.py:**
```python
from fastapi.middleware.cors import CORSMiddleware

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins.split(","),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
```

### 6.3 Security Headers

**Generated Middleware:**
```python
@app.middleware("http")
async def add_security_headers(request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-XSS-Protection"] = "1; mode=block"
    return response
```

---

## 7. Testing Strategy

### 7.1 Unit Tests

**Generated Test Structure:**
```
backend/tests/
├── __init__.py
├── conftest.py          # Pytest fixtures
├── test_auth.py         # Authentication tests
├── test_models.py       # Database model tests
├── test_routes.py       # API endpoint tests
└── test_security.py     # Security tests
```

**Example Test:**
```python
# tests/test_auth.py
import pytest
from fastapi.testclient import TestClient

def test_register_user(client: TestClient):
    response = client.post("/auth/register", json={
        "email": "test@example.com",
        "password": "SecurePass123!"
    })
    assert response.status_code == 200
    assert "id" in response.json()

def test_login_success(client: TestClient):
    # Create user first
    # Attempt login
    response = client.post("/auth/login", json={
        "email": "test@example.com",
        "password": "SecurePass123!"
    })
    assert response.status_code == 200
    assert "access_token" in response.json()

def test_login_invalid_credentials(client: TestClient):
    response = client.post("/auth/login", json={
        "email": "test@example.com",
        "password": "WrongPassword"
    })
    assert response.status_code == 401
```

### 7.2 Integration Tests

**Database + API Tests:**
```python
# tests/test_integration.py
def test_full_user_flow(client: TestClient, db: Session):
    # 1. Register
    # 2. Login and get token
    # 3. Access protected endpoint
    # 4. Verify data persisted in database
    pass
```

### 7.3 Security Tests

**Required Security Tests:**
```python
# tests/test_security.py

def test_sql_injection_protection():
    # Test malicious SQL in inputs
    pass

def test_xss_protection():
    # Test XSS payloads
    pass

def test_weak_password_rejection():
    # Test password strength validation
    pass

def test_jwt_expiration():
    # Test expired token rejection
    pass

def test_cors_policy():
    # Test CORS headers
    pass
```

### 7.4 Load Testing

**Generated Load Test Script:**
```python
# tests/load_test.py
from locust import HttpUser, task, between

class APIUser(HttpUser):
    wait_time = between(1, 3)
    
    @task
    def login(self):
        self.client.post("/auth/login", json={
            "email": "test@example.com",
            "password": "password"
        })
    
    @task
    def get_profile(self):
        self.client.get("/auth/me", headers={
            "Authorization": f"Bearer {self.token}"
        })
```

---

## 8. Risk Assessment

### 8.1 Security Risks

| Risk | Severity | Mitigation |
|------|----------|------------|
| SQL Injection | High | SQLAlchemy ORM, Pydantic validation |
| XSS Attacks | Medium | Input sanitization, Content-Security-Policy |
| JWT Token Theft | High | Short expiration, httpOnly cookies |
| Weak Passwords | Medium | Password strength validation (min 8 chars) |
| CORS Misconfiguration | High | Explicit origin whitelist |
| Secret Exposure | Critical | .env files, never commit secrets |
| Dependency Vulnerabilities | High | pip-audit, regular updates |

### 8.2 Code Generation Risks

| Risk | Severity | Mitigation |
|------|----------|------------|
| Incorrect Indentation | Medium | Strict 4-space rule, validation |
| Missing Error Handling | Medium | Generated try/except blocks |
| Incomplete Code | High | LLM instruction: ALWAYS complete code |
| Hardcoded Secrets | Critical | Generated .env pattern enforcement |

### 8.3 Operational Risks

| Risk | Severity | Mitigation |
|------|----------|------------|
| Database Connection Failures | High | Connection pooling, retry logic |
| API Rate Limiting | Medium | Generated rate limiter middleware |
| Unhandled Exceptions | Medium | FastAPI exception handlers |
| Memory Leaks | Medium | Proper session management |

---

## 9. Generated Documentation

### 9.1 README.md Structure

**Auto-Generated Sections:**
```markdown
# Project Name

## Tech Stack
- Frontend: React + Vite + Tailwind CSS
- Backend: FastAPI + PostgreSQL
- Auth: JWT tokens
- Deployment: Docker + Vercel

## Setup

### Prerequisites
- Docker & Docker Compose
- Node.js 18+
- Python 3.11+

### Quick Start
```bash
# Start all services
docker-compose up -d

# Frontend (separate terminal)
cd client
npm install
npm run dev
```

### Environment Variables
Copy `.env.example` to `.env` and configure:
- DATABASE_URL
- SECRET_KEY (min 32 chars)
- ALLOWED_ORIGINS

## API Documentation
- OpenAPI: http://localhost:8000/docs
- ReDoc: http://localhost:8000/redoc

## Testing
```bash
cd backend
pytest --cov=app tests/
```

## Security
- JWT authentication required
- Password hashing with bcrypt
- CORS configured for production
- Rate limiting enabled

## Deployment
- Frontend: Vercel (automatic)
- Backend: Docker container (manual/CI)
```

### 9.2 API Documentation

**Auto-Generated in FastAPI:**
- Swagger UI at `/docs`
- ReDoc at `/redoc`
- OpenAPI JSON at `/openapi.json`

---

## 10. Frontend Integration

### 10.1 API Service Layer

**Generated client/src/services/api.js:**
```javascript
import axios from 'axios';

const API_BASE_URL = import.meta.env.VITE_API_URL || 'http://localhost:8000';

const api = axios.create({
  baseURL: API_BASE_URL,
  headers: {
    'Content-Type': 'application/json',
  },
});

// Add auth token to requests
api.interceptors.request.use((config) => {
  const token = localStorage.getItem('access_token');
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

// Handle auth errors
api.interceptors.response.use(
  (response) => response,
  (error) => {
    if (error.response?.status === 401) {
      localStorage.removeItem('access_token');
      window.location.href = '/login';
    }
    return Promise.reject(error);
  }
);

export const authAPI = {
  register: (userData) => api.post('/auth/register', userData),
  login: (credentials) => api.post('/auth/login', credentials),
  getProfile: () => api.get('/auth/me'),
};

export default api;
```

### 10.2 Authentication Hook

**Generated client/src/hooks/useAuth.js:**
```javascript
import { useState, useEffect, createContext, useContext } from 'react';
import { authAPI } from '../services/api';
import toast from 'react-hot-toast';

const AuthContext = createContext();

export const useAuth = () => useContext(AuthContext);

export const AuthProvider = ({ children }) => {
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);
  
  const login = async (credentials) => {
    try {
      const response = await authAPI.login(credentials);
      localStorage.setItem('access_token', response.data.access_token);
      setUser({ email: credentials.email });
      toast.success('Login successful!');
      return { success: true };
    } catch (error) {
      toast.error('Login failed: ' + error.response?.data?.detail);
      return { success: false, error };
    }
  };
  
  const logout = () => {
    localStorage.removeItem('access_token');
    setUser(null);
    toast.success('Logged out successfully');
  };
  
  return (
    <AuthContext.Provider value={{ user, login, logout, loading }}>
      {children}
    </AuthContext.Provider>
  );
};
```

---

## 11. Deployment Flow

### 11.1 Development Environment

```bash
# Step 1: Start PostgreSQL
docker-compose up postgres -d

# Step 2: Run backend
cd backend
uvicorn app.main:app --reload --port 8000

# Step 3: Run frontend
cd client
npm run dev
```

### 11.2 Production Deployment

**Backend (Docker):**
```bash
# Build image
docker build -t backend:latest ./backend

# Run with production .env
docker run -d \
  --name backend \
  -p 8000:8000 \
  --env-file .env.production \
  backend:latest
```

**Frontend (Vercel):**
- Automatic deployment on git push
- Environment variables via Vercel dashboard
- API proxy configuration in vercel.json

### 11.3 Health Checks

**Generated Endpoint:**
```python
@app.get("/health")
async def health_check():
    return {
        "status": "healthy",
        "database": "connected",
        "version": "1.0.0"
    }
```

---

## 12. Implementation Checklist

### Phase 1: Core Backend Generation
- [ ] FastAPI main.py with CORS
- [ ] Database connection with SQLAlchemy
- [ ] User model with authentication
- [ ] JWT token generation/validation
- [ ] Registration and login endpoints
- [ ] Password hashing with bcrypt

### Phase 2: Configuration & Secrets
- [ ] Environment-based config.py
- [ ] .env.example template
- [ ] Development .env with defaults
- [ ] requirements.txt with pinned versions
- [ ] Docker and docker-compose files

### Phase 3: Frontend Integration
- [ ] API service layer (axios)
- [ ] Authentication hook (useAuth)
- [ ] Protected route wrapper
- [ ] Login/Register forms
- [ ] Token storage and refresh

### Phase 4: Testing & Security
- [ ] Unit tests for endpoints
- [ ] Integration tests with database
- [ ] Security tests (SQL injection, XSS)
- [ ] Load testing configuration
- [ ] CI/CD pipeline setup

### Phase 5: Documentation
- [ ] README with setup instructions
- [ ] API documentation (FastAPI auto)
- [ ] Deployment guide
- [ ] Security best practices
- [ ] Troubleshooting section

---

## 13. Success Metrics

### Technical Metrics
- ✅ Backend generation only when dev_mode=true
- ✅ All generated code passes PEP 8 validation
- ✅ JWT authentication works end-to-end
- ✅ Database migrations successful
- ✅ All tests passing (unit + integration)
- ✅ No hardcoded secrets in generated code

### Performance Metrics
- ✅ API response time <200ms (p95)
- ✅ Docker build time <2 minutes
- ✅ Frontend-backend latency <100ms
- ✅ Database query optimization (N+1 prevention)

### Security Metrics
- ✅ No critical vulnerabilities in pip-audit
- ✅ Password minimum 8 characters enforced
- ✅ JWT tokens expire after 24 hours
- ✅ CORS properly configured
- ✅ All inputs validated with Pydantic

---

## Conclusion

This strategy ensures production-ready backend generation with proper security, dependency management, and testing. By gating backend generation behind `dev_mode=true` and explicit user requests, we maintain cost efficiency while providing full-stack capabilities when needed.

**Key Takeaways:**
1. Backend only when dev_mode=true AND requested
2. JWT authentication mandatory for security
3. Docker containerization for deployment
4. Comprehensive testing (unit, integration, security)
5. Proper secret management with .env
6. CI/CD ready with GitHub Actions
7. Complete documentation auto-generated

**Implementation Timeline:** 4-5 days (including testing and documentation)

---

**Document Version:** 1.0  
**Last Updated:** December 4, 2025  
**Author:** Abhishek Chavan
**Status:** Ready for Integration into Static Website Generation Prompt
