"""TODO 0.7 — Build Plan Schema.

BuildPlan is the contract between the user's conversation and the pipeline.
It's produced by the discussion phase and consumed by every agent.
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class BusinessInfo(BaseModel):
    """Core business details extracted from conversation."""

    name: str = Field(..., description="Business name")
    type: str = Field(..., description="Business type (restaurant, saas, portfolio, etc.)")
    description: str = Field(default="", description="Brief description of the business")
    location: str | None = Field(default=None, description="Physical location if applicable")
    tone: str = Field(default="professional", description="Brand voice: professional, playful, bold, etc.")
    brand_personality: str = Field(default="", description="Extended brand personality notes")


class SectionSpec(BaseModel):
    """A section within a page."""

    type: str = Field(..., description="Section type: hero, features, testimonials, gallery, cta, etc.")
    description: str = Field(default="", description="What this section should contain")


class PageSpec(BaseModel):
    """A single page in the website."""

    slug: str = Field(..., description="URL slug, e.g. '/', '/about', '/menu'")
    title: str = Field(..., description="Page title")
    sections: list[SectionSpec] = Field(default_factory=list, description="Ordered list of sections")
    description: str = Field(default="", description="What this page is for")


class FeatureFlags(BaseModel):
    """Feature toggles — what capabilities the site needs."""

    booking: bool = Field(default=False)
    payments: bool = Field(default=False)
    gallery: bool = Field(default=False)
    blog: bool = Field(default=False)
    ecommerce: bool = Field(default=False)
    contact_form: bool = Field(default=True)
    newsletter: bool = Field(default=False)
    auth: bool = Field(default=False)
    analytics: bool = Field(default=True)
    maps: bool = Field(default=False)


class DesignPreferences(BaseModel):
    """User's design direction."""

    primary_color: str | None = Field(default=None, description="Hex color, e.g. '#2563EB'")
    style_keywords: list[str] = Field(default_factory=list, description="e.g. ['modern', 'minimalist', 'warm']")
    logo_url: str | None = Field(default=None, description="URL to uploaded logo")
    references: list[str] = Field(default_factory=list, description="Reference website URLs")


class TechnicalSpec(BaseModel):
    """Technical requirements — mostly inferred by Design agent."""

    framework: str = Field(default="nextjs", description="Frontend framework")
    database_needed: bool = Field(default=False, description="Whether site needs a database")
    auth_required: bool = Field(default=False, description="Whether site needs authentication")
    integrations: list[str] = Field(
        default_factory=list,
        description="Required integrations: stripe, supabase-auth, resend, google-maps, etc.",
    )


class BuildPlan(BaseModel):
    """The contract between user and pipeline.

    Produced incrementally during the discussion phase.
    Consumed by every agent through the ContextEnvelope.
    Version increments on any modification (HITL feedback, update request).
    """

    business: BusinessInfo = Field(default_factory=BusinessInfo)
    pages: list[PageSpec] = Field(default_factory=list)
    features: FeatureFlags = Field(default_factory=FeatureFlags)
    design_preferences: DesignPreferences = Field(default_factory=DesignPreferences)
    technical: TechnicalSpec = Field(default_factory=TechnicalSpec)
    user_notes: str = Field(default="", description="Free-form notes from conversation")
    version: int = Field(default=1, ge=1, description="Increments on every modification")
