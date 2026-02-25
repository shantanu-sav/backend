"""
Pipeline Management System
==========================

Centralized registry and management for orchestrator pipelines.

This module provides:
- Pipeline registry (singleton pattern)
- Base pipeline interface
- Pipeline selection logic
- Pre-defined pipeline templates

Usage::

    from app.orchestrator.pipelines import PipelineRegistry
    
    # Get a pipeline
    pipeline = PipelineRegistry.get("website_full")
    
    # Auto-select pipeline based on intent
    pipeline = PipelineRegistry.select_for_intent(intent_data)
    
    # List all available pipelines
    all_pipelines = PipelineRegistry.list_all()
"""

from .registry import PipelineRegistry
from .base import BasePipeline

__all__ = [
    "PipelineRegistry",
    "BasePipeline",
]
