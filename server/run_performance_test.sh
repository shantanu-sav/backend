#!/bin/bash
#
# Quick runner for IntentAgent performance tests
# 
# Usage:
#   ./run_performance_test.sh              # Run standalone (interactive)
#   ./run_performance_test.sh pytest       # Run as pytest (quick smoke test)
#   ./run_performance_test.sh pytest-all   # Run all pytest tests (including slow)
#

set -e

cd "$(dirname "$0")"

# Load ANTHROPIC_API_KEY from .env if it exists and key isn't already set
if [ -z "$ANTHROPIC_API_KEY" ] && [ -f .env ]; then
    export ANTHROPIC_API_KEY=$(grep "^ANTHROPIC_API_KEY=" .env | cut -d '=' -f2- | tr -d '"' | tr -d "'")
fi

# Check for API key
if [ -z "$ANTHROPIC_API_KEY" ]; then
    echo "❌ Error: ANTHROPIC_API_KEY not set"
    echo "   Set it in your environment or .env file"
    exit 1
fi

# Activate virtual environment if it exists
if [ -f "../.venv/bin/activate" ]; then
    source ../.venv/bin/activate
fi

MODE="${1:-standalone}"

case "$MODE" in
    pytest)
        echo "🧪 Running quick smoke test (pytest)..."
        PYTHONPATH=$PWD pytest app/orchestrator/agents/intent_agent/tests/test_performance.py::test_p95_latency_quick -v -s
        ;;
    pytest-all)
        echo "🧪 Running all performance tests (pytest)..."
        PYTHONPATH=$PWD pytest app/orchestrator/agents/intent_agent/tests/test_performance.py -v -s -m live
        ;;
    standalone)
        echo "🧪 Running standalone performance suite..."
        PYTHONPATH=$PWD python app/orchestrator/agents/intent_agent/tests/test_performance.py
        ;;
    *)
        echo "❌ Unknown mode: $MODE"
        echo "   Usage: $0 [standalone|pytest|pytest-all]"
        exit 1
        ;;
esac

echo ""
echo "✅ Done!"
