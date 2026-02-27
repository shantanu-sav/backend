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

from typing import Any, Dict
from langgraph.graph import StateGraph
from ..base_agent import BaseAgent, AgentContext, AgentType, LLMConfig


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
    
    async def build_graph(self, context: AgentContext) -> StateGraph:
        """
        Build LangGraph for code repair.
        
        TODO: Implement logic to:
        - Load existing project from repository
        - Parse modification request
        - Identify files to modify
        - Apply changes maintaining code style
        - Validate changes don't break existing functionality
        
        Returns graph with output:
        {
            "modified_files": [...],
            "changes_summary": "...",
            "validation_status": "success"
        }
        """
        # TODO: Implement graph nodes
        pass
    
    async def validate_input(self, context: AgentContext) -> None:
        """
        Validate input for repair operations.
        
        TODO: Check that:
        - Project ID exists
        - Modification request is clear
        - Project is accessible
        """
        pass
    
    async def on_cancel(self) -> None:
        """Handle cancellation - may need to rollback changes."""
        pass
