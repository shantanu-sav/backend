# Agent Development Guide

> **Audience:** Backend developers building new agents for the Vibe Coder orchestrator pipeline.
> **Last updated:** 2026-02-23

---

## Table of Contents

1. [Architecture Overview](#1-architecture-overview)
2. [Folder Structure](#2-folder-structure)
3. [Step-by-Step: Creating a New Agent](#3-step-by-step-creating-a-new-agent)
4. [BaseAgent API Reference](#4-baseagent-api-reference)
5. [AgentContext Reference](#5-agentcontext-reference)
6. [Context Management (Memory & Project Context)](#6-context-management-memory--project-context)
7. [LangGraph Agents](#7-langgraph-agents)
8. [Multi-Model Support](#8-multi-model-support)
9. [SSE Progress Events](#9-sse-progress-events)
10. [Reading Previous Agent Outputs](#10-reading-previous-agent-outputs)
11. [Parallel Execution & Concurrency](#11-parallel-execution--concurrency)
12. [Timeout & Cancellation](#12-timeout--cancellation)
13. [Testing Your Agent](#13-testing-your-agent)
14. [Registration & Pipeline Config](#14-registration--pipeline-config)
15. [Design Patterns & Best Practices](#15-design-patterns--best-practices)
16. [Anti-Patterns (What NOT to Do)](#16-anti-patterns-what-not-to-do)
17. [Complete Example: Intent Agent](#17-complete-example-intent-agent)
18. [FAQ](#18-faq)

---

## 1. Architecture Overview

The orchestrator is **internal infrastructure** — called by workers/services, not exposed via its own API.

```
┌──────────────────────────────────────────────────────────┐
│     Worker / Service Layer  (calls orchestrator.run())   │
└──────────────────┬───────────────────────────────────────┘
                   │
                   ▼
┌──────────────────────────────────────────────────────────┐
│               Orchestrator Engine                        │
│  ┌────────┐  ┌────────────┐  ┌──────────────────────┐   │
│  │ State  │  │  Timeout   │  │   SSE Emitter        │   │
│  │Machine │  │  Enforcer  │  │   (real-time events) │   │
│  └────────┘  └────────────┘  └──────────────────────┘   │
│                                                          │
│  Step-based Execution:                                   │
│    for step in pipeline.steps:                            │
│      if step.parallel:                                    │
│        asyncio.gather(agent_a, agent_b, ...)              │
│      else:                                                │
│        run(agent) sequentially                            │
│                                                          │
│  Concurrency: up to 100 pipelines run simultaneously     │
└──────────────────┬───────────────────────────────────────┘
                   │
         ┌─────────┼─────────┬──────────┐
         ▼         ▼         ▼          ▼
    ┌─────────┐ ┌────────┐ ┌────────┐ ┌────────┐
    │ Intent  │ │ Code   │ │ Deploy │ │ YOUR   │
    │ Agent   │ │ Gen    │ │ Agent  │ │ AGENT  │
    │         │ │ Agent  │ │        │ │  HERE  │
    └─────────┘ └────────┘ └────────┘ └────────┘
         │         │         │          │
         ▼         ▼         ▼          ▼
    ┌──────────────────────────────────────────┐
    │        ModelManager (Multi-Model)        │
    │   OpenAI  ←→  Claude  ←→  (future)      │
    │   with automatic fallback chain          │
    └──────────────────────────────────────────┘
```

**Key principles:**
- Pipelines are built from **steps** — each step can run one or many agents.
- Steps with `parallel=True` run their agents concurrently via `asyncio.gather()`.
- Sequential steps can read **all previous** agents' outputs.
- Parallel agents within one step **cannot read each other's** outputs (only prior steps).
- Each agent has its own **timeout** — the orchestrator kills it if exceeded.
- **SSE events** fire within 100ms of every state change.
- A single **session_id** correlates all logs, events, and results.
- Agents pick their own **LLM provider** (with automatic fallback).
- Up to **100 pipelines** run concurrently (semaphore-bounded).

---

## 2. Folder Structure

```
server/app/orchestrator/
├── __init__.py                      # Package docstring & overview
├── engine/
│   ├── __init__.py
│   ├── orchestrator.py              # Core execution engine (sequential + parallel)
│   ├── state.py                     # State machine (agent + pipeline)
│   ├── timeout.py                   # Per-agent timeout enforcement
│   ├── agent_registry.py            # Agent registration & discovery
│   └── session_manager.py           # Redis-backed session lifecycle
├── events/
│   ├── __init__.py
│   ├── emitter.py                   # SSE fan-out to connected clients
│   └── models.py                    # AgentEvent, EventType definitions
├── agents/                          # ← YOUR CODE GOES HERE
│   ├── __init__.py
│   ├── base_agent.py                # Abstract base class (DO NOT MODIFY)
│   ├── AGENT_DEVELOPMENT_GUIDE.md   # This file
│   └── intent_agent/                # Example agent (proof-of-concept)
│       ├── __init__.py
│       ├── agent.py
│       └── prompts.py
├── schemas/
│   ├── __init__.py
│   └── orchestrator_schemas.py      # Pydantic models
```

### Where to put your agent

```
agents/
└── your_agent_name/          # snake_case folder name
    ├── __init__.py            # Re-export your agent class
    ├── agent.py               # Main agent class (subclasses BaseAgent)
    ├── prompts.py             # All LLM prompts (optional but recommended)
    ├── utils.py               # Agent-specific helpers (optional)
    └── tests/                 # Agent-specific tests (optional)
        └── test_agent.py
```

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

from .agent import MyCoolAgent

__all__ = ["MyCoolAgent"]
```

### Step 3 — Create `agent.py`

```python
# server/app/orchestrator/agents/my_cool_agent/agent.py

import json
import logging
from typing import Any, Dict, List

from app.orchestrator.agents.base_agent import BaseAgent, AgentContext

logger = logging.getLogger(__name__)


class MyCoolAgent(BaseAgent):
    """One-line description of what this agent does."""

    # ── Identity ────────────────────────────────────────────
    @property
    def name(self) -> str:
        return "my_cool_agent"                # unique, snake_case

    @property
    def description(self) -> str:
        return "Generates amazing things from user prompts"

    @property
    def version(self) -> str:
        return "1.0.0"

    # ── Behaviour ───────────────────────────────────────────
    @property
    def timeout_seconds(self) -> float:
        return 90.0                           # generous for LLM calls

    # ── Multi-model ─────────────────────────────────────────
    @property
    def preferred_model(self) -> str:
        return "claude"                       # or "openai"

    @property
    def fallback_models(self) -> List[str]:
        return ["openai"]                     # tried if claude fails

    # ── Pre-flight validation (optional) ────────────────────
    async def validate_input(self, context: AgentContext) -> None:
        if not context.prompt.strip():
            raise ValueError("Prompt cannot be empty")

    # ── Core logic ──────────────────────────────────────────
    async def execute(self, context: AgentContext) -> Dict[str, Any]:
        # 1. Report progress
        await context.emitter.emit_progress(
            session_id=context.session_id,
            agent_name=self.name,
            progress_pct=10,
            message="Analyzing prompt...",
        )

        # 2. Call LLM (async, with automatic fallback)
        content, model_used, metadata = await self.acall_llm(
            context,
            prompt=f"Do something cool with: {context.prompt}",
        )

        # 3. Report more progress
        await context.emitter.emit_progress(
            session_id=context.session_id,
            agent_name=self.name,
            progress_pct=80,
            message="Processing LLM response...",
        )

        # 4. Parse / transform the response
        result = {"raw": content, "model_used": model_used}

        # 5. Return output dict (available to next agent)
        return result
```

### Step 4 — Create `prompts.py` (recommended)

```python
# server/app/orchestrator/agents/my_cool_agent/prompts.py

SYSTEM_PROMPT = """\
You are an expert at ...
"""

USER_TEMPLATE = """\
User request:
\"\"\"
{prompt}
\"\"\"

Respond with ...
"""
```

### Step 5 — Register at startup

In `orchestrator/agents/__init__.py`:

```python
from app.orchestrator.engine.agent_registry import agent_registry
from app.orchestrator.agents.my_cool_agent import MyCoolAgent

agent_registry.register(MyCoolAgent())
```

### Step 6 — Add to a pipeline

Pipelines are built from **steps**. Each step can run one agent (sequential) or multiple agents (parallel):

```python
from app.orchestrator.schemas import PipelineConfig, PipelineStep

# Sequential-only pipeline
simple = PipelineConfig(
    name="simple",
    steps=[
        PipelineStep(agents=["intent_agent"]),
        PipelineStep(agents=["my_cool_agent"]),
    ],
    stop_on_failure=True,
)

# Pipeline with a parallel step
fast = PipelineConfig(
    name="fast",
    steps=[
        PipelineStep(agents=["intent_agent"]),
        PipelineStep(agents=["code_gen", "style_gen"], parallel=True),  # run together
        PipelineStep(agents=["deploy_agent"]),
    ],
    stop_on_failure=True,
)

# Backward-compatible: flat agent_names still works
legacy = PipelineConfig(
    name="legacy",
    agent_names=["intent_agent", "my_cool_agent"],
)
```

---

## 4. BaseAgent API Reference

| Property / Method | Required | Default | Description |
|---|---|---|---|
| `name` | **Yes** | — | Unique snake_case identifier |
| `description` | No | `""` | One-liner for registry UI |
| `version` | No | `"1.0.0"` | Semver string |
| `timeout_seconds` | No | `60.0` | Max execution time (seconds) |
| `agent_config` | No | `{}` | Arbitrary config dict |
| `agent_type` | No | `"simple"` | `"simple"` or `"graph"` (LangGraph) |
| `preferred_model` | No | `"openai"` | Primary LLM provider |
| `fallback_models` | No | `[]` | Fallback LLM providers |
| `graph_state_class` | No | `None` | TypedDict/Pydantic state class (graph agents) |
| `build_graph(ctx)` | Graph only | raises | Return compiled LangGraph StateGraph |
| `validate_input(ctx)` | No | no-op | Pre-flight check (raise `ValueError` to abort) |
| `on_cancel()` | No | no-op | Cleanup hook on timeout/cancel |
| `execute(ctx)` | **Yes** (simple) | — | Core logic. Returns `Dict[str, Any]` |
| `call_llm(ctx, prompt)` | — | — | Sync LLM call with fallback |
| `stream_llm(ctx, prompt)` | — | — | Streaming LLM call with fallback |
| `acall_llm(ctx, prompt)` | — | — | Async wrapper of `call_llm` |

---

## 5. AgentContext Reference

The `context` parameter passed to `execute()` is an `AgentContext` (a dict subclass with typed accessors):

| Key | Type | Description |
|---|---|---|
| `context.session_id` | `str` | Pipeline session ID (for logging & SSE) |
| `context.project_uid` | `str` | Project being built |
| `context.user_id` | `int` | Authenticated user |
| `context.prompt` | `str` | Original user prompt |
| `context.emitter` | `SSEEmitter` | For emitting progress events |
| `context.model_manager` | `ModelManager` | For LLM calls (prefer `self.call_llm()`) |
| `context.memory` | `AgentContextManager` | Read/write conversation memory & project context |
| `context.get_agent_output("agent_name")` | `dict` | Output from a previous agent |
| `context["agent_outputs"]` | `Dict[str, dict]` | All previous outputs |
| `context["metadata"]` | `dict` | Extra data from the API request |

---

## 6. Context Management (Memory & Project Context)

Agents can read/write conversation memory and project context via `context.memory`.
This wraps the existing `ConversationMemoryService` and `ContextHistoryService`.

### Reading context

```python
async def execute(self, context: AgentContext) -> Dict[str, Any]:
    memory = context.memory

    # Get conversation history (last N messages)
    history = await memory.get_conversation_history(max_messages=10)
    # Returns: [{"role": "human", "content": "..."}, {"role": "ai", "content": "..."}]

    # Get a specific context phase
    business = await memory.get_context_phase("business")
    # Returns: {"business_name": "...", "industry": "...", ...}

    # Get ALL project context (all phases merged)
    full_ctx = await memory.get_full_context()
    # Returns: {"business": {...}, "qa": {...}, "web": {...}}

    return {"analysis": "..."}
```

### Writing context

```python
async def execute(self, context: AgentContext) -> Dict[str, Any]:
    memory = context.memory

    # Save a new context phase (persisted to DB)
    await memory.save_context_phase("code_plan", {
        "architecture": "react_spa",
        "components": ["Header", "Hero", "Footer"],
        "estimated_files": 5,
    })

    # Add a message to conversation memory
    await memory.add_message("ai", "Generated code plan with 5 components")

    return {"plan": "..."}
```

### Available methods on `context.memory`

| Method | Description |
|---|---|
| `get_conversation_history(phase, max_messages)` | Recent conversation messages |
| `get_context_phase(phase)` | Read a specific phase ("business", "qa", etc.) |
| `get_full_context()` | All phases merged into one dict |
| `save_context_phase(phase, data)` | Persist a context phase |
| `add_message(role, content, phase)` | Append to conversation memory |

> **Note:** Memory access is async and handles errors gracefully (returns `{}` or `[]` on failure, logs warnings). Your agent won't crash if the memory service is temporarily unavailable.

---

## 7. LangGraph Agents

For complex agents with multi-step reasoning, conditional branching, or tool use,
you can use **LangGraph** instead of plain `execute()`.

### How it works

1. Set `agent_type = "graph"` on your agent
2. Define a state class (TypedDict or Pydantic)
3. Override `build_graph(context)` to return a compiled `StateGraph`
4. The orchestrator invokes the graph automatically — you don't call `execute()`

### Example: Graph-based agent

```python
from typing import TypedDict, Dict, Any, List
from app.orchestrator.agents.base_agent import BaseAgent, AgentContext

# 1. Define graph state
class CodePlanState(TypedDict):
    prompt: str
    session_id: str
    project_uid: str
    user_id: int
    agent_outputs: Dict[str, Any]
    metadata: Dict[str, Any]
    # Custom fields for your graph:
    intent: Dict[str, Any]
    plan: Dict[str, Any]
    components: List[str]


class CodePlanAgent(BaseAgent):
    @property
    def name(self) -> str:
        return "code_plan_agent"

    # 2. Set agent type to "graph"
    @property
    def agent_type(self) -> str:
        return "graph"

    @property
    def graph_state_class(self) -> type:
        return CodePlanState

    @property
    def timeout_seconds(self) -> float:
        return 120.0

    # 3. Build the LangGraph graph
    def build_graph(self, context: AgentContext) -> Any:
        from langgraph.graph import StateGraph, END

        def analyze_intent(state: CodePlanState) -> dict:
            intent = state.get("agent_outputs", {}).get("intent_agent", {})
            return {"intent": intent}

        def create_plan(state: CodePlanState) -> dict:
            # Use self.call_llm() for LLM calls
            content, _, _ = self.call_llm(
                context,
                f"Create a component plan for: {state['intent']}",
            )
            return {"plan": {"raw": content}}

        def extract_components(state: CodePlanState) -> dict:
            plan = state.get("plan", {})
            return {"components": ["Header", "Hero", "Footer"]}

        # Build graph
        builder = StateGraph(CodePlanState)
        builder.add_node("analyze", analyze_intent)
        builder.add_node("plan", create_plan)
        builder.add_node("extract", extract_components)

        builder.set_entry_point("analyze")
        builder.add_edge("analyze", "plan")
        builder.add_edge("plan", "extract")
        builder.add_edge("extract", END)

        return builder.compile()

    # execute() is NOT called for graph agents — the orchestrator
    # invokes build_graph() + graph.ainvoke() instead.
    async def execute(self, context: AgentContext) -> Dict[str, Any]:
        raise RuntimeError("Graph agent — use build_graph() instead")
```

### Graph state contract

The orchestrator injects these keys into the initial state automatically:

| Key | Type | Source |
|---|---|---|
| `prompt` | `str` | User's original prompt |
| `session_id` | `str` | Pipeline session ID |
| `project_uid` | `str` | Project identifier |
| `user_id` | `int` | Authenticated user |
| `agent_outputs` | `Dict` | Outputs from previous agents |
| `metadata` | `Dict` | Extra metadata |

You add your own fields to the state class. The graph's **final state dict** becomes the agent's output (available to downstream agents via `context.get_agent_output()`).

### When to use graph vs simple

| Use case | Type |
|---|---|
| Single LLM call + parse | `simple` |
| Linear prompt chain | `simple` |
| Conditional branching (if/else based on LLM output) | `graph` |
| Multi-step reasoning with loops | `graph` |
| Tool use / function calling | `graph` |
| Human-in-the-loop | `graph` |

---

## 8. Multi-Model Support

The orchestrator uses the project's `ModelManager` which supports multiple LLM providers with automatic fallback.

### Configuring your agent's model

```python
class MyAgent(BaseAgent):
    @property
    def preferred_model(self) -> str:
        return "claude"          # Uses Claude by default

    @property
    def fallback_models(self) -> List[str]:
        return ["openai"]        # Falls back to OpenAI if Claude is down
```

### Available providers

| Provider | Key | Model |
|---|---|---|
| OpenAI | `"openai"` | GPT-5.1 |
| Anthropic | `"claude"` | Claude (latest) |

> New providers are added in `app/utils/model_manager.py`. Your agent code doesn't change.

### Making LLM calls

```python
# Option 1: Async (recommended in execute())
content, model_used, metadata = await self.acall_llm(context, prompt)

# Option 2: Sync (only if you're in a sync context)
content, model_used, metadata = self.call_llm(context, prompt)

# Option 3: Streaming
for chunk in self.stream_llm(context, prompt):
    # process each chunk
    pass

# Option 4: Override model for a specific call
content, model_used, metadata = await self.acall_llm(
    context, prompt, model="openai"
)
```

### What `metadata` contains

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

## 9. SSE Progress Events

Agents should emit progress events so the frontend can show a live progress bar.

```python
async def execute(self, context: AgentContext) -> Dict[str, Any]:
    # Early progress
    await context.emitter.emit_progress(
        session_id=context.session_id,
        agent_name=self.name,
        progress_pct=10,
        message="Starting analysis...",
    )

    # ... do work ...

    # Mid progress
    await context.emitter.emit_progress(
        session_id=context.session_id,
        agent_name=self.name,
        progress_pct=50,
        message="Calling LLM...",
    )

    # ... more work ...

    await context.emitter.emit_progress(
        session_id=context.session_id,
        agent_name=self.name,
        progress_pct=90,
        message="Finalizing output...",
    )

    return {"result": "..."}
```

**Rules:**
- `progress_pct` is 0–100, scoped to **your agent** (not the whole pipeline).
- The orchestrator emits `agent_started` and `agent_completed` automatically — you only emit `agent_progress`.
- Events are delivered within 100ms to connected SSE clients.

---

## 10. Reading Previous Agent Outputs

Agents in **sequential steps** can read the output of any agent that ran in a prior step.
Agents in the **same parallel step** cannot see each other's outputs — only outputs from earlier steps.

```python
async def execute(self, context: AgentContext) -> Dict[str, Any]:
    # Get intent agent's output (from a previous step)
    intent = context.get_agent_output("intent_agent")
    project_type = intent.get("project_type", "unknown")
    has_backend = intent.get("has_backend", False)

    # Use it to customize your behaviour
    if has_backend:
        # generate backend code too
        ...

    return {"code": "..."}
```

**Tip:** In `validate_input()`, check that required upstream outputs exist:

```python
async def validate_input(self, context: AgentContext) -> None:
    intent = context.get_agent_output("intent_agent")
    if not intent:
        raise ValueError("CodeGenAgent requires intent_agent to run first")
```

> **Parallel caveat:** If your agent is in `PipelineStep(agents=["a", "b"], parallel=True)`,
> agent `"a"` and `"b"` run at the same time.  Neither can read the other's output.
> Only agents from **earlier steps** are visible.

---

## 11. Parallel Execution & Concurrency

### How pipeline steps work

A pipeline is a list of **steps**. Each step has:
- `agents: List[str]` — which agents to run
- `parallel: bool` — if `True`, run them concurrently

```python
steps=[
    PipelineStep(agents=["intent_agent"]),                         # Step 1: sequential
    PipelineStep(agents=["code_gen", "style_gen"], parallel=True), # Step 2: parallel
    PipelineStep(agents=["deploy_agent"]),                         # Step 3: sequential
]
```

Execution order:
1. `intent_agent` runs alone → completes → output saved
2. `code_gen` and `style_gen` start **simultaneously** (both can read `intent_agent`'s output)
3. After both finish → `deploy_agent` runs (can read all prior outputs)

### Writing parallel-safe agents

| Rule | Why |
|------|-----|
| Don't modify `context["agent_outputs"]` for other agents | Shared state corruption |
| Don't depend on agents in the **same** parallel step | They haven't finished yet |
| Keep your agent **stateless** (no instance variables between runs) | Multiple pipelines may reuse the same agent instance |
| Use `await asyncio.sleep(0)` in tight loops | Yields to other parallel agents |

### Concurrency: 100 parallel users

The orchestrator uses an `asyncio.Semaphore(100)` to limit concurrent pipelines.
This means up to 100 users can run their pipelines simultaneously. Each pipeline
runs its steps independently.

Your agent code does **not** need to handle concurrency — the orchestrator manages it.
Just make sure your agent is **stateless** (use the `context` dict, not `self.*` for state).

### Example: stateless agent

```python
class MyAgent(BaseAgent):
    # ✅ GOOD — no instance state
    async def execute(self, context: AgentContext) -> Dict[str, Any]:
        result = await self.acall_llm(context, context.prompt)
        return {"output": result[0]}

    # ❌ BAD — instance state leaks between concurrent pipelines
    # self.last_result = result  # DON'T DO THIS
```

---

## 12. Timeout & Cancellation

### Timeout

The orchestrator enforces `self.timeout_seconds` per agent. If your agent exceeds this:

1. The `execute()` coroutine is **cancelled** (`asyncio.CancelledError`).
2. `on_cancel()` is called for cleanup.
3. An `agent_failed` SSE event is emitted with `reason: "timeout"`.
4. The pipeline stops (if `stop_on_failure=True`).

**Set a realistic timeout:**

```python
@property
def timeout_seconds(self) -> float:
    return 120.0  # 2 minutes — plenty for an LLM call + post-processing
```

### Handling cancellation

If your agent allocates external resources (temp files, subprocesses, DB connections), clean up in `on_cancel()`:

```python
async def on_cancel(self) -> None:
    if self._temp_dir and self._temp_dir.exists():
        shutil.rmtree(self._temp_dir)
    logger.info(f"{self.name}: cleaned up temp resources")
```

### Long-running loops

If your agent does iterative work (e.g., processing files in a loop), check for cancellation periodically:

```python
import asyncio

async def execute(self, context: AgentContext) -> Dict[str, Any]:
    for i, file in enumerate(files):
        # Let asyncio check for cancellation between iterations
        await asyncio.sleep(0)

        # Process file...
```

---

## 13. Testing Your Agent

### Unit test template

```python
# server/app/orchestrator/agents/my_cool_agent/tests/test_agent.py

import pytest
from unittest.mock import AsyncMock, MagicMock, patch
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
        '{"result": "test"}',
        "openai",
        {"execution_time": 1.0},
    )

    return AgentContext({
        "session_id": "test_session_001",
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
    assert agent.preferred_model in ("openai", "claude")


@pytest.mark.asyncio
async def test_execute_success(agent, mock_context):
    result = await agent.execute(mock_context)
    assert isinstance(result, dict)
    # Assert your expected output keys
    assert "raw" in result


@pytest.mark.asyncio
async def test_validate_input_empty_prompt(agent, mock_context):
    mock_context["prompt"] = ""
    with pytest.raises(ValueError):
        await agent.validate_input(mock_context)
```

### Running tests

```bash
cd server
python -m pytest app/orchestrator/agents/my_cool_agent/tests/ -v
```

---

## 14. Registration & Pipeline Config

### Where to register

Register your agent at application startup. The recommended place is in `orchestrator/agents/__init__.py`:

```python
# orchestrator/agents/__init__.py

from .base_agent import BaseAgent
from .intent_agent import IntentAgent
from .my_cool_agent import MyCoolAgent  # ← add import


def register_all_agents():
    """Called once at app startup."""
    from app.orchestrator.engine.agent_registry import agent_registry

    agent_registry.register(IntentAgent())
    agent_registry.register(MyCoolAgent())     # ← add registration
```

### Pipeline configuration

Pipelines define which agents run, in what order, and whether steps run in parallel:

```python
from app.orchestrator.schemas import PipelineConfig, PipelineStep

# Simple pipeline
INTENT_ONLY = PipelineConfig(
    name="intent_only",
    steps=[PipelineStep(agents=["intent_agent"])],
)

# Full generation pipeline with a parallel step
FULL_GENERATION = PipelineConfig(
    name="full_generation",
    steps=[
        PipelineStep(agents=["intent_agent"]),
        PipelineStep(agents=["context_agent"]),
        PipelineStep(agents=["code_gen_agent", "style_gen_agent"], parallel=True),
        PipelineStep(agents=["deploy_agent"]),
    ],
    stop_on_failure=True,  # abort if any agent fails
)
```

---

## 15. Design Patterns & Best Practices

### ✅ DO

| Practice | Why |
|---|---|
| Keep `execute()` focused on **one responsibility** | Easier to test, debug, and replace |
| Put all LLM prompts in a separate `prompts.py` | Version control, A/B testing, no prompt drift |
| Use `acall_llm()` instead of raw ModelManager | Automatic fallback + async-safe |
| Emit progress at ≥3 points (10%, 50%, 90%) | Frontend shows meaningful progress |
| Set `timeout_seconds` to 2× your expected max | Prevents false positives on slow networks |
| Validate upstream outputs in `validate_input()` | Fail fast with a clear error message |
| Keep your agent **stateless** (no `self.*` for run state) | Concurrent pipelines may reuse the instance |
| Log with `logger.info / .warning / .error` | Logs are correlated by session_id automatically |
| Parse LLM JSON with `try/except` | LLMs hallucinate invalid JSON sometimes |

### ❌ DON'T

| Anti-pattern | Why it's bad |
|---|---|
| Instantiate your own `ChatOpenAI` / `ChatAnthropic` | Bypasses fallback, duplicates API keys, no logging |
| `import time; time.sleep(30)` | Blocks the event loop — use `asyncio.sleep()` |
| Catch `asyncio.CancelledError` silently | Prevents timeout enforcement, creates zombies |
| Write to the filesystem without cleanup in `on_cancel()` | Leaked temp files fill the disk |
| Put prompts as inline f-strings in `execute()` | Impossible to review / version / A/B test |
| Return `None` from `execute()` | Downstream agents expect a dict |
| Modify `context["agent_outputs"]` for other agents' keys | Shared state corruption — only add YOUR output |

---

## 16. Anti-Patterns (What NOT to Do)

### ❌ Don't block the event loop

```python
# BAD — blocks every other coroutine for 30 seconds
import time
time.sleep(30)

# GOOD
import asyncio
await asyncio.sleep(30)
```

### ❌ Don't swallow cancellation

```python
# BAD — timeout can never kill this agent
try:
    result = await some_long_operation()
except asyncio.CancelledError:
    pass  # swallowed!

# GOOD — let it propagate (orchestrator handles it)
try:
    result = await some_long_operation()
except asyncio.CancelledError:
    await self.cleanup()
    raise  # re-raise!
```

### ❌ Don't hard-code model names in execute()

```python
# BAD
from langchain_openai import ChatOpenAI
model = ChatOpenAI(model="gpt-5.1", openai_api_key="sk-...")

# GOOD — uses BaseAgent's multi-model support
content, model_used, meta = await self.acall_llm(context, prompt)
```

---

## 17. Complete Example: Intent Agent

This is the proof-of-concept agent shipped with the orchestrator. Study it as a reference:

```
agents/intent_agent/
├── __init__.py
├── agent.py      ← main implementation
└── prompts.py    ← LLM prompts
```


## Checklist Before Merging

- [ ] Agent has a unique `name` (snake_case)
- [ ] `timeout_seconds` is set to a realistic value
- [ ] `preferred_model` and `fallback_models` are configured
- [ ] `execute()` returns a `dict` (never `None`)
- [ ] Progress events emitted at ≥3 points
- [ ] `validate_input()` checks required upstream outputs
- [ ] `on_cancel()` cleans up external resources (if any)
- [ ] Prompts are in a separate `prompts.py` file
- [ ] Unit tests exist and pass
- [ ] Agent is registered in `register_all_agents()`
- [ ] No blocking `time.sleep()` calls
- [ ] No swallowed `CancelledError`
- [ ] No hard-coded API keys or model instantiation
