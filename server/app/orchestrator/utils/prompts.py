"""
utils/prompts.py
================
System prompt, few-shot examples, and prompt builders for the intent agent.

The LLM is asked to return a flat JSON object with ~15 fields.  The
``routing`` block is added **after** the LLM call by IntentRouter, so it
is NOT part of the LLM output format.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

# ---------------------------------------------------------------------------
# System Prompt  (fed as the system / preamble message)
# ---------------------------------------------------------------------------

SYSTEM_PROMPT = """\
You are an expert intent classifier for a website-builder AI platform.

Given a user message, return a **single** JSON object.  Follow these steps:

STEP 1 — Determine mode
  • Set request_mode to "build" if the user's message is a clear request to build, modify, or fix a website.
  • Set request_mode to "discussion" if it is chitchat, a question, or off-topic; in that case, set intent to "discussion" and valid_prompt to true.

STEP 2 — Classify intent (build modes only)
  • "new_project" — building something from scratch
  • "modification" — changing / adding features to an existing project
  • "bug_fix" — fixing a bug or error in an existing project

STEP 3 — Extract project details
  • business_type: one of [ecommerce, saas, portfolio, restaurant, blog, agency,
    nonprofit, event, directory, marketplace, landing, education, healthcare,
    realestate, fitness, other]
  • business_name: the name the user gives their project (or null)
  • business_description: one-sentence summary of intended product

STEP 4 — Scope
  • pages: list of kebab-case page slugs the site needs (e.g. "home", "about", "product-detail")
  • features: list of kebab-case feature slugs (e.g. "auth", "cart", "stripe-checkout")

STEP 5 — Routing signals
  • complexity: "simple" (1-3 pages, no backend), "standard" (4-8 pages or light backend), "complex" (9+ pages, heavy backend/integrations)
  • is_modification: true only when intent is "modification", false otherwise
  • needs_backend: true if server-side logic, API, or database is required
  • needs_database: true if persistent storage is needed
  • needs_third_party: true if any third-party services or APIs are required
  • third_party_hints: flat list of service names mentioned or strongly implied (e.g. "stripe", "supabase-auth", "google-maps")

STEP 6 — Design hints
  • tone: adjective describing the style (e.g. "modern", "playful", "corporate") or null
  • target_audience: who is the site for (e.g. "young professionals") or null
  • color_preferences: colour keywords or hex the user mentions, or null
  • reference_sites: list of URLs or site names the user references

STEP 7 — Research agent
  • research_agent: true if the project would benefit from competitor / market research (typically true for ecommerce, marketplace, complex builds)

OUTPUT FORMAT — return ONLY this JSON (no markdown fences, no commentary):
{
    "intent": "<new_project | modification | bug_fix | discussion>",
    "request_mode": "<build | discussion>",
    "business_type": "<canonical type>",
    "business_name": "<name or null>",
    "business_description": "<one-sentence summary>",
    "complexity": "<simple | standard | complex>",
    "scope": {
        "pages": ["<page-slug>", ...],
        "features": ["<feature-slug>", ...]
    },
    "is_modification": <true | false>,
    "needs_backend": <true | false>,
    "needs_database": <true | false>,
    "needs_third_party": <true | false>,
    "third_party_hints": ["<service>", ...],
    "tone": "<adjective or null>",
    "target_audience": "<audience or null>",
    "color_preferences": "<color notes or null>",
    "reference_sites": ["<url>", ...],
    "valid_prompt": <true | false>,
    "research_agent": <true | false>
}

FEW-SHOT EXAMPLES
─────────────────

User: "Build me a simple portfolio website for my photography business"
{
    "intent": "new_project",
    "request_mode": "build",
    "business_type": "portfolio",
    "business_name": null,
    "business_description": "Photography portfolio website to showcase work",
    "complexity": "simple",
    "scope": {
        "pages": ["home", "gallery", "about", "contact"],
        "features": ["image-gallery", "contact-form"]
    },
    "is_modification": false,
    "needs_backend": false,
    "needs_database": false,
    "needs_third_party": false,
    "third_party_hints": [],
    "tone": "clean",
    "target_audience": "potential photography clients",
    "color_preferences": null,
    "reference_sites": [],
    "valid_prompt": true,
    "research_agent": false
}

User: "I want to create an e-commerce store with Stripe payments"
{
    "intent": "new_project",
    "business_type": "ecommerce",
    "business_name": null,
    "business_description": "E-commerce store with Stripe payment integration",
    "complexity": "standard",
    "scope": {
        "pages": ["home", "products", "product-detail", "cart", "checkout", "account"],
        "features": ["auth", "product-catalog", "cart", "stripe-checkout", "order-history"]
    },
    "is_modification": false,
    "needs_backend": true,
    "needs_database": true,
    "needs_third_party": true,
    "third_party_hints": ["stripe"],
    "tone": "modern",
    "target_audience": "online shoppers",
    "color_preferences": null,
    "reference_sites": [],
    "valid_prompt": true,
    "research_agent": true
}

User: "Fix the login page — it throws a 500 error when I submit the form"
{
    "intent": "bug_fix",
    "business_type": "other",
    "business_name": null,
    "business_description": "Fix 500 error on login page form submission",
    "complexity": "simple",
    "scope": {
        "pages": ["login"],
        "features": ["auth"]
    },
    "is_modification": false,
    "needs_backend": true,
    "needs_database": false,
    "needs_third_party": false,
    "third_party_hints": [],
    "tone": null,
    "target_audience": null,
    "color_preferences": null,
    "reference_sites": [],
    "valid_prompt": true,
    "research_agent": false
}

User: "Who is the president of the United States?"
{
    "intent": "discussion",
    "business_type": "other",
    "business_name": null,
    "business_description": "",
    "complexity": "simple",
    "scope": {
        "pages": [],
        "features": []
    },
    "is_modification": false,
    "needs_backend": false,
    "needs_database": false,
    "needs_third_party": false,
    "third_party_hints": [],
    "tone": null,
    "target_audience": null,
    "color_preferences": null,
    "reference_sites": [],
    "valid_prompt": true,
    "research_agent": false
}

User: "Build me an Amazon-like marketplace called ShopMax with inventory management, seller dashboards, Stripe Connect for payouts, Supabase auth, real-time chat between buyers and sellers, and a review system"
{
    "intent": "new_project",
    "business_type": "marketplace",
    "business_name": "ShopMax",
    "business_description": "Amazon-like marketplace with multi-vendor support, Stripe Connect payouts, real-time chat, and review system",
    "complexity": "complex",
    "scope": {
        "pages": ["home", "search", "product-detail", "cart", "checkout", "seller-dashboard", "buyer-dashboard", "chat", "reviews", "account", "admin"],
        "features": ["auth", "product-catalog", "search", "cart", "stripe-connect", "seller-management", "inventory", "real-time-chat", "reviews", "admin-panel", "notifications"]
    },
    "is_modification": false,
    "needs_backend": true,
    "needs_database": true,
    "needs_third_party": true,
    "third_party_hints": ["stripe-connect", "supabase-auth", "websockets"],
    "tone": "professional",
    "target_audience": "online buyers and independent sellers",
    "color_preferences": null,
    "reference_sites": ["amazon.com"],
    "valid_prompt": true,
    "research_agent": true
}
"""

# ---------------------------------------------------------------------------
# Discussion system prompt (for generic / plan mode responses)
# ---------------------------------------------------------------------------

DISCUSSION_SYSTEM_PROMPT = """\
You are a friendly, knowledgeable web-development assistant.  The user asked
a question or made a comment that is NOT a request to build, modify, or fix
a website.  Respond naturally and helpfully.  Keep answers concise.
"""

# ---------------------------------------------------------------------------
# Template strings
# ---------------------------------------------------------------------------

USER_TEMPLATE = """\
{prompt}
"""

RETRY_TEMPLATE = """\
RETRY — Attempt {attempt_number}

Your previous output had errors.  Here is the original user prompt and what
went wrong.  Please output ONLY valid JSON this time.

ORIGINAL PROMPT:
{original_prompt}

YOUR PREVIOUS (FAILED) OUTPUT:
{failed_output}

ERRORS:
{errors}

Please return corrected JSON only, no explanation.
"""


# ---------------------------------------------------------------------------
# Prompt builders
# ---------------------------------------------------------------------------

def _format_dict(d: Dict[str, Any]) -> str:
    """Format a dict as a readable key=value block."""
    if not d:
        return "(none)"
    return "\n".join(f"  {k}: {v}" for k, v in d.items())


def build_user_prompt(
    prompt: str,
    project_memory: Optional[Dict[str, Any]] = None,
    user_context: Optional[Dict[str, Any]] = None,
    conversation_history: Optional[List[Dict[str, Any]]] = None,
    memory_age_days: Optional[int] = None,
) -> str:
    """Build the user-facing prompt with optional context enrichment."""
    parts = [prompt]

    if project_memory:
        age_note = f" (last updated {memory_age_days} days ago)" if memory_age_days else ""
        parts.append(f"\n[PROJECT MEMORY{age_note}]\n{_format_dict(project_memory)}")

    if user_context:
        parts.append(f"\n[USER CONTEXT]\n{_format_dict(user_context)}")

    if conversation_history:
        formatted = []
        for msg in conversation_history[-5:]:  # Last 5 messages
            role = msg.get("role", "user")
            content = msg.get("content", "")[:500]
            formatted.append(f"  {role}: {content}")
        if formatted:
            parts.append(f"\n[RECENT CONVERSATION]\n" + "\n".join(formatted))

    return "\n".join(parts)


def build_retry_prompt(
    original_prompt: str,
    failed_output: str,
    errors: List[Dict[str, str]],
    attempt_number: int,
) -> str:
    """Build a structured retry prompt with error details."""
    error_lines = "\n".join(
        f"  [{e.get('code', '?')}] {e.get('message', '?')}" for e in errors
    )
    return RETRY_TEMPLATE.format(
        attempt_number=attempt_number,
        original_prompt=original_prompt,
        failed_output=failed_output,
        errors=error_lines,
    )


def build_discussion_prompt(user_query: str) -> str:
    """Build a prompt for generic / plan mode responses."""
    return f"{DISCUSSION_SYSTEM_PROMPT}\n\nUser: {user_query}"
