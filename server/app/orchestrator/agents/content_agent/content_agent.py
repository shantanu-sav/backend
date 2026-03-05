"""
Content Agent
=============

Generates project content using SSE (Server-Sent Events).
Uses existing context generation system.

Responsibilities:
- Generate business content
- Perform web research
- Scrape relevant information
- Stream progress via SSE
"""

from typing import Any, Dict
from ..base_agent import BaseAgent, AgentContext, AgentType, LLMConfig
from ...utils.trace import TraceContextLogger

logger = TraceContextLogger(__name__)


class ContentAgent(BaseAgent):
    """
    Generates project content with SSE streaming.
    Leverages existing context_worker infrastructure.
    """
    
    @property
    def name(self) -> str:
        return "content_agent"
    
    @property
    def description(self) -> str:
        return "Generates business content using web research and SSE"
    
    @property
    def version(self) -> str:
        return "1.0.0"
    
    @property
    def agent_type(self) -> AgentType:
        return AgentType.SHALLOW_REACT
    
    @property
    def timeout_seconds(self) -> int:
        return 300  # 5 minutes for web research
    
    @property
    def preferred_llm(self) -> LLMConfig:
        return {"llm_type": "openai", "model_name": "gpt-4o-mini"}
    
    @property
    def fallback_llms(self) -> list[LLMConfig]:
        return [{"llm_type": "openai", "model_name": "gpt-4o"}]
    
    async def execute(self, context: AgentContext) -> Dict[str, Any]:
        """
        Generate business content via web research and LLM.

        TODO: Implement full content/research logic.
        """
        logger.info(f"📝 [content_agent] ── STARTED ── session={context.session_id}")
        # TODO: Replace stub with real content generation
        logger.info("📝 [content_agent] ── COMPLETED")
        return {"status": "ok"}
    
    async def validate_input(self, context: AgentContext) -> None:
        logger.info(f"📝 [content_agent] Validating input")
    
    async def on_cancel(self) -> None:
        logger.info("📝 [content_agent] Cancelled")
