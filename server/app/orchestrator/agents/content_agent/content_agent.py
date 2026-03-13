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

NOTE: Currently returns hardcoded Bloom & Bark content for frontend agent testing.
      Remove the STUB block and restore LLM generation when done testing.
"""

from typing import Any, Dict
from ..base_agent import BaseAgent, AgentContext, AgentType, LLMConfig
from ...utils.trace import TraceContextLogger

logger = TraceContextLogger(__name__)

# ── STUB: hardcoded content for frontend agent testing ───────────────
_STUB_CONTENT = {
    "pages": [
        {
            "page": "home",
            "page_title": "Bloom & Bark — Rare Indoor Plants Delivered With Care",
            "hero": {
                "headline": "Your apartment called. It needs more green.",
                "subheadline": "Rare indoor plants delivered with custom care guides. Because every leaf deserves a plan.",
                "cta_primary": "Explore the collection",
                "cta_secondary": "How it works"
            },
            "sections": [
                {
                    "section_id": "featured-products",
                    "heading": "Staff Picks",
                    "subheading": "Hand-selected favorites from our greenhouse.",
                    "body": None,
                    "items": None
                },
                {
                    "section_id": "value-props",
                    "heading": "Why Bloom & Bark",
                    "subheading": None,
                    "body": None,
                    "items": [
                        {"icon_hint": "truck", "title": "Delivered with care", "description": "Every plant ships in custom eco-packaging designed to survive the journey. Guaranteed alive on arrival."},
                        {"icon_hint": "book-open", "title": "Care guide included", "description": "Each plant comes with a personalized care card — watering schedule, light needs, and a \"what to do if\" troubleshooting section."},
                        {"icon_hint": "refresh-cw", "title": "30-day happiness guarantee", "description": "If your plant doesn't thrive in the first 30 days, we'll replace it. No questions, no guilt."}
                    ]
                },
                {
                    "section_id": "subscription-cta",
                    "heading": "Never miss a watering day",
                    "subheading": "Monthly subscription boxes curated for your space and skill level.",
                    "body": None,
                    "items": None
                },
                {
                    "section_id": "testimonials",
                    "heading": "What Plant Parents Say",
                    "subheading": None,
                    "body": None,
                    "items": None
                }
            ]
        },
        {
            "page": "about",
            "page_title": "Our Story — Bloom & Bark",
            "hero": {
                "headline": "From one monstera to a greenhouse",
                "subheadline": "How a lockdown hobby became a mission to make rare plants accessible.",
                "cta_primary": "Shop our collection",
                "cta_secondary": None
            },
            "sections": [
                {
                    "section_id": "founder-story",
                    "heading": "The origin story",
                    "subheading": None,
                    "body": "It started with a $12 Monstera from a grocery store in 2020. Within six months, I had 47 plants, a grow light addiction, and neighbors asking where I found my Philodendron Pink Princess.\n\nBloom & Bark grew out of a simple frustration: rare plants were either impossibly expensive or came with zero guidance. I wanted to build a shop where the plant came with a plan — where you didn't just buy a living thing, but got a relationship with it.\n\nToday, we work with small-batch growers across the US and Latin America. Every plant in our shop has been grown with care, inspected by hand, and packaged with enough bubble wrap to survive a hurricane. Because getting a damaged plant in the mail is the saddest kind of unboxing.",
                    "items": None
                },
                {
                    "section_id": "mission",
                    "heading": "What we believe",
                    "subheading": None,
                    "body": "Plants shouldn't be intimidating. Whether you've killed every succulent you've ever owned or you're propagating your own monstera army, there's a plant here for you. We're building a community of plant parents who share tips, celebrate new growth, and don't judge each other for talking to their ferns.",
                    "items": None
                }
            ]
        },
        {
            "page": "shop",
            "page_title": "Shop Indoor Plants — Bloom & Bark",
            "hero": None,
            "sections": [
                {
                    "section_id": "shop-header",
                    "heading": "The greenhouse",
                    "subheading": "Every plant ships with a custom care guide. Filter by light, difficulty, or just vibes.",
                    "body": None,
                    "items": None
                }
            ]
        }
    ],
    "products": [
        {
            "name": "Monstera Deliciosa",
            "slug": "monstera-deliciosa",
            "short_description": "The golden retriever of houseplants — easygoing, fast-growing, and impossible not to love.",
            "long_description": "If you're new to plants, start here. The Monstera Deliciosa is wildly forgiving, grows like it's being paid to, and those iconic split leaves make even a boring corner feel like a jungle. Give her bright indirect light and water weekly. She'll handle the rest.",
            "price": 45.00,
            "category": "tropical",
            "features": ["Bright indirect light", "Water weekly", "Pet caution: mildly toxic", "Grows up to 8ft indoors"],
            "care_notes": "Water when the top inch of soil is dry — roughly once a week. She likes bright indirect light but won't throw a fit in a shadier spot. Wipe the leaves monthly to keep them glossy."
        },
        {
            "name": "Philodendron Pink Princess",
            "slug": "philodendron-pink-princess",
            "short_description": "The diva of the plant world. High-maintenance, but those pink variegated leaves are worth it.",
            "long_description": "Let's be honest — you're buying this for the aesthetic. The Pink Princess has splashes of bubblegum pink across dark green leaves that look like living watercolor. She needs more attention than your average pothos, but every new leaf is a tiny miracle.",
            "price": 85.00,
            "category": "rare",
            "features": ["Bright indirect light (no direct sun)", "High humidity preferred", "Slow growing", "Every leaf is unique"],
            "care_notes": "Bright indirect light is non-negotiable — too little and she'll lose her pink. Keep humidity above 60% (a pebble tray works). Water when the top inch is dry. Don't move her around too much; she's a creature of habit."
        },
        {
            "name": "Snake Plant 'Laurentii'",
            "slug": "snake-plant-laurentii",
            "short_description": "The unkillable one. Thrives on neglect. Literally purifies your air while you forget about it.",
            "long_description": "If you've killed every plant you've ever owned, meet your redemption arc. The Snake Plant tolerates low light, irregular watering, and the kind of benign neglect that would end any other plant. Bonus: NASA literally studied this plant for its air-purifying abilities.",
            "price": 32.00,
            "category": "succulents",
            "features": ["Low to bright indirect light", "Water every 2-3 weeks", "Air purifying", "Pet caution: mildly toxic"],
            "care_notes": "The cardinal rule: when in doubt, don't water. Overwatering is the only way to kill this plant. Every 2-3 weeks in summer, once a month in winter. Any light from low to bright. She genuinely doesn't care."
        },
        {
            "name": "Pothos 'Golden'",
            "slug": "pothos-golden",
            "short_description": "Cascading golden vines that grow faster than your commitment to morning routines.",
            "long_description": "The Pothos is the plant that gets people hooked. It grows visibly, trails beautifully from shelves and hanging planters, and forgives pretty much everything. The Golden variety has heart-shaped leaves marbled with yellow. Put it on a high shelf and let gravity do the decorating.",
            "price": 24.00,
            "category": "tropical",
            "features": ["Low to bright indirect light", "Water when soil is dry", "Fast growing", "Easy to propagate"],
            "care_notes": "Water when the soil is dry — she'll tell you by drooping slightly (and bounces back within hours). Trim leggy vines and stick the cuttings in water to propagate. You'll have enough pothos for every room in a year."
        },
        {
            "name": "Fiddle Leaf Fig",
            "slug": "fiddle-leaf-fig",
            "short_description": "The statement piece. Dramatic, sculptural, and yes — a little temperamental.",
            "long_description": "The Fiddle Leaf Fig is the supermodel of indoor trees. Those large, violin-shaped leaves make any room look like an interior design magazine. Fair warning: she's particular about light, water, and being moved. But give her a bright corner and consistent care, and she'll reward you with architectural drama that no piece of furniture can match.",
            "price": 120.00,
            "category": "tropical",
            "features": ["Bright indirect to direct light", "Water when top 2 inches dry", "Can grow to 6ft+", "Statement piece"],
            "care_notes": "Find her a bright spot and do not move her. Seriously. Fiddle Leaf Figs hate change. Water when the top 2 inches of soil are dry — stick your finger in to check. Yellow leaves = overwatering. Brown edges = underwatering or low humidity. Rotate the pot 90° each month for even growth."
        }
    ],
    "blog_posts": [
        {
            "title": "The Beginner's No-Stress Guide to Indoor Plants",
            "slug": "beginners-guide-indoor-plants",
            "excerpt": "You don't need a green thumb. You need three things: the right plant, the right spot, and a watering reminder on your phone.",
            "body": "## You don't need a green thumb\n\nLet's kill the myth right now: there's no such thing as a \"plant person.\" There are only people who found the right plant for their space and people who accidentally put a fern in a dark bathroom.\n\nHere's what actually matters.\n\n## Start with the unkillable three\n\nIf you're new, start with one of these. They're all available in our shop:\n\n- **Pothos** — grows anywhere, trails beautifully, tells you when it's thirsty\n- **Snake Plant** — thrives on neglect, purifies air, looks architectural\n- **ZZ Plant** — tolerates low light, dry soil, and the absolute bare minimum of care\n\n## The only rule that matters\n\nOverwatering kills more houseplants than anything else. When in doubt, don't water. Most indoor plants want their soil to dry out between waterings. Stick your finger an inch into the soil — if it's damp, walk away.\n\n## Find the right spot\n\nMost plants want bright indirect light. That means near a window, but not in the direct beam of the sun. If you can read a book comfortably by natural light, your plant can probably live there.\n\n## Don't overthink it\n\nPlants are more resilient than Instagram makes them seem. Start with one. Put it in a bright spot. Water it when the soil is dry. That's it. You're a plant parent now.",
            "category": "guides",
            "read_time_minutes": 3
        },
        {
            "title": "Why Your Fiddle Leaf Fig Is Dropping Leaves (And What to Actually Do)",
            "slug": "fiddle-leaf-fig-dropping-leaves",
            "excerpt": "Spoiler: it's probably not dying. It's just being dramatic. Here's how to decode the drama.",
            "body": "## First, don't panic\n\nFiddle Leaf Figs drop leaves. It's their thing. But the reason matters — and most of the time, the fix is simpler than the internet makes it sound.\n\n## The usual suspects\n\n### You moved it\n\nFLFs hate being moved. If you recently relocated yours — even across the room — expect some protest leaf drops. Give it 2-3 weeks to acclimate. Don't compensate by changing your watering schedule.\n\n### Overwatering\n\nThe #1 killer. If the leaves are turning yellow before they drop, you're watering too often. Let the top 2 inches of soil dry completely between waterings. Use your finger, not a schedule.\n\n### Not enough light\n\nFLFs want bright light. Not \"near a window\" light — actual bright light, ideally with some direct morning sun. If your FLF is more than 5 feet from a window, it's too dark.\n\n### Drafts and temperature swings\n\nHeating vents, AC units, and drafty windows are FLF enemies. They want consistent temperatures between 60-75°F.\n\n## The fix\n\n1. Check the soil moisture before watering\n2. Move it closer to a bright window (then leave it there)\n3. Keep it away from vents and drafts\n4. Be patient — new growth takes weeks\n\nThe best thing you can do for a stressed FLF is nothing. Seriously. Stop fussing and let it adjust.",
            "category": "plant care",
            "read_time_minutes": 4
        }
    ],
    "testimonials": [
        {
            "quote": "The Monstera arrived in perfect condition with the cutest care card I've ever seen. It's been three months and she's already put out four new leaves.",
            "author_name": "Sarah M.",
            "author_role": "Plant parent since 2023",
            "rating": 5
        },
        {
            "quote": "I've killed every plant I've ever owned. The Snake Plant from Bloom & Bark has survived six months of my neglect. I think I'm finally a plant person.",
            "author_name": "James K.",
            "author_role": "Verified buyer",
            "rating": 5
        },
        {
            "quote": "The subscription box is genius. Every month I get a new plant that actually fits my apartment's light situation. The care guides are so helpful.",
            "author_name": "Priya T.",
            "author_role": "Subscriber since January",
            "rating": 4
        }
    ],
    "navigation": {
        "primary_links": [
            {"label": "Shop Plants", "path": "/shop"},
            {"label": "Our Story", "path": "/about"},
            {"label": "Plant Blog", "path": "/blog"}
        ],
        "cta_button": None,
        "footer_groups": [
            {
                "heading": "Shop",
                "links": [
                    {"label": "All Plants", "path": "/shop"},
                    {"label": "Tropical", "path": "/shop?category=tropical"},
                    {"label": "Rare Finds", "path": "/shop?category=rare"},
                    {"label": "Succulents", "path": "/shop?category=succulents"},
                    {"label": "Subscription", "path": "/subscription"}
                ]
            },
            {
                "heading": "Help",
                "links": [
                    {"label": "Shipping & Returns", "path": "/shipping"},
                    {"label": "Plant Care FAQ", "path": "/faq"},
                    {"label": "Contact Us", "path": "/contact"}
                ]
            },
            {
                "heading": "Company",
                "links": [
                    {"label": "Our Story", "path": "/about"},
                    {"label": "Blog", "path": "/blog"},
                    {"label": "Instagram", "path": "https://instagram.com"}
                ]
            }
        ]
    },
    "global_copy": {
        "footer_tagline": "Rare plants. Real care. Delivered.",
        "newsletter_heading": "Join the plant club",
        "newsletter_subtext": "Care tips, new arrivals, and 10% off your first order. No spam, just plants.",
        "newsletter_button": "Count me in",
        "newsletter_placeholder": "your@email.com",
        "empty_cart_message": "Your cart is feeling a little empty. Let's fix that.",
        "empty_cart_cta": "Browse plants",
        "four_oh_four_heading": "This page has wilted.",
        "four_oh_four_message": "Looks like this page doesn't exist anymore. It might have been repotted somewhere else.",
        "four_oh_four_cta": "Back to the greenhouse",
        "copyright": "© 2026 Bloom & Bark. All rights reserved.",
        "loading_text": "Growing your results...",
        "success_messages": {
            "checkout": "Your order is on its way! Every plant ships with a custom care guide. 🌿",
            "newsletter": "Welcome to the plant club! Check your inbox for 10% off.",
            "contact": "Message received! We'll get back to you within 24 hours."
        },
        "error_messages": {
            "generic": "Something went wrong. Please try again.",
            "form_validation": "Oops — looks like we're missing some info.",
            "out_of_stock": "This plant has found a home. Check back soon or sign up for restock alerts."
        }
    },
    "faq": [
        {"question": "How do you ship live plants?", "answer": "Every plant ships in custom eco-packaging designed to keep it upright and insulated. We include heat packs in winter and cool packs in summer. Guaranteed alive on arrival — if your plant arrives damaged, send us a photo and we'll replace it."},
        {"question": "What's included with each plant?", "answer": "Every plant comes with a custom care card that covers watering frequency, light requirements, humidity preferences, and a troubleshooting section for common issues."},
        {"question": "Can I return a plant?", "answer": "We have a 30-day happiness guarantee. If your plant doesn't thrive in the first 30 days despite following the care guide, we'll send you a replacement — no questions asked."},
        {"question": "Do you ship internationally?", "answer": "Currently we ship within the contiguous US only. Plant import regulations make international shipping tricky, but we're working on it."},
        {"question": "How does the subscription box work?", "answer": "Each month you receive a curated plant selected for your light conditions and skill level (you'll fill out a quick quiz when you subscribe). Every box includes the plant, a ceramic pot, soil, and a care guide. Cancel or pause anytime."}
    ],
    "team": None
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

        Currently returns hardcoded Bloom & Bark content for frontend agent testing.
        TODO: Replace stub with real LLM content generation.
        """
        logger.info(f"📝 [content_agent] ── STARTED (STUB) ── session={context.session_id}")

        result = {
            "content": _STUB_CONTENT,
            "data": _STUB_CONTENT,  # alias used by extract_content_data()
            "status": "ok",
        }

        logger.info("📝 [content_agent] ── COMPLETED (STUB) ── returning hardcoded Bloom & Bark content")
        return result
    
    async def validate_input(self, context: AgentContext) -> None:
        logger.info(f"📝 [content_agent] Validating input")
    
    async def on_cancel(self) -> None:
        logger.info("📝 [content_agent] Cancelled")
