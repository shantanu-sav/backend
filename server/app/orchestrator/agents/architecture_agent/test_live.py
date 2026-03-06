"""
Architecture Agent — Live Test Runner
=======================================

Run this script to test the Architecture Agent end-to-end with a REAL LLM call.
It feeds a sample intent + user query, calls the LLM, validates the output,
and prints the full blueprint.

Prerequisites:
    1. cd server
    2. Set env vars:  OPENAI_API_KEY=sk-...   and/or   ANTHROPIC_API_KEY=sk-ant-...
       (at minimum one must be set)
    3. python -m app.orchestrator.agents.architecture_agent.test_live

No database, Redis, or running server needed — everything external is mocked
except the actual LLM call.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from typing import Any, Dict
from unittest.mock import AsyncMock, MagicMock

# ---------------------------------------------------------------------------
# Ensure 'server/' is on sys.path so `app.*` imports resolve
# ---------------------------------------------------------------------------
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
SERVER_DIR = os.path.abspath(os.path.join(SCRIPT_DIR, "..", "..", "..", ".."))
if SERVER_DIR not in sys.path:
    sys.path.insert(0, SERVER_DIR)

# ---------------------------------------------------------------------------
# Sample intent output (matches intent_output_schema.py v2.1 — wrapped format)
# ---------------------------------------------------------------------------

SAMPLE_INTENT: Dict[str, Any] = {
    "success": True,
    "session_id": "orch_test_001",
    "duration_ms": 5000.0,
    "intent_output": {
        "schema_version": "2.1",
        "vocab_version": "1.0",
        "request_mode": "build",
        "attempt_number": 1,
        "input_fingerprint": "abc123def456",
        "classification_id": "test-classification-001",
        "debug_mode": False,
        "reasoning_trace": None,
        "intent": "new_project",
        "is_modification": False,
        "is_bug_fix": False,
        "is_resume_intent": False,
        "multi_intent_detected": False,
        "multi_intent_detail": None,
        "business_type": "portfolio",
        "business_type_raw": "portfolio",
        "business_name": None,
        "business_description": "Modern dark-themed developer portfolio website to showcase projects and skills.",
        "brand_maturity": "none",
        "project_complexity": "standard",
        "task_complexity": "standard",
        "upgrade_triggers": [],
        "scope": {
            "pages": ["home", "about", "projects", "contact"],
            "features": ["landing_page", "about", "contact", "project_gallery"],
            "has_backend": False,
            "has_database": False,
            "has_auth": False,
        },
        "scope_completeness": "medium",
        "negative_constraints": [],
        "resolved_dependencies": [],
        "expected_artifacts": ["nextjs-app"],
        "capability_gaps": [],
        "needs_backend": False,
        "needs_database": False,
        "third_party_hints": {"confirmed": [], "uncertain": []},
        "dead_end_detected": False,
        "dead_end_reason": None,
        "migration_detected": False,
        "migration_source": None,
        "has_existing_data": False,
        "data_migration_hint": None,
        "content_scale": "small",
        "external_system_integrations": [],
        "locale": {
            "language_code": "en",
            "country_code": None,
            "currency": None,
            "jurisdiction": "unknown",
            "rtl": False,
        },
        "compliance_flags": [],
        "accessibility_required": False,
        "temporal_context": None,
        "is_team_project": False,
        "tone": "Clean & professional",
        "target_audience": "potential employers and clients",
        "color_preferences": "Dark mode",
        "reference_sites": [],
        "framework_preference": None,
        "urgency": "standard",
        "user_technical_level": "intermediate",
        "deployment_preference": None,
        "environment_target": "production",
        "modification_scope": None,
        "affected_files_hint": [],
        "conflict_detected": False,
        "conflict_resolution": None,
        "rollback_risk": None,
        "rollback_reason": None,
        "estimated_total_files": 12,
        "estimated_files_touched": 12,
        "confidence": 0.82,
        "low_confidence_fields": ["business_name", "tone", "color_preferences", "target_audience"],
        "ambiguity_reason": None,
        "self_consistency_passed": True,
        "self_consistency_issues": [],
        "prompt_enrichment_applied": False,
        "prompt_enrichment_detail": None,
        "relative_language_resolved": False,
        "research_agent": {
            "should_call": False,
            "tier": 1,
            "reason": "Clear portfolio request with sufficient detail",
        },
        "reclassification_allowed": True,
        "metadata": {
            "used_project_memory": False,
            "project_memory_age_days": None,
            "used_conversation_history": False,
            "history_turns_considered": 0,
            "is_returning_user": False,
            "is_onboarding": True,
            "is_high_frequency_session": False,
            "session_risk_flag": "normal",
            "classification_delta": False,
            "vocab_version": "1.0",
            "processing_hints": [],
        },
    },
    "routing": {
        "should_continue": True,
        "reason": "New project (standard) — full build pipeline",
        "pipeline_name": "build_standard",
        "pipeline_agents": ["design_agent", "code_gen_agent"],
        "stop_on_failure": True,
        "intent": "new_project",
        "mode": "build",
        "complexity": "standard",
        "research_agent_should_call": False,
    },
    "error": None,
}

SAMPLE_USER_QUERY = (
    "Build me a modern dark-themed developer portfolio website with a "
    "landing page, about section, project gallery, and contact form. "
    "I want it to feel sleek and minimal with smooth animations."
)


# ---------------------------------------------------------------------------
# Build a minimal AgentContext with a REAL ModelManager
# ---------------------------------------------------------------------------

def build_real_context(intent: dict) -> MagicMock:
    """
    Create an AgentContext-like object that has:
      - A real ModelManager (makes actual LLM calls)
      - Mocked ask_human (auto-answers HITL questions)
      - Mocked emitter (no-op)
    """
    from app.utils.model_manager import ModelManager

    mm = ModelManager()
    available = mm.get_available_models()
    print(f"[setup] Available LLM providers: {available}")
    if not available:
        print(
            "\n❌  No LLM providers available!\n"
            "    Set OPENAI_API_KEY and/or ANTHROPIC_API_KEY env vars.\n"
        )
        sys.exit(1)

    ctx = MagicMock()
    ctx.session_id = "live-test-001"
    ctx.project_uid = "live-test-project"
    ctx.user_id = 1

    # Real model manager
    ctx.model_manager = mm

    # Mock ask_human — auto-answer any HITL prompts
    ctx.ask_human = MagicMock()
    ctx.ask_human.choose = AsyncMock(return_value="Clean & professional")
    ctx.ask_human.confirm = AsyncMock(return_value=True)
    ctx.ask_human.ask_text = AsyncMock(return_value="dark theme")

    # Mock emitter
    ctx.emitter = MagicMock()
    ctx.emitter.emit = AsyncMock()

    # get_agent_output
    outputs = {"intent_agent": intent}
    ctx.get_agent_output = lambda name: outputs.get(name, {})
    ctx.get = lambda key, default=None: {
        "metadata": {"project_memory": {}},
        "agent_outputs": outputs,
        "emitter": ctx.emitter,
        "model_manager": mm,
        "session_id": "live-test-001",
        "current_agent": "architecture",
    }.get(key, default)

    return ctx


# ---------------------------------------------------------------------------
# Main test runner
# ---------------------------------------------------------------------------

async def run_live_test(
    user_query: str = SAMPLE_USER_QUERY,
    intent: dict = SAMPLE_INTENT,
) -> Dict[str, Any]:
    """
    Run the architecture agent end-to-end:
      1. Build graph
      2. Feed sample state
      3. Make real LLM call
      4. Validate & score
      5. Return result
    """
    from app.orchestrator.agents.architecture_agent import ArchitectureAgent

    agent = ArchitectureAgent()
    context = build_real_context(intent)

    print(f"\n{'='*70}")
    print(f"  ARCHITECTURE AGENT LIVE TEST")
    print(f"{'='*70}")
    print(f"  Agent:    {agent.name} v{agent.version}")
    print(f"  LLM:      {agent.preferred_llm['llm_type']}/{agent.preferred_llm['model_name']}")
    print(f"  Timeout:  {agent.timeout_seconds}s")
    print(f"  Query:    {user_query[:80]}...")
    # Extract display fields from wrapped or flat intent
    intent_output = intent.get("intent_output", intent)
    print(f"  Intent:   business_type={intent_output.get('business_type')}, "
          f"complexity={intent_output.get('project_complexity')}")
    print(f"{'='*70}\n")

    # Initial state (mimics what the orchestrator passes)
    initial_state = {
        "prompt": user_query,
        "session_id": "live-test-001",
        "project_uid": "live-test-project",
        "user_id": 1,
        "agent_outputs": {"intent_agent": intent},
        "metadata": {"project_memory": {}},
    }

    print("[1/2] Calling LLM for blueprint generation... (this may take 15-40s)")

    start = time.time()
    graph = agent.build_graph(context)
    result = await graph.ainvoke(initial_state)
    elapsed = time.time() - start

    print(f"[2/2] Done in {elapsed:.1f}s\n")
    return result


def print_result(result: Dict[str, Any]) -> None:
    """Pretty-print the test results."""
    error = result.get("error", "")
    blueprint = result.get("blueprint", {})
    quality = result.get("quality_score", {})
    obs = result.get("observability", {})

    print(f"{'='*70}")
    print(f"  RESULTS")
    print(f"{'='*70}")

    if error:
        print(f"\n  ❌ ERROR: {error}\n")
        if result.get("raw_llm_output"):
            print(f"  Raw LLM output (first 500 chars):")
            print(f"  {result['raw_llm_output'][:500]}")
        print(f"\n{'='*70}")
        return

    # Success
    print(f"\n  ✅ Blueprint generated successfully!")
    print(f"  Attempt:    {result.get('attempt', '?')}")
    print(f"  Quality:    {quality.get('total', '?')}/100 ({quality.get('grade', '?')})")
    print(f"  Model:      {obs.get('model', '?')}")
    print(f"  Duration:   {obs.get('duration_ms', 0):.0f}ms")
    print(f"  Tokens:     {obs.get('input_tokens', 0)} in / {obs.get('output_tokens', 0)} out")
    print()

    # Blueprint summary
    print(f"  --- Blueprint Summary ---")
    print(f"  Version:      {blueprint.get('blueprint_version')}")
    fw = blueprint.get("framework", {})
    print(f"  Frontend:     {fw.get('frontend')}")
    print(f"  Backend:      {fw.get('backend')}")
    print(f"  Database:     {fw.get('database')}")
    print(f"  CSS:          {fw.get('css')}")

    ds = blueprint.get("design_system", {})
    cp = ds.get("color_palette", {})
    ty = ds.get("typography", {})
    print(f"  Colors:       primary={cp.get('primary')} secondary={cp.get('secondary')} accent={cp.get('accent')}")
    print(f"  Fonts:        heading={ty.get('heading_font')} body={ty.get('body_font')}")
    print(f"  Style:        {ds.get('style_direction', '')[:80]}...")

    ft = blueprint.get("file_tree", [])
    print(f"\n  --- File Tree ({len(ft)} files) ---")
    for f in ft[:15]:
        print(f"    {f.get('agent', '?'):10s}  {f.get('path', '?')}")
    if len(ft) > 15:
        print(f"    ... and {len(ft) - 15} more files")

    subtasks = blueprint.get("subtasks", [])
    print(f"\n  --- Subtasks ({len(subtasks)}) ---")
    for s in subtasks[:10]:
        print(f"    [{s.get('id', '?'):10s}] {s.get('agent', '?'):10s}  {s.get('description', '')[:60]}")
    if len(subtasks) > 10:
        print(f"    ... and {len(subtasks) - 10} more")

    api = blueprint.get("api_contract") or []
    if api:
        print(f"\n  --- API Contract ({len(api)} endpoints) ---")
        for ep in api[:5]:
            print(f"    {ep.get('method', '?'):6s} {ep.get('path', '?')}")

    db = blueprint.get("db_schema_sketch")
    if db:
        tables = db.get("tables", [])
        print(f"\n  --- DB Schema ({len(tables)} tables) ---")
        for t in tables[:5]:
            print(f"    {t.get('name', '?')}: {', '.join(t.get('columns', [])[:3])}...")

    pg = blueprint.get("parallel_groups", [])
    print(f"\n  --- Parallel Groups ({len(pg)}) ---")
    for i, group in enumerate(pg):
        print(f"    Group {i+1}: {group}")

    # Warnings
    vr = result.get("validation_result", {})
    warnings = vr.get("warnings", [])
    if warnings:
        print(f"\n  --- Warnings ({len(warnings)}) ---")
        for w in warnings:
            print(f"    ⚠ [{w.get('code', '?')}] {w.get('message', '')}")

    # Quality dimensions
    dims = quality.get("dimensions", {})
    if dims:
        print(f"\n  --- Quality Breakdown ---")
        for dim_name, dim_score in dims.items():
            print(f"    {dim_name:25s}  {dim_score}/20")

    print(f"\n  --- Full Blueprint JSON ---")
    # Remove _pruning_map for cleaner output
    bp_clean = {k: v for k, v in blueprint.items() if k != "_pruning_map"}
    print(json.dumps(bp_clean, indent=2, default=str))

    print(f"\n{'='*70}")
    print(f"  Test complete!")
    print(f"{'='*70}\n")


# ---------------------------------------------------------------------------
# Entrypoint
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Live test the Architecture Agent with a real LLM call")
    parser.add_argument(
        "--query", "-q",
        type=str,
        default=SAMPLE_USER_QUERY,
        help="Custom user query to test with",
    )
    parser.add_argument(
        "--business-type", "-b",
        type=str,
        default=None,
        help="Override business_type in intent (e.g. ecommerce, blog, saas)",
    )
    parser.add_argument(
        "--complexity", "-c",
        type=str,
        default=None,
        choices=["simple", "standard", "complex"],
        help="Override project_complexity in intent",
    )
    parser.add_argument(
        "--with-backend",
        action="store_true",
        help="Enable backend + database in the intent",
    )
    args = parser.parse_args()

    # Build intent with overrides
    intent = SAMPLE_INTENT.copy()
    intent["scope"] = SAMPLE_INTENT["scope"].copy()
    if args.business_type:
        intent["business_type"] = args.business_type
    if args.complexity:
        intent["project_complexity"] = args.complexity
    if args.with_backend:
        intent["scope"]["has_backend"] = True
        intent["scope"]["has_database"] = True

    # Run
    result = asyncio.run(run_live_test(user_query=args.query, intent=intent))
    print_result(result)
