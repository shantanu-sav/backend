# Branch Protection Configuration
# This documents the required branch protection rules that should be set up in GitHub repo settings

## Main Branch Protection Rules

### Required Status Checks:
- Pre-commit Quality Gates
- Code Quality Checks  
- Security Scans
- CodeQL Analysis (for security)
- Tests and Coverage
- FastAPI Application Validation

### Branch Protection Settings:
- ✅ Require status checks to pass before merging
- ✅ Require branches to be up to date before merging
- ✅ Require pull request reviews before merging (minimum 1 reviewer)
- ✅ Dismiss stale pull request approvals when new commits are pushed
- ✅ Require review from code owners (if CODEOWNERS file exists)
- ✅ Restrict pushes that create files larger than 100MB
- ✅ Require signed commits (recommended)
- ✅ Require linear history
- ✅ Include administrators in restrictions

### Auto-merge Criteria:
All the following must pass:
1. Coverage >= 95%
2. All linting checks pass (flake8, black, mypy)
3. All security scans pass (no high/critical vulnerabilities)
4. All tests pass
5. Pre-commit hooks pass
6. FastAPI app validation passes
7. At least 1 approved review

## Setup Instructions:

1. Go to Repository Settings > Branches
2. Add rule for "main" branch
3. Enable all the protection rules listed above
4. Add the required status checks listed above

## Quality Gates Summary:

### ❌ BLOCKING (Will prevent merge):
- Coverage below 95%
- Any linting failures (flake8, black formatting, mypy type errors)
- High or critical security vulnerabilities
- Any failing tests
- Pre-commit hook failures
- FastAPI app import/startup failures

### ⚠️ NON-BLOCKING (Warnings only):
- Medium severity security vulnerabilities
- Code complexity warnings (if within limits)

This ensures that no code can be merged without meeting all quality standards.
