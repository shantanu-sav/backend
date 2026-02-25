"""
Orchestrator Tracking API - Quick Reference
============================================

## Available Endpoints

### 1. Get Session Status
```
GET /orchestrator/sessions/{session_id}
```
Returns complete session status including:
- Pipeline state (CREATED, RUNNING, COMPLETED, FAILED)
- Current agent being executed
- Progress percentage
- All agent results
- Error details (if failed)

**Example:**
```bash
curl http://localhost:8000/api/v1/orchestrator/sessions/orch_abc123
```

**Response:**
```json
{
  "session_id": "orch_abc123",
  "project_uid": "proj_xyz",
  "pipeline_name": "website_builder",
  "state": "running",
  "current_agent": "code_gen_agent",
  "progress_pct": 50,
  "agent_results": [
    {
      "agent_name": "planner_agent",
      "state": "completed",
      "output": {"plan": "..."},
      "error": null,
      "duration_ms": 2500
    }
  ],
  "started_at": "2026-02-25T10:00:00",
  "error": null
}
```

---

### 2. Get Session Checkpoints (with project_uid filter)
```
GET /orchestrator/sessions/{session_id}/checkpoints?project_uid={project_uid}
```
Returns all checkpoints with saved data for resume capability.
**Optional project_uid query parameter validates session belongs to project.**

**Example:**
```bash
# Without project filter
curl http://localhost:8000/api/v1/orchestrator/sessions/orch_abc123/checkpoints

# With project filter (accurate results)
curl http://localhost:8000/api/v1/orchestrator/sessions/orch_abc123/checkpoints?project_uid=proj_xyz
```

**Response:**
```json
{
  "session_id": "orch_abc123",
  "project_uid": "proj_xyz",
  "checkpoints": {
    "planner_agent": {
      "status": "completed",
      "data": {"plan": "..."},
      "started_at": 1708862400.0,
      "retry_count": 0
    },
    "code_gen_agent": {
      "status": "running",
      "data": null,
      "started_at": 1708862425.0,
      "retry_count": 1
    }
  }
}
```

---

### 3. Track All Agents
```
GET /orchestrator/sessions/{session_id}/agents
```
Track execution details for all agents in the pipeline.

**Example:**
```bash
curl http://localhost:8000/api/v1/orchestrator/sessions/orch_abc123/agents
```

**Response:**
```json
{
  "session_id": "orch_abc123",
  "agents": [
    {
      "agent_name": "planner_agent",
      "state": "completed",
      "retry_count": 0,
      "output": {"plan": "..."},
      "error": null,
      "duration_ms": 2500
    },
    {
      "agent_name": "code_gen_agent",
      "state": "running",
      "retry_count": 1,
      "output": null,
      "error": null,
      "duration_ms": null
    }
  ]
}
```

---

### 4. Get All Sessions for a Project
```
GET /orchestrator/projects/{project_uid}/sessions
```
Returns all orchestrator sessions for a specific project.

**Example:**
```bash
curl http://localhost:8000/api/v1/orchestrator/projects/proj_xyz/sessions
```

**Response:**
```json
{
  "project_uid": "proj_xyz",
  "sessions": [
    {
      "session_id": "orch_abc123",
      "pipeline_name": "website_builder",
      "state": "completed",
      "started_at": "1708862400.0",
      "finished_at": "1708862500.0",
      "progress_pct": 100
    },
    {
      "session_id": "orch_def456",
      "pipeline_name": "website_builder",
      "state": "running",
      "started_at": "1708863000.0",
      "finished_at": "",
      "progress_pct": 60
    }
  ]
}
```

---

### 5. Get Orchestrator Checkpoints for a Project
```
GET /orchestrator/projects/{project_uid}/checkpoints
```
Returns **ONLY orchestrator checkpoints** for the project (not context_generation or website_generation).

**Example:**
```bash
curl http://localhost:8000/api/v1/orchestrator/projects/proj_xyz/checkpoints
```

**Response:**
```json
{
  "project_uid": "proj_xyz",
  "checkpoints": {
    "planner_agent": {
      "status": "completed",
      "timestamp": 1708862400,
      "message": null
    },
    "code_gen_agent": {
      "status": "completed",
      "timestamp": 1708862425,
      "message": null
    },
    "last_updated": 1708862425
  }
}
```

---

### 6. Health Check
```
GET /orchestrator/health
```
Quick health check for orchestrator API.

**Example:**
```bash
curl http://localhost:8000/api/v1/orchestrator/health
```

**Response:**
```json
{
  "status": "healthy",
  "service": "orchestrator"
}
```

---

## Error Responses

**404 Not Found:**
```json
{
  "detail": "Session orch_abc123 not found"
}
```

---

## Use Cases

### Monitor Pipeline Progress
```python
import requests

session_id = "orch_abc123"
response = requests.get(f"http://localhost:8000/api/v1/orchestrator/sessions/{session_id}")
status = response.json()

print(f"Pipeline: {status['pipeline_name']}")
print(f"State: {status['state']}")
print(f"Progress: {status['progress_pct']}%")
print(f"Current Agent: {status['current_agent']}")
```

### Check Checkpoint Data for Resume
```python
response = requests.get(f"http://localhost:8000/api/v1/orchestrator/sessions/{session_id}/checkpoints")
checkpoints = response.json()['checkpoints']

# Find last completed agent
for agent_name, checkpoint in checkpoints.items():
    if checkpoint['status'] == 'completed':
        print(f"{agent_name}: DONE")
        print(f"  Output: {checkpoint['data']}")
```

### Track Agent Retries
```python
response = requests.get(f"http://localhost:8000/api/v1/orchestrator/sessions/{session_id}/agents")
agents = response.json()['agents']

for agent in agents:
    if agent['retry_count'] > 0:
        print(f"{agent['agent_name']} retried {agent['retry_count']} times")
```

---

## Integration with Existing Systems

### Database Tracking
All checkpoint data also stored in PostgreSQL `jobs` table:
```sql
SELECT 
  job_name, 
  current_checkpoint, 
  checkpoint_status,
  checkpoints_history
FROM jobs
WHERE metadata->>'session_id' = 'orch_abc123';
```

### Redis Tracking
SessionService also tracks checkpoints:
```python
from app.services.v1.session_service import SessionService

checkpoints = await SessionService.get_all_checkpoints(project_uid)
# Returns {"orchestrator": {...}, "context_generation": {...}, "website_generation": {...}}
```

---

## Clean & Minimal

✅ Only 4 endpoints - no overhead
✅ Clear responses - easy to parse
✅ Dual tracking - Redis + PostgreSQL
✅ Real-time updates via existing SSE (separate endpoint)
