"""
Run the IntentAgent on a prompt and write the JSON output to a file.

Usage:
    cd server
    python run_intent_agent.py "Build me a todo app with user login and a PostgreSQL database"

    # Or with a custom output path:
    python run_intent_agent.py "Build me a todo app" --output my_result.json
"""

import asyncio
import json
import sys
from unittest.mock import AsyncMock, MagicMock

from app.orchestrator.agents.intent_agent.intent_agent import IntentAgent
from app.orchestrator.agents.base_agent import AgentContext


async def run(prompt: str, output_path: str):
    agent = IntentAgent()

    # Build a minimal context (mock the SSE emitter since we're running standalone)
    ctx = AgentContext({
        "session_id": "cli_test_001",
        "project_uid": "proj_cli_001",
        "user_id": 1,
        "prompt": prompt,
        "agent_outputs": {},
        "emitter": MagicMock(emit_progress=AsyncMock()),
        "model_manager": MagicMock(),
        "metadata": {
            "debug_mode": True,       # include reasoning_trace in output
        },
    })

    result = await agent.execute(ctx)

    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(result, f, indent=2, default=str)

    print(f"✅ Output written to: {output_path}")
    print(json.dumps(result, indent=2, default=str))


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python run_intent_agent.py \"<your prompt>\" [--output file.json]")
        sys.exit(1)

    prompt = sys.argv[1]
    output_path = "intent_output.json"

    if "--output" in sys.argv:
        idx = sys.argv.index("--output")
        output_path = sys.argv[idx + 1]

    asyncio.run(run(prompt, output_path))