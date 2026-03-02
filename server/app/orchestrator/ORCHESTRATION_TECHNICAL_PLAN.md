# Orchestration Engine — Technical Plan

> **Updated:** February 27, 2026  
> **Stack:** Python 3.11 · FastAPI · LangGraph · Celery · PostgreSQL · Redis · Docker  
> **Status:** All infrastructure done. 11 agents scaffolded as stubs, ready for LLM logic.

---

## 1. What This System Does

A user sends one prompt — "Build me a SaaS landing page" — and 11 AI agents run in sequence to analyze, design, code, review, deploy, and audit a complete web application. The system handles:

- **Orchestration:** Run agents in order, pass data between them, handle failures
- **Human-in-the-loop:** Pause the pipeline to ask the user questions (e.g. "Deploy to production?"), then resume
- **Crash resilience:** If the server dies mid-pipeline, resume from exactly where it left off
- **Concurrency:** Many users run pipelines simultaneously via Celery worker pool

```
User prompt: "Build me a SaaS landing page"
  │
  ▼
POST /orchestrator/run → Celery task
  │
  ▼
┌─────────────────────────────────────────────────┐
│  LangGraph Pipeline (checkpointed to PostgreSQL) │
│                                                   │
│  intent → design → integration → content → seo   │
│     → frontend → backend → review → deploy        │
│        → audit → repair                            │
│                                                   │
│  Any agent can PAUSE for human input:             │
│    deploy_agent: "Deploy to production?" → PAUSE  │
│    User clicks "Yes" → RESUME → continue          │
└─────────────────────────────────────────────────┘
  │
  ▼
Result: deployed website + audit report
```

---

## 2. The 11 Agents

Each agent is a self-contained LangGraph that receives previous agents' outputs and produces its own.

| # | Agent | What It Does | LLM | Timeout | Status |
|---|---|---|---|---|---|
| 1 | `intent_agent` | Analyzes prompt → tech stack, features, constraints | gpt-4o | 60s | **STUB** |
| 2 | `design_agent` | Creates UI spec → components, layouts, colors | gpt-4o | 90s | **STUB** |
| 3 | `integration_agent` | Designs APIs, data models, auth strategy | gpt-4o | 120s | **STUB** |
| 4 | `content_agent` | Writes business copy, researches domain | gpt-4o-mini | 300s | **STUB** |
| 5 | `seo_agent` | Generates meta tags, sitemap, structured data | gpt-4o | 60s | **STUB** |
| 6 | `frontend_agent` | Generates React/Next.js code | gpt-4o | 240s | **STUB** |
| 7 | `backend_agent` | Generates API server code | gpt-4o | 240s | **STUB** |
| 8 | `review_agent` | Reviews code quality, gives score | gpt-4o | 120s | **STUB** |
| 9 | `deploy_agent` | Pushes to GitHub, deploys to Vercel | none | 180s | **STUB** |
| 10 | `audit_agent` | Runs tests, QA scoring | gpt-4o | 300s | **STUB** |
| 11 | `repair_agent` | Auto-fixes issues found by audit | gpt-4o | 180s | **STUB** |

**STUB means:** The agent scaffolding is complete (LangGraph compilation, BaseAgent subclass, config, timeout, exports) but the node logic returns hardcoded dummy data. Each has a `# TODO: Replace stub with real LLM` marker. `BaseAgent` (784 lines) provides `call_llm()`, `stream_llm()`, `acall_llm()` ready to use.

---

## 3. How It Works

### 3.1 Running a Pipeline

```
Client                          Server                         Celery Worker
  │                               │                               │
  │  POST /orchestrator/run       │                               │
  │──────────────────────────────▶│                               │
  │  { prompt, project_uid }      │  enqueue task                 │
  │                               │──────────────────────────────▶│
  │  ◀── 200 { session_id }      │                               │
  │                               │         orchestrator.run()    │
  │                               │         builds LangGraph      │
  │  SSE: agent_started           │◀──────── intent_agent runs    │
  │  SSE: agent_completed         │◀──────── intent_agent done    │
  │  SSE: agent_started           │◀──────── design_agent runs    │
  │  ...                          │          ...                  │
  │  SSE: pipeline_completed      │◀──────── all agents done      │
  │                               │                    worker free │
```

**What happens inside `orchestrator.run()`:**

1. Creates a job record in PostgreSQL (for tracking/analytics)
2. Builds a LangGraph `StateGraph` from the pipeline config
3. Compiles it with `AsyncPostgresSaver` checkpointer (auto-saves after every agent)
4. Calls `graph.ainvoke()` — LangGraph runs each agent node in order
5. Each agent node: emits SSE events, runs with retry + circuit breaker + timeout
6. When all agents finish → finalizes session in Redis, completes job in PostgreSQL

### 3.2 Human-in-the-Loop (HITL)

When an agent needs human input (e.g. deploy_agent asking "Deploy to production?"):

```
Pipeline running on Worker W1
  │
  │  deploy_agent calls: await context.ask_human.confirm("Deploy?")
  │    │
  │    ├── SSE event sent to client: APPROVAL_REQUEST
  │    ├── Interrupt tracked in Redis (4 keys + sorted set with expiry)
  │    └── LangGraph interrupt() called
  │           │
  │           ├── Graph state saved to PostgreSQL (checkpoint)
  │           └── ainvoke() returns immediately
  │
  │  Orchestrator detects pause (aget_state().next is non-empty)
  │  Pipeline marked PAUSED in Redis
  │  Worker W1 is RELEASED ← no worker blocked while waiting
  │
  ─── user thinks for 5 minutes ───
  │
  │  POST /sessions/{id}/resume { value: true }
  │    │
  │    ├── Any worker (W1, W2, ...) picks up the resume task
  │    ├── Loads checkpoint from PostgreSQL
  │    ├── graph.ainvoke(Command(resume=true))
  │    └── Pipeline continues from exactly where it paused
```

**Key point: Workers are NOT blocked during pauses.** When `interrupt()` fires, the Celery worker finishes and goes back to the pool. Any worker can resume later because the full graph state is in PostgreSQL, not in-process memory.

**5 types of interrupts agents can use:**

| Method | What It Does | Example |
|---|---|---|
| `context.ask_human.confirm(msg)` | Yes/no confirmation | "Deploy to production?" |
| `context.ask_human.approve(msg)` | Approval gate | "Approve this design?" |
| `context.ask_human.choose(msg, options)` | Pick from options | "Which framework?" |
| `context.ask_human.ask_text(msg)` | Free text input | "Enter your brand tagline" |
| `context.ask_human.review(msg, artifact)` | Review an artifact | "Review this code" |

### 3.3 What Happens When Nobody Responds (TTL Expiry)

Every interrupt has a TTL. If the user doesn't respond in time, the system auto-resolves and continues.

**How it works:**

A background task (`timeout_resolver.py`) runs every 5 seconds. It checks Redis for expired interrupts and auto-resolves them:

1. Queries Redis sorted set for interrupts where expiry ≤ now
2. Resolves the interrupt with its `default_value` (set when the agent created it)
3. Calls `orchestrator.resume(default_value)` to continue the pipeline
4. The pipeline proceeds as if the user had responded with the default

**Default timeouts by interrupt type:**

| Type | TTL | Example |
|---|---|---|
| Confirmation | 2 min | Quick yes/no |
| Approval | 5 min | Deploy approvals |
| Choice | 5 min | Pick an option |
| Text Input | 10 min | Write something |
| Review | 15 min | Review code/content |

**Priority multipliers scale the TTL:**

| Priority | Multiplier | Example: Approval (base 5 min) |
|---|---|---|
| CRITICAL | 0× | Resolves instantly |
| LOW | 0.5× | 2.5 min |
| NORMAL | 1× | 5 min |
| HIGH | 2× | 10 min |

**Hard cap:** 1 hour max, regardless of multiplier. **Guarantee:** No pipeline hangs forever.

### 3.4 Crash Recovery

If the server crashes mid-pipeline:

1. Graph state was already checkpointed to PostgreSQL (auto-saved after every agent node)
2. On restart, call `orchestrator.resume()` with the same `session_id`
3. LangGraph loads the checkpoint and continues from the last completed agent
4. No work is lost, no duplicate execution

This works because we use LangGraph's `AsyncPostgresSaver` — not in-memory state.

### 3.5 Concurrency Model

```
Celery Worker Pool (--concurrency=N)
┌──────────┬──────────┬──────────┬──────────┐
│ Worker 1 │ Worker 2 │ Worker 3 │ Worker N │
│ pipeline │ pipeline │  (idle)  │  (idle)  │
│  user A  │  user B  │          │          │
└──────────┴──────────┴──────────┴──────────┘
    │            │
    │ HITL pause │ completes
    │ → released │ → released
    ▼            ▼
┌──────────┬──────────┬──────────┬──────────┐
│ (idle)   │ (idle)   │ resume   │ pipeline │
│          │          │  user A  │  user C  │
└──────────┴──────────┴──────────┴──────────┘
```

- **1 Celery worker = 1 pipeline** — concurrency controlled by Celery, not in-process
- **No semaphore** — removed, it was redundant with Celery's pool
- **Scale horizontally** — add workers or containers
- **HITL pauses free workers** — state in PostgreSQL + Redis, not memory

---

## 4. Three Storage Layers

Each store serves a different purpose. They are complementary, not redundant.

| Store | What It Stores | Why This Store |
|---|---|---|
| **PostgreSQL (LangGraph)** | Full graph state checkpoints | Durable, crash-resilient, enables resume from any worker |
| **PostgreSQL (JobService)** | Job records, per-agent start/complete/fail | Business audit trail, analytics, status history |
| **Redis** | Session state, SSE events, HITL interrupt tracking, progress % | Sub-ms reads, real-time UI updates |

```
                    ┌─────────────┐
                    │  PostgreSQL  │
                    │              │
  ┌────────────────▶│ Checkpoints  │◀── LangGraph auto-saves after every agent
  │                 │ Job Records  │◀── JobService tracks start/complete/fail
  │                 └─────────────┘
  │
  │  orchestrator
  │
  │                 ┌─────────────┐
  └────────────────▶│    Redis     │
                    │              │
                    │ Sessions     │◀── Real-time status, progress %
                    │ SSE events   │◀── Push to client within 100ms
                    │ HITL tracking│◀── 4 keys per interrupt + expiry set
                    └─────────────┘
```

---

## 5. Resilience Features

Every agent runs inside a wrapper (in `GraphBuilder`) that provides:

| Feature | How It Works |
|---|---|
| **Retry** | Per-agent config: max retries (1-3), exponential backoff, jitter. Defined in `retry_config.py` |
| **Circuit Breaker** | 3-state FSM: CLOSED → OPEN (after 5 failures, 60s cooldown) → HALF_OPEN → CLOSED. Prevents hammering a broken agent |
| **Timeout** | Per-agent limit (60s-300s). Uses `asyncio.wait_for`. Agent killed if it exceeds its timeout |
| **SSE Events** | `agent_started`, `agent_completed`, `agent_failed` emitted automatically. 15 event types total |
| **Job Tracking** | `JobService.start_checkpoint()` / `complete_checkpoint()` / `fail_checkpoint()` for every agent run |

---

## 6. API Endpoints

| Method | Path | What It Does |
|---|---|---|
| `POST` | `/orchestrator/run` | Start a pipeline. Returns `session_id` immediately |
| `GET` | `/orchestrator/sessions/{id}` | Get session status + progress % |
| `GET` | `/orchestrator/sessions/{id}/agents` | Per-agent results and outputs |
| `GET` | `/orchestrator/sessions/{id}/checkpoints` | Checkpoint history |
| `GET` | `/orchestrator/sessions/{id}/interrupts` | List HITL interrupts (pending/resolved) |
| `POST` | `/orchestrator/sessions/{id}/resume` | Resume from HITL pause with user's response |
| `POST` | `/orchestrator/sessions/{id}/cancel` | Cancel pending interrupts |
| `GET` | `/orchestrator/projects/{uid}/sessions` | All sessions for a project |
| `GET` | `/orchestrator/projects/{uid}/checkpoints` | All checkpoints for a project |
| `GET` | `/orchestrator/health` | Health check |

---

## 7. Architecture Decisions (Why We Chose What We Chose)

### 7.1 Two-Level LangGraph

**Outer graph** = pipeline (runs agents in order, handles checkpointing/retry/SSE).  
**Inner graph** = each agent's own logic (prompt templates, LLM calls, tool use).

**Why:** Agents are isolated and independently testable. The pipeline handles all infrastructure concerns — agents have zero boilerplate.

**Rejected alternatives:** Simple for-loop (no parallelism, no checkpointing), Celery chains (poor state visibility), single monolithic graph (agents can't be developed independently).

### 7.2 LangGraph Checkpointer over Custom Checkpointing

We initially built custom checkpoint code (~350 lines). Then migrated to LangGraph's `AsyncPostgresSaver`:

| | Custom (removed) | LangGraph (current) |
|---|---|---|
| Save after every node | Manual code | Automatic |
| Resume from failure | Manual reload | Re-invoke with same `thread_id` |
| Multi-worker safe | No (in-memory) | Yes (PostgreSQL) |
| Lines of code | ~350 | 0 (just pass `checkpointer=`) |

### 7.3 LangGraph `interrupt()` over `asyncio.Event`

We initially built HITL with `asyncio.Event.wait()` (~500 lines). Then migrated to LangGraph `interrupt()`:

| | asyncio.Event (removed) | interrupt() (current) |
|---|---|---|
| Pause | `event.wait()` parks coroutine | `interrupt()` saves state + returns |
| Resume | `event.set()` wakes same coroutine | `Command(resume=value)` any worker |
| Multi-worker | No (event is per-process) | Yes (checkpoint in PostgreSQL) |
| Crash recovery | No (event lost) | Yes (resume from checkpoint) |
| Lines of code | ~500 | ~280 |

**The agent-facing API didn't change** — agents still write `await context.ask_human.confirm("Deploy?")`.

### 7.4 Celery Worker Pool over In-Process Semaphore

We initially had `asyncio.Semaphore(100)` inside the orchestrator. Removed it because:

- Each Celery worker runs exactly 1 pipeline — the semaphore gates nothing
- Concurrency is controlled by Celery's `--concurrency=N`
- During HITL pauses, workers are freed (state is in PostgreSQL, not memory)
- Scaling = add more Celery workers or containers

### 7.5 SSE over WebSocket

SSE (Server-Sent Events) for pushing progress to the client.

**Why:** Unidirectional (server → client only), works through all proxies, auto-reconnect in browsers. We only need server-push. WebSocket is overkill.

---

## 8. State Machines

**Pipeline states:**
```
CREATED → RUNNING → COMPLETED
                  → FAILED
                  → CANCELLED
         RUNNING → PAUSED (HITL interrupt)
         PAUSED  → RUNNING (resumed)
                  → FAILED
                  → CANCELLED
```

**Agent states:**
```
PENDING → RUNNING → COMPLETED
                  → FAILED
                  → TIMED_OUT
                  → SKIPPED
```

---

## 9. What's Left To Do

| Priority | Task | Details |
|---|---|---|
| **P0** | Implement agent LLM logic | All 11 agents need real prompt templates + LLM calls (currently stubs) |
| **P1** | Pipeline `can_handle()` | 3 pipeline definitions all return `False` — auto-selection doesn't work |
| **P1** | Missing pipeline definitions | `website_edit.py` and `chatbot.py` referenced in registry but don't exist |
| **P1** | Wire parallel steps | Some agents can run in parallel but aren't wired with `parallel=True` yet |
| **P2** | SSE streaming endpoint | `GET /orchestrator/sessions/{id}/stream` for frontend |
| **P2** | Auth on `/orchestrator/run` | Prevent unauthorized pipeline triggers |
| **P3** | Load testing | Test with N concurrent Celery workers, verify Redis + Postgres under load |

---

## 10. File Map

```
orchestrator/
├── engine/
│   ├── orchestrator.py        # run() / resume() / shutdown() — core engine
│   ├── graph_builder.py       # PipelineConfig → compiled LangGraph
│   ├── graph_state.py         # PipelineState TypedDict + merge reducers
│   ├── state.py               # Agent + Pipeline state machine transitions
│   ├── agent_factory.py       # Lazy singleton agent registry
│   ├── session_manager.py     # Redis session CRUD + pause/resume
│   ├── checkpointer.py        # AsyncPostgresSaver singleton
│   └── timeout.py             # TimeoutEnforcer (asyncio.wait_for)
├── agents/
│   ├── __init__.py            # setup_agents() — registers all 11
│   ├── base_agent.py          # Abstract BaseAgent (784 lines)
│   └── {11 agent folders}/    # Each: agent.py + __init__.py (STUB)
├── pipelines/
│   ├── base.py                # Abstract BasePipeline
│   ├── registry.py            # Thread-safe PipelineRegistry
│   ├── definitions/           # website_full, feature_add, landing_page
│   └── routing/conditions.py  # 7 routing functions + 2 sync barriers
├── routes/
│   └── session_router.py      # 10 API endpoints
├── events/
│   ├── emitter.py             # SSE fan-out with back-pressure
│   └── models.py              # 15 event types
├── hitl/
│   ├── context_mixin.py       # Agent-facing HITL API (uses interrupt())
│   ├── manager.py             # Redis query/track layer for REST API
│   ├── timeout_resolver.py    # Background auto-timeout + graph resume
│   ├── models.py              # InterruptKind/Priority/Status/State
│   ├── constants.py           # Timeouts, multipliers, Redis keys
│   └── test_hitl.py           # 545-line test suite
├── config/
│   ├── retry_config.py        # Per-agent retry settings (all 11)
│   ├── retry_manager.py       # should_retry() + backoff + jitter
│   └── circuit_breaker.py     # 3-state circuit breaker FSM
├── schemas/                   # PipelineConfig, PipelineResult, enums
├── services/                  # OrchestratorService (session queries)
├── utils/                     # Trace ID generation + context logger
└── exceptions.py              # AgentTimeoutError, etc.
```
