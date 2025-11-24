# 🚀 Quick Start Guide

## Step 1: Configure Environment

```bash
# Copy the example environment file
cp .env.example .env

# Edit .env and set these REQUIRED variables:
# - POSTGRES_PASSWORD (change from default)
# - ANTHROPIC_API_KEY or OPENAI_API_KEY
# - SECRET_KEY and JWT_SECRET (use strong random strings)
```

**Your `.env` should have:**
```bash
REDIS_HOST=redis          # ✅ Must be 'redis' for Docker
REDIS_PORT=6379
REDIS_DB=0
REDIS_PASSWORD=           # Empty for dev, set for production
```

## Step 2: Start Services

```bash
# Start all services (Redis, PostgreSQL, Worker, Backend)
docker-compose up --build

# Or run in background
docker-compose up -d --build
```

## Step 3: Verify Everything Works

```bash
# Check all services are running
docker-compose ps

# Should show:
# - redis (healthy)
# - db (running)  
# - worker (running)
# - backend (running)

# Check worker logs - should see Redis connection success
docker-compose logs worker

# Look for:
# "🔧 ARQ Worker Redis Config: host=redis, port=6379, db=0"
# "arq: ... work-pool=1"
```

## Step 4: Test API

```bash
# Test backend health
curl http://localhost:8000/health

# Test Redis connection from backend
docker-compose exec redis redis-cli ping
# Response: PONG
```

## 🐛 Troubleshooting

### Worker shows "redis connection error localhost:6379"

**Problem:** Worker is using `localhost` instead of `redis`

**Fix:**
```bash
# 1. Check your .env file has:
REDIS_HOST=redis  # NOT localhost!

# 2. Rebuild and restart
docker-compose down
docker-compose up --build
```

### "Connection refused" errors

```bash
# Check Redis is running
docker-compose ps redis

# Check Redis logs
docker-compose logs redis

# Restart Redis if needed
docker-compose restart redis
```

### Worker not processing jobs

```bash
# View worker logs
docker-compose logs -f worker

# Verify worker can connect to Redis
docker-compose exec worker env | grep REDIS

# Should show:
# REDIS_HOST=redis
# REDIS_PORT=6379
```

## 📊 Monitoring

```bash
# Real-time logs
docker-compose logs -f backend
docker-compose logs -f worker

# Check active sessions in Redis
docker-compose exec redis redis-cli KEYS "session:*"

# Monitor Redis commands
docker-compose exec redis redis-cli MONITOR
```

## 🛑 Stop Everything

```bash
# Stop all services
docker-compose down

# Stop and remove all data (⚠️ deletes everything)
docker-compose down -v
```

---

**Still having issues?** Check `DOCKER_SETUP.md` for detailed troubleshooting.
