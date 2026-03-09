"""
Design Agent
============

Creates visual design and UI/UX specifications.

Responsibilities:
- Design UI mockups
- Define color scheme and typography
- Create component library
- Set design system standards
"""

from typing import Any, Dict
from ..base_agent import BaseAgent, AgentContext, AgentType, LLMConfig
from ...utils.trace import TraceContextLogger

logger = TraceContextLogger(__name__)


class DesignAgent(BaseAgent):
    """
    Creates visual design specifications for the project.
    """
    
    @property
    def name(self) -> str:
        return "design_agent"
    
    @property
    def description(self) -> str:
        return "Creates UI/UX design and visual specifications"
    
    @property
    def version(self) -> str:
        return "1.0.0"
    
    @property
    def agent_type(self) -> AgentType:
        return AgentType.SINGLE_PASS
    
    @property
    def timeout_seconds(self) -> int:
        return 90
    
    @property
    def preferred_llm(self) -> LLMConfig:
        return {"llm_type": "openai", "model_name": "gpt-4o"}
    
    @property
    def fallback_llms(self) -> list[LLMConfig]:
        return [{"llm_type": "claude", "model_name": "claude-3-5-sonnet-20241022"}]
    
    async def execute(self, context: AgentContext) -> Dict[str, Any]:
        """
        Generate UI/UX design specifications.

        TODO: Implement full logic for colors, typography, components.
        """
        logger.info(f"🎨 [design_agent] ── STARTED ── session={context.session_id}")
        # TODO: Replace stub with real LLM design generation
        logger.info("🎨 [design_agent] ── COMPLETED")
        return {"status": "ok"}
    
    async def validate_input(self, context: AgentContext) -> None:
        logger.info(f"🎨 [design_agent] Validating input")
    
    async def on_cancel(self) -> None:
        logger.info("🎨 [design_agent] Cancelled")
