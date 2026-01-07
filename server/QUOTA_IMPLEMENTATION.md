# User and Project Quota Implementation Summary

## Changes Made

This implementation adds user and project quota restrictions with minimal, reliable code:

### 1. **Constants Added** (user.py)
```python
MAX_PROJECTS_PER_USER = 20
MAX_REQUESTS_PER_PROJECT = 100
```

### 2. **Project Limit Check** (ProjectService.create_project)
- Checks if user already has 20 projects before allowing new project creation
- Returns HTTP 429 (Too Many Requests) if limit exceeded
- Only counts non-deleted projects

### 3. **Request Count Tracking** (Project model)
- Added `requests_count` field to track generation requests per project
- Defaults to 0 for new projects

### 4. **Request Limit Enforcement** (ProjectService)
- New method: `check_and_increment_request_count()`
- Checks if project has reached 100 requests limit
- Increments counter atomically if limit not reached
- Returns HTTP 429 if limit exceeded

### 5. **Integration Points** 
- **Generate Router**: `/generate/stream` endpoint checks limits before generation
- **Context Router**: `/gencontext` endpoint checks limits before context generation

## API Error Responses

### Project Limit Exceeded (429)
```json
{
  "detail": "Project limit exceeded. Maximum 20 projects allowed per user."
}
```

### Request Limit Exceeded (429)  
```json
{
  "detail": "Request limit exceeded. Maximum 100 requests allowed per project."
}
```

## Database Migration Required

Add the following column to the `projects` table:
```sql
ALTER TABLE projects ADD COLUMN requests_count INTEGER NOT NULL DEFAULT 0;
```

## Performance Characteristics

- **Low Latency**: Single query to check project count, single atomic increment
- **Minimal Code**: Only 4 small changes to existing codebase
- **Reliable**: Uses database constraints and atomic operations
- **No Breaking Changes**: Existing functionality remains unchanged

## Quota Reset (Future Enhancement)

To reset quotas administratively:
```python
# Reset user's request counts for all projects
user_projects = db.query(Project).filter(Project.creator_id == user_id).all()
for project in user_projects:
    project.requests_count = 0
db.commit()
```