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
from langgraph.graph import StateGraph
from ..base_agent import BaseAgent, AgentContext, AgentType, LLMConfig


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
        # Note: Google/Gemini provider not yet in ModelManager, using OpenAI
        return {"llm_type": "openai", "model_name": "gpt-4o"}
    
    @property
    def fallback_llms(self) -> list[LLMConfig]:
        return [{"llm_type": "claude", "model_name": "claude-3-5-sonnet-20241022"}]
    
    async def build_graph(self, context: AgentContext) -> StateGraph:
        """
        Build LangGraph for frontend generation.
        
        TODO: Implement logic to:
        - Read tech stack from think_agent
        - Generate component structure
        - Create pages/routes based on requirements
        - Implement UI state management
        - Generate API integration code
        - Apply design system
        
        Returns graph with output:
        {
            "frontend_files": {...},
            "components": [...],
            "routes": [...],
            "package_json": {...}
        }
        """
        # TODO: Implement graph nodes
        pass
    
    async def validate_input(self, context: AgentContext) -> None:
        """
        Validate frontend generation inputs.
        
        TODO: Check that:
        - Tech stack includes frontend framework
        - Design specifications exist
        - API contracts are defined
        """
        pass
    
    async def on_cancel(self) -> None:
        """Handle cancellation."""
        pass
