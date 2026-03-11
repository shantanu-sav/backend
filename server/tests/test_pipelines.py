"""
Pipeline System Tests
=====================

Comprehensive tests for the pipeline routing system.

Tests cover:
- Pipeline registry operations
- Pipeline selection logic
- Routing functions
- State management
- Integration with GraphBuilder
"""

import pytest
from typing import Dict, Any
from langgraph.graph import Send

from app.orchestrator.pipelines import PipelineRegistry, BasePipeline
from app.orchestrator.pipelines.base import BasePipeline
from app.orchestrator.pipelines.registry import PipelineRegistry
from app.orchestrator.pipelines.definitions.website_full import WebsiteFullPipeline
from app.orchestrator.pipelines.definitions.landing_page import LandingPagePipeline
from app.orchestrator.pipelines.definitions.feature_add import FeatureAddPipeline
from app.orchestrator.pipelines.routing.conditions import (
    route_by_plan,
    route_precode_fanout,
    route_codegen_fanout,
    route_after_codegen,
    route_after_testing,
    route_after_audit,
    sync_precode_node,
    sync_codegen_node,
)
from app.orchestrator.schemas.pipeline.models import PipelineConfig, PipelineStep


# ============================================================================
# FIXTURES
# ============================================================================

@pytest.fixture
def clean_registry():
    """Clear registry before each test."""
    PipelineRegistry.clear()
    yield
    PipelineRegistry.clear()


@pytest.fixture
def sample_intent_full():
    """Sample intent for full website build."""
    return {
        "type": "full_website",
        "complexity": "high",
        "execution_plan": {
            "type": "full_build",
            "needs_seo": True,
            "needs_content": True,
            "needs_integration": False,
            "needs_backend": True
        }
    }


@pytest.fixture
def sample_intent_landing():
    """Sample intent for landing page."""
    return {
        "type": "landing_page",
        "complexity": "low",
        "execution_plan": {
            "type": "simple_build",
            "needs_seo": True,
            "needs_content": True,
            "needs_integration": False,
            "needs_backend": False
        }
    }


@pytest.fixture
def sample_intent_feature():
    """Sample intent for feature addition."""
    return {
        "type": "add_feature",
        "complexity": "medium",
        "execution_plan": {
            "type": "feature_add",
            "needs_seo": False,
            "needs_content": False,
            "needs_integration": True,
            "needs_backend": True
        }
    }


@pytest.fixture
def sample_state():
    """Sample pipeline state."""
    return {
        "session_id": "test_session_123",
        "project_uid": "test_project_456",
        "user_id": 1,
        "prompt": "Build a website",
        "agent_outputs": {},
        "execution_plan": {
            "type": "full_build",
            "needs_seo": True,
            "needs_content": True,
            "needs_integration": False
        },
        "architecture_output": {
            "tech_stack": {
                "frontend": "React",
                "backend": "FastAPI"
            }
        },
        "phases_completed": [],
        "phases_skipped": []
    }


# ============================================================================
# REGISTRY TESTS
# ============================================================================

class TestPipelineRegistry:
    """Test pipeline registry operations."""
    
    def test_register_pipeline(self, clean_registry):
        """Test registering a pipeline."""
        pipeline = WebsiteFullPipeline()
        PipelineRegistry.register(pipeline)
        
        assert PipelineRegistry.get("website_full") is not None
        assert PipelineRegistry.get("website_full").name == "website_full"
    
    def test_register_duplicate_raises(self, clean_registry):
        """Test that registering duplicate pipeline raises error."""
        pipeline1 = WebsiteFullPipeline()
        pipeline2 = WebsiteFullPipeline()
        
        PipelineRegistry.register(pipeline1)
        
        with pytest.raises(ValueError, match="already registered"):
            PipelineRegistry.register(pipeline2)
    
    def test_register_invalid_type_raises(self, clean_registry):
        """Test that registering non-pipeline raises error."""
        with pytest.raises(TypeError, match="must be instance of BasePipeline"):
            PipelineRegistry.register("not a pipeline")
    
    def test_get_nonexistent_pipeline(self, clean_registry):
        """Test getting non-existent pipeline returns None."""
        result = PipelineRegistry.get("nonexistent")
        assert result is None
    
    def test_list_all_pipelines(self, clean_registry):
        """Test listing all pipelines."""
        PipelineRegistry.register(WebsiteFullPipeline())
        PipelineRegistry.register(LandingPagePipeline())
        
        all_pipelines = PipelineRegistry.list_all()
        
        assert len(all_pipelines) == 2
        assert any(p.name == "website_full" for p in all_pipelines)
        assert any(p.name == "landing_page" for p in all_pipelines)
    
    def test_list_metadata(self, clean_registry):
        """Test listing pipeline metadata."""
        PipelineRegistry.register(WebsiteFullPipeline())
        PipelineRegistry.register(LandingPagePipeline())
        
        metadata = PipelineRegistry.list_metadata()
        
        assert len(metadata) == 2
        assert all("name" in m for m in metadata)
        assert all("description" in m for m in metadata)
        assert all("estimated_time" in m for m in metadata)
    
    def test_unregister_pipeline(self, clean_registry):
        """Test unregistering a pipeline."""
        PipelineRegistry.register(WebsiteFullPipeline())
        
        result = PipelineRegistry.unregister("website_full")
        
        assert result is True
        assert PipelineRegistry.get("website_full") is None
    
    def test_unregister_nonexistent(self, clean_registry):
        """Test unregistering non-existent pipeline."""
        result = PipelineRegistry.unregister("nonexistent")
        assert result is False


# ============================================================================
# SELECTION TESTS
# ============================================================================

class TestPipelineSelection:
    """Test pipeline selection logic."""
    
    def test_select_website_full(self, clean_registry, sample_intent_full):
        """Test selecting website_full pipeline."""
        PipelineRegistry.register(WebsiteFullPipeline())
        PipelineRegistry.register(LandingPagePipeline())
        
        pipeline = PipelineRegistry.select_for_intent(sample_intent_full)
        
        assert pipeline is not None
        assert pipeline.name == "website_full"
    
    def test_select_landing_page(self, clean_registry, sample_intent_landing):
        """Test selecting landing_page pipeline."""
        PipelineRegistry.register(WebsiteFullPipeline())
        PipelineRegistry.register(LandingPagePipeline())
        
        pipeline = PipelineRegistry.select_for_intent(sample_intent_landing)
        
        assert pipeline is not None
        assert pipeline.name == "landing_page"
    
    def test_select_feature_add(self, clean_registry, sample_intent_feature):
        """Test selecting feature_add pipeline."""
        PipelineRegistry.register(WebsiteFullPipeline())
        PipelineRegistry.register(FeatureAddPipeline())
        
        pipeline = PipelineRegistry.select_for_intent(sample_intent_feature)
        
        assert pipeline is not None
        assert pipeline.name == "feature_add"
    
    def test_select_fallback(self, clean_registry):
        """Test fallback when no pipeline matches."""
        PipelineRegistry.register(WebsiteFullPipeline())
        
        intent = {"type": "unknown", "complexity": "unknown"}
        pipeline = PipelineRegistry.select_for_intent(intent, fallback="website_full")
        
        assert pipeline is not None
        assert pipeline.name == "website_full"
    
    def test_select_no_match_no_fallback(self, clean_registry):
        """Test selection with no match and no fallback."""
        intent = {"type": "unknown"}
        pipeline = PipelineRegistry.select_for_intent(intent, fallback="nonexistent")
        
        assert pipeline is None


# ============================================================================
# PIPELINE TESTS
# ============================================================================

class TestWebsiteFullPipeline:
    """Test WebsiteFullPipeline."""
    
    def test_can_handle_full_website(self):
        """Test can_handle for full website."""
        pipeline = WebsiteFullPipeline()
        intent = {"type": "full_website", "complexity": "high"}
        
        assert pipeline.can_handle(intent) is True
    
    def test_can_handle_high_complexity(self):
        """Test can_handle for high complexity."""
        pipeline = WebsiteFullPipeline()
        intent = {"type": "website", "complexity": "high"}
        
        assert pipeline.can_handle(intent) is True
    
    def test_build_config(self):
        """Test building pipeline config."""
        pipeline = WebsiteFullPipeline()
        context = {"pipeline_id": "test_123"}
        
        config = pipeline.build_config(context)
        
        assert config.pipeline_id == "test_123"
        assert len(config.steps) > 0
    
    def test_get_routing_functions(self):
        """Test getting routing functions."""
        pipeline = WebsiteFullPipeline()
        routing = pipeline.get_routing_functions()
        
        assert routing is not None
        assert "intent" in routing
        assert callable(routing["intent"])


class TestLandingPagePipeline:
    """Test LandingPagePipeline."""
    
    def test_can_handle_landing_page(self):
        """Test can_handle for landing page."""
        pipeline = LandingPagePipeline()
        intent = {"type": "landing_page", "complexity": "low"}
        
        assert pipeline.can_handle(intent) is True
    
    def test_can_handle_simple_project(self):
        """Test can_handle for simple project."""
        pipeline = LandingPagePipeline()
        intent = {
            "type": "website",
            "complexity": "simple",
            "execution_plan": {"needs_backend": False}
        }
        
        assert pipeline.can_handle(intent) is True
    
    def test_build_config(self):
        """Test building pipeline config."""
        pipeline = LandingPagePipeline()
        context = {"pipeline_id": "landing_123"}
        
        config = pipeline.build_config(context)
        
        assert config.pipeline_id == "landing_123"
        # Landing page should have fewer steps than full pipeline
        assert len(config.steps) < 7


class TestFeatureAddPipeline:
    """Test FeatureAddPipeline."""
    
    def test_can_handle_feature_add(self):
        """Test can_handle for feature addition."""
        pipeline = FeatureAddPipeline()
        intent = {"type": "add_feature"}
        
        assert pipeline.can_handle(intent) is True
    
    def test_can_handle_enhancement(self):
        """Test can_handle for enhancement."""
        pipeline = FeatureAddPipeline()
        intent = {"type": "enhance_project"}
        
        assert pipeline.can_handle(intent) is True
    
    def test_validate_context_requires_project_uid(self):
        """Test that feature add requires project_uid."""
        pipeline = FeatureAddPipeline()
        context = {"pipeline_id": "test_123"}
        
        is_valid, error = pipeline.validate_context(context)
        
        assert is_valid is False
        assert "project_uid" in error


# ============================================================================
# ROUTING TESTS
# ============================================================================

class TestRoutingFunctions:
    """Test routing condition functions."""
    
    def test_route_by_plan_full(self):
        """Test route_by_plan returns 'full' for full build."""
        state = {
            "execution_plan": {"type": "full_build"}
        }
        
        route = route_by_plan(state)
        
        assert route == "full"
    
    def test_route_by_plan_fix(self):
        """Test route_by_plan returns 'fix' for bug fix."""
        state = {
            "execution_plan": {"type": "fix_bug"}
        }
        
        route = route_by_plan(state)
        
        assert route == "fix"
    
    def test_route_by_plan_feature(self):
        """Test route_by_plan returns 'feature' for feature add."""
        state = {
            "execution_plan": {"type": "add_feature"}
        }
        
        route = route_by_plan(state)
        
        assert route == "feature"
    
    def test_route_precode_fanout_all_agents(self):
        """Test precode fanout includes all agents when needed."""
        state = {
            "execution_plan": {
                "needs_seo": True,
                "needs_content": True,
                "needs_integration": True
            }
        }
        
        sends = route_precode_fanout(state)
        
        assert len(sends) == 4  # design, seo, content, integration
        assert any(s.node == "architecture" for s in sends)
        assert any(s.node == "seo" for s in sends)
        assert any(s.node == "content" for s in sends)
        assert any(s.node == "integration" for s in sends)
    
    def test_route_precode_fanout_minimal(self):
        """Test precode fanout includes only design when nothing else needed."""
        state = {
            "execution_plan": {
                "needs_seo": False,
                "needs_content": False,
                "needs_integration": False
            }
        }
        
        sends = route_precode_fanout(state)
        
        assert len(sends) == 1
        assert sends[0].node == "architecture"
    
    def test_route_codegen_fanout_full_stack(self):
        """Test codegen fanout for full-stack project."""
        state = {
            "architecture_output": {
                "tech_stack": {
                    "frontend": "React",
                    "backend": "FastAPI"
                }
            }
        }
        
        sends = route_codegen_fanout(state)
        
        assert len(sends) == 2
        assert any(s.node == "frontend" for s in sends)
        assert any(s.node == "backend" for s in sends)
    
    def test_route_codegen_fanout_frontend_only(self):
        """Test codegen fanout for frontend-only project."""
        state = {
            "architecture_output": {
                "tech_stack": {
                    "frontend": "React"
                }
            }
        }
        
        sends = route_codegen_fanout(state)
        
        assert len(sends) == 1
        assert sends[0].node == "frontend"
    
    def test_route_after_codegen_with_code(self):
        """Test routing after codegen when code was generated."""
        state = {
            "agent_outputs": {
                "frontend": {
                    "generated_code": "const App = ..."
                }
            }
        }
        
        route = route_after_codegen(state)
        
        assert route == "review"
    
    def test_route_after_codegen_no_code(self):
        """Test routing after codegen when no code generated."""
        state = {
            "agent_outputs": {}
        }
        
        route = route_after_codegen(state)
        
        assert route == "skip"
    
    def test_route_after_testing_passed(self):
        """Test routing after testing when tests passed."""
        state = {
            "testing_output": {
                "status": "passed"
            }
        }
        
        route = route_after_testing(state)
        
        assert route == "audit"
    
    def test_route_after_testing_failed(self):
        """Test routing after testing when tests failed."""
        state = {
            "testing_output": {
                "status": "failed"
            }
        }
        
        route = route_after_testing(state)
        
        assert route == "repair"
    
    def test_route_after_audit_passed(self):
        """Test routing after audit when no critical issues."""
        state = {
            "audit_output": {
                "critical_issues": []
            }
        }
        
        route = route_after_audit(state)
        
        assert route == "deploy"
    
    def test_route_after_audit_critical(self):
        """Test routing after audit when critical issues found."""
        state = {
            "audit_output": {
                "critical_issues": ["SQL injection vulnerability"]
            }
        }
        
        route = route_after_audit(state)
        
        assert route == "repair"


# ============================================================================
# SYNC NODE TESTS
# ============================================================================

class TestSyncNodes:
    """Test sync barrier nodes."""
    
    def test_sync_precode_node_all_complete(self, sample_state):
        """Test precode sync when all agents complete."""
        sample_state["agent_outputs"] = {
            "architecture": {"layout": "grid"},
            "seo": {"keywords": ["web", "app"]},
            "content": {"copy": "Welcome"}
        }
        
        result = sync_precode_node(sample_state)
        
        assert "precode" in result["phases_completed"]
        assert len(result.get("errors", [])) == 0
    
    def test_sync_precode_node_missing_output(self, sample_state):
        """Test precode sync when outputs missing."""
        sample_state["agent_outputs"] = {
            "architecture": {"layout": "grid"}
            # Missing seo and content
        }
        
        result = sync_precode_node(sample_state)
        
        assert len(result.get("errors", [])) > 0
        assert "Missing" in result["errors"][0]
    
    def test_sync_codegen_node_success(self, sample_state):
        """Test codegen sync when code generated."""
        sample_state["agent_outputs"] = {
            "frontend": {"code": "..."},
            "backend": {"code": "..."}
        }
        
        result = sync_codegen_node(sample_state)
        
        assert "codegen" in result["phases_completed"]
        assert len(result.get("errors", [])) == 0
    
    def test_sync_codegen_node_no_code(self, sample_state):
        """Test codegen sync when no code generated."""
        sample_state["agent_outputs"] = {}
        
        result = sync_codegen_node(sample_state)
        
        assert len(result.get("errors", [])) > 0
        assert "No code generated" in result["errors"][0]


# ============================================================================
# INTEGRATION TESTS
# ============================================================================

class TestPipelineIntegration:
    """Test full pipeline integration scenarios."""
    
    def test_full_pipeline_flow(self, clean_registry, sample_intent_full):
        """Test complete flow from intent to pipeline selection to config."""
        # Register pipelines
        PipelineRegistry.register(WebsiteFullPipeline())
        PipelineRegistry.register(LandingPagePipeline())
        
        # Select pipeline
        pipeline = PipelineRegistry.select_for_intent(sample_intent_full)
        assert pipeline.name == "website_full"
        
        # Build config
        context = {
            "pipeline_id": "test_run_123",
            "intent": sample_intent_full
        }
        config = pipeline.build_config(context)
        
        assert config.pipeline_id == "test_run_123"
        assert len(config.steps) > 0
        
        # Get routing
        routing = pipeline.get_routing_functions()
        assert routing is not None
        assert "intent" in routing
    
    def test_landing_page_flow(self, clean_registry, sample_intent_landing):
        """Test landing page pipeline flow."""
        PipelineRegistry.register(LandingPagePipeline())
        
        pipeline = PipelineRegistry.select_for_intent(sample_intent_landing)
        assert pipeline.name == "landing_page"
        
        context = {"pipeline_id": "landing_123"}
        config = pipeline.build_config(context)
        
        # Verify it's a simpler pipeline
        assert config.pipeline_id == "landing_123"
        assert len(config.steps) < 7  # Fewer steps than full


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
