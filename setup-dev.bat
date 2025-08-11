@echo off
REM Development Setup Script for Windows
REM This script sets up the development environment with all quality gates

echo Setting up Vibe Coder Backend development environment...

REM Check if we're in the right directory
if not exist "server\requirements.txt" (
    echo Error: Please run this script from the project root directory
    exit /b 1
)

REM Install pre-commit
echo Installing pre-commit...
pip install pre-commit

REM Install pre-commit hooks
echo Installing pre-commit hooks...
pre-commit install

REM Install commit-msg hook for conventional commits (optional)
pre-commit install --hook-type commit-msg

REM Run pre-commit on all files to verify setup
echo Running pre-commit on all files to verify setup...
pre-commit run --all-files

REM Install development dependencies
echo Installing development dependencies...
cd server
pip install -r requirements.txt
pip install pytest pytest-cov pytest-html black mypy flake8 isort bandit
cd ..

echo.
echo Development environment setup complete!
echo.
echo Quality Gates Enabled:
echo    - Code formatting (black)
echo    - Import sorting (isort)
echo    - Linting (flake8)
echo    - Type checking (mypy)
echo    - Security scanning (bandit)
echo    - General file checks
echo.
echo Ready to develop! All commits will be automatically checked for quality.
echo.
echo Tips:
echo    - Run 'pre-commit run --all-files' to check all files manually
echo    - Run 'pytest --cov=app --cov-fail-under=95' to run tests with coverage
echo    - Coverage must be ^>= 95%% for CI to pass
echo.
