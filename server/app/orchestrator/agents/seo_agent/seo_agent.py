"""
SEO Agent
=========

Generates complete, production-ready SEO configuration for every page of
a website project.  The Frontend Agent consumes this output directly to
embed <title>, <meta>, <link rel="canonical">, <meta property="og:...">,
and <script type="application/ld+json"> into Next.js page components.

Pipeline Position : Phase 3 (after Intent + Architecture, before Frontend).
Dependencies      : intent_agent (business context), architecture_agent (pages & visual identity).
Inputs            : intent_agent and architecture_agent outputs are interconnected — intent
                    runs first, architecture builds on intent, and SEO analyzes both together.
Output            : Strict JSON matching SEOConfig Pydantic schema.

Modes:
  Fresh Build          — generate SEO for all pages from scratch.
  Conversational Update — delta (new pages only) or re-optimise (all pages
                          with new SEO focus).  Detected via is_modification
                          flag from intent_agent output.
"""

import json
from datetime import datetime, timezone
from typing import Any, Dict, List

from ..base_agent import BaseAgent, AgentContext, AgentType, LLMConfig
from ...utils.trace import TraceContextLogger
from ..utils.intent_helpers import extract_intent_and_routing
from .prompt import SYSTEM_PROMPT, USER_TEMPLATE, UPDATE_TEMPLATE

# Module-level logger — auto-includes trace_id in all log messages.
logger = TraceContextLogger(__name__)


class SEOAgent(BaseAgent):
    """
    Generates a strict-JSON SEO configuration consumed by the Frontend Agent.

    Responsibilities
    ----------------
    * Per-page metadata: title (50-60 chars), meta description (150-160 chars),
      OG tags, Twitter card, canonical URL, JSON-LD structured data, keywords,
      and sitemap hints.
    * Site-wide directives: global keywords, robots allow/disallow, base URL.

    Data Flow
    ---------
    intent_agent → architecture_agent → seo_agent (sequential pipeline).
    Both upstream outputs are interconnected and analyzed together:
    - **Intent agent** — app name, description, type, purpose, audience, features, pages.
    - **Architecture agent** — page list with sections, framework, color palette, seo_framework.
    """

    # ── Identity Properties ─────────────────────────────────────────
    # Each property uniquely identifies this agent in the registry and
    # controls orchestrator behaviour (timeouts, execution strategy).

    @property
    def name(self) -> str:
        """Unique snake_case identifier used by the pipeline registry."""
        return "seo_agent"

    @property
    def description(self) -> str:
        """Human-readable one-liner shown in the agent registry."""
        return "Generates SEO metadata, structured data, and search config for all pages"

    @property
    def version(self) -> str:
        """Semver string — bump when output schema or behaviour changes."""
        return "1.0.0"

    @property
    def agent_type(self) -> AgentType:
        """Single LLM call; no tool-use loop required."""
        return AgentType.SINGLE_PASS

    @property
    def timeout_seconds(self) -> int:
        """Max wall-clock seconds before the orchestrator kills this agent."""
        return 60

    # ── LLM Configuration ───────────────────────────────────────────
    # Preferred: Claude Haiku (fast, cost-effective for structured output).
    # Fallback : OpenAI GPT (used if Claude is unavailable/errors).
    # base_agent.py call_llm() reads preferred_llm and passes it to
    # model_manager.generate_with_fallback — we do NOT modify those files.

    @property
    def preferred_llm(self) -> LLMConfig:
        """Primary model — Claude Haiku for speed and structured JSON."""
        return {"llm_type": "claude", "model_name": "claude-haiku-4-5-20251001"}

    @property
    def fallback_llms(self) -> list[LLMConfig]:
        """Ordered fallback list if Claude Haiku is unavailable."""
        return [
            {"llm_type": "openai", "model_name": "gpt-5.1"},
        ]

    # ── Input Validation ────────────────────────────────────────────

    async def validate_input(self, context: AgentContext) -> None:
        """
        Pre-flight validation — runs BEFORE execute().

        Kept lightweight to avoid duplicate context reads.
        Actual data validation happens in execute() after the single fetch.
        """
        # No context fetches here — execute() reads once and validates inline.
        pass

    # ── Core Execution ──────────────────────────────────────────────

    async def execute(self, context: AgentContext) -> Dict[str, Any]:
        """
        Main execution method called by the orchestrator.

        Pipeline:
            1. Extract intent data   (business context)  from intent_agent output.
            2. Extract architecture data (pages & brand) from architecture_agent output.
            3. Merge & normalise the page list (architecture is authoritative).
            4. Build the full LLM prompt from SYSTEM_PROMPT + USER_TEMPLATE.
            5. Call the LLM via acall_llm (Haiku preferred, GPT fallback).
            6. Parse the raw response, extract JSON, auto-fix field lengths.
            7. Validate against SEOConfig Pydantic schema (strict).
            8. Persist to context memory for downstream agents.
            9. Return strict JSON dict: {seo_config}.
        """
        logger.info(f"[seo_agent] ── STARTED ── session={context.session_id}")

        # ── Step 1: Extract intent data (business context) ──────────
        # Source: intent_agent output → {business_name, business_description, ...}
        await context.emitter.emit_progress(
            session_id=context.session_id,
            agent_name=self.name,
            progress_pct=10,
            message="Extracting intent and architecture data for SEO generation...",
        )

        intent_data = await self._extract_intent(context)
        logger.info(
            f"[seo_agent] Intent extracted — business_name={intent_data.get('business_name')!r}, "
            f"business_type={intent_data.get('business_type')!r}, "
            f"features={len(intent_data.get('features', []))}"
        )

        # Ensure business_name is never empty — use prompt as last-resort fallback
        if not intent_data.get("business_name"):
            fallback_name = context.prompt[:50] if context.prompt else "Untitled"
            intent_data["business_name"] = fallback_name
            logger.warning(
                f"[seo_agent] business_name empty after _extract_intent — "
                f"using prompt fallback: {fallback_name!r}"
            )

        # ── Step 2: Extract architecture data (pages & visual identity) ───
        # Source: dual-layer context → {pages, framework, color_scheme, ...}
        # Architecture agent builds on intent; both are analyzed together for SEO.
        architecture_data = await self._extract_architecture(context)
        logger.info(
            f"[seo_agent] Architecture extracted — "
            f"pages={len(architecture_data.get('pages', []))}, "
            f"seo_framework={'present' if architecture_data.get('seo_framework') else 'empty'}, "
            f"color_palette={'present' if architecture_data.get('color_palette') else 'empty'}"
        )

        # When architecture has no pages, _resolve_pages() will fall back
        # to intent pages automatically.
        if not architecture_data.get("pages"):
            logger.info(
                "[seo_agent] No pages from architecture_agent — intent pages will be used"
            )

        # ── Step 2b: Detect conversational update mode ──────────────
        # Reads is_modification from intent_agent output (matching
        # architecture_agent._prepare_context() pattern).
        is_update, update_mode, change_description = await self._detect_update_mode(context)

        # Load existing SEO config when in update mode — needed for
        # delta merge and for the UPDATE_TEMPLATE prompt context.
        existing_seo: Dict[str, Any] = {}
        if is_update:
            existing_seo = await self._load_existing_seo(context)

        # ── Step 3: Resolve authoritative page list ─────────────────
        # Architecture pages are the definitive source.  Intent pages are a
        # fallback only when architecture provides nothing (should not happen
        # after validate_input, but defensive coding).
        pages = self._resolve_pages(intent_data, architecture_data)
        logger.info(f"[seo_agent] Resolved {len(pages)} pages for SEO generation")

        # In delta mode, only generate SEO for pages not in the existing config.
        # The merge step later will combine new + existing.
        if is_update and update_mode == "delta" and existing_seo:
            existing_paths = set(existing_seo.get("pages", {}).keys())
            new_pages = [p for p in pages if p not in existing_paths]
            if new_pages:
                logger.info(
                    f"[seo_agent] Delta mode — generating SEO for {len(new_pages)} "
                    f"new pages (skipping {len(existing_paths)} existing)"
                )
                pages = new_pages
            else:
                # No new pages — re-optimise all instead of returning empty
                logger.info(
                    "[seo_agent] Delta mode but no new pages found — "
                    "switching to reoptimize"
                )
                update_mode = "reoptimize"

        # ── Step 4: Build the LLM prompt ────────────────────────────
        await context.emitter.emit_progress(
            session_id=context.session_id,
            agent_name=self.name,
            progress_pct=25,
            message="Building SEO generation prompt...",
        )

        # Select template based on mode and format the user prompt.
        if is_update:
            # For delta updates, pass a compact summary instead of the full existing_seo
            # to reduce token usage. Only existing page paths and keywords are needed.
            if update_mode == "delta" and existing_seo:
                existing_summary = {
                    "existing_page_paths": list(existing_seo.get("pages", {}).keys()),
                    "existing_keywords_per_page": {
                        path: page.get("keyword_targets", [])
                        for path, page in existing_seo.get("pages", {}).items()
                    },
                    "global_keywords": existing_seo.get("global_keywords", []),
                }
                existing_seo_str = json.dumps(existing_summary, indent=2)
            else:
                # For reoptimize, pass the full config
                existing_seo_str = json.dumps(existing_seo, indent=2)

            user_prompt = UPDATE_TEMPLATE.format(
                update_mode=update_mode,
                change_description=change_description,
                business_name=intent_data.get("business_name", ""),
                business_description=intent_data.get("business_description", ""),
                business_type=intent_data.get("business_type", ""),
                tone=intent_data.get("tone", ""),
                target_audience=intent_data.get("target_audience", ""),
                features=json.dumps(intent_data.get("features", []), indent=2),
                pages=json.dumps(pages, indent=2),
                seo_framework=json.dumps(architecture_data.get("seo_framework", {}), indent=2),
                color_palette=json.dumps(architecture_data.get("color_palette", {}), indent=2),
                existing_seo_config=existing_seo_str,
            )
            logger.info(
                f"[seo_agent] Using UPDATE_TEMPLATE — mode={update_mode}, "
                f"pages={len(pages)}"
            )
        else:
            # Format the user template with combined intent + architecture data.
            user_prompt = USER_TEMPLATE.format(
                business_name=intent_data.get("business_name", ""),
                business_description=intent_data.get("business_description", ""),
                business_type=intent_data.get("business_type", ""),
                tone=intent_data.get("tone", ""),
                target_audience=intent_data.get("target_audience", ""),
                features=json.dumps(intent_data.get("features", []), indent=2),
                pages=json.dumps(pages, indent=2),
                seo_framework=json.dumps(architecture_data.get("seo_framework", {}), indent=2),
                color_palette=json.dumps(architecture_data.get("color_palette", {}), indent=2),
            )

        # Combine system prompt and user prompt into full prompt string.
        full_prompt = f"{SYSTEM_PROMPT}\n\n{user_prompt}"

        # ── Step 5: Call the LLM ────────────────────────────────────
        # Uses base_agent.acall_llm → call_llm → model_manager.generate_with_fallback.
        # Preferred: Claude Haiku.  Fallback: handled by model_manager.
        await context.emitter.emit_progress(
            session_id=context.session_id,
            agent_name=self.name,
            progress_pct=40,
            message="Generating SEO configuration via LLM...",
        )

        content, model_used, _meta = await self.acall_llm(context, full_prompt)
        logger.info(f"[seo_agent] LLM responded — model_used={model_used}")

        # ── Step 6-7: Parse, auto-fix, and validate ─────────────────
        await context.emitter.emit_progress(
            session_id=context.session_id,
            agent_name=self.name,
            progress_pct=70,
            message="Parsing and validating SEO configuration...",
        )

        seo_config = self._parse_and_validate(content, intent_data)
        logger.info(
            f"[seo_agent] Validated SEO config — {len(seo_config.get('pages', {}))} pages, "
            f"global_keywords={len(seo_config.get('global_keywords', []))}"
        )

        # ── Step 6b: Merge with existing config in delta mode ────────
        if is_update and existing_seo:
            seo_config = self._merge_seo_configs(existing_seo, seo_config, update_mode)

        # ── Step 8: Persist to conversation memory ──────────────────
        # The graph_builder auto-persists the return dict to the
        # dual-layer context (Redis L1 + Postgres L2) as phase="seo".
        # Downstream agents read via:
        #   context.get_agent_output("seo_agent")["seo_config"]  (in-memory)
        #   context.ctx.read("seo")["seo_config"]                (dual-layer)
        #
        # We also explicitly write to conversation memory here as a
        # belt-and-suspenders measure for conversational sessions.
        await context.emitter.emit_progress(
            session_id=context.session_id,
            agent_name=self.name,
            progress_pct=90,
            message="Persisting SEO configuration...",
        )

        try:
            await context.memory.save_context_phase("seo", seo_config)
            logger.info("[seo_agent] SEO config persisted to conversation memory")
        except Exception as exc:
            logger.warning(f"[seo_agent] Failed to persist SEO to conversation memory: {exc}")

        # ── Step 9: Return strict JSON output ───────────────────────
        await context.emitter.emit_progress(
            session_id=context.session_id,
            agent_name=self.name,
            progress_pct=100,
            message="SEO configuration complete.",
        )

        logger.info(
            f"[seo_agent] ── COMPLETED ── "
            f"pages={len(seo_config.get('pages', {}))}, model={model_used}"
        )

        return {
            "seo_config": seo_config,
        }

    # ── Page Resolution ─────────────────────────────────────────────

    def _resolve_pages(
        self, intent_data: Dict[str, Any], architecture_data: Dict[str, Any]
    ) -> List[str]:
        """
        Build the merged flat list of page path strings for SEO.

        Both intent and architecture agents contribute pages. Architecture pages are
        richer (contain sections) and built on top of intent pages, so
        when both are present the architecture list is preferred since it
        reflects the final page architecture.

        Architecture pages may arrive as rich objects:
            [{"path": "/", "name": "Home", "sections": [...]}, ...]
        or as flat strings:
            ["/", "/about", "/shop"]

        This method normalises both forms into flat path strings that the
        SEO prompt and schema expect, e.g. ["/", "/about", "/shop"].

        Returns:
            A deduplicated list of page path strings.
        """
        # -- Extract architecture pages (built on top of intent) --
        architecture_pages_raw = architecture_data.get("pages", [])
        architecture_paths: List[str] = []

        if architecture_pages_raw and isinstance(architecture_pages_raw, list):
            for page in architecture_pages_raw:
                if isinstance(page, dict) and "path" in page:
                    # Rich page object → extract path string
                    architecture_paths.append(page["path"])
                elif isinstance(page, str):
                    # Already a flat string
                    architecture_paths.append(page)

        # -- Use architecture pages when available (they are built on intent pages),
        #    fall back to intent pages if architecture didn't produce any --
        if architecture_paths:
            pages = architecture_paths
            logger.info(
                f"[seo_agent] Using architecture_agent pages ({len(pages)} pages)"
            )
        else:
            pages = intent_data.get("pages", ["/"])
            logger.info(
                f"[seo_agent] Falling back to intent_agent pages ({len(pages)} pages)"
            )

        # Deduplicate while preserving order
        seen: set[str] = set()
        unique_pages: List[str] = []
        for p in pages:
            if p not in seen:
                seen.add(p)
                unique_pages.append(p)

        # Guarantee at least the homepage
        if not unique_pages:
            unique_pages = ["/"]
            logger.warning("[seo_agent] No pages found — defaulting to ['/']")

        return unique_pages

    # ── Parse & Validate ────────────────────────────────────────────

    def _parse_and_validate(
        self, raw_content: str, intent_data: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Parse LLM JSON response, auto-fix SEO field lengths, and validate
        against the SEOConfig Pydantic schema.

        Steps:
            1. Strip markdown fences / prose → extract raw JSON string.
            2. json.loads → Python dict.
            3. Auto-truncate overlong titles and descriptions.
            4. Auto-pad short titles with brand/type suffixes.
            5. Validate via SEOConfig.model_validate (Pydantic v2).
            6. Run soft-validation warnings for suboptimal lengths.

        Args:
            raw_content: Raw text from the LLM (may include fences/prose).
            intent_data: Extracted intent dict (used for brand padding).

        Returns:
            Validated seo_config dict.

        Raises:
            ValueError: If JSON parsing or schema validation fails.
        """
        # Step 1: Extract clean JSON from LLM output
        cleaned = self._extract_json(raw_content)

        # Step 2: Parse into Python dict
        try:
            data = json.loads(cleaned)
        except json.JSONDecodeError as exc:
            logger.error(f"[seo_agent] JSON parse error: {exc}")
            logger.debug(f"[seo_agent] Raw content (first 2000 chars):\n{raw_content[:2000]}")
            raise ValueError(
                f"SEO Agent: LLM did not return valid JSON. Parse error: {exc}"
            ) from exc

        # Step 3: Auto-truncate overlong fields before schema validation
        # Schema enforces hard limits; we gracefully truncate rather than reject.
        for path, page in (data.get("pages") or {}).items():
            for field, limit in [
                ("title", 60),
                ("og_title", 60),
                ("meta_description", 160),
                ("og_description", 165),
            ]:
                val = page.get(field, "")
                if isinstance(val, str) and len(val) > limit:
                    truncated = self._smart_truncate(val, limit)
                    logger.info(
                        f"[seo_agent] Auto-truncated {field} for '{path}': "
                        f"{len(val)} → {len(truncated)} chars"
                    )
                    page[field] = truncated

        # Step 4: Auto-pad short titles to reach 50-60 chars
        # Uses brand name and business type from intent data as padding tokens.
        business_name = intent_data.get("business_name", "")
        business_type = intent_data.get("business_type", "")
        brand_token = business_name.split()[0] if business_name else ""
        type_token = business_type.capitalize() if business_type else "Site"

        # Candidate suffixes ordered by preference
        pad_suffixes = [
            f" | {brand_token}" if brand_token else " | Shop",
            f" – {type_token}",
            f" | {brand_token} {type_token}" if brand_token else f" | {type_token}",
            f" – {brand_token} Online" if brand_token else " – Shop Online",
            f" | {business_name}" if business_name and len(business_name) <= 20 else f" | {brand_token} Online",
            f" – Your {type_token} Destination",
        ]

        for path, page in (data.get("pages") or {}).items():
            title = page.get("title", "")
            if isinstance(title, str) and len(title) < 50:
                original_len = len(title)
                padded = False

                # First pass: find a suffix that lands exactly in 50-60 range
                for suffix in pad_suffixes:
                    candidate = title + suffix
                    if 50 <= len(candidate) <= 60:
                        page["title"] = candidate
                        padded = True
                        break

                # Second pass: find any suffix ≥50 and trim to 60 if needed
                if not padded:
                    for suffix in pad_suffixes:
                        candidate = title + suffix
                        if len(candidate) >= 50:
                            if len(candidate) > 60:
                                candidate = candidate[:60].rsplit(" ", 1)[0].rstrip(".,;: ")
                            page["title"] = candidate
                            padded = True
                            break

                # Final pass: iterative expansion for very short titles.
                # This guarantees 50-60 chars instead of leaving titles short.
                if not padded:
                    working = title.strip()
                    if not working:
                        working = f"{type_token} Services"

                    # Add business context first.
                    if business_name and len(working) < 50:
                        working = f"{working} | {business_name}".strip()

                    # Add descriptive fragments until we reach at least 50.
                    fragments = [
                        f"Trusted {type_token} Solutions",
                        "Expert Service and Support",
                        "Book Today",
                    ]
                    for fragment in fragments:
                        if len(working) >= 50:
                            break
                        if len(working) + 3 + len(fragment) <= 60:
                            working = f"{working} - {fragment}"

                    # Hard fallback: repeat business token safely up to 50.
                    if len(working) < 50:
                        filler = brand_token or type_token or "Service"
                        while len(working) < 50:
                            next_piece = f" {filler}"
                            if len(working) + len(next_piece) > 60:
                                break
                            working += next_piece

                    # Normalize to hard max 60 and ensure min 50 by compact fill.
                    if len(working) > 60:
                        working = working[:60].rsplit(" ", 1)[0].rstrip(".,;: ")
                    if len(working) < 50:
                        # Last resort deterministic pad with type token.
                        token = (type_token or "Site").strip()
                        while len(working) < 50 and len(working) + len(token) + 1 <= 60:
                            working = f"{working} {token}".strip()

                    page["title"] = working
                    padded = 50 <= len(working) <= 60

                if padded:
                    logger.info(
                        f"[seo_agent] Auto-padded title for '{path}': "
                        f"{original_len} → {len(page['title'])} chars"
                    )

        # Step 4b: Enforce meta_description target range (150-160 chars)
        # This prevents very short descriptions after smart truncation.
        for path, page in (data.get("pages") or {}).items():
            meta = page.get("meta_description", "")
            if isinstance(meta, str):
                normalized_meta = self._normalize_meta_description(
                    meta,
                    min_len=150,
                    max_len=160,
                )
                if normalized_meta != meta:
                    logger.info(
                        f"[seo_agent] Auto-normalized meta_description for '{path}': "
                        f"{len(meta)} → {len(normalized_meta)} chars"
                    )
                    page["meta_description"] = normalized_meta

        # Step 5: Validate against Pydantic SEOConfig schema (strict)
        from .schema import SEOConfig

        try:
            config = SEOConfig.model_validate(data)
        except Exception as exc:
            logger.error(f"[seo_agent] Schema validation error: {exc}")
            raise ValueError(
                f"SEO Agent: LLM output does not match SEOConfig schema: {exc}"
            ) from exc

        seo_dict = config.model_dump()

        # Inject metadata fields programmatically (not LLM-generated)
        seo_dict["generated_at"] = datetime.now(timezone.utc).isoformat()
        seo_dict["version"] = "1.0.0"

        # Step 6: Soft validation — log warnings for suboptimal but valid fields
        self._log_quality_warnings(seo_dict)

        return seo_dict

    # ── Quality Warnings ────────────────────────────────────────────

    def _log_quality_warnings(self, seo_dict: Dict[str, Any]) -> None:
        """
        Log non-fatal warnings for suboptimal SEO field lengths.

        These do NOT block output — they help developers audit SEO quality
        in logs after the pipeline completes.

        Checks:
            - Titles outside 50-60 char sweet spot.
            - Meta descriptions outside 140-165 char range.
            - Non-utility pages with fewer than 2 keyword targets.
        """
        # Paths where empty keyword_targets are acceptable
        utility_paths = {"/cart", "/checkout", "/error", "/404", "/500"}

        for path, page in seo_dict.get("pages", {}).items():
            title = page.get("title", "")
            meta = page.get("meta_description", "")
            keywords = page.get("keyword_targets", [])

            # Title length checks
            if len(title) < 50:
                logger.warning(
                    f"[seo_agent] Title for '{path}' is {len(title)} chars "
                    f"(target 50-60): {title!r}"
                )
            elif len(title) > 60:
                logger.warning(
                    f"[seo_agent] Title for '{path}' is {len(title)} chars "
                    f"(hard limit 60): {title!r}"
                )

            # Meta description length checks
            if len(meta) < 140:
                logger.warning(
                    f"[seo_agent] meta_description for '{path}' is {len(meta)} chars "
                    f"(target 150-160): {meta[:80]!r}..."
                )
            elif len(meta) > 165:
                logger.warning(
                    f"[seo_agent] meta_description for '{path}' is {len(meta)} chars "
                    f"(hard limit 165): {meta[:80]!r}..."
                )

            # Keyword target checks (skip utility pages)
            if path not in utility_paths and len(keywords) < 2:
                logger.warning(
                    f"[seo_agent] Page '{path}' has only {len(keywords)} keyword "
                    f"targets (minimum 2 for non-utility pages)"
                )

    # ── Update Mode Detection ───────────────────────────────────────

    async def _detect_update_mode(
        self, context: AgentContext
    ) -> tuple[bool, str, str]:
        """
        Detect whether this pipeline run is a conversational update.

        Follows the architecture_agent._prepare_context() pattern:
        build a state dict and call extract_intent_and_routing() to
        read ``is_modification`` from the intent_agent output.

        Returns:
            (is_update, update_mode, change_description) where:
            - is_update: True when the intent signals a modification.
            - update_mode: "delta" (new pages only) or "reoptimize" (all
              pages re-optimised with a new SEO focus).
            - change_description: human-readable description of the change.
        """
        state: Dict[str, Any] = {
            "agent_outputs": context.get("agent_outputs", {}),
            "metadata": context.get("metadata", {}),
        }
        intent, _routing = extract_intent_and_routing(state)

        is_mod = intent.get("is_modification", False)
        if not is_mod:
            return False, "", ""

        # Determine update sub-mode from modification_scope / change_request
        modification_scope = intent.get("modification_scope", "") or ""
        change_request = context.get("change_request") or {}
        if isinstance(change_request, dict):
            change_description = (
                change_request.get("description", "")
                or change_request.get("change_description", "")
                or modification_scope
                or "Update requested"
            )
        else:
            change_description = modification_scope or "Update requested"

        # SEO-focused keywords → reoptimize; anything else → delta
        seo_keywords = {"seo", "meta", "title", "description", "keyword", "search"}
        scope_lower = modification_scope.lower()
        desc_lower = change_description.lower()

        if any(kw in scope_lower or kw in desc_lower for kw in seo_keywords):
            update_mode = "reoptimize"
        else:
            update_mode = "delta"

        logger.info(
            f"[seo_agent] Update mode detected — is_mod={is_mod}, "
            f"update_mode={update_mode}, scope={modification_scope!r}"
        )
        return True, update_mode, change_description

    # ── Load Existing SEO ────────────────────────────────────────────

    async def _load_existing_seo(
        self, context: AgentContext
    ) -> Dict[str, Any]:
        """
        Load the existing SEO configuration from a prior build.

        Lookup priority:
            1. context.get_agent_output("seo_agent") — in-memory state
               (agent re-run in same pipeline).
            2. context.ctx.read("seo") — dual-layer context (prior build,
               Redis L1 → Postgres L2).

        Returns:
            The existing seo_config dict, or empty dict if not found.
        """
        # Priority 1: In-memory LangGraph state (same pipeline re-run)
        raw = context.get_agent_output("seo_agent")
        if raw and isinstance(raw, dict):
            existing = raw.get("seo_config", {})
            if existing:
                logger.info(
                    f"[seo_agent] Loaded existing SEO from in-memory state — "
                    f"{len(existing.get('pages', {}))} pages"
                )
                return existing

        # Priority 2: Dual-layer context (prior build)
        try:
            raw = await context.ctx.read("seo")
        except Exception as exc:
            logger.warning(f"[seo_agent] Failed to read existing SEO context: {exc}")
            raw = None

        if raw and isinstance(raw, dict):
            existing = raw.get("seo_config", {})
            if existing:
                logger.info(
                    f"[seo_agent] Loaded existing SEO from dual-layer context — "
                    f"{len(existing.get('pages', {}))} pages"
                )
                return existing

        logger.warning("[seo_agent] No existing SEO config found for update mode")
        return {}

    # ── Merge SEO Configs ────────────────────────────────────────────

    def _merge_seo_configs(
        self,
        existing: Dict[str, Any],
        new_config: Dict[str, Any],
        update_mode: str,
    ) -> Dict[str, Any]:
        """
        Merge new SEO config with existing config based on update mode.

        Delta mode:
            - Preserve existing page entries unchanged.
            - Add only new pages from the freshly generated config.
            - Union global_keywords (capped at 8, existing preferred).

        Reoptimize mode:
            - Return the new config as-is (full replacement).

        Args:
            existing:    Prior build's seo_config dict.
            new_config:  Freshly generated seo_config dict.
            update_mode: "delta" or "reoptimize".

        Returns:
            Merged seo_config dict.
        """
        if update_mode == "reoptimize" or not existing:
            return new_config

        # Delta merge: existing pages preserved, new pages added
        merged = dict(existing)
        merged_pages = dict(existing.get("pages", {}))

        added_count = 0
        for path, page_seo in new_config.get("pages", {}).items():
            if path not in merged_pages:
                merged_pages[path] = page_seo
                added_count += 1
        merged["pages"] = merged_pages

        # Merge global_keywords: union, deduplicated, capped at 8
        existing_kw = list(existing.get("global_keywords", []))
        new_kw = new_config.get("global_keywords", [])
        merged_kw = list(existing_kw)
        for kw in new_kw:
            if kw not in merged_kw and len(merged_kw) < 8:
                merged_kw.append(kw)
        merged["global_keywords"] = merged_kw

        # Update timestamp and version from the new config
        for key in ("generated_at", "version"):
            if key in new_config:
                merged[key] = new_config[key]

        logger.info(
            f"[seo_agent] Delta merge — added {added_count} new pages, "
            f"total {len(merged_pages)} pages, {len(merged_kw)} global keywords"
        )
        return merged

    # ── Intent Extraction ───────────────────────────────────────────

    async def _extract_intent(self, context: AgentContext) -> Dict[str, Any]:
        """
        Extract intent data from the pipeline state / dual-layer context.

        Lookup priority:
            1. context.get_agent_output("intent_agent") — in-memory LangGraph state
            2. context.ctx.read("intent") — Redis L1 → Postgres L2
            3. context.memory.get_context_phase("intent") — conversation memory
            4. Fallback: minimal dict derived from user prompt

        Returns a dict using intent field names directly:
            business_name, business_description, business_type,
            tone, target_audience, features, pages.
        """
        raw: Dict[str, Any] = {}

        # Priority 1: In-memory LangGraph state (most reliable, same pipeline run)
        raw = context.get_agent_output("intent_agent")
        if raw:
            logger.info(
                f"[seo_agent] Intent read from in-memory state — "
                f"keys={list(raw.keys())}"
            )

        # Priority 2: Read from dual-layer context (Redis L1 → Postgres L2)
        if not raw:
            raw = await context.ctx.read("intent")
            if raw:
                logger.info(
                    f"[seo_agent] Intent read from dual-layer context — "
                    f"keys={list(raw.keys())}"
                )

        # Priority 3: Read from conversation memory
        if not raw:
            raw = await context.memory.get_context_phase("intent")
            if raw:
                logger.info("[seo_agent] Intent read from conversation memory")

        # Priority 4: Fallback — derive minimal intent from user prompt
        if not raw:
            logger.warning(
                "[seo_agent] No intent context found — using prompt fallback"
            )
            return {
                "business_name": context.prompt[:50] if context.prompt else "Untitled",
                "business_description": context.prompt or "",
                "business_type": "website",
                "tone": "",
                "target_audience": "",
                "features": [],
                "pages": ["/"],
            }

        logger.info(
            f"[seo_agent] Raw intent data — "
            f"business_name={raw.get('business_name')!r}, "
            f"scope={type(raw.get('scope')).__name__}"
        )

        # ── Extract nested scope block ──────────────────────────────
        # IntentOutput.scope is a ScopeBlock: {pages, features, ...}
        scope = raw.get("scope", {})
        if isinstance(scope, dict):
            scope_pages = scope.get("pages", [])
            scope_features = scope.get("features", [])
        else:
            scope_pages = getattr(scope, "pages", []) or []
            scope_features = getattr(scope, "features", []) or []

        # ── Convert scope page slugs to URL paths ───────────────────
        # IntentOutput.scope.pages: ["home", "about", "shop"]
        # SEO needs URL paths:      ["/", "/about", "/shop"]
        pages: List[str] = []
        for slug in scope_pages:
            if not isinstance(slug, str):
                continue
            s = slug.strip().lower()
            if s in ("home", "homepage", "index", "/"):
                pages.append("/")
            elif s.startswith("/"):
                pages.append(s)
            else:
                pages.append(f"/{s}")

        if not pages:
            pages = ["/"]

        # ── Return intent fields directly (no renaming) ─────────────
        return {
            "business_name": raw.get("business_name") or "",
            "business_description": raw.get("business_description") or "",
            "business_type": raw.get("business_type") or "website",
            "tone": raw.get("tone") or "",
            "target_audience": raw.get("target_audience") or "",
            "features": scope_features,
            "pages": pages,
        }

    # ── Architecture Extraction ──────────────────────────────────────

    @staticmethod
    def _resolve_nested_path(data: Dict[str, Any], path: str) -> Any:
        """
        Resolve a nested path in a dictionary using dot notation.

        Example:
            data = {"design_system": {"color_palette": {"primary": "#000"}}}
            _resolve_nested_path(data, "design_system.color_palette")
            # Returns: {"primary": "#000"}

        Args:
            data: The dictionary to traverse.
            path: Dot-separated path string (e.g., "design_system.color_palette").

        Returns:
            The value at the nested path, or None if the path doesn't exist.
        """
        keys = path.split(".")
        current = data
        for key in keys:
            if isinstance(current, dict):
                current = current.get(key)
                if current is None:
                    return None
            else:
                return None
        return current

    async def _extract_architecture(self, context: AgentContext) -> Dict[str, Any]:
        """
        Extract architecture/UI data from the dual-layer context.

        Architecture agent runs after intent and builds on its output, so both
        are interconnected.  SEO analyzes intent + architecture together.

        Extraction is **dynamic**: reads field paths from blueprint._pruning_map["seo"]
        and resolves nested paths (e.g., "design_system.color_palette") from the
        blueprint. This makes the code future-proof — if the architecture agent
        changes the pruning map, SEO agent automatically adapts without code changes.

        Lookup priority:
            1. context.ctx.read("architecture") — Redis L1 → Postgres L2
            2. context.memory.get_context_phase("architecture") — conversation memory
            3. Fallback: empty dict (validate_input should prevent this)

        Returns:
            Dict with dynamically extracted fields from blueprint._pruning_map["seo"].
            No hardcoded fields — the pruning map is the single source of truth.
            Typically: pages, seo_framework, color_palette (but can change if pruning map changes).
        """
        raw: Dict[str, Any] = {}

        # Priority 1: Read from dual-layer context (Redis L1 → Postgres L2)
        try:
            raw = await context.ctx.read("architecture")
        except Exception as exc:
            logger.warning(f"[seo_agent] Failed to read architecture context: {exc}")
            raw = None

        # Priority 2: Read from conversation memory
        if not raw:
            raw = await context.memory.get_context_phase("architecture")

        # Priority 3: Fallback — empty dict (should not reach here after validation)
        if not raw:
            logger.warning(
                "[seo_agent] No architecture context found — returning empty architecture"
            )
            return {"pages": [], "seo_framework": {}, "color_palette": {}}

        # Architecture agent wraps output as {"blueprint": {...}, ...}
        blueprint = raw.get("blueprint", raw)

        # ── Dynamic field extraction using blueprint._pruning_map ──
        # Read the pruning map from the blueprint itself (architecture agent includes it).
        pruning_map = blueprint.get("_pruning_map", {})
        seo_fields = pruning_map.get("seo", [])

        # Fallback to hardcoded fields if pruning map is missing (backwards compatibility)
        if not seo_fields:
            logger.warning(
                "[seo_agent] No _pruning_map.seo found in blueprint — "
                "using fallback field list"
            )
            seo_fields = [
                "seo_framework",
                "design_system.color_palette",
                "content_requirements.pages",
            ]

        logger.info(
            f"[seo_agent] Pruning map fields for SEO: {seo_fields}"
        )

        extracted_data: Dict[str, Any] = {}

        for field_path in seo_fields:
            # Resolve nested path (e.g., "design_system.color_palette" → blueprint["design_system"]["color_palette"])
            value = self._resolve_nested_path(blueprint, field_path)

            # Normalize field key: use the last segment of the path
            # "design_system.color_palette" → "color_palette"
            # "content_requirements.pages" → "pages"
            # "seo_framework" → "seo_framework"
            field_key = field_path.split(".")[-1]

            # Type coercion: ensure dicts/lists are correct type, strings become empty dicts/lists
            if value is None:
                if field_key == "pages":
                    extracted_data[field_key] = []
                else:
                    extracted_data[field_key] = {}
            elif isinstance(value, str):
                if field_key == "pages":
                    extracted_data[field_key] = []
                else:
                    extracted_data[field_key] = {}
            else:
                extracted_data[field_key] = value

        # Log extracted fields for observability
        logger.info(
            f"[seo_agent] Dynamic extraction from blueprint._pruning_map — "
            f"fields={list(extracted_data.keys())}, "
            f"pages_count={len(extracted_data.get('pages', []))}"
        )

        # Return only the dynamically extracted fields from the pruning map.
        # No hardcoded fields — the pruning map is the single source of truth.
        return extracted_data

    # ── Text Utilities ──────────────────────────────────────────────

    @staticmethod
    def _smart_truncate(text: str, limit: int) -> str:
        """
        Truncate text to *limit* chars while preserving sentence completeness.

        Strategy (in order of preference):
            1. Cut at the last sentence boundary (. ! ?) within limit.
            2. Cut at the last word boundary and append a period.
            3. Hard-cut at limit if truncation is too aggressive.

        Args:
            text:  The string to truncate.
            limit: Maximum allowed character count.

        Returns:
            A string of at most *limit* characters.
        """
        if len(text) <= limit:
            return text

        candidate = text[:limit]

        # Strategy 1: Find last sentence-ending punctuation within the limit
        last_period = -1
        for i in range(len(candidate) - 1, -1, -1):
            if candidate[i] in ".!?":
                last_period = i
                break

        if last_period > limit - 40:
            truncated = candidate[: last_period + 1].rstrip()
            if len(truncated) >= limit - 30:
                return truncated

        # Strategy 2: Word boundary
        truncated = candidate.rsplit(" ", 1)[0].rstrip(".,;: ")
        if truncated and truncated[-1] not in ".!?":
            if len(truncated) + 1 <= limit:
                truncated += "."

        # Strategy 3: Hard cut if word-boundary result is too short
        if len(truncated) < limit - 30:
            truncated = text[:limit]

        return truncated

    @classmethod
    def _normalize_meta_description(
        cls,
        text: str,
        min_len: int = 150,
        max_len: int = 160,
    ) -> str:
        """
        Normalize meta description to stay within 150-160 chars.

        Rules:
            1. Collapse whitespace and ensure sentence-ending punctuation.
            2. Truncate to hard max using smart truncation.
            3. If under minimum, append safe generic phrases until in range.
        """
        # Normalize whitespace
        candidate = " ".join((text or "").split()).strip()

        # Deterministic fallback for empty descriptions
        if not candidate:
            candidate = (
                "Explore our offerings, discover key details, and choose the option "
                "that best fits your needs. Start your journey with us today."
            )

        # Ensure complete sentence
        if candidate and candidate[-1] not in ".!?":
            candidate += "."

        # Hard max enforcement first
        if len(candidate) > max_len:
            candidate = cls._smart_truncate(candidate, max_len)
            if candidate and candidate[-1] not in ".!?" and len(candidate) < max_len:
                candidate += "."

        # Grow short descriptions to minimum length
        pad_phrases = [
            "Discover more and take the next step today.",
            "Find what suits your goals with confidence.",
            "Get started now with clear guidance and support.",
            "Browse details, compare options, and choose easily.",
        ]

        while len(candidate) < min_len:
            remaining = max_len - len(candidate)
            if remaining <= 1:
                break

            appended = False
            for phrase in pad_phrases:
                # +1 for separator space
                if len(phrase) + 1 <= remaining:
                    candidate = f"{candidate} {phrase}".strip()
                    appended = True
                    break

            if not appended:
                # Compact deterministic filler when no phrase fits
                filler = " details"
                if len(candidate) + len(filler) <= max_len:
                    candidate += filler
                else:
                    break

        # Final punctuation and hard cap
        if candidate and candidate[-1] not in ".!?":
            if len(candidate) < max_len:
                candidate += "."
            else:
                candidate = cls._smart_truncate(candidate, max_len)
                if candidate and candidate[-1] not in ".!?" and len(candidate) < max_len:
                    candidate += "."

        if len(candidate) > max_len:
            candidate = cls._smart_truncate(candidate, max_len)

        return candidate

    @staticmethod
    def _extract_json(text: str) -> str:
        """
        Extract the first complete JSON object from LLM output.

        Handles common LLM response patterns:
            - Markdown code fences (```json ... ```)
            - Leading/trailing prose around the JSON body
            - Whitespace padding

        Args:
            text: Raw LLM response string.

        Returns:
            A cleaned string containing only the JSON object.
        """
        text = text.strip()

        # Strip markdown code fences if present
        if text.startswith("```"):
            first_newline = text.index("\n") if "\n" in text else 3
            text = text[first_newline + 1 :]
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
                text = text[: brace_idx + 1]

        return text.strip()

    # ── Lifecycle ───────────────────────────────────────────────────

    async def on_cancel(self) -> None:
        """Clean up on cancellation — no external resources to release."""
        logger.info("[seo_agent] Cancelled — no resources to clean up")
