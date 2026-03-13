"""
Quick Test - Phase Management
==============================

Simple test to verify the phase management system works correctly.
Run this to validate your setup.
"""

import asyncio
from app.orchestrator.phases import (
    phase_context_manager,
    AgentPhase,
    PhaseMetadata
)


async def test_basic_functionality():
    """Test basic phase management functionality."""
    
    print("🧪 Testing Phase Management System\n")
    
    # Test project
    project_uid = "test_proj_001"
    user_id = 1
    workspace_id = 1
    
    # Test 1: Store phase context
    print("Test 1: Storing phase context...")
    success = await phase_context_manager.store_phase_context(
        project_uid=project_uid,
        phase=AgentPhase.BUSINESS,
        context_data={
            "business_name": "TestCorp",
            "industry": "Technology"
        },
        agent_name="test_agent",
        user_id=user_id,
        workspace_id=workspace_id
    )
    assert success, "❌ Failed to store phase context"
    print("✅ Phase context stored successfully\n")
    
    # Test 2: Fetch phase context
    print("Test 2: Fetching phase context...")
    context = await phase_context_manager.fetch_phase_context(
        project_uid=project_uid,
        phase=AgentPhase.BUSINESS,
        user_id=user_id,
        workspace_id=workspace_id
    )
    assert context.get("business_name") == "TestCorp", "❌ Context data mismatch"
    print(f"✅ Fetched context: {context}\n")
    
    # Test 3: Phase metadata
    print("Test 3: Checking phase metadata...")
    metadata = phase_context_manager.get_phase_metadata(
        project_uid=project_uid,
        phase=AgentPhase.BUSINESS
    )
    assert metadata is not None, "❌ Metadata not found"
    assert metadata.status == "completed", "❌ Wrong status"
    print(f"✅ Metadata: status={metadata.status}, agent={metadata.agent_name}\n")
    
    # Test 4: Phase dependencies
    print("Test 4: Testing phase dependencies...")
    deps = AgentPhase.get_dependencies(AgentPhase.FRONTEND)
    print(f"✅ FRONTEND depends on: {deps}\n")
    
    # Test 5: Phase groups
    print("Test 5: Testing phase groups...")
    precode = AgentPhase.get_precode_phases()
    code = AgentPhase.get_code_phases()
    postcode = AgentPhase.get_postcode_phases()
    print(f"✅ Pre-code phases: {precode}")
    print(f"✅ Code phases: {code}")
    print(f"✅ Post-code phases: {postcode}\n")
    
    # Test 6: Dependency chain
    print("Test 6: Testing dependency chain...")
    
    # Store design phase
    await phase_context_manager.store_phase_context(
        project_uid=project_uid,
        phase=AgentPhase.DESIGN,
        context_data={"layout": "grid"},
        agent_name="architecture_agent",
        user_id=user_id
    )
    
    # Store content phase
    await phase_context_manager.store_phase_context(
        project_uid=project_uid,
        phase=AgentPhase.CONTENT,
        context_data={"hero_text": "Welcome"},
        agent_name="content_agent",
        user_id=user_id
    )
    
    # Fetch with dependencies
    frontend_ctx = await phase_context_manager.fetch_context_with_dependencies(
        project_uid=project_uid,
        phase=AgentPhase.FRONTEND,
        user_id=user_id,
        include_current=False
    )
    
    print(f"✅ Frontend context includes: {list(frontend_ctx.keys())}\n")
    assert "business" in frontend_ctx, "❌ Missing business context"
    assert "architecture" in frontend_ctx, "❌ Missing architecture context"
    assert "content" in frontend_ctx, "❌ Missing content context"
    
    # Test 7: Cleanup
    print("Test 7: Testing metadata cleanup...")
    phase_context_manager.clear_project_metadata(project_uid)
    cleared_meta = phase_context_manager.get_phase_metadata(project_uid)
    assert cleared_meta == {}, "❌ Metadata not cleared"
    print("✅ Metadata cleared successfully\n")
    
    print("=" * 60)
    print("🎉 ALL TESTS PASSED!")
    print("=" * 60)


async def test_metadata_tracking():
    """Test phase metadata tracking."""
    
    print("\n🧪 Testing Metadata Tracking\n")
    
    project_uid = "test_proj_002"
    
    # Start phase
    metadata = phase_context_manager.mark_phase_started(
        project_uid=project_uid,
        phase=AgentPhase.DESIGN,
        agent_name="architecture_agent"
    )
    
    print(f"✅ Phase started: {metadata.phase} by {metadata.agent_name}")
    print(f"   Status: {metadata.status}")
    print(f"   Started at: {metadata.started_at}")
    
    # Simulate work
    await asyncio.sleep(0.1)
    
    # Complete phase
    metadata.complete(output_keys=["color_scheme", "layout"])
    
    print(f"\n✅ Phase completed:")
    print(f"   Duration: {metadata.duration_ms}ms")
    print(f"   Outputs: {metadata.output_keys}")
    print(f"   Status: {metadata.status}")
    
    # Convert to dict
    meta_dict = metadata.to_dict()
    print(f"\n✅ Serialized: {list(meta_dict.keys())}")
    
    # Recreate from dict
    restored = PhaseMetadata.from_dict(meta_dict)
    assert restored.phase == metadata.phase, "❌ Serialization failed"
    print(f"✅ Deserialized successfully\n")


async def run_all_tests():
    """Run all tests."""
    try:
        await test_basic_functionality()
        await test_metadata_tracking()
        
        print("\n" + "=" * 60)
        print("✅ PHASE MANAGEMENT SYSTEM IS WORKING CORRECTLY!")
        print("=" * 60)
        print("\nYou can now:")
        print("  1. Integrate with orchestrator engine")
        print("  2. Use in your agents")
        print("  3. Add custom phases as needed")
        print("  4. Check examples.py for usage patterns")
        print("  5. Read README.md for full documentation")
        
    except Exception as e:
        print(f"\n❌ TEST FAILED: {e}")
        raise


if __name__ == "__main__":
    asyncio.run(run_all_tests())
