"""
Checkpoint configuration for resume and retry logic.
Centralized configuration for all checkpoint operations.
"""

from enum import Enum
from typing import Dict, Any


class CheckpointPhase(str, Enum):
    """Checkpoint phases for context and generation workflows"""
    # Context generation checkpoints
    AI_QUESTIONS = "ai_questions"
    WEB_SEARCH = "web_search"
    SCRAPING = "scraping"
    
    # Website generation checkpoints
    AI_GENERATION = "ai_generation"
    FILE_SAVED = "file_saved"
    GIT_COMMIT = "git_commit"
    DEPLOYMENT = "deployment"


class CheckpointConfig:
    """Configuration for checkpoint retry and resume behavior"""
    
    # Global retry settings
    MAX_RETRIES = 1  # Number of retries per checkpoint (2 total attempts)
    RETRY_DELAY_SECONDS = 3  # Delay between retry attempts
    
    # Checkpoint-specific configurations
    CHECKPOINT_CONFIGS: Dict[str, Dict[str, Any]] = {
        # Context Generation Checkpoints
        "ai_questions": {
            "enabled": True,
            "max_retries": 1,
            "retry_delay": 3,
            "resumable": True,
            "resume_from": "scraping",  # If ai_questions fails, resume from scraping (last completed)
            "description": "Generate AI questions from business context"
        },
        "web_search": {
            "enabled": True,
            "max_retries": 2,  # Web search can have more retries (network issues)
            "retry_delay": 5,
            "resumable": True,
            "resume_from": None,  # First checkpoint, nothing to resume from
            "description": "Search web for business information"
        },
        "scraping": {
            "enabled": True,
            "max_retries": 2,  # Scraping can have more retries (network issues)
            "retry_delay": 5,
            "resumable": True,
            "resume_from": "web_search",  # If scraping fails, resume from web_search (last completed)
            "description": "Scrape content from web search results"
        },
        
        # Website Generation Checkpoints
        "ai_generation": {
            "enabled": True,
            "max_retries": 1,
            "retry_delay": 3,
            "resumable": True,
            "resume_from": None,  # First checkpoint, nothing to resume from
            "description": "Generate website code from prompt"
        },
        "file_saved": {
            "enabled": True,
            "max_retries": 2,  # File operations can have more retries
            "retry_delay": 2,
            "resumable": True,
            "resume_from": "ai_generation",  # If file_saved fails, resume from ai_generation
            "description": "Save generated files to disk"
        },
        "git_commit": {
            "enabled": True,
            "max_retries": 2,  # Git operations can have more retries
            "retry_delay": 3,
            "resumable": True,
            "resume_from": "file_saved",  # If git_commit fails, resume from file_saved
            "description": "Commit files to Git repository"
        },
        "deployment": {
            "enabled": True,
            "max_retries": 1,
            "retry_delay": 5,
            "resumable": True,
            "resume_from": "git_commit",  # If deployment fails, resume from git_commit
            "description": "Deploy to hosting platform"
        }
    }
    
    @classmethod
    def get_config(cls, checkpoint_name: str) -> Dict[str, Any]:
        """
        Get configuration for a specific checkpoint.
        
        Args:
            checkpoint_name: Name of checkpoint
            
        Returns:
            Configuration dict with retry and resume settings
        """
        return cls.CHECKPOINT_CONFIGS.get(checkpoint_name, {
            "enabled": True,
            "max_retries": cls.MAX_RETRIES,
            "retry_delay": cls.RETRY_DELAY_SECONDS,
            "resumable": True,
            "description": checkpoint_name
        })
    
    @classmethod
    def is_resumable(cls, checkpoint_name: str) -> bool:
        """Check if checkpoint supports resume operations"""
        config = cls.get_config(checkpoint_name)
        return config.get("resumable", True)
    
    @classmethod
    def get_max_retries(cls, checkpoint_name: str) -> int:
        """Get max retries for checkpoint"""
        config = cls.get_config(checkpoint_name)
        return config.get("max_retries", cls.MAX_RETRIES)
    
    @classmethod
    def get_retry_delay(cls, checkpoint_name: str) -> int:
        """Get retry delay for checkpoint"""
        config = cls.get_config(checkpoint_name)
        return config.get("retry_delay", cls.RETRY_DELAY_SECONDS)
    
    @classmethod
    def is_enabled(cls, checkpoint_name: str) -> bool:
        """Check if checkpoint is enabled"""
        config = cls.get_config(checkpoint_name)
        return config.get("enabled", True)
    
    @classmethod
    def get_resume_from(cls, checkpoint_name: str) -> str:
        """Get checkpoint to resume from if this checkpoint fails"""
        config = cls.get_config(checkpoint_name)
        return config.get("resume_from", None)


# Checkpoint workflow definitions
CONTEXT_WORKFLOW_ORDER = [
    CheckpointPhase.WEB_SEARCH,
    CheckpointPhase.SCRAPING,
    CheckpointPhase.AI_QUESTIONS
]

GENERATION_WORKFLOW_ORDER = [
    CheckpointPhase.AI_GENERATION,
    CheckpointPhase.FILE_SAVED,
    CheckpointPhase.GIT_COMMIT,
    CheckpointPhase.DEPLOYMENT
]


def get_next_checkpoint(current_checkpoint: str, job_type: str = "context") -> str:
    """
    Get the next checkpoint in workflow order.
    
    Args:
        current_checkpoint: Current checkpoint name
        job_type: "context" or "generation"
        
    Returns:
        Next checkpoint name or None if at end
    """
    workflow = CONTEXT_WORKFLOW_ORDER if job_type == "context" else GENERATION_WORKFLOW_ORDER
    
    try:
        current_index = workflow.index(CheckpointPhase(current_checkpoint))
        if current_index < len(workflow) - 1:
            return workflow[current_index + 1].value
    except (ValueError, IndexError):
        # If the checkpoint is not found or is the last in the workflow, return None
        pass
    
    return None


def get_previous_checkpoint(current_checkpoint: str, job_type: str = "context") -> str:
    """
    Get the previous checkpoint in workflow order.
    
    Args:
        current_checkpoint: Current checkpoint name
        job_type: "context" or "generation"
        
    Returns:
        Previous checkpoint name or None if at start
    """
    workflow = CONTEXT_WORKFLOW_ORDER if job_type == "context" else GENERATION_WORKFLOW_ORDER
    
    try:
        current_index = workflow.index(CheckpointPhase(current_checkpoint))
        if current_index > 0:
            return workflow[current_index - 1].value
    except (ValueError, IndexError):
        # If the checkpoint is not found or is the first in the workflow, return None
        pass
    
    return None
