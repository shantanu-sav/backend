
"""Intent Agent
===========

PHASE 1 - INTENT ANALYSIS
Analyzes user intent and determines project requirements.

Responsibilities:
- Analyze user requirements and intent
- Determine appropriate tech stack
- Set project capabilities and constraints
- Output project blueprint for downstream agents
"""

from typing import Any, Dict
from ..base_agent import BaseAgent, AgentContext, AgentType, LLMConfig
from ...utils.trace import TraceContextLogger

logger = TraceContextLogger(__name__)


class IntentAgent(BaseAgent):
    """
    Analyzes user intent and determines project requirements.
    First agent in the pipeline - sets foundation for all others.
    """
    
    @property
    def name(self) -> str:
        return "intent_agent"
    
    @property
    def description(self) -> str:
        return "Analyzes user intent and determines project requirements"
    
    @property
    def version(self) -> str:
        return "1.0.0"
    
    @property
    def agent_type(self) -> AgentType:
        return AgentType.SINGLE_PASS
    
    @property
    def timeout_seconds(self) -> int:
        return 60
    
    @property
    def preferred_llm(self) -> LLMConfig:
        return {"llm_type": "openai", "model_name": "gpt-4o"}
    
    @property
    def fallback_llms(self) -> list[LLMConfig]:
        return [
            {"llm_type": "claude", "model_name": "claude-3-5-sonnet-20241022"},
            {"llm_type": "openai", "model_name": "gpt-4o-mini"}
        ]
    
    async def execute(self, context: AgentContext) -> Dict[str, Any]:
        """
        Analyze user intent and determine project requirements.

        TODO: Implement full logic to:
        - Analyze user prompt
        - Determine frontend framework (React, Vue, etc.)
        - Determine backend requirements (Node.js, Python, etc.)
        - Identify database needs
        - Set deployment strategy
        """
        logger.info(f"🧠 [intent_agent] ── STARTED ── session={context.session_id}")
        # TODO: Replace stub with real LLM analysis
        logger.info("🧠 [intent_agent] ── COMPLETED")
        return {"status": "ok"}
    
    async def validate_input(self, context: AgentContext) -> None:
        logger.info(f"🧠 [intent_agent] Validating input — prompt present: {bool(context.prompt)}")
    
    async def on_cancel(self) -> None:
        logger.info("🧠 [intent_agent] Cancelled")
