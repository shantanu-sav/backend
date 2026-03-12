"""
Architecture Agent Schemas
===========================

Strict Pydantic models for the Architecture Agent's ``BlueprintOutput``.
These enforce the exact JSON shape described in the system prompt.

Validation layers:
    Layer 1: json.loads()
    Layer 2: BlueprintOutput.model_validate(parsed)  ← THIS FILE
    Layer 3: Business rule post-checks (see validators.py)
"""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field, field_validator, model_validator

from .base import AgentOutputBase


# ---------------------------------------------------------------------------
# Sub-models
# ---------------------------------------------------------------------------

class FrameworkSpec(BaseModel):
    """Technology stack for the project."""
    frontend: Literal["nextjs-14-app-router"] = "nextjs-14-app-router"
    backend: Literal["fastapi", "none"] = "none"
    css: Literal["tailwindcss"] = "tailwindcss"
    database: Literal["supabase-postgresql", "none"] = "none"
    runtime: Literal["node-20"] = "node-20"
    deployment: Literal["vercel", "railway", "docker", "none"] = "vercel"


class ColorPalette(BaseModel):
    """All 8 required colour slots."""
    primary: str = Field(..., pattern=r"^#[0-9A-Fa-f]{6}$")
    secondary: str = Field(..., pattern=r"^#[0-9A-Fa-f]{6}$")
    accent: str = Field(..., pattern=r"^#[0-9A-Fa-f]{6}$")
    background: str = Field(..., pattern=r"^#[0-9A-Fa-f]{6}$")
    text_primary: str = Field(..., pattern=r"^#[0-9A-Fa-f]{6}$")
    text_secondary: str = Field(..., pattern=r"^#[0-9A-Fa-f]{6}$")
    error: str = Field(default="#DC2626", pattern=r"^#[0-9A-Fa-f]{6}$")
    success: str = Field(default="#16A34A", pattern=r"^#[0-9A-Fa-f]{6}$")


class Typography(BaseModel):
    """Font configuration."""
    heading_font: str = Field(..., min_length=2)
    body_font: str = Field(..., min_length=2)
    base_size: str = Field(default="16px", pattern=r"^\d+px$")

    @model_validator(mode="after")
    def fonts_differ(self) -> "Typography":
        if self.heading_font.strip().lower() == self.body_font.strip().lower():
            raise ValueError(
                "heading_font and body_font must be different font families "
                f"(both are '{self.heading_font}')"
            )
        return self


class DesignSystem(BaseModel):
    """Visual identity block."""
    color_palette: ColorPalette
    typography: Typography
    style_direction: str = Field(..., min_length=50, max_length=500)
    border_radius: str = Field(default="8px", pattern=r"^\d+px$")
    spacing_unit: str = Field(default="4px", pattern=r"^\d+px$")

    model_config = {"extra": "forbid"}


class TailwindConfig(BaseModel):
    """Tailwind CSS configuration (flat — no theme wrapper)."""
    colors: Dict[str, str] = Field(..., min_length=1)
    font_family: Dict[str, List[str]] = Field(..., min_length=1)
    border_radius: Dict[str, str] = Field(..., min_length=1)
    extend: Optional[Dict[str, Any]] = None

    @field_validator("colors")
    @classmethod
    def validate_colors(cls, v: Dict[str, str]) -> Dict[str, str]:
        import re
        hex_re = re.compile(r"^#[0-9A-Fa-f]{6}$")
        for name, hex_val in v.items():
            if not hex_re.match(hex_val):
                raise ValueError(f"tailwind_config.colors.{name} must be a 7-char hex (got '{hex_val}')")
        return v


class FileTreeEntry(BaseModel):
    """A single file in the project file tree."""
    path: str = Field(..., min_length=3)
    agent: Literal["frontend", "backend", "database", "integration"]
    purpose: str = Field(..., min_length=10)


class Subtask(BaseModel):
    """A unit of work assigned to one downstream agent."""
    id: str = Field(..., pattern=r"^(fe|be|db|int|seo|content)-\d{2,}$")
    agent: Literal["frontend", "backend", "database", "content", "seo", "integration"]
    description: str = Field(..., min_length=30)

    model_config = {"extra": "forbid"}


class ApiEndpoint(BaseModel):
    """A single REST API endpoint contract."""
    method: Literal["GET", "POST", "PUT", "PATCH", "DELETE"]
    path: str = Field(..., pattern=r"^/api/")
    query_params: Optional[str] = None
    request_body: Optional[str] = None
    response: str = Field(..., min_length=5)
    error_responses: Optional[str] = None


class DbTable(BaseModel):
    """A database table definition."""
    name: str = Field(..., min_length=1)
    columns: List[str] = Field(..., min_length=1)


class DbSchemaSketch(BaseModel):
    """Database schema with tables, indexes, and RLS policies."""
    tables: List[DbTable] = Field(..., min_length=1)
    indexes: List[str] = Field(..., min_length=1)
    rls_policies: List[str] = Field(..., min_length=1)

    model_config = {"extra": "forbid"}


class Dependencies(BaseModel):
    """Package dependencies for frontend and backend."""
    frontend: List[str] = Field(..., min_length=1)
    backend: Optional[List[str]] = None


class ContentRequirements(BaseModel):
    """Creative brief for the content agent."""
    pages: List[str] = Field(..., min_length=1)
    components_needing_copy: List[str] = Field(..., min_length=1)
    product_seed_count: Optional[int] = None
    product_copy_direction: Optional[str] = None
    blog_post_seed_count: Optional[int] = None
    blog_post_topics: Optional[List[str]] = None
    hero_direction: Optional[str] = None
    about_direction: Optional[str] = None
    cta_style: Optional[str] = None

    model_config = {"extra": "forbid"}


class SeoFramework(BaseModel):
    """SEO infrastructure configuration."""
    renderer: str = Field(default="nextjs-app-router")
    metadata_api: str = Field(default="next/metadata")
    sitemap: str = Field(default="app/sitemap.ts")
    robots: str = Field(default="app/robots.ts")
    structured_data: str = Field(default="JSON-LD")
    og_images: str = Field(default="app/opengraph-image.tsx")


class EnvVars(BaseModel):
    """Environment variable declarations split by visibility."""
    frontend_public: List[str] = Field(default_factory=list)
    server_only: List[str] = Field(default_factory=list)

    @field_validator("frontend_public")
    @classmethod
    def public_vars_have_prefix(cls, v: List[str]) -> List[str]:
        for var in v:
            if not var.startswith("NEXT_PUBLIC_"):
                raise ValueError(
                    f"frontend_public var '{var}' must start with NEXT_PUBLIC_"
                )
        return v


class AuthConfig(BaseModel):
    """Authentication configuration (present when has_auth=true)."""
    provider: str = Field(default="supabase-auth")
    strategy: str = Field(default="jwt-cookies")
    protected_routes: List[str] = Field(default_factory=list)
    middleware_path: str = Field(default="src/middleware.ts")
    session_pattern: str = Field(default="server-components-first")


class SimilarityMatch(BaseModel):
    """A matching past project from vector search."""
    project_id: str
    similarity: float = Field(..., ge=0, le=1)
    reuse_hints: List[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Top-level BlueprintOutput
# ---------------------------------------------------------------------------

class BlueprintOutput(BaseModel):
    """
    The full executable blueprint produced by the Architecture Agent.

    Every field maps 1:1 to the JSON schema enforced by the system prompt.
    Downstream agents consume this as their single source of truth.
    """

    blueprint_version: Literal["2.0"] = "2.0"
    framework: FrameworkSpec
    design_system: DesignSystem
    tailwind_config: TailwindConfig
    file_tree: List[FileTreeEntry] = Field(..., min_length=1)
    subtasks: List[Subtask] = Field(..., min_length=1)
    api_contract: Optional[List[ApiEndpoint]] = None
    db_schema_sketch: Optional[DbSchemaSketch] = None
    dependencies: Dependencies
    parallel_groups: List[List[str]] = Field(..., min_length=1)
    content_requirements: ContentRequirements
    integration_requirements: Optional[Dict[str, Any]] = None
    seo_framework: Optional[SeoFramework] = None
    env_vars: Optional[EnvVars] = None
    auth_config: Optional[AuthConfig] = None
    similarity_matches: List[SimilarityMatch] = Field(default_factory=list)
    is_delta: bool = False

    # ── cross-field validators ──────────────────────────────────────────

    @model_validator(mode="after")
    def backend_requires_api_contract(self) -> "BlueprintOutput":
        if self.framework.backend != "none" and not self.api_contract:
            raise ValueError(
                "api_contract is required when framework.backend != 'none'"
            )
        return self

    @model_validator(mode="after")
    def database_requires_schema(self) -> "BlueprintOutput":
        if self.framework.database != "none" and not self.db_schema_sketch:
            raise ValueError(
                "db_schema_sketch is required when framework.database != 'none'"
            )
        return self

    @model_validator(mode="after")
    def tailwind_matches_design_system(self) -> "BlueprintOutput":
        """Warn-level check: ensure tailwind primary colour matches palette."""
        tw_primary = self.tailwind_config.colors.get("primary")
        ds_primary = self.design_system.color_palette.primary
        if tw_primary and tw_primary.lower() != ds_primary.lower():
            raise ValueError(
                f"tailwind_config.colors.primary ({tw_primary}) must match "
                f"design_system.color_palette.primary ({ds_primary})"
            )
        return self

    model_config = {"extra": "forbid"}


# ---------------------------------------------------------------------------
# Downstream pruning map (metadata for token-efficient handoff)
# ---------------------------------------------------------------------------

DOWNSTREAM_PRUNING_MAP: Dict[str, List[str]] = {
    "seo": ["seo_framework", "design_system.color_palette", "content_requirements.pages"],
    "content": ["content_requirements", "design_system.typography"],
    "database": ["db_schema_sketch", "framework.database"],
    "frontend": ["file_tree", "framework","seo_framework", "design_system", "tailwind_config", "env_vars.frontend_public", "content_requirements", "subtasks"],
    "backend": ["api_contract", "db_schema_sketch", "integration_requirements", "dependencies.backend"],
    "integration": ["integration_requirements", "api_contract"],
}
"""
Maps each downstream agent to the blueprint fields it consumes.
``"*"`` means the full blueprint is forwarded (frontend agent).
"""
