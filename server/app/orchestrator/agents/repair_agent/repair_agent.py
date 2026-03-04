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

import logging
from typing import Any, Dict
from langgraph.graph import StateGraph, END
from ..base_agent import BaseAgent, AgentContext, AgentType, LLMConfig

logger = logging.getLogger(__name__)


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
    
    def build_graph(self, context: AgentContext):
        """
        Build LangGraph for code repair.
        
        TODO: Implement full repair logic.
        """
        from typing import TypedDict

        class RepairState(TypedDict, total=False):
            prompt: str
            session_id: str
            project_uid: str
            user_id: int
            agent_outputs: dict
            metadata: dict
            modified_files: list
            changes_summary: str
            validation_status: str

        async def repair_code(state: dict) -> dict:
            logger.info(f"🔨 [repair_agent] ── STARTED ── project={state.get('project_uid')}")
            # TODO: Replace stub with real repair logic
            result = {
                "modified_files": [],
                "changes_summary": "No modifications applied (stub)",
                "validation_status": "success",
            }
            logger.info(f"🔨 [repair_agent] ── COMPLETED ── modified={len(result['modified_files'])} files, status={result['validation_status']}")
            return result

        workflow = StateGraph(RepairState)
        workflow.add_node("repair_code", repair_code)
        workflow.set_entry_point("repair_code")
        workflow.add_edge("repair_code", END)
        return workflow.compile()
    
    async def validate_input(self, context: AgentContext) -> None:
        logger.info(f"🔨 [repair_agent] Validating input")
    
    async def on_cancel(self) -> None:
        logger.info("🔨 [repair_agent] Cancelled")
