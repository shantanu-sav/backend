"""
Shared helpers for extracting intent and routing from pipeline state.

Used by any agent that needs to read the intent_agent's output.
"""

from __future__ import annotations

from typing import Any, Dict


def extract_intent_and_routing(state: dict) -> tuple[dict, dict]:
    """
    Extract intent and routing from upstream agent output or state metadata.

    Handles both the new wrapped format (v2.1):
        { success, session_id, duration_ms, intent_output: {...}, routing: {...} }
    and the legacy flat format where the intent dict is stored directly.

    Args:
        state: dict containing at least "agent_outputs" and/or "metadata" keys.

    Returns:
        (intent_dict, routing_dict)
    """
    raw = state.get("agent_outputs", {}).get("intent_agent", {})

    if raw:
        # New wrapped format: has 'intent_output' key
        if "intent_output" in raw:
            intent = raw.get("intent_output", {})
            routing = raw.get("routing", {})
            return intent, routing
        # Legacy flat format: the dict IS the intent
        return raw, {}

    # Fallback: maybe stored in metadata
    meta_intent = state.get("metadata", {}).get("intent", {})
    if isinstance(meta_intent, dict) and "intent_output" in meta_intent:
        return meta_intent.get("intent_output", {}), meta_intent.get("routing", {})
    return meta_intent, state.get("metadata", {}).get("routing", {})
