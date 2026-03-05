"""
SEO Agent Schemas
=================

Pydantic models for SEO Agent input/output validation.

Used by the SEO Agent to validate LLM output before returning it
to the pipeline. The Frontend Agent consumes this output to embed
<title>, <meta>, OG tags, and JSON-LD into Next.js page components.
"""

from __future__ import annotations

from typing import Any, Dict, List, Literal

from pydantic import BaseModel, Field, field_validator

from .base import AgentOutputBase


class PageSEO(BaseModel):
    """SEO configuration for a single page."""

    path: str = Field(
        ...,
        description='Page path, e.g. "/", "/shop", "/product/{slug}".',
    )
    title: str = Field(
        ...,
        max_length=60,
        description="HTML <title> tag. Must be 50-60 chars, hard limit 60.",
    )
    meta_description: str = Field(
        ...,
        max_length=200,
        description="Meta description. Target 150-160 chars. Auto-truncated if over 165.",
    )
    og_title: str = Field(
        ...,
        max_length=60,
        description="Open Graph title for social sharing. Max 60 chars.",
    )
    og_description: str = Field(
        ...,
        max_length=200,
        description="Open Graph description for social sharing.",
    )
    og_type: str = Field(
        default="website",
        description='OG type: "website", "article", "product", etc.',
    )
    og_image_hint: str = Field(
        ...,
        description="Creative brief for social preview image.",
    )
    twitter_card: Literal["summary", "summary_large_image"] = Field(
        default="summary_large_image",
        description="Twitter card type.",
    )
    canonical_pattern: str = Field(
        ...,
        description='Canonical URL pattern, e.g. "https://{base_url}/".',
    )
    json_ld_type: str = Field(
        ...,
        description='Schema.org type, e.g. "WebSite", "Product", "Article".',
    )
    json_ld: Dict[str, Any] = Field(
        ...,
        description="Full JSON-LD structured data object.",
    )
    keyword_targets: List[str] = Field(
        default_factory=list,
        description="3-5 keyword phrases per SEO-eligible page.",
    )
    sitemap_priority: float = Field(
        ...,
        ge=0.0,
        le=1.0,
        description="Sitemap priority 0.0-1.0.",
    )
    sitemap_changefreq: Literal[
        "always", "hourly", "daily", "weekly", "monthly", "yearly", "never"
    ] = Field(
        ...,
        description="Sitemap change frequency.",
    )

    @field_validator("json_ld")
    @classmethod
    def validate_json_ld(cls, v: Dict[str, Any]) -> Dict[str, Any]:
        if "@context" not in v or "@type" not in v:
            raise ValueError("json_ld must contain '@context' and '@type'")
        return v


class SEOConfig(BaseModel):
    """Complete SEO configuration for the entire site."""

    pages: Dict[str, PageSEO] = Field(
        ...,
        description="Map of page path to PageSEO config.",
    )
    global_keywords: List[str] = Field(
        ...,
        description="5-8 site-wide keyword themes.",
    )
    sitemap_base_url: str = Field(
        ...,
        description='Base URL pattern, e.g. "https://{domain}".',
    )
    robots_allow: List[str] = Field(
        default_factory=lambda: ["/"],
        description="Paths allowed for crawling.",
    )
    robots_disallow: List[str] = Field(
        ...,
        description="Paths disallowed for crawling.",
    )
    generated_at: str = Field(
        ...,
        description="ISO 8601 timestamp.",
    )
    version: str = Field(
        default="1.0.0",
        description="Schema version.",
    )

    @field_validator("robots_disallow")
    @classmethod
    def validate_robots_disallow(cls, v: List[str]) -> List[str]:
        required = {"/api/", "/admin/"}
        provided = set(v)
        missing = required - provided
        if missing:
            raise ValueError(f"robots_disallow must include: {missing}")
        return v


class SEOAgentOutput(AgentOutputBase):
    """
    Output schema for the SEO Agent.

    Wraps the validated SEOConfig with agent metadata.
    """

    model_config = {"protected_namespaces": ()}

    seo_config: Dict[str, Any] = Field(
        ...,
        description="Validated SEOConfig dictionary.",
    )
    model_used: str = Field(
        default="",
        description="LLM model that generated the SEO config.",
    )
    page_count: int = Field(
        default=0,
        description="Number of pages in the SEO config.",
    )
