# Orchestrator Phase Management

Efficient context management system for orchestrator agent execution phases.

## Overview

This module provides a clean abstraction for managing context flow between agent execution phases in the orchestrator. It integrates with the existing `ContextHistoryService` while adding phase-specific functionality.

## Components

### 1. **AgentPhase** - Phase Definitions
Enum defining all orchestrator agent execution phases:
- Pre-code: `INTENT`, `BUSINESS`, `DESIGN`, `CONTENT`, `SEO`, `INTEGRATION`, `DATABASE`
- Code generation: `FRONTEND`, `BACKEND`
- Post-code: `TESTING`, `DEPLOYMENT`, `REVIEW`

### 2. **PhaseContextManager** - Context Management
Singleton service for storing and retrieving phase contexts with dependency management.

### 3. **PhaseMetadata** - Execution Tracking
Dataclass for tracking phase execution timing, status, and metadata.

## Usage

### Basic Context Storage

```python
from app.orchestrator.phases import phase_context_manager, AgentPhase

# Store context after agent execution
await phase_context_manager.store_phase_context(
    project_uid="proj_123",
    phase=AgentPhase.DESIGN,
    context_data={
        "color_scheme": "modern",
        "layout": "responsive",
        "components": ["Header", "Hero", "Footer"]
    },
    agent_name="architecture_agent",
    user_id=1,
    workspace_id=1
)
```

### Fetch Phase Context

```python
# Fetch specific phase context
architecture_context = await phase_context_manager.fetch_phase_context(
    project_uid="proj_123",
    phase=AgentPhase.DESIGN,
    user_id=1,
    workspace_id=1
)
# Returns: {"color_scheme": "modern", "layout": "responsive", ...}
```

### Fetch with Dependencies

```python
# Fetch phase context with all upstream dependencies
frontend_context = await phase_context_manager.fetch_context_with_dependencies(
    project_uid="proj_123",
    phase=AgentPhase.FRONTEND,
    user_id=1,
    workspace_id=1
)
# Returns: {
#     "business": {...},
#     "architecture": {...},
#     "content": {...},
#     "frontend": {...}
# }
```

### Track Phase Execution

```python
# Mark phase as started
metadata = phase_context_manager.mark_phase_started(
    project_uid="proj_123",
    phase=AgentPhase.FRONTEND,
    agent_name="frontend_agent"
)

# ... agent executes ...

# Store results (automatically marks as completed)
await phase_context_manager.store_phase_context(
    project_uid="proj_123",
    phase=AgentPhase.FRONTEND,
    context_data={"files": ["App.tsx", "index.html"]},
    agent_name="frontend_agent",
    user_id=1
)

# Get metadata
meta = phase_context_manager.get_phase_metadata(
    project_uid="proj_123",
    phase=AgentPhase.FRONTEND
)
print(meta.duration_ms)  # Execution time in milliseconds
```

## Integration with Agents

### In BaseAgent

```python
from app.orchestrator.phases import phase_context_manager, AgentPhase

class MyAgent(BaseAgent):
    async def execute(self, context: AgentContext) -> Dict[str, Any]:
        # Fetch upstream context
        upstream = await phase_context_manager.fetch_context_with_dependencies(
            project_uid=context.project_uid,
            phase=AgentPhase.FRONTEND,
            user_id=context.user_id,
            workspace_id=context.workspace_id
        )
        
        # Use upstream context
        design = upstream.get("architecture", {})
        content = upstream.get("content", {})
        
        # ... perform agent work ...
        result = {"files": [...], "structure": {...}}
        
        # Store results for downstream agents
        await phase_context_manager.store_phase_context(
            project_uid=context.project_uid,
            phase=AgentPhase.FRONTEND,
            context_data=result,
            agent_name=self.name,
            user_id=context.user_id,
            workspace_id=context.workspace_id
        )
        
        return result
```

### In Orchestrator Engine

```python
from app.orchestrator.phases import phase_context_manager, AgentPhase

# Start tracking
phase_context_manager.mark_phase_started(
    project_uid=project_uid,
    phase=AgentPhase.DESIGN,
    agent_name="architecture_agent"
)

# Execute agent...

# Get all metadata for reporting
all_meta = phase_context_manager.get_phase_metadata(project_uid)
for phase, meta in all_meta.items():
    print(f"{phase}: {meta.duration_ms}ms - {meta.status}")
```

## Phase Dependencies

Dependencies are automatically managed:

```python
# FRONTEND depends on: DESIGN, CONTENT
# BACKEND depends on: DATABASE, INTEGRATION
# TESTING depends on: FRONTEND, BACKEND

# Fetching FRONTEND context automatically includes DESIGN and CONTENT
context = await phase_context_manager.fetch_context_with_dependencies(
    project_uid="proj_123",
    phase=AgentPhase.FRONTEND,
    user_id=1
)
```

You can customize dependencies in [phase_definitions.py](phase_definitions.py#L110).

## Extension Points

### Add New Phases

```python
# In phase_definitions.py
class AgentPhase(str, Enum):
    # ... existing phases ...
    CUSTOM_PHASE = "custom_phase"
    
    @classmethod
    def get_dependencies(cls, phase: str) -> List[str]:
        dependencies = {
            # ... existing ...
            cls.CUSTOM_PHASE.value: [cls.BUSINESS.value, cls.DESIGN.value],
        }
        return dependencies.get(phase, [])
```

### Add Phase Groupings

```python
# In phase_definitions.py
@classmethod
def get_custom_group_phases(cls) -> List[str]:
    """Get custom phase group."""
    return [cls.PHASE1.value, cls.PHASE2.value]
```

### Custom Metadata

```python
# Store with custom metadata
await phase_context_manager.store_phase_context(
    project_uid="proj_123",
    phase=AgentPhase.DESIGN,
    context_data={...},
    agent_name="architecture_agent",
    user_id=1,
    metadata={
        "llm_model": "gpt-4",
        "token_count": 1500,
        "custom_field": "value"
    }
)

# Access later
meta = phase_context_manager.get_phase_metadata("proj_123", AgentPhase.DESIGN)
print(meta.metadata["llm_model"])
```

## Architecture

```
┌─────────────────────────────────────┐
│     PhaseContextManager             │
│  (Singleton - phase_context_manager)│
└─────────────┬───────────────────────┘
              │
              │ Integrates with
              ▼
┌─────────────────────────────────────┐
│   ContextHistoryService             │
│   (Existing service for persistence)│
└─────────────────────────────────────┘

Phase Flow:
┌────────┐     ┌────────┐     ┌──────────┐
│ INTENT │────▶│BUSINESS│────▶│  DESIGN  │
└────────┘     └────────┘     └──────────┘
                   │               │
                   ▼               ▼
              ┌────────┐     ┌──────────┐
              │DATABASE│     │ CONTENT  │
              └────────┘     └──────────┘
                   │               │
                   ▼               ▼
              ┌────────┐     ┌──────────┐
              │BACKEND │     │ FRONTEND │
              └────────┘     └──────────┘
                   │               │
                   └───────┬───────┘
                           ▼
                     ┌──────────┐
                     │ TESTING  │
                     └──────────┘
```

## Files

- `__init__.py` - Module exports
- `phase_definitions.py` - Phase enum and relationships
- `phase_metadata.py` - Execution metadata tracking
- `phase_context_manager.py` - Context storage/retrieval logic
- `README.md` - This file

## Benefits

✅ **Clean Separation** - Phases isolated from memory service phases  
✅ **Dependency Management** - Automatic upstream context fetching  
✅ **Extensible** - Easy to add new phases and relationships  
✅ **Efficient** - Parallel context fetching, caching  
✅ **Observable** - Execution tracking with metadata  
✅ **Type-Safe** - Enum-based phase definitions  

## Next Steps

1. **Integrate with orchestrator engine** - Use in pipeline execution
2. **Add phase validation** - Ensure dependencies are met before execution
3. **Add phase caching** - Cache frequently accessed contexts
4. **Add phase events** - Emit events on phase transitions
5. **Add phase snapshots** - Save/restore phase state for resume
