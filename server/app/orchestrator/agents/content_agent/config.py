"""
Content Agent Configuration
===========================

Configuration constants and settings for content generation.
"""

# ══════════════════════════════════════════════════════════════════════
# Model Configuration
# ══════════════════════════════════════════════════════════════════════

# Primary model for content generation (Claude Sonnet 4.5 for premium quality)
CONTENT_MODEL = "claude-sonnet-4-5-20250929"

# Alternative models for fallback (if needed)
CONTENT_MODEL_FALLBACK = "gpt-4o"

# Request timeout (60 seconds - content generation needs more time)
CONTENT_TIMEOUT = 60

# Max tokens for content generation
CONTENT_MAX_TOKENS = 8000


# ══════════════════════════════════════════════════════════════════════
# Retry Configuration
# ══════════════════════════════════════════════════════════════════════

# Maximum retry attempts on validation failure
MAX_RETRIES = 2

# Maximum retry attempts on JSON parse failure
MAX_JSON_RETRIES = 1


# ══════════════════════════════════════════════════════════════════════
# Validation Configuration
# ══════════════════════════════════════════════════════════════════════

# Placeholders that indicate incomplete content (must be specific to avoid false positives)
FORBIDDEN_PLACEHOLDERS = [
    "[insert",
    "lorem ipsum",
    "coming soon",
    "tbd",
    "to be determined",
    "placeholder text",
    "placeholder here",
    "add placeholder",
    "{{your",
    "{{business",
    "[your",
    "[business",
]

# Generic headlines that should be avoided
GENERIC_HEADLINES = [
    "welcome to",
    "coming soon",
    "under construction",
    "page not found",
    "error",
]

# Minimum character thresholds for content quality
MIN_HERO_HEADLINE_LENGTH = 10
MIN_SECTION_HEADING_LENGTH = 5
MIN_PRODUCT_DESCRIPTION_LENGTH = 30
MIN_BLOG_EXCERPT_LENGTH = 50


# ══════════════════════════════════════════════════════════════════════
# Fallback Configuration
# ══════════════════════════════════════════════════════════════════════

# Whether to use fallback on LLM failure
USE_FALLBACK_ON_FAILURE = True

# Maximum execution time before switching to fallback (seconds)
FALLBACK_TIMEOUT_THRESHOLD = 35

# ══════════════════════════════════════════════════════════════════════
# Content Volume Guidelines (for prompt context)
# ══════════════════════════════════════════════════════════════════════

CONTENT_VOLUME = {
    "simple_site": {"pages": (3, 5), "total_words": 1500},
    "standard_site": {"pages": (5, 12), "total_words": (3000, 5000)},
    "complex_site": {"pages": (10, 100), "total_words": (5000, 8000)},
    "product_description": {"words": (50, 80)},
    "blog_post": {"words": (300, 600)},
    "testimonial": {"sentences": (1, 3), "count": (3, 6)},
}
