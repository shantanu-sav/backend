"""
Frontend Agent
===============

Generates frontend code using Gemini-2.0 Flash.
Runs in parallel with BackendAgent.

Responsibilities:
- Generate frontend UI components
- Create frontend routing
- Implement state management
- Generate API client code
"""

from typing import Any, Dict
from ..base_agent import BaseAgent, AgentContext, AgentType, LLMConfig
from ...utils.trace import TraceContextLogger

logger = TraceContextLogger(__name__)


class FrontendAgent(BaseAgent):
    """
    Generates frontend code using Gemini-2.0 Flash.
    Executes in parallel with BackendAgent for speed.
    """
    
    @property
    def name(self) -> str:
        return "frontend_agent"
    
    @property
    def description(self) -> str:
        return "Generates frontend UI and components"
    
    @property
    def version(self) -> str:
        return "1.0.0"
    
    @property
    def agent_type(self) -> AgentType:
        return AgentType.SHALLOW_REACT
    
    @property
    def timeout_seconds(self) -> int:
        return 240  # 4 minutes
    
    @property
    def preferred_llm(self) -> LLMConfig:
        return {"llm_type": "openai", "model_name": "gpt-4o"}
    
    @property
    def fallback_llms(self) -> list[LLMConfig]:
        return [{"llm_type": "claude", "model_name": "claude-3-5-sonnet-20241022"}]
    
    async def execute(self, context: AgentContext) -> Dict[str, Any]:
        """
        Generate frontend UI components and code.

        TODO: Implement full code generation logic.
        """
        logger.info(f"⚛️  [frontend_agent] ── STARTED ── session={context.session_id}")
        # TODO: Replace stub with real frontend generation
        logger.info("⚛️  [frontend_agent] ── COMPLETED")
        return {"status": "ok"}
    
    async def validate_input(self, context: AgentContext) -> None:
        logger.info(f"⚛️  [frontend_agent] Validating input")
    
    async def on_cancel(self) -> None:
        logger.info("⚛️  [frontend_agent] Cancelled")
