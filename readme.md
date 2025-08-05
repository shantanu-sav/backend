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

## API Endpoints

### Public Endpoints (No Auth Required)
