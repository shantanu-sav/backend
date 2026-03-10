"""
Design Agent
============

Creates visual design and UI/UX specifications.

Responsibilities:
- Design UI mockups
- Define color scheme and typography
- Create component library
- Set design system standards

NOTE: Currently returns a hardcoded blueprint for frontend agent testing.
      Remove the STUB block and restore LLM generation when done testing.
"""

import time
from typing import Any, Dict
from ..base_agent import BaseAgent, AgentContext, AgentType, LLMConfig
from ...utils.trace import TraceContextLogger

logger = TraceContextLogger(__name__)

# ── STUB: hardcoded blueprint for frontend agent testing ─────────────
_STUB_BLUEPRINT = {
    "blueprint_version": "2.0",
    "framework": {
        "frontend": "nextjs-14-app-router",
        "backend": "none",
        "css": "tailwindcss",
        "database": "none",
        "runtime": "node-20",
    },
    "design_system": {
        "color_palette": {
            "primary": "#2D5F3F",
            "secondary": "#8FBC8F",
            "accent": "#F4A460",
            "background": "#FDFEF9",
            "text_primary": "#1C3A2E",
            "text_secondary": "#5A7A6A",
            "error": "#DC2626",
            "success": "#16A34A",
        },
        "typography": {
            "heading_font": "Cormorant Garamond",
            "body_font": "Inter",
            "base_size": "16px",
        },
        "style_direction": (
            "Organic curves with generous breathing room between sections. "
            "Leaf motifs as subtle background patterns. Soft drop shadows on cards "
            "with rounded-2xl corners. Hover states use gentle scale transforms. "
            "Product images framed in natural wood-tone borders. Navigation feels "
            "light and airy with plenty of negative space."
        ),
        "border_radius": "12px",
        "spacing_unit": "4px",
    },
    "tailwind_config": {
        "colors": {
            "primary": "#2D5F3F",
            "secondary": "#8FBC8F",
            "accent": "#F4A460",
            "bg": "#FDFEF9",
            "text-primary": "#1C3A2E",
            "text-secondary": "#5A7A6A",
        },
        "font_family": {
            "heading": ["Cormorant Garamond", "serif"],
            "body": ["Inter", "sans-serif"],
        },
        "border_radius": {
            "DEFAULT": "12px",
            "lg": "16px",
            "xl": "20px",
            "2xl": "24px",
            "full": "9999px",
        },
        "extend": None,
    },
    "file_tree": [
        {"path": "src/app/layout.tsx", "agent": "frontend", "purpose": "Root layout with navigation header, footer, Google Fonts for Cormorant Garamond and Inter, global metadata"},
        {"path": "src/app/page.tsx", "agent": "frontend", "purpose": "Homepage with full-width hero section, featured plants grid, benefits section, newsletter signup"},
        {"path": "src/app/shop/page.tsx", "agent": "frontend", "purpose": "Shop page with sidebar filters for plant type and care level, sortable product grid with 3 columns"},
        {"path": "src/app/shop/[slug]/page.tsx", "agent": "frontend", "purpose": "Individual plant detail page with image gallery, description, care instructions, add to cart button"},
        {"path": "src/app/about/page.tsx", "agent": "frontend", "purpose": "About page with mission statement, sustainability commitment, founder story, team section"},
        {"path": "src/app/cart/page.tsx", "agent": "frontend", "purpose": "Shopping cart with line items, quantity controls, order summary, checkout button, empty state"},
        {"path": "src/components/Navbar.tsx", "agent": "frontend", "purpose": "Responsive navigation bar with logo, menu links, cart icon with item count badge, mobile hamburger menu"},
        {"path": "src/components/Footer.tsx", "agent": "frontend", "purpose": "Footer with quick links, social media icons, newsletter form, copyright, eco-friendly badge"},
        {"path": "src/components/Hero.tsx", "agent": "frontend", "purpose": "Hero section with background image overlay, centered headline, subheading, call-to-action button"},
        {"path": "src/components/PlantCard.tsx", "agent": "frontend", "purpose": "Product card component with plant image, name, price, care level badge, quick view button"},
        {"path": "src/components/FilterSidebar.tsx", "agent": "frontend", "purpose": "Sidebar with collapsible filter groups for plant type, light needs, water frequency, pet-friendly"},
        {"path": "src/components/CartItem.tsx", "agent": "frontend", "purpose": "Cart line item with thumbnail, plant name, price, quantity selector, remove button"},
        {"path": "src/components/NewsletterForm.tsx", "agent": "frontend", "purpose": "Email capture form with input field, submit button, success message display"},
        {"path": "src/components/BenefitsSection.tsx", "agent": "frontend", "purpose": "Three-column benefits grid with icons for free shipping, eco-packaging, plant care guide"},
        {"path": "src/lib/plants.ts", "agent": "frontend", "purpose": "Static plant data array with 12 plants including name, slug, price, image, category, care details"},
        {"path": "src/lib/cart.ts", "agent": "frontend", "purpose": "Client-side cart management using localStorage with add, remove, update, clear, getTotal functions"},
        {"path": "src/lib/types.ts", "agent": "frontend", "purpose": "TypeScript interfaces for Plant, CartItem, FilterOptions, Category types"},
        {"path": "src/lib/filters.ts", "agent": "frontend", "purpose": "Filter and sort utility functions for plant catalog with type, care level, price range logic"},
    ],
    "api_contract": None,
    "db_schema_sketch": None,
    "dependencies": {
        "frontend": ["next@14.2.13", "react@18", "react-dom@18", "tailwindcss@3", "lucide-react", "clsx"],
        "backend": None,
    },
    "parallel_groups": [["seo", "content"], ["frontend"]],
    "similarity_matches": [],
    "is_delta": False,
}

_STUB_QUALITY_SCORE = {
    "visual_uniqueness": 20,
    "style_direction": 16,
    "subtask_specificity": 17,
    "api_precision": 20,
    "content_brief": 14,
    "total": 87,
    "grade": "A",
}
# ── END STUB ─────────────────────────────────────────────────────────


class DesignAgent(BaseAgent):
    """
    Creates visual design specifications for the project.
    """
    
    @property
    def name(self) -> str:
        return "design_agent"
    
    @property
    def description(self) -> str:
        return "Creates UI/UX design and visual specifications"
    
    @property
    def version(self) -> str:
        return "1.0.0"
    
    @property
    def agent_type(self) -> AgentType:
        return AgentType.SINGLE_PASS
    
    @property
    def timeout_seconds(self) -> int:
        return 90
    
    @property
    def preferred_llm(self) -> LLMConfig:
        return {"llm_type": "openai", "model_name": "gpt-4o"}
    
    @property
    def fallback_llms(self) -> list[LLMConfig]:
        return [{"llm_type": "claude", "model_name": "claude-3-5-sonnet-20241022"}]
    
    async def execute(self, context: AgentContext) -> Dict[str, Any]:
        """
        Generate UI/UX design specifications.

        Currently returns a hardcoded stub blueprint for frontend agent testing.
        TODO: Replace stub with real LLM design generation.
        """
        logger.info(f"🎨 [design_agent] ── STARTED (STUB) ── session={context.session_id}")

        started_at = time.time()

        result = {
            "blueprint": _STUB_BLUEPRINT,
            "quality_score": _STUB_QUALITY_SCORE,
            "observability": {
                "agent": "architecture",
                "session_id": context.session_id,
                "attempt": 1,
                "model": "claude",
                "duration_ms": 0.01,
                "tool_calls": [],
                "input_tokens": 0,
                "output_tokens": 0,
                "cost_usd": 0,
                "status": "success",
                "retry_count": 0,
                "file_count": 15,
                "subtask_count": 10,
                "api_endpoint_count": 0,
                "db_table_count": 0,
                "quality_score": 86,
                "quality_grade": "A",
            },
            "is_modification": False,
            "existing_file_paths": [],
            "attempt": 1,
            "error": None,
            "started_at": started_at,
            "finished_at": started_at,
            "duration_ms": 0.01,
            "retry_count": 0,
            "is_retry": False,
            "checkpoint_data": {},
            "has_checkpoint": True,
            "status": "ok",
        }

        logger.info("🎨 [design_agent] ── COMPLETED (STUB) ── returning hardcoded blueprint")
        return result
    
    async def validate_input(self, context: AgentContext) -> None:
        logger.info(f"🎨 [design_agent] Validating input")
    
    async def on_cancel(self) -> None:
        logger.info("🎨 [design_agent] Cancelled")
