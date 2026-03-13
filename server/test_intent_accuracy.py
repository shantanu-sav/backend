#!/usr/bin/env python3
"""
Test Intent Agent Accuracy & Performance
Tests classification accuracy and measures latency after field cleanup
"""

import json
import time
import statistics
from typing import Dict, Any, List
import requests

BASE_URL = "http://localhost:8000"

# Test cases with expected outcomes
TEST_CASES = [
    {
        "name": "E-commerce with Stripe",
        "prompt": "Build an online store for selling handmade jewelry with Stripe payments and cart",
        "expected": {
            "intent": "new_project",
            "business_type": "ecommerce",
            "needs_backend": True,
            "needs_database": True,
            "valid_prompt": True,
            "complexity_min": "standard"
        }
    },
    {
        "name": "Simple Portfolio",
        "prompt": "I need a portfolio for my photography work, clean and minimal",
        "expected": {
            "intent": "new_project",
            "business_type": "portfolio",
            "needs_backend": False,
            "needs_database": False,
            "valid_prompt": True,
            "complexity_min": "simple"
        }
    },
    {
        "name": "Complex SaaS with Auth",
        "prompt": "Build a SaaS dashboard with user authentication, admin panel, and billing",
        "expected": {
            "intent": "new_project",
            "business_type": "saas",
            "needs_backend": True,
            "needs_database": True,
            "valid_prompt": True,
            "complexity_min": "complex"
        }
    },
    {
        "name": "Restaurant with Booking",
        "prompt": "Restaurant website with table reservations and menu display",
        "expected": {
            "intent": "new_project",
            "business_type": "restaurant",
            "needs_backend": True,
            "needs_database": True,
            "valid_prompt": True,
            "has_feature": "booking"
        }
    },
    {
        "name": "Invalid - Question",
        "prompt": "Should I use React or Vue?",
        "expected": {
            "intent": None,
            "valid_prompt": False,
            "needs_backend": False,
            "needs_database": False
        }
    },
    {
        "name": "Frontend-only Modification",
        "prompt": "Change the button colors to blue and make navigation sticky",
        "expected": {
            "intent": "frontend_only",
            "valid_prompt": True,
            "needs_backend": False,
            "needs_database": False
        }
    },
    {
        "name": "Multi-industry Hybrid",
        "prompt": "Gym website with class bookings and merchandise shop",
        "expected": {
            "intent": "new_project",
            "business_type": "fitness",
            "needs_backend": True,
            "needs_database": True,
            "valid_prompt": True,
            "complexity_min": "standard"
        }
    },
    {
        "name": "Marketplace Complex",
        "prompt": "Build an Airbnb-like platform for pet sitters with search and reviews",
        "expected": {
            "intent": "new_project",
            "business_type": "marketplace",
            "needs_backend": True,
            "needs_database": True,
            "valid_prompt": True,
            "research_agent": True,
            "complexity_min": "complex"
        }
    }
]

COMPLEXITY_ORDER = {"simple": 1, "standard": 2, "complex": 3}


def test_intent_agent(prompt: str) -> tuple[Dict[str, Any], float]:
    """Call the intent agent and measure latency"""
    start_time = time.time()
    
    response = requests.post(
        f"{BASE_URL}/test/intent",
        json={"prompt": prompt},
        headers={"Content-Type": "application/json"},
        timeout=30
    )
    
    latency = time.time() - start_time
    
    if response.status_code != 200:
        raise Exception(f"API error: {response.status_code} - {response.text}")
    
    data = response.json()
    return data.get("result", {}), latency


def validate_result(result: Dict[str, Any], expected: Dict[str, Any], test_name: str) -> tuple[bool, List[str]]:
    """Validate result against expected values"""
    errors = []
    
    # Check intent
    if "intent" in expected:
        if result.get("intent") != expected["intent"]:
            errors.append(f"Intent mismatch: got {result.get('intent')}, expected {expected['intent']}")
    
    # Check business_type
    if "business_type" in expected:
        if result.get("business_type") != expected["business_type"]:
            errors.append(f"Business type mismatch: got {result.get('business_type')}, expected {expected['business_type']}")
    
    # Check needs_backend
    if "needs_backend" in expected:
        if result.get("needs_backend") != expected["needs_backend"]:
            errors.append(f"needs_backend mismatch: got {result.get('needs_backend')}, expected {expected['needs_backend']}")
    
    # Check needs_database
    if "needs_database" in expected:
        if result.get("needs_database") != expected["needs_database"]:
            errors.append(f"needs_database mismatch: got {result.get('needs_database')}, expected {expected['needs_database']}")
    
    # Check valid_prompt
    if "valid_prompt" in expected:
        if result.get("valid_prompt") != expected["valid_prompt"]:
            errors.append(f"valid_prompt mismatch: got {result.get('valid_prompt')}, expected {expected['valid_prompt']}")
    
    # Check research_agent
    if "research_agent" in expected:
        if result.get("research_agent") != expected["research_agent"]:
            errors.append(f"research_agent mismatch: got {result.get('research_agent')}, expected {expected['research_agent']}")
    
    # Check complexity minimum
    if "complexity_min" in expected:
        actual_complexity = result.get("complexity", "simple")
        expected_min = expected["complexity_min"]
        if COMPLEXITY_ORDER.get(actual_complexity, 0) < COMPLEXITY_ORDER.get(expected_min, 0):
            errors.append(f"Complexity too low: got {actual_complexity}, expected >= {expected_min}")
    
    # Check has_feature
    if "has_feature" in expected:
        features = result.get("scope", {}).get("features", [])
        if expected["has_feature"] not in features:
            errors.append(f"Missing feature: expected '{expected['has_feature']}' in {features}")
    
    # Note: INVARIANT R03/R04 (needs_backend == scope.has_backend, needs_database == scope.has_database)
    # are validated internally during LLM output processing. The scope.has_backend/has_database fields
    # are intentionally excluded from the API response, so we don't validate them here.
    
    return len(errors) == 0, errors


def main():
    print("=" * 80)
    print("INTENT AGENT ACCURACY & PERFORMANCE TEST")
    print("=" * 80)
    print()
    
    # Check server health
    try:
        health = requests.get(f"{BASE_URL}/health", timeout=5)
        if health.status_code != 200:
            print("❌ Server not healthy")
            return
        print("✅ Server health check passed")
        print()
    except Exception as e:
        print(f"❌ Cannot connect to server: {e}")
        return
    
    results = []
    latencies = []
    passed = 0
    failed = 0
    
    for i, test_case in enumerate(TEST_CASES, 1):
        print(f"[{i}/{len(TEST_CASES)}] Testing: {test_case['name']}")
        print(f"    Prompt: \"{test_case['prompt'][:60]}...\"" if len(test_case['prompt']) > 60 else f"    Prompt: \"{test_case['prompt']}\"")
        
        try:
            result, latency = test_intent_agent(test_case['prompt'])
            latencies.append(latency)
            
            is_valid, errors = validate_result(result, test_case['expected'], test_case['name'])
            
            if is_valid:
                print(f"    ✅ PASS (latency: {latency:.2f}s)")
                passed += 1
            else:
                print(f"    ❌ FAIL (latency: {latency:.2f}s)")
                for error in errors:
                    print(f"       - {error}")
                failed += 1
            
            results.append({
                "test": test_case['name'],
                "passed": is_valid,
                "latency": latency,
                "errors": errors,
                "result": result
            })
            
        except Exception as e:
            print(f"    ❌ ERROR: {e}")
            failed += 1
            results.append({
                "test": test_case['name'],
                "passed": False,
                "latency": None,
                "errors": [str(e)],
                "result": None
            })
        
        print()
    
    # Summary
    print("=" * 80)
    print("SUMMARY")
    print("=" * 80)
    print(f"Total tests: {len(TEST_CASES)}")
    print(f"Passed: {passed} ({passed/len(TEST_CASES)*100:.1f}%)")
    print(f"Failed: {failed} ({failed/len(TEST_CASES)*100:.1f}%)")
    print()
    
    if latencies:
        print("LATENCY STATISTICS:")
        print(f"  Mean:   {statistics.mean(latencies):.2f}s")
        print(f"  Median: {statistics.median(latencies):.2f}s")
        print(f"  Min:    {min(latencies):.2f}s")
        print(f"  Max:    {max(latencies):.2f}s")
        if len(latencies) >= 2:
            print(f"  Stdev:  {statistics.stdev(latencies):.2f}s")
        
        # Calculate p95
        sorted_latencies = sorted(latencies)
        p95_index = int(len(sorted_latencies) * 0.95)
        p95 = sorted_latencies[min(p95_index, len(sorted_latencies) - 1)]
        print(f"  P95:    {p95:.2f}s")
    
    print()
    print("=" * 80)
    
    # Exit code
    if failed > 0:
        exit(1)
    else:
        print("✅ All tests passed!")
        exit(0)


if __name__ == "__main__":
    main()
