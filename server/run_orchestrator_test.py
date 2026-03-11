"""
Test that the Orchestrator can run the IntentAgent end-to-end.

Usage:
    cd server
    python run_orchestrator_test.py "Build me a portfolio website"

Requires:
    - ANTHROPIC_API_KEY env var set
    - No Redis required (session manager is mocked)
"""

import asyncio
import json
import sys
import types
import logging
from unittest.mock import AsyncMock, MagicMock

# ---------------------------------------------------------------------------
# Patch heavy dependencies BEFORE importing the orchestrator engine.
# This avoids needing Redis, pydantic-settings, etc. installed.
# ---------------------------------------------------------------------------

# 1. Mock redis module
mock_redis_mod = types.ModuleType("redis")
mock_redis_async = types.ModuleType("redis.asyncio")
mock_redis_mod.asyncio = mock_redis_async
sys.modules.setdefault("redis", mock_redis_mod)
sys.modules.setdefault("redis.asyncio", mock_redis_async)

# 2. Mock app.core.redis_client
mock_redis_client = types.ModuleType("app.core.redis_client")
mock_redis_client.get_redis = AsyncMock()
sys.modules.setdefault("app.core.redis_client", mock_redis_client)

# 3. Mock app.utils.model_manager (IntentAgent uses its own Anthropic client)
mock_mm_mod = types.ModuleType("app.utils.model_manager")
mock_mm_mod.ModelManager = lambda: MagicMock()
sys.modules.setdefault("app.utils.model_manager", mock_mm_mod)

# Now safe to import
from app.orchestrator.engine.orchestrator import Orchestrator
from app.orchestrator.engine.agent_registry import AgentRegistry
from app.orchestrator.events.emitter import SSEEmitter
from app.orchestrator.agents.intent_agent.intent_agent import IntentAgent
from app.orchestrator.schemas.orchestrator_schemas import PipelineConfig, PipelineStep

# Show INFO logs from the orchestrator + intent agent
logging.basicConfig(level=logging.INFO, format="%(name)s | %(levelname)s | %(message)s")


def build_mock_session_manager():
    """Mock the Redis-based session manager so we don't need Redis."""
    mgr = MagicMock()
    mgr.create_session = AsyncMock(return_value="orch_test_001")
    mgr.set_running = AsyncMock()
    mgr.update_progress = AsyncMock()
    mgr.append_agent_result = AsyncMock()
    mgr.finalize = AsyncMock()
    return mgr


async def run(prompt: str, output_path: str):
    # 1. Set up a fresh registry with only the IntentAgent
    registry = AgentRegistry()
    registry.register(IntentAgent())

    # 2. Real SSE emitter (just no subscribers, so events are no-ops)
    emitter = SSEEmitter()

    # 3. Mock session manager (avoids Redis dependency)
    session_mgr = build_mock_session_manager()

    # 4. Create the orchestrator
    orchestrator = Orchestrator(
        registry=registry,
        emitter=emitter,
        session_mgr=session_mgr,
    )

    # 5. Define a pipeline with just the intent_agent
    pipeline = PipelineConfig(
        name="intent_only_test",
        steps=[PipelineStep(agents=["intent_agent"])],
        stop_on_failure=True,
    )

    # 6. Run!
    print(f"\n{'='*60}")
    print(f"  Orchestrator -> IntentAgent")
    print(f"  Prompt: {prompt}")
    print(f"{'='*60}\n")

    result = await orchestrator.run(
        session_id="orch_test_001",
        pipeline=pipeline,
        prompt=prompt,
        project_uid="proj_test_001",
        user_id=1,
        metadata={"debug_mode": True},
    )

    # 7. Print summary
    print(f"\n{'='*60}")
    print(f"  Pipeline: {result.pipeline_name}")
    print(f"  State:    {result.state.value}")
    print(f"  Duration: {result.duration_ms}ms")
    print(f"{'='*60}")

    for agent_result in result.agent_results:
        print(f"\n  Agent: {agent_result.agent_name}")
        print(f"    State:    {agent_result.state.value}")
        print(f"    Duration: {agent_result.duration_ms}ms")
        if agent_result.error:
            print(f"    Error:    {agent_result.error}")
        if agent_result.output:
            print(f"    Output keys: {list(agent_result.output.keys())}")

    # 8. Write the intent agent output to JSON
    intent_output = None
    for agent_result in result.agent_results:
        if agent_result.agent_name == "intent_agent" and agent_result.output:
            intent_output = agent_result.output
            break

    if intent_output:
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(intent_output, f, indent=2, default=str)
        print(f"\n✅ Intent output written to: {output_path}")
    else:
        print("\n❌ No output from intent_agent")
        if result.agent_results and result.agent_results[0].error:
            print(f"   Error: {result.agent_results[0].error}")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print('Usage: python run_orchestrator_test.py "<your prompt>" [--output file.json]')
        sys.exit(1)

    prompt = sys.argv[1]
    output_path = "orchestrator_intent_output.json"

    if "--output" in sys.argv:
        idx = sys.argv.index("--output")
        output_path = sys.argv[idx + 1]

    asyncio.run(run(prompt, output_path))
