"""
Website Full Pipeline
======================

Complete website build pipeline with all phases.

This pipeline handles full website creation from scratch, including:
- Intent classification
- Design and architecture
- SEO optimization
- Content generation
- Frontend and backend development
- Code review
- Testing
- Security audit
- Deployment

Flow::

    Intent → Research → Architecture ─┬─> SEO
                                      ├─> Content
                                      └─> Integration
                     
    Sync → Frontend ─┬─> FE Code
                     └─> BE Code
                     
    Sync → Review → Testing → Audit → Deploy

Routing:
- Master routing after intent (route_by_plan)
- Fan-out for pre-code agents (design, seo, content, integration)
- Fan-out for code generation (frontend, backend)
- Conditional routing after testing and audit

Use Cases:
- New website from scratch
- Complex multi-page applications
- Full-stack web applications
- Projects requiring comprehensive pipeline
"""

from typing import Dict, Optional
from app.orchestrator.pipelines.base import BasePipeline
from app.orchestrator.schemas.pipeline.models import PipelineConfig, PipelineStep


class WebsiteFullPipeline(BasePipeline):
    """
    Complete website build pipeline.
    
    This is the most comprehensive pipeline, executing all agents
    in the proper sequence with parallel optimization where possible.
    """
    
    def __init__(self):
        super().__init__(
            name="website_full",
            description="Complete website build with all phases (design, code, test, deploy)",
            estimated_time="15-25 min",
            estimated_cost=0.35,
            tags=["website", "full-stack", "comprehensive"]
        )
    
    def can_handle(self, intent: dict) -> bool:
        """
        Check if this pipeline can handle the given intent.
        
        TODO: Implement matching logic once IntentAgent is ready.
        
        This method will be called by PipelineRegistry.select_for_intent()
        to automatically select the appropriate pipeline based on user's
        classified intent.
        
        Expected matching criteria (to be implemented):
        - Full website builds (intent.type contains "full" or "website")
        - New projects from scratch (intent.type = "new_project")
        - High complexity projects (intent.complexity = "high" or "complex")
        - Explicit full build plan (execution_plan.type = "full_build")
        
        Args:
            intent: Intent classification output from IntentAgent
                   Expected structure:
                   {
                       "type": str,              # e.g., "full_website", "new_project"
                       "complexity": str,        # e.g., "low", "medium", "high"
                       "execution_plan": {
                           "type": str,          # e.g., "full_build", "simple_build"
                           "needs_seo": bool,
                           "needs_content": bool,
                           "needs_backend": bool,
                           ...
                       }
                   }
        
        Returns:
            True if this pipeline can handle the intent, False otherwise
        
        Example (future implementation):
            intent = {"type": "full_website", "complexity": "high"}
            if self.can_handle(intent):  # Returns True
                # This pipeline will be selected
        """
        # TODO: Implement matching logic when IntentAgent is ready
        # For now, return False to prevent auto-selection
        pass
        return False
    
    def build_config(self, context: dict) -> PipelineConfig:
        """
        Build pipeline configuration.
        
        Creates a complex pipeline with:
        - Sequential critical path
        - Parallel pre-code phase (design, seo, content, integration)
        - Parallel code generation (frontend, backend)
        - Conditional routing after key phases
        
        Args:
            context: Execution context with pipeline_id, intent, etc.
        
        Returns:
            PipelineConfig with all steps and routing configured
        """
        pipeline_id = context.get("pipeline_id", "website_full")
        
        # Note: This is a simplified config
        # The actual routing is handled by GraphBuilder with routing functions
        # We define the graph structure here, routing logic is in conditions.py
        
        return PipelineConfig(
            name=pipeline_id,
            steps=[
                # Phase 1: Intent classification
                PipelineStep(agents=["intent"]),
                
                # Phase 2: Research (runs before architecture)
                PipelineStep(agents=["research_agent"]),
                
                # Phase 2: Pre-code parallel (architecture, seo, content, integration)
                # These run in parallel via route_precode_fanout
                # GraphBuilder will handle the fan-out using Send API
                
                # Phase 3: Code generation parallel (frontend, backend)
                # GraphBuilder will handle fan-out via route_codegen_fanout
                
                # Phase 4: Review
                PipelineStep(agents=["review"]),
                
                # Phase 5: Testing
                # (Would be hooked up to actual testing framework)
                
                # Phase 6: Audit
                PipelineStep(agents=["audit"]),
                
                # Phase 7: Deployment
                PipelineStep(agents=["deploy"])
            ]
        )
    
    def get_routing_functions(self) -> Dict[str, callable]:
        """
        Get routing functions for this pipeline.
        
        Returns:
            Dictionary mapping node names to routing functions
        """
        from app.orchestrator.pipelines.routing.conditions import (
            route_by_plan,
            route_after_research,
            route_precode_fanout,
            route_codegen_fanout,
            route_after_codegen,
            route_after_testing,
            route_after_audit,
        )
        
        return {
            "intent": route_by_plan,
            "route_precode": route_precode_fanout,
            "route_codegen": route_codegen_fanout,
            "codegen_complete": route_after_codegen,
            "testing_complete": route_after_testing,
            "audit_complete": route_after_audit,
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
        
        # This pipeline doesn't need additional validation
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
                "agents": ["architecture", "seo", "content", "integration"],
                "parallel": False
            },
            {
                "name": "Code Generation",
                "agents": ["frontend", "backend"],
                "parallel": False
            },
            {
                "name": "Quality Assurance",
                "agents": ["review", "audit"],
                "parallel": False
            },
            {
                "name": "Deployment",
                "agents": ["deploy"],
                "parallel": False
            }
        ]
        
        return metadata
