"""
Landing Page Pipeline
=====================

Simple landing page creation pipeline.

This pipeline handles single-page website creation, optimized for:
- Marketing landing pages
- Portfolio pages
- Simple informational sites
- Quick website launches

Flow::

    Intent → Research → Architecture ─┬─> SEO
                                      └─> Content
                     
    Sync → Frontend → Deploy

Routing:
- Pre-code fan-out for design, SEO, content (parallel)
- Frontend only (no backend needed)
- Direct to deployment

Use Cases:
- Single-page websites
- Marketing campaigns
- Personal portfolios
- Event pages
"""

from typing import Dict, Optional
from app.orchestrator.pipelines.base import BasePipeline
from app.orchestrator.schemas.pipeline.models import PipelineConfig, PipelineStep


class LandingPagePipeline(BasePipeline):
    """
    Simplified pipeline for single-page websites.
    
    Optimized for speed and cost by skipping backend development,
    testing, and audit phases.
    """
    
    def __init__(self):
        super().__init__(
            name="landing_page",
            description="Simple landing page with frontend only (design, seo, content, deploy)",
            estimated_time="5-10 min",
            estimated_cost=0.12,
            tags=["landing", "frontend-only", "simple"]
        )
    
    def can_handle(self, intent: dict) -> bool:
        """
        Check if this pipeline can handle the given intent.
        
        TODO: Implement matching logic once IntentAgent is ready.
        
        This method will be called by PipelineRegistry.select_for_intent()
        to automatically select the appropriate pipeline based on user's
        classified intent.
        
        Expected matching criteria (to be implemented):
        - Landing page keywords (intent.type contains "landing" or "simple")
        - Single-page projects (intent.type contains "single" or "one-page")
        - Low complexity without backend (complexity="low" and needs_backend=False)
        - Frontend-only projects (execution_plan.needs_backend = False)
        
        Args:
            intent: Intent classification output from IntentAgent
                   Expected structure:
                   {
                       "type": str,              # e.g., "landing_page", "simple_page"
                       "complexity": str,        # e.g., "low", "simple"
                       "execution_plan": {
                           "type": str,          # e.g., "simple_build"
                           "needs_seo": bool,
                           "needs_content": bool,
                           "needs_backend": bool,  # Should be False for landing page
                           ...
                       }
                   }
        
        Returns:
            True if this pipeline can handle the intent, False otherwise
        
        Example (future implementation):
            intent = {"type": "landing_page", "complexity": "low"}
            if self.can_handle(intent):  # Returns True
                # This pipeline will be selected
        """
        # TODO: Implement matching logic when IntentAgent is ready
        # For now, return False to prevent auto-selection
        pass
        return False
    
    def build_config(self, context: dict) -> PipelineConfig:
        """
        Build simplified pipeline configuration.
        
        Creates a streamlined pipeline with:
        - Parallel pre-code phase (design, seo, content)
        - Frontend development only
        - Direct deployment
        
        Args:
            context: Execution context with pipeline_id, intent, etc.
        
        Returns:
            PipelineConfig with landing page steps
        """
        pipeline_id = context.get("pipeline_id", "landing_page")
        
        return PipelineConfig(
            name=pipeline_id,
            steps=[
                # Phase 1: Intent classification
                PipelineStep(agents=["intent"]),
                
                # Phase 2: Research (runs before architecture)
                PipelineStep(agents=["research_agent"]),
                
                # Phase 2: Pre-code parallel (architecture, seo, content)
                # Handled by routing function (route_precode_fanout)
                
                # Phase 3: Frontend only
                PipelineStep(agents=["frontend"]),
                
                # Phase 4: Direct deployment
                PipelineStep(agents=["deploy"])
            ]
        )
    
    def get_routing_functions(self) -> Optional[Dict[str, callable]]:
        """
        Get routing functions for this pipeline.
        
        Returns:
            Dictionary with routing for pre-code fan-out
        """
        from app.orchestrator.pipelines.routing.conditions import (
            route_after_research,
            route_precode_fanout,
        )
        
        return {
            "research_agent": route_after_research,
            "route_precode": route_precode_fanout,
        }
    
    def validate_context(self, context: dict) -> tuple[bool, Optional[str]]:
        """
        Validate context for this pipeline.
        
        Args:
            context: Execution context
        
        Returns:
            (is_valid, error_message)
        """
        # Base validation
        is_valid, error = super().validate_context(context)
        if not is_valid:
            return is_valid, error
        
        return True, None
    
    def get_metadata(self) -> dict:
        """
        Get enhanced metadata for this pipeline.
        
        Returns:
            Metadata with phase breakdown
        """
        metadata = super().get_metadata()
        
        # Add phase information
        metadata["phases"] = [
            {
                "name": "Intent Classification",
                "agents": ["intent"],
                "parallel": False
            },
            {
                "name": "Research",
                "agents": ["research_agent"],
                "parallel": False
            },
            {
                "name": "Pre-Code Preparation",
                "agents": ["architecture", "seo", "content"],
                "parallel": False
            },
            {
                "name": "Frontend Development",
                "agents": ["frontend"],
                "parallel": False
            },
            {
                "name": "Deployment",
                "agents": ["deploy"],
                "parallel": False
            }
        ]
        
        metadata["features"] = [
            "SEO optimized",
            "Fast deployment",
            "No backend required",
            "Cost-effective"
        ]
        
        return metadata
