import logging
import tempfile
import os
from typing import Optional
from openai import OpenAI
from app.core.config import settings
from app.core.exceptions import AppException

logger = logging.getLogger(__name__)


class TranscriptionService:
    """Service for handling audio transcription using OpenAI API."""
    
    def __init__(self):
        """Initialize the transcription service with OpenAI client."""
        if not settings.openai_api_key:
            raise AppException(
                status_code=500,
                detail="OpenAI API key not configured. OPENAI_API_KEY environment variable is required"
            )
        
        self.client = OpenAI(api_key=settings.openai_api_key)
        logger.info("TranscriptionService initialized successfully")
    
    async def transcribe_audio(
        self,
        audio_file_content: bytes,
        filename: str = "audio.webm",
        response_format: str = "text"
    ) -> str:
        """
        Transcribe audio file content to text using OpenAI Whisper.
        
        The transcription is forced to English language only, regardless of the 
        original spoken language in the audio. This ensures consistent English 
        text output for all audio inputs.
        
        Args:
            audio_file_content: Binary content of the audio file
            filename: Name of the audio file (for format detection)
            response_format: Response format (text, json, srt, verbose_json, vtt)
            
        Returns:
            Transcribed text as string in English
            
        Raises:
            AppException: If transcription fails
        """
        try:
            logger.info(f"Starting transcription for file: {filename}")
            
            # Create a temporary file to store the audio content
            with tempfile.NamedTemporaryFile(
                delete=False,
                suffix=self._get_file_extension(filename)
            ) as temp_file:
                temp_file.write(audio_file_content)
                temp_file_path = temp_file.name
            
            try:
                # Open the temporary file and send it to OpenAI
                with open(temp_file_path, "rb") as audio_file:
                    logger.info("Sending audio file to OpenAI for transcription")
                    
                    # Create transcription using OpenAI Whisper
                    # Force English language to ensure only English text is returned
                    transcription = self.client.audio.transcriptions.create(
                        model="whisper-1",  # Use the standard Whisper model
                        file=audio_file,
                        response_format=response_format,
                        language="en"  # Force English transcription only
                    )
                    
                    # Extract text based on response format
                    if response_format == "text":
                        result = transcription
                    else:
                        # For json, verbose_json formats
                        result = transcription.text if hasattr(transcription, 'text') else str(transcription)
                    
                    logger.info("Transcription completed successfully")
                    return result
                    
            finally:
                # Clean up temporary file
                try:
                    os.unlink(temp_file_path)
                    logger.debug(f"Temporary file {temp_file_path} cleaned up")
                except Exception as cleanup_error:
                    logger.warning(f"Failed to cleanup temporary file: {cleanup_error}")
                    
        except Exception as e:
            logger.error(f"Transcription failed: {str(e)}")
            raise AppException(
                message="Failed to transcribe audio",
                code=500,
                details=str(e)
            )
    
    def _get_file_extension(self, filename: str) -> str:
        """
        Extract file extension from filename.
        
        Args:
            filename: Name of the file
            
        Returns:
            File extension with dot (e.g., '.webm', '.mp3')
        """
        if '.' in filename:
            return '.' + filename.split('.')[-1].lower()
        return '.webm'  # Default to webm if no extension
    
    def is_supported_format(self, filename: str) -> bool:
        """
        Check if the audio format is supported by OpenAI Whisper.
        
        Args:
            filename: Name of the file
            
        Returns:
            True if format is supported, False otherwise
        """
        supported_formats = {
            '.mp3', '.mp4', '.mpeg', '.mpga', '.m4a', '.wav', 
            '.webm', '.flac', '.aac', '.ogg', '.opus'
        }
        
        extension = self._get_file_extension(filename)
        return extension in supported_formats


# Global instance (lazy - only fails when actually used, not at import time)
transcription_service = None
try:
    transcription_service = TranscriptionService()
except Exception as e:
    logger.warning(f"TranscriptionService not initialized: {e}")