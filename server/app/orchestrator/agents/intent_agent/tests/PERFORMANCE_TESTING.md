# IntentAgent Performance Testing

## Overview

Performance test suite to validate that the IntentAgent meets the **p95 latency ≤ 3s** SLA requirement.

## Quick Start

### Prerequisites
```bash
# Ensure ANTHROPIC_API_KEY is set
export ANTHROPIC_API_KEY="your-key-here"

# Or add to .env file in server/
echo "ANTHROPIC_API_KEY=your-key-here" >> .env
```

### Option 1: Run Standalone (Recommended)
```bash
cd server
./run_performance_test.sh
```

Interactive mode runs:
- **Quick test**: 20 requests (~1-2 minutes)
- **Standard test**: 100 requests (~5-10 minutes)
- **Stress test**: 200 requests (optional, ~10-20 minutes)

### Option 2: Run as Pytest

**Quick smoke test** (20 requests):
```bash
cd server
./run_performance_test.sh pytest
```

**All performance tests** (including 100 and 200 request tests):
```bash
cd server
./run_performance_test.sh pytest-all
```

**Individual tests**:
```bash
cd server
PYTHONPATH=$PWD pytest app/orchestrator/agents/intent_agent/tests/test_performance.py::test_p95_latency_quick -v -s
PYTHONPATH=$PWD pytest app/orchestrator/agents/intent_agent/tests/test_performance.py::test_p95_latency_standard -v -s
PYTHONPATH=$PWD pytest app/orchestrator/agents/intent_agent/tests/test_performance.py::test_p95_latency_stress -v -s
```

### Option 3: Run Directly with Python
```bash
cd server
PYTHONPATH=$PWD python app/orchestrator/agents/intent_agent/tests/test_performance.py
```

## Test Suite

| Test | Requests | Concurrency | Duration | Purpose |
|------|----------|-------------|----------|---------|
| `test_p95_latency_quick` | 20 | 5 | ~1-2 min | CI/CD smoke test |
| `test_p95_latency_standard` | 100 | 5 | ~5-10 min | Statistical p95 validation |
| `test_p95_latency_stress` | 200 | 10 | ~10-20 min | High load validation |
| `test_single_request_latency` | 1 | 1 | ~2-3 sec | Single request sanity check |

## Metrics Tracked

### Latency Percentiles
- **p50** (median): Typical response time
- **p95**: 95% of requests complete within this time (**SLA threshold: ≤3s**)
- **p99**: 99% of requests complete within this time
- Min/Max/Average

### Additional Metrics
- **Success rate**: % of requests that returned valid intent
- **Throughput**: Requests per second
- **Intent distribution**: Breakdown of classified intents (new_project, modification, bug_fix, etc.)

## Understanding Results

### Example Output
```
📊 Performance Test Results
══════════════════════════════════════════════════════════════════════

📈 Request Stats:
   Total Requests:      100
   Successful:          99 (99.0%)
   Failed:              1
   Total Time:          234.56s
   Throughput:          0.43 req/s

⏱️  Latency Percentiles:
   Min:                 1.234s
   p50 (median):        1.876s
   p75:                 2.123s
   p90:                 2.456s
   p95:                 2.678s  ✅ PASS
   p99:                 2.890s
   Max:                 3.123s
   Average:             1.945s

🎯 Intent Distribution:
   new_project          45 ( 45.0%)
   modification         30 ( 30.0%)
   bug_fix              15 ( 15.0%)
   plan                  9 (  9.0%)
   null                  1 (  1.0%)

══════════════════════════════════════════════════════════════════════
✅ SLA MET: p95 latency 2.678s is within 3.0s threshold
══════════════════════════════════════════════════════════════════════
```

### Pass/Fail Criteria

✅ **PASS** if:
- p95 latency ≤ 3.0s
- Success rate ≥ 95%

❌ **FAIL** if:
- p95 latency > 3.0s
- Success rate < 95%

## CI/CD Integration

Add to GitHub Actions or similar:

```yaml
- name: Run IntentAgent Performance Test
  env:
    ANTHROPIC_API_KEY: ${{ secrets.ANTHROPIC_API_KEY }}
  run: |
    cd server
    PYTHONPATH=$PWD pytest app/orchestrator/agents/intent_agent/tests/test_performance.py::test_p95_latency_quick -v
```

## Cost Estimation

**Per request cost** (Claude Sonnet 4):
- Input: ~2000-3000 tokens × $3/MTok = $0.006-0.009
- Output: ~400-600 tokens × $15/MTok = $0.006-0.009
- **Total: ~$0.012-0.018 per request**

**Test suite costs**:
- Quick test (20 requests): ~$0.24-0.36
- Standard test (100 requests): ~$1.20-1.80
- Stress test (200 requests): ~$2.40-3.60

## Troubleshooting

### "ANTHROPIC_API_KEY not set"
```bash
# Check if key is set
echo $ANTHROPIC_API_KEY

# Set for current session
export ANTHROPIC_API_KEY="your-key-here"

# Or add to .env file
echo "ANTHROPIC_API_KEY=your-key-here" >> server/.env
```

### "Module not found" errors
```bash
# Ensure PYTHONPATH is set
cd server
PYTHONPATH=$PWD python app/orchestrator/agents/intent_agent/tests/test_performance.py
```

### High p95 latency (>3s)
Possible causes:
- Network latency to Anthropic API
- API rate limiting / throttling
- Cold start (first request slower)
- Heavy system load

Recommendations:
1. Run multiple times to get consistent baseline
2. Check Anthropic API status
3. Reduce concurrency if hitting rate limits
4. Exclude outliers (p99, max) when debugging

### API rate limits
If you hit rate limits:
```python
# Reduce concurrency in test file
await run_load_test(num_requests=100, concurrency=3, ...)  # Lower from 5 to 3
```

## Monitoring in Production

Query `ai_api_logs` table for historical p95:

```sql
SELECT 
    DATE(created_at) as date,
    PERCENTILE_CONT(0.95) WITHIN GROUP (ORDER BY execution_seconds) as p95_seconds,
    COUNT(*) as total_calls,
    AVG(execution_seconds) as avg_seconds
FROM ai_api_logs
WHERE prompt_type = 'GENERAL_QUERY'
  AND created_at > NOW() - INTERVAL '30 days'
GROUP BY DATE(created_at)
ORDER BY date DESC;
```

## Next Steps

After validating p95 ≤ 3s:
1. **Set up monitoring**: Add alerting if p95 exceeds threshold
2. **Regular testing**: Run weekly/monthly to catch regressions
3. **Optimize**: If p95 approaches 3s, investigate optimization opportunities
4. **Scale testing**: Test with higher concurrency (50-100 concurrent) to validate production load

## References

- Test file: `app/orchestrator/agents/intent_agent/tests/test_performance.py`
- IntentAgent: `app/orchestrator/agents/intent_agent/intent_agent.py`
- Latency logging: Lines 310, 493 in intent_agent.py
- Database schema: `app/models/ai_api_log.py`
