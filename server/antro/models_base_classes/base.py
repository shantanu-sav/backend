"""TODO 0.3 — Agent Base Classes.

The agent type system defines 4 execution strategies:
- SinglePassAgent: 1 LLM call → structured output → done
- ShallowReActAgent: Tool loop with max 2 iterations, hard timeout
- TemplateBackedAgent: Template match first, AI fallback
- DeterministicAgent: Pure code execution, zero AI

All agents:
1. Receive a ContextEnvelope (assembled by the orchestrator)
2. Return an AgentOutput (standardized format)
3. Are wrapped as LangGraph node functions in Phase 1
4# TODO all agents will use model manager for calling LLMs.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from abc import ABC, abstractmethod
from enum import StrEnum
from typing import Any

from .envelope import ContextEnvelope
from .output import AgentError, AgentOutput, AgentStatus, TokenUsage

logger = logging.getLogger("savannah.agents")


class AgentType(StrEnum):
    """The four execution strategies."""

    SINGLE_PASS = "single_pass"
    SHALLOW_REACT = "shallow_react"
    TEMPLATE_BACKED = "template_backed"
    DETERMINISTIC = "deterministic"
    DEEPAGENT   = "deepagent"


class BaseAgent(ABC):
    """Abstract base class for all Savannah agents.

    Subclasses implement `_execute()` with their specific execution strategy.
    The public `execute()` method handles timeout, error wrapping, timing,
    and output validation.
    """

    name: str
    agent_type: AgentType
    timeout_seconds: int
    model: str | None  # None for deterministic agents

    def __init__(
        self,
        name: str,
        agent_type: AgentType,
        timeout_seconds: int = 30,
        model: str | None = None,
    ):
        self.name = name
        self.agent_type = agent_type
        self.timeout_seconds = timeout_seconds
        self.model = model

    async def execute(self, context: ContextEnvelope) -> AgentOutput:
        """Execute the agent with timeout enforcement and error handling.

        This is the public API called by LangGraph node functions.
        """
        start_ms = _now_ms()
        try:
            output = await asyncio.wait_for(
                self._execute(context),
                timeout=self.timeout_seconds,
            )
            output.duration_ms = _now_ms() - start_ms

            # Validate output
            if not self.validate_output(output):
                logger.warning(f"Agent {self.name}: output validation failed, marking as partial")
                output.status = AgentStatus.PARTIAL
                output.errors.append(
                    AgentError(
                        code="validation_error",
                        message="Output failed schema validation",
                        recoverable=True,
                    )
                )

            return output

        except asyncio.TimeoutError:
            duration = _now_ms() - start_ms
            logger.error(f"Agent {self.name}: timed out after {self.timeout_seconds}s")
            return AgentOutput.failed(
                agent_name=self.name,
                error=AgentError(
                    code="timeout",
                    message=f"Agent {self.name} timed out after {self.timeout_seconds}s",
                    recoverable=False,
                ),
                duration_ms=duration,
            )

        except Exception as exc:
            duration = _now_ms() - start_ms
            logger.exception(f"Agent {self.name}: unexpected error")
            return AgentOutput.failed(
                agent_name=self.name,
                error=AgentError(
                    code="agent_error",
                    message=str(exc),
                    recoverable=True,
                    details={"exception_type": type(exc).__name__},
                ),
                duration_ms=duration,
            )

    @abstractmethod
    async def _execute(self, context: ContextEnvelope) -> AgentOutput:
        """Implement agent-specific execution logic.

        Subclasses override this. Must return AgentOutput.
        Timeout is enforced by the parent execute() method.
        """
        ...

    def validate_output(self, output: AgentOutput) -> bool:
        """Validate agent output against expected schema.

        Override in concrete agent implementations for agent-specific validation
        (e.g. Design agent checks hex colors, Frontend agent checks file paths).
        """
        # Base validation: must have agent_name and a status
        if output.agent_name != self.name:
            return False
        if output.status == AgentStatus.SUCCESS and not output.data:
            return False
        return True

    def __repr__(self) -> str:
        return f"<{self.__class__.__name__} name={self.name!r} type={self.agent_type} model={self.model!r}>"


# ---------------------------------------------------------------------------
# SinglePassAgent — 1 LLM call → structured output → done
# ---------------------------------------------------------------------------


class SinglePassAgent(BaseAgent):
    """One LLM call with structured output parsing. No iteration, no tools.

    Used by: Intent, Design, SEO, Content, Database agents.

    Subclasses must implement:
    - `build_prompt(context)` → system + user messages
    - `parse_response(raw_response)` → agent-specific data dict
    """

    def __init__(
        self,
        name: str,
        timeout_seconds: int = 30,
        model: str = "claude-sonnet-4-5-20250929",
    ):
        super().__init__(
            name=name,
            agent_type=AgentType.SINGLE_PASS,
            timeout_seconds=timeout_seconds,
            model=model,
        )

    async def _execute(self, context: ContextEnvelope) -> AgentOutput:
        """Single LLM call execution flow."""
        # 1. Build prompt
        messages = self.build_prompt(context)

        # 2. Call LLM (LLMClient injected in Phase 6)
        raw_response, token_usage = await self._call_llm(messages)

        # 3. Parse structured output
        data = self.parse_response(raw_response)

        return AgentOutput(
            agent_name=self.name,
            status=AgentStatus.SUCCESS,
            data=data,
            token_usage=token_usage,
        )

    def build_prompt(self, context: ContextEnvelope) -> list[dict[str, str]]:
        """Build the messages array for the LLM call.

        Override in concrete agents with agent-specific system prompts.
        """
        raise NotImplementedError(f"{self.name}: must implement build_prompt()")

    def parse_response(self, raw_response: str) -> dict[str, Any]:
        """Parse the LLM response into structured data.

        Override in concrete agents for agent-specific parsing/validation.
        Default: attempt JSON parse.
        """
        try:
            return json.loads(raw_response)
        except json.JSONDecodeError:
            raise ValueError(f"Failed to parse {self.name} response as JSON")

    async def _call_llm(self, messages: list[dict[str, str]]) -> tuple[str, TokenUsage]:
        """Call the LLM. Placeholder — replaced by LLMClient in Phase 6."""
        raise NotImplementedError("LLMClient not yet initialized — implement in Phase 6")


# ---------------------------------------------------------------------------
# ShallowReActAgent — Max 2 iterations with tool use, hard timeout
# ---------------------------------------------------------------------------


class ShallowReActAgent(BaseAgent):
    """Tool-use loop with max iteration guard and sandbox integration.

    Used by: Frontend, Backend, Repair agents.

    The ReAct loop:
    1. LLM generates code + tool calls
    2. Execute tools in sandbox (write files, run build, etc.)
    3. Check results → if errors and iterations < max, loop back to step 1
    4. Return final output

    Subclasses must implement:
    - `build_prompt(context)` → initial messages
    - `get_tools()` → list of tool definitions
    - `collect_output(sandbox_state)` → agent-specific data dict
    """

    max_iterations: int

    def __init__(
        self,
        name: str,
        timeout_seconds: int = 300,  # 5 minutes
        model: str = "claude-sonnet-4-5-20250929",
        max_iterations: int = 2,
    ):
        super().__init__(
            name=name,
            agent_type=AgentType.SHALLOW_REACT,
            timeout_seconds=timeout_seconds,
            model=model,
        )
        self.max_iterations = max_iterations

    async def _execute(self, context: ContextEnvelope) -> AgentOutput:
        """ReAct loop execution flow."""
        messages = self.build_prompt(context)
        tools = self.get_tools()
        total_tokens = TokenUsage()
        files_created: list[str] = []
        files_modified: list[str] = []
        iteration_errors: list[AgentError] = []

        for iteration in range(1, self.max_iterations + 1):
            logger.info(f"Agent {self.name}: iteration {iteration}/{self.max_iterations}")

            # 1. Call LLM with tools
            response, token_usage = await self._call_llm_with_tools(messages, tools)
            total_tokens = _merge_token_usage(total_tokens, token_usage)

            # 2. Execute tool calls in sandbox
            tool_results, new_files, modified_files = await self._execute_tools(response)
            files_created.extend(new_files)
            files_modified.extend(modified_files)

            # 3. Check for errors
            errors = await self._check_results()
            if not errors:
                # Success — collect output and return
                data = self.collect_output()
                return AgentOutput(
                    agent_name=self.name,
                    status=AgentStatus.SUCCESS,
                    data=data,
                    files_created=list(set(files_created)),
                    files_modified=list(set(files_modified)),
                    token_usage=total_tokens,
                )

            # Errors found — append to messages for next iteration
            iteration_errors.extend(errors)
            messages = self._append_error_context(messages, tool_results, errors)

        # Exhausted iterations — return partial
        data = self.collect_output()
        return AgentOutput(
            agent_name=self.name,
            status=AgentStatus.PARTIAL,
            data=data,
            files_created=list(set(files_created)),
            files_modified=list(set(files_modified)),
            token_usage=total_tokens,
            errors=iteration_errors,
        )

    def build_prompt(self, context: ContextEnvelope) -> list[dict[str, str]]:
        """Build initial messages. Override in concrete agents."""
        raise NotImplementedError(f"{self.name}: must implement build_prompt()")

    def get_tools(self) -> list[dict[str, Any]]:
        """Return tool definitions for the LLM. Override in concrete agents."""
        raise NotImplementedError(f"{self.name}: must implement get_tools()")

    def collect_output(self) -> dict[str, Any]:
        """Collect final output from sandbox state. Override in concrete agents."""
        raise NotImplementedError(f"{self.name}: must implement collect_output()")

    async def _call_llm_with_tools(
        self, messages: list[dict], tools: list[dict]
    ) -> tuple[dict[str, Any], TokenUsage]:
        """Call LLM with tool use. Placeholder — replaced in Phase 6."""
        raise NotImplementedError("LLMClient not yet initialized — implement in Phase 6")

    async def _execute_tools(self, llm_response: dict) -> tuple[list[dict], list[str], list[str]]:
        """Execute tool calls in sandbox. Placeholder — replaced in Phase 6."""
        raise NotImplementedError("SandboxManager not yet initialized — implement in Phase 6")

    async def _check_results(self) -> list[AgentError]:
        """Check for build/type/lint errors. Placeholder — replaced in Phase 6."""
        raise NotImplementedError("SandboxManager not yet initialized — implement in Phase 6")

    def _append_error_context(
        self,
        messages: list[dict],
        tool_results: list[dict],
        errors: list[AgentError],
    ) -> list[dict]:
        """Append error context to messages for next iteration."""
        error_summary = "\n".join(f"- [{e.code}] {e.message}" for e in errors)
        messages.append({
            "role": "user",
            "content": f"The following errors were found. Please fix them:\n{error_summary}",
        })
        return messages


# ---------------------------------------------------------------------------
# TemplateBackedAgent — Template first, AI fallback
# ---------------------------------------------------------------------------


class TemplateBackedAgent(BaseAgent):
    """Template matching via vector similarity, AI generation as fallback.

    Used by: Integration agent.

    Flow:
    1. Match build_plan features against template library (vector similarity)
    2. If match found → apply template (no LLM cost)
    3. If no match → fall back to SinglePass-style LLM generation
    """

    def __init__(
        self,
        name: str,
        timeout_seconds: int = 180,  # 3 minutes
        model: str = "claude-sonnet-4-5-20250929",
    ):
        super().__init__(
            name=name,
            agent_type=AgentType.TEMPLATE_BACKED,
            timeout_seconds=timeout_seconds,
            model=model,
        )

    async def _execute(self, context: ContextEnvelope) -> AgentOutput:
        """Template match → apply or fallback to AI."""
        # 1. Try template match
        template = await self.match_template(context)

        if template is not None:
            # 2a. Apply template (zero LLM cost)
            data = await self.apply_template(template, context)
            return AgentOutput(
                agent_name=self.name,
                status=AgentStatus.SUCCESS,
                data=data,
                token_usage=TokenUsage(),  # Zero cost
            )

        # 2b. AI fallback
        logger.info(f"Agent {self.name}: no template match, falling back to AI")
        messages = self.build_fallback_prompt(context)
        raw_response, token_usage = await self._call_llm(messages)
        data = self.parse_response(raw_response)

        return AgentOutput(
            agent_name=self.name,
            status=AgentStatus.SUCCESS,
            data=data,
            token_usage=token_usage,
        )

    async def match_template(self, context: ContextEnvelope) -> dict[str, Any] | None:
        """Match context against template library. Override in concrete agent."""
        raise NotImplementedError(f"{self.name}: must implement match_template()")

    async def apply_template(self, template: dict[str, Any], context: ContextEnvelope) -> dict[str, Any]:
        """Apply a matched template. Override in concrete agent."""
        raise NotImplementedError(f"{self.name}: must implement apply_template()")

    def build_fallback_prompt(self, context: ContextEnvelope) -> list[dict[str, str]]:
        """Build prompt for AI fallback. Override in concrete agent."""
        raise NotImplementedError(f"{self.name}: must implement build_fallback_prompt()")

    def parse_response(self, raw_response: str) -> dict[str, Any]:
        """Parse AI fallback response. Override in concrete agent."""
        try:
            return json.loads(raw_response)
        except json.JSONDecodeError:
            raise ValueError(f"Failed to parse {self.name} AI fallback response as JSON")

    async def _call_llm(self, messages: list[dict[str, str]]) -> tuple[str, TokenUsage]:
        """Call the LLM. Placeholder — replaced by LLMClient in Phase 6."""
        raise NotImplementedError("LLMClient not yet initialized — implement in Phase 6")


# ---------------------------------------------------------------------------
# DeterministicAgent — Pure code execution, zero AI
# ---------------------------------------------------------------------------


class DeterministicAgent(BaseAgent):
    """Pure script execution. No LLM calls, no AI cost.

    Used by: Testing, Deployment, Audit agents.

    Subclasses implement `run_checks()` or `run_deployment()` etc.
    which execute shell commands, parse output, and return structured results.
    """

    def __init__(
        self,
        name: str,
        timeout_seconds: int = 120,  # 2 minutes
    ):
        super().__init__(
            name=name,
            agent_type=AgentType.DETERMINISTIC,
            timeout_seconds=timeout_seconds,
            model=None,  # No LLM
        )

    async def _execute(self, context: ContextEnvelope) -> AgentOutput:
        """Run deterministic checks/scripts."""
        data = await self.run(context)
        status = AgentStatus.SUCCESS if self.check_passed(data) else AgentStatus.FAILED

        return AgentOutput(
            agent_name=self.name,
            status=status,
            data=data,
            token_usage=TokenUsage(),  # Always zero
        )

    @abstractmethod
    async def run(self, context: ContextEnvelope) -> dict[str, Any]:
        """Execute deterministic logic. Override in concrete agent."""
        ...

    def check_passed(self, data: dict[str, Any]) -> bool:
        """Determine if the agent's checks passed. Override for agent-specific logic."""
        return True


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _now_ms() -> int:
    """Current time in milliseconds."""
    return int(time.time() * 1000)


def _merge_token_usage(a: TokenUsage, b: TokenUsage) -> TokenUsage:
    """Sum two TokenUsage objects."""
    return TokenUsage(
        input_tokens=a.input_tokens + b.input_tokens,
        output_tokens=a.output_tokens + b.output_tokens,
        cache_read_tokens=a.cache_read_tokens + b.cache_read_tokens,
        cache_write_tokens=a.cache_write_tokens + b.cache_write_tokens,
    )


def hash_output(data: dict[str, Any]) -> str:
    """Produce a stable hash of agent output for HITL diffing."""
    serialized = json.dumps(data, sort_keys=True, default=str)
    return hashlib.sha256(serialized.encode()).hexdigest()[:16]
