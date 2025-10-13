import logging
from fastapi import APIRouter, File, UploadFile, Form, HTTPException, status
from fastapi.responses import JSONResponse
from typing import Optional

from app.schemas.v1.transcription import TranscriptionResponse, TranscriptionErrorResponse, ResponseFormat
from app.services.v1.transcription_service import transcription_service
from app.core.exceptions import AppException

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/transcription", tags=["transcription"])


@router.post("/", response_model=TranscriptionResponse, 
             responses={400: {"model": TranscriptionErrorResponse}, 500: {"model": TranscriptionErrorResponse}},
             summary="Transcribe audio to text")
async def transcribe_audio(
    file: UploadFile = File(..., description="Audio file to transcribe"),
    response_format: Optional[ResponseFormat] = Form(ResponseFormat.TEXT, description="Output format")
) -> TranscriptionResponse:
    """
    Transcribe audio file to text using OpenAI Whisper.
    
    Upload an audio file and receive accurate text transcription in English only.
    The API automatically converts all audio content to English text, regardless 
    of the original spoken language.
    
    Supports: MP3, MP4, WAV, WebM, FLAC, AAC, OGG, OPUS, M4A
    Max file size: 25MB
    
    Args:
        file: Audio file to transcribe
        response_format: Output format (text, json, srt, verbose_json, vtt)
        
    Returns:
        TranscriptionResponse with English transcribed text and metadata
        
    Raises:
        400: Invalid file, unsupported format, or file too large
        500: Internal transcription error
    """
    try:
        # Validate file and check constraints
        if not file.filename:
            raise HTTPException(400, "No file provided")
        if not transcription_service.is_supported_format(file.filename):
            raise HTTPException(400, "Unsupported file format")
        
        file_content = await file.read()
        if not file_content:
            raise HTTPException(400, "Empty file provided")
        if len(file_content) > 25 * 1024 * 1024:  # 25MB limit
            raise HTTPException(400, f"File too large. Max 25MB, got {len(file_content)/(1024*1024):.1f}MB")
        
        logger.info(f"Processing {file.filename}, size: {len(file_content)} bytes")
        
        # Perform transcription
        transcription = await transcription_service.transcribe_audio(
            file_content, file.filename, response_format.value)
        
        return TranscriptionResponse(success=True, transcription=transcription, 
                                   message="Transcription completed", code=200)
        
    except HTTPException:
        raise
    except AppException as e:
        logger.error(f"AppException: {e.message}")
        raise HTTPException(e.code, e.message)
    except Exception as e:
        logger.error(f"Unexpected error: {e}")
        raise HTTPException(500, "Internal server error")


@router.get("/health", summary="Check transcription service health")
async def transcription_health():
    """Check transcription service health and configuration."""
    try:
        return {
            "status": "healthy",
            "api_key_configured": bool(transcription_service.client),
            "supported_formats": ["mp3", "mp4", "wav", "webm", "flac", "aac", "ogg", "opus", "m4a"],
            "max_file_size": "25MB",
            "transcription_language": "English only",
            "message": "Transcription service is ready - English transcription only"
        }
    except Exception as e:
        logger.error(f"Health check failed: {e}")
        return JSONResponse(
            status_code=503,
            content={"status": "unhealthy", "api_key_configured": False, 
                    "error": str(e), "message": "Service unavailable"}
        )