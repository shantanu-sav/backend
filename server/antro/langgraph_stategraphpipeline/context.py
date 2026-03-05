"""TODO 1.7 — Context Assembler.

Builds a ContextEnvelope for each agent from PipelineState.
This is the ONLY bridge between the orchestrator's state and the agents.
Agents never see raw conversation history or unstructured data.

Assembly rules depend on:
- Session mode: fresh_build | conversational_update | hitl_rerun
- Agent tier:
    Tier 1 (Intent, SEO)           → lightweight context, minimal upstream
    Tier 2 (Design, Content, DB)   → full plan + relevant upstream
    Tier 3 (Frontend, Backend)     → everything: plan + all upstream outputs
- Conversation length:
    Short (≤3 msgs)  → skip summary, use raw messages
    Medium (4-15)    → summary + last 5 messages
    Long (15+)       → rolling summary only
"""

from __future__ import annotations

import logging
from typing import Any

from savannah.models.envelope import ContextEnvelope, RepairContext
from savannah.models.state import AGENT_DEPENDENCIES, AGENT_OUTPUT_CHANNELS, SessionMode

logger = logging.getLogger("savannah.orchestrator.context")

# ---------------------------------------------------------------------------
# Tier classification
# ---------------------------------------------------------------------------

_TIER_1_AGENTS = {"intent", "seo"}
_TIER_2_AGENTS = {"architecture", "content", "database"}
_TIER_3_AGENTS = {"frontend", "backend", "integration", "testing", "repair", "deployment", "audit"}

# Token budget per tier (approximate — enforced by truncation)
_TOKEN_BUDGET = {
    1: 4_000,
    2: 8_000,
    3: 12_000,
}

# How many recent messages to include
_SHORT_CONVERSATION_THRESHOLD = 3
_MEDIUM_CONVERSATION_THRESHOLD = 15
_RECENT_MESSAGES_COUNT = 5


def _get_tier(agent_name: str) -> int:
    if agent_name in _TIER_1_AGENTS:
        return 1
    if agent_name in _TIER_2_AGENTS:
        return 2
    return 3


class ContextAssembler:
    """Builds ContextEnvelope per agent from PipelineState.

    Called by each node function before executing its agent.

    Usage::

        assembler = ContextAssembler()
        envelope = assembler.assemble("architecture", state)
        output = await architecture_agent.execute(envelope)
    """

    def assemble(self, agent_name: str, state: dict) -> ContextEnvelope:
        """Build a ContextEnvelope for the given agent.

        Args:
            agent_name: Which agent needs context
            state: Current PipelineState dict

        Returns:
            ContextEnvelope with all relevant context for this agent
        """
        tier = _get_tier(agent_name)
        mode = state.get("session_mode", SessionMode.FRESH_BUILD)

        # 1. Session summary and recent messages
        session_summary, recent_messages = self._resolve_conversation_context(state, tier)

        # 2. Build plan
        build_plan = state.get("build_plan", {})

        # 3. User intent
        user_intent = self._resolve_user_intent(state)

        # 4. Upstream agent outputs (based on dependency graph)
        agent_inputs = self._gather_upstream_outputs(agent_name, state)

        # 5. Mode-specific fields
        change_request = None
        affected_files = None
        hitl_feedback = None
        repair_context = None

        if mode == SessionMode.CONVERSATIONAL_UPDATE:
            change_request = state.get("change_request")
            affected_files = state.get("affected_files")

        if mode == SessionMode.HITL_RERUN:
            hitl_state = state.get("hitl_state", {})
            history = hitl_state.get("history", [])
            if history:
                hitl_feedback = history[-1].get("feedback", "")

        if agent_name == "repair":
            repair_context = self._build_repair_context(state)

        return ContextEnvelope(
            session_summary=session_summary,
            build_plan=build_plan,
            user_intent=user_intent,
            agent_inputs=agent_inputs,
            recent_messages=recent_messages,
            change_request=change_request,
            affected_files=affected_files,
            hitl_feedback=hitl_feedback,
            repair_context=repair_context,
        )

    def _resolve_conversation_context(
        self, state: dict, tier: int
    ) -> tuple[str, list[dict[str, str]]]:
        """Determine summary + recent messages based on conversation length.

        Short (≤3 msgs):  No summary, include all messages
        Medium (4-15):    Summary + last 5 messages
        Long (15+):       Rolling summary only (no raw messages)
        """
        summary = state.get("session_summary", "")
        all_messages = state.get("recent_messages", [])
        msg_count = len(all_messages)

        if msg_count <= _SHORT_CONVERSATION_THRESHOLD:
            # Short: use raw messages, skip summary
            return "", all_messages

        if msg_count <= _MEDIUM_CONVERSATION_THRESHOLD:
            # Medium: summary + last N messages
            recent = all_messages[-_RECENT_MESSAGES_COUNT:]
            return summary, recent

        # Long: summary only, no raw messages (token budget)
        # Tier 3 agents get last 3 messages as bonus context
        if tier == 3:
            return summary, all_messages[-3:]

        return summary, []

    def _resolve_user_intent(self, state: dict) -> str:
        """Extract the user's current intent/request.

        For fresh builds: last user message or build plan description.
        For updates: the change request description.
        """
        mode = state.get("session_mode", SessionMode.FRESH_BUILD)

        if mode == SessionMode.CONVERSATIONAL_UPDATE:
            cr = state.get("change_request", {})
            return cr.get("description", cr.get("user_prompt", ""))

        # Fresh build or HITL rerun: use last user message
        messages = state.get("recent_messages", [])
        for msg in reversed(messages):
            if msg.get("role") == "user":
                return msg.get("content", "")

        # Fallback to build plan description
        plan = state.get("build_plan", {})
        business = plan.get("business", {})
        return business.get("description", "")

    def _gather_upstream_outputs(self, agent_name: str, state: dict) -> dict[str, Any]:
        """Collect outputs from upstream agents based on dependency graph.

        Only includes agents that this agent depends on.
        """
        dependencies = AGENT_DEPENDENCIES.get(agent_name, [])
        inputs: dict[str, Any] = {}

        for dep_name in dependencies:
            channel = AGENT_OUTPUT_CHANNELS.get(dep_name)
            if channel:
                output = state.get(channel, {})
                if output:  # Only include non-empty outputs
                    # Extract the data field if it's a full AgentOutput dict
                    if "data" in output and "agent_name" in output:
                        inputs[dep_name] = output["data"]
                    else:
                        inputs[dep_name] = output

        return inputs

    def _build_repair_context(self, state: dict) -> RepairContext:
        """Build RepairContext for the Repair agent from testing results."""
        testing_output = state.get("testing_output", {})
        repair_output = state.get("repair_output", {})

        # Extract test errors from testing output
        test_data = testing_output.get("data", testing_output)
        error_details = test_data.get("error_details", [])
        type_errors = test_data.get("type_errors", [])
        lint_errors = test_data.get("lint_errors", [])

        all_errors = error_details + type_errors + lint_errors

        # Categorize errors
        categories = set()
        if test_data.get("build_success") is False:
            categories.add("build_error")
        if type_errors:
            categories.add("type_error")
        if lint_errors:
            categories.add("lint_error")
        if test_data.get("runtime_healthy") is False:
            categories.add("runtime_error")

        # Check previous repair attempts
        previous_attempts = 0
        if repair_output:
            previous_attempts = 1  # We only allow 1 repair attempt

        return RepairContext(
            test_errors=all_errors,
            failed_files=test_data.get("failed_files", []),
            previous_attempts=previous_attempts,
            error_categories=list(categories),
        )


# Module-level singleton
context_assembler = ContextAssembler()
