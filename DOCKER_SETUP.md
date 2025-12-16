# Docker Setup for Event-Driven Streaming

## 🐳 Services

- **redis** - Redis 7 (event streaming, Pub/Sub, session storage)
- **db** - PostgreSQL 16 (application database)
- **worker** - ARQ background worker (LLM generation tasks)
- **backend** - FastAPI application server

## 📋 Prerequisites

1. Docker & Docker Compose installed
2. `.env` file configured (copy from `.env.example`)

## 🚀 Quick Start

### 1. Configure Environment

```bash
# Copy example environment file
cp .env.example .env

# Edit .env with your credentials
# Required variables:
# - ANTHROPIC_API_KEY or OPENAI_API_KEY
# - DATABASE credentials
# - VERCEL_TOKEN (if deploying)
```

### 2. Start All Services

```bash
# Build and start all containers
docker-compose up --build

# Or run in detached mode
docker-compose up -d --build
```

### 3. Verify Services

```bash
# Check service health
docker-compose ps

# View logs
docker-compose logs -f backend
docker-compose logs -f worker
docker-compose logs -f redis

# Test Redis connectivity
docker-compose exec redis redis-cli ping
# Should respond: PONG
```

## 🔧 Individual Service Commands

### Backend API
```bash
# View logs
docker-compose logs -f backend

# Restart backend only
docker-compose restart backend

# Access backend shell
docker-compose exec backend bash
```

### ARQ Worker
```bash
# View worker logs
docker-compose logs -f worker

# Check worker status
docker-compose exec worker ps aux | grep arq

# Restart worker
docker-compose restart worker
```

### Redis
```bash
# Access Redis CLI
docker-compose exec redis redis-cli

# Check Redis info
docker-compose exec redis redis-cli INFO

# Monitor Redis commands in real-time
docker-compose exec redis redis-cli MONITOR

# Check active sessions
docker-compose exec redis redis-cli KEYS "session:*"
```

### PostgreSQL
```bash
# Access PostgreSQL
docker-compose exec db psql -U your_db_user -d vibebuilder_db

# Run migrations manually
docker-compose exec backend alembic upgrade head
```

## 📊 Monitoring

### Check Session Status
```bash
# List all active sessions
docker-compose exec redis redis-cli KEYS "session:*"

# Get session details
docker-compose exec redis redis-cli HGETALL "session:your-project-uid"

# Check event streams
docker-compose exec redis redis-cli XINFO STREAM "events:your-project-uid"
```

### Monitor Worker Activity
```bash
# Real-time worker logs
docker-compose logs -f worker

# Check ARQ queue
docker-compose exec redis redis-cli KEYS "arq:*"
```

## 🛑 Stop Services

```bash
# Stop all services
docker-compose down

# Stop and remove volumes (⚠️ deletes data)
docker-compose down -v

# Stop specific service
docker-compose stop worker
```

## 🔄 Rebuild Services

```bash
# Rebuild after code changes
docker-compose up --build

# Rebuild specific service
docker-compose up --build worker

# Force rebuild (no cache)
docker-compose build --no-cache
```

## 🐛 Troubleshooting

### Redis Connection Issues

**Problem:** `Connection refused to Redis`

**Solution:**
```bash
# Check if Redis is running
docker-compose ps redis

# Check Redis logs
docker-compose logs redis

# Restart Redis
docker-compose restart redis

# Verify Redis host in .env
REDIS_HOST=redis  # Should be 'redis' for Docker
```

### Worker Not Processing Jobs

**Problem:** Jobs enqueued but not executing

**Solution:**
```bash
# Check worker logs
docker-compose logs worker

# Verify worker is running
docker-compose ps worker

# Restart worker
docker-compose restart worker

# Check if jobs are in queue
docker-compose exec redis redis-cli KEYS "arq:queue*"
```

### Database Migration Issues

**Problem:** `alembic upgrade head` fails

**Solution:**
```bash
# Check database connection
docker-compose exec backend psql -U your_db_user -d vibebuilder_db

# View migration status
docker-compose exec backend alembic current

# View migration history
docker-compose exec backend alembic history

# Retry migration
docker-compose exec backend alembic upgrade head
```

### Port Already in Use

**Problem:** `Port 8000/6379/5432 is already allocated`

**Solution:**
```bash
# Find process using port
lsof -i :8000  # macOS/Linux
netstat -ano | findstr :8000  # Windows

# Stop conflicting service or change port in docker-compose.yml
```

## 📈 Production Deployment

### Environment Variables for Production

```bash
REDIS_HOST=redis
REDIS_PORT=6379
REDIS_PASSWORD=your-strong-redis-password  # Add password in production
DATABASE_URL=postgresql://user:pass@db:5432/prod_db
ENVIRONMENT=production
```

### Scaling Workers

```bash
# Run multiple worker instances
docker-compose up --scale worker=3
```

### Redis Persistence

Redis is configured with AOF (Append Only File) persistence:
```yaml
command: redis-server --appendonly yes
```

Data persists in `redis_data` volume.

## 🔐 Security Notes

1. **Change default passwords** in `.env`
2. **Use Redis password** in production (`REDIS_PASSWORD`)
3. **Secure DATABASE_URL** credentials
4. **Restrict network access** to Redis/PostgreSQL ports

## 📝 Environment Variables Reference

### Required
- `REDIS_HOST` - Redis server host (default: `redis`)
- `REDIS_PORT` - Redis server port (default: `6379`)
- `REDIS_DB` - Redis database number (default: `0`)
- `DATABASE_URL` - PostgreSQL connection string
- `ANTHROPIC_API_KEY` or `OPENAI_API_KEY` - LLM API key

### Optional
- `REDIS_PASSWORD` - Redis authentication (recommended for production)
- `REDIS_MAX_CONNECTIONS` - Connection pool size (default: `50`)
- `SSE_HEARTBEAT_INTERVAL` - Heartbeat interval in seconds (default: `30`)

## 🎯 Health Checks

```bash
# Backend API
curl http://localhost:8000/health

# Redis
docker-compose exec redis redis-cli ping

# PostgreSQL
docker-compose exec db pg_isready
```

---

**Need help?** Check logs with `docker-compose logs -f <service>`
