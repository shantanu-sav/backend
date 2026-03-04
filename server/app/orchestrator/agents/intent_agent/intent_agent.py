
"""Intent Agent
===========

PHASE 1 - INTENT ANALYSIS
Analyzes user intent and determines project requirements.

Responsibilities:
- Analyze user requirements and intent
- Determine appropriate tech stack
- Set project capabilities and constraints
- Output project blueprint for downstream agents
"""

import logging
from typing import Any, Dict
from langgraph.graph import StateGraph, END
from ..base_agent import BaseAgent, AgentContext, AgentType, LLMConfig

logger = logging.getLogger(__name__)


class IntentAgent(BaseAgent):
    """
    Analyzes user intent and determines project requirements.
    First agent in the pipeline - sets foundation for all others.
    """
    
    @property
    def name(self) -> str:
        return "intent_agent"
    
    @property
    def description(self) -> str:
        return "Analyzes user intent and determines project requirements"
    
    @property
    def version(self) -> str:
        return "1.0.0"
    
    @property
    def agent_type(self) -> AgentType:
        return AgentType.SINGLE_PASS
    
    @property
    def timeout_seconds(self) -> int:
        return 60
    
    @property
    def preferred_llm(self) -> LLMConfig:
        return {"llm_type": "openai", "model_name": "gpt-4o"}
    
    @property
    def fallback_llms(self) -> list[LLMConfig]:
        return [
            {"llm_type": "claude", "model_name": "claude-3-5-sonnet-20241022"},
            {"llm_type": "openai", "model_name": "gpt-4o-mini"}
        ]
    
    def build_graph(self, context: AgentContext):
        """
        Build LangGraph for tech stack determination.
        
        TODO: Implement full logic to:
        - Analyze user prompt
        - Determine frontend framework (React, Vue, etc.)
        - Determine backend requirements (Node.js, Python, etc.)
        - Identify database needs
        - Set deployment strategy
        """
        from typing import TypedDict

        class IntentState(TypedDict, total=False):
            prompt: str
            session_id: str
            project_uid: str
            user_id: int
            agent_outputs: dict
            metadata: dict
            tech_stack: dict
            capabilities: list
            constraints: list

        async def analyze_intent(state: dict) -> dict:
            logger.info(f"🧠 [intent_agent] ── STARTED ── prompt='{state.get('prompt', '')[:80]}...'")
            logger.info(f"🧠 [intent_agent] session_id={state.get('session_id')}, project_uid={state.get('project_uid')}")
            # TODO: Replace stub with real LLM analysis
            result = {
                "tech_stack": {
                    "frontend": "react",
                    "backend": "node",
                    "database": "postgresql",
                    "deployment": "vercel"
                },
                "capabilities": ["responsive_ui", "rest_api", "auth"],
                "constraints": [],
            }
            logger.info(f"🧠 [intent_agent] ── COMPLETED ── tech_stack={result['tech_stack']}")
            return result

        workflow = StateGraph(IntentState)
        workflow.add_node("analyze_intent", analyze_intent)
        workflow.set_entry_point("analyze_intent")
        workflow.add_edge("analyze_intent", END)
        return workflow.compile()
    
    async def validate_input(self, context: AgentContext) -> None:
        logger.info(f"🧠 [intent_agent] Validating input — prompt present: {bool(context.prompt)}")
    
    async def on_cancel(self) -> None:
        logger.info("🧠 [intent_agent] Cancelled")
