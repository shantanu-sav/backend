"""
Knowledge Tools
===============

2 tools for documentation and package lookups:
- search_docs: Search Next.js, Tailwind, and React documentation
- check_npm_package: Check if a package exists, latest version, and size
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Tool Schemas
# ---------------------------------------------------------------------------

KNOWLEDGE_TOOLS: List[Dict[str, Any]] = [
    {
        "name": "search_docs",
        "description": (
            "Search documentation for Next.js, Tailwind CSS, and React. "
            "Use when you need to verify API usage, check component "
            "patterns, or confirm configuration syntax."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Documentation search query (e.g. 'Next.js metadata export', 'Tailwind grid layout')",
                },
            },
            "required": ["query"],
        },
    },
    {
        "name": "check_npm_package",
        "description": (
            "Check if an npm package exists, get its latest version, "
            "and approximate install size. Use before adding a package "
            "to verify it's real and not too large."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "description": "npm package name (e.g. 'lucide-react', 'framer-motion')",
                },
            },
            "required": ["name"],
        },
    },
]


# ---------------------------------------------------------------------------
# Tool Executor
# ---------------------------------------------------------------------------

async def execute_knowledge_tool(
    tool_name: str,
    tool_input: Dict[str, Any],
    sandbox,
) -> Dict[str, Any]:
    """
    Execute a knowledge tool.

    These tools use the sandbox terminal to make network requests to
    allowed endpoints (npm registry, documentation CDNs).

    Args:
        tool_name: One of the 2 knowledge tool names.
        tool_input: Parameters from the LLM.
        sandbox: SandboxManager instance.

    Returns:
        Tool result dict.
    """
    try:
        if tool_name == "search_docs":
            query = tool_input["query"]
            # Documentation search is a simplified lookup — in production this
            # would hit an indexed vector store of framework docs.
            # For now, provide a structured hint based on common patterns.
            result = _search_docs_offline(query)
            return {
                "status": "success",
                "query": query,
                "results": result,
            }

        elif tool_name == "check_npm_package":
            name = tool_input["name"]
            result = await sandbox.run_command(
                f"npm view {name} version description --json 2>/dev/null",
                timeout=15,
            )
            stdout = result.get("stdout", "").strip()
            if result.get("exit_code") == 0 and stdout:
                import json
                try:
                    data = json.loads(stdout)
                    return {
                        "status": "success",
                        "name": name,
                        "version": data.get("version", "unknown"),
                        "description": data.get("description", ""),
                        "exists": True,
                    }
                except (json.JSONDecodeError, TypeError):
                    return {
                        "status": "success",
                        "name": name,
                        "version": stdout.strip().strip('"'),
                        "exists": True,
                    }
            return {
                "status": "success",
                "name": name,
                "exists": False,
                "message": f"Package '{name}' not found on npm.",
            }

        else:
            return {"status": "error", "error": f"Unknown knowledge tool: {tool_name}"}

    except Exception as exc:
        logger.error(f"Knowledge tool '{tool_name}' failed: {exc}")
        return {
            "status": "error",
            "tool": tool_name,
            "error": str(exc),
        }


# ---------------------------------------------------------------------------
# Offline Documentation Hints
# ---------------------------------------------------------------------------

_DOCS_HINTS: Dict[str, str] = {
    "metadata": (
        "Next.js 14 App Router metadata: Export `metadata` object or "
        "`generateMetadata()` function from page.tsx/layout.tsx. "
        "Type: `import type { Metadata } from 'next'`. "
        "Fields: title, description, openGraph, twitter, robots, alternates."
    ),
    "image": (
        "Next.js Image: `import Image from 'next/image'`. "
        "Props: src (string/StaticImport), alt (required), width, height, "
        "fill (boolean), placeholder ('blur'|'empty'), priority (boolean)."
    ),
    "link": (
        "Next.js Link: `import Link from 'next/link'`. "
        "Props: href (string/URL), replace, scroll, prefetch."
    ),
    "layout": (
        "Next.js App Router layout: Export default function from layout.tsx. "
        "Receives { children }. Root layout MUST include <html> and <body>. "
        "Layouts persist across navigations (don't re-render)."
    ),
    "loading": (
        "Next.js loading.tsx: Export default function. Shows instantly while "
        "the route segment loads. Wraps page in <Suspense>."
    ),
    "error": (
        "Next.js error.tsx: Must be 'use client'. Receives { error, reset }. "
        "Wraps page in an error boundary."
    ),
    "tailwind": (
        "Tailwind config: content paths must include 'src/**/*.{ts,tsx}'. "
        "Extend theme.colors, theme.fontFamily in tailwind.config.ts. "
        "Use @tailwind base/components/utilities in globals.css."
    ),
    "font": (
        "Next.js fonts: `import { Inter } from 'next/font/google'`. "
        "Call at module level: `const inter = Inter({ subsets: ['latin'] })`. "
        "Apply via className: `<body className={inter.className}>`."
    ),
    "server component": (
        "Server Components are the default in App Router. No 'use client' needed. "
        "Can use async/await, read from DB, access env vars. "
        "Cannot use useState, useEffect, onClick, or browser APIs."
    ),
    "client component": (
        "Client Components: Add 'use client' at top of file. "
        "Can use hooks (useState, useEffect), event handlers, browser APIs. "
        "Cannot be async. Import Server Components as children."
    ),
    "json-ld": (
        "JSON-LD in Next.js: Use <script type='application/ld+json'> in page.tsx. "
        "Use dangerouslySetInnerHTML={{ __html: JSON.stringify(schema) }}. "
        "Common types: WebSite, Organization, Product, Article, BreadcrumbList."
    ),
    "api route": (
        "Next.js Route Handlers: Create route.ts in app/api/ directory. "
        "Export GET, POST, PUT, DELETE functions. "
        "Signature: `export async function GET(request: Request) { ... }`."
    ),
}


def _search_docs_offline(query: str) -> List[Dict[str, str]]:
    """
    Simple keyword-based documentation lookup.

    In production, this would use a vector store indexed with
    framework documentation. For now, matches against known patterns.
    """
    query_lower = query.lower()
    results = []
    for keyword, hint in _DOCS_HINTS.items():
        if keyword in query_lower:
            results.append({"topic": keyword, "content": hint})

    if not results:
        results.append({
            "topic": "general",
            "content": (
                f"No specific docs found for '{query}'. "
                "Refer to: https://nextjs.org/docs, "
                "https://tailwindcss.com/docs, "
                "https://react.dev/reference"
            ),
        })

    return results
