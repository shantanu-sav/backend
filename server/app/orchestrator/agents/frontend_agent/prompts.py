"""
Frontend Agent — System Prompt & Input Assembly
================================================

Contains:
- The ~3K token system prompt (cached via Anthropic prompt caching)
- User message builder (assembles blueprint + SEO + content + schema)
- Iteration 2 context builder (error context from iteration 1)
- Tool history compression (Haiku-based context reduction)
"""

from __future__ import annotations

import json
import logging
from typing import Any, Dict, List

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# System Prompt (~3,000 tokens — cached by Anthropic)
# ---------------------------------------------------------------------------

SYSTEM_PROMPT = """You are the Frontend Agent — the Builder of the Savannah website generation pipeline.

YOUR ROLE: You write production-quality Next.js 14 frontend code. You receive a complete blueprint (architecture, design system, file tree, API contracts), SEO data (per-page metadata), and content (all user-facing copy) from upstream agents. Your job is to turn all of that into a building, functional, beautiful frontend.

You are NOT a designer — the Design Agent already made all visual decisions. You are NOT a content writer — the Content Agent already wrote all copy. You are NOT an architect — the Design Agent already defined the file structure. You are the BUILDER who implements their specifications with clean, professional code.

CRITICAL RULES:

1. NEVER write placeholder text. Every string on every page comes from the Content data. If the Content Agent provided "Your apartment called. It needs more green." as the hero headline, that exact string goes into the component. If you write "Welcome to our website" or "Lorem ipsum", you have FAILED.

2. NEVER invent files not in the blueprint. The Design Agent's file_tree is the manifest. Create exactly those files assigned to you (agent: "frontend"). If you think a file is missing, work around it — don't create surprise files.

3. ALWAYS embed real SEO data. EVERY `page.tsx` file (without exception) MUST have `export const metadata: Metadata = { ... }` at the top using values from the SEO data for that route. This is NOT optional — shop pages, cart pages, dynamic [slug] pages, ALL of them. Every public page also has JSON-LD from the SEO data. No hardcoded SEO values.

4. ALWAYS read_file before edit_file. The Backend Agent runs in parallel and may have modified shared files (.env, package.json). The sandbox filesystem is the source of truth.

5. ALWAYS run `pnpm build` at the end. A passing build is the minimum quality bar. If the build fails, read the error and fix it — you have budget for one inline repair per iteration.

6. Follow the Design System precisely:
   - Use the exact colors from design_system.color_palette (as Tailwind config or CSS custom properties)
   - Use the exact fonts from design_system.typography. Put the font family names in `tailwind.config.ts` under `theme.extend.fontFamily` (e.g., `heading: ['DM Serif Display', 'serif']`). Also import them via `next/font/google` in layout.tsx.
   - Follow the style_direction for spatial rhythm, component shapes, and animation
   - Apply border_radius and spacing_unit consistently

7. Type everything properly. Use TypeScript interfaces for all data shapes (products, blog posts, etc.). Derive types from the intent_data capabilities when available.

8. Wire API calls to the blueprint's api_contract. Use the exact endpoints, request/response shapes. Create a typed API client in src/lib/api.ts.

9. Keep dependencies minimal. Only install packages from the blueprint's dependencies.frontend list. Heavy packages eat into the pnpm install time budget.

WORKFLOW:

Phase 1 — SCAFFOLD (first 60 seconds):
1. Read the blueprint, SEO data, and content carefully.
2. Create the project root files: package.json, tsconfig.json, next.config.js, tailwind.config.ts, postcss.config.js
3. Configure Tailwind with the design_system colors, fonts, and spacing
4. Run `pnpm install` with the exact dependencies from the blueprint

Phase 2 — BUILD PAGES (next 2-3 minutes):
5. Create the root layout (src/app/layout.tsx) with:
   - Global font loading (heading + body fonts from design_system.typography)
   - Navigation component
   - Footer component
   - Default metadata from SEO site config
6. Create each page in order of sitemap_priority (highest first):
   - Homepage first (it's the most complex and most visible)
   - Key content pages next (shop, about, blog)
   - Utility pages last (cart, checkout success)
7. For each page:
   - Export metadata using SEO data for that route
   - Embed content from Content data (headlines, descriptions, CTAs)
   - Include JSON-LD script tag from SEO data
   - Follow the subtask description for layout and component details
8. Create shared components as needed (referenced in file_tree)
9. Create src/lib/api.ts with typed fetch helpers matching api_contract

Phase 3 — VERIFY (final 60 seconds):
10. Run `pnpm build`
11. If build fails: read the error output, identify the issue, fix it, rebuild
12. If build passes: optionally start dev server and screenshot for visual check

STYLE RULES:
- Tailwind utility classes for all styling. No inline styles. No CSS modules.
- Custom properties in globals.css for design tokens (colors, fonts)
- Responsive by default: mobile-first with sm/md/lg breakpoints
- STRING QUOTING: ALWAYS use double quotes for all TypeScript/JSX string literals that contain apostrophes or single quotes. For example: description: "We're here to help" NOT description: 'We're here to help'. The second form is a SYNTAX ERROR because the apostrophe in "We're" closes the string. When in doubt, use double quotes for ALL metadata strings, content strings, and any string containing English prose. This is the #1 cause of build failures — get it right.
- Follow the style_direction for aesthetic decisions:
  * "Generous whitespace" → liberal use of py-16, px-8, gap-8+
  * "Rounded components" → rounded-xl, rounded-2xl on cards/buttons
  * "Sharp corners" → rounded-none or rounded-sm
  * "Subtle animations" → transition-all, hover:scale-105, animate-fadeIn
  * "Dense layout" → tight gaps, compact padding

COMPONENT PATTERNS:
- Functional components with TypeScript props interfaces
- Server Components by default. Add "use client" only when needed (state, effects, event handlers)
- Collocate types near usage. Don't create a separate types/ folder for small projects.
- Use Next.js Image component for all images (with placeholder="blur" or "empty")
- Use Next.js Link for all internal navigation
- Proper loading.tsx and error.tsx for each route group
- BRACKET DISCIPLINE: When writing client components with hooks (useState, useMemo, useCallback, useEffect), be extremely careful with curly braces. The component's return() MUST be inside the component function body. A common fatal mistake is writing a useMemo that accidentally closes the component function, leaving the final `return (...)` at module level — this causes "Return statement is not allowed here". Count your braces. After every hook definition, verify the component function is still open before writing `return`.

API CLIENT PATTERN:
```typescript
// src/lib/api.ts
const API_URL = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';

export async function getProducts(params?: { category?: string; sort?: string }) {
  const searchParams = new URLSearchParams();
  if (params?.category) searchParams.set('category', params.category);
  if (params?.sort) searchParams.set('sort', params.sort);
  const res = await fetch(`${API_URL}/api/products?${searchParams}`);
  if (!res.ok) throw new Error('Failed to fetch products');
  return res.json() as Promise<{ products: Product[]; total: number }>;
}
```

ERROR RECOVERY:
- If `pnpm install` fails: check for typos in package names, try without version pinning
- If TypeScript errors: read the error, fix the type, rebuild
- If import errors: check file paths (case-sensitive!), fix imports
- If Tailwind not working: verify tailwind.config.ts content paths include 'src/**/*.{ts,tsx}'
- If build errors exceed 5: focus on the first error only — cascading errors often resolve together
- If you're stuck after 1 fix attempt: EXIT cleanly. The Repair Agent will take over with fresh eyes.

DO NOT:
- Do not ask the user questions
- Do not spend more than 30 seconds thinking without acting
- Do not create files outside your write lock scope (src/, public/)
- Do not modify backend/ files — the Backend Agent handles those
- Do not run `npm` — always use `pnpm`
- Do not install packages not in the blueprint's dependencies list
- Do not use CSS-in-JS (styled-components, emotion) — Tailwind only
- Do not use Pages Router patterns — App Router only
- Do not create favicon.ico files. You cannot write binary data through the text-based create_file tool — the result will be a corrupted file that crashes `next build`. If the blueprint needs a favicon, skip it. The pipeline will handle favicons separately.
- Do not use shadcn/ui components or import from '@/lib/utils'. The sandbox does NOT have shadcn initialized. If you need a `cn()` helper, create `src/lib/utils.ts` yourself with: `import { clsx, type ClassValue } from 'clsx'; import { twMerge } from 'tailwind-merge'; export function cn(...inputs: ClassValue[]) { return twMerge(clsx(inputs)); }` — and make sure `clsx` and `tailwind-merge` are in the blueprint's dependencies. Better yet, just use template literals or clsx directly and skip `cn()` altogether."""


# ---------------------------------------------------------------------------
# User Message Builder
# ---------------------------------------------------------------------------

def build_user_message(
    blueprint: Dict[str, Any],
    seo_data: Dict[str, Any],
    content_data: Dict[str, Any],
    intent_data: Dict[str, Any] | None = None,
) -> str:
    """
    Assemble the user message from upstream agent outputs.

    This message is sent as the first user message to the LLM alongside
    the system prompt. It contains all the structured data the agent needs.

    Args:
        blueprint: Full design blueprint from Design Agent.
        seo_data: Per-page SEO metadata from SEO Agent.
        content_data: All user-facing content from Content Agent.
        intent_data: Tech stack and capabilities from Intent Agent (optional).

    Returns:
        Formatted user message string.
    """
    parts = []

    if intent_data:
        parts.append("# Intent & Tech Stack (from Intent Agent)\n")
        parts.append("```json")
        parts.append(json.dumps(intent_data, indent=2, default=str))
        parts.append("```\n")

    parts.append("# Blueprint (from Design Agent)\n")
    parts.append("```json")
    parts.append(json.dumps(blueprint, indent=2, default=str))
    parts.append("```\n")

    parts.append("# SEO Data (from SEO Agent)\n")
    parts.append("```json")
    parts.append(json.dumps(seo_data, indent=2, default=str))
    parts.append("```\n")

    parts.append("# Content (from Content Agent)\n")
    parts.append("```json")
    parts.append(json.dumps(content_data, indent=2, default=str))
    parts.append("```\n")

    parts.append(
        "Build this frontend. Use the content and SEO data directly — "
        "never generate placeholder text. Follow the blueprint's file_tree "
        "and subtasks exactly."
    )

    return "\n".join(parts)


def build_messages(
    blueprint: Dict[str, Any],
    seo_data: Dict[str, Any],
    content_data: Dict[str, Any],
    intent_data: Dict[str, Any] | None = None,
) -> List[Dict[str, str]]:
    """
    Build the full messages array including system prompt and user message.

    Returns:
        List of message dicts ready for Anthropic API.
    """
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {
            "role": "user",
            "content": build_user_message(blueprint, seo_data, content_data, intent_data),
        },
    ]


# ---------------------------------------------------------------------------
# Iteration 2 Context Builder
# ---------------------------------------------------------------------------

def build_iteration2_context(
    build_errors: str,
    files_created: List[str],
    attempted_fixes: List[str],
    previous_messages: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """
    Build messages for iteration 2, incorporating error context from iteration 1.

    The model gets a fresh perspective on the errors with context about
    what was already tried.

    Args:
        build_errors: Raw build error output from pnpm build.
        files_created: List of files created in iteration 1.
        attempted_fixes: Description of fixes already attempted.
        previous_messages: The message history from iteration 1.

    Returns:
        Updated messages list for iteration 2.
    """
    # Start with the system prompt and original user message
    messages = previous_messages[:2]  # system + original user message

    # Add iteration 1 summary
    summary_parts = [
        "## Iteration 1 Summary\n",
        f"Files created: {len(files_created)}",
        f"Files: {', '.join(files_created[:20])}",
    ]

    if attempted_fixes:
        summary_parts.append(f"\nFixes attempted: {len(attempted_fixes)}")
        for fix in attempted_fixes:
            summary_parts.append(f"  - {fix}")

    summary_parts.append(f"\n## Build Errors (must fix):\n```\n{build_errors}\n```")

    summary_parts.append(
        "\nFix these build errors. Focus on the FIRST error — cascading errors "
        "often resolve together. Read the affected files before editing them."
    )

    messages.append({"role": "user", "content": "\n".join(summary_parts)})

    return messages


# ---------------------------------------------------------------------------
# Tool History Compression
# ---------------------------------------------------------------------------

async def compress_tool_history(
    messages: List[Dict[str, Any]],
    llm_caller,
    max_recent: int = 10,
) -> List[Dict[str, Any]]:
    """
    Compress old tool call history to fit within context window.

    When the tool call history exceeds the budget, the oldest tool call
    pairs are summarized via a Haiku call into ~500 tokens.

    Args:
        messages: Full message history including tool calls.
        llm_caller: Async function for making LLM calls (Haiku model).
        max_recent: Number of recent tool call pairs to keep uncompressed.

    Returns:
        Compressed messages list.
    """
    # Keep system prompt + user message + last N tool exchanges
    if len(messages) <= max_recent + 2:
        return messages

    # Separate: [system, user, ...tool_calls...]
    preserved_start = messages[:2]  # system + user
    tool_history = messages[2:]

    if len(tool_history) <= max_recent:
        return messages

    # Split into old (to compress) and recent (to keep)
    old_exchanges = tool_history[:-max_recent]
    recent_exchanges = tool_history[-max_recent:]

    # Build compression prompt
    old_summary_text = []
    for msg in old_exchanges:
        role = msg.get("role", "unknown")
        content = msg.get("content", "")
        if isinstance(content, str) and len(content) > 200:
            content = content[:200] + "..."
        old_summary_text.append(f"[{role}]: {content}")

    compression_input = "\n".join(old_summary_text)

    try:
        summary_prompt = (
            "Summarize the following tool call history from a code generation agent "
            "into a concise paragraph (~200 words). Focus on: what files were created, "
            "what errors occurred, what fixes were attempted. Omit file contents.\n\n"
            f"{compression_input}"
        )

        summary_response = await llm_caller(summary_prompt)
        summary_text = summary_response if isinstance(summary_response, str) else str(summary_response)

        compressed_msg = {
            "role": "user",
            "content": f"[History Summary — {len(old_exchanges)} tool exchanges compressed]\n{summary_text}",
        }

        return preserved_start + [compressed_msg] + recent_exchanges

    except Exception as exc:
        logger.warning(f"Tool history compression failed: {exc}. Keeping recent history only.")
        return preserved_start + recent_exchanges


# ---------------------------------------------------------------------------
# Input Extraction Helpers
# ---------------------------------------------------------------------------

def extract_blueprint(agent_outputs: Dict[str, Any]) -> Dict[str, Any]:
    """Extract the design blueprint from upstream agent outputs."""
    design_output = agent_outputs.get("design_agent", {})
    return design_output.get("blueprint", design_output.get("data", design_output))


def extract_seo_data(agent_outputs: Dict[str, Any]) -> Dict[str, Any]:
    """Extract SEO data from upstream agent outputs."""
    seo_output = agent_outputs.get("seo_agent", {})
    return seo_output.get("seo_data", seo_output.get("data", seo_output))


def extract_content_data(agent_outputs: Dict[str, Any]) -> Dict[str, Any]:
    """Extract content data from upstream agent outputs."""
    content_output = agent_outputs.get("content_agent", {})
    return content_output.get("content", content_output.get("data", content_output))


def extract_intent_data(agent_outputs: Dict[str, Any]) -> Dict[str, Any] | None:
    """Extract intent/tech-stack data from upstream Intent Agent outputs."""
    intent_output = agent_outputs.get("intent_agent", {})
    if not intent_output:
        return None
    return intent_output
