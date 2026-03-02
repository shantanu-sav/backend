"""
Backend Agent
=============

Generates backend code using SSR (Server-Side Rendering).
Runs in parallel with FrontendAgent.

Responsibilities:
- Generate API endpoints
- Implement database schemas
- Create authentication/authorization
- Set up middleware and utilities
"""

import logging
from typing import Any, Dict
from langgraph.graph import StateGraph, END
from ..base_agent import BaseAgent, AgentContext, AgentType, LLMConfig

logger = logging.getLogger(__name__)


class BackendAgent(BaseAgent):
    """
    Generates backend code.
    Executes in parallel with FrontendAgent for speed.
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
    
    def build_graph(self, context: AgentContext):
        """
        Build LangGraph for backend generation.
        
        TODO: Implement full backend code generation logic.
        """
        from typing import TypedDict

        class BackendState(TypedDict, total=False):
            prompt: str
            session_id: str
            project_uid: str
            user_id: int
            agent_outputs: dict
            metadata: dict
            backend_files: dict
            api_routes: list
            database_schema: dict
            migrations: list

        async def generate_backend(state: dict) -> dict:
            logger.info(f"🔧 [backend_agent] ── STARTED ── project={state.get('project_uid')}")
            prev_outputs = state.get("agent_outputs", {})
            logger.info(f"🔧 [backend_agent] Upstream agent outputs: {list(prev_outputs.keys())}")
            # TODO: Replace stub with real backend generation
            result = {
                "backend_files": {"src/index.ts": "// stub", "src/routes.ts": "// stub"},
                "api_routes": ["/api/health", "/api/users"],
                "database_schema": {"users": {"id": "int", "email": "string"}},
                "migrations": [],
            }
            logger.info(f"🔧 [backend_agent] ── COMPLETED ── files={list(result['backend_files'].keys())}")
            return result

        workflow = StateGraph(BackendState)
        workflow.add_node("generate_backend", generate_backend)
        workflow.set_entry_point("generate_backend")
        workflow.add_edge("generate_backend", END)
        return workflow.compile()
    
    async def validate_input(self, context: AgentContext) -> None:
        logger.info(f"🔧 [backend_agent] Validating input")
    
    async def on_cancel(self) -> None:
        logger.info("🔧 [backend_agent] Cancelled")
