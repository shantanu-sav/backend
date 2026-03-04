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

import logging
from typing import Any, Dict
from langgraph.graph import StateGraph, END
from ..base_agent import BaseAgent, AgentContext, AgentType, LLMConfig

logger = logging.getLogger(__name__)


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
        return {"llm_type": "openai", "model_name": "gpt-4o"}
    
    @property
    def fallback_llms(self) -> list[LLMConfig]:
        return [{"llm_type": "claude", "model_name": "claude-3-5-sonnet-20241022"}]
    
    def build_graph(self, context: AgentContext):
        """
        Build LangGraph for frontend generation.
        
        TODO: Implement full code generation logic.
        """
        from typing import TypedDict

        class FrontendState(TypedDict, total=False):
            prompt: str
            session_id: str
            project_uid: str
            user_id: int
            agent_outputs: dict
            metadata: dict
            frontend_files: dict
            components: list
            routes: list
            package_json: dict

        async def generate_frontend(state: dict) -> dict:
            logger.info(f"⚛️  [frontend_agent] ── STARTED ── project={state.get('project_uid')}")
            prev_outputs = state.get("agent_outputs", {})
            logger.info(f"⚛️  [frontend_agent] Upstream agent outputs: {list(prev_outputs.keys())}")
            # TODO: Replace stub with real frontend generation
            result = {
                "frontend_files": {"src/App.tsx": "// stub"},
                "components": ["App", "Header", "Footer"],
                "routes": ["/", "/about"],
                "package_json": {"name": "frontend", "version": "1.0.0"},
            }
            logger.info(f"⚛️  [frontend_agent] ── COMPLETED ── files={list(result['frontend_files'].keys())}")
            return result

        workflow = StateGraph(FrontendState)
        workflow.add_node("generate_frontend", generate_frontend)
        workflow.set_entry_point("generate_frontend")
        workflow.add_edge("generate_frontend", END)
        return workflow.compile()
    
    async def validate_input(self, context: AgentContext) -> None:
        logger.info(f"⚛️  [frontend_agent] Validating input")
    
    async def on_cancel(self) -> None:
        logger.info("⚛️  [frontend_agent] Cancelled")
