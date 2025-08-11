#!/bin/bash

# Development Setup Script
# This script sets up the development environment with all quality gates

echo "🔧 Setting up Vibe Coder Backend development environment..."

# Check if we're in the right directory
if [ ! -f "server/requirements.txt" ]; then
    echo "❌ Error: Please run this script from the project root directory"
    exit 1
fi

# Install pre-commit
echo "📦 Installing pre-commit..."
pip install pre-commit

# Install pre-commit hooks
echo "🪝 Installing pre-commit hooks..."
pre-commit install

# Install commit-msg hook for conventional commits (optional)
pre-commit install --hook-type commit-msg

# Run pre-commit on all files to verify setup
echo "✅ Running pre-commit on all files to verify setup..."
pre-commit run --all-files

# Install development dependencies
echo "📦 Installing development dependencies..."
cd server
pip install -r requirements.txt
pip install pytest pytest-cov pytest-html black mypy flake8 isort bandit
cd ..

echo ""
echo "✅ Development environment setup complete!"
echo ""
echo "📋 Quality Gates Enabled:"
echo "   - Code formatting (black)"
echo "   - Import sorting (isort)" 
echo "   - Linting (flake8)"
echo "   - Type checking (mypy)"
echo "   - Security scanning (bandit)"
echo "   - General file checks"
echo ""
echo "🚀 Ready to develop! All commits will be automatically checked for quality."
echo ""
echo "💡 Tips:"
echo "   - Run 'pre-commit run --all-files' to check all files manually"
echo "   - Run 'pytest --cov=app --cov-fail-under=95' to run tests with coverage"
echo "   - Coverage must be >= 95% for CI to pass"
echo ""
