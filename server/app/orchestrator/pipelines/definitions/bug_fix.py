"""
Bug Fix Pipeline
================

Pipeline for diagnosing and fixing bugs in existing projects.

This pipeline handles bug reports and error fixes:
- Research the issue context
- Diagnose with repair agent
- Test the fix
- Deploy the patch

Flow::

    Intent → Research → Repair → Review → Deploy

Routing:
- Research first to gather context about the bug
- Repair agent applies the fix
- Review validates correctness
- Deploy pushes the patch

Use Cases:
- Fix reported bugs
- Resolve runtime errors
- Patch broken features
- Debug failing flows
"""

from typing import Dict, Optional
from app.orchestrator.pipelines.base import BasePipeline
from app.orchestrator.schemas.pipeline.models import PipelineConfig, PipelineStep


class BugFixPipeline(BasePipeline):
    """
    Pipeline for diagnosing and fixing bugs.

    Starts with research to understand the bug context, then routes
    to the repair agent for the actual fix.
    """

    def __init__(self):
        super().__init__(
            name="bug_fix",
            description="Diagnose and fix bugs (research, repair, review, deploy)",
            estimated_time="5-10 min",
            estimated_cost=0.10,
            tags=["bug", "fix", "repair", "debug"],
        )

    def can_handle(self, intent: dict) -> bool:
        """
        Check if this pipeline can handle the given intent.

        Matches when is_bug_fix is True.
        """
        return bool(intent.get("is_bug_fix", False))

    def build_config(self, context: dict) -> PipelineConfig:
        """
        Build pipeline configuration for bug fixing.

        Creates a pipeline with:
        - Research to gather bug context
        - Repair agent to apply fix
        - Review to validate the fix
        - Deploy the patch
        """
        pipeline_id = context.get("pipeline_id", "bug_fix")

        return PipelineConfig(
            name=pipeline_id,
            steps=[
                # Phase 1: Intent classification
                PipelineStep(agents=["intent"]),

                # Phase 2: Research the bug context
                PipelineStep(agents=["research_agent"]),

                # Phase 2: Repair / fix
                PipelineStep(agents=["repair_agent"]),

                # Phase 3: Review the fix
                PipelineStep(agents=["review"]),

                # Phase 4: Deploy patch
                PipelineStep(agents=["deploy"]),
            ],
        )

    def get_routing_functions(self) -> Optional[Dict[str, callable]]:
        """No conditional routing needed — sequential pipeline."""
        return None

    def validate_context(self, context: dict) -> tuple[bool, Optional[str]]:
        """Validate context for bug fix pipeline."""
        is_valid, error = super().validate_context(context)
        if not is_valid:
            return is_valid, error

        if "project_uid" not in context:
            return False, "Bug fix requires existing project_uid"

        return True, None

    def get_metadata(self) -> dict:
        """Get enhanced metadata for this pipeline."""
        metadata = super().get_metadata()

        metadata["phases"] = [
            {
                "name": "Intent Classification",
                "agents": ["intent"],
                "parallel": False,
            },
            {
                "name": "Research",
                "agents": ["research_agent"],
                "parallel": False,
            },
            {
                "name": "Repair",
                "agents": ["repair_agent"],
                "parallel": False,
            },
            {
                "name": "Review",
                "agents": ["review"],
                "parallel": False,
            },
            {
                "name": "Deployment",
                "agents": ["deploy"],
                "parallel": False,
            },
        ]

        metadata["requirements"] = [
            "Existing project required",
            "Project UID must be provided",
        ]

        return metadata
