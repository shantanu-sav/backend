"""
Agent Implementations
=====================

All agents follow the BaseAgent contract with empty method implementations.
Developers can add logic to these agent scaffolds as needed.

Each agent has its own folder with:
- agent.py: The agent implementation
- __init__.py: Exports the agent class

See AGENT_DEVELOPMENT_GUIDE.md for the full developer guide.

**Available agents:**
    - IntentAgent: Analyzes user intent (Phase 1)
    - RepairAgent: Modifies existing projects (conditional)
    - IntegrationAgent: Implements business logic
    - ArchitectureAgent: Creates system architecture blueprints
    - ReviewAgent: Reviews code quality
    - ContentAgent: Generates content via SSE
    - ResearchAgent: Web research, competitor & market analysis
    - SEOAgent: Optimizes for search engines
    - FrontendAgent: Generates frontend code
    - BackendAgent: Generates backend code
    - DeployAgent: Deploys to GitHub/Vercel/Supabase
    - AuditAgent: Automated testing and QA
"""

from .base_agent import BaseAgent, AgentType
from ..engine.agent_factory import agent_factory

# Import all agent implementations from their folders
from .intent_agent import IntentAgent
from .repair_agent import RepairAgent
from .integration_agent import IntegrationAgent
from .architecture_agent import ArchitectureAgent
from .review_agent import ReviewAgent
from .content_agent import ContentAgent
from .seo_agent import SEOAgent
from .frontend_agent import FrontendAgent
from .backend_agent import BackendAgent
from .deploy_agent import DeployAgent
from .audit_agent import AuditAgent
from .research_agent import ResearchAgent


def setup_agents() -> None:
    """
    Register all agent classes at startup.

    Called once at application startup.
    All agents are scaffolded with empty methods - ready for implementation.
    """
    # ── Phase 1: Planning & Analysis ─────────────────────────
    agent_factory.register("intent_agent", IntentAgent)
    agent_factory.register("repair_agent", RepairAgent)
    
    # ── Phase 2: Design & Architecture ───────────────────────
    agent_factory.register("integration_agent", IntegrationAgent)
    agent_factory.register("architecture", ArchitectureAgent)
    agent_factory.register("review_agent", ReviewAgent)
    
    # ── Phase 3: Content & Research ──────────────────────────
    agent_factory.register("content_agent", ContentAgent)
    agent_factory.register("research_agent", ResearchAgent)
    
    # ── Phase 4: SEO Optimization ────────────────────────────
    agent_factory.register("seo_agent", SEOAgent)
    
    # ── Phase 5: Code Generation (Parallel) ──────────────────
    agent_factory.register("frontend_agent", FrontendAgent)
    agent_factory.register("backend_agent", BackendAgent)
    
    # ── Phase 6: Deployment & Testing ────────────────────────
    agent_factory.register("deploy_agent", DeployAgent)
    agent_factory.register("audit_agent", AuditAgent)


__all__ = [
    "BaseAgent",
    "AgentType",
    "agent_factory",
    "setup_agents",
    "IntentAgent",
    "RepairAgent",
    "IntegrationAgent",
    "ArchitectureAgent",
    "ReviewAgent",
    "ContentAgent",
    "SEOAgent",
    "FrontendAgent",
    "BackendAgent",
    "DeployAgent",
    "AuditAgent",
    "ResearchAgent",
]
