"""
Content Agent Utilities
=======================

Helper functions for content validation and fallback generation.
"""

import json
from typing import Any, Dict, List

from .config import FORBIDDEN_PLACEHOLDERS, GENERIC_HEADLINES


# ══════════════════════════════════════════════════════════════════════
# Validation Functions
# ══════════════════════════════════════════════════════════════════════

def validate_content_output(output: Dict[str, Any], intent: Dict[str, Any]) -> tuple[bool, List[str]]:
    """
    Validate ContentOutput for quality and completeness.
    
    Args:
        output: The generated content output dictionary
        intent: Intent agent output with business context
        
    Returns:
        (is_valid, errors) - is_valid is True if all checks pass, errors list contains issues
    """
    errors = []
    business_name = intent.get("business_name", "")
    
    # Check for placeholder text in VALUES only (not field names)
    def extract_string_values(obj, values=None):
        """Recursively extract all string values from a dict/list."""
        if values is None:
            values = []
        if isinstance(obj, dict):
            for v in obj.values():
                extract_string_values(v, values)
        elif isinstance(obj, list):
            for item in obj:
                extract_string_values(item, values)
        elif isinstance(obj, str):
            values.append(obj.lower())
        return values
    
    all_values = extract_string_values(output)
    values_text = " ".join(all_values)
    
    for pattern in FORBIDDEN_PLACEHOLDERS:
        if pattern in values_text:
            errors.append(f"Placeholder text detected: '{pattern}'")
    
    # Check business name presence
    if business_name and business_name.lower() not in values_text:
        errors.append(f"Business name '{business_name}' not found in content")
    
    # Check for generic headlines
    pages = output.get("pages", [])
    for page in pages:
        hero = page.get("hero")
        if hero:
            headline = hero.get("headline", "").lower()
            if any(headline.startswith(g) for g in GENERIC_HEADLINES):
                errors.append(f"Generic headline detected: {hero.get('headline')}")
    
    # Check testimonial specificity
    testimonials = output.get("testimonials", [])
    for test in testimonials:
        quote = test.get("quote", "")
        if len(quote) < 20:
            errors.append(f"Testimonial too short: '{quote}'")
        generic_phrases = ["great service", "highly recommend", "best ever", "amazing"]
        if any(g in quote.lower() for g in generic_phrases) and len(quote) < 50:
            errors.append(f"Generic testimonial: '{quote}'")
    
    # Check 404 personality
    global_copy = output.get("global_copy", {})
    four_oh_four = global_copy.get("four_oh_four_heading", "").lower()
    if "page not found" in four_oh_four or "404" in four_oh_four:
        errors.append("404 page lacks personality")
    
    return len(errors) == 0, errors


# ══════════════════════════════════════════════════════════════════════
# Fallback Generation
# ══════════════════════════════════════════════════════════════════════

def generate_content_fallback(intent: Dict[str, Any], blueprint: Dict[str, Any]) -> Dict[str, Any]:
    """
    Generate basic fallback content when LLM generation fails.
    
    Deliberately poor quality to make failures obvious. Used as last resort.
    
    Args:
        intent: Intent agent output with business context
        blueprint: Architecture agent blueprint
        
    Returns:
        Minimal ContentOutput dictionary
    """
    business_name = intent.get("business_name", "Your Business")
    business_description = intent.get("business_description", "A great business")
    pages = blueprint.get("content_requirements", {}).get("pages", ["home"])
    
    fallback = {
        "pages": [
            {
                "page": page,
                "page_title": f"{business_name} — {page.title()}",
                "hero": {
                    "headline": f"Welcome to {business_name}",
                    "subheadline": business_description,
                    "cta_primary": "Learn More",
                    "cta_secondary": None
                } if page == "home" else None,
                "sections": [
                    {
                        "section_id": "main-content",
                        "heading": f"{page.title()} Content",
                        "subheading": None,
                        "body": f"Content for the {page} page.",
                        "items": None
                    }
                ]
            }
            for page in pages
        ],
        "products": [],
        "blog_posts": [],
        "testimonials": [],
        "navigation": {
            "primary_links": [{"label": page.title(), "path": f"/{page}"} for page in pages],
            "cta_button": None,
            "footer_groups": []
        },
        "global_copy": {
            "footer_tagline": f"{business_name} — {business_description}",
            "newsletter_heading": "Subscribe",
            "newsletter_subtext": "Get updates",
            "newsletter_button": "Subscribe",
            "newsletter_placeholder": "your@email.com",
            "empty_cart_message": "Your cart is empty",
            "empty_cart_cta": "Shop Now",
            "four_oh_four_heading": "Page Not Found",
            "four_oh_four_message": "The page you're looking for doesn't exist.",
            "four_oh_four_cta": "Go Home",
            "copyright": f"© 2026 {business_name}. All rights reserved.",
            "loading_text": "Loading...",
            "success_messages": {},
            "error_messages": {}
        },
        "faq": [],
        "team": None
    }
    
    return fallback


# ══════════════════════════════════════════════════════════════════════
# Output Transformation (fix common LLM output issues)
# ══════════════════════════════════════════════════════════════════════

def transform_content_output(raw_output: Dict[str, Any]) -> Dict[str, Any]:
    """
    Transform raw LLM output to match expected schema structure.
    
    Fixes common issues:
    - pages as dict → list
    - navigation.primary_links nested under "main" → flat list
    - testimonials "author" → "author_name"
    - global_copy field name mismatches
    
    Args:
        raw_output: Raw JSON output from LLM
        
    Returns:
        Transformed output matching schema
    """
    output = raw_output.copy()
    
    # Fix pages: convert dict to list if needed
    pages = output.get("pages", [])
    if isinstance(pages, dict):
        # Convert {home: {...}, about: {...}} to [{page: "home", ...}, {page: "about", ...}]
        pages_list = []
        for page_slug, page_data in pages.items():
            if isinstance(page_data, dict):
                page_obj = {"page": page_slug, **page_data}
                # Ensure page_title exists
                if "page_title" not in page_obj:
                    page_obj["page_title"] = f"{page_slug.title()} Page"
                pages_list.append(page_obj)
        output["pages"] = pages_list
        pages = output["pages"]
    
    # Fix hero sections: ensure valid structure or set to None
    if isinstance(pages, list):
        for page in pages:
            if isinstance(page, dict):
                hero = page.get("hero")
                if hero is not None and isinstance(hero, dict):
                    # Ensure headline exists (required field)
                    if not hero.get("headline"):
                        page["hero"] = None  # Invalid hero, remove it
                    # Note: cta_primary and subheadline are now optional in schema
    
    # Fix navigation.primary_links: extract from nested structure if needed
    navigation = output.get("navigation", {})
    if isinstance(navigation, dict):
        primary_links = navigation.get("primary_links", [])
        # If primary_links is nested under "main" key
        if isinstance(primary_links, dict) and "main" in primary_links:
            navigation["primary_links"] = primary_links["main"]
        # If entire navigation has "main" instead of "primary_links"
        elif "main" in navigation and "primary_links" not in navigation:
            navigation["primary_links"] = navigation.pop("main")
        output["navigation"] = navigation
    
    # Fix testimonials: rename "author" to "author_name"
    testimonials = output.get("testimonials", [])
    if isinstance(testimonials, list):
        for testimonial in testimonials:
            if isinstance(testimonial, dict):
                # Rename "author" to "author_name" if needed
                if "author" in testimonial and "author_name" not in testimonial:
                    testimonial["author_name"] = testimonial.pop("author")
                # Extract author_name from "author_title" if present (e.g., "John, CEO")
                if "author_title" in testimonial and "author_name" not in testimonial:
                    author_title = testimonial.pop("author_title")
                    # Try to split "Name, Title" format
                    if ", " in author_title:
                        parts = author_title.split(", ", 1)
                        testimonial["author_name"] = parts[0]
                        testimonial["author_role"] = parts[1] if len(parts) > 1 else None
                    else:
                        testimonial["author_name"] = author_title
        output["testimonials"] = testimonials
    
    # Fix global_copy: map common alternative field names
    global_copy = output.get("global_copy", {})
    if isinstance(global_copy, dict):
        # Common field name mappings
        field_mappings = {
            "site_title": None,  # Drop this, not in schema
            "site_description": None,  # Drop this, not in schema
            "tagline": "footer_tagline",
            "404_heading": "four_oh_four_heading",
            "404_message": "four_oh_four_message",
            "404_cta": "four_oh_four_cta",
            "not_found_heading": "four_oh_four_heading",
            "not_found_message": "four_oh_four_message",
            "not_found_cta": "four_oh_four_cta",
            "newsletter_cta": "newsletter_button",
            "newsletter_email_placeholder": "newsletter_placeholder",
        }
        
        for old_key, new_key in field_mappings.items():
            if old_key in global_copy:
                if new_key:
                    global_copy[new_key] = global_copy.pop(old_key)
                else:
                    global_copy.pop(old_key)  # Drop unmapped fields
        
        # Ensure required fields have defaults
        defaults = {
            "footer_tagline": "Quality service you can trust.",
            "newsletter_heading": "Stay Updated",
            "newsletter_subtext": "Subscribe to our newsletter.",
            "newsletter_button": "Subscribe",
            "newsletter_placeholder": "Enter your email",
            "empty_cart_message": "Your cart is empty",
            "empty_cart_cta": "Browse Products",
            "four_oh_four_heading": "Page Not Found",
            "four_oh_four_message": "The page you're looking for doesn't exist.",
            "four_oh_four_cta": "Go Home",
            "copyright": "© 2026 All rights reserved.",
            "loading_text": "Loading...",
            "success_messages": {},
            "error_messages": {},
        }
        
        for field, default_value in defaults.items():
            if field not in global_copy:
                global_copy[field] = default_value
        
        output["global_copy"] = global_copy
    
    # Ensure navigation has required structure
    if "navigation" not in output or not isinstance(output.get("navigation"), dict):
        output["navigation"] = {
            "primary_links": [],
            "cta_button": None,
            "footer_groups": [],
        }
    else:
        nav = output["navigation"]
        if "cta_button" not in nav:
            nav["cta_button"] = None
        if "footer_groups" not in nav:
            nav["footer_groups"] = []
    
    # Fix products: generate missing fields
    products = output.get("products", [])
    if isinstance(products, list):
        for product in products:
            if isinstance(product, dict):
                # Remove unexpected 'id' field
                if "id" in product:
                    product.pop("id")
                
                # Generate slug from name if missing
                if "slug" not in product and "name" in product:
                    name = product["name"]
                    # Convert to lowercase, replace spaces/special chars with hyphens
                    import re
                    slug = re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-')
                    product["slug"] = slug
                elif "slug" not in product:
                    product["slug"] = "product"  # Fallback
                
                # Provide default features list if missing
                if "features" not in product:
                    # Try to extract from description or provide empty list
                    product["features"] = []
        
        output["products"] = products
    
    # Fix sections: ensure heading is not None
    pages = output.get("pages", [])
    if isinstance(pages, list):
        for page in pages:
            if isinstance(page, dict):
                sections = page.get("sections", [])
                if isinstance(sections, list):
                    # Filter out sections with None heading
                    valid_sections = [
                        section for section in sections
                        if isinstance(section, dict) and section.get("heading") is not None
                    ]
                    page["sections"] = valid_sections
    
    return output


# ══════════════════════════════════════════════════════════════════════
# Content Quality Helpers
# ══════════════════════════════════════════════════════════════════════

def check_content_length(content: str, min_length: int) -> bool:
    """Check if content meets minimum length requirement."""
    return len(content.strip()) >= min_length


def detect_placeholders(text: str) -> List[str]:
    """Detect any placeholder patterns in text."""
    detected = []
    text_lower = text.lower()
    for placeholder in FORBIDDEN_PLACEHOLDERS:
        if placeholder in text_lower:
            detected.append(placeholder)
    return detected


def is_generic_headline(headline: str) -> bool:
    """Check if headline uses generic patterns."""
    headline_lower = headline.lower().strip()
    return any(headline_lower.startswith(generic) for generic in GENERIC_HEADLINES)
