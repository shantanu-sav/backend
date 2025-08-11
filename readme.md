# Vibe Coder Backend

AI-powered website builder backend built with FastAPI.

## 🚀 Quick Start

```bash
cd server

# Start minimal setup for dev
docker-compose -f docker-compose.dev.yml up --build

# Start with database & tools
docker-compose --profile database --profile tools up -d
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

## API Endpoints

### Public Endpoints (No Auth Required)
