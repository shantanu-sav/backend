"""
Prompt Routing Validator - Ensures 100% consistent routing decisions
This module validates and enforces routing logic for dev_mode and third_party detection
to prevent hallucinations and ensure consistent prompt loading.
"""
import logging
from typing import Optional, Tuple, List
from dataclasses import dataclass
from enum import Enum

logger = logging.getLogger(__name__)


class RoutingDecision(Enum):
    """Routing decision types"""
    FRONTEND_ONLY = "frontend_only"  # Only frontend prompt
    FRONTEND_BACKEND = "frontend_backend"  # Frontend + backend prompt
    FRONTEND_THIRD_PARTY = "frontend_third_party"  # Frontend + third-party prompt
    FULL_STACK_WITH_THIRD_PARTY = "full_stack_with_third_party"  # All three prompts


@dataclass
class RoutingContext:
    """Context for routing decision"""
    dev_mode: bool
    is_chat: bool
    third_party_services: Optional[List] = None
    project_uid: Optional[str] = None
    
    @property
    def has_third_party(self) -> bool:
        """Check if third-party services detected"""
        return self.third_party_services is not None and len(self.third_party_services) > 0


class PromptRoutingValidator:
    """
    Validates and enforces routing logic with 100% consistency.
    
    Routing Rules (IMMUTABLE):
    1. dev_mode=false → ALWAYS frontend_only (no backend, no third-party detection)
    2. dev_mode=true + is_chat=true → frontend_only (chat doesn't need backend/third-party)
    3. dev_mode=true + is_chat=false + no services → frontend_backend only
    4. dev_mode=true + is_chat=false + services detected → full_stack_with_third_party
    
    This validator ensures NO hallucinations by:
    - Explicit boolean checks (no keyword detection)
    - Database-driven dev_mode flag (single source of truth)
    - Pre-generation validation (catches routing errors before prompt building)
    - Logging all decisions for audit trail
    """
    
    @staticmethod
    def validate_routing(context: RoutingContext) -> Tuple[RoutingDecision, str]:
        """
        Validate and determine routing decision with detailed reasoning.
        
        Args:
            context: RoutingContext with dev_mode, is_chat, services
            
        Returns:
            Tuple of (RoutingDecision, reasoning_message)
            
        Example:
            context = RoutingContext(dev_mode=True, is_chat=False, third_party_services=[...])
            decision, reason = PromptRoutingValidator.validate_routing(context)
        """
        # Rule 1: dev_mode disabled → frontend only (HIGHEST PRIORITY)
        if not context.dev_mode:
            reason = (
                f"✅ ROUTING: frontend_only | "
                f"Reason: dev_mode=false (backend/third-party disabled) | "
                f"Project: {context.project_uid or 'N/A'}"
            )
            logger.info(reason)
            return RoutingDecision.FRONTEND_ONLY, reason
        
        # Rule 2: Chat mode → frontend only (even if dev_mode=true)
        if context.is_chat:
            reason = (
                f"✅ ROUTING: frontend_only | "
                f"Reason: is_chat=true (chat mode doesn't need backend/third-party) | "
                f"dev_mode: {context.dev_mode} | "
                f"Project: {context.project_uid or 'N/A'}"
            )
            logger.info(reason)
            return RoutingDecision.FRONTEND_ONLY, reason
        
        # Rule 3 & 4: dev_mode enabled + generation mode → check third-party
        if context.has_third_party:
            reason = (
                f"✅ ROUTING: full_stack_with_third_party | "
                f"Reason: dev_mode=true + {len(context.third_party_services)} services detected | "
                f"Services: {', '.join([s.service_name for s in context.third_party_services])} | "
                f"Project: {context.project_uid or 'N/A'}"
            )
            logger.info(reason)
            return RoutingDecision.FULL_STACK_WITH_THIRD_PARTY, reason
        else:
            reason = (
                f"✅ ROUTING: frontend_backend | "
                f"Reason: dev_mode=true + no third-party services detected | "
                f"Project: {context.project_uid or 'N/A'}"
            )
            logger.info(reason)
            return RoutingDecision.FRONTEND_BACKEND, reason
    
    @staticmethod
    def should_load_backend_prompt(context: RoutingContext) -> bool:
        """
        Determine if backend prompt should be loaded.
        
        Returns:
            True if backend prompt needed, False otherwise
        """
        decision, _ = PromptRoutingValidator.validate_routing(context)
        return decision in [
            RoutingDecision.FRONTEND_BACKEND,
            RoutingDecision.FULL_STACK_WITH_THIRD_PARTY
        ]
    
    @staticmethod
    def should_load_third_party_prompt(context: RoutingContext) -> bool:
        """
        Determine if third-party prompt should be loaded.
        
        Returns:
            True if third-party prompt needed, False otherwise
        """
        decision, _ = PromptRoutingValidator.validate_routing(context)
        return decision in [
            RoutingDecision.FRONTEND_THIRD_PARTY,
            RoutingDecision.FULL_STACK_WITH_THIRD_PARTY
        ]
    
    @staticmethod
    def should_run_third_party_detection(dev_mode: bool, is_chat: bool) -> Tuple[bool, str]:
        """
        Determine if third-party detection should run BEFORE generation.
        
        This is called BEFORE third_party_services are known.
        
        Args:
            dev_mode: Whether dev mode is enabled
            is_chat: Whether in chat mode
            
        Returns:
            Tuple of (should_run, reasoning_message)
        """
        # Detection only runs when: dev_mode=true AND is_chat=false
        should_run = dev_mode and not is_chat
        
        if not dev_mode:
            reason = "⏭️ SKIP DETECTION: dev_mode=false (backend features disabled)"
        elif is_chat:
            reason = "⏭️ SKIP DETECTION: is_chat=true (chat mode doesn't need integrations)"
        else:
            reason = "🔍 RUN DETECTION: dev_mode=true + generation mode (checking for third-party services)"
        
        logger.info(reason)
        return should_run, reason
    
    @staticmethod
    def validate_pre_generation(
        dev_mode: Optional[bool],
        is_chat: bool,
        project_uid: Optional[str]
    ) -> Tuple[bool, str]:
        """
        Validate routing logic BEFORE generation starts.
        
        Catches configuration errors early to prevent wasted AI calls.
        
        Args:
            dev_mode: Dev mode flag from project (None if not loaded)
            is_chat: Whether in chat mode
            project_uid: Project identifier
            
        Returns:
            Tuple of (is_valid, error_message)
        """
        # Validation 1: dev_mode must be boolean or None
        if dev_mode is not None and not isinstance(dev_mode, bool):
            error = f"❌ VALIDATION ERROR: dev_mode must be boolean, got {type(dev_mode)}"
            logger.error(error)
            return False, error
        
        # Validation 2: is_chat must be boolean
        if not isinstance(is_chat, bool):
            error = f"❌ VALIDATION ERROR: is_chat must be boolean, got {type(is_chat)}"
            logger.error(error)
            return False, error
        
        # Validation 3: If dev_mode is None, project should be None (new project scenario)
        if dev_mode is None and project_uid:
            warning = (
                f"⚠️ VALIDATION WARNING: dev_mode is None but project_uid exists ({project_uid}). "
                f"Project may not have dev_mode column - defaulting to false."
            )
            logger.warning(warning)
            # Not an error - just log warning and continue with dev_mode=false
        
        # All validations passed
        logger.info(
            f"✅ PRE-GENERATION VALIDATION PASSED | "
            f"dev_mode: {dev_mode} | is_chat: {is_chat} | project: {project_uid or 'N/A'}"
        )
        return True, "Validation successful"


# Singleton instance for easy import
routing_validator = PromptRoutingValidator()
