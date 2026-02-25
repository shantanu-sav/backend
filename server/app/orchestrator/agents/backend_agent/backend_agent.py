"""
Backend Agent
=============

Generates backend code using SSR (Server-Side Rendering).
Runs in parallel with ForegroundAgent.

Responsibilities:
- Generate API endpoints
- Implement database schemas
- Create authentication/authorization
- Set up middleware and utilities
"""

from typing import Any, Dict
from langgraph.graph import StateGraph
from ..base_agent import BaseAgent, AgentContext, AgentType, LLMConfig


class BackendAgent(BaseAgent):
    """
    Generates backend code using SSR approach.
    Executes in parallel with ForegroundAgent for speed.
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
    
    async def build_graph(self, context: AgentContext) -> StateGraph:
        """
        Build LangGraph for backend generation.
        
        TODO: Implement logic to:
        - Read tech stack and integration plan
        - Generate API route handlers
        - Create database models and migrations
        - Implement authentication middleware
        - Generate validation schemas
        - Set up environment configuration
        
        Returns graph with output:
        {
            "backend_files": {...},
            "api_routes": [...],
            "database_schema": {...},
            "migrations": [...]
        }
        """
        # TODO: Implement graph nodes
        pass
    
    async def validate_input(self, context: AgentContext) -> None:
        """
        Validate backend generation inputs.
        
        TODO: Check that:
        - Tech stack includes backend framework
        - Integration plan exists
        - Database requirements are defined
        """
        pass
    
    async def on_cancel(self) -> None:
        """Handle cancellation."""
        pass
