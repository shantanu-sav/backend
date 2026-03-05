"""
Backend Agent
=============

Generates backend code using SSR (Server-Side Rendering).
Runs in parallel with FrontendAgent.

Responsibilities:
- Generate API endpoints
- Implement database schemas
- Create authentication/authorization
- Set up middleware and utilities
"""

from typing import Any, Dict
from ..base_agent import BaseAgent, AgentContext, AgentType, LLMConfig
from ...utils.trace import TraceContextLogger

logger = TraceContextLogger(__name__)


class BackendAgent(BaseAgent):
    """
    Generates backend code.
    Executes in parallel with FrontendAgent for speed.
    """
    
    @property
    def name(self) -> str:
        return "backend_agent"
    
    @property
    def description(self) -> str:
        return "Generates backend API and database code"
    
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
        Generate backend API and database code.

        TODO: Implement full backend code generation logic.
        """
        logger.info(f"🔧 [backend_agent] ── STARTED ── session={context.session_id}")
        # TODO: Replace stub with real backend generation
        logger.info("🔧 [backend_agent] ── COMPLETED")
        return {"status": "ok"}
    
    async def validate_input(self, context: AgentContext) -> None:
        logger.info(f"🔧 [backend_agent] Validating input")
    
    async def on_cancel(self) -> None:
        logger.info("🔧 [backend_agent] Cancelled")
