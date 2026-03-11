"""
Base Pipeline Abstract Class
=============================

Defines the interface and template for all pipeline implementations.

Design Pattern: Template Method Pattern
- Subclasses define concrete pipeline logic
- Base class provides common interface and utilities

Example::

    class MyCustomPipeline(BasePipeline):
        def __init__(self):
            super().__init__(
                name="my_custom",
                description="My custom pipeline",
                estimated_time="5-10 min",
                estimated_cost=0.15
            )
        
        def can_handle(self, intent: dict) -> bool:
            return intent.get("type") == "custom"
        
        def build_config(self, context: dict) -> PipelineConfig:
            return PipelineConfig(
                pipeline_id=context.get("pipeline_id", "custom"),
                steps=[
                    PipelineStep(agent_names=["intent"]),
                    PipelineStep(agent_names=["frontend"])
                ]
            )
"""

from abc import ABC, abstractmethod
from typing import Dict, Optional, List, Literal
from app.orchestrator.schemas.pipeline.models import PipelineConfig


class BasePipeline(ABC):
    """
    Abstract base class for all pipeline implementations.
    
    Attributes:
        name: Unique pipeline identifier (e.g., "website_full", "feature_add")
        description: Human-readable description of what the pipeline does
        estimated_time: Estimated execution time (e.g., "10-15 min")
        estimated_cost: Estimated API cost in USD (e.g., 0.25)
        tags: Optional metadata tags for categorization
    """
    
    def __init__(
        self,
        name: str,
        description: str,
        estimated_time: str,
        estimated_cost: float,
        tags: Optional[List[str]] = None
    ):
        """
        Initialize base pipeline.
        
        Args:
            name: Unique identifier for the pipeline
            description: Clear description of pipeline purpose
            estimated_time: Time estimate (e.g., "5-10 min")
            estimated_cost: Cost estimate in USD
            tags: Optional list of tags (e.g., ["website", "full-stack"])
        """
        self.name = name
        self.description = description
        self.estimated_time = estimated_time
        self.estimated_cost = estimated_cost
        self.tags = tags or []
    
    @abstractmethod
    def can_handle(self, intent: dict) -> bool:
        """
        Determine if this pipeline can handle the given intent.
        
        Args:
            intent: Intent classification output from IntentAgent
                   Contains fields like: type, complexity, tech_stack, etc.
        
        Returns:
            True if this pipeline is suitable for the intent
        
        Example::
        
            def can_handle(self, intent: dict) -> bool:
                # Match full website builds with medium/high complexity
                return (
                    intent.get("type") == "full_website" and
                    intent.get("complexity") in ["medium", "high"]
                )
        """
        pass
    
    @abstractmethod
    def build_config(self, context: dict) -> PipelineConfig:
        """
        Build the pipeline configuration for this specific run.
        
        Args:
            context: Execution context containing:
                - pipeline_id: Unique run identifier
                - intent: Intent classification results
                - user_prompt: Original user request
                - project_id: Project identifier
                - any other pipeline-specific context
        
        Returns:
            PipelineConfig with all steps and routing configured
        
        Example::
        
            def build_config(self, context: dict) -> PipelineConfig:
                return PipelineConfig(
                    pipeline_id=context["pipeline_id"],
                    steps=[
                        PipelineStep(agent_names=["intent"]),
                        PipelineStep(agent_names=["architecture", "seo"], parallel=True),
                        PipelineStep(agent_names=["frontend", "backend"], parallel=True)
                    ]
                )
        """
        pass
    
    def get_routing_functions(self) -> Optional[Dict[str, callable]]:
        """
        Get conditional routing functions for this pipeline.
        
        Returns:
            Dictionary mapping node names to routing functions, or None if
            this pipeline uses simple sequential execution.
        
        Example::
        
            def get_routing_functions(self) -> Dict[str, callable]:
                from .routing.conditions import route_by_plan, route_precode_fanout
                
                return {
                    "intent": route_by_plan,  # Router after intent
                    "route_precode": route_precode_fanout  # Fan-out router
                }
        """
        return None
    
    def get_metadata(self) -> dict:
        """
        Get pipeline metadata for display/selection.
        
        Returns:
            Dictionary with pipeline information
        """
        return {
            "name": self.name,
            "description": self.description,
            "estimated_time": self.estimated_time,
            "estimated_cost": self.estimated_cost,
            "tags": self.tags
        }
    
    def validate_context(self, context: dict) -> tuple[bool, Optional[str]]:
        """
        Validate that context has required fields for this pipeline.
        
        Args:
            context: Execution context to validate
        
        Returns:
            Tuple of (is_valid, error_message)
            
        Example::
        
            def validate_context(self, context: dict) -> tuple[bool, Optional[str]]:
                if "pipeline_id" not in context:
                    return False, "Missing pipeline_id in context"
                if "intent" not in context:
                    return False, "Missing intent in context"
                return True, None
        """
        # Base validation - pipeline_id required
        if "pipeline_id" not in context:
            return False, "Missing required field: pipeline_id"
        
        return True, None
    
    def __repr__(self) -> str:
        return f"<{self.__class__.__name__}(name='{self.name}')>"
