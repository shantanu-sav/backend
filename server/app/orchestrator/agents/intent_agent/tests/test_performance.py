"""
Performance Testing for IntentAgent
===================================

Load test suite to validate p95 latency requirements (≤3s).

Usage:
    # Run as pytest (requires API key)
    pytest app/orchestrator/agents/intent_agent/tests/test_performance.py -v -s

    # Run standalone
    cd server && PYTHONPATH=$PWD python app/orchestrator/agents/intent_agent/tests/test_performance.py

Metrics tracked:
    - p50, p95, p99 latency
    - Min/Max/Average response time
    - Success rate
    - Throughput (requests/second)

Requirements:
    - ANTHROPIC_API_KEY environment variable
    - Server NOT running (direct agent calls)
"""

import asyncio
import os
import statistics
import time
from typing import Dict, List, Tuple
from unittest.mock import MagicMock, AsyncMock

import pytest

from app.orchestrator.agents.intent_agent.intent_agent import IntentAgent
from app.orchestrator.agents.base_agent import AgentContext
from app.core.config import settings
from app.utils.model_manager import ModelManager


# ---------------------------------------------------------------------------
# Test Prompts (diverse scenarios)
# ---------------------------------------------------------------------------

TEST_PROMPTS = [
    # Simple projects (expected: ~1-2s)
    "Build a simple portfolio website with home and about pages",
    "Create a landing page for my photography business",
    "I need a basic blog site",
    "Make a simple resume website",
    
    # Standard projects (expected: ~1.5-2.5s)
    "Build an e-commerce site with product catalog, cart, and Stripe checkout",
    "Create a SaaS dashboard with user authentication and analytics",
    "I want a food delivery app with restaurant listings and order tracking",
    "Build a real estate website with property search and contact forms",
    
    # Complex projects (expected: ~2-3s)
    "Create a comprehensive project management tool with teams, tasks, kanban boards, time tracking, file uploads, notifications, and Stripe billing",
    "Build a social media platform with user profiles, posts, comments, likes, messaging, notifications, and image uploads",
    
    # Modifications (expected: ~1.5-2.5s)
    "Add a wishlist feature to the existing e-commerce site",
    "Implement user reviews and ratings for products",
    
    # Bug fixes (expected: ~1-2s)
    "The checkout button is not working on mobile devices",
    "Fix the login form validation errors",
    
    # Edge cases
    "Create a website",  # Minimal
    "Build an enterprise-grade multi-tenant SaaS platform with SSO, RBAC, audit logs, API gateway, microservices architecture, real-time collaboration, advanced analytics, AI-powered recommendations, and white-label customization",  # Very complex
]

# Project memory for modification/bug_fix intents
SAMPLE_PROJECT_MEMORY = {
    "business_name": "TestCo",
    "business_type": "ecommerce",
    "existing_pages": ["home", "shop", "product-detail", "cart", "checkout"],
    "existing_features": ["product-catalog", "shopping-cart", "stripe-checkout"],
}


# ---------------------------------------------------------------------------
# Helper Functions
# ---------------------------------------------------------------------------

def make_context(prompt: str, project_memory: Dict = None) -> AgentContext:
    """Create an AgentContext for testing."""
    emitter = MagicMock()
    emitter.emit_progress = AsyncMock()
    
    metadata = {}
    if project_memory:
        metadata["project_memory"] = project_memory
    
    return AgentContext({
        "session_id": f"perf_test_{int(time.time() * 1000)}",
        "project_uid": "proj_perf_test",
        "user_id": 999,
        "prompt": prompt,
        "agent_outputs": {},
        "emitter": emitter,
        "model_manager": ModelManager(),  # Use real ModelManager
        "metadata": metadata,
    })


async def run_single_request(agent: IntentAgent, prompt: str, project_memory: Dict = None) -> Tuple[float, bool, str]:
    """
    Run a single intent classification request.
    
    Returns:
        (latency_seconds, success, intent)
    """
    context = make_context(prompt, project_memory)
    start = time.monotonic()
    
    try:
        result = await agent.execute(context)
        elapsed = time.monotonic() - start
        
        intent = result.get("intent")
        success = intent is not None
        
        return (elapsed, success, intent)
    
    except Exception as e:
        elapsed = time.monotonic() - start
        print(f"❌ Request failed: {e}")
        return (elapsed, False, "error")


async def run_load_test(
    num_requests: int = 100,
    concurrency: int = 5,
    include_modifications: bool = True
) -> Dict:
    """
    Run load test with specified parameters.
    
    Args:
        num_requests: Total number of requests to make
        concurrency: Number of concurrent requests
        include_modifications: Whether to test modification/bug_fix intents
    
    Returns:
        Dict with performance metrics
    """
    print(f"\n{'='*70}")
    print(f"🚀 Starting Load Test")
    print(f"{'='*70}")
    print(f"Total Requests: {num_requests}")
    print(f"Concurrency: {concurrency}")
    print(f"Include Modifications: {include_modifications}")
    print(f"{'='*70}\n")
    
    # Check API key
    if not settings.anthropic_api_key:
        raise ValueError("ANTHROPIC_API_KEY not set in environment")
    
    agent = IntentAgent()
    
    # Generate test cases
    test_cases = []
    for i in range(num_requests):
        prompt_idx = i % len(TEST_PROMPTS)
        prompt = TEST_PROMPTS[prompt_idx]
        
        # Add project memory for modification/bug_fix prompts
        project_memory = None
        if include_modifications and any(kw in prompt.lower() for kw in ["add", "fix", "implement", "not working"]):
            project_memory = SAMPLE_PROJECT_MEMORY
        
        test_cases.append((prompt, project_memory))
    
    # Run requests with concurrency control
    latencies = []
    successes = []
    intents = []
    
    start_time = time.monotonic()
    
    # Process in batches to control concurrency
    for i in range(0, len(test_cases), concurrency):
        batch = test_cases[i:i + concurrency]
        
        tasks = [
            run_single_request(agent, prompt, pm)
            for prompt, pm in batch
        ]
        
        results = await asyncio.gather(*tasks)
        
        for latency, success, intent in results:
            latencies.append(latency)
            successes.append(success)
            intents.append(intent)
        
        # Progress update
        completed = min(i + concurrency, len(test_cases))
        avg_latency = statistics.mean(latencies) if latencies else 0
        print(f"✓ Completed {completed}/{num_requests} requests | Avg: {avg_latency:.2f}s")
    
    total_time = time.monotonic() - start_time
    
    # Calculate metrics
    latencies_sorted = sorted(latencies)
    n = len(latencies_sorted)
    
    metrics = {
        "total_requests": num_requests,
        "successful_requests": sum(successes),
        "failed_requests": num_requests - sum(successes),
        "success_rate": sum(successes) / num_requests * 100,
        
        "min_latency": min(latencies),
        "max_latency": max(latencies),
        "avg_latency": statistics.mean(latencies),
        "median_latency": statistics.median(latencies),
        
        "p50_latency": latencies_sorted[int(n * 0.50)],
        "p75_latency": latencies_sorted[int(n * 0.75)],
        "p90_latency": latencies_sorted[int(n * 0.90)],
        "p95_latency": latencies_sorted[int(n * 0.95)],
        "p99_latency": latencies_sorted[int(n * 0.99)] if n >= 100 else latencies_sorted[-1],
        
        "total_time": total_time,
        "throughput": num_requests / total_time,
        
        "intent_distribution": {
            intent: intents.count(intent) for intent in set(intents)
        },
    }
    
    return metrics


def print_metrics(metrics: Dict) -> None:
    """Pretty print performance metrics."""
    print(f"\n{'='*70}")
    print(f"📊 Performance Test Results")
    print(f"{'='*70}\n")
    
    print(f"📈 Request Stats:")
    print(f"   Total Requests:      {metrics['total_requests']}")
    print(f"   Successful:          {metrics['successful_requests']} ({metrics['success_rate']:.1f}%)")
    print(f"   Failed:              {metrics['failed_requests']}")
    print(f"   Total Time:          {metrics['total_time']:.2f}s")
    print(f"   Throughput:          {metrics['throughput']:.2f} req/s")
    
    print(f"\n⏱️  Latency Percentiles:")
    print(f"   Min:                 {metrics['min_latency']:.3f}s")
    print(f"   p50 (median):        {metrics['p50_latency']:.3f}s")
    print(f"   p75:                 {metrics['p75_latency']:.3f}s")
    print(f"   p90:                 {metrics['p90_latency']:.3f}s")
    print(f"   p95:                 {metrics['p95_latency']:.3f}s  {'✅ PASS' if metrics['p95_latency'] <= 3.0 else '❌ FAIL'}")
    print(f"   p99:                 {metrics['p99_latency']:.3f}s")
    print(f"   Max:                 {metrics['max_latency']:.3f}s")
    print(f"   Average:             {metrics['avg_latency']:.3f}s")
    
    print(f"\n🎯 Intent Distribution:")
    for intent, count in sorted(metrics['intent_distribution'].items(), key=lambda x: x[1], reverse=True):
        print(f"   {intent:20} {count:3d} ({count/metrics['total_requests']*100:5.1f}%)")
    
    print(f"\n{'='*70}")
    
    # SLA check
    p95 = metrics['p95_latency']
    threshold = 3.0
    
    if p95 <= threshold:
        print(f"✅ SLA MET: p95 latency {p95:.3f}s is within {threshold}s threshold")
    else:
        print(f"❌ SLA BREACH: p95 latency {p95:.3f}s exceeds {threshold}s threshold by {p95-threshold:.3f}s")
    
    print(f"{'='*70}\n")


# ---------------------------------------------------------------------------
# Pytest Tests
# ---------------------------------------------------------------------------

@pytest.mark.live
@pytest.mark.asyncio
async def test_p95_latency_quick():
    """
    Quick smoke test: 20 requests, p95 ≤ 3s.
    
    This is fast enough for CI/CD pipelines.
    """
    metrics = await run_load_test(num_requests=20, concurrency=5, include_modifications=False)
    print_metrics(metrics)
    
    assert metrics['p95_latency'] <= 3.0, f"p95 latency {metrics['p95_latency']:.3f}s exceeds 3s threshold"
    assert metrics['success_rate'] >= 95.0, f"Success rate {metrics['success_rate']:.1f}% below 95%"


@pytest.mark.live
@pytest.mark.asyncio
@pytest.mark.slow
async def test_p95_latency_standard():
    """
    Standard load test: 100 requests, p95 ≤ 3s.
    
    This provides statistically significant p95 measurement.
    """
    metrics = await run_load_test(num_requests=100, concurrency=5, include_modifications=True)
    print_metrics(metrics)
    
    assert metrics['p95_latency'] <= 3.0, f"p95 latency {metrics['p95_latency']:.3f}s exceeds 3s threshold"
    assert metrics['success_rate'] >= 98.0, f"Success rate {metrics['success_rate']:.1f}% below 98%"


@pytest.mark.live
@pytest.mark.asyncio
@pytest.mark.slow
async def test_p95_latency_stress():
    """
    Stress test: 200 requests with higher concurrency, p95 ≤ 3s.
    
    Validates performance under higher load.
    """
    metrics = await run_load_test(num_requests=200, concurrency=10, include_modifications=True)
    print_metrics(metrics)
    
    assert metrics['p95_latency'] <= 3.0, f"p95 latency {metrics['p95_latency']:.3f}s exceeds 3s threshold"
    assert metrics['success_rate'] >= 95.0, f"Success rate {metrics['success_rate']:.1f}% below 95%"


@pytest.mark.live
@pytest.mark.asyncio
async def test_single_request_latency():
    """
    Single request test: validate typical latency is well under 3s.
    
    Most requests should complete in 1-2.5s.
    """
    agent = IntentAgent()
    prompt = "Build an e-commerce site with Stripe checkout"
    
    latency, success, intent = await run_single_request(agent, prompt)
    
    print(f"\n✓ Single request completed in {latency:.3f}s")
    print(f"  Intent: {intent}")
    print(f"  Success: {success}")
    
    assert success, "Request should succeed"
    assert latency <= 3.0, f"Single request latency {latency:.3f}s exceeds 3s"
    assert intent in ["new_project", "modification", "bug_fix", "discussion"], f"Invalid intent: {intent}"


# ---------------------------------------------------------------------------
# Standalone Execution
# ---------------------------------------------------------------------------

async def main():
    """Run performance test suite standalone."""
    print("\n" + "="*70)
    print("🧪 IntentAgent Performance Test Suite")
    print("="*70)
    
    try:
        # Test 1: Quick smoke test
        print("\n[1/3] Running quick smoke test (20 requests)...")
        metrics_quick = await run_load_test(num_requests=20, concurrency=5, include_modifications=False)
        print_metrics(metrics_quick)
        
        # Test 2: Standard load test
        print("\n[2/3] Running standard load test (100 requests)...")
        metrics_standard = await run_load_test(num_requests=100, concurrency=5, include_modifications=True)
        print_metrics(metrics_standard)
        
        # Test 3: Stress test (optional - comment out if too slow)
        response = input("\n🔥 Run stress test with 200 requests? (y/N): ")
        if response.lower() == 'y':
            print("\n[3/3] Running stress test (200 requests)...")
            metrics_stress = await run_load_test(num_requests=200, concurrency=10, include_modifications=True)
            print_metrics(metrics_stress)
        else:
            print("\n⏭️  Skipping stress test")
        
        print("\n✅ Performance testing complete!")
        
    except Exception as e:
        print(f"\n❌ Error during performance testing: {e}")
        raise


if __name__ == "__main__":
    asyncio.run(main())
