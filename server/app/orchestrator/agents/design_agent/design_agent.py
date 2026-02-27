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

import logging
from typing import Any, Dict
from langgraph.graph import StateGraph, END
from ..base_agent import BaseAgent, AgentContext, AgentType, LLMConfig

logger = logging.getLogger(__name__)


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
    
    def build_graph(self, context: AgentContext):
        """
        Build LangGraph for design generation.
        
        TODO: Implement full logic for colors, typography, components.
        """
        from typing import TypedDict

        class DesignState(TypedDict, total=False):
            prompt: str
            session_id: str
            project_uid: str
            user_id: int
            agent_outputs: dict
            metadata: dict
            design_system: dict
            components: list
            layouts: list

        async def generate_design(state: dict) -> dict:
            logger.info(f"🎨 [design_agent] ── STARTED ── project={state.get('project_uid')}")
            # TODO: Replace stub with real LLM design generation
            result = {
                "design_system": {
                    "colors": {"primary": "#3B82F6", "secondary": "#10B981"},
                    "typography": {"heading": "Inter", "body": "Inter"},
                    "spacing": {"unit": 4}
                },
                "components": ["Header", "Footer", "Card", "Button"],
                "layouts": ["dashboard", "landing"],
            }
            logger.info(f"🎨 [design_agent] ── COMPLETED ── components={result['components']}")
            return result

        workflow = StateGraph(DesignState)
        workflow.add_node("generate_design", generate_design)
        workflow.set_entry_point("generate_design")
        workflow.add_edge("generate_design", END)
        return workflow.compile()
    
    async def validate_input(self, context: AgentContext) -> None:
        logger.info(f"🎨 [design_agent] Validating input")
    
    async def on_cancel(self) -> None:
        logger.info("🎨 [design_agent] Cancelled")
