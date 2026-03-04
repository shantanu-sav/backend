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

import logging
from typing import Any, Dict
from langgraph.graph import StateGraph, END
from ..base_agent import BaseAgent, AgentContext, AgentType, LLMConfig

logger = logging.getLogger(__name__)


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
    
    def build_graph(self, context: AgentContext):
        """
        Build LangGraph for content generation.
        
        TODO: Implement full content/research logic.
        """
        from typing import TypedDict

        class ContentState(TypedDict, total=False):
            prompt: str
            session_id: str
            project_uid: str
            user_id: int
            agent_outputs: dict
            metadata: dict
            business_content: dict
            research_data: list
            qa_pairs: list

        async def generate_content(state: dict) -> dict:
            logger.info(f"📝 [content_agent] ── STARTED ── project={state.get('project_uid')}")
            # TODO: Replace stub with real content generation
            result = {
                "business_content": {"summary": "stub business content"},
                "research_data": [],
                "qa_pairs": [],
            }
            logger.info(f"📝 [content_agent] ── COMPLETED ── content_keys={list(result.keys())}")
            return result

        workflow = StateGraph(ContentState)
        workflow.add_node("generate_content", generate_content)
        workflow.set_entry_point("generate_content")
        workflow.add_edge("generate_content", END)
        return workflow.compile()
    
    async def validate_input(self, context: AgentContext) -> None:
        logger.info(f"📝 [content_agent] Validating input")
    
    async def on_cancel(self) -> None:
        logger.info("📝 [content_agent] Cancelled")
