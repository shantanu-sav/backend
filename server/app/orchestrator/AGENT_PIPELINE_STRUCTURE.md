# Agent Execution Pipeline Structure

This document outlines the agent execution flow based on your pipeline diagram.

## Pipeline Phases

### Phase 1: Planning & Analysis
**ThinkAgent** - `think_agent`
- **Type**: SINGLE_PASS
- **Model**: GPT-4o
- **Timeout**: 60s
- **Purpose**: Determines project tech stack, capabilities, and constraints
- **Output**: 
  ```json
  {
    "tech_stack": {
      "frontend": "react",
      "backend": "node",
      "database": "postgresql"
    },
    "capabilities": [...],
    "constraints": [...]
  }
  ```

### Phase 2: Conditional Repair (Edit/Repeat Projects Only)
**RepairAgent** - `repair_agent`
- **Type**: SHALLOW_REACT
- **Model**: GPT-4o
- **Timeout**: 180s
- **Condition**: Only runs if `project_type in ["edit", "repeat", "edit"]`
- **Purpose**: Loads and modifies existing project code
- **Output**:
  ```json
  {
    "modified_files": [...],
    "changes_summary": "...",
    "validation_status": "success"
  }
  ```

### Phase 3: Design & Architecture (Parallel Execution)

These agents run in parallel for speed:

**IntegrationAgent** - `integration_agent`
- **Type**: SINGLE_PASS
- **Model**: GPT-4o
- **Timeout**: 120s
- **Purpose**: Plans business logic and third-party integrations
- **Output**: API design, integrations, data models

**ArchitectureAgent** - `architecture_agent`
- **Type**: SINGLE_PASS
- **Model**: GPT-4o
- **Timeout**: 90s
- **Purpose**: Creates visual design specifications
- **Output**: Design system, color palette, typography, components

**ReviewAgent** - `review_agent`
- **Type**: DEEPAGENT
- **Model**: GPT-4o
- **Timeout**: 120s
- **Purpose**: Reviews architecture decisions
- **Output**: Review score, issues, suggestions

### Phase 4: Content Generation
**ContentAgent** - `content_agent`
- **Type**: SHALLOW_REACT
- **Model**: GPT-4o-mini
- **Timeout**: 300s (5 minutes)
- **Purpose**: Generates business content via web research
- **Features**: 
  - Uses SSE (Server-Sent Events) for progress streaming
  - Integrates with existing context_worker
  - Streams via `context.emitter`
- **Output**:
  ```json
  {
    "business_content": {...},
    "research_data": [...],
    "qa_pairs": [...]
  }
  ```

### Phase 5: SEO Optimization
**SEOAgent** - `seo_agent`
- **Type**: SINGLE_PASS
- **Model**: GPT-4o
- **Timeout**: 60s
- **Purpose**: Optimizes project for search engines
- **Features**:
  - Generates SEO-friendly meta tags
  - Creates sitemap.xml and robots.txt
  - Adds structured data (Schema.org)
  - Generates Open Graph and Twitter Card tags
- **Output**:
  ```json
  {
    "meta_tags": {
      "title": "...",
      "description": "...",
      "keywords": [...]
    },
    "sitemap": "...",
    "robots_txt": "...",
    "structured_data": {...},
    "og_tags": {...}
  }
  ```

### Phase 6: Code Generation (Parallel Execution)

These agents run in parallel:

**FrontendAgent** - `frontend_agent`
- **Type**: SHALLOW_REACT
- **Model**: Gemini-2.0-Flash-Exp
- **Timeout**: 240s (4 minutes)
- **Purpose**: Generates frontend UI and components
- **Output**: Frontend files, components, routes, package.json

**BackendAgent** - `backend_agent`
- **Type**: SHALLOW_REACT
- **Model**: GPT-4o
- **Timeout**: 240s (4 minutes)
- **Purpose**: Generates backend API and database code
- **Output**: Backend files, API routes, database schema, migrations

### Phase 6: Deployment
**DeployAgent** - `deploy_agent`
- **Type**: DETERMINISTIC (pure code, no AI)
- **Model**: none
- **Timeout**: 180s (3 minutes)
- **Purpose**: Deploys to production infrastructure
- **Actions**:
  - Create GitHub repository (GitService)
  - Push code to repository
  - Deploy to Vercel (VercelService)
  - Set up Supabase (SupabaseService)
  - Configure environment variables
- **Output**:
  ```json
  {
    "github_repo": "...",
    "vercel_url": "...",
    "supabase_project_id": "...",
    "deployment_status": "success"
  }
  ```

### Phase 7: Testing & Quality Assurance
**AuditAgent** - `audit_agent`
- **Type**: DEEPAGENT (uses Deep Eval Model)
- **Model**: GPT-4o
- **Timeout**: 300s (5 minutes)
- **Purpose**: Automated testing and quality checks
- **Tests**:
  - Unit tests
  - Integration tests
  - Security scan
  - Performance metrics
  - Accessibility validation
  - Code quality metrics
- **Output**:
  ```json
  {
    "test_results": {...},
    "overall_score": 0.95,
    "issues_found": [...],
    "recommendations": [...]
  }
  ```

## Routing Configuration Examples

### Full Website Pipeline (New Project)
```json
{
  "pipeline_id": "website_full",
  "steps": [
    {"agent": "think_agent", "parallel": false},
    {
      "parallel": true,
      "agents": ["integration_agent", "architecture_agent", "review_agent"]
    },
    {"agent": "context_agent", "parallel": false},
    {
      "parallel": true,
      "agents": ["foreground_agent", "backend_agent"]
    },
    {"agent": "deploy_agent", "parallel": false},
    {"agent": "audit_agent", "parallel": false}
  ]
}
```

### Edit/Repair Pipeline (Existing Project)
```json
{
  "pipeline_id": "website_edit",
  "steps": [
    {"agent": "think_agent", "parallel": false},
    {
      "agent": "repair_agent",
      "parallel": false,
      "condition": {
        "key": "project_type",
        "value": ["edit", "repeat"]
      }
    },
    {"agent": "context_agent", "parallel": false},
    {
      "parallel": true,
      "agents": ["foreground_agent", "backend_agent"]
    },
    {"agent": "deploy_agent", "parallel": false},
    {"agent": "audit_agent", "parallel": false}
  ]
}
```

### Fast Landing Page Pipeline (Template-Based)
```json
{
  "pipeline_id": "landing_page_fast",
  "steps": [
    {"agent": "think_agent", "parallel": false},
    {"agent": "architecture_agent", "parallel": false},
    {"agent": "frontend_agent", "parallel": false},
    {"agent": "deploy_agent", "parallel": false}
  ]
}
```

## Agent Dependencies

**Data Flow (Sequential):**
```
think_agent (tech_stack)
  ↓
repair_agent (if edit mode)
  ↓
[integration_agent, architecture_agent, review_agent] (parallel)
  ↓
content_agent (business content)
  ↓
[frontend_agent, backend_agent] (parallel)
  ↓
deploy_agent (deployment URLs)
  ↓
audit_agent (final validation)
```

## Implementation Status

✅ **Scaffolded** (All methods defined, empty implementations):
- ThinkAgent
- RepairAgent
- IntegrationAgent
- DesignAgent
- ReviewAgent
- ContentAgent
- ForegroundAgent
- BackendAgent
- DeployAgent
- AuditAgent

❌ **TODO** (Logic to be implemented):
- All agent `build_graph()` methods
- All agent `validate_input()` methods
- Conditional routing based on project_type
- Parallel execution configuration
- Inter-agent data passing
- SSE streaming integration (ContentAgent)
- Deployment service integration (DeployAgent)
- Test automation (AuditAgent)

## Next Steps

1. **Implement LangGraph Native Routing**
   - Add conditional edges to GraphBuilder
   - Implement parallel execution branches
   - Add project_type condition for RepairAgent

2. **Implement Agent Logic (Priority Order)**
   - ThinkAgent: Tech stack determination (highest priority)
   - ContentAgent: SSE streaming integration
   - FrontendAgent & BackendAgent: Code generation
   - DeployAgent: Deployment automation
   - AuditAgent: Testing framework
   - RepairAgent: Code modification
   - IntegrationAgent, DesignAgent, ReviewAgent: Planning agents

3. **Create Pipeline Configurations**
   - website_full.json
   - website_edit.json
   - landing_page_fast.json
   - chatbot.json

4. **Testing**
   - Test each agent individually
   - Test sequential execution
   - Test parallel execution
   - Test conditional routing
   - Test full pipeline end-to-end

## Developer Notes

- All agents extend `BaseAgent`
- All agents are registered in `agents/__init__.py`
- Agents use AgentContext for data passing
- Checkpoint tracking happens automatically in GraphBuilder
- Use `context.emitter` for SSE streaming (ContentAgent)
- Use existing services (GitService, VercelService, SupabaseService) in DeployAgent
