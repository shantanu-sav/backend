# Agent Development Guide

> **Audience:** Backend developers building new agents for the Vibe Coder orchestrator pipeline.
> **Last updated:** 2026-03-06

---

## Table of Contents

1. [Architecture Overview](#1-architecture-overview)
2. [Folder Structure](#2-folder-structure)
3. [Step-by-Step: Creating a New Agent](#3-step-by-step-creating-a-new-agent)
4. [BaseAgent API Reference](#4-baseagent-api-reference)
5. [AgentContext Reference](#5-agentcontext-reference)
6. [Context Management (Memory & Project Context)](#6-context-management-memory--project-context)
7. [LangGraph Architecture](#7-langgraph-architecture)
8. [Multi-Model Support](#8-multi-model-support)
9. [SSE Progress Events](#9-sse-progress-events)
10. [Reading Previous Agent Outputs](#10-reading-previous-agent-outputs)
11. [Parallel Execution & Concurrency](#11-parallel-execution--concurrency)
12. [Timeout & Cancellation](#12-timeout--cancellation)
13. [Testing Your Agent](#13-testing-your-agent)
14. [Registration & Pipeline Config](#14-registration--pipeline-config)
15. [Pipeline Routing System](#15-pipeline-routing-system)
16. [API Endpoint & Reconnect](#16-api-endpoint--reconnect)
17. [Design Patterns & Best Practices](#17-design-patterns--best-practices)
18. [Anti-Patterns (What NOT to Do)](#18-anti-patterns-what-not-to-do)
19. [Complete Example](#19-complete-example)

---

## 1. Architecture Overview

The orchestrator runs pipelines via **Celery workers** and exposes a single streaming endpoint at `POST /orchestration/run`. The endpoint uses the shared `GenerateRequest` schema (same as `/vibe/generate/stream`) with optional orchestration fields.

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
- **`session_id == project_uid`** — there is no separate session identifier. The project UID *is* the session ID. This gives O(1) Redis lookups and lets clients reconnect with just `project_uid`.
- The API uses the shared **`GenerateRequest`** schema (from `app/schemas/v1/generate.py`). Orchestration-specific fields (`agent_names`, `pipeline_name`, `stop_on_failure`, `metadata`, `last_event_id`) are optional on the same model.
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
│   ├── graph_state.py               # Enhanced PipelineState with routing fields
│   ├── graph_builder.py             # Build LangGraph with routing support
│   ├── timeout.py                   # Per-agent timeout enforcement
│   ├── agent_factory.py             # Agent factory & registration
│   └── session_manager.py           # Redis-backed session lifecycle
├── events/
│   ├── __init__.py
│   ├── emitter.py                   # SSE fan-out to connected clients
│   └── models.py                    # AgentEvent, EventType definitions
├── agents/                          # ← YOUR AGENT CODE GOES HERE
│   ├── __init__.py
│   ├── base_agent.py                # Abstract base class (DO NOT MODIFY)
│   ├── AGENT_DEVELOPMENT_GUIDE.md   # This file
│   └── intent_agent/                # Example agent (proof-of-concept)
│       ├── __init__.py
│       ├── agent.py
│       └── prompts.py
├── pipelines/                       # ← PIPELINE SYSTEM
│   ├── __init__.py                  # Exports PipelineRegistry, BasePipeline
│   ├── base.py                      # BasePipeline abstract class
│   ├── registry.py                  # PipelineRegistry singleton
│   ├── definitions/                 # Pre-defined pipeline templates
│   │   ├── __init__.py
│   │   ├── website_full.py          # Complete website build pipeline
│   │   ├── landing_page.py          # Simple landing page pipeline
│   │   └── feature_add.py           # Feature addition pipeline
│   └── routing/                     # Routing logic for dynamic execution
│       ├── __init__.py
│       └── conditions.py            # Routing functions (fan-out, conditional, sync)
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

### Agent Factory Pattern

The orchestrator uses an **AgentFactory** (located in `engine/agent_factory.py`) to manage agents:

**Key concepts:**
- Register **agent classes**, not instances
- Agents are created lazily (on first use) and cached as singletons
- Type-safe: IDE autocomplete works when registering agents
- Simple: ~140 lines vs 158 lines for the old registry

**How it works:**
```python
# At startup (in agents/__init__.py)
from ..engine.agent_factory import agent_factory
from .my_agent import MyAgent

agent_factory.register("my_agent", MyAgent)  # Register class
```

```python
# At runtime (orchestrator uses it)
agent = agent_factory.get("my_agent")  # Creates instance on first call
# Subsequent calls return the same cached instance
```

**Benefits:**
- ✅ Cleaner than the old agent registry
- ✅ Type-safe registration (pass classes, not strings)
- ✅ Lazy loading (agents created only when needed)
- ✅ Singleton pattern (one instance per agent type)
- ✅ Easy testing (`.reset()` clears instances)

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

**Important**: All agents are **LangGraph-based** and must implement `build_graph()` to return a compiled StateGraph. The orchestrator invokes your graph automatically.

```python
# server/app/orchestrator/agents/my_cool_agent/agent.py

import logging
from typing import Any, Dict, List, TypedDict
from langgraph.graph import StateGraph, END

from app.orchestrator.agents.base_agent import BaseAgent, AgentContext, AgentType

logger = logging.getLogger(__name__)


# 1. Define your graph state
class MyCoolAgentState(TypedDict):
    # Required keys (from orchestrator)
    prompt: str
    session_id: str
    project_uid: str
    user_id: int
    agent_outputs: Dict[str, Any]
    metadata: Dict[str, Any]
    # Your custom keys
    analysis: str
    result: Dict[str, Any]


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
        return 90.0                           # 1.5 min (default is 60s)

    @property
    def agent_type(self) -> AgentType:
        return AgentType.SINGLE_PASS          # one-shot LLM call

    # ── Multi-model ─────────────────────────────────────────
    @property
    def preferred_llm(self) -> LLMConfig:
        return {"llm_type": "claude", "model_name": "claude-3-5-sonnet-20241022"}

    @property
    def fallback_llms(self) -> List[LLMConfig]:
        return [{"llm_type": "openai", "model_name": "gpt-4o"}]

    # ── Graph state ─────────────────────────────────────────
    @property
    def graph_state_class(self) -> type:
        return MyCoolAgentState

    # ── Pre-flight validation (optional) ────────────────────
    async def validate_input(self, context: AgentContext) -> None:
        if not context.prompt.strip():
            raise ValueError("Prompt cannot be empty")

    # ── Core logic: build LangGraph ────────────────────────
    def build_graph(self, context: AgentContext) -> Any:
        """Build and return compiled StateGraph."""
        
        # Define graph nodes
        async def analyze_node(state: MyCoolAgentState) -> dict:
            await context.emitter.emit_progress(
                session_id=state["session_id"],
                agent_name=self.name,
                progress_pct=50,
                message="Calling LLM...",
            )
            
            content, model_used, _ = await self.acall_llm(
                context,
                prompt=f"Analyze: {state['prompt']}",
            )
            return {"analysis": content}
        
        async def generate_node(state: MyCoolAgentState) -> dict:
            await context.emitter.emit_progress(
                session_id=state["session_id"],
                agent_name=self.name,
                progress_pct=80,
                message="Processing results...",
            )
            
            result = {
                "raw": state["analysis"],
                "project_uid": state["project_uid"],
            }
            return {"result": result}
        
        # Build graph
        workflow = StateGraph(MyCoolAgentState)
        workflow.add_node("analyze", analyze_node)
        workflow.add_node("generate", generate_node)
        
        workflow.set_entry_point("analyze")
        workflow.add_edge("analyze", "generate")
        workflow.add_edge("generate", END)
        
        return workflow.compile()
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

In `orchestrator/agents/__init__.py`, add your agent to `setup_agents()`:

```python
from .my_cool_agent import MyCoolAgent

def setup_agents():
    """Register all agent classes at startup."""
    from ..engine.agent_factory import agent_factory
    from .my_cool_agent import MyCoolAgent
    # from .another_agent import AnotherAgent  # Add more as needed
    
    agent_factory.register("my_cool_agent", MyCoolAgent)
    # agent_factory.register("another_agent", AnotherAgent)
```

### Step 6 — Add to a pipeline

Pipelines are built from **steps**. Each step can run one agent (sequential) or multiple agents (parallel):

```python
from app.orchestrator.schemas import PipelineConfig, PipelineStep

# Sequential-only pipeline
simple = PipelineConfig(
    name="simple",
    steps=[
        PipelineStep(agents=["analysis_agent"]),
        PipelineStep(agents=["generation_agent"]),
    ],
    stop_on_failure=True,
)

# Pipeline with a parallel step
fast = PipelineConfig(
    name="fast",
    steps=[
        PipelineStep(agents=["analysis_agent"]),
        PipelineStep(agents=["code_gen", "style_gen"], parallel=True),  # run together
        PipelineStep(agents=["deploy_agent"]),
    ],
    stop_on_failure=True,
)

# Backward-compatible: flat agent_names still works
legacy = PipelineConfig(
    name="legacy",
    agent_names=["analysis_agent", "generation_agent"],
)
```

---

## 4. BaseAgent API Reference

| Property / Method | Required | Default | Description |
|---|---|---|---|
| `name` | **Yes** | — | Unique snake_case identifier |
| `description` | No | `""` | One-liner for UI/logging |
| `version` | No | `"1.0.0"` | Semver string |
| `timeout_seconds` | No | `60.0` | Max execution time in seconds (see [Timeout Configuration](#timeout-configuration)) |
| `agent_config` | No | `{}` | Arbitrary config dict |
| `agent_type` | No | `AgentType.SINGLE_PASS` | Execution strategy: `SINGLE_PASS`, `SHALLOW_REACT`, `TEMPLATE_BACKED`, `DETERMINISTIC`, `DEEPAGENT` |
| `preferred_llm` | **Yes** | — | Primary LLM config: `{"llm_type": "openai", "model_name": "gpt-4o"}` |
| `fallback_llms` | No | `[]` | List of fallback LLM configs |
| `graph_state_class` | No | `None` | TypedDict/Pydantic state class for your graph |
| `build_graph(ctx)` | **Yes** | — | Return compiled LangGraph StateGraph |
| `validate_input(ctx)` | No | no-op | Pre-flight check (raise `ValueError` to abort) |
| `on_cancel()` | No | no-op | Cleanup hook on timeout/cancel |
| `call_llm(ctx, prompt)` | — | — | Sync LLM call with fallback (use in graph nodes) |
| `stream_llm(ctx, prompt)` | — | — | Streaming LLM call with fallback |
| `acall_llm(ctx, prompt)` | — | — | Async LLM call (recommended in graph nodes) |
| `create_node_with_context(ctx, fn)` | — | — | Wrap node function to inject context |

### Agent Types

The `agent_type` property defines the **execution strategy** (not whether the agent uses LangGraph — ALL agents use LangGraph). This is informational metadata about your agent's behavior pattern.

| Type | Use Case | Graph Pattern |
|---|---|---|
| `SINGLE_PASS` | One LLM call → structured output | Linear: prompt → LLM → parse → END |
| `SHALLOW_REACT` | Tool-use loop with iteration limit | Loop with max N iterations, tools per iteration |
| `TEMPLATE_BACKED` | Template matching with AI fallback | Conditional: try template, if fails → LLM |
| `DETERMINISTIC` | Pure code execution, no AI | No LLM nodes, only code logic |
| `DEEPAGENT` | Deep reasoning with multiple iterations | Complex multi-step reasoning graph |

**Example:**
```python
from app.orchestrator.agents.base_agent import BaseAgent, AgentType

class MyAgent(BaseAgent):
    @property
    def agent_type(self) -> AgentType:
        return AgentType.SINGLE_PASS  # Default, one-shot pattern
    
    def build_graph(self, context):
        # ALL agents implement build_graph() - agent_type is just metadata
        # about what pattern your graph uses
        ...
```

**Default:** If you don't override `agent_type`, it defaults to `AgentType.SINGLE_PASS`. This property is informational and doesn't affect execution — it's used for logging, monitoring, and documentation.

---

### Timeout Configuration

Every agent has a **timeout** — the maximum wall-clock time before the orchestrator kills it. Set this by overriding the `timeout_seconds` property.

**Default:** `60.0` seconds (1 minute)

**How to set a custom timeout:**

```python
class MyAgent(BaseAgent):
    @property
    def timeout_seconds(self) -> float:
        return 120.0  # 2 minutes
```

**Choosing the right timeout value:**

| Agent Workload | Recommended Timeout | Example |
|---|---|---|
| Single LLM call + simple parsing | 60-90 seconds | Intent analysis, validation |
| Multiple LLM calls (sequential) | 90-180 seconds | Multi-step reasoning, chain-of-thought |
| LLM + external API calls | 120-240 seconds | Code generation + compilation check |
| Heavy processing (file I/O, parsing) | 180-300 seconds | Large codebase analysis |
| Complex loops or iterations | 300+ seconds | Deep reasoning, extensive tool use |

**Best practices:**
- Set timeout to **2-3× your expected max execution time** (accounts for slow networks, API delays)
- Test your agent under load to measure actual execution time
- Consider worst-case scenarios (slow LLM responses, retries)
- Too short → false timeouts frustrate users
- Too long → zombie agents waste server resources

**What happens on timeout:**
1. The graph invocation is cancelled (`asyncio.TimeoutError`)
2. Your `on_cancel()` hook is called for cleanup
3. An `agent_failed` SSE event is emitted
4. Pipeline stops if `stop_on_failure=True`

See [Section 12: Timeout & Cancellation](#12-timeout--cancellation) for detailed timeout handling.

---

## 5. AgentContext Reference

The `context` parameter passed to `execute()` is an `AgentContext` (a dict subclass with typed accessors):

| Key | Type | Description |
|---|---|---|
| `context.session_id` | `str` | Pipeline session ID — **always equals `project_uid`** (no separate identifier) |
| `context.project_uid` | `str` | Project being built (same value as `session_id`) |
| `context.user_id` | `int` | Authenticated user |
| `context.prompt` | `str` | Original user prompt |
| `context.emitter` | `SSEEmitter` | For emitting progress events |
| `context.model_manager` | `ModelManager` | For LLM calls (prefer `self.call_llm()`) |
| `context.memory` | `AgentContextManager` | Read/write conversation memory & project context |
| `context.phases` | `PhaseHelper` | **NEW:** Orchestrator phase management (fetch/store phase contexts) |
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

### 6.1 Phase Management (NEW)

Agents can now use **phase-based context management** via `context.phases` for efficient orchestrator phase tracking.

**Phase System:**
- 13 orchestrator phases: INTENT → BUSINESS → DESIGN → CONTENT → SEO → INTEGRATION → DATABASE → FRONTEND → BACKEND → TESTING → DEPLOYMENT → REVIEW
- Automatic dependency management (e.g., FRONTEND depends on BUSINESS, DESIGN, CONTENT)
- Phase execution tracking (timing, status, metadata)

#### Using phases in agents

```python
from app.orchestrator.phases import AgentPhase

async def execute(self, context: AgentContext) -> Dict[str, Any]:
    # Fetch upstream phase contexts (automatic dependency resolution)
    upstream = await context.phases.fetch_dependencies(
        phase=AgentPhase.FRONTEND,
        include_current=False
    )
    # Returns: {
    #   "business": {"business_name": "...", ...},
    #   "architecture": {"color_scheme": "...", ...},
    #   "content": {"hero_text": "...", ...}
    # }
    
    # Use upstream context
    design = upstream.get("architecture", {})
    colors = design.get("color_scheme", "default")
    
    # ... do agent work ...
    result = {
        "files": ["App.tsx", "index.html"],
        "used_colors": colors
    }
    
    # Store output for downstream agents
    await context.phases.store(
        phase=AgentPhase.FRONTEND,
        context_data=result,
        agent_name=self.name,
        metadata={"model": "gpt-4", "tokens": 1500}
    )
    
    return result
```

#### Available methods on `context.phases`

| Method | Description |
|---|---|
| `fetch(phase)` | Fetch a specific phase context |
| `fetch_dependencies(phase, include_current)` | Fetch phase + all dependencies (parallel) |
| `store(phase, context_data, agent_name, metadata)` | Store phase output |
| `fetch_all()` | Fetch all phase contexts for project |

#### Phase definitions (AgentPhase enum)

```python
from app.orchestrator.phases import AgentPhase

# Pre-code phases
AgentPhase.INTENT
AgentPhase.BUSINESS
AgentPhase.DESIGN
AgentPhase.CONTENT
AgentPhase.SEO
AgentPhase.INTEGRATION
AgentPhase.DATABASE

# Code generation phases
AgentPhase.FRONTEND
AgentPhase.BACKEND

# Post-code phases
AgentPhase.TESTING
AgentPhase.DEPLOYMENT
AgentPhase.REVIEW
```

> **When to use `context.phases` vs `context.memory`:**
> - `context.phases` - For orchestrator agent phases (DESIGN, FRONTEND, etc.)
> - `context.memory` - For conversation history and general project context (business, qa, web)
> 
> Both systems work together - phases are for agent execution flow, memory is for conversational context.

---

## 7. LangGraph Architecture

**ALL agents are LangGraph-based.** Every agent must implement `build_graph()` to return a compiled StateGraph.

### How it works

1. Define a state class (TypedDict or Pydantic) with required + custom fields
2. Implement `build_graph(context)` to return a compiled `StateGraph`
3. Create graph nodes (functions that transform state)
4. The orchestrator invokes your graph with initial state and extracts final state as output

### Example: Agent with multi-step graph

```python
from typing import TypedDict, Dict, Any, List
from langgraph.graph import StateGraph, END
from app.orchestrator.agents.base_agent import BaseAgent, AgentContext, AgentType

# 1. Define graph state
class CodePlanState(TypedDict):
    # Required keys (injected by orchestrator)
    prompt: str
    session_id: str
    project_uid: str
    user_id: int
    agent_outputs: Dict[str, Any]
    metadata: Dict[str, Any]
    # Custom fields for your graph
    intent: Dict[str, Any]
    plan: Dict[str, Any]
    components: List[str]


class CodePlanAgent(BaseAgent):
    @property
    def name(self) -> str:
        return "code_plan_agent"

    @property
    def agent_type(self) -> AgentType:
        return AgentType.SINGLE_PASS  # Metadata about pattern

    @property
    def graph_state_class(self) -> type:
        return CodePlanState

    @property
    def timeout_seconds(self) -> float:
        return 120.0

    def build_graph(self, context: AgentContext) -> Any:
        """Build and return compiled StateGraph."""
        
        # Node 1: Read previous agent output
        def analyze_intent(state: CodePlanState) -> dict:
            intent = state.get("agent_outputs", {}).get("intent_agent", {})
            return {"intent": intent}

        # Node 2: Call LLM (use async acall_llm in real implementation)
        async def create_plan(state: CodePlanState) -> dict:
            content, _, _ = await self.acall_llm(
                context,
                f"Create a component plan for: {state['intent']}",
            )
            return {"plan": {"raw": content}}

        # Node 3: Extract structured data
        def extract_components(state: CodePlanState) -> dict:
            # Parse plan and extract components
            return {"components": ["Header", "Hero", "Footer"]}

        # Build graph
        workflow = StateGraph(CodePlanState)
        workflow.add_node("analyze", analyze_intent)
        workflow.add_node("plan", create_plan)
        workflow.add_node("extract", extract_components)

        workflow.set_entry_point("analyze")
        workflow.add_edge("analyze", "plan")
        workflow.add_edge("plan", "extract")
        workflow.add_edge("extract", END)

        return workflow.compile()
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

### Graph patterns by complexity

| Use case | Graph Pattern |
|---|---|
| Single LLM call + parse | Linear: start → llm_node → parse_node → END |
| Linear prompt chain | Chain: node1 → node2 → node3 → END |
| Conditional branching (if/else) | Conditional edges based on state |
| Multi-step reasoning with loops | Loop with conditional exit |
| Tool use / function calling | ReAct loop: think → use_tool → observe → (repeat or END) |
| Human-in-the-loop | Breakpoint + interrupt + resume |

---

## 8. Multi-Model Support

The orchestrator uses the project's `ModelManager` which supports multiple LLM providers with automatic fallback. Every agent **must** implement `preferred_llm` property and **optionally** implement `fallback_llms` property.

### Configuring your agent's model

**Required:** Implement the `preferred_llm` property to specify which LLM your agent uses:

```python
from typing import List
from ..base_agent import BaseAgent, LLMConfig

class MyAgent(BaseAgent):
    @property
    def preferred_llm(self) -> LLMConfig:
        """Primary LLM for this agent."""
        return {"llm_type": "openai", "model_name": "gpt-4o"}

    @property
    def fallback_llms(self) -> List[LLMConfig]:
        """Optional fallback chain."""
        return [
            {"llm_type": "claude", "model_name": "claude-3-5-sonnet-20241022"},
            {"llm_type": "openai", "model_name": "gpt-4o-mini"}
        ]
```

### Available providers

| Provider | `llm_type` | Default Model | Common Models |
|----------|-----------|---------------|---------------|
| **OpenAI** | `"openai"` | `gpt-5.1` | `"gpt-4o"`, `"gpt-4o-mini"`, `"gpt-5.1"` |
| **Anthropic Claude** | `"claude"` | `claude-sonnet-4-5-20250929` | `"claude-3-5-sonnet-20241022"`, `"claude-sonnet-4-5-20250929"` |

**Adding new providers:** New providers are added in [app/utils/model_manager.py](../../../utils/model_manager.py). Create a new provider class inheriting from `BaseProvider` and register it in `ModelManager.__init__()`.

### Real-world examples

**Example 1: IntentAgent (multi-model fallback)**
```python
class IntentAgent(BaseAgent):
    @property
    def preferred_llm(self) -> LLMConfig:
        return {"llm_type": "openai", "model_name": "gpt-4o"}

    @property
    def fallback_llms(self) -> List[LLMConfig]:
        return [
            {"llm_type": "claude", "model_name": "claude-3-5-sonnet-20241022"},
            {"llm_type": "openai", "model_name": "gpt-4o-mini"}
        ]
```

**Example 2: FrontendAgent (Claude primary, OpenAI fallback)**
```python
class FrontendAgent(BaseAgent):
    @property
    def preferred_llm(self) -> LLMConfig:
        return {"llm_type": "claude", "model_name": "claude-3-5-sonnet-20241022"}

    @property
    def fallback_llms(self) -> List[LLMConfig]:
        return [{"llm_type": "openai", "model_name": "gpt-4o"}]
```

**Example 3: Simple agent (no fallback)**
```python
class SEOAgent(BaseAgent):
    @property
    def preferred_llm(self) -> LLMConfig:
        return {"llm_type": "openai", "model_name": "gpt-4o"}
    
    # fallback_llms is optional - defaults to empty list
```

### Making LLM calls

The `BaseAgent` provides three helper methods for making LLM calls. These methods automatically use your `preferred_llm` and fall back to `fallback_llms` if needed.

```python
# Option 1: Async call (recommended in execute())
content, model_used, metadata = await self.acall_llm(context, prompt)

# Option 2: Sync call (only if you're in a sync context)
content, model_used, metadata = self.call_llm(context, prompt)

# Option 3: Streaming (sync)
for chunk in self.stream_llm(context, prompt):
    # Process each chunk as it arrives
    emit_to_frontend(chunk)

# Option 4: Override llm_type for a specific call
# Note: This overrides llm_type but uses model_name from preferred_llm
content, model_used, metadata = await self.acall_llm(
    context, prompt, model="openai"  # Use OpenAI instead of preferred
)
```

**Important:** The `model` parameter overrides the **llm_type** (provider), not the model_name. The model_name still comes from your `preferred_llm` configuration.

**How automatic fallback works:**

1. Tries `preferred_llm` first (e.g., `{"llm_type": "openai", "model_name": "gpt-4o"}`)
2. If it fails, tries each model in `fallback_llms` in order
3. If all fail, raises an exception
4. Returns `(content, model_used, metadata)` where `model_used` is the provider that succeeded

```python
def build_graph(self, context: AgentContext) -> StateGraph:
    async def process_node(state: Dict[str, Any]) -> Dict[str, Any]:
        prompt = f"Analyze this: {state['prompt']}"
        
        # This will try:
        # 1. OpenAI gpt-4o (preferred)
        # 2. Claude claude-3-5-sonnet-20241022 (fallback 1)
        # 3. OpenAI gpt-4o-mini (fallback 2)
        content, provider, metadata = await self.acall_llm(context, prompt)
        
        logger.info(f"Used {provider} - took {metadata['execution_time']:.2f}s")
        
        return {"analysis": content}
    
    # Build graph...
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

Agents should emit progress events from within graph nodes so the frontend can show a live progress bar.

```python
def build_graph(self, context: AgentContext) -> Any:
    async def early_node(state) -> dict:
        await context.emitter.emit_progress(
            session_id=state["session_id"],
            agent_name=self.name,
            progress_pct=25,
            message="Starting analysis...",
        )
        # ... work ...
        return {"step1": "done"}
    
    async def mid_node(state) -> dict:
        await context.emitter.emit_progress(
            session_id=state["session_id"],
            agent_name=self.name,
            progress_pct=50,
            message="Calling LLM...",
        )
        result = await self.acall_llm(context, state["prompt"])
        return {"llm_result": result[0]}
    
    async def final_node(state) -> dict:
        await context.emitter.emit_progress(
            session_id=state["session_id"],
            agent_name=self.name,
            progress_pct=90,
            message="Finalizing output...",
        )
        return {"final": state["llm_result"]}
    
    workflow = StateGraph(MyState)
    # ... add nodes, edges ...
    return workflow.compile()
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
def build_graph(self, context: AgentContext) -> Any:
    async def process_node(state: MyState) -> dict:
        # Access previous agent output from state
        analysis = state.get("agent_outputs", {}).get("analysis_agent", {})
        project_type = analysis.get("project_type", "unknown")
        has_backend = analysis.get("has_backend", False)

        # Use it to customize your behaviour
        if has_backend:
            # generate backend code too
            ...

        return {"code": "..."}
    
    workflow = StateGraph(MyState)
    workflow.add_node("process", process_node)
    # ...
    return workflow.compile()
```

**Tip:** In `validate_input()`, check that required upstream outputs exist:

```python
async def validate_input(self, context: AgentContext) -> None:
    # Check before graph builds
    analysis = context.get_agent_output("analysis_agent")
    if not analysis:
        raise ValueError("CodeGenAgent requires analysis_agent to run first")
```

> **Parallel caveat:** If your agent is in `PipelineStep(agents=["a", "b"], parallel=True)`,
> agent `"a"` and `"b"` run at the same time.  Neither can read the other's output.
> Only agents from **earlier steps** are visible in the state's `agent_outputs`.

---

## 11. Parallel Execution & Concurrency

### How pipeline steps work

A pipeline is a list of **steps**. Each step has:
- `agents: List[str]` — which agents to run
- `parallel: bool` — if `True`, run them concurrently

```python
steps=[
    PipelineStep(agents=["analysis_agent"]),                       # Step 1: sequential
    PipelineStep(agents=["code_gen", "style_gen"], parallel=True), # Step 2: parallel
    PipelineStep(agents=["deploy_agent"]),                         # Step 3: sequential
]
```

Execution order:
1. `analysis_agent` runs alone → completes → output saved
2. `code_gen` and `style_gen` start **simultaneously** (both can read `analysis_agent`'s output)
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
    # ✅ GOOD — no instance state, all data in graph state
    def build_graph(self, context: AgentContext) -> Any:
        async def process(state: MyState) -> dict:
            result = await self.acall_llm(context, state["prompt"])
            return {"output": result[0]}
        
        workflow = StateGraph(MyState)
        workflow.add_node("process", process)
        workflow.set_entry_point("process")
        workflow.add_edge("process", END)
        return workflow.compile()

    # ❌ BAD — instance state leaks between concurrent pipelines
    # NEVER store pipeline data in self.* — use graph state only
```

---

## 12. Timeout & Cancellation

### Timeout

The orchestrator enforces `self.timeout_seconds` per agent using `asyncio.wait_for()`. If your agent exceeds this:

1. The graph invocation is **cancelled** (`asyncio.TimeoutError`).
2. `on_cancel()` is called for cleanup.
3. An `agent_failed` SSE event is emitted with `reason: "timeout"`.
4. The pipeline stops (if `stop_on_failure=True`).

**Setting timeout (in your agent class):**

```python
class MyAgent(BaseAgent):
    @property
    def timeout_seconds(self) -> float:
        return 120.0  # 2 minutes for LLM + processing
        
        # Examples:
        # return 60.0   # 1 minute (default)
        # return 180.0  # 3 minutes for complex work
        # return 300.0  # 5 minutes for heavy processing
```

**How timeout is enforced:**

```python
# Orchestrator wraps your graph execution:
from app.orchestrator.engine.timeout import TimeoutEnforcer

enforcer = TimeoutEnforcer()
result = await enforcer.run(
    coro=agent_graph.ainvoke(initial_state),
    timeout_seconds=agent.timeout_seconds,  # ← Your configured value
    label=agent.name,
)

if enforcer.timed_out:
    await agent.on_cancel()  # Your cleanup code
    # Emit failure event, stop pipeline
```

### Handling cancellation

If your agent allocates external resources (temp files, subprocesses, DB connections), clean up in `on_cancel()`:

```python
async def on_cancel(self) -> None:
    if self._temp_dir and self._temp_dir.exists():
        shutil.rmtree(self._temp_dir)
    logger.info(f"{self.name}: cleaned up temp resources")
```

### Long-running graph nodes

If your graph nodes do iterative work (e.g., processing files in a loop), check for cancellation periodically:

```python
async def processing_node(state: MyState) -> dict:
    for i, file in enumerate(files):
        # Let asyncio check for cancellation between iterations
        await asyncio.sleep(0)
        
        # Process file...
    return {"processed": len(files)}
```

---

## 13. Testing Your Agent

### Unit test template

```python
# server/app/orchestrator/agents/my_cool_agent/tests/test_agent.py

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
        '{"result": "test"}',
        "openai",
        {"execution_time": 1.0},
    )

    return AgentContext({
        "session_id": "proj_abc",       # session_id == project_uid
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
    assert "model_name" in agent.preferred_llm
    assert agent.graph_state_class is not None


@pytest.mark.asyncio
async def test_build_graph_and_invoke(agent, mock_context):
    # Build the graph
    graph = agent.build_graph(mock_context)
    
    # Prepare initial state
    initial_state = {
        "prompt": "test prompt",
        "session_id": "proj_abc",      # session_id == project_uid
        "project_uid": "proj_abc",
        "user_id": 1,
        "agent_outputs": {},
        "metadata": {},
    }
    
    # Invoke the graph
    result = await graph.ainvoke(initial_state)
    
    # Assert expected output in final state
    assert isinstance(result, dict)
    assert "result" in result  # Your custom output key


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

### Agent Registration

Register your agent class at application startup in `orchestrator/agents/__init__.py`:

```python
# orchestrator/agents/__init__.py

from .base_agent import BaseAgent, AgentType
from .my_cool_agent import MyCoolAgent  # ← add import


def setup_agents():
    """Called once at app startup."""
    from ..engine.agent_factory import agent_factory

    agent_factory.register("my_cool_agent", MyCoolAgent)  # ← add registration
```

### Pipeline Configuration (Legacy)

**Note:** The system now uses the **Pipeline Routing System** (see Section 15) for dynamic pipeline execution. The basic configuration below is still supported for simple sequential pipelines.

Pipelines define which agents run, in what order, and whether steps run in parallel:

```python
from app.orchestrator.schemas import PipelineConfig, PipelineStep

# Simple pipeline
ANALYSIS_ONLY = PipelineConfig(
    pipeline_id="analysis_only",
    steps=[PipelineStep(agent_names=["analysis_agent"])],
)

# Full generation pipeline with a parallel step
FULL_GENERATION = PipelineConfig(
    pipeline_id="full_generation",
    steps=[
        PipelineStep(agent_names=["analysis_agent"]),
        PipelineStep(agent_names=["context_agent"]),
        PipelineStep(agent_names=["code_gen_agent", "style_gen_agent"], parallel=True),
        PipelineStep(agent_names=["deploy_agent"]),
    ],
    stop_on_failure=True,  # abort if any agent fails
)
```

### Pipeline Routing System (Recommended)

For advanced use cases with conditional routing, parallel execution, and auto-selection, use the Pipeline Routing System:

```python
from app.orchestrator.pipelines import PipelineRegistry

# Auto-select pipeline based on intent (when IntentAgent is ready)
intent = {"type": "full_website", "complexity": "high"}
pipeline = PipelineRegistry.select_for_intent(intent)

# Or manually select a specific pipeline
pipeline = PipelineRegistry.get("website_full")
pipeline = PipelineRegistry.get("landing_page")
pipeline = PipelineRegistry.get("feature_add")

# Build configuration and execute
context = {"pipeline_id": "run_123", "intent": intent}
config = pipeline.build_config(context)
routing = pipeline.get_routing_functions()

# GraphBuilder handles routing automatically
from app.orchestrator.engine.graph_builder import GraphBuilder
graph = builder.build_with_routing(config, routing)
result = await graph.ainvoke(initial_state)
```

**See [PIPELINE_GUIDE.md](../../PIPELINE_GUIDE.md) and [PIPELINE_QUICK_REF.md](../../PIPELINE_QUICK_REF.md) for complete documentation.**

---

## 15. Pipeline Routing System

The orchestrator includes a **Pipeline Routing System** that enables:
- **Conditional routing** - Dynamic decisions based on state
- **Parallel execution** - Fan-out to multiple agents simultaneously
- **Auto-selection** - Automatically pick the right pipeline for user's intent
- **Sync barriers** - Wait for all parallel branches to complete

### Available Pipelines

| Pipeline | Description | Time | Cost |
|----------|-------------|------|------|
| `website_full` | Complete website build with all phases | 15-25 min | $0.35 |
| `landing_page` | Simple frontend-only landing page | 5-10 min | $0.12 |
| `feature_add` | Add features to existing project | 10-15 min | $0.22 |

### Pipeline Selection

```python
from app.orchestrator.pipelines import PipelineRegistry

# Method 1: Auto-selection (when IntentAgent is ready)
intent = {"type": "landing_page", "complexity": "low"}
pipeline = PipelineRegistry.select_for_intent(intent)
# Returns: LandingPagePipeline

# Method 2: Manual selection
pipeline = PipelineRegistry.get("website_full")

# Method 3: List all available
all_pipelines = PipelineRegistry.list_all()
metadata = PipelineRegistry.list_metadata()
```

### How Your Agent Fits In

Agents are **building blocks** that pipelines orchestrate:

```python
# Pipeline defines the flow
WebsiteFullPipeline:
    Intent → Design/SEO/Content (parallel)
          → Frontend/Backend (parallel)
          → Review → Audit → Deploy

# Your agent is one of these nodes
YourAgent:
    - Registered with AgentFactory
    - Called by pipeline at the right time
    - Receives outputs from previous agents
    - Produces output for next agents
```

### Routing Context in PipelineState

When your agent runs in a pipeline with routing, the state includes:

```python
class PipelineState(TypedDict):
    # Required fields
    session_id: str
    project_uid: str
    user_id: int
    prompt: str
    
    # Agent outputs (your agent writes here)
    agent_outputs: Dict[str, Any]
    
    # Routing context (read by routing functions)
    intent: Dict[str, Any]              # Intent classification
    complexity: str                      # simple/standard/complex
    execution_plan: Dict[str, Any]       # Which phases to run
    current_phase: str                   # Current phase name
    phases_completed: List[str]          # Completed phases
    phases_skipped: List[str]            # Skipped phases
    
    # Phase outputs (for routing decisions)
    architecture_output: Dict[str, Any]        # From ArchitectureAgent
    integration_output: Dict[str, Any]   # From IntegrationAgent
    testing_output: Dict[str, Any]       # From testing phase
    audit_output: Dict[str, Any]         # From AuditAgent
```

### Reading Routing Context in Your Agent

```python
class MyAgent(BaseAgent):
    def build_graph(self, context: AgentContext) -> StateGraph:
        def my_node(state: Dict[str, Any]) -> Dict[str, Any]:
            # Access routing context
            intent = state.get("intent", {})
            complexity = state.get("complexity", "standard")
            execution_plan = state.get("execution_plan", {})
            
            # Read previous agent outputs
            design_output = state.get("architecture_output", {})
            tech_stack = design_output.get("tech_stack", {})
            
            # Your logic here
            result = self.do_work(intent, tech_stack)
            
            # Write YOUR output to agent_outputs AND phase output field
            return {
                "agent_outputs": {self.name: result},
                "my_agent_output": result  # For routing decisions
            }
        
        # Build graph as usual
        graph = StateGraph(MyCoolAgentState)
        graph.add_node("process", my_node)
        # ...
        return graph.compile()
```

### Creating Custom Pipelines

If you need a custom pipeline workflow:

```python
from app.orchestrator.pipelines.base import BasePipeline
from app.orchestrator.schemas.pipeline.models import PipelineConfig, PipelineStep

class MyCustomPipeline(BasePipeline):
    def __init__(self):
        super().__init__(
            name="my_custom",
            description="Custom workflow for specific use case",
            estimated_time="10-15 min",
            estimated_cost=0.20,
            tags=["custom"]
        )
    
    def can_handle(self, intent: dict) -> bool:
        """TODO: Implement when IntentAgent is ready."""
        pass
        return False
    
    def build_config(self, context: dict) -> PipelineConfig:
        return PipelineConfig(
            pipeline_id=context["pipeline_id"],
            steps=[
                PipelineStep(agent_names=["intent"]),
                PipelineStep(agent_names=["my_cool_agent"]),  # Your agent!
                PipelineStep(agent_names=["deploy"])
            ]
        )

# Register it
from app.orchestrator.pipelines import PipelineRegistry
PipelineRegistry.register(MyCustomPipeline())
```

**For complete pipeline documentation:**
- **[PIPELINE_GUIDE.md](../../PIPELINE_GUIDE.md)** - Complete documentation (450+ lines)
- **[PIPELINE_QUICK_REF.md](../../PIPELINE_QUICK_REF.md)** - Quick reference (320+ lines)
- **[PIPELINE_IMPLEMENTATION_SUMMARY.md](../../PIPELINE_IMPLEMENTATION_SUMMARY.md)** - Implementation details

---

## 16. API Endpoint & Reconnect

### Unified Request Schema

Both `/vibe/generate/stream` (generation) and `/orchestration/run` (orchestration) use the **same `GenerateRequest`** schema from `app/schemas/v1/generate.py`.

Orchestration-specific fields are optional on `GenerateRequest` and ignored by the generation endpoint:

| Field | Type | Default | Used By |
|---|---|---|---|
| `prompt` | `str` | `""` | Both (required for new runs, empty on reconnect) |
| `project_uid` | `Optional[str]` | `None` | Both (required for orchestration) |
| `model` | `Optional[ModelType]` | `claude` | Generation only |
| `isChat` | `Optional[bool]` | `False` | Generation only |
| `agent_names` | `Optional[List[str]]` | `None` (all agents) | Orchestration only |
| `pipeline_name` | `Optional[str]` | `"full_pipeline"` | Orchestration only |
| `stop_on_failure` | `Optional[bool]` | `True` | Orchestration only |
| `metadata` | `Optional[Dict]` | `None` | Orchestration only |
| `last_event_id` | `Optional[str]` | `None` | Orchestration only (reconnect) |

> **Note:** `GenerateRequest` has `extra = "forbid"`. Any fields not listed above will be rejected with a 422.

### Session Identity

`session_id == project_uid` everywhere. There is **no separate session identifier**.

- Redis session key: `orch:session:{project_uid}`
- Event stream key: `events:orchestration_{project_uid}`
- Clients reconnect by sending the same `project_uid` + `last_event_id`

### Reconnect State Machine

The `POST /orchestration/run` endpoint auto-detects intent from session state and `last_event_id`:

| Existing Session? | `last_event_id`? | Action |
|---|---|---|
| No session | — | Create session + enqueue Celery task (new run) |
| Active (init/planning/generating…) | Provided | Reconnect — stream from where client left off |
| Active | Not provided | **409** duplicate request rejected |
| Terminal (done/failed/cancelled) | Provided | Replay — stream completed session events |
| Terminal | Not provided | Clear old stream + start new run |

**No explicit `reconnect` flag is needed.** The server infers intent automatically.

### Stream Events (Two-Phase)

SSE streaming uses a two-phase approach in `OrchestrationStreamingService`:

1. **Phase A — Replay:** Read missed events from Redis Stream via `XRANGE` (starting after `last_event_id`)
2. **Phase B — Live:** Subscribe to Redis Pub/Sub channel for real-time events

Deduplication between phases uses numeric tuple comparison of Redis Stream IDs:

```python
# Stream IDs like "1700000000000-1" are parsed to (int, int) tuples
# for correct numeric comparison (avoids lexicographic bugs)
_parse_stream_id("1700000000000-1")  # → (1700000000000, 1)
_parse_stream_id("9-0") < _parse_stream_id("10-0")  # True (correct)
# String comparison: "9-0" > "10-0" would be WRONG
```

### Example: Calling the Orchestration Endpoint

```bash
# New run
curl -X POST /orchestration/run \
  -H "Authorization: Bearer <token>" \
  -H "Content-Type: application/json" \
  -d '{
    "prompt": "Build a landing page for my coffee shop",
    "project_uid": "proj_abc123",
    "agent_names": ["intent_agent", "frontend_agent"],
    "pipeline_name": "landing_page",
    "stop_on_failure": true
  }'

# Reconnect (after disconnect)
curl -X POST /orchestration/run \
  -H "Authorization: Bearer <token>" \
  -H "Content-Type: application/json" \
  -d '{
    "project_uid": "proj_abc123",
    "last_event_id": "1700000000000-5"
  }'
```

---

## 17. Design Patterns & Best Practices

### ✅ DO

| Practice | Why |
|---|---|
| Keep your graph **focused on one responsibility** | Easier to test, debug, and compose with other agents |
| Put all LLM prompts in a separate `prompts.py` | Version control, A/B testing, no prompt drift |
| Use `acall_llm()` in async graph nodes | Automatic fallback + async-safe |
| Emit progress at key graph milestones | Frontend shows meaningful progress |
| Set `timeout_seconds` to 2× your expected max | Prevents false positives on slow networks |
| Validate upstream outputs in `validate_input()` | Fail fast with a clear error message |
| Keep your agent **stateless** (no `self.*` for run state) | Concurrent pipelines may reuse the instance |
| Define typed graph state class | IDE autocomplete + catch bugs early |
| Log with `logger.info / .warning / .error` | Logs are correlated by session_id automatically |
| Parse LLM JSON with `try/except` in nodes | LLMs hallucinate invalid JSON sometimes |
| Use `await asyncio.sleep(0)` in tight loops | Yields to other coroutines, prevents blocking |

### ❌ DON'T

| Anti-pattern | Why it's bad |
|---|---|
| Instantiate your own `ChatOpenAI` / `ChatAnthropic` | Bypasses fallback, duplicates API keys, no logging |
| `import time; time.sleep(30)` | Blocks the event loop — use `asyncio.sleep()` |
| Catch `asyncio.CancelledError` silently | Prevents timeout enforcement, creates zombies |
| Write to the filesystem without cleanup in `on_cancel()` | Leaked temp files fill the disk |
| Put prompts as inline f-strings in graph nodes | Impossible to review / version / A/B test |
| Return data not included in graph state | Orchestrator extracts final state as output |
| Modify `state["agent_outputs"]` for other agents' keys | Shared state corruption — only set your own keys |
| Store pipeline state in `self.*` attributes | Concurrent pipelines share the agent instance |

---

## 18. Anti-Patterns (What NOT to Do)

### ❌ Don't block the event loop

```python
# BAD — blocks every other coroutine for 30 seconds
import time
time.sleep(30)

# GOOD — yields to event loop
import asyncio
await asyncio.sleep(30)
```

### ❌ Don't swallow cancellation

```python
# BAD — timeout can never kill this agent
async def my_node(state):
    try:
        result = await some_long_operation()
    except asyncio.CancelledError:
        pass  # swallowed!
    return {"result": result}

# GOOD — let it propagate (orchestrator handles it)
async def my_node(state):
    try:
        result = await some_long_operation()
    except asyncio.CancelledError:
        await self.cleanup()
        raise  # re-raise!
    return {"result": result}
```

### ❌ Don't hard-code model names

```python
# BAD — bypasses multi-model fallback
from langchain_openai import ChatOpenAI
model = ChatOpenAI(model="gpt-5.1", openai_api_key="sk-...")

# GOOD — uses BaseAgent's multi-model support
async def my_node(state):
    content, model_used, meta = await self.acall_llm(context, prompt)
    return {"result": content}
```

### ❌ Don't store pipeline state in `self.*`

```python
# BAD — concurrent pipelines will overwrite each other's data
class MyAgent(BaseAgent):
    def build_graph(self, context):
        async def process(state):
            self.current_result = "..."  # DON'T!
            return {"result": self.current_result}

# GOOD — all state lives in graph state
class MyAgent(BaseAgent):
    def build_graph(self, context):
        async def process(state):
            result = "..."
            return {"result": result}  # State is isolated per graph invocation
```

---

## 19. Complete Example

Here's a minimal complete agent showing best practices:

```python
# agents/example_agent/agent.py
from typing import TypedDict, Dict, Any
from langgraph.graph import StateGraph, END
from app.orchestrator.agents.base_agent import BaseAgent, AgentContext, AgentType

class ExampleState(TypedDict):
    prompt: str
    session_id: str
    project_uid: str
    user_id: int
    agent_outputs: Dict[str, Any]
    metadata: Dict[str, Any]
    result: str

class ExampleAgent(BaseAgent):
    @property
    def name(self) -> str:
        return "example_agent"
    
    @property
    def description(self) -> str:
        return "Example agent showing best practices"
    
    @property
    def agent_type(self) -> AgentType:
        return AgentType.SINGLE_PASS
    
    @property
    def graph_state_class(self) -> type:
        return ExampleState
    
    def build_graph(self, context: AgentContext) -> Any:
        async def process_node(state: ExampleState) -> dict:
            await context.emitter.emit_progress(
                session_id=state["session_id"],
                agent_name=self.name,
                progress_pct=50,
                message="Processing...",
            )
            content, _, _ = await self.acall_llm(context, state["prompt"])
            return {"result": content}
        
        workflow = StateGraph(ExampleState)
        workflow.add_node("process", process_node)
        workflow.set_entry_point("process")
        workflow.add_edge("process", END)
        return workflow.compile()
```


## Checklist Before Merging

- [ ] Agent has a unique `name` (snake_case)
- [ ] `timeout_seconds` is set to a realistic value
- [ ] `preferred_llm` and `fallback_llms` are configured with proper LLMConfig dicts
- [ ] `agent_type` property set to appropriate execution strategy
- [ ] `graph_state_class` defined with required + custom fields
- [ ] `build_graph(context)` implemented and returns compiled StateGraph
- [ ] Graph final state includes all data downstream agents need
- [ ] Progress events emitted at key points in graph nodes
- [ ] `validate_input()` checks required upstream outputs (if any)
- [ ] `on_cancel()` cleans up external resources (if any)
- [ ] Prompts are in separate `prompts.py` file (recommended)
- [ ] Unit tests exist and pass
- [ ] Agent class registered in `setup_agents()` in `agents/__init__.py`
- [ ] Graph nodes use `await asyncio.sleep(0)` in loops to yield
- [ ] No blocking `time.sleep()` calls
- [ ] No swallowed `CancelledError`
- [ ] No hard-coded API keys or manual model instantiation
- [ ] Use `acall_llm()` for async LLM calls in graph nodes
