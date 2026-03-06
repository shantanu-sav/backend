"""
Repair Agent
============

Conditional agent - only runs for edit/repeat/edit project types.
Repairs or modifies existing project code.

Responsibilities:
- Load existing project code
- Understand requested modifications
- Apply changes to existing codebase
- Maintain code consistency
"""

from typing import Any, Dict
from ..base_agent import BaseAgent, AgentContext, AgentType, LLMConfig
from ...utils.trace import TraceContextLogger

logger = TraceContextLogger(__name__)


class RepairAgent(BaseAgent):
    """
    Repairs or modifies existing project code.
    Only executes when project type is edit/repeat/edit.
    """
    
    @property
    def name(self) -> str:
        return "repair_agent"
    
    @property
    def description(self) -> str:
        return "Repairs and modifies existing project code"
    
    @property
    def version(self) -> str:
        return "1.0.0"
    
    @property
    def agent_type(self) -> AgentType:
        return AgentType.SHALLOW_REACT
    
    @property
    def timeout_seconds(self) -> int:
        return 180
    
    @property
    def preferred_llm(self) -> LLMConfig:
        return {"llm_type": "openai", "model_name": "gpt-4o"}
    
    @property
    def fallback_llms(self) -> list[LLMConfig]:
        return [{"llm_type": "claude", "model_name": "claude-3-5-sonnet-20241022"}]
    
    async def execute(self, context: AgentContext) -> Dict[str, Any]:
        """
        Repair or modify existing project code.

        TODO: Implement full repair logic.
        """
        logger.info(f"🔨 [repair_agent] ── STARTED ── session={context.session_id}")
        # TODO: Replace stub with real repair logic
        logger.info("🔨 [repair_agent] ── COMPLETED")
        return {"status": "ok"}
    
    async def validate_input(self, context: AgentContext) -> None:
        logger.info(f"🔨 [repair_agent] Validating input")
    
    async def on_cancel(self) -> None:
        logger.info("🔨 [repair_agent] Cancelled")
