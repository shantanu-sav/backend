"""
Frontend Agent
==============

The Builder — translates the architect's vision into production Next.js code.

Agent #5 in the Savannah Multi-Agent Pipeline.
Runs as a ShallowReAct agent with max 2 iterations, 5-minute timeout,
and model escalation from Sonnet 4.5 → Opus 4.5.

Uses an E2B Firecracker microVM sandbox for code generation, builds,
and preview capture.
"""

from .agent import FrontendAgent

__all__ = ["FrontendAgent"]
