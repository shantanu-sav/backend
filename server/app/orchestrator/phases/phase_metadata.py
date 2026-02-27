"""
Phase Metadata
===============

Tracks execution metadata for orchestrator phases.
"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, Optional


@dataclass
class PhaseMetadata:
    """
    Metadata for a phase execution.
    
    Tracks timing, status, and execution details for a single phase.
    
    Attributes:
        phase: Phase name
        status: Execution status (pending, running, completed, failed)
        started_at: When phase execution started
        completed_at: When phase execution completed
        duration_ms: Execution duration in milliseconds
        agent_name: Name of the agent that executed this phase
        error: Error message if phase failed
        output_keys: Keys of outputs produced by this phase
        metadata: Additional phase-specific metadata
    """
    
    phase: str
    status: str = "pending"
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    duration_ms: Optional[int] = None
    agent_name: Optional[str] = None
    error: Optional[str] = None
    output_keys: list = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)
    
    def start(self, agent_name: str) -> None:
        """Mark phase as started."""
        self.status = "running"
        self.agent_name = agent_name
        self.started_at = datetime.utcnow()
    
    def complete(self, output_keys: list = None) -> None:
        """Mark phase as completed."""
        self.status = "completed"
        self.completed_at = datetime.utcnow()
        if self.started_at:
            delta = self.completed_at - self.started_at
            self.duration_ms = int(delta.total_seconds() * 1000)
        if output_keys:
            self.output_keys = output_keys
    
    def fail(self, error: str) -> None:
        """Mark phase as failed."""
        self.status = "failed"
        self.error = error
        self.completed_at = datetime.utcnow()
        if self.started_at:
            delta = self.completed_at - self.started_at
            self.duration_ms = int(delta.total_seconds() * 1000)
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for serialization."""
        return {
            "phase": self.phase,
            "status": self.status,
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "duration_ms": self.duration_ms,
            "agent_name": self.agent_name,
            "error": self.error,
            "output_keys": self.output_keys,
            "metadata": self.metadata,
        }
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "PhaseMetadata":
        """Create from dictionary."""
        started_at = None
        if data.get("started_at"):
            started_at = datetime.fromisoformat(data["started_at"])
        
        completed_at = None
        if data.get("completed_at"):
            completed_at = datetime.fromisoformat(data["completed_at"])
        
        return cls(
            phase=data["phase"],
            status=data.get("status", "pending"),
            started_at=started_at,
            completed_at=completed_at,
            duration_ms=data.get("duration_ms"),
            agent_name=data.get("agent_name"),
            error=data.get("error"),
            output_keys=data.get("output_keys", []),
            metadata=data.get("metadata", {}),
        )
