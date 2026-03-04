# Frontend Agent — Technical Plan

## What Is It?

The **Frontend Agent** is Agent #5 in the Savannah pipeline. It takes all the
planning done by earlier agents (intent, design blueprint, SEO data, content)
and **actually builds a working Next.js 14 website** inside a cloud sandbox.

Think of it like this:

```
Agents 1–4 (planning)  ──▶  Frontend Agent (building)  ──▶  Live preview URL
```

---

## How It Works (5 Steps)

```
┌─────────────────────────────────────────────────────────┐
│                    FRONTEND AGENT                       │
│                                                         │
│  1. RECEIVE INPUTS                                      │
│     ├── Intent data (from Intent Agent — tech stack)     │
│     ├── Blueprint (from Design Agent)                   │
│     ├── SEO metadata (from SEO Agent)                   │
│     └── Real content (from Content Agent)                │
│                                                         │
│  2. SPIN UP SANDBOX                                     │
│     └── E2B cloud micro-VM with Node.js + Next.js       │
│                                                         │
│  3. RUN THE REACT LOOP                                  │
│     ├── LLM thinks about what to build                  │
│     ├── LLM calls tools (create files, run commands)    │
│     ├── Run `pnpm build` to check for errors            │
│     ├── If errors → fix them (up to 2 iterations)       │
│     └── If still failing → escalate to stronger model   │
│                                                         │
│  4. RUN GUARDRAILS (soft checks)                        │
│     ├── No placeholder text?                            │
│     ├── Real content embedded?                          │
│     ├── All files from blueprint created?               │
│     ├── SEO metadata present?                           │
│     └── Tailwind config matches design?                 │
│                                                         │
│  5. RETURN RESULTS                                      │
│     ├── Files created / modified                        │
│     ├── Build pass/fail                                 │
│     ├── Preview URL + screenshot                        │
│     ├── Guardrail report                                │
│     └── Tear down sandbox                               │
└─────────────────────────────────────────────────────────┘
```

---

## File Structure

```
frontend_agent/
├── __init__.py            ← Exports FrontendAgent class
├── frontend_agent.py      ← Main agent (extends BaseAgent)
├── react_executor.py      ← The think → act → build loop
├── sandbox.py             ← E2B sandbox lifecycle
├── prompts.py             ← System prompt + message builders
├── events.py              ← SSE events (live UI updates)
├── errors.py              ← Error codes + repair diagnostics
├── guardrails.py          ← Post-build quality checks
├── test_frontend_agent.py ← Test script with dummy data
└── tools/
    ├── __init__.py        ← Tool registry (13 tools)
    ├── filesystem.py      ← create_file, edit_file, read_file, etc.
    ├── terminal.py        ← run_terminal, start_dev_server, etc.
    ├── preview.py         ← get_preview_url, screenshot, etc.
    └── knowledge.py       ← search_docs, check_npm_package
```

---

## What Each File Does

### `frontend_agent.py` — The Main Agent

- Extends `BaseAgent` from the orchestrator
- Registered as `"frontend_agent"` in the agent factory
- Uses **LangGraph** (one node: `build_frontend`)
- Calls the ReAct executor, then guardrails, then returns results

Key properties:
| Property | Value |
|---|---|
| Model | Claude Sonnet 4.5 (primary) |
| Fallback | Claude Opus 4.5 (on failure) |
| Timeout | 5 minutes |
| Agent Type | SHALLOW_REACT |
| Max Iterations | 2 |

### `react_executor.py` — The Build Loop

This is the brain. It runs a **think → act → observe** loop:

```
ITERATION 1 (Sonnet 4.5)
  ├── LLM thinks: "I need to create the layout file first"
  ├── LLM acts: calls create_file, run_terminal, etc.
  ├── After all tool calls: run `pnpm build`
  ├── Build passes? → DONE ✅
  └── Build fails? → Try inline repair, then ESCALATE

ITERATION 2 (Opus 4.5 — stronger model)
  ├── Gets compressed context + error info
  ├── Targeted fixes only
  ├── Run `pnpm build` again
  ├── Build passes? → DONE ✅
  └── Build fails? → EXIT, hand to Repair Agent
```

Limits per iteration: **40 tool calls max**.
If context gets too large → auto-compress tool history.

### `sandbox.py` — The Cloud VM

- Creates an **E2B microVM** (Firecracker) with Next.js pre-installed
- Falls back to **MockSandbox** in dev (no E2B API key needed)
- Enforces rules:
  - Frontend can only write to `src/` and `public/`
  - Blocks dangerous commands (`rm -rf /`, `sudo`, etc.)
  - Mutex lock on shared files (`package.json`, `.env`)

### `prompts.py` — What We Tell the LLM

- **System prompt**: ~3K tokens. Tells Claude it's a frontend builder,
  explains the tools, the rules, and the quality bar
- **`build_messages()`**: Assembles the full message array with intent data,
  blueprint, SEO data, and content data
- **`compress_tool_history()`**: Summarizes old tool calls when context
  gets too big (used before iteration 2)

### `tools/` — 13 Sandbox Tools

The LLM can call these tools to build the site:

| Category | Tools | What They Do |
|---|---|---|
| **Filesystem** (6) | `create_file`, `edit_file`, `read_file`, `delete_file`, `list_directory`, `search_files` | Read/write files in the sandbox |
| **Terminal** (3) | `run_terminal`, `start_dev_server`, `stop_process` | Run shell commands, start `pnpm dev` |
| **Preview** (3) | `get_preview_url`, `screenshot_preview`, `get_browser_errors` | Get live preview, take screenshots |
| **Knowledge** (2) | `search_docs`, `check_npm_package` | Look up docs, check if an npm package exists |

### `events.py` — Live UI Updates (Dual-Write)

16 SSE event types so the user sees progress in real time:

```
frontend_started → thinking → tool_call → file_created →
install_started → install_complete → build_started → build_result →
repair_attempt → model_escalated → preview_ready →
screenshot_captured → frontend_complete / frontend_failed
```

**Dual-write strategy** — every event is written to two places:

```
FrontendEventEmitter._emit()
    │
    ├──▶ In-Memory SSEEmitter (orchestrator internal)
    │    └─ asyncio queues for direct subscribers
    │
    └──▶ Redis Stream + Pub/Sub (FE client hydration)
         └─ Channel: events:generation_{project_uid}
         └─ Event type: agent_progress.{frontend_event}
         └─ Client subscribes via stream_from_redis() SSE endpoint
```

**Why dual-write?**
- The orchestrator's `SSEEmitter` is **in-memory only** (asyncio queues)
- The frontend client connects via Redis (`stream_from_redis()`)
- Without dual-write, agent events (thinking, file_created, build progress)
  would never reach the frontend
- Redis is **optional** — if unavailable, events still go to the in-memory
  emitter (graceful degradation, never crashes the agent)

### `errors.py` — Error Handling

7 error codes:
| Code | Meaning |
|---|---|
| `FE_TIMEOUT` | Exceeded 5 minutes |
| `FE_BUILD_FAIL` | `pnpm build` fails after max iterations |
| `FE_INSTALL_FAIL` | `pnpm install` failed |
| `FE_TOOL_ERROR` | Sandbox tool broke |
| `FE_MODEL_ERROR` | LLM API error (429, 500) |
| `FE_LOCK_CONTENTION` | Backend Agent holds file lock too long |
| `FE_CONTEXT_OVERFLOW` | Context window exceeded |

Also has **11 build error patterns** (missing import, type error, etc.)
with suggested fix strategies. When the build fails after all iterations,
it packages a `RepairDiagnostic` for the downstream Repair Agent.

### `guardrails.py` — Quality Checks (Non-Blocking)

5 checks that run after a successful build:

1. **Placeholder scanner** — flags "Lorem ipsum", "placeholder", etc.
2. **Content verifier** — checks Content Agent strings appear in output
3. **File count check** — compares created files vs blueprint's file_tree
4. **SEO metadata check** — verifies `export const metadata` in pages
5. **Tailwind config check** — colors/fonts match design system

These are **soft checks** — they log warnings but don't fail the build.

---

## How It Fits in the Orchestrator

```
                    orchestrator
                        │
          agent_factory.register("frontend_agent", FrontendAgent)
                        │
          orchestrator calls: agent.build_graph(context)
                        │
                  ┌─────▼─────┐
                  │ LangGraph  │
                  │ StateGraph │
                  │            │
                  │  ┌───────┐ │
                  │  │ build │ │  ← single node, runs full lifecycle
                  │  │frontend│ │
                  │  └───┬───┘ │
                  │      │     │
                  │     END    │
                  └────────────┘
                        │
                  returns state dict
                  (files, build status, preview URL, etc.)
```

The orchestrator calls `graph.ainvoke(initial_state)` where `initial_state`
contains `prompt`, `session_id`, `project_uid`, `user_id`, `agent_outputs`,
and `metadata`. The agent fills in the output fields and returns them.

---

## Input / Output

### Input (from upstream agents)

```json
{
  "agent_outputs": {
    "intent_agent": { "tech_stack": {...}, "capabilities": [...], "constraints": [...] },
    "design_agent": { "blueprint": { "file_tree": [...], "design_system": {...} } },
    "seo_agent": { "pages": [...], "sitemap": {...} },
    "content_agent": { "pages": { "/": { "hero_headline": "..." } } }
  }
}
```

### Output (returned to orchestrator)

```json
{
  "status": "success",
  "build_success": true,
  "files_created": ["src/app/page.tsx", "src/app/layout.tsx", ...],
  "files_modified": [],
  "iterations_used": 1,
  "escalated": false,
  "model_used": "claude-sonnet-4-5-20250929",
  "total_tool_calls": 28,
  "preview_url": "https://e2b-abc123.e2b.dev",
  "screenshot_base64": "iVBOR...",
  "token_usage": { "input_tokens": 45000, "output_tokens": 12000 },
  "guardrails": { "placeholders": [], "missing_files": [], ... },
  "duration_ms": 87000
}
```

---

## Key Design Decisions

1. **Single LangGraph node** — The ReAct loop is managed by our own executor,
   not by LangGraph edges. LangGraph is used only for orchestrator compatibility.

2. **Model escalation** — Start with Sonnet (fast, cheap). Only escalate to
   Opus if the build fails after iteration 1. Most projects never escalate.

3. **Context compression** — When tool history gets too big, we summarize it
   before iteration 2 to stay within the context window.

4. **Write-lock enforcement** — Frontend can only write to `src/` and `public/`.
   This prevents conflicts with Backend Agent (which writes to `api/`, `lib/`).

5. **Soft guardrails** — Quality checks never block the build. They report
   issues that can be fixed later or flagged in the UI.

6. **MockSandbox for dev** — No E2B API key? The agent still runs with a mock
   sandbox that simulates all operations in memory.
