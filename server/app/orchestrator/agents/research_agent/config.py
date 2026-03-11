"""
Research Agent Configuration
=============================

Centralised configuration constants for the ResearchAgent.
Override via environment variables or config files as needed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List


@dataclass
class ResearchAgentConfig:
    """Configuration for the ResearchAgent."""

    # ── Timeouts & limits ────────────────────────────────────────────
    timeout_seconds: int = 180
    """Max wall-clock seconds before the orchestrator kills this agent."""

    max_search_queries: int = 5
    """Maximum number of search queries to issue per run."""

    max_sources: int = 10
    """Maximum number of sources to include in the output."""

    max_competitors: int = 5
    """Maximum number of competitor sites to analyse."""

    max_scrape_pages: int = 8
    """Maximum number of pages to scrape (across all competitors)."""

    # ── Search configuration ─────────────────────────────────────────
    search_provider: str = "tavily"
    """Search API provider: 'tavily', 'serpapi', 'google_custom'."""

    search_results_per_query: int = 5
    """Number of results to request per search query."""

    # ── LLM synthesis ────────────────────────────────────────────────
    synthesis_max_tokens: int = 4096
    """Max tokens for the synthesis LLM call."""

    synthesis_temperature: float = 0.3
    """Temperature for the synthesis call (lower = more factual)."""

    # ── Feature flags ────────────────────────────────────────────────
    enable_scraping: bool = True
    """Whether to scrape competitor pages (set False for faster runs)."""

    enable_social_search: bool = False
    """Whether to include social media results in research."""

    # ── Domains to skip ──────────────────────────────────────────────
    blocked_domains: List[str] = field(default_factory=lambda: [
        "pinterest.com",
        "facebook.com",
        "instagram.com",
        "tiktok.com",
    ])
    """Domains to exclude from scraping (social, paywalled, etc.)."""
