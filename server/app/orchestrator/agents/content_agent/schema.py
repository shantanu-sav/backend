"""
Content Agent Schemas
=====================

Pydantic models for ContentOutput structure.
"""

from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class HeroCopy(BaseModel):
    """Hero section copy for a page."""
    headline: str = Field(description="Primary headline. 5-12 words. Must be specific to this business.")
    subheadline: Optional[str] = Field(default=None, description="Supporting text below the headline. 1-2 sentences.")
    cta_primary: Optional[str] = Field(default=None, description="Primary CTA button text. 2-4 words, action-oriented.")
    cta_secondary: Optional[str] = Field(default=None, description="Secondary CTA text if applicable.")


class SectionCopy(BaseModel):
    """Copy for a page section."""
    section_id: str = Field(description="Section identifier. E.g. 'featured-products', 'testimonials'")
    heading: str = Field(description="Section heading. 3-8 words.")
    subheading: Optional[str] = Field(default=None, description="Optional subheading. 1 sentence.")
    body: Optional[str] = Field(default=None, description="Section body copy. Markdown allowed.")
    items: Optional[List[Dict[str, Any]]] = Field(default=None, description="Structured items for lists/cards.")


class PageContent(BaseModel):
    """Complete content for a single page."""
    page: str = Field(description="Page slug. E.g. 'home', 'about', 'shop'")
    page_title: str = Field(description="Browser tab title. E.g. 'Bloom & Bark — Rare Indoor Plants'")
    hero: Optional[HeroCopy] = Field(default=None, description="Hero section copy.")
    sections: List[SectionCopy] = Field(default_factory=list, description="Content for each section.")


class ProductContent(BaseModel):
    """Content for a single product/service listing."""
    name: str = Field(description="Product name. E.g. 'Monstera Deliciosa'")
    slug: str = Field(description="URL-friendly slug. E.g. 'monstera-deliciosa'")
    short_description: str = Field(description="1-2 sentence teaser for cards. 15-30 words.")
    long_description: str = Field(description="Full description for product page. 50-120 words.")
    price: float = Field(description="Price in USD.")
    category: str = Field(description="Product category. E.g. 'tropical', 'rare'")
    features: List[str] = Field(description="3-5 key features/specs as bullet points.")
    care_notes: Optional[str] = Field(default=None, description="Additional care/usage notes.")


class BlogPostContent(BaseModel):
    """Content for a seed blog post."""
    title: str = Field(description="Post title. E.g. 'The Beginner's Guide to Indoor Plants'")
    slug: str = Field(description="URL slug. E.g. 'beginners-guide-indoor-plants'")
    excerpt: str = Field(description="1-2 sentence preview. 20-40 words.")
    body: str = Field(description="Full post content. 300-600 words. Markdown format.")
    category: str = Field(description="Post category. E.g. 'guides', 'plant care'")
    read_time_minutes: int = Field(description="Estimated reading time.")


class TestimonialContent(BaseModel):
    """A synthetic but realistic testimonial."""
    quote: str = Field(description="Testimonial text. 1-3 sentences. Must reference specific experience.")
    author_name: str = Field(description="Author name. E.g. 'Sarah M.'")
    author_role: Optional[str] = Field(default=None, description="Author context. E.g. 'Plant parent since 2023'")
    rating: Optional[int] = Field(default=None, description="Star rating 1-5.")


class NavigationContent(BaseModel):
    """Navigation labels."""
    primary_links: List[Dict[str, str]] = Field(description="Main nav links. [{'label': 'Shop', 'path': '/shop'}]")
    cta_button: Optional[Dict[str, str]] = Field(default=None, description="Optional header CTA button.")
    footer_groups: List[Dict[str, Any]] = Field(default_factory=list, description="Footer link groups.")


class GlobalCopy(BaseModel):
    """Site-wide microcopy and global text elements."""
    footer_tagline: str = Field(description="Footer tagline. E.g. 'Rare plants. Real care. Delivered.'")
    newsletter_heading: str = Field(description="Newsletter section heading.")
    newsletter_subtext: str = Field(description="Newsletter description.")
    newsletter_button: str = Field(description="Newsletter submit button text.")
    newsletter_placeholder: str = Field(description="Email input placeholder.")
    empty_cart_message: str = Field(description="Empty cart state message.")
    empty_cart_cta: str = Field(description="Empty cart CTA button text.")
    four_oh_four_heading: str = Field(description="404 page headline.")
    four_oh_four_message: str = Field(description="404 page body text.")
    four_oh_four_cta: str = Field(description="404 page CTA button text.")
    copyright: str = Field(description="Copyright text. E.g. '© 2026 Business Name. All rights reserved.'")
    loading_text: Optional[str] = Field(default="Loading...", description="Loading indicator text.")
    success_messages: Optional[Dict[str, str]] = Field(default_factory=dict, description="Success messages by action.")
    error_messages: Optional[Dict[str, str]] = Field(default_factory=dict, description="Error messages by type.")


class ContentOutput(BaseModel):
    """Complete content output from the Content Agent."""
    pages: List[PageContent] = Field(description="Content for each page.")
    products: Optional[List[ProductContent]] = Field(default=None, description="Product/service listings.")
    blog_posts: Optional[List[BlogPostContent]] = Field(default=None, description="Seed blog posts.")
    testimonials: Optional[List[TestimonialContent]] = Field(default=None, description="Customer testimonials.")
    navigation: NavigationContent = Field(description="Navigation labels.")
    global_copy: GlobalCopy = Field(description="Site-wide microcopy.")
    faq: Optional[List[Dict[str, str]]] = Field(default=None, description="FAQ items. [{'question': '...', 'answer': '...'}]")
    team: Optional[List[Dict[str, str]]] = Field(default=None, description="Team member info if applicable.")
