# Agent Development Guide

> **Audience:** Backend developers building new agents for the Vibe Coder orchestrator pipeline.
> **Last updated:** 2026-03-09

---

## Table of Contents

1. [Architecture Overview](#1-architecture-overview)
2. [Folder Structure](#2-folder-structure)
3. [Step-by-Step: Creating a New Agent](#3-step-by-step-creating-a-new-agent)
4. [BaseAgent API Reference](#4-baseagent-api-reference)
5. [AgentContext Reference](#5-agentcontext-reference)
6. [Context Management — Reading Upstream Data](#6-context-management--reading-upstream-data)
7. [Multi-Model Support](#7-multi-model-support)
8. [SSE Progress Events](#8-sse-progress-events)
9. [Parallel Execution & Concurrency](#9-parallel-execution--concurrency)
10. [Timeout & Cancellation](#10-timeout--cancellation)
11. [Testing Your Agent](#11-testing-your-agent)
12. [Registration & Pipeline Config](#12-registration--pipeline-config)
13. [Design Patterns & Best Practices](#13-design-patterns--best-practices)
14. [Anti-Patterns](#14-anti-patterns)
15. [Complete Example](#15-complete-example)
16. [Checklist Before Merging](#16-checklist-before-merging)

---

## 1. Architecture Overview

The orchestrator runs pipelines via **Celery workers** and exposes a streaming endpoint at `POST /orchestration/run`. Each agent implements a single `execute()` method — the orchestrator calls it directly.

```
┌──────────────────────────────────────────────────────────┐
│  POST /orchestration/run  (GenerateRequest body)         │
│  → Auto-detects: new run / reconnect / replay            │
│  → Returns SSE stream                                    │
└──────────────────┬───────────────────────────────────────┘
                   │  Celery task
                   ▼
┌──────────────────────────────────────────────────────────┐
│               Orchestrator Engine                        │
│  ┌─────────────┐  ┌────────────┐  ┌──────────────────┐  │
│  │ LangGraph   │  │  Timeout   │  │  SSE Emitter     │  │
│  │ Pipeline    │  │  Enforcer  │  │  (real-time)     │  │
│  └─────────────┘  └────────────┘  └──────────────────┘  │
│                                                          │
│  Pipeline graph wraps each agent as a node:              │
│    for each agent node:                                  │
│      → validate_input(context)                           │
│      → output = agent.execute(context)                   │
│      → persist output to dual-layer context              │
└──────────────────┬───────────────────────────────────────┘
         ┌─────────┼────────────┬──────────┐
         ▼         ▼            ▼          ▼
    ┌─────────┐ ┌──────────┐ ┌────────┐ ┌────────┐
    │ Intent  │ │ Design   │ │ Deploy │ │  YOUR  │
    │ Agent   │ │ Agent    │ │ Agent  │ │ AGENT  │
    └─────────┘ └──────────┘ └────────┘ └────────┘
         │         │            │          │
         ▼         ▼            ▼          ▼
    ┌──────────────────────────────────────────┐
    │        ModelManager (Multi-Model)        │
    │   OpenAI  ←→  Claude  ←→  (future)      │
    │   with automatic fallback chain          │
    └──────────────────────────────────────────┘
```

**Key principles:**
- Every agent implements `async execute(context) -> Dict[str, Any]`.
- The orchestrator builds a LangGraph pipeline graph where each agent is a node — **agents themselves do NOT build graphs**.
- Each agent has its own **timeout** — the orchestrator kills it if exceeded.
- **SSE events** fire within 100ms of every state change.
- **`session_id == project_uid`** — there is no separate session identifier.
- Agents read upstream data via `context.ctx` (dual-layer context) or `context.memory` — **not** from graph state fields.
- Agents pick their own **LLM provider** with automatic fallback.

---

## 2. Folder Structure

```
server/app/orchestrator/
├── agents/                          # ← YOUR AGENT CODE GOES HERE
│   ├── __init__.py                  # setup_agents() registers all agents
│   ├── base_agent.py                # Abstract base class (DO NOT MODIFY)
│   ├── AGENT_DEVELOPMENT_GUIDE.md   # This file
│   ├── intent_agent/
│   │   ├── __init__.py
│   │   ├── intent_agent.py          # Agent class
│   │   ├── config.py                # Agent-specific constants & configuration
│   │   ├── schema.py                # Pydantic models for input/output
│   │   ├── prompts.py               # LLM prompt templates
│   │   └── validator.py             # Input/output validation rules
│   ├── design_agent/
│   │   ├── __init__.py
│   │   ├── design_agent.py
│   │   ├── schema.py
│   │   └── ...
│   ├── seo_agent/
│   │   ├── __init__.py
│   │   ├── seo_agent.py
│   │   ├── config.py
│   │   ├── schema.py
│   │   └── prompt.py
│   └── ...
├── engine/
│   ├── orchestrator.py              # Core execution engine
│   ├── graph_builder.py             # Builds LangGraph pipeline from config
│   ├── state.py                     # Pipeline state machine
│   ├── agent_factory.py             # Agent factory & registration
│   ├── session_manager.py           # Redis-backed session lifecycle
│   ├── timeout.py                   # Per-agent timeout enforcement
│   └── checkpointer.py             # Dual-layer checkpointing
├── context/
│   ├── service.py                   # Dual-layer context (Redis L1 + Postgres L2)
│   ├── keys.py                      # Redis key patterns
│   └── models.py                    # PhaseContext, AgentContextSnapshot
├── events/
│   ├── emitter.py                   # SSE fan-out to clients
│   └── models.py                    # AgentEvent, EventType
├── pipelines/                       # Pipeline definitions & routing
├── phases/                          # Phase-based context management
├── config/                          # Retry & circuit breaker config
└── hitl/                            # Human-in-the-loop support
```

### Agent folder structure

Every agent lives in its own folder with these files:

```
agents/
└── your_agent_name/          # snake_case folder name
    ├── __init__.py            # Re-export your agent class
    ├── your_agent_name.py     # Main agent class (subclasses BaseAgent)
    ├── config.py              # Constants, thresholds, feature flags
    ├── schema.py              # Pydantic models for input/output validation
    ├── prompts.py             # All LLM prompt templates (optional)
    └── tests/                 # Agent-specific tests (optional)
        └── test_agent.py
```

**File responsibilities:**

| File | Purpose |
|------|---------|
| `__init__.py` | Re-export agent class: `from .my_agent import MyAgent` |
| `my_agent.py` | Agent class that subclasses `BaseAgent` and implements `execute()` |
| `config.py` | Constants, timeouts, retry limits, feature flags — anything configurable |
| `schema.py` | Pydantic models for structured input/output validation |
| `prompts.py` | LLM prompt templates (system prompts, user templates, retry prompts) |

---

## 3. Step-by-Step: Creating a New Agent

### Step 1 — Create the folder

```bash
mkdir -p server/app/orchestrator/agents/my_cool_agent
```

### Step 2 — Create `__init__.py`

```python
# server/app/orchestrator/agents/my_cool_agent/__init__.py
"""My Cool Agent — does something amazing."""

from .my_cool_agent import MyCoolAgent

__all__ = ["MyCoolAgent"]
```

### Step 3 — Create `schema.py`

Define Pydantic models for your agent's structured output:

```python
# server/app/orchestrator/agents/my_cool_agent/schema.py
"""
Pydantic models for MyCoolAgent input/output validation.
"""

from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class CoolAnalysis(BaseModel):
    """Structured analysis output from MyCoolAgent."""
    summary: str = Field(..., description="One-line summary")
    recommendations: List[str] = Field(default_factory=list)
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    metadata: Dict[str, Any] = Field(default_factory=dict)


class CoolOutput(BaseModel):
    """Full output schema for MyCoolAgent."""
    analysis: CoolAnalysis
    raw_content: Optional[str] = None
    model_used: Optional[str] = None
```

### Step 4 — Create `config.py`

Store constants, thresholds, and configurable values:

```python
# server/app/orchestrator/agents/my_cool_agent/config.py
"""
Configuration constants for MyCoolAgent.
"""

# LLM settings
MAX_RETRIES = 2
TEMPERATURE = 0.7

# Timeout
TIMEOUT_SECONDS = 90

# Validation thresholds
MIN_CONFIDENCE_SCORE = 0.5
MAX_SUMMARY_LENGTH = 200
```

### Step 5 — Create `prompts.py`

```python
# server/app/orchestrator/agents/my_cool_agent/prompts.py
"""LLM prompt templates for MyCoolAgent."""

SYSTEM_PROMPT = """\
You are an expert at analysing user requirements.
Always respond with valid JSON matching the schema provided.
"""

USER_TEMPLATE = """\
Analyse the following user request and provide structured recommendations.

User request:
\"\"\"
{prompt}
\"\"\"

Business context:
- Name: {business_name}
- Type: {business_type}

Respond with JSON:
{{
  "summary": "...",
  "recommendations": ["..."],
  "confidence": 0.0-1.0
}}
"""
```

### Step 6 — Create the agent (`my_cool_agent.py`)

```python
# server/app/orchestrator/agents/my_cool_agent/my_cool_agent.py

import json
from typing import Any, Dict

from ..base_agent import BaseAgent, AgentContext, AgentType, LLMConfig
from ...utils.trace import TraceContextLogger
from .config import MAX_RETRIES, TIMEOUT_SECONDS
from .schema import CoolOutput
from .prompts import SYSTEM_PROMPT, USER_TEMPLATE

logger = TraceContextLogger(__name__)


class MyCoolAgent(BaseAgent):
    """
    Analyses user requirements and produces structured recommendations.
    """

    # ── Identity ────────────────────────────────────────────
    @property
    def name(self) -> str:
        return "my_cool_agent"

    @property
    def description(self) -> str:
        return "Analyses requirements and produces recommendations"

    @property
    def version(self) -> str:
        return "1.0.0"

    # ── Behaviour ───────────────────────────────────────────
    @property
    def timeout_seconds(self) -> int:
        return TIMEOUT_SECONDS

    @property
    def agent_type(self) -> AgentType:
        return AgentType.SINGLE_PASS

    # ── Multi-model ─────────────────────────────────────────
    @property
    def preferred_llm(self) -> LLMConfig:
        return {"llm_type": "claude", "model_name": "claude-sonnet-4-5-20250929"}

    @property
    def fallback_llms(self) -> list[LLMConfig]:
        return [{"llm_type": "openai", "model_name": "gpt-4o"}]

    # ── Pre-flight validation ───────────────────────────────
    async def validate_input(self, context: AgentContext) -> None:
        if not context.prompt.strip():
            raise ValueError("Prompt cannot be empty")

    # ── Core execution ──────────────────────────────────────
    async def execute(self, context: AgentContext) -> Dict[str, Any]:
        """
        Analyse the user prompt and return structured recommendations.
        """
        logger.info(f"[my_cool_agent] STARTED session={context.session_id}")

        # ── Read upstream context ─────────────────────────────
        # Read from dual-layer context (Redis L1 + Postgres L2)
        intent = await context.ctx.read("intent")
        business_name = intent.get("business_name", "")

        design = await context.ctx.read("design")
        colors = design.get("color_scheme", "default")

        # Read from conversation memory (for chat history)
        history = await context.memory.get_conversation_history(max_messages=5)

        # ── Emit progress ─────────────────────────────────────
        await context.emitter.emit_progress(
            session_id=context.session_id,
            agent_name=self.name,
            progress_pct=25,
            message="Analysing requirements...",
        )

        # ── Build prompt ──────────────────────────────────────
        user_prompt = USER_TEMPLATE.format(
            prompt=context.prompt,
            business_name=business_name,
            business_type=intent.get("business_type", ""),
        )
        full_prompt = f"{SYSTEM_PROMPT}\n\n{user_prompt}"

        # ── Call LLM ──────────────────────────────────────────
        await context.emitter.emit_progress(
            session_id=context.session_id,
            agent_name=self.name,
            progress_pct=50,
            message="Calling LLM...",
        )

        content, model_used, meta = await self.acall_llm(context, full_prompt)

        # ── Parse & validate output ───────────────────────────
        await context.emitter.emit_progress(
            session_id=context.session_id,
            agent_name=self.name,
            progress_pct=80,
            message="Validating output...",
        )

        parsed = json.loads(content)
        output = CoolOutput(
            analysis=parsed,
            raw_content=content,
            model_used=model_used,
        )

        # ── Persist to context memory (optional) ─────────────
        await context.memory.save_context_phase("cool_analysis", output.model_dump())

        # ── Return output dict ────────────────────────────────
        logger.info(f"[my_cool_agent] COMPLETED")
        return output.model_dump()

    async def on_cancel(self) -> None:
        logger.info("[my_cool_agent] Cancelled — cleaning up")
```

### Step 7 — Register at startup

In `orchestrator/agents/__init__.py`, add your agent:

```python
from .my_cool_agent import MyCoolAgent

def setup_agents():
    """Register all agent classes at startup."""
    from ..engine.agent_factory import agent_factory

    # ... existing agents ...
    agent_factory.register("my_cool_agent", MyCoolAgent)
```

### Step 8 — Add to a pipeline

```python
from app.orchestrator.schemas import PipelineConfig, PipelineStep

pipeline = PipelineConfig(
    name="my_pipeline",
    steps=[
        PipelineStep(agents=["intent_agent"]),
        PipelineStep(agents=["my_cool_agent"]),
        PipelineStep(agents=["deploy_agent"]),
    ],
    stop_on_failure=True,
)
```

---

## 4. BaseAgent API Reference

Every agent subclasses `BaseAgent` and implements `execute()`. No graph building required.

### Properties

| Property | Required | Default | Description |
|---|---|---|---|
| `name` | **Yes** | — | Unique snake_case identifier |
| `description` | No | `""` | One-liner for UI/logging |
| `version` | No | `"1.0.0"` | Semver string |
| `timeout_seconds` | No | `60.0` | Max execution time in seconds |
| `agent_config` | No | `{}` | Arbitrary config dict |
| `agent_type` | No | `AgentType.SINGLE_PASS` | Execution strategy metadata |
| `preferred_llm` | **Yes** | — | Primary LLM config |
| `fallback_llms` | No | `[]` | Ordered fallback LLM configs |

### Methods

| Method | Required | Description |
|---|---|---|
| `execute(context)` | **Yes** | Core logic — returns a `Dict[str, Any]` |
| `validate_input(context)` | No | Pre-flight check — raise `ValueError` to abort |
| `on_cancel()` | No | Cleanup hook on timeout/cancel |
| `call_llm(context, prompt)` | — | Sync LLM call with fallback |
| `acall_llm(context, prompt)` | — | Async LLM call (recommended) |
| `stream_llm(context, prompt)` | — | Streaming LLM call with fallback |

### Agent Types

The `agent_type` property is **metadata** about your agent's pattern — it does not change how the orchestrator calls your agent. All agents are called via `execute()`.

| Type | Use Case |
|---|---|
| `SINGLE_PASS` | One LLM call → structured output (default) |
| `SHALLOW_REACT` | Tool-use loop with iteration limit |
| `TEMPLATE_BACKED` | Template matching with AI fallback |
| `DETERMINISTIC` | Pure code execution, no AI (e.g. deploy) |
| `DEEPAGENT` | Deep reasoning with multiple iterations |

---

## 5. AgentContext Reference

The `context` parameter passed to `execute()` is an `AgentContext` (a dict subclass with typed accessors):

| Accessor | Type | Description |
|---|---|---|
| `context.session_id` | `str` | Session ID (equals `project_uid`) |
| `context.project_uid` | `str` | Project identifier |
| `context.user_id` | `int` | Authenticated user |
| `context.prompt` | `str` | Original user prompt |
| `context.emitter` | `SSEEmitter` | Emit progress events to frontend |
| `context.model_manager` | `ModelManager` | For LLM calls (prefer `self.acall_llm()`) |
| `context.memory` | `AgentContextManager` | Conversation memory & project context |
| `context.ctx` | `ContextHelper` | Dual-layer context (Redis L1 + Postgres L2) |
| `context.phases` | `PhaseHelper` | Phase-based context management |
| `context.ask_human` | `HumanLoopHelper` | Human-in-the-loop input |

| `context["metadata"]` | `dict` | Extra data from the API request |

---

## 6. Context Management — Reading Upstream Data

Agents read upstream data via **context services**, not from graph state fields. There are two primary ways to access upstream context:

### Option A: `context.ctx` — Dual-layer context (Redis L1 + Postgres L2) ⭐ Primary

This is the **primary way** to read upstream agent outputs. The orchestrator auto-persists each agent's output here after `execute()` completes. Reads are sub-millisecond from Redis with Postgres fallback.

```python
async def execute(self, context: AgentContext) -> Dict[str, Any]:
    # Read a single upstream agent's output by phase name
    intent = await context.ctx.read("intent")
    app_name = intent.get("app_name", "")
    pages = intent.get("pages", ["/"])

    design = await context.ctx.read("design")
    colors = design.get("color_scheme", "default")

    # Read with all upstream dependencies (auto-resolves dependency tree)
    upstream = await context.ctx.read_deps("frontend")
    # Returns: {"intent": {...}, "design": {...}, "content": {...}}

    # Write intermediate results explicitly (auto-done by orchestrator too)
    await context.ctx.write("my_phase", {"key": "value"})

    # Read all available phases
    all_phases = await context.ctx.read_all()

    # Get full snapshot with metadata
    snapshot = await context.ctx.snapshot()
```

| Method | Description |
|---|---|
| `ctx.read(phase)` | Read single phase (Redis → Postgres fallback) |
| `ctx.read_deps(phase)` | Read phase + all upstream dependencies |
| `ctx.write(phase, data)` | Write phase to Redis + Postgres |
| `ctx.read_all()` | Read all phase contexts for this project |
| `ctx.snapshot()` | Full snapshot with metadata |

**When to use:** This is the default method for reading any upstream agent output. Phase names map to agent names without the `_agent` suffix (e.g. `intent_agent` → `"intent"`, `design_agent` → `"design"`).

### Option B: `context.memory` — Conversation memory

Read/write conversation history and project context stored in the database.

```python
async def execute(self, context: AgentContext) -> Dict[str, Any]:
    memory = context.memory

    # Get recent conversation messages
    history = await memory.get_conversation_history(max_messages=10)
    # Returns: [{"role": "human", "content": "..."}, {"role": "ai", "content": "..."}]

    # Read a specific context phase from DB
    business = await memory.get_context_phase("business")
    # Returns: {"business_name": "...", "industry": "...", ...}

    # Read ALL project context (all phases merged)
    full_ctx = await memory.get_full_context()

    # Write a new context phase
    await memory.save_context_phase("code_plan", {
        "architecture": "react_spa",
        "components": ["Header", "Hero", "Footer"],
    })

    # Add to conversation memory
    await memory.add_message("ai", "Generated 5 components")
```

| Method | Description |
|---|---|
| `get_conversation_history(phase, max_messages)` | Recent conversation messages |
| `get_context_phase(phase)` | Read a specific context phase |
| `get_full_context()` | All phases merged into one dict |
| `save_context_phase(phase, data)` | Persist a context phase |
| `add_message(role, content, phase)` | Append to conversation memory |

**When to use:** When you need conversation history, or when reading/writing general project context that existed before the pipeline.

### Option C: `context.phases` — Phase-based context

```python
from app.orchestrator.phases import AgentPhase

async def execute(self, context: AgentContext) -> Dict[str, Any]:
    # Fetch upstream phase contexts (auto dependency resolution)
    upstream = await context.phases.fetch_dependencies(
        phase=AgentPhase.FRONTEND,
        include_current=False,
    )

    # Store output for downstream agents
    await context.phases.store(
        phase=AgentPhase.FRONTEND,
        context_data=result,
        agent_name=self.name,
    )
```

### Recommended pattern: context read with fallback

```python
async def _extract_intent(self, context: AgentContext) -> Dict[str, Any]:
    """Read intent data from context with fallback."""

    # Priority 1: Dual-layer context (Redis L1 → Postgres L2)
    raw = await context.ctx.read("intent")

    # Priority 2: Conversation memory
    if not raw:
        raw = await context.memory.get_context_phase("intent")

    # Priority 3: Fallback defaults
    if not raw:
        return {"app_name": context.prompt[:50], "app_type": "website"}

    # Normalise field names
    return {
        "app_name": raw.get("app_name") or raw.get("business_name", ""),
        "app_type": raw.get("app_type") or raw.get("business_type", "website"),
    }
```

---

## 7. Multi-Model Support

Every agent **must** implement `preferred_llm` and **optionally** `fallback_llms`.

### Configuring your agent's model

```python
from ..base_agent import BaseAgent, LLMConfig

class MyAgent(BaseAgent):
    @property
    def preferred_llm(self) -> LLMConfig:
        return {"llm_type": "claude", "model_name": "claude-sonnet-4-5-20250929"}

    @property
    def fallback_llms(self) -> list[LLMConfig]:
        return [
            {"llm_type": "openai", "model_name": "gpt-4o"},
            {"llm_type": "openai", "model_name": "gpt-4o-mini"},
        ]
```

### Available providers

| Provider | `llm_type` | Common Models |
|----------|-----------|---------------|
| **OpenAI** | `"openai"` | `"gpt-4o"`, `"gpt-4o-mini"`, `"gpt-5.1"` |
| **Anthropic** | `"claude"` | `"claude-sonnet-4-5-20250929"`, `"claude-haiku-4-5-20251001"` |
| **None** | `"none"` | `"none"` (for deterministic agents like deploy) |

### Making LLM calls

```python
async def execute(self, context: AgentContext) -> Dict[str, Any]:
    # Async (recommended)
    content, model_used, metadata = await self.acall_llm(context, prompt)

    # Sync (only if needed)
    content, model_used, metadata = self.call_llm(context, prompt)

    # Streaming
    for chunk in self.stream_llm(context, prompt):
        # process chunk
        pass

    # Override provider for a single call
    content, model_used, metadata = await self.acall_llm(
        context, prompt, model="openai"
    )
```

**How fallback works:**
1. Tries `preferred_llm` first
2. If it fails, tries each model in `fallback_llms` in order
3. If all fail, raises an exception
4. Returns `(content, model_used, metadata)`

### Metadata returned

```python
{
    "execution_time": 2.34,      # seconds
    "input_tokens": 1500,
    "output_tokens": 800,
    "model_name": "gpt-5.1",
    "provider": "openai"
}
```

---

## 8. SSE Progress Events

Emit progress events so the frontend shows a live progress bar:

```python
async def execute(self, context: AgentContext) -> Dict[str, Any]:
    await context.emitter.emit_progress(
        session_id=context.session_id,
        agent_name=self.name,
        progress_pct=10,
        message="Extracting upstream data...",
    )
    # ... work ...

    await context.emitter.emit_progress(
        session_id=context.session_id,
        agent_name=self.name,
        progress_pct=50,
        message="Calling LLM...",
    )
    content, model_used, meta = await self.acall_llm(context, full_prompt)

    await context.emitter.emit_progress(
        session_id=context.session_id,
        agent_name=self.name,
        progress_pct=90,
        message="Validating output...",
    )
    # ... validate ...

    return result
```

**Rules:**
- `progress_pct` is 0–100, scoped to **your agent** (not the pipeline).
- The orchestrator emits `agent_started` and `agent_completed` automatically.
- Events are delivered within 100ms to connected SSE clients.

---

## 9. Parallel Execution & Concurrency

### How pipeline steps work

A pipeline is a list of **steps**. Each step can run agents sequentially or in parallel:

```python
steps=[
    PipelineStep(agents=["intent_agent"]),                              # Step 1: sequential
    PipelineStep(agents=["design_agent", "content_agent", "seo_agent"]),# Step 2: parallel
    PipelineStep(agents=["frontend_agent", "backend_agent"]),           # Step 3: parallel
    PipelineStep(agents=["deploy_agent"]),                              # Step 4: sequential
]
```

### Writing parallel-safe agents

| Rule | Why |
|------|-----|
| Don't depend on agents in the **same** parallel step | They haven't finished yet |
| Keep your agent **stateless** (no `self.*` between runs) | Multiple pipelines reuse agent instances |
| Use `await asyncio.sleep(0)` in tight loops | Yields to other parallel agents |
| Never modify other agents' outputs | Shared state corruption |

---

## 10. Timeout & Cancellation

### Setting timeout

```python
class MyAgent(BaseAgent):
    @property
    def timeout_seconds(self) -> int:
        return 120  # 2 minutes
```

| Agent Workload | Recommended Timeout |
|---|---|
| Single LLM call + parsing | 60–90s |
| Multiple LLM calls | 90–180s |
| LLM + external APIs | 120–240s |
| Web research / scraping | 180–300s |

### What happens on timeout

1. `asyncio.TimeoutError` raised
2. Your `on_cancel()` hook is called
3. `agent_failed` SSE event emitted
4. Pipeline stops if `stop_on_failure=True`

### Cleanup

```python
async def on_cancel(self) -> None:
    if self._temp_dir and self._temp_dir.exists():
        shutil.rmtree(self._temp_dir)
    logger.info(f"{self.name}: cleaned up")
```

---

## 11. Testing Your Agent

```python
# agents/my_cool_agent/tests/test_agent.py

import pytest
from unittest.mock import AsyncMock, MagicMock
from app.orchestrator.agents.base_agent import AgentContext
from app.orchestrator.agents.my_cool_agent import MyCoolAgent


@pytest.fixture
def agent():
    return MyCoolAgent()


@pytest.fixture
def mock_context():
    emitter = AsyncMock()
    model_manager = MagicMock()
    model_manager.generate_with_fallback.return_value = (
        '{"summary": "test", "recommendations": [], "confidence": 0.9}',
        "openai",
        {"execution_time": 1.0},
    )
    return AgentContext({
        "session_id": "proj_abc",
        "project_uid": "proj_abc",
        "user_id": 1,
        "prompt": "Build me a landing page",
        "agent_outputs": {},
        "emitter": emitter,
        "model_manager": model_manager,
        "metadata": {},
    })


def test_agent_properties(agent):
    assert agent.name == "my_cool_agent"
    assert agent.timeout_seconds > 0
    assert agent.preferred_llm["llm_type"] in ("openai", "claude")


@pytest.mark.asyncio
async def test_execute(agent, mock_context):
    result = await agent.execute(mock_context)
    assert isinstance(result, dict)


@pytest.mark.asyncio
async def test_validate_input_empty_prompt(agent, mock_context):
    mock_context["prompt"] = ""
    with pytest.raises(ValueError):
        await agent.validate_input(mock_context)
```

```bash
cd server
python -m pytest app/orchestrator/agents/my_cool_agent/tests/ -v
```

---

## 12. Registration & Pipeline Config

### Agent Registration

Register in `orchestrator/agents/__init__.py`:

```python
from .my_cool_agent import MyCoolAgent

def setup_agents():
    from ..engine.agent_factory import agent_factory
    agent_factory.register("my_cool_agent", MyCoolAgent)
```

### Current registered agents

| Agent | Type | Phase | Timeout |
|-------|------|-------|---------|
| `intent_agent` | SINGLE_PASS | 1 — Planning | 60s |
| `repair_agent` | SHALLOW_REACT | 1 — Planning (conditional) | 180s |
| `integration_agent` | SINGLE_PASS | 2 — Architecture | 120s |
| `design_agent` | SINGLE_PASS | 2 — Design | 90s |
| `review_agent` | DEEPAGENT | 2 — Review | 120s |
| `content_agent` | SHALLOW_REACT | 3 — Content | 300s |
| `seo_agent` | SINGLE_PASS | 4 — SEO | 60s |
| `frontend_agent` | SHALLOW_REACT | 5 — Code Gen | 240s |
| `backend_agent` | SHALLOW_REACT | 5 — Code Gen | 240s |
| `deploy_agent` | DETERMINISTIC | 6 — Deploy | 180s |
| `audit_agent` | DEEPAGENT | 6 — Testing | 300s |

---

## 13. Design Patterns & Best Practices

### DO

| Practice | Why |
|---|---|
| Implement `execute()` — one method, returns dict | Simple, testable, no boilerplate |
| Put schemas in `schema.py` | Reusable, validated, documented |
| Put constants in `config.py` | Easy to tune without touching logic |
| Put prompts in `prompts.py` | Version control, A/B testing |
| Use `acall_llm()` for LLM calls | Async-safe, automatic fallback |
| Emit progress at key milestones | Frontend shows meaningful progress |
| Read upstream via `context.ctx.read()` | Clean, well-defined data flow |
| Validate upstream in `validate_input()` | Fail fast with clear error |
| Parse LLM JSON with `try/except` | LLMs hallucinate invalid JSON |
| Log with `TraceContextLogger` | Logs include trace_id automatically |
| Keep agent **stateless** | Concurrent pipelines reuse instances |
| Set `timeout_seconds` to 2× expected max | Prevents false timeouts |

### DON'T

| Anti-pattern | Why |
|---|---|
| Implement `build_graph()` | Agents use `execute()`, the orchestrator builds the pipeline graph |
| Instantiate `ChatOpenAI` / `ChatAnthropic` directly | Bypasses fallback, duplicates API keys |
| `time.sleep()` | Blocks the event loop — use `asyncio.sleep()` |
| Catch `asyncio.CancelledError` silently | Prevents timeout enforcement |
| Put prompts as inline f-strings | Impossible to review / A/B test |
| Store run state in `self.*` attributes | Concurrent pipelines share the instance |
| Hard-code model names or API keys | Use `preferred_llm` + `fallback_llms` |

---

## 14. Anti-Patterns

### Don't block the event loop

```python
# BAD
import time
time.sleep(30)

# GOOD
import asyncio
await asyncio.sleep(30)
```

### Don't swallow cancellation

```python
# BAD
try:
    result = await long_operation()
except asyncio.CancelledError:
    pass  # swallowed!

# GOOD
try:
    result = await long_operation()
except asyncio.CancelledError:
    await self.cleanup()
    raise  # re-raise!
```

### Don't hard-code models

```python
# BAD
from langchain_openai import ChatOpenAI
model = ChatOpenAI(model="gpt-4o", openai_api_key="sk-...")

# GOOD — uses BaseAgent's multi-model support
content, model_used, meta = await self.acall_llm(context, prompt)
```

### Don't store run state in self

```python
# BAD — concurrent pipelines overwrite each other's data
async def execute(self, context):
    self.current_result = "..."  # DON'T
    return {"result": self.current_result}

# GOOD — all state is local
async def execute(self, context):
    result = "..."
    return {"result": result}
```

---

## 15. Complete Example

A real-world pattern based on the SEO agent (the most complete agent in the codebase):

```python
# agents/example_agent/example_agent.py

import json
from typing import Any, Dict

from ..base_agent import BaseAgent, AgentContext, AgentType, LLMConfig
from ...utils.trace import TraceContextLogger
from .config import TIMEOUT_SECONDS, MAX_RETRIES
from .schema import ExampleOutput
from .prompts import SYSTEM_PROMPT, USER_TEMPLATE

logger = TraceContextLogger(__name__)


class ExampleAgent(BaseAgent):
    """Analyses user requirements and generates structured output."""

    @property
    def name(self) -> str:
        return "example_agent"

    @property
    def description(self) -> str:
        return "Analyses requirements and generates structured output"

    @property
    def version(self) -> str:
        return "1.0.0"

    @property
    def agent_type(self) -> AgentType:
        return AgentType.SINGLE_PASS

    @property
    def timeout_seconds(self) -> int:
        return TIMEOUT_SECONDS

    @property
    def preferred_llm(self) -> LLMConfig:
        return {"llm_type": "claude", "model_name": "claude-sonnet-4-5-20250929"}

    @property
    def fallback_llms(self) -> list[LLMConfig]:
        return [{"llm_type": "openai", "model_name": "gpt-4o"}]

    async def validate_input(self, context: AgentContext) -> None:
        if not context.prompt.strip():
            raise ValueError("Prompt cannot be empty")
        intent = await context.ctx.read("intent")
        if not intent.get("app_name"):
            raise ValueError("Requires intent_agent to run first")

    async def execute(self, context: AgentContext) -> Dict[str, Any]:
        logger.info(f"[example_agent] STARTED session={context.session_id}")

        # 1. Read upstream context from dual-layer context
        intent = await context.ctx.read("intent")
        design = await context.ctx.read("design")

        # 2. Build prompt
        await context.emitter.emit_progress(
            session_id=context.session_id,
            agent_name=self.name,
            progress_pct=20,
            message="Building prompt...",
        )
        user_prompt = USER_TEMPLATE.format(
            prompt=context.prompt,
            app_name=intent.get("app_name", ""),
        )
        full_prompt = f"{SYSTEM_PROMPT}\n\n{user_prompt}"

        # 3. Call LLM
        await context.emitter.emit_progress(
            session_id=context.session_id,
            agent_name=self.name,
            progress_pct=50,
            message="Generating via LLM...",
        )
        content, model_used, meta = await self.acall_llm(context, full_prompt)

        # 4. Parse & validate
        await context.emitter.emit_progress(
            session_id=context.session_id,
            agent_name=self.name,
            progress_pct=80,
            message="Validating output...",
        )
        parsed = json.loads(content)
        output = ExampleOutput(**parsed)

        # 5. Persist to context memory for downstream agents
        await context.memory.save_context_phase("example", output.model_dump())

        # 6. Return
        logger.info(f"[example_agent] COMPLETED model={model_used}")
        return output.model_dump()

    async def on_cancel(self) -> None:
        logger.info("[example_agent] Cancelled")
```

```python
# agents/example_agent/config.py
TIMEOUT_SECONDS = 90
MAX_RETRIES = 2
```

```python
# agents/example_agent/schema.py
from pydantic import BaseModel, Field
from typing import List

class ExampleOutput(BaseModel):
    summary: str = Field(..., description="Analysis summary")
    items: List[str] = Field(default_factory=list)
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
```

```python
# agents/example_agent/prompts.py
SYSTEM_PROMPT = "You are an expert analyst. Respond with valid JSON."
USER_TEMPLATE = "Analyse: {prompt}\nApp: {app_name}\nRespond as JSON."
```

---

## 16. Checklist Before Merging

- [ ] Agent has a unique `name` (snake_case)
- [ ] Agent implements `async execute(context) -> Dict[str, Any]`
- [ ] `config.py` has all constants and configurable values
- [ ] `schema.py` has Pydantic models for structured output
- [ ] `prompts.py` has LLM prompt templates (if agent uses LLM)
- [ ] `preferred_llm` and `fallback_llms` are configured
- [ ] `agent_type` set to appropriate execution strategy
- [ ] `timeout_seconds` set to realistic value (2× expected max)
- [ ] `validate_input()` checks required upstream data
- [ ] Progress events emitted at key milestones
- [ ] Upstream data read via `context.ctx.read()` or `context.memory`
- [ ] Output persisted via `context.memory.save_context_phase()` for downstream use
- [ ] `on_cancel()` cleans up external resources (if any)
- [ ] Unit tests exist and pass
- [ ] Agent registered in `setup_agents()` in `agents/__init__.py`
- [ ] No blocking `time.sleep()` calls
- [ ] No swallowed `CancelledError`
- [ ] No hard-coded API keys or manual model instantiation
- [ ] No run state stored in `self.*` attributes
- [ ] Uses `acall_llm()` for async LLM calls
