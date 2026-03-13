# Phase Management Architecture

## System Overview

```
┌─────────────────────────────────────────────────────────────────┐
│                    ORCHESTRATOR ENGINE                          │
│  ┌───────────────────────────────────────────────────────────┐  │
│  │  Agent Execution Loop                                     │  │
│  │  ┌─────────┐  ┌─────────┐  ┌─────────┐  ┌─────────┐     │  │
│  │  │ Intent  │→ │Business │→ │ Design  │→ │Frontend │ ... │  │
│  │  │ Agent   │  │ Agent   │  │ Agent   │  │ Agent   │     │  │
│  │  └─────────┘  └─────────┘  └─────────┘  └─────────┘     │  │
│  └──────────────────────┬────────────────────────────────────┘  │
│                         │                                        │
│                         ▼                                        │
│  ┌───────────────────────────────────────────────────────────┐  │
│  │         PhaseContextManager (Singleton)                   │  │
│  │  ┌─────────────────────────────────────────────────────┐  │  │
│  │  │ • store_phase_context()                             │  │  │
│  │  │ • fetch_phase_context()                             │  │  │
│  │  │ • fetch_context_with_dependencies()                 │  │  │
│  │  │ • mark_phase_started()                              │  │  │
│  │  │ • get_phase_metadata()                              │  │  │
│  │  └─────────────────────────────────────────────────────┘  │  │
│  └──────────────────────┬────────────────────────────────────┘  │
└─────────────────────────┼────────────────────────────────────────┘
                          │
                          ▼
┌─────────────────────────────────────────────────────────────────┐
│              ContextHistoryService (Existing)                   │
│  ┌───────────────────────────────────────────────────────────┐  │
│  │ • save_context_phase()                                    │  │
│  │ • get_context_phase()                                     │  │
│  │ • get_context_history()                                   │  │
│  └───────────────────────────────────────────────────────────┘  │
└─────────────────────────┬───────────────────────────────────────┘
                          │
                          ▼
┌─────────────────────────────────────────────────────────────────┐
│                      Database (PostgreSQL)                      │
│               context_history table (JSONB storage)             │
└─────────────────────────────────────────────────────────────────┘
```

## Phase Dependency Graph

```
                    ┌──────────┐
                    │  INTENT  │
                    └─────┬────┘
                          │
                          ▼
                    ┌──────────┐
                    │ BUSINESS │
                    └─────┬────┘
                          │
          ┌───────────────┼───────────────┐
          │               │               │
          ▼               ▼               ▼
    ┌─────────┐     ┌─────────┐    ┌────────────┐
    │ DESIGN  │     │ CONTENT │    │INTEGRATION │
    └────┬────┘     └────┬────┘    └─────┬──────┘
         │               │                │
         │               │                ▼
         │               │          ┌──────────┐
         │               │          │ DATABASE │
         │               │          └─────┬────┘
         │               │                │
         │               │                ▼
         └───────┬───────┘          ┌──────────┐
                 │                  │ BACKEND  │
                 ▼                  └─────┬────┘
           ┌──────────┐                   │
           │ FRONTEND │                   │
           └─────┬────┘                   │
                 └───────┬────────────────┘
                         │
                         ▼
                   ┌──────────┐
                   │ TESTING  │
                   └─────┬────┘
                         │
                         ▼
                   ┌──────────┐
                   │DEPLOYMENT│
                   └─────┬────┘
                         │
                         ▼
                   ┌──────────┐
                   │  REVIEW  │
                   └──────────┘
```

## Context Flow Example

```
Project: proj_123

1. INTENT Agent runs:
   ┌─────────────────────────────────────┐
   │ Phase: INTENT                       │
   │ Context: {"intent": "website",      │
   │          "complexity": "medium"}    │
   └─────────────────────────────────────┘
                    │
                    │ stored via phase_context_manager
                    ▼
   ┌─────────────────────────────────────┐
   │ ContextHistoryService               │
   │ project: proj_123                   │
   │ phase: "intent"                     │
   └─────────────────────────────────────┘

2. BUSINESS Agent runs:
   ┌─────────────────────────────────────┐
   │ Fetch: INTENT context               │
   │ ← {"intent": "website", ...}        │
   └─────────────────────────────────────┘
                    │
                    ▼
   ┌─────────────────────────────────────┐
   │ Execute: Business Analysis          │
   │ Using: intent = "website"           │
   └─────────────────────────────────────┘
                    │
                    ▼
   ┌─────────────────────────────────────┐
   │ Store: BUSINESS context             │
   │ {"business_name": "TechCorp",       │
   │  "industry": "SaaS", ...}           │
   └─────────────────────────────────────┘

3. FRONTEND Agent runs:
   ┌─────────────────────────────────────┐
   │ Fetch with dependencies:            │
   │ - INTENT context                    │
   │ - BUSINESS context                  │
   │ - DESIGN context                    │
   │ - CONTENT context                   │
   └─────────────────────────────────────┘
                    │
                    ▼
   ┌─────────────────────────────────────┐
   │ Execute: Frontend Generation        │
   │ Using all upstream context          │
   └─────────────────────────────────────┘
                    │
                    ▼
   ┌─────────────────────────────────────┐
   │ Store: FRONTEND context             │
   │ {"files": [...], "structure": ...}  │
   └─────────────────────────────────────┘
```

## Class Structure

```
┌──────────────────────────────────┐
│       AgentPhase (Enum)          │
├──────────────────────────────────┤
│ + INTENT                         │
│ + BUSINESS                       │
│ + DESIGN                         │
│ + CONTENT                        │
│ + SEO                            │
│ + INTEGRATION                    │
│ + DATABASE                       │
│ + FRONTEND                       │
│ + BACKEND                        │
│ + TESTING                        │
│ + DEPLOYMENT                     │
│ + REVIEW                         │
├──────────────────────────────────┤
│ + get_all_phases()               │
│ + get_precode_phases()           │
│ + get_code_phases()              │
│ + get_postcode_phases()          │
│ + get_dependencies(phase)        │
└──────────────────────────────────┘

┌──────────────────────────────────┐
│      PhaseMetadata               │
├──────────────────────────────────┤
│ - phase: str                     │
│ - status: str                    │
│ - started_at: datetime           │
│ - completed_at: datetime         │
│ - duration_ms: int               │
│ - agent_name: str                │
│ - error: str                     │
│ - output_keys: list              │
│ - metadata: dict                 │
├──────────────────────────────────┤
│ + start(agent_name)              │
│ + complete(output_keys)          │
│ + fail(error)                    │
│ + to_dict()                      │
│ + from_dict(data)                │
└──────────────────────────────────┘

┌──────────────────────────────────┐
│   PhaseContextManager            │
├──────────────────────────────────┤
│ - _context_history_service       │
│ - _phase_metadata_cache          │
├──────────────────────────────────┤
│ + store_phase_context()          │
│ + fetch_phase_context()          │
│ + fetch_context_with_dependencies│
│ + get_all_phase_contexts()       │
│ + get_phase_metadata()           │
│ + mark_phase_started()           │
│ + clear_project_metadata()       │
└──────────────────────────────────┘
```

## Integration Points

```
┌────────────────────────────────────────────────────────────┐
│ 1. BaseAgent.execute()                                     │
│    • Fetch upstream context                                │
│    • Use phase_context_manager.fetch_context_with_...()    │
└────────────────────────────────────────────────────────────┘

┌────────────────────────────────────────────────────────────┐
│ 2. Orchestrator Engine                                     │
│    • Mark phase started                                    │
│    • Store agent results                                   │
│    • Get timing metadata                                   │
└────────────────────────────────────────────────────────────┘

┌────────────────────────────────────────────────────────────┐
│ 3. Pipeline Definitions                                    │
│    • Map agents to phases                                  │
│    • Define phase relationships                            │
└────────────────────────────────────────────────────────────┘

┌────────────────────────────────────────────────────────────┐
│ 4. Status API                                              │
│    • Return phase metadata                                 │
│    • Show phase progress                                   │
└────────────────────────────────────────────────────────────┘

┌────────────────────────────────────────────────────────────┐
│ 5. Session Cleanup                                         │
│    • Clear phase metadata cache                            │
│    • Clean up project data                                 │
└────────────────────────────────────────────────────────────┘
```

## Data Storage Model

```
Database: context_history table
┌─────────────┬──────────┬───────────────┬──────────────┐
│ project_uid │ user_id  │ workspace_id  │   context    │
├─────────────┼──────────┼───────────────┼──────────────┤
│ proj_123    │    1     │      1        │ {            │
│             │          │               │   "intent": {│
│             │          │               │     ...      │
│             │          │               │   },         │
│             │          │               │   "business":│
│             │          │               │   {          │
│             │          │               │     ...      │
│             │          │               │   },         │
│             │          │               │   ...        │
│             │          │               │ }            │
└─────────────┴──────────┴───────────────┴──────────────┘

In-Memory: Phase Metadata Cache
┌──────────────────────────────────────────────────────────┐
│ _phase_metadata_cache                                    │
│ {                                                        │
│   "phase_metadata_proj_123": {                          │
│     "intent": PhaseMetadata(...),                       │
│     "business": PhaseMetadata(...),                     │
│     \"architecture\": PhaseMetadata(...),                       │
│     ...                                                  │
│   },                                                     │
│   "phase_metadata_proj_456": { ... }                    │
│ }                                                        │
└──────────────────────────────────────────────────────────┘
```

## Performance Characteristics

```
Operation                            Time Complexity    Notes
─────────────────────────────────────────────────────────────
store_phase_context()                O(1)              Direct DB write
fetch_phase_context()                O(1)              Single DB query
fetch_context_with_dependencies()    O(n)              Parallel fetch (n=deps)
get_phase_metadata()                 O(1)              In-memory cache
mark_phase_started()                 O(1)              Memory only
clear_project_metadata()             O(1)              Dict delete
```

## Thread Safety

```
PhaseContextManager: Thread-safe
├── Uses async/await (no shared state issues)
├── Lazy service loading (singleton pattern)
└── Cache is per-instance (no conflicts)

ContextHistoryService: Thread-safe
├── Database operations (atomic)
└── Async methods (concurrent-safe)
```

## Extension Points Summary

1. **Add new phases** → Edit `AgentPhase` enum
2. **Modify dependencies** → Edit `get_dependencies()`
3. **Add phase groups** → Add class methods to `AgentPhase`
4. **Custom metadata** → Pass to `store_phase_context(metadata={...})`
5. **Custom validation** → Subclass `PhaseContextManager`
6. **Custom storage** → Override `_get_context_history_service()`

---

**Architecture Philosophy:**
- **Minimal** - Only essential components
- **Extensible** - Easy to add features
- **Clean** - Clear separation of concerns
- **Efficient** - Parallel operations where possible
- **Safe** - No breaking changes to existing code
