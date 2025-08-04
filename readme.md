vibe_coder_backend/
├── server/
│   ├── app/
│   │   ├── main.py                     # FastAPI app entry point
│   │   ├── api/
│   │   │   ├── v1/
│   │   │   │   ├── router/             # API route handlers
│   │   │   │   ├── services/           # Business logic
│   │   │   │   ├── schemas/            # Pydantic models for validation
│   │   │   │   ├── models/             # SQLAlchemy database models
│   │   │   │   ├── helper/             # Helper utilities
│   │   ├── core/
│   │   │   ├── config.py               # Application settings
│   │   │   ├── security.py             # JWT and security utilities
│   │   │   ├── database.py             # SQLAlchemy setup
│   │   │   ├── cache.py                # Redis connection setup
│   │   │   ├── ai/                     # AI integration modules
│   │   ├── utils/                      # General utilities and logging
│   │   ├── tests/                      # Test files
│   │   ├── migrations/                 # Alembic migration files
│   ├── .env                           # Environment variables
│   ├── requirements.txt               # Dependencies
│   ├── Dockerfile                     # Docker configuration
│   ├── docker-compose.yml             # Local development setup
├── README.md                          # Project documentation
