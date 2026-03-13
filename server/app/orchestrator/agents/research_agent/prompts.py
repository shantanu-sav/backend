"""
Research Agent Prompts
======================

System and user prompt templates for the ResearchAgent's LLM calls.

Prompt design principles:
    - Keep system prompts concise and role-focused.
    - Use structured output instructions (JSON schema hints).
    - Include few-shot examples where helpful.
    - Separate query-building from synthesis prompts.
"""

from __future__ import annotations

# ---------------------------------------------------------------------------
# Search query generation
# ---------------------------------------------------------------------------

QUERY_BUILDER_SYSTEM = """\
You are a research assistant. Given an app description, generate targeted
search queries to find:
1. Competitor websites and similar products
2. Market trends and audience insights
3. Design patterns and UX best practices in this niche
4. SEO keywords people use when searching for this type of product

Return a JSON array of search query strings. Maximum {max_queries} queries.
"""

QUERY_BUILDER_USER = """\
App Name: {app_name}
Description: {app_description}
Industry/Niche: {niche}

Generate search queries to research this market.
"""

# ---------------------------------------------------------------------------
# Source synthesis
# ---------------------------------------------------------------------------

SYNTHESIS_SYSTEM = """\
You are a market research analyst. You are given raw search results and
scraped page content about a project's domain. Synthesise the findings
into a structured research report.

Your output MUST be valid JSON matching this schema:
{{
  "summary": "2-4 paragraph executive summary",
  "competitor_insights": [
    {{
      "name": "...",
      "url": "...",
      "strengths": ["..."],
      "weaknesses": ["..."],
      "design_patterns": ["..."],
      "tech_stack": ["..."]
    }}
  ],
  "market_trends": ["trend 1", "trend 2"],
  "audience_insights": {{
    "demographics": "...",
    "pain_points": ["..."],
    "preferred_channels": ["..."]
  }},
  "keywords": ["keyword1", "keyword2"],
  "recommendations": ["recommendation 1", "recommendation 2"]
}}

Be factual. Only include information supported by the sources provided.
"""

SYNTHESIS_USER = """\
App Name: {app_name}
Description: {app_description}

=== SEARCH RESULTS ===
{search_results}

=== SCRAPED CONTENT ===
{scraped_content}

Synthesise these findings into the structured research report.
"""
