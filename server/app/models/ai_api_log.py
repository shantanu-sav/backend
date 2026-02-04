"""
AI API Log model for tracking all AI provider API calls
"""
from sqlalchemy import Column, Integer, String, DateTime, Float, ForeignKey, Enum as SQLEnum
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from enum import Enum
from .base import Base


class AIProvider(str, Enum):
    """AI Provider types"""
    OPENAI = "openai"
    ANTHROPIC = "anthropic"
    CLAUDE = "claude"  # Alias for anthropic


class PromptType(str, Enum):
    """Types of prompts used in the application"""
    PROJECT_NAME_GENERATION = "project_name_generation"
    BUSINESS_CONTEXT_GENERATION = "business_context_generation"
    QUESTION_GENERATION = "question_generation"
    WEBSITE_GENERATION = "website_generation"
    CHAT_GENERATION = "chat_generation"
    PROJECT_SUMMARY_GENERATION = "project_summary_generation"
    TEST_ERROR_EXTRACTION = "test_error_extraction"
    DEV_MODE_DETECTION = "dev_mode_detection"
    CUSTOM_MODIFICATION = "custom_modification"
    GENERAL_QUERY = "general_query"


class AIAPILog(Base):
    """Log table for all AI API calls"""
    __tablename__ = "ai_api_logs"

    id = Column(Integer, primary_key=True, index=True)
    
    # User and project references
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    project_uid = Column(String(6), ForeignKey("projects.project_uid"), nullable=True, index=True)
    
    # AI provider details
    ai_provider = Column(SQLEnum(AIProvider), nullable=False, index=True)
    model = Column(String(100), nullable=False)  # Specific model used (gpt-4, claude-sonnet-4, etc.)
    
    # Prompt information
    prompt_type = Column(SQLEnum(PromptType), nullable=False, index=True)
    
    # Usage metrics
    input_tokens = Column(Integer, nullable=True)  # Token count for input
    output_tokens = Column(Integer, nullable=True)  # Token count for output
    total_tokens = Column(Integer, nullable=True)  # Total tokens (input + output)
    
    # Performance metrics
    execution_seconds = Column(Float, nullable=False)  # Total execution time
    
    # Timestamp
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False, index=True)
    
    # Relationships
    user = relationship("User", foreign_keys=[user_id])
    project = relationship("Project", foreign_keys=[project_uid])
    
    def __repr__(self):
        return f"<AIAPILog(id={self.id}, user_id={self.user_id}, project_uid='{self.project_uid}', provider='{self.ai_provider}', model='{self.model}', prompt_type='{self.prompt_type}', tokens={self.total_tokens}, time={self.execution_seconds}s)>"
    
    @property
    def cost_estimate(self) -> float:
        """
        Estimate cost based on provider and token usage
        Note: These are approximate rates and should be updated
        """
        if not self.input_tokens or not self.output_tokens:
            return 0.0
        
        # Approximate costs per 1M tokens (as of 2024)
        rates = {
            ("openai", "gpt-4"): {"input": 30.0, "output": 60.0},
            ("openai", "gpt-4.1"): {"input": 30.0, "output": 60.0},
            ("openai", "gpt-5"): {"input": 30.0, "output": 60.0},
            ("anthropic", "claude-sonnet"): {"input": 3.0, "output": 15.0},
            ("claude", "claude-sonnet"): {"input": 3.0, "output": 15.0},
        }
        
        # Find matching rate
        provider_key = self.ai_provider.value if isinstance(self.ai_provider, Enum) else self.ai_provider
        model_base = self.model.split("-")[0] if "-" in self.model else self.model
        
        for (prov, mod), rate in rates.items():
            if prov == provider_key and model_base in mod:
                input_cost = (self.input_tokens / 1_000_000) * rate["input"]
                output_cost = (self.output_tokens / 1_000_000) * rate["output"]
                return round(input_cost + output_cost, 6)
        
        # Default fallback rate
        return round(((self.input_tokens + self.output_tokens) / 1_000_000) * 10.0, 6)
