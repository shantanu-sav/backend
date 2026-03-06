"""
Redis Key Builders for Orchestrator Context
=============================================

Centralizes all Redis key patterns for orchestrator context storage.
Keeps keys consistent across service, cache warming, and invalidation.

Key layout::

    orch:ctx:{project_uid}           # Redis Hash — all phases for a project
      ├─ intent     → '{"classification": "landing_page", ...}'
      ├─ design     → '{"layout": "hero-features-cta", ...}'
      ├─ content    → '{"headline": "...", "copy": [...]}'
      ├─ frontend   → '{"files": [...], "framework": "react"}'
      └─ ...

    orch:ctx:meta:{project_uid}      # Redis Hash — phase metadata
      ├─ intent     → '{"agent_name": "intent_agent", "status": "completed", ...}'
      └─ ...
"""

# Redis key prefix for orchestrator context data
CTX_PREFIX = "orch:ctx"

# Redis key prefix for phase metadata
CTX_META_PREFIX = "orch:ctx:meta"

# TTL in seconds — matches session TTL (2 hours)
CTX_TTL_SECONDS = 7200

# TTL for metadata — slightly longer to allow post-pipeline queries
CTX_META_TTL_SECONDS = 14400  # 4 hours


def project_hash_key(project_uid: str) -> str:
    """
    Redis Hash key holding ALL phase contexts for a project.

    Each field in the hash is a phase name, value is JSON-encoded context.

    Args:
        project_uid: Unique project identifier.

    Returns:
        Redis key string, e.g. ``orch:ctx:proj_abc123``
    """
    if not project_uid:
        raise ValueError("project_uid cannot be empty for Redis key generation")
    return f"{CTX_PREFIX}:{project_uid}"


def meta_hash_key(project_uid: str) -> str:
    """
    Redis Hash key holding phase metadata (timing, status, agent_name).

    Args:
        project_uid: Unique project identifier.

    Returns:
        Redis key string, e.g. ``orch:ctx:meta:proj_abc123``
    """
    if not project_uid:
        raise ValueError("project_uid cannot be empty for Redis meta key generation")
    return f"{CTX_META_PREFIX}:{project_uid}"
