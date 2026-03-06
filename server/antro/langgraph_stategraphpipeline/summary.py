"""TODO 1.8 — Summary Generator.

Lightweight Haiku calls to compress conversation history and state
into token-efficient summaries for ContextEnvelopes.

All calls: Haiku model, <1s latency, ~$0.001 cost each.
Runs on API server (no worker allocation needed).
"""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger("savannah.orchestrator.summary")


# System prompts for each summary type
_REQUIREMENTS_PROMPT = """\
You are a requirements extraction assistant. Given a conversation between a user \
and an AI business planner, extract a concise summary of all stated requirements, \
preferences, and decisions. Focus on: business type, target audience, pages needed, \
features requested, design preferences, and any technical requirements.

Output a structured paragraph (not bullets). Stay under 500 words."""

_FEEDBACK_PROMPT = """\
You are a feedback integration assistant. Given an existing requirements summary \
and new user feedback from a review checkpoint, produce an updated summary that \
incorporates the feedback. Mark what changed. Stay under 500 words."""

_SITE_STATE_PROMPT = """\
You are a technical summarizer. Given the outputs of a website build pipeline, \
produce a concise summary of what was built: pages, features, integrations, \
design system, and any known issues. This summary will be used as context for \
future modification requests. Stay under 400 words."""

_ROLLING_PROMPT = """\
You are a conversation summarizer. Given an existing summary and recent messages, \
produce an updated summary that incorporates the new information. Preserve all \
requirements and decisions from the existing summary. Add any new information. \
Drop redundant details. Stay under 500 words."""


class SummaryGenerator:
    """Generates compressed summaries for ContextEnvelope assembly.

    The LLM client is injected — in production this calls Haiku via
    the Anthropic API. In tests, a mock can be provided.

    Usage::

        gen = SummaryGenerator(llm_client)
        summary = await gen.generate_requirements_summary(messages)
    """

    def __init__(self, llm_client: Any = None):
        """
        Args:
            llm_client: Callable with signature
                ``async (system: str, user: str, model: str) -> str``
                Will be the LLMClient wrapper from Phase 6.
        """
        self._llm = llm_client

    async def _call(self, system_prompt: str, user_content: str) -> str:
        """Make a Haiku call. Returns the response text."""
        if self._llm is None:
            logger.warning("SummaryGenerator: no LLM client, returning truncated input")
            # Fallback: just truncate the input (useful for testing without LLM)
            return user_content[:1000]

        return await self._llm(
            system=system_prompt,
            user=user_content,
            model="claude-haiku-4-5-20251001",
        )

    async def generate_requirements_summary(self, messages: list[dict[str, str]]) -> str:
        """Generate a requirements summary at plan approval time.

        Called once when the user approves the build plan.
        Input: full conversation history from discussion phase.
        """
        conversation = _format_messages(messages)
        return await self._call(_REQUIREMENTS_PROMPT, conversation)

    async def generate_feedback_summary(self, existing_summary: str, feedback: str) -> str:
        """Update summary after HITL feedback round.

        Called each time user provides feedback at a checkpoint.
        """
        content = (
            f"EXISTING SUMMARY:\n{existing_summary}\n\n"
            f"NEW USER FEEDBACK:\n{feedback}"
        )
        return await self._call(_FEEDBACK_PROMPT, content)

    async def generate_site_state_summary(self, agent_outputs: dict[str, dict]) -> str:
        """Summarize what was built — used as context for future updates.

        Called after a successful build completes.
        """
        parts = []
        for agent_name, output in agent_outputs.items():
            if output and not output.get("_degraded"):
                # Include agent name and a compact representation of its data
                data_str = str(output.get("data", output))[:500]
                parts.append(f"[{agent_name}] {data_str}")
        content = "\n\n".join(parts) if parts else "No agent outputs available."
        return await self._call(_SITE_STATE_PROMPT, content)

    async def generate_rolling_summary(
        self, existing_summary: str, recent_messages: list[dict[str, str]]
    ) -> str:
        """Update rolling summary with recent messages.

        Called every ~10 messages during long conversations.
        """
        conversation = _format_messages(recent_messages)
        content = (
            f"EXISTING SUMMARY:\n{existing_summary}\n\n"
            f"RECENT MESSAGES:\n{conversation}"
        )
        return await self._call(_ROLLING_PROMPT, content)


def _format_messages(messages: list[dict[str, str]]) -> str:
    """Format messages list into a readable conversation string."""
    lines = []
    for msg in messages:
        role = msg.get("role", "unknown").upper()
        content = msg.get("content", "")
        lines.append(f"{role}: {content}")
    return "\n\n".join(lines)
