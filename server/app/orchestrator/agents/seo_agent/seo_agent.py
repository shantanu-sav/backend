"""
SEO Agent
=========

Optimizes project for search engines.

Responsibilities:
- Generate SEO-friendly meta tags
- Create sitemap and robots.txt
- Optimize page titles and descriptions
- Add structured data (Schema.org)
- Generate Open Graph tags
- Optimize page performance for SEO

NOTE: Currently returns a hardcoded SEO config for frontend agent testing.
      Remove the STUB block and restore LLM generation when done testing.
"""

from typing import Any, Dict
from ..base_agent import BaseAgent, AgentContext, AgentType, LLMConfig
from ...utils.trace import TraceContextLogger

logger = TraceContextLogger(__name__)

# ── STUB: hardcoded SEO config for frontend agent testing ────────────
_STUB_SEO_CONFIG = {
    "pages": {
        "/": {
            "path": "/",
            "title": "GreenLeaf Plant Shop \u2013 Indoor & Outdoor Plants | GreenLeaf",
            "meta_description": "Shop premium indoor and outdoor plants at GreenLeaf Plant Shop. Browse curated collections, care guides, and nature-inspired greenery delivered to your door.",
            "og_title": "GreenLeaf Plant Shop \u2013 Fresh Plants Delivered to You",
            "og_description": "Discover beautiful indoor and outdoor plants at GreenLeaf. From succulents to tropical trees, everything to make your space greener.",
            "og_type": "website",
            "og_image_hint": "Lush indoor plant display with tropical greenery in a modern living room, GreenLeaf brand colors of forest green and natural tones",
            "twitter_card": "summary_large_image",
            "canonical_pattern": "https://{base_url}/",
            "json_ld_type": "WebSite",
            "json_ld": {
                "@context": "https://schema.org",
                "@type": "WebSite",
                "name": "GreenLeaf Plant Shop",
                "url": "https://{base_url}/",
                "potentialAction": {
                    "@type": "SearchAction",
                    "target": "https://{base_url}/shop?q={search_term_string}",
                    "query-input": "required name=search_term_string",
                },
            },
            "keyword_targets": ["buy plants online", "indoor plants delivery", "outdoor plants shop", "GreenLeaf Plant Shop", "nature-inspired greenery"],
            "sitemap_priority": 1.0,
            "sitemap_changefreq": "weekly",
        },
        "/shop": {
            "path": "/shop",
            "title": "Shop Indoor & Outdoor Plants with Filters | GreenLeaf",
            "meta_description": "Browse our full collection of indoor plants, succulents, and outdoor greenery. Filter by size, light needs, and price to find your perfect plant today.",
            "og_title": "Browse & Filter All Plants at GreenLeaf Plant Shop",
            "og_description": "Find your perfect plant! Browse succulents, tropicals, and outdoor greenery with easy filters for size, sunlight, and budget.",
            "og_type": "website",
            "og_image_hint": "Grid of diverse potted plants including succulents, ferns, and tropical varieties on wooden shelving with soft natural lighting",
            "twitter_card": "summary_large_image",
            "canonical_pattern": "https://{base_url}/shop",
            "json_ld_type": "WebPage",
            "json_ld": {
                "@context": "https://schema.org",
                "@type": "WebPage",
                "name": "Shop Indoor & Outdoor Plants",
                "description": "Browse our full collection of plants with filters for size, light needs, and price.",
                "url": "https://{base_url}/shop",
            },
            "keyword_targets": ["shop indoor plants", "buy succulents online", "outdoor garden plants", "plant shop with filters", "affordable houseplants"],
            "sitemap_priority": 0.8,
            "sitemap_changefreq": "weekly",
        },
        "/about": {
            "path": "/about",
            "title": "About GreenLeaf \u2013 Our Story & Passion for Plants | GreenLeaf",
            "meta_description": "Learn about GreenLeaf Plant Shop, our commitment to sustainable sourcing, plant care expertise, and our mission to bring nature into every home and office.",
            "og_title": "Our Story \u2013 GreenLeaf\u2019s Mission to Bring Nature Home",
            "og_description": "Meet the team behind GreenLeaf! We are passionate about sustainable plant sourcing and helping you create your own green oasis at home.",
            "og_type": "website",
            "og_image_hint": "GreenLeaf team in a greenhouse nursery tending to plants, warm authentic behind-the-scenes feel with earthy green tones",
            "twitter_card": "summary_large_image",
            "canonical_pattern": "https://{base_url}/about",
            "json_ld_type": "AboutPage",
            "json_ld": {
                "@context": "https://schema.org",
                "@type": "AboutPage",
                "name": "About GreenLeaf Plant Shop",
                "description": "Learn about our mission to bring nature into every home through sustainably sourced plants.",
            },
            "keyword_targets": ["about GreenLeaf plants", "sustainable plant sourcing", "plant care expertise"],
            "sitemap_priority": 0.5,
            "sitemap_changefreq": "monthly",
        },
        "/cart": {
            "path": "/cart",
            "title": "Shopping Cart \u2013 Review Your Order & Apply Codes | GreenLeaf",
            "meta_description": "Review items in your GreenLeaf shopping cart, apply discount codes, and select your preferred shipping method. Secure checkout with fast delivery options.",
            "og_title": "Your GreenLeaf Shopping Cart \u2013 Ready to Checkout",
            "og_description": "Almost there! Review your plant picks, apply a discount, and get your greenery shipped right to your door.",
            "og_type": "website",
            "og_image_hint": "Minimalist shopping cart icon with green plant illustrations, clean white background with GreenLeaf branding",
            "twitter_card": "summary",
            "canonical_pattern": "https://{base_url}/cart",
            "json_ld_type": "WebPage",
            "json_ld": {
                "@context": "https://schema.org",
                "@type": "WebPage",
                "name": "Shopping Cart",
                "description": "Review and manage items in your GreenLeaf Plant Shop shopping cart.",
                "url": "https://{base_url}/cart",
            },
            "keyword_targets": [],
            "sitemap_priority": 0.1,
            "sitemap_changefreq": "never",
        },
    },
    "global_keywords": ["buy plants online", "indoor plants", "outdoor plants", "plant shop", "succulents", "houseplants delivery", "GreenLeaf plants"],
    "sitemap_base_url": "https://{base_url}",
    "robots_allow": ["/"],
    "robots_disallow": ["/api/", "/admin/", "/_next/", "/cart", "/checkout/"],
    "generated_at": "2026-03-05T12:00:00+00:00",
    "version": "1.0.0",
}
# ── END STUB ─────────────────────────────────────────────────────────


class SEOAgent(BaseAgent):
    """
    Optimizes project for search engine visibility.
    Generates SEO metadata and configurations.
    """
    
    @property
    def name(self) -> str:
        return "seo_agent"
    
    @property
    def description(self) -> str:
        return "Optimizes project for search engines and generates SEO metadata"
    
    @property
    def version(self) -> str:
        return "1.0.0"
    
    @property
    def agent_type(self) -> AgentType:
        return AgentType.SINGLE_PASS
    
    @property
    def timeout_seconds(self) -> int:
        return 60
    
    @property
    def preferred_llm(self) -> LLMConfig:
        return {"llm_type": "openai", "model_name": "gpt-4o"}
    
    @property
    def fallback_llms(self) -> list[LLMConfig]:
        return [{"llm_type": "claude", "model_name": "claude-3-5-sonnet-20241022"}]
    
    async def execute(self, context: AgentContext) -> Dict[str, Any]:
        """
        Generate SEO metadata and optimizations.

        Currently returns a hardcoded stub SEO config for frontend agent testing.
        TODO: Replace stub with real LLM SEO generation.
        """
        logger.info(f"🔍 [seo_agent] ── STARTED (STUB) ── session={context.session_id}")

        result = {
            "seo_config": _STUB_SEO_CONFIG,
            "seo_data": _STUB_SEO_CONFIG,  # alias used by extract_seo_data()
            "model_used": "claude-haiku-4-5-20251001",
            "page_count": 4,
            "intent_data": {
                "app_name": "GreenLeaf Plant Shop",
                "app_description": "E-commerce site for selling indoor and outdoor plants with hero section, shop with filters, about page, and cart",
                "app_type": "e-commerce",
                "primary_purpose": "Sell plants online with an engaging nature-inspired shopping experience",
                "target_audience": "Plant enthusiasts, home gardeners, interior decorators, eco-conscious consumers",
                "key_features": [
                    "Hero section with featured plants",
                    "Shop page with category and filter functionality",
                    "About page with brand story",
                    "Shopping cart with order management",
                ],
                "pages": ["/", "/shop", "/about", "/cart"],
            },
            "design_data": {
                "framework": "next.js",
                "brand_personality": "nature-inspired, organic, earthy",
                "color_scheme": "#2D5F2D, #8FBC8F, #F5F5DC",
                "layout_style": "modern clean with organic curves and nature imagery",
                "pages": ["/", "/shop", "/about", "/cart"],
            },
            "status": "ok",
        }

        logger.info("🔍 [seo_agent] ── COMPLETED (STUB) ── returning hardcoded SEO config")
        return result
    
    async def validate_input(self, context: AgentContext) -> None:
        logger.info(f"🔍 [seo_agent] Validating input")
    
    async def on_cancel(self) -> None:
        logger.info("🔍 [seo_agent] Cancelled")
