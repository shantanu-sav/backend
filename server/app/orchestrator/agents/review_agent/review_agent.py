"""
Review Agent
============

Reviews generated code and architecture decisions.

Responsibilities:
- Code quality review
- Architecture validation
- Best practices enforcement
- Performance optimization suggestions
"""

from typing import Any, Dict
from ..base_agent import BaseAgent, AgentContext, AgentType, LLMConfig
from ...utils.trace import TraceContextLogger

logger = TraceContextLogger(__name__)


class ReviewAgent(BaseAgent):
    """
    Reviews code quality and architecture decisions.
    """
    
    @property
    def name(self) -> str:
        return "review_agent"
    
    @property
    def description(self) -> str:
        return "Reviews code quality and architecture"
    
    @property
    def version(self) -> str:
        return "1.0.0"
    
    @property
    def agent_type(self) -> AgentType:
        return AgentType.DEEPAGENT
    
    @property
    def timeout_seconds(self) -> int:
        return 120
    
    @property
    def preferred_llm(self) -> LLMConfig:
        return {"llm_type": "openai", "model_name": "gpt-4o"}
    
    @property
    def fallback_llms(self) -> list[LLMConfig]:
        return [{"llm_type": "claude", "model_name": "claude-3-5-sonnet-20241022"}]
    
    async def execute(self, context: AgentContext) -> Dict[str, Any]:
        """
        Review code quality and architecture.

        TODO: Implement full code review logic.
        """
        logger.info(f"📋 [review_agent] ── STARTED ── session={context.session_id}")
        # TODO: Replace stub with real review
        logger.info("📋 [review_agent] ── COMPLETED")
        return {"status": "ok"}
    
    async def validate_input(self, context: AgentContext) -> None:
        logger.info(f"📋 [review_agent] Validating input")
    
    async def on_cancel(self) -> None:
        logger.info("📋 [review_agent] Cancelled")
