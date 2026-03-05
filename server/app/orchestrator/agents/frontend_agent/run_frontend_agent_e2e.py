"""
Frontend Agent — Full E2E Live Script (No Mocks)
==================================================

Runs the REAL Frontend Agent end-to-end:
  1. Real Anthropic LLM calls (Claude Sonnet 4.5 / Opus 4.5)
  2. Real E2B sandbox (creates files, runs pnpm install/build)
  3. Real file save to disk
  4. Real Git init + commit
  5. Real GitHub repo creation + push
  6. Real Vercel deployment

PREREQUISITES:
  - ANTHROPIC_API_KEY set in environment / .env
  - E2B_API_KEY set in environment / .env
  - GITHUB_TOKEN set in environment / .env
  - VERCEL_TOKEN set in environment / .env
  - All pip dependencies installed (e2b-code-interpreter, anthropic, etc.)

Usage:
    cd server
    python -m app.orchestrator.agents.frontend_agent.run_frontend_agent_e2e

    # Only run agent (skip deploy):
    python -m app.orchestrator.agents.frontend_agent.run_frontend_agent_e2e --agent-only

    # Only deploy from previously saved files:
    python -m app.orchestrator.agents.frontend_agent.run_frontend_agent_e2e --deploy-only --project-uid <uid>
"""

from __future__ import annotations

import asyncio
import argparse
import json
import logging
import os
import sys
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

# ── Logging ──────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(name)s  %(message)s",
    stream=sys.stdout,
)
logger = logging.getLogger("run_frontend_agent_e2e")


# =========================================================================
# UPSTREAM AGENT DATA — Real schemas from Intent, SEO, Content, Design
# =========================================================================

INTENT_AGENT_OUTPUT = {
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
    ],
    "constraints": [
        "no_external_auth",
        "static_content_only",
    ],
    "project_type": "e-commerce",
    "complexity": "standard",
}

DESIGN_AGENT_OUTPUT = {
    "blueprint": {
        "project_name": "GreenLeaf Plant Shop",
        "business_info": {
            "type": "e-commerce",
            "name": "GreenLeaf",
            "description": "Online plant shop selling indoor and outdoor plants with expert care guides.",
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
}

SEO_AGENT_OUTPUT = {
    "seo_data": {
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
            "/shop/[slug]": {
                "title": "{product_name} — GreenLeaf",
                "description": "Buy {product_name} from GreenLeaf.",
                "sitemap_priority": 0.8,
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
}

CONTENT_AGENT_OUTPUT = {
    "content": {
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
        "product_detail": {
            "add_to_cart": "Add to Cart",
            "in_stock": "In Stock",
            "out_of_stock": "Out of Stock",
            "care_level_label": "Care Level",
            "light_label": "Light Needs",
            "water_label": "Watering",
            "size_label": "Size",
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
}


# =========================================================================
# REAL SSE EMITTER — logs + collects events
# =========================================================================

class LiveSSEEmitter:
    """
    Real SSE emitter that logs events to stdout.
    Mirrors the interface of the orchestrator's SSEEmitter.
    """

    def __init__(self):
        self.events: List[Any] = []

    async def emit(self, event) -> None:
        self.events.append(event)
        fe_event = event.data.get("frontend_event", event.event_type.value)
        data_preview = json.dumps(event.data, default=str)[:300]
        logger.info(f"  [SSE] {fe_event}  →  {data_preview}")


# =========================================================================
# REAL MODEL MANAGER WRAPPER — uses actual Anthropic API
# =========================================================================

class LiveModelManager:
    """
    Wraps the real ModelManager and also exposes the raw Anthropic client
    for direct tool-use calls (as FrontendAgent expects).

    Inherits from the actual ModelManager so all existing functions
    (generate_content, generate_with_fallback, etc.) work seamlessly.
    """

    def __init__(self):
        import anthropic
        from app.utils.model_manager import ModelManager
        from app.core.config import settings

        # Get the real ModelManager singleton
        self._mm = ModelManager()

        # Create a raw Anthropic client for tool-use calls (from settings)
        api_key = settings.anthropic_api_key
        if not api_key:
            raise RuntimeError(
                "ANTHROPIC_API_KEY is required. Set it in your .env file."
            )

        self.anthropic_client = anthropic.Anthropic(api_key=api_key)
        logger.info("LiveModelManager initialized with real Anthropic client")

    # Proxy all attribute access to the real ModelManager
    def __getattr__(self, name):
        return getattr(self._mm, name)

    def generate_with_fallback(self, prompt, **kwargs):
        return self._mm.generate_with_fallback(prompt, **kwargs)


# =========================================================================
# FILE EXTRACTION — Download files from E2B sandbox to disk
# =========================================================================

async def extract_files_from_sandbox(sandbox, files_created: List[str]) -> Dict[str, str]:
    """
    Read all created files from the E2B sandbox and return as a dict.

    Args:
        sandbox: SandboxManager instance (still alive).
        files_created: List of file paths created by the agent.

    Returns:
        Dict of {relative_path: file_content}
    """
    files_dict: Dict[str, str] = {}

    for fpath in files_created:
        try:
            content = await sandbox.read_file(fpath)
            # For Vercel deployment, files need to be under client/ directory
            client_path = f"client/{fpath}" if not fpath.startswith("client/") else fpath
            files_dict[client_path] = content
            logger.debug(f"  Extracted: {fpath} ({len(content)} chars)")
        except Exception as exc:
            logger.warning(f"  Failed to extract {fpath}: {exc}")

    logger.info(f"Extracted {len(files_dict)} files from sandbox")
    return files_dict


# =========================================================================
# DEPLOYMENT PIPELINE — File save → Git → GitHub → Vercel
# =========================================================================

async def deploy_to_vercel(
    project_uid: str,
    files_dict: Dict[str, str],
) -> Dict[str, Any]:
    """
    Full deployment pipeline using existing services.

    1. Save files to disk (StreamingOperations.file_save_operation)
    2. Copy template files (inspector.js, savBadge.js)
    3. Git init + commit (StreamingOperations.git_commit_operation)
    4. GitHub create repo + push (StreamingOperations.github_deployment_operation)
    5. Vercel deploy (StreamingOperations.vercel_deployment_operation)

    Args:
        project_uid: Unique project identifier.
        files_dict: Dict of {relative_path: content} from the sandbox.

    Returns:
        Dict with deployment results including Vercel URL.
    """
    from app.services.v1.streaming_operations import StreamingOperations
    from app.services.v1.git_service import git_service
    from deployment.code_utils import copy_template_files

    result: Dict[str, Any] = {
        "project_uid": project_uid,
        "steps": {},
    }

    # ── Step 1: Save files to disk ────────────────────────────────────
    logger.info("=" * 60)
    logger.info("STEP 1: Saving files to disk")
    logger.info("=" * 60)

    try:
        project_path, saved_files = await StreamingOperations.file_save_operation(
            files_dict=files_dict,
            project_uid=project_uid,
        )
        result["steps"]["file_save"] = {
            "status": "success",
            "project_path": str(project_path),
            "files_saved": len(saved_files),
        }
        logger.info(f"  ✓ Saved {len(saved_files)} files to {project_path}")
    except Exception as exc:
        logger.error(f"  ✗ File save failed: {exc}")
        result["steps"]["file_save"] = {"status": "failed", "error": str(exc)}
        return result

    # ── Step 1.5: Copy template files ─────────────────────────────────
    logger.info("\nSTEP 1.5: Copying template files (inspector.js, etc.)")
    try:
        copy_template_files(project_path)
        result["steps"]["template_copy"] = {"status": "success"}
        logger.info("  ✓ Template files copied")
    except Exception as exc:
        logger.warning(f"  ⚠ Template copy failed (non-critical): {exc}")
        result["steps"]["template_copy"] = {"status": "warning", "error": str(exc)}

    # ── Step 2: Git init + commit ─────────────────────────────────────
    logger.info("\n" + "=" * 60)
    logger.info("STEP 2: Git init + commit")
    logger.info("=" * 60)

    try:
        commit_result = await StreamingOperations.git_commit_operation(
            project_uid=project_uid,
            project_path=project_path,
            saved_files=saved_files,
        )
        result["steps"]["git_commit"] = {
            "status": "success",
            "commit_hash": commit_result.get("commit_hash", "unknown"),
        }
        logger.info(f"  ✓ Git commit: {commit_result.get('commit_hash', 'unknown')[:8]}")
    except Exception as exc:
        logger.error(f"  ✗ Git commit failed: {exc}")
        result["steps"]["git_commit"] = {"status": "failed", "error": str(exc)}
        return result

    # ── Step 3: GitHub repo + push ────────────────────────────────────
    logger.info("\n" + "=" * 60)
    logger.info("STEP 3: GitHub repo creation + push")
    logger.info("=" * 60)

    try:
        github_result = await StreamingOperations.github_deployment_operation(
            project_uid=project_uid,
            project_path=project_path,
            saved_files=saved_files,
        )
        result["steps"]["github_push"] = {
            "status": "success",
            "repo_url": github_result.get("repo_url", ""),
        }
        logger.info(f"  ✓ GitHub repo: {github_result.get('repo_url', 'unknown')}")
    except Exception as exc:
        logger.error(f"  ✗ GitHub push failed: {exc}")
        result["steps"]["github_push"] = {"status": "failed", "error": str(exc)}
        return result

    # ── Step 4: Vercel deployment ─────────────────────────────────────
    logger.info("\n" + "=" * 60)
    logger.info("STEP 4: Vercel deployment")
    logger.info("=" * 60)

    try:
        vercel_result = await StreamingOperations.vercel_deployment_operation(
            project_uid=project_uid,
            project_path=project_path,
        )
        app_url = vercel_result.get("final_url", "")
        result["steps"]["vercel_deploy"] = {
            "status": "success",
            "url": app_url,
            "vercel_status": vercel_result.get("status", ""),
            "domains": vercel_result.get("domains", []),
        }
        result["deployed_url"] = app_url
        logger.info(f"  ✓ Deployed to Vercel: {app_url}")
    except Exception as exc:
        logger.error(f"  ✗ Vercel deployment failed: {exc}")
        result["steps"]["vercel_deploy"] = {"status": "failed", "error": str(exc)}

    return result


# =========================================================================
# MAIN RUNNER — Full Agent + Deploy Pipeline
# =========================================================================

async def run_agent(project_uid: str) -> Dict[str, Any]:
    """
    Run the Frontend Agent with real upstream data and real LLM/sandbox.

    Args:
        project_uid: Unique project identifier.

    Returns:
        Dict with agent result and files_dict extracted from sandbox.
    """
    from app.orchestrator.agents.base_agent import AgentContext
    from app.orchestrator.agents.frontend_agent import FrontendAgent
    from app.orchestrator.agents.frontend_agent.sandbox import SandboxManager
    from app.orchestrator.agents.frontend_agent.events import FrontendEventEmitter
    from app.orchestrator.agents.frontend_agent.react_executor import ReActExecutor
    from app.orchestrator.agents.frontend_agent.prompts import (
        build_messages,
        extract_blueprint,
        extract_seo_data,
        extract_content_data,
        extract_intent_data,
    )
    from app.orchestrator.agents.frontend_agent.tools import get_all_tool_schemas

    logger.info("=" * 70)
    logger.info("FRONTEND AGENT — LIVE E2E RUN")
    logger.info(f"Project UID: {project_uid}")
    logger.info("=" * 70)

    # ── Build upstream agent_outputs dict ─────────────────────────────
    agent_outputs = {
        "intent_agent": INTENT_AGENT_OUTPUT,
        "design_agent": DESIGN_AGENT_OUTPUT,
        "seo_agent": SEO_AGENT_OUTPUT,
        "content_agent": CONTENT_AGENT_OUTPUT,
    }

    # ── Create real dependencies ─────────────────────────────────────
    emitter = LiveSSEEmitter()
    model_manager = LiveModelManager()

    context = AgentContext({
        "session_id": f"e2e-{project_uid}",
        "project_uid": project_uid,
        "user_id": 1,
        "prompt": "Build the GreenLeaf plant shop frontend — a Next.js 14 e-commerce site with Tailwind CSS.",
        "emitter": emitter,
        "model_manager": model_manager,
        "agent_outputs": agent_outputs,
        "metadata": {},
    })

    # ── Instantiate and validate ─────────────────────────────────────
    agent = FrontendAgent()
    logger.info(f"Agent: {agent.name} v{agent.version}")
    logger.info(f"Type: {agent.agent_type.value}")
    logger.info(f"Timeout: {agent.timeout_seconds}s")
    logger.info(f"Primary model: {agent.preferred_llm}")
    logger.info(f"Fallback models: {agent.fallback_llms}")
    logger.info(f"Config: {json.dumps(agent.agent_config, indent=2)}")

    logger.info("\n── Validating inputs ──")
    await agent.validate_input(context)
    logger.info("  ✓ Input validation passed\n")

    # ── Extract upstream data (same as the agent does internally) ─────
    intent_data = extract_intent_data(agent_outputs)
    blueprint = extract_blueprint(agent_outputs)
    seo_data = extract_seo_data(agent_outputs)
    content_data = extract_content_data(agent_outputs)

    logger.info("── Upstream data extracted ──")
    logger.info(f"  Blueprint files: {len(blueprint.get('file_tree', []))}")
    logger.info(f"  SEO pages: {len(seo_data.get('pages', {}))}")
    logger.info(f"  Content sections: {list(content_data.keys())}")
    logger.info(f"  Intent tech stack: {(intent_data or {}).get('tech_stack', {})}")

    # ── Build messages ────────────────────────────────────────────────
    messages = build_messages(blueprint, seo_data, content_data, intent_data)
    total_chars = sum(len(m["content"]) for m in messages)
    logger.info(f"  Messages: {len(messages)} ({total_chars:,} chars, ~{int(total_chars*0.25):,} tokens)")

    # ── Create E2B sandbox ────────────────────────────────────────────
    logger.info("\n── Creating E2B sandbox ──")
    sandbox = SandboxManager()
    await sandbox.create(template="nextjs-developer")
    logger.info(f"  ✓ Sandbox created: {sandbox.sandbox_id}")

    files_dict: Dict[str, str] = {}
    agent_result: Dict[str, Any] = {}

    try:
        # ── Create event emitter ──────────────────────────────────────
        events = FrontendEventEmitter(
            emitter,
            context.session_id,
            project_uid=project_uid,
        )

        # ── Build LLM caller using real Anthropic client ─────────────
        import anthropic as _anthropic

        async def real_llm_caller(
            messages: List[Dict[str, Any]],
            tools: List[Dict[str, Any]],
            model: str = "claude-sonnet-4-5-20250929",
        ) -> Dict[str, Any]:
            """Call real Anthropic API with messages and tools."""
            system_content = ""
            api_messages = []
            for msg in messages:
                if msg.get("role") == "system":
                    system_content = msg["content"]
                else:
                    api_messages.append(msg)

            client = model_manager.anthropic_client

            logger.info(f"  [LLM] Calling {model} ({len(api_messages)} messages, {len(tools)} tools)")
            response = await asyncio.to_thread(
                client.messages.create,
                model=model,
                max_tokens=16000,
                system=system_content,
                messages=api_messages,
                tools=tools,
            )

            # Convert response to dict format expected by ReActExecutor
            content_blocks = []
            for block in response.content:
                if hasattr(block, "type"):
                    if block.type == "text":
                        content_blocks.append({"type": "text", "text": block.text})
                    elif block.type == "tool_use":
                        content_blocks.append({
                            "type": "tool_use",
                            "id": block.id,
                            "name": block.name,
                            "input": block.input,
                        })

            return {
                "content": content_blocks,
                "stop_reason": response.stop_reason,
                "usage": {
                    "input_tokens": response.usage.input_tokens,
                    "output_tokens": response.usage.output_tokens,
                },
            }

        async def real_haiku_caller(prompt: str) -> str:
            """Call a smaller model for context compression."""
            client = model_manager.anthropic_client
            response = await asyncio.to_thread(
                client.messages.create,
                model="claude-3-5-haiku-20241022",
                max_tokens=1000,
                messages=[{"role": "user", "content": prompt}],
            )
            return response.content[0].text if response.content else "Compression unavailable."

        # ── Run ReAct Executor ────────────────────────────────────────
        logger.info("\n── Running ReAct Executor ──")
        start_time = time.time()

        executor = ReActExecutor(
            sandbox=sandbox,
            llm_caller=real_llm_caller,
            event_emitter=events,
            haiku_caller=real_haiku_caller,
        )

        from app.orchestrator.agents.frontend_agent.react_executor import ExecutionResult
        result = await executor.run(messages)

        elapsed = time.time() - start_time

        # ── Build agent result ────────────────────────────────────────
        agent_result = {
            "status": "success" if result.success else "failed",
            "build_success": result.build_success,
            "files_created": result.files_created,
            "files_modified": result.files_modified,
            "iterations_used": result.iterations_used,
            "escalated": result.escalated,
            "model_used": result.model_used,
            "total_tool_calls": result.total_tool_calls,
            "preview_url": result.preview_url or "",
            "token_usage": {
                "input_tokens": result.total_input_tokens,
                "output_tokens": result.total_output_tokens,
            },
            "duration_ms": int(elapsed * 1000),
            "error": result.error,
        }

        logger.info(f"\n── Agent execution complete ({elapsed:.1f}s) ──")
        logger.info(f"  Status:        {agent_result['status']}")
        logger.info(f"  Build:         {'PASS' if agent_result['build_success'] else 'FAIL'}")
        logger.info(f"  Files created: {len(agent_result['files_created'])}")
        logger.info(f"  Iterations:    {agent_result['iterations_used']}")
        logger.info(f"  Escalated:     {agent_result['escalated']}")
        logger.info(f"  Tool calls:    {agent_result['total_tool_calls']}")
        logger.info(f"  Tokens in:     {agent_result['token_usage']['input_tokens']:,}")
        logger.info(f"  Tokens out:    {agent_result['token_usage']['output_tokens']:,}")
        logger.info(f"  SSE events:    {len(emitter.events)}")

        if agent_result["error"]:
            logger.warning(f"  Error: {agent_result['error']}")

        # ── Extract files from sandbox ────────────────────────────────
        if result.files_created:
            logger.info(f"\n── Extracting {len(result.files_created)} files from sandbox ──")
            files_dict = await extract_files_from_sandbox(sandbox, result.files_created)

    finally:
        # TODO: Re-enable after testing
        # Always destroy the sandbox
        # logger.info("\n── Destroying sandbox ──")
        # await sandbox.destroy()
        # logger.info("  ✓ Sandbox destroyed")
        logger.info(f"\n── Skipping sandbox.destroy() for testing — sandbox_id={sandbox.sandbox_id} ──")

    return {
        "agent_result": agent_result,
        "files_dict": files_dict,
        "emitter": emitter,
    }


async def run_full_pipeline(
    agent_only: bool = False,
    deploy_only: bool = False,
    project_uid: Optional[str] = None,
) -> None:
    """
    Run the full pipeline: Agent → File Save → Git → GitHub → Vercel.

    Args:
        agent_only: Only run the agent, skip deployment.
        deploy_only: Only deploy from previously saved files.
        project_uid: Project UID (auto-generated if not provided).
    """
    project_uid = project_uid or f"fe-e2e-{uuid.uuid4().hex[:8]}"

    logger.info("╔" + "═" * 68 + "╗")
    logger.info("║  FRONTEND AGENT — FULL E2E PIPELINE (NO MOCKS)                    ║")
    logger.info("╚" + "═" * 68 + "╝")
    logger.info(f"  Project UID:  {project_uid}")
    logger.info(f"  Agent only:   {agent_only}")
    logger.info(f"  Deploy only:  {deploy_only}")
    logger.info("")

    pipeline_start = time.time()
    files_dict: Dict[str, str] = {}

    # ── Phase 1: Run the agent ────────────────────────────────────────
    if not deploy_only:
        agent_output = await run_agent(project_uid)
        files_dict = agent_output["files_dict"]

        if not files_dict:
            logger.error("Agent produced no files. Cannot proceed with deployment.")
            return

        # Save agent result to disk for debugging
        result_path = Path(f"agent_result_{project_uid}.json")
        result_path.write_text(
            json.dumps(agent_output["agent_result"], indent=2, default=str),
            encoding="utf-8",
        )
        logger.info(f"\n  Agent result saved to: {result_path}")

    # ── Phase 2: Deploy ───────────────────────────────────────────────
    if not agent_only:
        if deploy_only:
            # Recover files from disk
            from app.services.v1.streaming_operations import StreamingOperations

            logger.info(f"\n── Recovering files from disk for {project_uid} ──")
            recovered = await StreamingOperations.recover_generation_state(project_uid)
            if recovered:
                files_dict = recovered["files"]
                logger.info(f"  ✓ Recovered {len(files_dict)} files")
            else:
                logger.error(f"  ✗ No saved files found for {project_uid}")
                return

        logger.info("\n" + "=" * 70)
        logger.info("DEPLOYMENT PIPELINE")
        logger.info("=" * 70)

        deploy_result = await deploy_to_vercel(project_uid, files_dict)

        logger.info("\n" + "=" * 70)
        logger.info("DEPLOYMENT SUMMARY")
        logger.info("=" * 70)
        for step_name, step_data in deploy_result.get("steps", {}).items():
            status = step_data.get("status", "unknown")
            icon = "✓" if status == "success" else "⚠" if status == "warning" else "✗"
            logger.info(f"  {icon} {step_name}: {status}")
            if step_data.get("url"):
                logger.info(f"    URL: {step_data['url']}")
            if step_data.get("error"):
                logger.info(f"    Error: {step_data['error']}")

        if deploy_result.get("deployed_url"):
            logger.info(f"\n  🌐 LIVE URL: {deploy_result['deployed_url']}")

    # ── Summary ───────────────────────────────────────────────────────
    total_elapsed = time.time() - pipeline_start
    logger.info(f"\n  Total pipeline time: {total_elapsed:.1f}s")
    logger.info("  ✓ Pipeline complete.\n")


# =========================================================================
# ENTRYPOINT
# =========================================================================

def main():
    parser = argparse.ArgumentParser(
        description="Run the Frontend Agent end-to-end with real services (no mocks)."
    )
    parser.add_argument(
        "--agent-only",
        action="store_true",
        help="Only run the agent, skip deployment to Vercel.",
    )
    parser.add_argument(
        "--deploy-only",
        action="store_true",
        help="Only deploy from previously saved files (skip agent run).",
    )
    parser.add_argument(
        "--project-uid",
        type=str,
        default=None,
        help="Project UID. Auto-generated if not provided.",
    )
    args = parser.parse_args()

    if args.agent_only and args.deploy_only:
        print("ERROR: --agent-only and --deploy-only are mutually exclusive.")
        sys.exit(1)

    asyncio.run(
        run_full_pipeline(
            agent_only=args.agent_only,
            deploy_only=args.deploy_only,
            project_uid=args.project_uid,
        )
    )


if __name__ == "__main__":
    main()
