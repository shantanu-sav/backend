"""
Research Agent
==============

Performs web research, competitor analysis, and market research
to inform downstream agents (content, design, SEO, frontend).

Responsibilities:
    - Search the web for relevant information about the project domain
    - Analyse competitor websites and extract patterns
    - Gather market data, trends, and audience insights
    - Summarise findings into structured output consumed by other agents

Execution Strategy: SHALLOW_REACT
    Uses a tool loop to call search/scrape tools iteratively,
    synthesise results, and decide when enough data has been collected.

Dependencies:
    - Runs after intent_agent (needs the parsed intent / app description)
    - Feeds into content_agent, design_agent, seo_agent, frontend_agent
"""

from __future__ import annotations

from typing import Any, Dict, List
import json
from ..base_agent import BaseAgent, AgentContext, AgentType, LLMConfig
from ...utils.trace import TraceContextLogger
from .config import ResearchAgentConfig
from .schema import ResearchOutput
from ...hitl.models import InterruptKind

logger = TraceContextLogger(__name__)

# Default configuration (can be overridden via environment or config file)
_config = ResearchAgentConfig()


class ResearchAgent(BaseAgent):
    """
    Performs web research and competitor analysis.

    The agent queries external search APIs, scrapes public pages,
    and synthesises the results into a ``ResearchOutput`` that
    downstream agents consume.
    """

    # ------------------------------------------------------------------
    # Identity
    # ------------------------------------------------------------------

    @property
    def name(self) -> str:
        return "research_agent"

    @property
    def description(self) -> str:
        return "Performs web research, competitor analysis, and market insights"

    @property
    def version(self) -> str:
        return "1.0.0"

    @property
    def agent_type(self) -> AgentType:
        return AgentType.SHALLOW_REACT

    @property
    def timeout_seconds(self) -> int:
        return _config.timeout_seconds

    # ------------------------------------------------------------------
    # LLM configuration
    # ------------------------------------------------------------------

    @property
    def preferred_llm(self) -> LLMConfig:
        return {"llm_type": "openai", "model_name": "gpt-4o-mini"}

    @property
    def fallback_llms(self) -> list[LLMConfig]:
        return [
            {"llm_type": "openai", "model_name": "gpt-4o"},
            {"llm_type": "anthropic", "model_name": "claude-3-5-sonnet-20241022"},
        ]

    # ------------------------------------------------------------------
    # Execution
    # ------------------------------------------------------------------

    async def execute(self, context: AgentContext) -> Dict[str, Any]:
        """
        Run the research pipeline.

        Steps (to be implemented):
            1. Read intent output from upstream ``intent_agent``.
            2. Build search queries from the app description / niche.
            3. Call web-search tool (e.g. Tavily, SerpAPI, or scraper).
            4. Optionally scrape top competitor URLs.
            5. Synthesise findings via LLM into ``ResearchOutput``.
            6. Emit SSE progress events at each stage.
            7. Return structured output for downstream agents.

        Args:
            context: AgentContext with prompt, session info, and emitter.

        Returns:
            Dict matching ``ResearchOutput`` schema.
        """
        logger.info(
            f"🔍 [research_agent] ── STARTED ── session={context.session_id}"
        )

        # ── Step 1: Read upstream intent ──────────────────────────────
        intent_output = context.get_agent_output("intent_agent") or {}
        app_name = intent_output.get("app_name", "")
        app_description = intent_output.get("description", context.prompt)

        logger.info(
            f"🔍 [research_agent] Researching: {app_name or 'unknown app'}"
        )

        # ── TODO: Implement research steps ────────────────────────────
        # 2. Build search queries
        # 3. Call web search tool
        # 4. Scrape competitor pages
        # 5. Synthesise via LLM
        await context.emitter.emit_progress(
            session_id=context.session_id,
            agent_name=self.name,
            progress_pct=15,
            message="Context Generation Started",
        )
        # ── Stub output ───────────────────────────────────────────────
        output = ResearchOutput(
            summary=f"Research stub for: {app_description[:120]}",
            sources=[],
            competitor_insights=[],
            market_trends=[],
            audience_insights={},
            keywords=[],
        )
        await context.emitter.emit_progress(
            session_id=context.session_id,
            agent_name=self.name,
            progress_pct=15,
            message="web_search_complete",
        )
        await context.emitter.emit_progress(
            session_id=context.session_id,
            agent_name=self.name,
            progress_pct=15,
            message="scraping_complete",
        )

        # ── Step 3: Generate follow-up questions via LLM ─────────────
        # TODO: Replace stub with LLM-generated questions based on
        #       research findings and intent gaps.
        questions = self._build_questions(context)

        # ── Step 4: Interrupt — send questions to UI, wait for answers ─
        

        response = await context.ask_human.ask(
            kind=InterruptKind.TEXT_INPUT,
            title="Follow-up questions",
            description="Please answer these questions to help us build your project.",
            default_value="No additional context provided.",
            timeout_seconds=600,
            metadata={
                "type": "business_context",
                "project_uid": context.project_uid,
                "questions": {"follow_up_questions": questions},
            },
        )

        # response.value contains the user's answers
        user_response = response.value

        logger.info("🔍 [research_agent] ── RESUMED with user answers")

        await context.emitter.emit_progress(
            session_id=context.session_id,
            agent_name=self.name,
            progress_pct=90,
            message="answers_received",
        )

        # ── Step 5: Build final output ────────────────────────────────
        # Store user answers as qa_answer phase in output for downstream agents
        research_output = {
            "success": True,
            "project_uid": context.project_uid,
            "type": "business_context",
            "message": "Research complete with user context",
            "qa_answers": user_response,
            "research": output.model_dump(),
        }

        await context.emitter.emit_progress(
            session_id=context.session_id,
            agent_name=self.name,
            progress_pct=100,
            message=json.dumps(research_output),
        )

        logger.info("🔍 [research_agent] ── COMPLETED")
        return research_output

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _build_questions(self, context: AgentContext) -> List[Dict[str, Any]]:
        """
        Build follow-up questions based on intent and research gaps.

        TODO: Replace with LLM-generated questions using research findings.
        """
        intent_output = context.get_agent_output("intent_agent") or {}
        app_name = intent_output.get("app_name", "your project")

        return [
            {
                "id": 1,
                "topic": "business core",
                "question": (
                    f"We see you want to create {app_name}, but we need more details. "
                    "What is the exact business name you want to use?"
                ),
                "answer_format": 'A short name, e.g., "TechZone Electronics"',
                "answer": None,
            },
            {
                "id": 2,
                "topic": "products & services",
                "question": (
                    "What main product categories or services will you offer? "
                    "(e.g., phones, laptops, gaming, home appliances, accessories)"
                ),
                "answer_format": "A bullet-style list of 4\u201310 main categories",
                "answer": None,
            },
            {
                "id": 3,
                "topic": "target customers",
                "question": (
                    "Who is your primary target audience? "
                    "(e.g., budget shoppers, gamers, small businesses, professionals)"
                ),
                "answer_format": "1\u20133 short audience descriptions",
                "answer": None,
            },
            {
                "id": 4,
                "topic": "website goals",
                "question": (
                    "Is your website mainly for online sales, showcasing products "
                    "before in-store purchase, or just presenting your brand and catalog?"
                ),
                "answer_format": "Choose one main goal and optionally 1\u20132 secondary goals",
                "answer": None,
            },
            {
                "id": 5,
                "topic": "design & branding",
                "question": (
                    "What style and colors do you want for the website? "
                    "(e.g., modern and dark with neon accents, or clean and light)"
                ),
                "answer_format": "2\u20133 adjectives for style plus 2\u20133 main colors",
                "answer": None,
            },
        ]

    # ------------------------------------------------------------------
    # Lifecycle hooks
    # ------------------------------------------------------------------

    async def validate_input(self, context: AgentContext) -> None:
        """Validate that upstream intent data is available."""
        logger.info("🔍 [research_agent] Validating input")

    async def on_cancel(self) -> None:
        """Clean up any in-flight HTTP requests on cancellation."""
        logger.info("🔍 [research_agent] Cancelled")
