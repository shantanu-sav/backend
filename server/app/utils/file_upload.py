"""
File upload utilities for handling file operations and validations
"""
import logging
from typing import Optional

logger = logging.getLogger(__name__)


class FileUploadUtils:
    """Utility class for file upload operations and validations"""
    
    @staticmethod
    def calculate_file_content_size(file_record) -> int:
        """
        Calculate the size of a file record's content in bytes.
        
        Args:
            file_record: FileUpload object
            
        Returns:
            int: Size in bytes (0 if no text content)
        """
        if not hasattr(file_record, 'text') or not file_record.text:
            return 0
        
        try:
            return len(file_record.text.encode('utf-8'))
        except (AttributeError, UnicodeError) as e:
            logger.warning(f"Could not calculate size for file {getattr(file_record, 'original_filename', 'unknown')}: {e}")
            return 0
    
    @staticmethod
    def validate_file_size(file_record, max_size_bytes: int) -> tuple[bool, Optional[str]]:
        """
        Validate if a file record's content size is within limits.
        
        Args:
            file_record: FileUpload object
            max_size_bytes: Maximum allowed size in bytes
            
        Returns:
            tuple: (is_valid, error_message)
        """
        content_size = FileUploadUtils.calculate_file_content_size(file_record)
        
        if content_size > max_size_bytes:
            filename = getattr(file_record, 'original_filename', 'unknown')
            size_mb = content_size / (1024 * 1024)
            max_mb = max_size_bytes / (1024 * 1024)
            error_msg = f"File '{filename}' content is too large: {size_mb:.2f}MB. Maximum allowed is {max_mb:.0f}MB per file."
            return False, error_msg
        
        return True, None
    
    @staticmethod
    def get_file_info(file_record) -> dict:
        """
        Get comprehensive information about a file record.
        
        Args:
            file_record: FileUpload object
            
        Returns:
            dict: File information including size, name, etc.
        """
        return {
            'filename': getattr(file_record, 'original_filename', 'unknown'),
            'content_size': FileUploadUtils.calculate_file_content_size(file_record),
            'has_text_content': bool(hasattr(file_record, 'text') and file_record.text),
            'permission': getattr(file_record, 'permission', None),
            'url': getattr(file_record, 'url', None)
        }
