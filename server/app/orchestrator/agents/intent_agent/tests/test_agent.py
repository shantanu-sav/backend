import pytest
from unittest.mock import AsyncMock, MagicMock
from app.orchestrator.agents.base_agent import AgentContext
from app.orchestrator.agents.intent_agent import IntentAgent

@pytest.fixture
def agent():
    return IntentAgent()

@pytest.fixture
def mock_context():
    emitter = AsyncMock()
    model_manager = MagicMock()
    model_manager.generate_with_fallback.return_value = (
        '{"intent": "test", "project_type": "demo"}',
        "openai",
        {"execution_time": 1.0},
    )
    return AgentContext({
        "session_id": "test_session_001",
        "project_uid": "proj_abc",
        "user_id": 1,
        "prompt": "Build me a landing page",
        "agent_outputs": {},
        "emitter": emitter,
        "model_manager": model_manager,
        "metadata": {},
    })

def test_agent_properties(agent):
    assert agent.name == "intent_agent"
    assert agent.timeout_seconds > 0
    assert agent.preferred_model in ("openai", "claude")

@pytest.mark.asyncio
async def test_execute_success(agent, mock_context):
    result = await agent.execute(mock_context)
    assert isinstance(result, dict)
    assert "raw" in result

@pytest.mark.asyncio
async def test_validate_input_empty_prompt(agent, mock_context):
    mock_context["prompt"] = ""
    with pytest.raises(ValueError):
        await agent.validate_input(mock_context)
