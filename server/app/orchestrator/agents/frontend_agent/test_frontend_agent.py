"""
Frontend Agent — Test Script
=============================

Runs the Frontend Agent end-to-end with dummy upstream data.
Mocks the SSEEmitter, ModelManager, and sandbox so no real API
keys or E2B accounts are needed.

Usage:
    cd server
    python -m app.orchestrator.agents.frontend_agent.test_frontend_agent

Replace the DUMMY_* dicts below with real JSON schemas when available.
"""

from __future__ import annotations

import asyncio
import json
import logging
import sys
import time
from typing import Any, Dict, List, Optional

# ── Configure logging to stdout ─────────────────────────────────────────
logging.basicConfig(
    level=logging.DEBUG,
    format="%(asctime)s  %(levelname)-8s  %(name)s  %(message)s",
    stream=sys.stdout,
)
logger = logging.getLogger("test_frontend_agent")


# =========================================================================
# DUMMY UPSTREAM DATA — replace with real JSON schemas later
# =========================================================================

DUMMY_BLUEPRINT = {
    "project_name": "GreenLeaf Plant Shop",
    "business_info": {
        "type": "e-commerce",
        "name": "GreenLeaf",
        "description": "Online plant shop selling indoor and outdoor plants.",
    },
    "design_system": {
        "color_palette": {
            "primary": "#2D6A4F",
            "secondary": "#95D5B2",
            "accent": "#B7E4C7",
            "background": "#F8FAF9",
            "text": "#1B4332",
            "muted": "#74C69D",
        },
        "typography": {
            "heading_font": "DM Serif Display",
            "body_font": "Inter",
            "base_size": "16px",
        },
        "spacing_unit": "8px",
        "border_radius": "12px",
        "style_direction": (
            "Organic, nature-inspired. Generous whitespace, rounded components, "
            "subtle hover animations. Earthy green palette with soft backgrounds."
        ),
    },
    "file_tree": [
        {"path": "src/app/layout.tsx", "agent": "frontend", "description": "Root layout with fonts, nav, footer"},
        {"path": "src/app/page.tsx", "agent": "frontend", "description": "Homepage with hero, featured plants, testimonials"},
        {"path": "src/app/shop/page.tsx", "agent": "frontend", "description": "Shop listing with filters and grid"},
        {"path": "src/app/shop/[slug]/page.tsx", "agent": "frontend", "description": "Product detail page"},
        {"path": "src/app/about/page.tsx", "agent": "frontend", "description": "About us page with brand story"},
        {"path": "src/app/cart/page.tsx", "agent": "frontend", "description": "Cart page with line items and totals"},
        {"path": "src/app/globals.css", "agent": "frontend", "description": "Global styles with CSS custom properties"},
        {"path": "src/components/Navbar.tsx", "agent": "frontend", "description": "Navigation bar with logo and cart icon"},
        {"path": "src/components/Footer.tsx", "agent": "frontend", "description": "Footer with links and newsletter signup"},
        {"path": "src/components/HeroSection.tsx", "agent": "frontend", "description": "Hero banner with headline, subtitle, CTA"},
        {"path": "src/components/PlantCard.tsx", "agent": "frontend", "description": "Reusable plant product card"},
        {"path": "src/components/TestimonialCarousel.tsx", "agent": "frontend", "description": "Testimonial slider"},
        {"path": "src/lib/api.ts", "agent": "frontend", "description": "Typed API client for backend endpoints"},
        {"path": "src/lib/types.ts", "agent": "frontend", "description": "Shared TypeScript interfaces"},
        {"path": "tailwind.config.ts", "agent": "frontend", "description": "Tailwind config with design tokens"},
        {"path": "next.config.js", "agent": "frontend", "description": "Next.js configuration"},
        {"path": "package.json", "agent": "frontend", "description": "Dependencies and scripts"},
        {"path": "tsconfig.json", "agent": "frontend", "description": "TypeScript config"},
        {"path": "postcss.config.js", "agent": "frontend", "description": "PostCSS config for Tailwind"},
    ],
    "dependencies": {
        "frontend": [
            "next@14.2.3",
            "react@18.2.0",
            "react-dom@18.2.0",
            "typescript@5.4.5",
            "tailwindcss@3.4.3",
            "postcss@8.4.38",
            "autoprefixer@10.4.19",
            "@types/react@18.2.79",
            "@types/node@20.12.7",
            "lucide-react@0.376.0",
        ],
    },
    "api_contract": {
        "base_url": "http://localhost:8000",
        "endpoints": [
            {
                "method": "GET",
                "path": "/api/products",
                "description": "List all products with optional category filter",
                "query_params": ["category", "sort", "limit", "offset"],
                "response": {"products": "Product[]", "total": "number"},
            },
            {
                "method": "GET",
                "path": "/api/products/:slug",
                "description": "Get single product by slug",
                "response": {"product": "Product"},
            },
            {
                "method": "POST",
                "path": "/api/cart",
                "description": "Add item to cart",
                "body": {"product_id": "string", "quantity": "number"},
                "response": {"cart": "Cart"},
            },
            {
                "method": "GET",
                "path": "/api/cart",
                "description": "Get current cart",
                "response": {"cart": "Cart"},
            },
        ],
    },
    "subtasks": [
        {
            "file": "src/app/page.tsx",
            "instructions": (
                "Build the homepage with 3 sections: "
                "1) Hero with headline + CTA button, "
                "2) Featured Plants (4 PlantCards in a grid), "
                "3) Testimonials carousel."
            ),
        },
        {
            "file": "src/app/shop/page.tsx",
            "instructions": (
                "Build the shop page with a sidebar filter (by category) "
                "and a responsive grid of PlantCard components. Use the "
                "/api/products endpoint with query params."
            ),
        },
    ],
}

DUMMY_SEO_DATA = {
    "site": {
        "title": "GreenLeaf — Premium Indoor & Outdoor Plants",
        "description": "Discover beautiful, sustainably sourced plants for your home and garden. Free shipping on orders over $50.",
        "og_image": "/og-image.jpg",
    },
    "pages": {
        "/": {
            "title": "GreenLeaf — Premium Indoor & Outdoor Plants",
            "description": "Discover beautiful, sustainably sourced plants for your home and garden.",
            "og_title": "GreenLeaf — Premium Indoor & Outdoor Plants",
            "og_description": "Shop our curated collection of indoor and outdoor plants.",
            "json_ld": {
                "@context": "https://schema.org",
                "@type": "Organization",
                "name": "GreenLeaf",
                "url": "https://greenleaf.shop",
                "logo": "https://greenleaf.shop/logo.png",
                "description": "Premium indoor and outdoor plant shop.",
            },
            "sitemap_priority": 1.0,
        },
        "/shop": {
            "title": "Shop Plants — GreenLeaf",
            "description": "Browse our full collection of indoor and outdoor plants.",
            "og_title": "Shop Plants — GreenLeaf",
            "og_description": "Find the perfect plant for your space.",
            "json_ld": {
                "@context": "https://schema.org",
                "@type": "CollectionPage",
                "name": "Plant Shop",
                "description": "Browse all plants",
            },
            "sitemap_priority": 0.9,
        },
        "/about": {
            "title": "About GreenLeaf — Our Story",
            "description": "Learn about our mission to bring nature into every home.",
            "og_title": "About GreenLeaf",
            "sitemap_priority": 0.7,
        },
        "/cart": {
            "title": "Your Cart — GreenLeaf",
            "description": "Review your items before checkout.",
            "sitemap_priority": 0.3,
        },
    },
    "robots": {
        "rules": [
            {"user_agent": "*", "allow": "/", "disallow": ["/api/", "/admin/"]},
        ],
    },
    "sitemap": {
        "base_url": "https://greenleaf.shop",
        "routes": ["/", "/shop", "/about", "/cart"],
    },
}

DUMMY_CONTENT_DATA = {
    "homepage": {
        "hero": {
            "headline": "Your apartment called. It needs more green.",
            "subtitle": "Sustainably sourced. Expertly curated. Delivered to your door.",
            "cta_text": "Shop Plants",
            "cta_link": "/shop",
        },
        "featured_section": {
            "title": "Staff Picks This Week",
            "subtitle": "Hand-selected by our plant experts for easy care and maximum beauty.",
        },
        "testimonials": [
            {
                "quote": "The Monstera I ordered arrived in perfect condition. Incredible packaging!",
                "author": "Sarah M.",
                "location": "Portland, OR",
            },
            {
                "quote": "Best online plant shop, period. The care guides are a lifesaver.",
                "author": "James K.",
                "location": "Austin, TX",
            },
            {
                "quote": "I've ordered five times now. Quality is always top-notch.",
                "author": "Priya R.",
                "location": "Brooklyn, NY",
            },
        ],
    },
    "shop": {
        "title": "All Plants",
        "empty_state": "No plants match your filters. Try adjusting your selection.",
        "filter_label": "Filter by Category",
        "categories": ["Indoor", "Outdoor", "Succulents", "Tropical", "Low Light"],
    },
    "about": {
        "headline": "Rooted in a love for nature",
        "body": (
            "GreenLeaf started in a tiny Brooklyn apartment with three rescued succulents "
            "and a dream: make it easy for anyone to bring nature indoors. Today we ship "
            "over 200 plant varieties across the US, partnering with sustainable growers "
            "who share our values."
        ),
        "values": [
            {"title": "Sustainability First", "description": "Every plant is ethically sourced from certified growers."},
            {"title": "Expert Care Guides", "description": "We include a personalized care card with every order."},
            {"title": "Happiness Guarantee", "description": "If your plant doesn't thrive in 30 days, we replace it free."},
        ],
    },
    "cart": {
        "title": "Your Cart",
        "empty_state": "Your cart is empty. Time to go plant shopping!",
        "checkout_button": "Proceed to Checkout",
        "continue_shopping": "Continue Shopping",
    },
    "navigation": {
        "logo_text": "GreenLeaf",
        "links": [
            {"label": "Shop", "href": "/shop"},
            {"label": "About", "href": "/about"},
            {"label": "Cart", "href": "/cart"},
        ],
    },
    "footer": {
        "tagline": "Bringing nature home, one plant at a time.",
        "newsletter_heading": "Join the GreenLeaf family",
        "newsletter_placeholder": "Enter your email",
        "newsletter_button": "Subscribe",
        "copyright": "© 2026 GreenLeaf. All rights reserved.",
        "links": [
            {"label": "Privacy Policy", "href": "/privacy"},
            {"label": "Terms of Service", "href": "/terms"},
            {"label": "Contact Us", "href": "/contact"},
        ],
    },
}

DUMMY_DB_SCHEMA = {
    "tables": {
        "products": {
            "columns": [
                {"name": "id", "type": "uuid", "primary_key": True},
                {"name": "name", "type": "varchar(255)", "nullable": False},
                {"name": "slug", "type": "varchar(255)", "unique": True},
                {"name": "description", "type": "text"},
                {"name": "price", "type": "decimal(10,2)", "nullable": False},
                {"name": "category", "type": "varchar(100)"},
                {"name": "image_url", "type": "varchar(512)"},
                {"name": "stock", "type": "integer", "default": 0},
                {"name": "created_at", "type": "timestamp", "default": "now()"},
            ],
        },
        "cart_items": {
            "columns": [
                {"name": "id", "type": "uuid", "primary_key": True},
                {"name": "session_id", "type": "varchar(255)", "nullable": False},
                {"name": "product_id", "type": "uuid", "foreign_key": "products.id"},
                {"name": "quantity", "type": "integer", "default": 1},
                {"name": "created_at", "type": "timestamp", "default": "now()"},
            ],
        },
    },
}


# =========================================================================
# MOCKS — no real APIs needed
# =========================================================================

class MockSSEEmitter:
    """Fake SSEEmitter that logs events to stdout."""

    def __init__(self):
        self.events: List[Any] = []

    async def emit(self, event) -> None:
        self.events.append(event)
        fe_event = event.data.get("frontend_event", event.event_type.value)
        logger.info(f"  [SSE] {fe_event}  →  {json.dumps(event.data, default=str)[:200]}")


class MockModelManager:
    """
    Fake ModelManager that returns canned LLM responses.

    In the real system, this routes to Anthropic / OpenAI / etc.
    Here it returns a simple tool_use response to exercise the full
    ReAct loop (tool dispatch → observation → next call).
    """

    _call_count = 0

    async def generate_with_fallback(self, prompt: str, **kwargs) -> tuple:
        self._call_count += 1
        return (
            f"[MockLLM call #{self._call_count}] I would build the site here.",
            "claude-mock",
            {"input_tokens": 500, "output_tokens": 200},
        )


class MockAnthropicClient:
    """
    Fake Anthropic client that returns tool_use responses for the first
    few calls and then an end_turn.

    This exercises the full ReAct loop:
      call 1 → create_file (package.json)
      call 2 → run_terminal (pnpm install)
      call 3 → create_file (layout.tsx)
      call 4 → run_terminal (pnpm build) — triggers build check
      call 5 → end_turn (done)
    """

    def __init__(self):
        self._call_count = 0

    class _Usage:
        def __init__(self): self.input_tokens = 800; self.output_tokens = 300

    class _TextBlock:
        def __init__(self, text):
            self.type = "text"
            self.text = text

    class _ToolUseBlock:
        def __init__(self, tool_id, name, tool_input):
            self.type = "tool_use"
            self.id = tool_id
            self.name = name
            self.input = tool_input

    class _Response:
        def __init__(self, content, stop_reason):
            self.content = content
            self.stop_reason = stop_reason
            self.usage = MockAnthropicClient._Usage()

    class _Messages:
        def __init__(self, parent):
            self._parent = parent

        def create(self, **kwargs):
            return self._parent._make_response()

    def __init_subclass__(cls) -> None:
        pass

    @property
    def messages(self):
        return self._Messages(self)

    def _make_response(self):
        self._call_count += 1
        n = self._call_count

        if n == 1:
            # Step 1: Create package.json
            return self._Response(
                content=[
                    self._TextBlock("I'll start by creating the package.json."),
                    self._ToolUseBlock("tool_1", "create_file", {
                        "path": "package.json",
                        "content": json.dumps({
                            "name": "greenleaf",
                            "version": "0.1.0",
                            "scripts": {"dev": "next dev", "build": "next build"},
                            "dependencies": {
                                "next": "14.2.3", "react": "18.2.0", "react-dom": "18.2.0",
                            },
                            "devDependencies": {
                                "typescript": "5.4.5", "tailwindcss": "3.4.3",
                                "@types/react": "18.2.79", "@types/node": "20.12.7",
                            },
                        }, indent=2),
                    }),
                ],
                stop_reason="tool_use",
            )

        elif n == 2:
            # Step 2: Install dependencies
            return self._Response(
                content=[
                    self._TextBlock("Now installing dependencies with pnpm."),
                    self._ToolUseBlock("tool_2", "run_terminal", {
                        "command": "pnpm install",
                    }),
                ],
                stop_reason="tool_use",
            )

        elif n == 3:
            # Step 3: Create root layout
            return self._Response(
                content=[
                    self._TextBlock("Creating the root layout."),
                    self._ToolUseBlock("tool_3", "create_file", {
                        "path": "src/app/layout.tsx",
                        "content": (
                            "import './globals.css';\n"
                            "export const metadata = { title: 'GreenLeaf' };\n"
                            "export default function RootLayout({ children }: { children: React.ReactNode }) {\n"
                            "  return <html lang='en'><body>{children}</body></html>;\n"
                            "}\n"
                        ),
                    }),
                ],
                stop_reason="tool_use",
            )

        elif n == 4:
            # Step 4: Run build
            return self._Response(
                content=[
                    self._TextBlock("Running the build to verify everything compiles."),
                    self._ToolUseBlock("tool_4", "run_terminal", {
                        "command": "pnpm build",
                    }),
                ],
                stop_reason="tool_use",
            )

        else:
            # Step 5+: Done
            return self._Response(
                content=[
                    self._TextBlock(
                        "The build passed. All files are created and the project compiles successfully. "
                        "Here's a summary:\n"
                        "- package.json created with all dependencies\n"
                        "- pnpm install completed\n"
                        "- Root layout created\n"
                        "- Build passed ✓"
                    ),
                ],
                stop_reason="end_turn",
            )


class MockModelManagerWithClient(MockModelManager):
    """ModelManager that exposes a mock Anthropic client."""

    def __init__(self):
        super().__init__()
        self.anthropic_client = MockAnthropicClient()


# =========================================================================
# TEST RUNNER
# =========================================================================

async def run_test() -> None:
    """Run the full Frontend Agent with mocked dependencies."""

    # ── Import after path setup ──────────────────────────────────────
    from app.orchestrator.agents.base_agent import AgentContext
    from app.orchestrator.agents.frontend_agent import FrontendAgent

    logger.info("=" * 70)
    logger.info("FRONTEND AGENT — TEST RUN (dummy data)")
    logger.info("=" * 70)

    # ── Build a mock AgentContext ─────────────────────────────────────
    mock_emitter = MockSSEEmitter()
    mock_model_manager = MockModelManagerWithClient()

    context = AgentContext({
        "session_id": "test-session-001",
        "project_uid": "proj-greenleaf-test",
        "user_id": 1,
        "prompt": "Build the GreenLeaf plant shop frontend",
        "emitter": mock_emitter,
        "model_manager": mock_model_manager,
        "agent_outputs": {
            "design_agent": {
                "blueprint": DUMMY_BLUEPRINT,
            },
            "seo_agent": {
                "seo_data": DUMMY_SEO_DATA,
            },
            "content_agent": {
                "content": DUMMY_CONTENT_DATA,
            },
            "database_agent": {
                "schema": DUMMY_DB_SCHEMA,
            },
        },
        "metadata": {},
    })

    # ── Run! ─────────────────────────────────────────────────────────
    agent = FrontendAgent()
    logger.info(f"Agent: {agent.name} v{agent.version}")
    logger.info(f"Timeout: {agent.timeout_seconds}s")
    logger.info(f"Config: {json.dumps(agent.agent_config, indent=2)}")

    # Validate inputs
    logger.info("\n── Validating inputs ──")
    try:
        await agent.validate_input(context)
        logger.info("  ✓ Input validation passed")
    except ValueError as exc:
        logger.error(f"  ✗ Input validation failed: {exc}")
        return

    # Execute
    logger.info("\n── Executing agent ──")
    start = time.time()
    try:
        result = await agent.execute(context)
        elapsed = time.time() - start
        logger.info(f"\n── Execution complete ({elapsed:.1f}s) ──")
        logger.info(f"Result:\n{json.dumps(result, indent=2, default=str)[:3000]}")
    except Exception as exc:
        elapsed = time.time() - start
        logger.error(f"\n── Execution FAILED ({elapsed:.1f}s) ──")
        logger.error(f"Error: {exc}", exc_info=True)
        return

    # ── Summary ──────────────────────────────────────────────────────
    logger.info("\n── Test Summary ──")
    logger.info(f"  Status:        {result.get('status')}")
    logger.info(f"  Build:         {'PASS' if result.get('build_success') else 'FAIL'}")
    logger.info(f"  Files created: {len(result.get('files_created', []))}")
    logger.info(f"  Iterations:    {result.get('iterations_used')}")
    logger.info(f"  Escalated:     {result.get('escalated')}")
    logger.info(f"  Tool calls:    {result.get('total_tool_calls')}")
    logger.info(f"  Duration:      {result.get('duration_ms')}ms")
    logger.info(f"  SSE events:    {len(mock_emitter.events)}")

    guardrails = result.get("guardrails", {})
    if guardrails:
        summary = guardrails.get("summary", {})
        logger.info(f"  Guardrails:    {summary.get('passed_checks')}/{summary.get('total_checks')} passed")

    logger.info("\n── SSE Events Emitted ──")
    for i, ev in enumerate(mock_emitter.events):
        fe = ev.data.get("frontend_event", ev.event_type.value)
        logger.info(f"  {i+1:3d}. {fe}")

    logger.info("\n✓ Test complete.")


# =========================================================================
# Standalone Test Helpers (can run individual pieces)
# =========================================================================

async def test_prompts_only() -> None:
    """Test just the prompt building — no LLM calls."""
    from app.orchestrator.agents.frontend_agent.prompts import (
        build_messages,
        extract_blueprint,
        extract_seo_data,
        extract_content_data,
        extract_db_schema,
    )

    agent_outputs = {
        "design_agent": {"blueprint": DUMMY_BLUEPRINT},
        "seo_agent": {"seo_data": DUMMY_SEO_DATA},
        "content_agent": {"content": DUMMY_CONTENT_DATA},
        "database_agent": {"schema": DUMMY_DB_SCHEMA},
    }

    blueprint = extract_blueprint(agent_outputs)
    seo_data = extract_seo_data(agent_outputs)
    content_data = extract_content_data(agent_outputs)
    db_schema = extract_db_schema(agent_outputs)

    logger.info("── Extracted upstream data ──")
    logger.info(f"  Blueprint keys:    {list(blueprint.keys())}")
    logger.info(f"  File tree entries:  {len(blueprint.get('file_tree', []))}")
    logger.info(f"  SEO pages:          {len(seo_data.get('pages', {}))}")
    logger.info(f"  Content sections:   {list(content_data.keys())}")
    logger.info(f"  DB tables:          {list((db_schema or {}).get('tables', {}).keys())}")

    messages = build_messages(blueprint, seo_data, content_data, db_schema)

    logger.info(f"\n── Built messages ──")
    logger.info(f"  Message count: {len(messages)}")
    for msg in messages:
        role = msg["role"]
        content_len = len(msg["content"])
        preview = msg["content"][:150].replace("\n", " ")
        logger.info(f"  [{role}] {content_len:,} chars — {preview}...")

    # Estimate tokens
    total_chars = sum(len(m["content"]) for m in messages)
    est_tokens = int(total_chars * 0.25)
    logger.info(f"\n  Total chars:  {total_chars:,}")
    logger.info(f"  Est. tokens:  ~{est_tokens:,}")
    logger.info("  ✓ Prompt building works correctly.\n")


async def test_guardrails_only() -> None:
    """Test guardrails with a mock sandbox."""
    from app.orchestrator.agents.frontend_agent.guardrails import run_all_guardrails
    from app.orchestrator.agents.frontend_agent.sandbox import SandboxManager

    sandbox = SandboxManager()
    await sandbox.create(template="mock")  # Uses MockSandbox

    # Write some files with intentional issues for guardrails to catch
    await sandbox.write_file("src/app/page.tsx", (
        "export const metadata = { title: 'GreenLeaf' };\n"
        "export default function Home() {\n"
        "  return <div>Your apartment called. It needs more green.</div>;\n"
        "}\n"
    ))
    await sandbox.write_file("src/app/shop/page.tsx", (
        "// Note: no metadata export here — guardrail should catch this\n"
        "export default function Shop() {\n"
        "  return <div>Lorem ipsum dolor sit amet</div>;\n"  # placeholder!
        "}\n"
    ))
    await sandbox.write_file("src/components/Hero.tsx", (
        "export function Hero() {\n"
        "  return <h1>Your apartment called. It needs more green.</h1>;\n"
        "}\n"
    ))

    files = ["src/app/page.tsx", "src/app/shop/page.tsx", "src/components/Hero.tsx"]

    results = await run_all_guardrails(
        sandbox=sandbox,
        blueprint=DUMMY_BLUEPRINT,
        seo_data=DUMMY_SEO_DATA,
        content_data=DUMMY_CONTENT_DATA,
        files_created=files,
    )

    logger.info("── Guardrail Results ──")
    logger.info(json.dumps(results, indent=2, default=str))

    await sandbox.destroy()
    logger.info("  ✓ Guardrails test complete.\n")


# =========================================================================
# Entrypoint
# =========================================================================

def main():
    """Main entrypoint — run all tests or specific ones via CLI args."""
    import argparse

    parser = argparse.ArgumentParser(description="Test the Frontend Agent")
    parser.add_argument(
        "test",
        nargs="?",
        default="all",
        choices=["all", "prompts", "guardrails", "full"],
        help="Which test to run (default: all)",
    )
    args = parser.parse_args()

    if args.test == "prompts":
        asyncio.run(test_prompts_only())
    elif args.test == "guardrails":
        asyncio.run(test_guardrails_only())
    elif args.test == "full":
        asyncio.run(run_test())
    else:
        # Run all
        logger.info("Running all tests...\n")
        asyncio.run(test_prompts_only())
        asyncio.run(test_guardrails_only())
        asyncio.run(run_test())


if __name__ == "__main__":
    main()

