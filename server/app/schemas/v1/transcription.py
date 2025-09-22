from pydantic import BaseModel, Field, validator
from typing import Optional
from enum import Enum


class ResponseFormat(str, Enum):
    """Available response formats for transcription."""
    TEXT = "text"
    JSON = "json"
    SRT = "srt"
    VERBOSE_JSON = "verbose_json"
    VTT = "vtt"


class TranscriptionResponse(BaseModel):
    """Response schema for audio transcription."""
    
    success: bool = Field(..., description="Whether transcription was successful")
    transcription: str = Field(..., description="Transcribed text content")
    message: str = Field(..., description="Status message")
    code: int = Field(..., description="HTTP status code")


class TranscriptionErrorResponse(BaseModel):
    """Error response schema for transcription failures."""
    
    success: bool = Field(False, description="Indicates failure")
    message: str = Field(..., description="Error message")
    code: int = Field(..., description="HTTP status code")
    details: Optional[str] = Field(None, description="Additional error details")


class TranscriptionRequest(BaseModel):
    """Request schema for transcription (for documentation purposes)."""
    
    response_format: Optional[ResponseFormat] = Field(
        ResponseFormat.TEXT,
        description="Format for the transcription response"
    )
    
    class Config:
        schema_extra = {
            "example": {
                "response_format": "text"
            }
        }