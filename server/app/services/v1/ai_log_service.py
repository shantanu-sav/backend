"""
AI API Log Service for tracking and querying AI model usage
"""
from typing import Optional, List, Dict, Any
from datetime import datetime, timedelta
from sqlalchemy.orm import Session
from sqlalchemy import func, and_, or_
import logging

from app.models.ai_api_log import AIAPILog, AIProvider, PromptType
from app.models.project import Project
from app.models.user import User

logger = logging.getLogger(__name__)


class AILogService:
    """Service for managing AI API logs"""

    def __init__(self, db: Session):
        self.db = db

    def log_api_call(
        self,
        user_id: int,
        ai_provider: str,
        model: str,
        prompt_type: str,
        execution_seconds: float,
        input_tokens: Optional[int] = None,
        output_tokens: Optional[int] = None,
        project_uid: Optional[str] = None,
    ) -> AIAPILog:
        """
        Log an AI API call to the database
        
        Args:
            user_id: ID of the user making the call
            ai_provider: Provider name (openai, anthropic, claude)
            model: Specific model used (gpt-4, claude-sonnet-4, etc.)
            prompt_type: Type of prompt (project_name_generation, etc.)
            execution_seconds: Time taken to execute the call
            input_tokens: Number of input tokens
            output_tokens: Number of output tokens
            project_uid: Optional project UID
            
        Returns:
            Created AIAPILog instance
        """
        try:
            # Normalize provider name
            provider_normalized = ai_provider.lower()
            if provider_normalized in ["claude", "anthropic"]:
                provider_enum = AIProvider.ANTHROPIC
            elif provider_normalized == "openai":
                provider_enum = AIProvider.OPENAI
            else:
                logger.warning(f"Unknown AI provider: {ai_provider}, defaulting to OPENAI")
                provider_enum = AIProvider.OPENAI

            # Normalize prompt type
            prompt_type_normalized = prompt_type.lower()
            try:
                prompt_type_enum = PromptType(prompt_type_normalized)
            except ValueError:
                logger.warning(f"Unknown prompt type: {prompt_type}, defaulting to GENERAL_QUERY")
                prompt_type_enum = PromptType.GENERAL_QUERY

            # Calculate total tokens
            total_tokens = None
            if input_tokens is not None and output_tokens is not None:
                total_tokens = input_tokens + output_tokens

            # Create log entry
            log_entry = AIAPILog(
                user_id=user_id,
                project_uid=project_uid,
                ai_provider=provider_enum,
                model=model,
                prompt_type=prompt_type_enum,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                total_tokens=total_tokens,
                execution_seconds=execution_seconds,
            )

            self.db.add(log_entry)
            self.db.commit()
            self.db.refresh(log_entry)

            logger.info(
                f"Logged AI API call: user={user_id}, provider={ai_provider}, "
                f"model={model}, type={prompt_type}, tokens={total_tokens}, time={execution_seconds}s"
            )

            return log_entry

        except Exception as e:
            logger.error(f"Error logging AI API call: {e}")
            self.db.rollback()
            raise

    def get_logs_by_user(
        self,
        user_id: int,
        limit: int = 100,
        offset: int = 0,
        start_date: Optional[datetime] = None,
        end_date: Optional[datetime] = None,
        provider: Optional[str] = None,
        prompt_type: Optional[str] = None,
    ) -> List[AIAPILog]:
        """
        Get AI API logs for a specific user with optional filters
        
        Args:
            user_id: User ID to filter by
            limit: Maximum number of results
            offset: Offset for pagination
            start_date: Filter logs after this date
            end_date: Filter logs before this date
            provider: Filter by AI provider
            prompt_type: Filter by prompt type
            
        Returns:
            List of AIAPILog instances
        """
        query = self.db.query(AIAPILog).filter(AIAPILog.user_id == user_id)

        # Apply filters
        if start_date:
            query = query.filter(AIAPILog.created_at >= start_date)
        if end_date:
            query = query.filter(AIAPILog.created_at <= end_date)
        if provider:
            query = query.filter(AIAPILog.ai_provider == provider)
        if prompt_type:
            query = query.filter(AIAPILog.prompt_type == prompt_type)

        # Order by most recent first
        query = query.order_by(AIAPILog.created_at.desc())

        # Apply pagination
        return query.limit(limit).offset(offset).all()

    def get_logs_by_project(
        self,
        project_uid: str,
        limit: int = 100,
        offset: int = 0,
        start_date: Optional[datetime] = None,
        end_date: Optional[datetime] = None,
    ) -> List[AIAPILog]:
        """
        Get AI API logs for a specific project
        
        Args:
            project_uid: Project UID to filter by
            limit: Maximum number of results
            offset: Offset for pagination
            start_date: Filter logs after this date
            end_date: Filter logs before this date
            
        Returns:
            List of AIAPILog instances
        """
        query = self.db.query(AIAPILog).filter(AIAPILog.project_uid == project_uid)

        # Apply filters
        if start_date:
            query = query.filter(AIAPILog.created_at >= start_date)
        if end_date:
            query = query.filter(AIAPILog.created_at <= end_date)

        # Order by most recent first
        query = query.order_by(AIAPILog.created_at.desc())

        # Apply pagination
        return query.limit(limit).offset(offset).all()

    def get_user_usage_stats(
        self,
        user_id: int,
        start_date: Optional[datetime] = None,
        end_date: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        """
        Get aggregated usage statistics for a user
        
        Args:
            user_id: User ID to get stats for
            start_date: Start date for the period
            end_date: End date for the period
            
        Returns:
            Dictionary with usage statistics
        """
        query = self.db.query(AIAPILog).filter(AIAPILog.user_id == user_id)

        if start_date:
            query = query.filter(AIAPILog.created_at >= start_date)
        if end_date:
            query = query.filter(AIAPILog.created_at <= end_date)

        logs = query.all()

        # Calculate statistics
        total_calls = len(logs)
        total_input_tokens = sum(log.input_tokens or 0 for log in logs)
        total_output_tokens = sum(log.output_tokens or 0 for log in logs)
        total_tokens = sum(log.total_tokens or 0 for log in logs)
        total_execution_time = sum(log.execution_seconds for log in logs)

        # Group by provider
        provider_stats = {}
        for log in logs:
            provider_name = log.ai_provider.value if hasattr(log.ai_provider, 'value') else str(log.ai_provider)
            if provider_name not in provider_stats:
                provider_stats[provider_name] = {
                    "calls": 0,
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "total_tokens": 0,
                    "execution_time": 0,
                }
            provider_stats[provider_name]["calls"] += 1
            provider_stats[provider_name]["input_tokens"] += log.input_tokens or 0
            provider_stats[provider_name]["output_tokens"] += log.output_tokens or 0
            provider_stats[provider_name]["total_tokens"] += log.total_tokens or 0
            provider_stats[provider_name]["execution_time"] += log.execution_seconds

        # Group by prompt type
        prompt_type_stats = {}
        for log in logs:
            prompt_type_name = log.prompt_type.value if hasattr(log.prompt_type, 'value') else str(log.prompt_type)
            if prompt_type_name not in prompt_type_stats:
                prompt_type_stats[prompt_type_name] = {
                    "calls": 0,
                    "total_tokens": 0,
                    "execution_time": 0,
                }
            prompt_type_stats[prompt_type_name]["calls"] += 1
            prompt_type_stats[prompt_type_name]["total_tokens"] += log.total_tokens or 0
            prompt_type_stats[prompt_type_name]["execution_time"] += log.execution_seconds

        return {
            "total_calls": total_calls,
            "total_input_tokens": total_input_tokens,
            "total_output_tokens": total_output_tokens,
            "total_tokens": total_tokens,
            "total_execution_time": round(total_execution_time, 2),
            "average_execution_time": round(total_execution_time / total_calls, 2) if total_calls > 0 else 0,
            "average_tokens_per_call": round(total_tokens / total_calls, 2) if total_calls > 0 else 0,
            "provider_breakdown": provider_stats,
            "prompt_type_breakdown": prompt_type_stats,
        }

    def get_project_usage_stats(
        self,
        project_uid: str,
        start_date: Optional[datetime] = None,
        end_date: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        """
        Get aggregated usage statistics for a project
        
        Args:
            project_uid: Project UID to get stats for
            start_date: Start date for the period
            end_date: End date for the period
            
        Returns:
            Dictionary with usage statistics
        """
        query = self.db.query(AIAPILog).filter(AIAPILog.project_uid == project_uid)

        if start_date:
            query = query.filter(AIAPILog.created_at >= start_date)
        if end_date:
            query = query.filter(AIAPILog.created_at <= end_date)

        logs = query.all()

        # Calculate statistics (similar to user stats)
        total_calls = len(logs)
        total_tokens = sum(log.total_tokens or 0 for log in logs)
        total_execution_time = sum(log.execution_seconds for log in logs)

        return {
            "project_uid": project_uid,
            "total_calls": total_calls,
            "total_tokens": total_tokens,
            "total_execution_time": round(total_execution_time, 2),
            "average_execution_time": round(total_execution_time / total_calls, 2) if total_calls > 0 else 0,
            "average_tokens_per_call": round(total_tokens / total_calls, 2) if total_calls > 0 else 0,
        }


# Create a helper function for easy access
def log_ai_api_call(
    db: Session,
    user_id: int,
    ai_provider: str,
    model: str,
    prompt_type: str,
    execution_seconds: float,
    input_tokens: Optional[int] = None,
    output_tokens: Optional[int] = None,
    project_uid: Optional[str] = None,
) -> Optional[AIAPILog]:
    """
    Convenience function to log AI API calls
    
    This function wraps the AILogService.log_api_call method and handles errors gracefully.
    If logging fails, it logs the error but doesn't raise an exception to avoid breaking the main flow.
    """
    try:
        service = AILogService(db)
        return service.log_api_call(
            user_id=user_id,
            ai_provider=ai_provider,
            model=model,
            prompt_type=prompt_type,
            execution_seconds=execution_seconds,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            project_uid=project_uid,
        )
    except Exception as e:
        logger.error(f"Failed to log AI API call: {e}")
        return None
