"""
Content Agent
=============

Generates project content using SSE (Server-Sent Events).
Uses existing context generation system.

Responsibilities:
- Generate business content
- Perform web research
- Scrape relevant information
- Stream progress via SSE

NOTE: Currently returns hardcoded GreenLeaf content for frontend agent testing.
      Remove the STUB block and restore LLM generation when done testing.
"""

from typing import Any, Dict
from ..base_agent import BaseAgent, AgentContext, AgentType, LLMConfig
from ...utils.trace import TraceContextLogger

logger = TraceContextLogger(__name__)

# ── STUB: hardcoded content for frontend agent testing ───────────────
_STUB_CONTENT = {
    "homepage": {
        "hero": {
            "headline": "Your apartment called. It needs more green.",
            "subtitle": "Sustainably sourced. Expertly curated. Delivered to your door.",
            "cta_text": "Shop Plants",
            "cta_link": "/shop",
            "background_image": "https://images.unsplash.com/photo-1416879595882-eb96acae2e8a?w=1920&h=1080&fit=crop",
        },
        "featured_section": {
            "title": "Staff Picks This Week",
            "subtitle": "Hand-selected by our plant experts for easy care and maximum beauty.",
        },
        "featured_products": [
            {"name": "Monstera Deliciosa", "slug": "monstera-deliciosa", "price": 45, "image": "https://images.unsplash.com/photo-1459411552884-841db9b3cc2a?w=600&h=600&fit=crop", "category": "Tropical", "care_level": "Easy"},
            {"name": "Snake Plant", "slug": "snake-plant", "price": 32, "image": "https://images.unsplash.com/photo-1463936575829-25148e1db1b8?w=600&h=600&fit=crop", "category": "Indoor", "care_level": "Easy"},
            {"name": "Fiddle Leaf Fig", "slug": "fiddle-leaf-fig", "price": 68, "image": "https://images.unsplash.com/photo-1501004318776-cd4f34004467?w=600&h=600&fit=crop", "category": "Indoor", "care_level": "Moderate"},
            {"name": "Pothos Golden", "slug": "pothos-golden", "price": 24, "image": "https://images.unsplash.com/photo-1509587584298-0f00b0cfea48?w=600&h=600&fit=crop", "category": "Low Light", "care_level": "Easy"},
        ],
        "testimonials": [
            {"quote": "The Monstera I ordered arrived in perfect condition. Incredible packaging!", "author": "Sarah M.", "location": "Portland, OR"},
            {"quote": "Best online plant shop, period. The care guides are a lifesaver.", "author": "James K.", "location": "Austin, TX"},
            {"quote": "I've ordered five times now. Quality is always top-notch.", "author": "Priya R.", "location": "Brooklyn, NY"},
        ],
    },
    "products": [
        {"name": "Monstera Deliciosa", "slug": "monstera-deliciosa", "price": 45, "image": "https://images.unsplash.com/photo-1459411552884-841db9b3cc2a?w=600&h=600&fit=crop", "category": "Tropical", "care_level": "Easy", "light": "Indirect", "water": "Weekly", "size": "Medium", "description": "A stunning tropical plant with iconic split leaves that brings a jungle vibe to any room."},
        {"name": "Snake Plant", "slug": "snake-plant", "price": 32, "image": "https://images.unsplash.com/photo-1463936575829-25148e1db1b8?w=600&h=600&fit=crop", "category": "Indoor", "care_level": "Easy", "light": "Low to Bright", "water": "Bi-weekly", "size": "Medium", "description": "Nearly indestructible and perfect for beginners. Purifies air while you sleep."},
        {"name": "Fiddle Leaf Fig", "slug": "fiddle-leaf-fig", "price": 68, "image": "https://images.unsplash.com/photo-1501004318776-cd4f34004467?w=600&h=600&fit=crop", "category": "Indoor", "care_level": "Moderate", "light": "Bright Indirect", "water": "Weekly", "size": "Large", "description": "The statement plant of the decade. Large violin-shaped leaves add instant elegance."},
        {"name": "Pothos Golden", "slug": "pothos-golden", "price": 24, "image": "https://images.unsplash.com/photo-1509587584298-0f00b0cfea48?w=600&h=600&fit=crop", "category": "Low Light", "care_level": "Easy", "light": "Low", "water": "Weekly", "size": "Small", "description": "Trailing golden-green vines that thrive in almost any condition. Perfect for shelves."},
        {"name": "Peace Lily", "slug": "peace-lily", "price": 38, "image": "https://images.unsplash.com/photo-1485955900006-10f4d324d411?w=600&h=600&fit=crop", "category": "Indoor", "care_level": "Easy", "light": "Low to Medium", "water": "Weekly", "size": "Medium", "description": "Elegant white blooms and glossy leaves. Excellent air purifier for bedrooms and offices."},
        {"name": "Bird of Paradise", "slug": "bird-of-paradise", "price": 85, "image": "https://images.unsplash.com/photo-1520412099551-62b6bafeb5bb?w=600&h=600&fit=crop", "category": "Tropical", "care_level": "Moderate", "light": "Bright Direct", "water": "Weekly", "size": "Large", "description": "Dramatic banana-like leaves create an instant tropical paradise. A true showstopper."},
        {"name": "Aloe Vera", "slug": "aloe-vera", "price": 22, "image": "https://images.unsplash.com/photo-1509423350716-97f9360b4e09?w=600&h=600&fit=crop", "category": "Succulents", "care_level": "Easy", "light": "Bright", "water": "Bi-weekly", "size": "Small", "description": "Medicinal and beautiful. The gel soothes burns and the plant brightens windowsills."},
        {"name": "Rubber Plant", "slug": "rubber-plant", "price": 42, "image": "https://images.unsplash.com/photo-1416169607655-0c2b3ce2513a?w=600&h=600&fit=crop", "category": "Indoor", "care_level": "Easy", "light": "Medium", "water": "Bi-weekly", "size": "Medium", "description": "Thick, glossy burgundy leaves that add a bold splash of color to any corner."},
        {"name": "String of Pearls", "slug": "string-of-pearls", "price": 28, "image": "https://images.unsplash.com/photo-1604762449693-40b5e0c0f033?w=600&h=600&fit=crop", "category": "Succulents", "care_level": "Moderate", "light": "Bright Indirect", "water": "Bi-weekly", "size": "Small", "description": "Cascading beads of green create a stunning hanging display. A true conversation starter."},
        {"name": "ZZ Plant", "slug": "zz-plant", "price": 36, "image": "https://images.unsplash.com/photo-1592150621744-3b62b00bf655?w=600&h=600&fit=crop", "category": "Low Light", "care_level": "Easy", "light": "Low", "water": "Monthly", "size": "Medium", "description": "Shiny, waxy leaves that thrive on neglect. The ultimate low-maintenance plant."},
        {"name": "Calathea Orbifolia", "slug": "calathea-orbifolia", "price": 52, "image": "https://images.unsplash.com/photo-1466781783364-36c955e42a7f?w=600&h=600&fit=crop", "category": "Tropical", "care_level": "Advanced", "light": "Medium Indirect", "water": "Twice Weekly", "size": "Medium", "description": "Stunning striped leaves that move with the sun. A living piece of art for plant lovers."},
        {"name": "Lavender", "slug": "lavender", "price": 26, "image": "https://images.unsplash.com/photo-1509423350716-97f9360b4e09?w=600&h=600&fit=crop", "category": "Outdoor", "care_level": "Easy", "light": "Full Sun", "water": "Weekly", "size": "Small", "description": "Fragrant purple blooms that attract pollinators and calm the senses. Great for patios."},
    ],
    "shop": {
        "title": "All Plants",
        "empty_state": "No plants match your filters. Try adjusting your selection.",
        "filter_label": "Filter by Category",
        "categories": ["Indoor", "Outdoor", "Succulents", "Tropical", "Low Light"],
    },
    "about": {
        "headline": "Rooted in a love for nature",
        "hero_image": "https://images.unsplash.com/photo-1466781783364-36c955e42a7f?w=1200&h=600&fit=crop",
        "body": (
            "GreenLeaf started in a tiny Brooklyn apartment with three rescued succulents "
            "and a dream: make it easy for anyone to bring nature indoors. Today we ship "
            "over 200 plant varieties across the US, partnering with sustainable growers "
            "who share our values."
        ),
        "team_image": "https://images.unsplash.com/photo-1504384308090-c894fdcc538d?w=800&h=500&fit=crop",
        "values": [
            {"title": "Sustainability First", "description": "Every plant is ethically sourced from certified growers."},
            {"title": "Expert Care Guides", "description": "We include a personalized care card with every order."},
            {"title": "Happiness Guarantee", "description": "If your plant doesn't thrive in 30 days, we replace it free."},
        ],
    },
    "cart": {
        "title": "Your Cart",
        "empty_state": "Your cart is empty. Time to go plant shopping!",
        "checkout_button": "Proceed to Checkout",
        "continue_shopping": "Continue Shopping",
    },
    "product_detail": {
        "add_to_cart": "Add to Cart",
        "in_stock": "In Stock",
        "out_of_stock": "Out of Stock",
        "care_level_label": "Care Level",
        "light_label": "Light Needs",
        "water_label": "Watering",
        "size_label": "Size",
    },
    "navigation": {
        "logo_text": "GreenLeaf",
        "links": [
            {"label": "Shop", "href": "/shop"},
            {"label": "About", "href": "/about"},
            {"label": "Cart", "href": "/cart"},
        ],
    },
    "footer": {
        "tagline": "Bringing nature home, one plant at a time.",
        "newsletter_heading": "Join the GreenLeaf family",
        "newsletter_placeholder": "Enter your email",
        "newsletter_button": "Subscribe",
        "copyright": "\u00a9 2026 GreenLeaf. All rights reserved.",
        "links": [
            {"label": "Privacy Policy", "href": "/privacy"},
            {"label": "Terms of Service", "href": "/terms"},
            {"label": "Contact Us", "href": "/contact"},
        ],
    },
}
# ── END STUB ─────────────────────────────────────────────────────────


class ContentAgent(BaseAgent):
    """
    Generates project content with SSE streaming.
    Leverages existing context_worker infrastructure.
    """
    
    @property
    def name(self) -> str:
        return "content_agent"
    
    @property
    def description(self) -> str:
        return "Generates business content using web research and SSE"
    
    @property
    def version(self) -> str:
        return "1.0.0"
    
    @property
    def agent_type(self) -> AgentType:
        return AgentType.SHALLOW_REACT
    
    @property
    def timeout_seconds(self) -> int:
        return 300  # 5 minutes for web research
    
    @property
    def preferred_llm(self) -> LLMConfig:
        return {"llm_type": "openai", "model_name": "gpt-4o-mini"}
    
    @property
    def fallback_llms(self) -> list[LLMConfig]:
        return [{"llm_type": "openai", "model_name": "gpt-4o"}]
    
    async def execute(self, context: AgentContext) -> Dict[str, Any]:
        """
        Generate business content.

        Currently returns hardcoded GreenLeaf content for frontend agent testing.
        TODO: Replace stub with real LLM content generation.
        """
        logger.info(f"📝 [content_agent] ── STARTED (STUB) ── session={context.session_id}")

        result = {
            "content": _STUB_CONTENT,
            "data": _STUB_CONTENT,  # alias used by extract_content_data()
            "status": "ok",
        }

        logger.info("📝 [content_agent] ── COMPLETED (STUB) ── returning hardcoded content")
        return result
    
    async def validate_input(self, context: AgentContext) -> None:
        logger.info(f"📝 [content_agent] Validating input")
    
    async def on_cancel(self) -> None:
        logger.info("📝 [content_agent] Cancelled")
