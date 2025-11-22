"""
AI API Log Router - Endpoints for querying AI usage logs
"""
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from typing import Optional
from datetime import datetime
import logging

from app.models.database import get_db
from app.core.security import verify_token
from app.services.v1.ai_log_service import AILogService
from app.services.v1.user_service import UserService
from app.schemas.v1.ai_log_schemas import (
    AIAPILogResponse,
    AIAPILogListResponse,
    AIUsageStatsResponse,
    ProjectUsageStatsResponse,
    AIProviderEnum,
    PromptTypeEnum
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/ai-logs", tags=["AI Logs"])


@router.get("/user/{user_id}", response_model=AIAPILogListResponse)
async def get_user_ai_logs(
    user_id: int,
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token),
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(50, ge=1, le=200, description="Items per page"),
    start_date: Optional[datetime] = Query(None, description="Filter logs after this date"),
    end_date: Optional[datetime] = Query(None, description="Filter logs before this date"),
    provider: Optional[str] = Query(None, description="Filter by AI provider"),
    prompt_type: Optional[str] = Query(None, description="Filter by prompt type"),
):
    """
    Get AI API logs for a specific user with filtering and pagination
    
    - **user_id**: User ID to query logs for
    - **page**: Page number (default: 1)
    - **page_size**: Number of items per page (default: 50, max: 200)
    - **start_date**: Filter logs after this date (optional)
    - **end_date**: Filter logs before this date (optional)
    - **provider**: Filter by AI provider (optional)
    - **prompt_type**: Filter by prompt type (optional)
    """
    try:
        # Verify user has access (admin or own data)
        current_user_service = UserService(db)
        current_user = current_user_service.get_user_from_user_info(user_info)
        
        if not current_user.is_admin and current_user.id != user_id:
            raise HTTPException(
                status_code=403, 
                detail="You don't have permission to view this user's logs"
            )
        
        service = AILogService(db)
        
        # Calculate offset
        offset = (page - 1) * page_size
        
        # Get logs with filters
        logs = service.get_logs_by_user(
            user_id=user_id,
            limit=page_size + 1,  # Get one extra to check if there are more
            offset=offset,
            start_date=start_date,
            end_date=end_date,
            provider=provider,
            prompt_type=prompt_type
        )
        
        # Check if there are more results
        has_more = len(logs) > page_size
        if has_more:
            logs = logs[:page_size]
        
        # Convert to response models
        log_responses = [
            AIAPILogResponse(
                id=log.id,
                user_id=log.user_id,
                project_uid=log.project_uid,
                ai_provider=log.ai_provider.value if hasattr(log.ai_provider, 'value') else str(log.ai_provider),
                model=log.model,
                prompt_type=log.prompt_type.value if hasattr(log.prompt_type, 'value') else str(log.prompt_type),
                input_tokens=log.input_tokens,
                output_tokens=log.output_tokens,
                total_tokens=log.total_tokens,
                execution_seconds=log.execution_seconds,
                created_at=log.created_at,
                cost_estimate=log.cost_estimate
            )
            for log in logs
        ]
        
        return AIAPILogListResponse(
            logs=log_responses,
            total=len(log_responses),
            page=page,
            page_size=page_size,
            has_more=has_more
        )
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error fetching user AI logs: {e}")
        raise HTTPException(status_code=500, detail=f"Error fetching logs: {str(e)}")


@router.get("/project/{project_uid}", response_model=AIAPILogListResponse)
async def get_project_ai_logs(
    project_uid: str,
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token),
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(50, ge=1, le=200, description="Items per page"),
    start_date: Optional[datetime] = Query(None, description="Filter logs after this date"),
    end_date: Optional[datetime] = Query(None, description="Filter logs before this date"),
):
    """
    Get AI API logs for a specific project with filtering and pagination
    
    - **project_uid**: Project UID to query logs for
    - **page**: Page number (default: 1)
    - **page_size**: Number of items per page (default: 50, max: 200)
    - **start_date**: Filter logs after this date (optional)
    - **end_date**: Filter logs before this date (optional)
    """
    try:
        # Verify user has access to the project
        from app.services.v1.project_service import ProjectService
        project_service = ProjectService(db)
        
        # This will raise an exception if user doesn't have access
        project_id = project_service.resolve_project_id(project_uid, user_info)
        
        service = AILogService(db)
        
        # Calculate offset
        offset = (page - 1) * page_size
        
        # Get logs
        logs = service.get_logs_by_project(
            project_uid=project_uid,
            limit=page_size + 1,
            offset=offset,
            start_date=start_date,
            end_date=end_date
        )
        
        # Check if there are more results
        has_more = len(logs) > page_size
        if has_more:
            logs = logs[:page_size]
        
        # Convert to response models
        log_responses = [
            AIAPILogResponse(
                id=log.id,
                user_id=log.user_id,
                project_uid=log.project_uid,
                ai_provider=log.ai_provider.value if hasattr(log.ai_provider, 'value') else str(log.ai_provider),
                model=log.model,
                prompt_type=log.prompt_type.value if hasattr(log.prompt_type, 'value') else str(log.prompt_type),
                input_tokens=log.input_tokens,
                output_tokens=log.output_tokens,
                total_tokens=log.total_tokens,
                execution_seconds=log.execution_seconds,
                created_at=log.created_at,
                cost_estimate=log.cost_estimate
            )
            for log in logs
        ]
        
        return AIAPILogListResponse(
            logs=log_responses,
            total=len(log_responses),
            page=page,
            page_size=page_size,
            has_more=has_more
        )
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error fetching project AI logs: {e}")
        raise HTTPException(status_code=500, detail=f"Error fetching logs: {str(e)}")


@router.get("/user/{user_id}/stats", response_model=AIUsageStatsResponse)
async def get_user_usage_stats(
    user_id: int,
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token),
    start_date: Optional[datetime] = Query(None, description="Stats after this date"),
    end_date: Optional[datetime] = Query(None, description="Stats before this date"),
):
    """
    Get aggregated usage statistics for a user
    
    - **user_id**: User ID to get stats for
    - **start_date**: Filter stats after this date (optional)
    - **end_date**: Filter stats before this date (optional)
    
    Returns comprehensive statistics including:
    - Total API calls
    - Token usage (input, output, total)
    - Execution time
    - Estimated costs
    - Breakdown by provider and prompt type
    """
    try:
        # Verify user has access
        current_user_service = UserService(db)
        current_user = current_user_service.get_user_from_user_info(user_info)
        
        if not current_user.is_admin and current_user.id != user_id:
            raise HTTPException(
                status_code=403, 
                detail="You don't have permission to view this user's statistics"
            )
        
        service = AILogService(db)
        stats = service.get_user_usage_stats(
            user_id=user_id,
            start_date=start_date,
            end_date=end_date
        )
        
        return AIUsageStatsResponse(**stats)
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error fetching user usage stats: {e}")
        raise HTTPException(status_code=500, detail=f"Error fetching stats: {str(e)}")


@router.get("/project/{project_uid}/stats", response_model=ProjectUsageStatsResponse)
async def get_project_usage_stats(
    project_uid: str,
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token),
    start_date: Optional[datetime] = Query(None, description="Stats after this date"),
    end_date: Optional[datetime] = Query(None, description="Stats before this date"),
):
    """
    Get aggregated usage statistics for a project
    
    - **project_uid**: Project UID to get stats for
    - **start_date**: Filter stats after this date (optional)
    - **end_date**: Filter stats before this date (optional)
    
    Returns statistics for the project including:
    - Total API calls
    - Token usage
    - Execution time
    - Estimated costs
    """
    try:
        # Verify user has access to the project
        from app.services.v1.project_service import ProjectService
        project_service = ProjectService(db)
        
        # This will raise an exception if user doesn't have access
        project_id = project_service.resolve_project_id(project_uid, user_info)
        
        service = AILogService(db)
        stats = service.get_project_usage_stats(
            project_uid=project_uid,
            start_date=start_date,
            end_date=end_date
        )
        
        return ProjectUsageStatsResponse(**stats)
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error fetching project usage stats: {e}")
        raise HTTPException(status_code=500, detail=f"Error fetching stats: {str(e)}")


@router.get("/my-logs", response_model=AIAPILogListResponse)
async def get_my_ai_logs(
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token),
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(50, ge=1, le=200, description="Items per page"),
    start_date: Optional[datetime] = Query(None, description="Filter logs after this date"),
    end_date: Optional[datetime] = Query(None, description="Filter logs before this date"),
    provider: Optional[str] = Query(None, description="Filter by AI provider"),
    prompt_type: Optional[str] = Query(None, description="Filter by prompt type"),
):
    """
    Get AI API logs for the current authenticated user
    
    Convenience endpoint that automatically uses the current user's ID.
    """
    try:
        current_user_service = UserService(db)
        current_user = current_user_service.get_user_from_user_info(user_info)
        
        # Reuse the user logs endpoint logic
        service = AILogService(db)
        offset = (page - 1) * page_size
        
        logs = service.get_logs_by_user(
            user_id=current_user.id,
            limit=page_size + 1,
            offset=offset,
            start_date=start_date,
            end_date=end_date,
            provider=provider,
            prompt_type=prompt_type
        )
        
        has_more = len(logs) > page_size
        if has_more:
            logs = logs[:page_size]
        
        log_responses = [
            AIAPILogResponse(
                id=log.id,
                user_id=log.user_id,
                project_uid=log.project_uid,
                ai_provider=log.ai_provider.value if hasattr(log.ai_provider, 'value') else str(log.ai_provider),
                model=log.model,
                prompt_type=log.prompt_type.value if hasattr(log.prompt_type, 'value') else str(log.prompt_type),
                input_tokens=log.input_tokens,
                output_tokens=log.output_tokens,
                total_tokens=log.total_tokens,
                execution_seconds=log.execution_seconds,
                created_at=log.created_at,
                cost_estimate=log.cost_estimate
            )
            for log in logs
        ]
        
        return AIAPILogListResponse(
            logs=log_responses,
            total=len(log_responses),
            page=page,
            page_size=page_size,
            has_more=has_more
        )
        
    except Exception as e:
        logger.error(f"Error fetching current user AI logs: {e}")
        raise HTTPException(status_code=500, detail=f"Error fetching logs: {str(e)}")


@router.get("/my-stats", response_model=AIUsageStatsResponse)
async def get_my_usage_stats(
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token),
    start_date: Optional[datetime] = Query(None, description="Stats after this date"),
    end_date: Optional[datetime] = Query(None, description="Stats before this date"),
):
    """
    Get aggregated usage statistics for the current authenticated user
    
    Convenience endpoint that automatically uses the current user's ID.
    """
    try:
        current_user_service = UserService(db)
        current_user = current_user_service.get_user_from_user_info(user_info)
        
        service = AILogService(db)
        stats = service.get_user_usage_stats(
            user_id=current_user.id,
            start_date=start_date,
            end_date=end_date
        )
        
        return AIUsageStatsResponse(**stats)
        
    except Exception as e:
        logger.error(f"Error fetching current user usage stats: {e}")
        raise HTTPException(status_code=500, detail=f"Error fetching stats: {str(e)}")
