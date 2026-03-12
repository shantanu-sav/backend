"""
Research Agent Schemas
======================

Pydantic models for ResearchAgent input/output validation.

The ``ResearchOutput`` is consumed by downstream agents:
    - content_agent  → uses ``summary``, ``audience_insights``
    - design_agent   → uses ``competitor_insights`` for style cues
    - seo_agent      → uses ``keywords``, ``market_trends``
    - frontend_agent → uses ``competitor_insights`` for UX patterns
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from app.orchestrator.schemas.agents.base import AgentOutputBase


class ResearchSource(BaseModel):
    """A single source found during web research."""

    url: str = Field(
        ...,
        description="URL of the source page.",
    )
    title: str = Field(
        default="",
        description="Page title or heading.",
    )
    snippet: str = Field(
        default="",
        description="Relevant excerpt or summary from the page.",
    )
    source_type: str = Field(
        default="web",
        description='Type of source: "web", "social", "news", "academic".',
    )
    relevance_score: float = Field(
        default=0.0,
        ge=0.0,
        le=1.0,
        description="How relevant this source is to the project (0-1).",
    )


class CompetitorInsight(BaseModel):
    """Analysis of a single competitor or reference site."""

    name: str = Field(
        ...,
        description="Competitor or reference site name.",
    )
    url: str = Field(
        default="",
        description="Competitor website URL.",
    )
    strengths: List[str] = Field(
        default_factory=list,
        description="What they do well.",
    )
    weaknesses: List[str] = Field(
        default_factory=list,
        description="Where they fall short.",
    )
    design_patterns: List[str] = Field(
        default_factory=list,
        description="Notable UX/UI patterns observed (e.g. sticky nav, hero video).",
    )
    tech_stack: List[str] = Field(
        default_factory=list,
        description="Detected technologies (e.g. Next.js, Tailwind, Stripe).",
    )


class ResearchOutput(AgentOutputBase):
    """
    Structured output of the ResearchAgent.

    Downstream agents read specific fields:
        - content_agent  → summary, audience_insights
        - design_agent   → competitor_insights.design_patterns
        - seo_agent      → keywords, market_trends
        - frontend_agent → competitor_insights.tech_stack
    """

    summary: str = Field(
        ...,
        description="Executive summary of all research findings (2-4 paragraphs).",
    )
    sources: List[ResearchSource] = Field(
        default_factory=list,
        description="All sources consulted during research.",
    )
    competitor_insights: List[CompetitorInsight] = Field(
        default_factory=list,
        description="Analysis of competitor / reference websites.",
    )
    market_trends: List[str] = Field(
        default_factory=list,
        description="Key market or industry trends relevant to the project.",
    )
    audience_insights: Dict[str, Any] = Field(
        default_factory=dict,
        description=(
            "Target audience profile: demographics, pain points, "
            "preferred channels, etc."
        ),
    )
    keywords: List[str] = Field(
        default_factory=list,
        description="SEO-relevant keywords discovered during research.",
    )
    recommendations: List[str] = Field(
        default_factory=list,
        description="Actionable recommendations based on research findings.",
    )
