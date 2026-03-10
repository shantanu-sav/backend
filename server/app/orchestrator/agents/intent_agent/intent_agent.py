
"""Intent Agent
===========

PHASE 1 - INTENT ANALYSIS
Analyzes user intent and determines project requirements.

Responsibilities:
- Analyze user requirements and intent
- Determine appropriate tech stack
- Set project capabilities and constraints
- Output project blueprint for downstream agents

NOTE: Currently returns a hardcoded intent output for frontend agent testing.
      Remove the STUB block and restore LLM generation when done testing.
"""

from typing import Any, Dict
from ..base_agent import BaseAgent, AgentContext, AgentType, LLMConfig
from ...utils.trace import TraceContextLogger

logger = TraceContextLogger(__name__)

# ── STUB: hardcoded intent output for frontend agent testing ─────────
_STUB_INTENT_OUTPUT = {
    "tech_stack": {
        "frontend": "react",
        "framework": "nextjs-14",
        "styling": "tailwindcss",
        "language": "typescript",
    },
    "capabilities": [
        "product_listing",
        "shopping_cart",
        "search",
        "responsive_design",
        "image_gallery",
        "filtering",
        "contact_form",
    ],
    "constraints": [
        "no_external_auth",
        "static_content_only",
        "no_backend",
    ],
    "project_type": "e-commerce",
    "complexity": "standard",
    "app_name": "GreenLeaf Plant Shop",
    "app_description": "E-commerce site for selling indoor and outdoor plants with hero section, shop with filters, about page, and cart",
    "app_type": "e-commerce",
    "primary_purpose": "Sell plants online with an engaging nature-inspired shopping experience",
    "target_audience": "Plant enthusiasts, home gardeners, interior decorators, eco-conscious consumers",
    "key_features": [
        "Hero section with featured plants",
        "Shop page with category and filter functionality",
        "About page with brand story",
        "Shopping cart with order management",
    ],
    "pages": ["/", "/shop", "/about", "/cart"],
}
# ── END STUB ─────────────────────────────────────────────────────────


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
    
    async def execute(self, context: AgentContext) -> Dict[str, Any]:
        """
        Analyze user intent and determine project requirements.

        Currently returns a hardcoded stub intent for frontend agent testing.
        TODO: Replace stub with real LLM analysis.
        """
        logger.info(f"🧠 [intent_agent] ── STARTED (STUB) ── session={context.session_id}")

        result = {**_STUB_INTENT_OUTPUT, "status": "ok"}

        logger.info("🧠 [intent_agent] ── COMPLETED (STUB) ── returning hardcoded intent")
        return result
    
    async def validate_input(self, context: AgentContext) -> None:
        logger.info(f"🧠 [intent_agent] Validating input — prompt present: {bool(context.prompt)}")
    
    async def on_cancel(self) -> None:
        logger.info("🧠 [intent_agent] Cancelled")
