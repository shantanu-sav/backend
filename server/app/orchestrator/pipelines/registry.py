"""
Pipeline Registry
=================

Singleton registry for managing all available pipelines.

Design Pattern: Singleton + Registry Pattern
- Single global registry instance
- Thread-safe registration and lookup
- Auto-registration via __init_subclass__ hook

Example::

    # Register a pipeline
    PipelineRegistry.register(MyCustomPipeline())
    
    # Get a specific pipeline
    pipeline = PipelineRegistry.get("website_full")
    
    # Select best pipeline for intent
    pipeline = PipelineRegistry.select_for_intent(intent_data)
    
    # List all pipelines
    all_pipelines = PipelineRegistry.list_all()
"""

import threading
from typing import Dict, List, Optional
from .base import BasePipeline
from ..utils.trace import TraceContextLogger

logger = TraceContextLogger(__name__)


class PipelineRegistry:
    """
    Thread-safe singleton registry for pipeline management.
    
    This class maintains the global registry of all available pipelines
    and provides methods for registration, lookup, and selection.
    """
    
    # Class-level storage
    _pipelines: Dict[str, BasePipeline] = {}
    _lock = threading.Lock()
    _initialized = False
    
    @classmethod
    def register(cls, pipeline: BasePipeline) -> None:
        """
        Register a pipeline in the global registry.
        
        Args:
            pipeline: Pipeline instance to register
        
        Raises:
            ValueError: If pipeline name is already registered
            TypeError: If pipeline is not a BasePipeline instance
        
        Example::
        
            pipeline = WebsiteFullPipeline()
            PipelineRegistry.register(pipeline)
        """
        if not isinstance(pipeline, BasePipeline):
            raise TypeError(
                f"Pipeline must be instance of BasePipeline, "
                f"got {type(pipeline).__name__}"
            )
        
        with cls._lock:
            if pipeline.name in cls._pipelines:
                raise ValueError(
                    f"Pipeline '{pipeline.name}' is already registered"
                )
            
            cls._pipelines[pipeline.name] = pipeline
    
    @classmethod
    def get(cls, name: str) -> Optional[BasePipeline]:
        """
        Get a pipeline by name.
        
        Args:
            name: Pipeline name to look up
        
        Returns:
            Pipeline instance or None if not found
        
        Example::
        
            pipeline = PipelineRegistry.get("website_full")
            if pipeline:
                config = pipeline.build_config(context)
        """
        return cls._pipelines.get(name)
    
    @classmethod
    def list_all(cls) -> List[BasePipeline]:
        """
        Get list of all registered pipelines.
        
        Returns:
            List of all pipeline instances
        
        Example::
        
            for pipeline in PipelineRegistry.list_all():
                print(f"{pipeline.name}: {pipeline.description}")
        """
        return list(cls._pipelines.values())
    
    @classmethod
    def list_metadata(cls) -> List[dict]:
        """
        Get metadata for all registered pipelines.
        
        Returns:
            List of pipeline metadata dictionaries
        
        Example::
        
            metadata = PipelineRegistry.list_metadata()
            # [{"name": "website_full", "description": "...", ...}, ...]
        """
        return [p.get_metadata() for p in cls._pipelines.values()]
    
    @classmethod
    def select_for_intent(
        cls,
        intent: dict,
        fallback: str = "website_full"
    ) -> Optional[BasePipeline]:
        """
        Automatically select the best pipeline for given intent.
        
        Args:
            intent: Intent classification output from IntentAgent
            fallback: Pipeline name to use if no match found
        
        Returns:
            Selected pipeline instance, or fallback pipeline,
            or None if fallback not found
        
        Selection Strategy:
            1. Try each pipeline's can_handle() method
            2. Return first pipeline that can handle the intent
            3. If none match, return fallback pipeline
        
        Example::
        
            intent = {"type": "full_website", "complexity": "high"}
            pipeline = PipelineRegistry.select_for_intent(intent)
            config = pipeline.build_config(context)
        """
        # Try to find a pipeline that can handle this intent
        for pipeline in cls._pipelines.values():
            try:
                if pipeline.can_handle(intent):
                    return pipeline
            except Exception as e:
                # Log but don't fail selection due to one bad pipeline
                logger.warning(f"{pipeline.name}.can_handle() failed: {e}", exc_info=True)
                continue
        
        # Fall back to default pipeline
        return cls.get(fallback)
    
    @classmethod
    def unregister(cls, name: str) -> bool:
        """
        Remove a pipeline from the registry.
        
        Args:
            name: Pipeline name to remove
        
        Returns:
            True if pipeline was removed, False if not found
        
        Note:
            Primarily for testing purposes. Production code should
            not unregister pipelines.
        """
        with cls._lock:
            if name in cls._pipelines:
                del cls._pipelines[name]
                return True
            return False
    
    @classmethod
    def clear(cls) -> None:
        """
        Clear all registered pipelines.
        
        Warning:
            Only use this in testing! This will remove all pipelines
            from the registry.
        """
        with cls._lock:
            cls._pipelines.clear()
            cls._initialized = False
    
    @classmethod
    def initialize_defaults(cls) -> None:
        """
        Initialize registry with default pipelines.
        
        This method loads all pre-defined pipeline templates.
        Called automatically on first use, but can be called
        manually if needed.
        """
        if cls._initialized:
            return
        
        with cls._lock:
            if cls._initialized:  # Double-check after acquiring lock
                return
            
            # Import and register default pipelines
            try:
                from .definitions.website_full import WebsiteFullPipeline
                cls.register(WebsiteFullPipeline())
            except ImportError:
                # Pipelines not yet defined - that's ok
                pass
            
            try:
                from .definitions.website_edit import WebsiteEditPipeline
                cls.register(WebsiteEditPipeline())
            except ImportError:
                pass
            
            try:
                from .definitions.landing_page import LandingPagePipeline
                cls.register(LandingPagePipeline())
            except ImportError:
                pass
            
            try:
                from .definitions.feature_add import FeatureAddPipeline
                cls.register(FeatureAddPipeline())
            except ImportError:
                pass
            
            try:
                from .definitions.chatbot import ChatbotPipeline
                cls.register(ChatbotPipeline())
            except ImportError:
                pass
            
            cls._initialized = True
    
    @classmethod
    def is_initialized(cls) -> bool:
        """Check if registry has been initialized with defaults."""
        return cls._initialized


# Auto-initialize on module import
PipelineRegistry.initialize_defaults()
