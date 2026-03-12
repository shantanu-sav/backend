"""
Architecture Agent — Quality Scorer
=====================================

Automated 0–100 rubric across 5 dimensions (20 pts each).
Scoring is **non-blocking** — it never rejects a valid blueprint.
Results are logged for observability and quality-trend monitoring.

Dimensions:
    1. Visual Uniqueness       (20)
    2. Style Direction Quality  (20)
    3. Subtask Specificity      (20)
    4. API Contract Precision   (20)
    5. Content Brief Quality    (20)

Grading:
    A: >= 85  |  B: >= 70  |  C: >= 55  |  D: >= 40  |  F: < 40
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from app.orchestrator.schemas.agents.architecture_schemas import BlueprintOutput

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Score result
# ---------------------------------------------------------------------------

@dataclass
class QualityScore:
    """Quality scoring result."""
    visual_uniqueness: int = 0
    style_direction: int = 0
    subtask_specificity: int = 0
    api_precision: int = 0
    content_brief: int = 0

    @property
    def total(self) -> int:
        return (
            self.visual_uniqueness
            + self.style_direction
            + self.subtask_specificity
            + self.api_precision
            + self.content_brief
        )

    @property
    def grade(self) -> str:
        t = self.total
        if t >= 85:
            return "A"
        if t >= 70:
            return "B"
        if t >= 55:
            return "C"
        if t >= 40:
            return "D"
        return "F"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "visual_uniqueness": self.visual_uniqueness,
            "style_direction": self.style_direction,
            "subtask_specificity": self.subtask_specificity,
            "api_precision": self.api_precision,
            "content_brief": self.content_brief,
            "total": self.total,
            "grade": self.grade,
        }


# ---------------------------------------------------------------------------
# Generic / default detection sets
# ---------------------------------------------------------------------------

_DEFAULT_PALETTES = {
    "#3B82F6",  # Tailwind blue-500
    "#6366F1",  # Tailwind indigo-500
    "#8B5CF6",  # Tailwind violet-500
    "#3B82F6",  # default blue
}

_DEFAULT_BACKGROUNDS = {"#FFFFFF", "#FFF", "#FAFAFA"}

_GENERIC_FONT_COMBOS = {
    ("inter", "inter"),
    ("arial", "arial"),
    ("roboto", "roboto"),
    ("helvetica", "helvetica"),
}

_STYLE_KEYWORDS = [
    "spatial rhythm", "imagery", "component shape", "animation",
    "mood", "texture", "gradient", "shadow", "illustration",
    "whitespace", "organic", "rounded", "angular", "bold",
    "subtle", "playful", "warm", "cool", "earthy",
]

_UI_DETAIL_WORDS = [
    "grid", "sidebar", "hover", "carousel", "modal", "dropdown",
    "tab", "accordion", "card", "hero", "nav", "footer", "badge",
    "toast", "skeleton", "loading", "responsive", "sticky",
    "blur", "overlay", "gradient", "icon",
]


# ---------------------------------------------------------------------------
# Dimension scorers (each returns 0–20)
# ---------------------------------------------------------------------------

def _score_visual_uniqueness(bp: BlueprintOutput) -> int:
    """
    0–20: Palette not default, background not pure white, fonts not generic pair.
    """
    score = 20
    cp = bp.design_system.color_palette

    # Primary colour is a default blue/indigo?
    if cp.primary.upper() in {c.upper() for c in _DEFAULT_PALETTES}:
        score -= 6

    # Background is pure white?
    if cp.background.upper() in {c.upper() for c in _DEFAULT_BACKGROUNDS}:
        score -= 4

    # Generic font combo?
    h = bp.design_system.typography.heading_font.strip().lower()
    b = bp.design_system.typography.body_font.strip().lower()
    if (h, b) in _GENERIC_FONT_COMBOS:
        score -= 6

    # All colours the same shade? (very low effort)
    unique_colours = {
        cp.primary.upper(), cp.secondary.upper(), cp.accent.upper(), cp.background.upper()
    }
    if len(unique_colours) <= 2:
        score -= 4

    return max(0, score)


def _score_style_direction(bp: BlueprintOutput) -> int:
    """
    0–20: Contains spatial rhythm, imagery style, component shapes, mood keywords.
    """
    sd = bp.design_system.style_direction.lower()
    score = 0

    # Length bonus (longer = more detailed, up to 8 pts)
    length = len(sd)
    if length >= 200:
        score += 8
    elif length >= 100:
        score += 5
    elif length >= 50:
        score += 3

    # Keyword hits (up to 12 pts, 2 pts per unique keyword category hit)
    hits = sum(1 for kw in _STYLE_KEYWORDS if kw in sd)
    score += min(hits * 2, 12)

    return min(20, score)


def _score_subtask_specificity(bp: BlueprintOutput) -> int:
    """
    0–20: Descriptions >= 80 chars with UI-level detail words.
    """
    if not bp.subtasks:
        return 0

    total_tasks = len(bp.subtasks)
    detailed_count = 0
    ui_detail_count = 0

    for task in bp.subtasks:
        desc = task.description
        if len(desc) >= 80:
            detailed_count += 1
        desc_lower = desc.lower()
        if any(w in desc_lower for w in _UI_DETAIL_WORDS):
            ui_detail_count += 1

    # Proportion of tasks with >= 80 char descriptions (up to 10 pts)
    detail_pct = detailed_count / total_tasks if total_tasks else 0
    score = int(detail_pct * 10)

    # Proportion of tasks with UI detail words (up to 10 pts)
    ui_pct = ui_detail_count / total_tasks if total_tasks else 0
    score += int(ui_pct * 10)

    return min(20, score)


def _score_api_precision(bp: BlueprintOutput) -> int:
    """
    0–20: Response fields have names, error_responses specified.
    """
    endpoints = bp.api_contract
    if not endpoints:
        # No backend = full marks for this dimension (not applicable)
        if not bp.framework or bp.framework.backend == "none":
            return 20
        return 0

    total = len(endpoints)
    response_detailed = 0
    has_error_responses = 0

    for ep in endpoints:
        # Response field has actual field names (not just "success")
        if len(ep.response) >= 20:
            response_detailed += 1
        if ep.error_responses and len(ep.error_responses) >= 10:
            has_error_responses += 1

    # Response detail (up to 10 pts)
    resp_pct = response_detailed / total if total else 0
    score = int(resp_pct * 10)

    # Error responses coverage (up to 10 pts)
    err_pct = has_error_responses / total if total else 0
    score += int(err_pct * 10)

    return min(20, score)


def _score_content_brief(bp: BlueprintOutput) -> int:
    """
    0–20: Has tone guidance, specific seed counts, component copy list.
    """
    cr = bp.content_requirements
    score = 0

    # Has component copy list with items (4 pts)
    if cr.components_needing_copy and len(cr.components_needing_copy) >= 3:
        score += 4
    elif cr.components_needing_copy:
        score += 2

    # Has seed counts (4 pts)
    if cr.product_seed_count and cr.product_seed_count > 0:
        score += 2
    if cr.blog_post_seed_count and cr.blog_post_seed_count > 0:
        score += 2

    # Has creative direction strings (up to 8 pts, 2 each)
    if cr.product_copy_direction and len(cr.product_copy_direction) >= 20:
        score += 2
    if cr.hero_direction and len(cr.hero_direction) >= 20:
        score += 2
    if cr.about_direction and len(cr.about_direction) >= 20:
        score += 2
    if cr.cta_style and len(cr.cta_style) >= 10:
        score += 2

    # Has blog topics (4 pts)
    if cr.blog_post_topics and len(cr.blog_post_topics) >= 2:
        score += 4
    elif cr.blog_post_topics:
        score += 2

    return min(20, score)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def score_blueprint(
    blueprint: BlueprintOutput,
    intent: Optional[Dict[str, Any]] = None,
) -> QualityScore:
    """
    Score a validated blueprint across all 5 quality dimensions.

    Args:
        blueprint: A validated BlueprintOutput instance.
        intent: Optional intent dict for context-aware scoring.

    Returns:
        QualityScore dataclass with per-dimension scores, total, and grade.
    """
    result = QualityScore(
        visual_uniqueness=_score_visual_uniqueness(blueprint),
        style_direction=_score_style_direction(blueprint),
        subtask_specificity=_score_subtask_specificity(blueprint),
        api_precision=_score_api_precision(blueprint),
        content_brief=_score_content_brief(blueprint),
    )

    logger.info(
        f"Blueprint quality: {result.total}/100 (grade={result.grade}) "
        f"[visual={result.visual_uniqueness}, style={result.style_direction}, "
        f"subtask={result.subtask_specificity}, api={result.api_precision}, "
        f"content={result.content_brief}]"
    )

    return result
