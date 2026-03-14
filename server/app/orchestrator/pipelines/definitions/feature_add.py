"""
Feature Add Pipeline
====================

Add new features to existing projects.

This pipeline handles feature additions and enhancements to
existing codebases:
- New functionality
- API integrations
- UI enhancements
- Database additions

Flow::

    Intent → Research → Integration → Architecture
                       → Frontend ─┬─> FE Code
                                   └─> BE Code (optional)
                       → Review → Testing → Deploy

Routing:
- Integration first to understand existing codebase
- Design based on requirements
- Code generation (frontend always, backend conditional)
- Testing and deployment

Use Cases:
- Add new features to existing app
- Integrate third-party APIs
- Extend functionality
- Enhance existing UI
"""

from typing import Dict, Optional
from app.orchestrator.pipelines.base import BasePipeline
from app.orchestrator.schemas.pipeline.models import PipelineConfig, PipelineStep


class FeatureAddPipeline(BasePipeline):
    """
    Pipeline for adding features to existing projects.
    
    Starts with integration analysis to understand existing codebase,
    then proceeds with design and development.
    """
    
    def __init__(self):
        super().__init__(
            name="feature_add",
            description="Add new features to existing project (integration, design, code, test, deploy)",
            estimated_time="10-15 min",
            estimated_cost=0.22,
            tags=["feature", "enhancement", "integration"]
        )
    
    def can_handle(self, intent: dict) -> bool:
        """
        Check if this pipeline can handle the given intent.
        
        TODO: Implement matching logic once IntentAgent is ready.
        
        This method will be called by PipelineRegistry.select_for_intent()
        to automatically select the appropriate pipeline based on user's
        classified intent.
        
        Expected matching criteria (to be implemented):
        - Feature addition keywords (intent.type contains "feature" or "add")
        - Enhancement requests (intent.type contains "enhance" or "extend")
        - Integration tasks (intent.type contains "integrat" or "connect")
        - Explicit feature plan (execution_plan.type contains "feature" or "add")
        
        Args:
            intent: Intent classification output from IntentAgent
                   Expected structure:
                   {
                       "type": str,              # e.g., "add_feature", "enhance"
                       "complexity": str,        # e.g., "medium"
                       "execution_plan": {
                           "type": str,          # e.g., "feature_add"
                           "needs_integration": bool,
                           "needs_backend": bool,
                           ...
                       }
                   }
        
        Returns:
            True if this pipeline can handle the intent, False otherwise
        
        Example (future implementation):
            intent = {"type": "add_feature", "execution_plan": {"type": "feature_add"}}
            if self.can_handle(intent):  # Returns True
                # This pipeline will be selected
        """
        # TODO: Implement matching logic when IntentAgent is ready
        # For now, return False to prevent auto-selection
        pass
        return False
    
    def build_config(self, context: dict) -> PipelineConfig:
        """
        Build pipeline configuration for feature addition.
        
        Creates a pipeline with:
        - Integration analysis first
        - Design for new feature
        - Code generation (frontend + optional backend)
        - Review and testing
        - Deployment
        
        Args:
            context: Execution context with pipeline_id, intent, etc.
        
        Returns:
            PipelineConfig with feature addition steps
        """
        pipeline_id = context.get("pipeline_id", "feature_add")
        
        return PipelineConfig(
            name=pipeline_id,
            steps=[
                # Phase 1: Intent classification
                PipelineStep(agents=["intent"]),
                
                # Phase 2: Research (runs before architecture)
                PipelineStep(agents=["research_agent"]),
                
                # Phase 2: Integration analysis
                PipelineStep(agents=["integration"]),
                
                # Phase 3: Architecture
                PipelineStep(agents=["architecture"]),
                
                # Phase 4: Code generation (frontend + backend)
                # Handled by routing function
                
                # Phase 5: Review
                PipelineStep(agents=["review"]),
                
                # Phase 6: Testing
                # (Would be hooked up to actual testing framework)
                
                # Phase 7: Deployment
                PipelineStep(agents=["deploy"])
            ]
        )
    
    def get_routing_functions(self) -> Optional[Dict[str, callable]]:
        """
        Get routing functions for this pipeline.
        
        Returns:
            Dictionary with routing for code generation
        """
        from app.orchestrator.pipelines.routing.conditions import (
            route_codegen_fanout,
            route_after_codegen,
        )
        
        return {
            "route_codegen": route_codegen_fanout,
            "codegen_complete": route_after_codegen,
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
        
        # Feature addition should have existing project context
        if "project_uid" not in context:
            return False, "Feature addition requires existing project_uid"
        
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
                "name": "Integration Analysis",
                "agents": ["integration"],
                "parallel": False,
                "description": "Analyze existing codebase"
            },
            {
                "name": "Feature Architecture",
                "agents": ["architecture"],
                "parallel": False
            },
            {
                "name": "Code Generation",
                "agents": ["frontend", "backend"],
                "parallel": False,
                "conditional": True
            },
            {
                "name": "Quality Assurance",
                "agents": ["review"],
                "parallel": False
            },
            {
                "name": "Deployment",
                "agents": ["deploy"],
                "parallel": False
            }
        ]
        
        metadata["requirements"] = [
            "Existing project required",
            "Project UID must be provided"
        ]
        
        return metadata
