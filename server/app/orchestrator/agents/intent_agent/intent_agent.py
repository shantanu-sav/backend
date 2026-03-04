import logging
from typing import Any, Dict, List
from app.orchestrator.agents.base_agent import BaseAgent, AgentContext

logger = logging.getLogger(__name__)

class IntentAgent(BaseAgent):
    """Agent that determines user intent from prompt."""

    @property
    def name(self) -> str:
        return "intent_agent"

    @property
    def description(self) -> str:
        return "Extracts user intent and project type from prompt."

    @property
    def version(self) -> str:
        return "1.0.0"

    @property
    def timeout_seconds(self) -> float:
        return 60.0

    @property
    def preferred_model(self) -> str:
        return "openai"

    @property
    def fallback_models(self) -> List[str]:
        return ["claude"]

    async def validate_input(self, context: AgentContext) -> None:
        if not context.prompt.strip():
            raise ValueError("Prompt cannot be empty")

    async def execute(self, context: AgentContext) -> Dict[str, Any]:
        await context.emitter.emit_progress(
            session_id=context.session_id,
            agent_name=self.name,
            progress_pct=10,
            message="Analyzing prompt for intent...",
        )
        prompt = f"Extract the user's intent and project type from: {context.prompt}"
        content, model_used, metadata = await self.acall_llm(context, prompt)
        await context.emitter.emit_progress(
            session_id=context.session_id,
            agent_name=self.name,
            progress_pct=80,
            message="Processing LLM response...",
        )
        result = {"raw": content, "model_used": model_used}
        return result
