"""
Orchestrator Human-in-the-Loop API Routes
==========================================

API endpoints for pausing/resuming pipelines and managing checkpoints.
Enables human intervention during agent execution.
"""

import logging
from typing import Dict, Any, List

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.security import verify_token
from app.models.database import get_db
from app.orchestrator.engine.session_manager import orchestrator_session_manager
from app.orchestrator.schemas import PipelineStateEnum

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/orchestrator", tags=["Orchestrator"])


# ------------------------------------------------------------------
# Request/Response Models
# ------------------------------------------------------------------

class PauseSessionRequest(BaseModel):
    """Request to pause a running session."""
    agent_name: str = Field(..., description="Agent that triggered the pause")
    reason: str = Field(default="", description="Optional reason for pausing")


class ResumeSessionRequest(BaseModel):
    """Request to resume a paused session."""
    modified_checkpoint: Dict[str, Any] | None = Field(
        default=None,
        description="Optional modified checkpoint data to apply before resuming"
    )


class CheckpointResponse(BaseModel):
    """Response containing checkpoint data."""
    session_id: str
    agent_name: str
    checkpoint_data: Dict[str, Any]
    exists: bool


class SessionControlResponse(BaseModel):
    """Response for pause/resume operations."""
    session_id: str
    success: bool
    message: str
    current_state: str
    is_paused: bool


class RetryCountResponse(BaseModel):
    """Response containing retry count for agents."""
    session_id: str
    retry_counts: Dict[str, int] = Field(description="Map of agent_name -> retry_count")


# ------------------------------------------------------------------
# Endpoints
# ------------------------------------------------------------------

@router.post("/{session_id}/pause", response_model=SessionControlResponse)
async def pause_session(
    session_id: str,
    request: PauseSessionRequest,
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token),
):
    """
    Pause a running orchestrator session for human review.
    
    The session will pause after the current agent completes.
    The next agent will wait until the session is resumed.
    
    Args:
        session_id: Session to pause
        request: Pause request with agent name and reason
        
    Returns:
        Session control response with pause status
    """
    try:
        # Verify session exists
        session = await orchestrator_session_manager.get_session(session_id)
        if not session:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Session {session_id} not found"
            )
        
        # Check if already paused
        if await orchestrator_session_manager.is_paused(session_id):
            return SessionControlResponse(
                session_id=session_id,
                success=True,
                message="Session is already paused",
                current_state=session["state"],
                is_paused=True,
            )
        
        # Pause the session
        await orchestrator_session_manager.pause_session(session_id, request.agent_name)
        
        logger.info(
            f"Session {session_id} paused by user {user_info.get('user_id')} "
            f"at agent '{request.agent_name}': {request.reason}"
        )
        
        return SessionControlResponse(
            session_id=session_id,
            success=True,
            message=f"Session paused at agent '{request.agent_name}'",
            current_state=session["state"],
            is_paused=True,
        )
    
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to pause session {session_id}: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to pause session: {str(e)}"
        )


@router.post("/{session_id}/resume", response_model=SessionControlResponse)
async def resume_session(
    session_id: str,
    request: ResumeSessionRequest | None = None,
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token),
):
    """
    Resume a paused orchestrator session.
    
    Optionally modify checkpoint data before resuming to apply human changes.
    
    Args:
        session_id: Session to resume
        request: Optional resume request with modified checkpoint
        
    Returns:
        Session control response with resume status
    """
    try:
        # Verify session exists
        session = await orchestrator_session_manager.get_session(session_id)
        if not session:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Session {session_id} not found"
            )
        
        # Check if actually paused
        if not await orchestrator_session_manager.is_paused(session_id):
            return SessionControlResponse(
                session_id=session_id,
                success=True,
                message="Session is not paused",
                current_state=session["state"],
                is_paused=False,
            )
        
        # Apply modified checkpoint if provided
        if request and request.modified_checkpoint:
            paused_agent = session.get("paused_at_agent", "")
            if paused_agent:
                await orchestrator_session_manager.save_checkpoint(
                    session_id, paused_agent, request.modified_checkpoint
                )
                logger.info(
                    f"Modified checkpoint applied for agent '{paused_agent}' "
                    f"in session {session_id}"
                )
        
        # Resume the session
        await orchestrator_session_manager.resume_session(session_id)
        
        logger.info(
            f"Session {session_id} resumed by user {user_info.get('user_id')}"
        )
        
        return SessionControlResponse(
            session_id=session_id,
            success=True,
            message="Session resumed successfully",
            current_state=session["state"],
            is_paused=False,
        )
    
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to resume session {session_id}: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to resume session: {str(e)}"
        )


@router.get("/{session_id}/checkpoints/{agent_name}", response_model=CheckpointResponse)
async def get_checkpoint(
    session_id: str,
    agent_name: str,
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token),
):
    """
    Retrieve checkpoint data for a specific agent.
    
    Checkpoints contain intermediate state that can be reviewed and modified
    by humans before resuming execution.
    
    Args:
        session_id: Session identifier
        agent_name: Name of the agent
        
    Returns:
        Checkpoint data or empty dict if no checkpoint exists
    """
    try:
        checkpoint_data = await orchestrator_session_manager.get_checkpoint(
            session_id, agent_name
        )
        
        return CheckpointResponse(
            session_id=session_id,
            agent_name=agent_name,
            checkpoint_data=checkpoint_data or {},
            exists=checkpoint_data is not None,
        )
    
    except Exception as e:
        logger.error(f"Failed to get checkpoint for {agent_name} in {session_id}: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to retrieve checkpoint: {str(e)}"
        )


@router.get("/{session_id}/retry-counts", response_model=RetryCountResponse)
async def get_retry_counts(
    session_id: str,
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token),
):
    """
    Get retry counts for all agents in a session.
    
    Shows how many times each agent has been retried, useful for
    debugging and monitoring retry behavior.
    
    Args:
        session_id: Session identifier
        
    Returns:
        Map of agent_name -> retry_count
    """
    try:
        session = await orchestrator_session_manager.get_session(session_id)
        if not session:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Session {session_id} not found"
            )
        
        import json
        retry_counts = json.loads(session.get("retry_counts", "{}"))
        
        return RetryCountResponse(
            session_id=session_id,
            retry_counts=retry_counts,
        )
    
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to get retry counts for {session_id}: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to retrieve retry counts: {str(e)}"
        )


@router.post("/{session_id}/agents/{agent_name}/reset-retry", response_model=Dict[str, Any])
async def reset_agent_retry(
    session_id: str,
    agent_name: str,
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token),
):
    """
    Reset retry count for a specific agent to 0.
    
    Useful when manually fixing an issue and wanting to give the agent
    fresh retry attempts.
    
    Args:
        session_id: Session identifier
        agent_name: Name of the agent
        
    Returns:
        Success confirmation
    """
    try:
        session = await orchestrator_session_manager.get_session(session_id)
        if not session:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Session {session_id} not found"
            )
        
        import json
        retry_counts = json.loads(session.get("retry_counts", "{}"))
        old_count = retry_counts.get(agent_name, 0)
        retry_counts[agent_name] = 0
        
        await orchestrator_session_manager._update(session_id, {
            "retry_counts": json.dumps(retry_counts),
        })
        
        logger.info(
            f"Reset retry count for agent '{agent_name}' in session {session_id} "
            f"(was {old_count}, now 0)"
        )
        
        return {
            "session_id": session_id,
            "agent_name": agent_name,
            "old_count": old_count,
            "new_count": 0,
            "message": "Retry count reset successfully",
        }
    
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to reset retry count for {agent_name}: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to reset retry count: {str(e)}"
        )
