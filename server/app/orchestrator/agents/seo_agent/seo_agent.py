"""
SEO Agent
=========

Generates complete SEO configuration for all website pages.

The Frontend Agent embeds this output directly into Next.js components:
<title>, <meta>, <link rel="canonical">, <meta property="og:...">,
<script type="application/ld+json">.

Pipeline Position: Phase 4 (after Intent + Design, before Frontend).
Dependencies: intent_agent (required), design_agent (optional).
"""

import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List
from typing_extensions import TypedDict

from langgraph.graph import StateGraph, END
from ..base_agent import BaseAgent, AgentContext, AgentType, LLMConfig


from .prompt import SYSTEM_PROMPT, USER_TEMPLATE

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# LangGraph State for SEO Agent
# ---------------------------------------------------------------------------

class SEOAgentState(TypedDict, total=False):
    """State flowing through the SEO agent graph."""
    # Inherited from pipeline initial state
    prompt: str
    session_id: str
    project_uid: str
    user_id: int
    agent_outputs: Dict[str, Any]
    metadata: Dict[str, Any]
    # SEO-specific fields
    intent_data: Dict[str, Any]
    design_data: Dict[str, Any]
    llm_prompt: str
    llm_response: str
    model_used: str
    seo_config: Dict[str, Any]
    page_count: int
    error: str


class SEOAgent(BaseAgent):
    """
    Generates complete SEO configuration for all website pages.

    Produces per-page metadata (title, description, OG tags, JSON-LD,
    canonical URLs, keyword targets, sitemap config) and site-wide
    robots directives.
    """

    # ── Identity ────────────────────────────────────────────────────

    @property
    def name(self) -> str:
        return "seo_agent"

    @property
    def description(self) -> str:
        return "Generates SEO metadata, structured data, and search config for all pages"

    @property
    def version(self) -> str:
        return "1.0.0"

    @property
    def agent_type(self) -> AgentType:
        return AgentType.SINGLE_PASS

    @property
    def timeout_seconds(self) -> int:
        return 60

    # ── Multi-model ─────────────────────────────────────────────────

    @property
    def preferred_llm(self) -> LLMConfig:
        return {"llm_type": "claude", "model_name": "claude-haiku-4-5-20251001"}

    @property
    def fallback_llms(self) -> list[LLMConfig]:
        return [
            {"llm_type": "claude", "model_name": "claude-3-5-sonnet-20241022"},
        ]

    # ── Graph State Class ───────────────────────────────────────────

    @property
    def graph_state_class(self) -> type:
        return SEOAgentState

    # ── Validation ──────────────────────────────────────────────────

    async def validate_input(self, context: AgentContext) -> None:
        """Ensure we have the minimum data needed to generate SEO config."""
        intent = self._extract_intent(context)
        if not intent.get("app_name"):
            raise ValueError(
                "SEO Agent requires 'app_name' in intent data. "
                "Ensure the intent agent ran first or the prompt contains app info."
            )
        if not intent.get("pages"):
            raise ValueError(
                "SEO Agent requires 'pages' in intent data. "
                "At least one page must be defined."
            )

    # ── Build Graph ─────────────────────────────────────────────────

    def build_graph(self, context: AgentContext) -> Any:
        """
        Build LangGraph for SEO generation.

        Graph flow:
            extract_inputs → build_prompt → call_llm → parse_validate → persist
        """
        workflow = StateGraph(SEOAgentState)

        # Add nodes using create_node_with_context to inject AgentContext
        workflow.add_node("extract_inputs", self.create_node_with_context(context, self._node_extract_inputs))
        workflow.add_node("build_prompt", self.create_node_with_context(context, self._node_build_prompt))
        workflow.add_node("call_llm", self.create_node_with_context(context, self._node_call_llm))
        workflow.add_node("parse_validate", self.create_node_with_context(context, self._node_parse_validate))
        workflow.add_node("persist", self.create_node_with_context(context, self._node_persist))

        # Wire edges
        workflow.set_entry_point("extract_inputs")
        workflow.add_edge("extract_inputs", "build_prompt")
        workflow.add_edge("build_prompt", "call_llm")
        workflow.add_edge("call_llm", "parse_validate")
        workflow.add_edge("parse_validate", "persist")
        workflow.add_edge("persist", END)

        return workflow.compile()

    # ── Graph Nodes ─────────────────────────────────────────────────

    async def _node_extract_inputs(self, state: SEOAgentState, context: AgentContext) -> dict:
        """Extract intent and design data from pipeline state."""
        await context.emitter.emit_progress(
            session_id=context.session_id,
            agent_name=self.name,
            progress_pct=10,
            message="Extracting intent and design data...",
        )

        intent_data = self._extract_intent(context)
        design_data = self._extract_design(context)

        logger.info(
            f"SEO Agent: extracted intent (app_name={intent_data.get('app_name')}, "
            f"pages={len(intent_data.get('pages', []))})"
        )

        return {
            "intent_data": intent_data,
            "design_data": design_data,
        }

    async def _node_build_prompt(self, state: SEOAgentState, context: AgentContext) -> dict:
        """Build the user prompt from extracted data."""
        await context.emitter.emit_progress(
            session_id=context.session_id,
            agent_name=self.name,
            progress_pct=25,
            message="Building SEO generation prompt...",
        )

        intent = state.get("intent_data", {})
        design = state.get("design_data", {})

        # Use design pages if richer than intent pages
        pages = intent.get("pages", ["/"])
        design_pages = design.get("pages")
        if design_pages and isinstance(design_pages, list) and len(design_pages) > len(pages):
            pages = design_pages

        timestamp = datetime.now(timezone.utc).isoformat()

        user_prompt = USER_TEMPLATE.format(
            app_name=intent.get("app_name", ""),
            app_description=intent.get("app_description", ""),
            app_type=intent.get("app_type", ""),
            primary_purpose=intent.get("primary_purpose", ""),
            target_audience=intent.get("target_audience", ""),
            key_features=json.dumps(intent.get("key_features", []), indent=2),
            pages=json.dumps(pages, indent=2),
            framework=design.get("framework", ""),
            brand_personality=design.get("brand_personality", ""),
            color_scheme=design.get("color_scheme", ""),
            layout_style=design.get("layout_style", ""),
            timestamp=timestamp,
        )

        return {"llm_prompt": user_prompt}

    async def _node_call_llm(self, state: SEOAgentState, context: AgentContext) -> dict:
        """Call the LLM via model_manager with system + user prompt.

        Uses ``self.acall_llm`` → ``model_manager.generate_with_fallback``
        which tries preferred_llm (haiku) first, then falls back through
        the configured fallback_llms (sonnet → gpt-4o-mini).
        """
        await context.emitter.emit_progress(
            session_id=context.session_id,
            agent_name=self.name,
            progress_pct=40,
            message="Calling LLM to generate SEO configuration...",
        )

        user_prompt = state.get("llm_prompt", "")
        full_prompt = f"{SYSTEM_PROMPT}\n\n{user_prompt}"

        content, model_used, _meta = await self.acall_llm(context, full_prompt)

        logger.info(f"SEO Agent: LLM responded, model_used={model_used}")

        return {
            "llm_response": content,
            "model_used": model_used,
        }

    async def _node_parse_validate(self, state: SEOAgentState, context: AgentContext) -> dict:
        """Parse JSON from LLM response and validate against SEOConfig schema."""
        await context.emitter.emit_progress(
            session_id=context.session_id,
            agent_name=self.name,
            progress_pct=70,
            message="Parsing and validating SEO configuration...",
        )

        raw_content = state.get("llm_response", "")
        cleaned = self._extract_json(raw_content)

        try:
            data = json.loads(cleaned)
        except json.JSONDecodeError as exc:
            logger.error(f"SEO Agent: JSON parse error: {exc}")
            logger.debug(f"SEO Agent: raw content was:\n{raw_content[:2000]}")
            raise ValueError(
                f"SEO Agent: LLM did not return valid JSON. Parse error: {exc}"
            ) from exc

        # ── Auto-truncate overlong fields before schema validation ──
        # meta_description capped at 160 (SEO sweet spot), schema allows 200
        for path, page in (data.get("pages") or {}).items():
            for field, limit in [("title", 60), ("og_title", 60), ("meta_description", 160), ("og_description", 165)]:
                val = page.get(field, "")
                if isinstance(val, str) and len(val) > limit:
                    truncated = self._smart_truncate(val, limit)
                    logger.info(
                        f"SEO Agent: auto-truncated {field} for '{path}' "
                        f"from {len(val)} to {len(truncated)} chars"
                    )
                    page[field] = truncated

        # ── Auto-pad short titles to reach 50-60 chars ──
        # Build contextual suffixes from intent data (app_name, app_type)
        app_name = state.get("intent_data", {}).get("app_name", "")
        app_type = state.get("intent_data", {}).get("app_type", "")
        # Use short brand token from app_name (first word or full if short)
        brand_token = app_name.split()[0] if app_name else ""
        type_token = app_type.capitalize() if app_type else "Site"

        # Contextual suffixes — business-relevant, ordered by length
        _pad_suffixes = [
            f" | {brand_token}" if brand_token else " | Shop",
            f" – {type_token}",
            f" | {brand_token} {type_token}" if brand_token else f" | {type_token}",
            f" – {brand_token} Online" if brand_token else " – Shop Online",
            f" | {app_name}" if app_name and len(app_name) <= 20 else f" | {brand_token} Online",
            f" – Your {type_token} Destination",
        ]
        for path, page in (data.get("pages") or {}).items():
            title = page.get("title", "")
            if isinstance(title, str) and len(title) < 50:
                original_len = len(title)
                padded = False
                for suffix in _pad_suffixes:
                    candidate = title + suffix
                    if 50 <= len(candidate) <= 60:
                        page["title"] = candidate
                        padded = True
                        break
                if not padded:
                    # No suffix lands in 50-60; pick shortest that gets to 50+
                    # then truncate to 60 if needed
                    for suffix in _pad_suffixes:
                        candidate = title + suffix
                        if len(candidate) >= 50:
                            if len(candidate) > 60:
                                candidate = candidate[:60].rsplit(" ", 1)[0].rstrip(".,;: ")
                            page["title"] = candidate
                            padded = True
                            break
                if padded:
                    logger.info(
                        f"SEO Agent: auto-padded title for '{path}' "
                        f"from {original_len} to {len(page['title'])} chars"
                    )

        # Validate via Pydantic schema
        from app.orchestrator.schemas.agents.seo_schemas import SEOConfig
        try:
            config = SEOConfig.model_validate(data)
        except Exception as exc:
            logger.error(f"SEO Agent: schema validation error: {exc}")
            raise ValueError(
                f"SEO Agent: LLM output does not match SEOConfig schema: {exc}"
            ) from exc

        seo_dict = config.model_dump()

        # ── Soft validation: warn on suboptimal lengths ──────────
        for path, page in seo_dict.get("pages", {}).items():
            title = page.get("title", "")
            meta = page.get("meta_description", "")
            keywords = page.get("keyword_targets", [])

            if len(title) < 50:
                logger.warning(
                    f"SEO Agent: title for '{path}' is {len(title)} chars "
                    f"(target 50-60): {title!r}"
                )
            elif len(title) > 60:
                logger.warning(
                    f"SEO Agent: title for '{path}' is {len(title)} chars "
                    f"(hard limit 60): {title!r}"
                )

            if len(meta) < 140:
                logger.warning(
                    f"SEO Agent: meta_description for '{path}' is {len(meta)} chars "
                    f"(target 150-160): {meta[:80]!r}..."
                )
            elif len(meta) > 165:
                logger.warning(
                    f"SEO Agent: meta_description for '{path}' is {len(meta)} chars "
                    f"(hard limit 165): {meta[:80]!r}..."
                )

            # Non-utility pages should have keywords
            utility_paths = {"/cart", "/checkout", "/error", "/404", "/500"}
            if path not in utility_paths and len(keywords) < 2:
                logger.warning(
                    f"SEO Agent: page '{path}' has only {len(keywords)} keyword "
                    f"targets (minimum 2 for non-utility pages)"
                )

        return {
            "seo_config": seo_dict,
            "page_count": len(seo_dict.get("pages", {})),
        }

    async def _node_persist(self, state: SEOAgentState, context: AgentContext) -> dict:
        """Save SEO config to project context memory."""
        await context.emitter.emit_progress(
            session_id=context.session_id,
            agent_name=self.name,
            progress_pct=90,
            message="Persisting SEO configuration...",
        )

        seo_config = state.get("seo_config", {})

        try:
            await context.memory.save_context_phase("seo", seo_config)
        except Exception as exc:
            logger.warning(f"SEO Agent: failed to persist SEO context: {exc}")

        await context.emitter.emit_progress(
            session_id=context.session_id,
            agent_name=self.name,
            progress_pct=100,
            message="SEO configuration complete.",
        )

        return {
            "seo_config": seo_config,
            "model_used": state.get("model_used", ""),
            "page_count": state.get("page_count", 0),
        }

    # ── Private helpers ─────────────────────────────────────────────

    def _extract_intent(self, context: AgentContext) -> Dict[str, Any]:
        """
        Extract intent data from context.

        Priority:
        1. Output from prior intent_agent
        2. metadata.intent
        3. Fallback: minimal from prompt
        """
        raw: Dict[str, Any] = {}

        intent_output = context.get_agent_output("intent_agent")
        if intent_output:
            for key in ("intent", "intent_data", "result"):
                if key in intent_output and isinstance(intent_output[key], dict):
                    raw = intent_output[key]
                    break
            if not raw:
                raw = intent_output

        if not raw:
            metadata = context.get("metadata", {})
            if "intent" in metadata and isinstance(metadata["intent"], dict):
                raw = metadata["intent"]

        if not raw:
            return {
                "app_name": context.prompt[:50] if context.prompt else "Untitled",
                "app_description": context.prompt or "",
                "app_type": "website",
                "primary_purpose": "",
                "target_audience": "",
                "key_features": [],
                "pages": ["/"],
            }

        # Normalise field names (Intent Agent may use business_name etc.)
        return {
            "app_name": raw.get("app_name") or raw.get("business_name", ""),
            "app_description": raw.get("app_description") or raw.get("business_description", ""),
            "app_type": raw.get("app_type") or raw.get("business_type", "website"),
            "primary_purpose": raw.get("primary_purpose", ""),
            "target_audience": raw.get("target_audience", ""),
            "key_features": raw.get("key_features", []),
            "pages": raw.get("pages", ["/"]),
        }

    def _extract_design(self, context: AgentContext) -> Dict[str, Any]:
        """
        Extract design data from context.

        Priority:
        1. Output from prior design_agent
        2. metadata.design
        3. Empty dict
        """
        raw: Dict[str, Any] = {}

        design_output = context.get_agent_output("design_agent")
        if design_output:
            for key in ("design", "design_data", "result", "blueprint"):
                if key in design_output and isinstance(design_output[key], dict):
                    raw = design_output[key]
                    break
            if not raw:
                raw = design_output

        if not raw:
            metadata = context.get("metadata", {})
            if "design" in metadata and isinstance(metadata["design"], dict):
                raw = metadata["design"]

        if not raw:
            return {}

        # Normalise field names (Design Agent may use style_direction)
        return {
            "brand_personality": raw.get("brand_personality") or raw.get("style_direction", ""),
            "color_scheme": raw.get("color_scheme", ""),
            "layout_style": raw.get("layout_style", ""),
            "framework": raw.get("framework", ""),
            "pages": raw.get("pages", []),
        }

    @staticmethod
    def _smart_truncate(text: str, limit: int) -> str:
        """
        Truncate text to within *limit* chars, preserving sentence completeness.

        Strategy:
        1. Try to cut at the last sentence boundary (. ! ?) within limit.
        2. If no sentence boundary found, fall back to last word boundary.
        3. If word-boundary result is too short (<limit-30), hard-cut at limit.
        """
        if len(text) <= limit:
            return text

        # Strategy 1: find last sentence-ending punctuation within limit
        candidate = text[:limit]
        last_period = -1
        for i in range(len(candidate) - 1, -1, -1):
            if candidate[i] in '.!?':
                last_period = i
                break

        if last_period > limit - 40:  # sentence boundary in last 40 chars
            truncated = candidate[:last_period + 1].rstrip()
            if len(truncated) >= limit - 30:
                return truncated

        # Strategy 2: word boundary
        truncated = candidate.rsplit(" ", 1)[0].rstrip(".,;: ")
        # Ensure it ends cleanly — append period if it doesn't end with punctuation
        if truncated and truncated[-1] not in '.!?':
            # Try to end at a natural phrase break
            if len(truncated) + 1 <= limit:
                truncated = truncated + "."

        if len(truncated) < limit - 30:
            truncated = text[:limit]  # fallback: hard cut

        return truncated

    @staticmethod
    def _extract_json(text: str) -> str:
        """
        Extract JSON from LLM output that may include markdown fences
        or surrounding prose.
        """
        text = text.strip()

        # Remove markdown code fences
        if text.startswith("```"):
            first_newline = text.index("\n") if "\n" in text else 3
            text = text[first_newline + 1:]
            if text.rstrip().endswith("```"):
                text = text.rstrip()[:-3]
            text = text.strip()

        # Find first '{' if text doesn't start with one
        if not text.startswith("{"):
            brace_idx = text.find("{")
            if brace_idx != -1:
                text = text[brace_idx:]

        # Find last '}' if text doesn't end with one
        if not text.endswith("}"):
            brace_idx = text.rfind("}")
            if brace_idx != -1:
                text = text[:brace_idx + 1]

        return text.strip()

    async def on_cancel(self) -> None:
        """No external resources to clean up."""
        pass



