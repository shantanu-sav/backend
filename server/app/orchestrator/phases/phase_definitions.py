"""
Agent Phase Definitions
=======================

Defines the orchestrator agent execution phases and their relationships.

Each phase represents a stage in the orchestrator pipeline where agents
execute and produce context for downstream phases.
"""

from enum import Enum
from typing import List, Optional


class AgentPhase(str, Enum):
    """
    Orchestrator agent execution phases.
    
    These phases map to agent execution stages in the orchestrator pipeline.
    Each phase can produce context that flows to subsequent phases.
    
    Phases are organized in a typical execution order:
    1. INTENT - User intent classification
    2. BUSINESS - Business context gathering
    3. DESIGN - UI/UX design planning
    4. CONTENT - Content generation
    5. SEO - SEO optimization
    6. INTEGRATION - Third-party integrations
    7. DATABASE - Database schema design
    8. FRONTEND - Frontend code generation
    9. BACKEND - Backend code generation
    10. TESTING - Code testing and validation
    11. DEPLOYMENT - Deployment preparation
    12. REVIEW - Final review and audit
    """
    
    # Pre-code phases
    INTENT = "intent"
    BUSINESS = "business"
    DESIGN = "architecture"
    CONTENT = "content"
    SEO = "seo"
    INTEGRATION = "integration"
    DATABASE = "database"
    
    # Code generation phases
    FRONTEND = "frontend"
    BACKEND = "backend"
    
    # Post-code phases
    TESTING = "testing"
    DEPLOYMENT = "deployment"
    REVIEW = "review"
    
    @classmethod
    def get_all_phases(cls) -> List[str]:
        """Get all phase values as a list."""
        return [phase.value for phase in cls]
    
    @classmethod
    def get_precode_phases(cls) -> List[str]:
        """Get phases that execute before code generation."""
        return [
            cls.INTENT.value,
            cls.BUSINESS.value,
            cls.DESIGN.value,
            cls.CONTENT.value,
            cls.SEO.value,
            cls.INTEGRATION.value,
            cls.DATABASE.value,
        ]
    
    @classmethod
    def get_code_phases(cls) -> List[str]:
        """Get code generation phases."""
        return [
            cls.FRONTEND.value,
            cls.BACKEND.value,
        ]
    
    @classmethod
    def get_postcode_phases(cls) -> List[str]:
        """Get phases that execute after code generation."""
        return [
            cls.TESTING.value,
            cls.DEPLOYMENT.value,
            cls.REVIEW.value,
        ]
    
    @classmethod
    def get_dependencies(cls, phase: str) -> List[str]:
        """
        Get upstream phases that this phase depends on.
        
        This can be extended to define phase dependencies for context flow.
        
        Args:
            phase: The phase to get dependencies for
            
        Returns:
            List of upstream phase names this phase depends on
        """
        dependencies = {
            cls.INTENT.value: [],
            cls.BUSINESS.value: [cls.INTENT.value],
            cls.DESIGN.value: [cls.BUSINESS.value],
            cls.CONTENT.value: [cls.BUSINESS.value, cls.DESIGN.value],
            cls.SEO.value: [cls.BUSINESS.value, cls.CONTENT.value],
            cls.INTEGRATION.value: [cls.BUSINESS.value],
            cls.DATABASE.value: [cls.BUSINESS.value, cls.INTEGRATION.value],
            cls.FRONTEND.value: [cls.DESIGN.value, cls.CONTENT.value],
            cls.BACKEND.value: [cls.DATABASE.value, cls.INTEGRATION.value],
            cls.TESTING.value: [cls.FRONTEND.value, cls.BACKEND.value],
            cls.DEPLOYMENT.value: [cls.TESTING.value],
            cls.REVIEW.value: [cls.DEPLOYMENT.value],
        }
        return dependencies.get(phase, [])
