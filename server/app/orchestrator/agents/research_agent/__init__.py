"""
research_agent/__init__.py
==========================
Exports ResearchAgent for registration with the orchestrator.
"""

from .research_agent import ResearchAgent
from .schema import ResearchOutput, ResearchSource

__all__ = [
    "ResearchAgent",
    "ResearchOutput",
    "ResearchSource",
]
