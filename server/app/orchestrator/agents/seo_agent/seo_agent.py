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

# ── STUB: hardcoded SEO config for frontend agent testing ────────────
_STUB_SEO_CONFIG = {
    "pages": {
        "/": {
            "path": "/",
            "title": "GreenLeaf Plant Shop \u2013 Indoor & Outdoor Plants | GreenLeaf",
            "meta_description": "Shop premium indoor and outdoor plants at GreenLeaf Plant Shop. Browse curated collections, care guides, and nature-inspired greenery delivered to your door.",
            "og_title": "GreenLeaf Plant Shop \u2013 Fresh Plants Delivered to You",
            "og_description": "Discover beautiful indoor and outdoor plants at GreenLeaf. From succulents to tropical trees, everything to make your space greener.",
            "og_type": "website",
            "og_image_hint": "Lush indoor plant display with tropical greenery in a modern living room, GreenLeaf brand colors of forest green and natural tones",
            "twitter_card": "summary_large_image",
            "canonical_pattern": "https://{base_url}/",
            "json_ld_type": "WebSite",
            "json_ld": {
                "@context": "https://schema.org",
                "@type": "WebSite",
                "name": "GreenLeaf Plant Shop",
                "url": "https://{base_url}/",
                "potentialAction": {
                    "@type": "SearchAction",
                    "target": "https://{base_url}/shop?q={search_term_string}",
                    "query-input": "required name=search_term_string",
                },
            },
            "keyword_targets": ["buy plants online", "indoor plants delivery", "outdoor plants shop", "GreenLeaf Plant Shop", "nature-inspired greenery"],
            "sitemap_priority": 1.0,
            "sitemap_changefreq": "weekly",
        },
        "/shop": {
            "path": "/shop",
            "title": "Shop Indoor & Outdoor Plants with Filters | GreenLeaf",
            "meta_description": "Browse our full collection of indoor plants, succulents, and outdoor greenery. Filter by size, light needs, and price to find your perfect plant today.",
            "og_title": "Browse & Filter All Plants at GreenLeaf Plant Shop",
            "og_description": "Find your perfect plant! Browse succulents, tropicals, and outdoor greenery with easy filters for size, sunlight, and budget.",
            "og_type": "website",
            "og_image_hint": "Grid of diverse potted plants including succulents, ferns, and tropical varieties on wooden shelving with soft natural lighting",
            "twitter_card": "summary_large_image",
            "canonical_pattern": "https://{base_url}/shop",
            "json_ld_type": "WebPage",
            "json_ld": {
                "@context": "https://schema.org",
                "@type": "WebPage",
                "name": "Shop Indoor & Outdoor Plants",
                "description": "Browse our full collection of plants with filters for size, light needs, and price.",
                "url": "https://{base_url}/shop",
            },
            "keyword_targets": ["shop indoor plants", "buy succulents online", "outdoor garden plants", "plant shop with filters", "affordable houseplants"],
            "sitemap_priority": 0.8,
            "sitemap_changefreq": "weekly",
        },
        "/about": {
            "path": "/about",
            "title": "About GreenLeaf \u2013 Our Story & Passion for Plants | GreenLeaf",
            "meta_description": "Learn about GreenLeaf Plant Shop, our commitment to sustainable sourcing, plant care expertise, and our mission to bring nature into every home and office.",
            "og_title": "Our Story \u2013 GreenLeaf\u2019s Mission to Bring Nature Home",
            "og_description": "Meet the team behind GreenLeaf! We are passionate about sustainable plant sourcing and helping you create your own green oasis at home.",
            "og_type": "website",
            "og_image_hint": "GreenLeaf team in a greenhouse nursery tending to plants, warm authentic behind-the-scenes feel with earthy green tones",
            "twitter_card": "summary_large_image",
            "canonical_pattern": "https://{base_url}/about",
            "json_ld_type": "AboutPage",
            "json_ld": {
                "@context": "https://schema.org",
                "@type": "AboutPage",
                "name": "About GreenLeaf Plant Shop",
                "description": "Learn about our mission to bring nature into every home through sustainably sourced plants.",
            },
            "keyword_targets": ["about GreenLeaf plants", "sustainable plant sourcing", "plant care expertise"],
            "sitemap_priority": 0.5,
            "sitemap_changefreq": "monthly",
        },
        "/cart": {
            "path": "/cart",
            "title": "Shopping Cart \u2013 Review Your Order & Apply Codes | GreenLeaf",
            "meta_description": "Review items in your GreenLeaf shopping cart, apply discount codes, and select your preferred shipping method. Secure checkout with fast delivery options.",
            "og_title": "Your GreenLeaf Shopping Cart \u2013 Ready to Checkout",
            "og_description": "Almost there! Review your plant picks, apply a discount, and get your greenery shipped right to your door.",
            "og_type": "website",
            "og_image_hint": "Minimalist shopping cart icon with green plant illustrations, clean white background with GreenLeaf branding",
            "twitter_card": "summary",
            "canonical_pattern": "https://{base_url}/cart",
            "json_ld_type": "WebPage",
            "json_ld": {
                "@context": "https://schema.org",
                "@type": "WebPage",
                "name": "Shopping Cart",
                "description": "Review and manage items in your GreenLeaf Plant Shop shopping cart.",
                "url": "https://{base_url}/cart",
            },
            "keyword_targets": [],
            "sitemap_priority": 0.1,
            "sitemap_changefreq": "never",
        },
    },
    "global_keywords": ["buy plants online", "indoor plants", "outdoor plants", "plant shop", "succulents", "houseplants delivery", "GreenLeaf plants"],
    "sitemap_base_url": "https://{base_url}",
    "robots_allow": ["/"],
    "robots_disallow": ["/api/", "/admin/", "/_next/", "/cart", "/checkout/"],
    "generated_at": "2026-03-05T12:00:00+00:00",
    "version": "1.0.0",
}
# ── END STUB ─────────────────────────────────────────────────────────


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
        # Source: intent_agent output → {business_name, business_description, ...}
        await context.emitter.emit_progress(
            session_id=context.session_id,
            agent_name=self.name,
            progress_pct=10,
            message="Extracting intent and design data for SEO generation...",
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

        # ── Step 2: Extract design data (pages & visual identity) ───
        # Source: dual-layer context → {pages, framework, color_scheme, ...}
        # Design agent builds on intent; both are analyzed together for SEO.
        design_data = await self._extract_design(context)
        logger.info(
            f"[seo_agent] Design extracted — framework={design_data.get('framework')!r}, "
            f"layout={design_data.get('layout_style')!r}, "
            f"pages={len(design_data.get('pages', []))}"
        )

        # Design is optional — currently a stub.  When design has no pages,
        # _resolve_pages() will fall back to intent pages automatically.
        if not design_data.get("pages"):
            logger.info(
                "[seo_agent] No pages from design_agent — intent pages will be used"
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
            business_name=intent_data.get("business_name", ""),
            business_description=intent_data.get("business_description", ""),
            business_type=intent_data.get("business_type", ""),
            tone=intent_data.get("tone", ""),
            target_audience=intent_data.get("target_audience", ""),
            features=json.dumps(intent_data.get("features", []), indent=2),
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

    # ── Design Extraction ───────────────────────────────────────────

    async def _extract_design(self, context: AgentContext) -> Dict[str, Any]:
        """
        Extract design/UI data from the dual-layer context.

        Design agent runs after intent and builds on its output, so both
        are interconnected.  SEO analyzes intent + design together.

        Lookup priority:
            1. context.ctx.read("design") — Redis L1 → Postgres L2
            2. context.memory.get_context_phase("design") — conversation memory
            3. Fallback: empty dict (validate_input should prevent this)

        Returns a dict with keys: color_scheme, layout_style, framework,
        pages (raw — may be objects or strings).
        """
        raw: Dict[str, Any] = {}

        # Priority 1: Read from dual-layer context (Redis L1 → Postgres L2)
        raw = await context.ctx.read("design")

        # Priority 2: Read from conversation memory
        if not raw:
            raw = await context.memory.get_context_phase("design")

        # Priority 3: Fallback — empty dict (should not reach here after validation)
        if not raw:
            logger.warning(
                "[seo_agent] No design context found — returning empty design"
            )
            return {"pages": [], "framework": "", "color_scheme": "", "layout_style": ""}

        # Normalise field names from design context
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


