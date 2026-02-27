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
from langgraph.graph import StateGraph
from ..base_agent import BaseAgent, AgentContext, AgentType, LLMConfig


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
    
    async def build_graph(self, context: AgentContext) -> StateGraph:
        """
        Build LangGraph for content generation.
        
        TODO: Implement logic to:
        - Call existing content generation service
        - Stream progress via SSE (use context.emitter)
        - Perform web searches
        - Scrape relevant pages
        - Generate business content summary
        
        Returns graph with output:
        {
            "business_content": {...},
            "research_data": [...],
            "qa_pairs": [...]
        }
        """
        # TODO: Implement graph nodes
        # Note: Use existing ContextService and stream via context['emitter']
        pass
    
    async def validate_input(self, context: AgentContext) -> None:
        """
        Validate content generation inputs.
        
        TODO: Check that:
        - Project requirements exist
        - Emitter is available for SSE
        """
        pass
    
    async def on_cancel(self) -> None:
        """Handle cancellation - stop SSE stream."""
        pass
