"""
Phase Context Manager
======================

Manages context flow between orchestrator agent phases.

This manager provides efficient context storage, retrieval, and dependency
management for agent execution phases. It integrates with the existing
ContextHistoryService for persistence.

Usage:
    # Store phase context
    await phase_context_manager.store_phase_context(
        project_uid="proj_123",
        phase=AgentPhase.DESIGN,
        context_data={"color_scheme": "modern", "layout": "responsive"},
        agent_name="architecture_agent",
        user_id=1,
        workspace_id=1
    )
    
    # Fetch phase context
    design_context = await phase_context_manager.fetch_phase_context(
        project_uid="proj_123",
        phase=AgentPhase.DESIGN,
        user_id=1,
        workspace_id=1
    )
    
    # Fetch context with dependencies
    frontend_context = await phase_context_manager.fetch_context_with_dependencies(
        project_uid="proj_123",
        phase=AgentPhase.FRONTEND,
        user_id=1,
        workspace_id=1
    )
"""

import asyncio
import logging
from typing import Any, Dict, List, Optional

from .phase_definitions import AgentPhase
from .phase_metadata import PhaseMetadata
from ..context import context_service
# Trace-aware logger for consistent trace_id inclusion
from ..utils.trace import TraceContextLogger

logger = TraceContextLogger(__name__)


class PhaseContextManager:
    """
    Manages context storage and retrieval for orchestrator phases.
    
    Provides efficient context management with:
    - Phase-based context isolation
    - Dependency-aware context fetching
    - Integration with existing ContextHistoryService
    - Metadata tracking for phase execution
    """
    
    def __init__(self):
        """Initialize phase context manager."""
        self._context_history_service = None
        self._phase_metadata_cache: Dict[str, Dict[str, PhaseMetadata]] = {}
    
    def _get_context_history_service(self):
        """Lazy load context history service to avoid circular imports."""
        if self._context_history_service is None:
            from app.services.v1.context_history_service import context_history_service
            self._context_history_service = context_history_service
        return self._context_history_service
    
    def _get_metadata_key(self, project_uid: str) -> str:
        """Get cache key for phase metadata."""
        return f"phase_metadata_{project_uid}"
    
    async def store_phase_context(
        self,
        project_uid: str,
        phase: str,
        context_data: Dict[str, Any],
        agent_name: str,
        user_id: int,
        workspace_id: Optional[int] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> bool:
        """
        Store context data for a phase.
        
        Args:
            project_uid: Unique project identifier
            phase: Phase name (use AgentPhase enum values)
            context_data: Context data to store
            agent_name: Name of agent that produced this context
            user_id: User ID
            workspace_id: Workspace ID
            metadata: Additional metadata for this phase
            
        Returns:
            True if storage succeeded
        """
        try:
            # Delegate to dual-layer context service (Redis L1 + Postgres L2)
            success = await context_service.write_phase(
                project_uid=project_uid,
                phase=phase,
                data=context_data,
                agent_name=agent_name,
                user_id=user_id,
                workspace_id=workspace_id,
            )
            
            if success:
                # Update phase metadata
                meta_key = self._get_metadata_key(project_uid)
                if meta_key not in self._phase_metadata_cache:
                    self._phase_metadata_cache[meta_key] = {}
                
                if phase in self._phase_metadata_cache[meta_key]:
                    phase_meta = self._phase_metadata_cache[meta_key][phase]
                    phase_meta.complete(output_keys=list(context_data.keys()))
                else:
                    phase_meta = PhaseMetadata(
                        phase=phase,
                        status="completed",
                        agent_name=agent_name,
                        output_keys=list(context_data.keys()),
                        metadata=metadata or {},
                    )
                    self._phase_metadata_cache[meta_key][phase] = phase_meta
                
                logger.info(f"✅ Stored context for phase '{phase}' in project {project_uid}")
                return True
            
            return False
            
        except Exception as exc:
            logger.error(f"Failed to store phase context for {phase}: {exc}")
            return False
    
    async def fetch_phase_context(
        self,
        project_uid: str,
        phase: str,
        user_id: int,
        workspace_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Fetch context data for a specific phase.
        
        Args:
            project_uid: Unique project identifier
            phase: Phase name (use AgentPhase enum values)
            user_id: User ID
            workspace_id: Workspace ID
            
        Returns:
            Phase context data or empty dict if not found
        """
        try:
            # Delegate to dual-layer context service (Redis L1 → Postgres L2 fallback)
            
            data = await context_service.read_phase(
                project_uid=project_uid,
                phase=phase,
                user_id=user_id,
                workspace_id=workspace_id,
            )
            return data or {}
            
        except Exception as exc:
            logger.warning(f"Failed to fetch phase context for {phase}: {exc}")
            return {}
    
    async def fetch_context_with_dependencies(
        self,
        project_uid: str,
        phase: str,
        user_id: int,
        workspace_id: Optional[int] = None,
        include_current: bool = True,
    ) -> Dict[str, Dict[str, Any]]:
        """
        Fetch context for a phase and all its dependencies.
        
        This retrieves context from all upstream phases that this phase depends on,
        providing a complete context picture for agent execution.
        
        Args:
            project_uid: Unique project identifier
            phase: Phase name (use AgentPhase enum values)
            user_id: User ID
            workspace_id: Workspace ID
            include_current: Whether to include the current phase context
            
        Returns:
            Dict mapping phase names to their context data
            Example: {
                "business": {"industry": "...", ...},
                "architecture": {"layout": "...", ...},
                ...
            }
        """
        try:
            # Get dependency chain
            dependencies = AgentPhase.get_dependencies(phase)
            
            if include_current and phase not in dependencies:
                phases_to_fetch = dependencies + [phase]
            else:
                phases_to_fetch = dependencies
            
            # Fetch all phase contexts in parallel
            tasks = [
                self.fetch_phase_context(
                    project_uid=project_uid,
                    phase=p,
                    user_id=user_id,
                    workspace_id=workspace_id,
                )
                for p in phases_to_fetch
            ]
            
            results = await asyncio.gather(*tasks, return_exceptions=True)
            
            # Build context dict
            context = {}
            for phase_name, result in zip(phases_to_fetch, results):
                if isinstance(result, Exception):
                    logger.warning(f"Failed to fetch context for phase {phase_name}: {result}")
                    context[phase_name] = {}
                else:
                    context[phase_name] = result
            
            logger.info(f"Fetched context for phase '{phase}' with {len(dependencies)} dependencies")
            return context
            
        except Exception as exc:
            logger.error(f"Failed to fetch context with dependencies: {exc}")
            return {}
    
    async def get_all_phase_contexts(
        self,
        project_uid: str,
        user_id: int,
        workspace_id: Optional[int] = None,
    ) -> Dict[str, Dict[str, Any]]:
        """
        Fetch all phase contexts for a project.
        
        Args:
            project_uid: Unique project identifier
            user_id: User ID
            workspace_id: Workspace ID
            
        Returns:
            Dict mapping all phase names to their context data
        """
        try:
            # Delegate to dual-layer context service (Redis L1 → Postgres L2 fallback)
            full_context = await context_service.read_all(
                project_uid=project_uid,
                user_id=user_id,
                workspace_id=workspace_id,
            )
            return full_context or {}
            
        except Exception as exc:
            logger.error(f"Failed to fetch all phase contexts: {exc}")
            return {}
    
    def get_phase_metadata(
        self,
        project_uid: str,
        phase: Optional[str] = None,
    ) -> Optional[PhaseMetadata] | Dict[str, PhaseMetadata]:
        """
        Get metadata for a specific phase or all phases.
        
        Args:
            project_uid: Unique project identifier
            phase: Phase name (optional, returns all if not specified)
            
        Returns:
            PhaseMetadata for specific phase, or dict of all phase metadata
        """
        meta_key = self._get_metadata_key(project_uid)
        
        if meta_key not in self._phase_metadata_cache:
            return None if phase else {}
        
        if phase:
            return self._phase_metadata_cache[meta_key].get(phase)
        
        return self._phase_metadata_cache[meta_key]
    
    def mark_phase_started(
        self,
        project_uid: str,
        phase: str,
        agent_name: str,
    ) -> PhaseMetadata:
        """
        Mark a phase as started.
        
        Args:
            project_uid: Unique project identifier
            phase: Phase name
            agent_name: Name of agent executing this phase
            
        Returns:
            PhaseMetadata instance for tracking
        """
        meta_key = self._get_metadata_key(project_uid)
        
        if meta_key not in self._phase_metadata_cache:
            self._phase_metadata_cache[meta_key] = {}
        
        phase_meta = PhaseMetadata(phase=phase)
        phase_meta.start(agent_name)
        
        self._phase_metadata_cache[meta_key][phase] = phase_meta
        return phase_meta
    
    def clear_project_metadata(self, project_uid: str) -> None:
        """
        Clear cached metadata for a project.
        
        Args:
            project_uid: Unique project identifier
        """
        meta_key = self._get_metadata_key(project_uid)
        if meta_key in self._phase_metadata_cache:
            del self._phase_metadata_cache[meta_key]
            logger.info(f"Cleared phase metadata cache for project {project_uid}")


# Singleton instance
phase_context_manager = PhaseContextManager()
