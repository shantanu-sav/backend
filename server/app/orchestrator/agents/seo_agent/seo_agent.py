"""
SEO Agent
=========

Generates complete, production-ready SEO configuration for every page of
a website project.  The Frontend Agent consumes this output directly to
embed <title>, <meta>, <link rel="canonical">, <meta property="og:...">,
and <script type="application/ld+json"> into Next.js page components.

Pipeline Position : Phase 3 (after Intent + Design, before Frontend).
Dependencies      : intent_agent (business context), design_agent (pages & visual identity).
Inputs            : intent_agent and design_agent outputs are interconnected — intent
                    runs first, design builds on intent, and SEO analyzes both together.
Output            : Strict JSON matching SEOConfig Pydantic schema.
"""

import json
from datetime import datetime, timezone
from typing import Any, Dict, List

from ..base_agent import BaseAgent, AgentContext, AgentType, LLMConfig
from ...utils.trace import TraceContextLogger
from .prompt import SYSTEM_PROMPT, USER_TEMPLATE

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
    intent_agent → design_agent → seo_agent (sequential pipeline).
    Both upstream outputs are interconnected and analyzed together:
    - **Intent agent** — app name, description, type, purpose, audience, features, pages.
    - **Design agent** — page list with sections, framework, color scheme, layout style.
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

        Checks:
        1. Intent agent output exists and contains app_name.
        2. Design agent output exists and contains a non-empty pages list.

        Raises ValueError to abort the pipeline early with a clear message
        if any required upstream data is missing.
        """
        # -- Validate intent agent output --
        intent = self._extract_intent(context)
        if not intent.get("app_name"):
            # Be tolerant: derive a fallback name instead of hard-failing.
            logger.warning(
                "[seo_agent] validate_input: intent missing app_name — using fallback"
            )
        else:
            logger.info(
                f"[seo_agent] validate_input: intent OK — app_name={intent['app_name']!r}"
            )

        # -- Validate page sources (design preferred, intent fallback) --
        design = self._extract_design(context)
        design_pages = design.get("pages", [])
        intent_pages = intent.get("pages", [])

        if not design_pages and not intent_pages:
            raise ValueError(
                "SEO Agent requires at least one page from design_agent or intent_agent output. "
                "Neither agent provided pages."
            )

        logger.info(
            f"[seo_agent] validate_input: pages OK — design_pages={len(design_pages)}, "
            f"intent_pages={len(intent_pages)}"
        )

    # ── Core Execution ──────────────────────────────────────────────

    async def execute(self, context: AgentContext) -> Dict[str, Any]:
        """
        Main execution method called by the orchestrator.

        Pipeline:
            1. Extract intent data   (business context)  from intent_agent output.
            2. Extract design data   (pages & brand)     from design_agent output.
            3. Merge & normalise the page list (design is authoritative).
            4. Build the full LLM prompt from SYSTEM_PROMPT + USER_TEMPLATE.
            5. Call the LLM via acall_llm (Haiku preferred, GPT fallback).
            6. Parse the raw response, extract JSON, auto-fix field lengths.
            7. Validate against SEOConfig Pydantic schema (strict).
            8. Persist to context memory for downstream agents.
            9. Return strict JSON dict: {seo_config}.
        """
        logger.info(f"[seo_agent] ── STARTED ── session={context.session_id}")

        # ── Step 1: Extract intent data (business context) ──────────
        # Source: intent_agent output → {"intent": {app_name, app_description, ...}}
        await context.emitter.emit_progress(
            session_id=context.session_id,
            agent_name=self.name,
            progress_pct=10,
            message="Extracting intent and design data for SEO generation...",
        )

        intent_data = self._extract_intent(context)
        logger.info(
            f"[seo_agent] Intent extracted — app_name={intent_data.get('app_name')!r}, "
            f"app_type={intent_data.get('app_type')!r}, "
            f"features={len(intent_data.get('key_features', []))}"
        )

        # ── Step 2: Extract design data (pages & visual identity) ───
        # Source: design_agent output → {"design": {pages, framework, color_scheme, ...}}
        # Design agent builds on intent; both are analyzed together for SEO.
        design_data = self._extract_design(context)
        logger.info(
            f"[seo_agent] Design extracted — framework={design_data.get('framework')!r}, "
            f"layout={design_data.get('layout_style')!r}, "
            f"pages={len(design_data.get('pages', []))}"
        )

        # ── Step 3: Resolve authoritative page list ─────────────────
        # Design pages are the definitive source.  Intent pages are a
        # fallback only when design provides nothing (should not happen
        # after validate_input, but defensive coding).
        pages = self._resolve_pages(intent_data, design_data)
        logger.info(f"[seo_agent] Resolved {len(pages)} pages for SEO generation")

        # ── Step 4: Build the LLM prompt ────────────────────────────
        await context.emitter.emit_progress(
            session_id=context.session_id,
            agent_name=self.name,
            progress_pct=25,
            message="Building SEO generation prompt...",
        )

        timestamp = datetime.now(timezone.utc).isoformat()

        # Format the user template with combined intent + design data.
        user_prompt = USER_TEMPLATE.format(
            app_name=intent_data.get("app_name", ""),
            app_description=intent_data.get("app_description", ""),
            app_type=intent_data.get("app_type", ""),
            primary_purpose=intent_data.get("primary_purpose", ""),
            target_audience=intent_data.get("target_audience", ""),
            key_features=json.dumps(intent_data.get("key_features", []), indent=2),
            pages=json.dumps(pages, indent=2),
            framework=design_data.get("framework", ""),
            color_scheme=json.dumps(design_data.get("color_scheme", ""), default=str),
            layout_style=design_data.get("layout_style", ""),
            timestamp=timestamp,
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

        # ── Step 8: Persist to context memory ───────────────────────
        # Downstream agents (e.g. frontend_agent) read this via
        # context.get_agent_output("seo_agent")["seo_config"].
        await context.emitter.emit_progress(
            session_id=context.session_id,
            agent_name=self.name,
            progress_pct=90,
            message="Persisting SEO configuration...",
        )

        try:
            await context.memory.save_context_phase("seo", seo_config)
            logger.info("[seo_agent] SEO config persisted to context memory")
        except Exception as exc:
            logger.warning(f"[seo_agent] Failed to persist SEO context: {exc}")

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
        self, intent_data: Dict[str, Any], design_data: Dict[str, Any]
    ) -> List[str]:
        """
        Build the merged flat list of page path strings for SEO.

        Both intent and design agents contribute pages. Design pages are
        richer (contain sections) and built on top of intent pages, so
        when both are present the design list is preferred since it
        reflects the final page architecture.

        Design pages may arrive as rich objects:
            [{"path": "/", "name": "Home", "sections": [...]}, ...]
        or as flat strings:
            ["/", "/about", "/shop"]

        This method normalises both forms into flat path strings that the
        SEO prompt and schema expect, e.g. ["/", "/about", "/shop"].

        Returns:
            A deduplicated list of page path strings.
        """
        # -- Extract design pages (built on top of intent) --
        design_pages_raw = design_data.get("pages", [])
        design_paths: List[str] = []

        if design_pages_raw and isinstance(design_pages_raw, list):
            for page in design_pages_raw:
                if isinstance(page, dict) and "path" in page:
                    # Rich page object → extract path string
                    design_paths.append(page["path"])
                elif isinstance(page, str):
                    # Already a flat string
                    design_paths.append(page)

        # -- Use design pages when available (they are built on intent pages),
        #    fall back to intent pages if design didn't produce any --
        if design_paths:
            pages = design_paths
            logger.info(
                f"[seo_agent] Using design_agent pages ({len(pages)} pages)"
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
        # Uses brand name and app type from intent data as padding tokens.
        app_name = intent_data.get("app_name", "")
        app_type = intent_data.get("app_type", "")
        brand_token = app_name.split()[0] if app_name else ""
        type_token = app_type.capitalize() if app_type else "Site"

        # Candidate suffixes ordered by preference
        pad_suffixes = [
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

                if padded:
                    logger.info(
                        f"[seo_agent] Auto-padded title for '{path}': "
                        f"{original_len} → {len(page['title'])} chars"
                    )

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

    # ── Intent Extraction ───────────────────────────────────────────

    def _extract_intent(self, context: AgentContext) -> Dict[str, Any]:
        """
        Extract business/intent data from the upstream intent_agent output.

        Lookup priority:
            1. context.get_agent_output("intent_agent")["intent"]  (standard key)
            2. context.get_agent_output("intent_agent")["intent_data" | "result"]
            3. context metadata["intent"]
            4. Fallback: minimal dict derived from user prompt

        Returns a normalised dict with keys: app_name, app_description,
        app_type, primary_purpose, target_audience, key_features, pages.
        """
        raw: Dict[str, Any] = {}

        # Priority 1-2: Read from intent_agent output in pipeline state
        intent_output = context.get_agent_output("intent_agent")
        if intent_output:
            for key in ("intent", "intent_data", "result"):
                if key in intent_output and isinstance(intent_output[key], dict):
                    raw = intent_output[key]
                    break
            if not raw:
                raw = intent_output

        # Priority 3: Read from context metadata
        if not raw:
            metadata = context.get("metadata", {})
            if "intent" in metadata and isinstance(metadata["intent"], dict):
                raw = metadata["intent"]

        # Priority 4: Fallback — derive minimal intent from user prompt
        if not raw:
            logger.warning(
                "[seo_agent] No intent_agent output found — using prompt fallback"
            )
            return {
                "app_name": context.prompt[:50] if context.prompt else "Untitled",
                "app_description": context.prompt or "",
                "app_type": "website",
                "primary_purpose": "",
                "target_audience": "",
                "key_features": [],
                "pages": ["/"],
            }

        # Normalise field names (intent_agent may use variant key names)
        # Business naming in IntentOutput:
        #   business_name, business_description, business_type, scope.pages

        # App / business name
        app_name = raw.get("app_name") or raw.get("business_name") or ""
        if not app_name:
            # Fallback: derive from original prompt if available
            prompt_snippet = (context.prompt or "").strip()
            if prompt_snippet:
                app_name = prompt_snippet[:50]
            else:
                app_name = "Untitled"

        # Description
        app_description = (
            raw.get("app_description")
            or raw.get("business_description")
            or (context.prompt or "")
        )

        # Type
        app_type = raw.get("app_type") or raw.get("business_type", "website")

        # Pages: prefer explicit pages, else derive from intent.scope.pages
        pages = raw.get("pages")
        scope = raw.get("scope") if isinstance(raw, dict) else None

        if not pages and scope:
            scope_pages = None
            if isinstance(scope, dict):
                scope_pages = scope.get("pages")
            else:
                # Handle Pydantic model-like objects with attribute access
                scope_pages = getattr(scope, "pages", None)

            if scope_pages:
                derived_paths: List[str] = []
                for slug in scope_pages:
                    if not isinstance(slug, str):
                        continue
                    s = slug.strip().lstrip("/")
                    if not s or s in {"home", "index"}:
                        derived_paths.append("/")
                    else:
                        derived_paths.append("/" + s.replace(" ", "-").lower())
                pages = derived_paths

        if not pages:
            pages = ["/"]

        return {
            "app_name": app_name,
            "app_description": app_description,
            "app_type": app_type,
            "primary_purpose": raw.get("primary_purpose", ""),
            "target_audience": raw.get("target_audience", ""),
            "key_features": raw.get("key_features", []),
            "pages": pages,
        }

    # ── Design Extraction ───────────────────────────────────────────

    def _extract_design(self, context: AgentContext) -> Dict[str, Any]:
        """
        Extract design/UI data from the upstream design_agent output.

        Design agent runs after intent and builds on its output, so both
        are interconnected.  SEO analyzes intent + design together.

        Lookup priority:
            1. context.get_agent_output("design_agent")["design"]  (standard key)
            2. context.get_agent_output("design_agent")["design_data" | "result" | "blueprint"]
            3. context metadata["design"]
            4. Fallback: empty dict (validate_input should prevent this)

        Returns a dict with keys: color_scheme, layout_style, framework,
        pages (raw — may be objects or strings).
        """
        raw: Dict[str, Any] = {}

        # Priority 1-2: Read from design_agent output in pipeline state
        design_output = context.get_agent_output("design_agent")
        if design_output:
            for key in ("design", "design_data", "result", "blueprint"):
                if key in design_output and isinstance(design_output[key], dict):
                    raw = design_output[key]
                    break
            if not raw:
                raw = design_output

        # Priority 3: Read from context metadata
        if not raw:
            metadata = context.get("metadata", {})
            if "design" in metadata and isinstance(metadata["design"], dict):
                raw = metadata["design"]

        # Priority 4: Fallback — empty dict (should not reach here after validation)
        if not raw:
            logger.warning(
                "[seo_agent] No design_agent output found — returning empty design"
            )
            return {"pages": [], "framework": "", "color_scheme": "", "layout_style": ""}

        # Normalise field names from design_agent output
        return {
            "color_scheme": raw.get("color_scheme", ""),
            "layout_style": raw.get("layout_style", ""),
            "framework": raw.get("framework", ""),
            "pages": raw.get("pages", []),
        }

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



