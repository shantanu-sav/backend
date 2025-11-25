"""
Code Editor Service for file operations
"""
import logging
import base64
import requests
from typing import Dict, Optional
from pathlib import Path
from app.services.v1.github_service import GitHubService

logger = logging.getLogger(__name__)


class CodeEditorService:
    """Service for code editor file operations"""
    
    def __init__(self):
        self.github_service = GitHubService()
    
    def get_project_files(
        self, 
        project_uid: str, 
        branch: str = "development",
        size_limit_bytes: int = 1048576  # 1MB default
    ) -> Dict:
        """
        Get all project files from GitHub repository with complete metadata.
        
        Args:
            project_uid: Unique identifier of the project
            branch: Branch name to fetch from (default: development)
            size_limit_bytes: Maximum file size to fetch content (default: 1MB)
            
        Returns:
            Dict with files array, error details, and metadata
        """
        try:
            result = self.github_service.get_project_files_formatted(
                project_uid=project_uid,
                branch=branch,
                size_limit_bytes=size_limit_bytes
            )
            return result
        except Exception as e:
            logger.error(f"Error fetching project files: {e}")
            return {
                "success": False,
                "error": str(e),
                "files": [],
                "totalFiles": 0,
                "fetchedFiles": 0,
                "failedFiles": [],
                "allSucceeded": False,
                "githubRateLimit": None
            }
    
    def get_single_file_content(
        self,
        project_uid: str,
        file_path: str,
        branch: str = "development"
    ) -> Dict:
        """
        Get a single file content from GitHub repository.
        
        Args:
            project_uid: Unique identifier of the project
            file_path: File path in repository
            branch: Git branch name (default: "development")
        
        Returns:
            Dict with file metadata and content
        """
        try:
            repo_name = self.github_service._get_repo_name(project_uid)
            owner = self.github_service._get_repo_owner()
            
            # Get file content from GitHub
            content_url = f"{self.github_service.base_url}/repos/{owner}/{repo_name}/contents/{file_path}?ref={branch}"
            content_response = requests.get(
                content_url, 
                headers=self.github_service.headers, 
                timeout=10
            )
            
            if content_response.status_code == 404:
                return {
                    "success": False,
                    "error": f"File not found: {file_path}",
                    "errorType": "not_found",
                    "statusCode": 404
                }
            elif content_response.status_code == 403:
                return {
                    "success": False,
                    "error": "Access denied or rate limit exceeded",
                    "errorType": "permission_denied",
                    "statusCode": 403
                }
            elif content_response.status_code != 200:
                return {
                    "success": False,
                    "error": f"Failed to fetch file: HTTP {content_response.status_code}",
                    "errorType": "network_error",
                    "statusCode": content_response.status_code
                }
            
            content_data = content_response.json()
            
            # Extract file metadata
            file_name = Path(file_path).name
            file_extension = Path(file_path).suffix[1:] if Path(file_path).suffix else "file"
            file_size = content_data.get("size", 0)
            last_modified = content_data.get("last_modified")
            
            # Try to decode content
            if content_data.get("encoding") == "base64":
                try:
                    file_content = base64.b64decode(content_data["content"]).decode('utf-8')
                    return {
                        "success": True,
                        "name": file_path,
                        "type": file_extension,
                        "size": file_size,
                        "lastModified": last_modified,
                        "value": file_content,
                        "binary": False,
                        "sizeExceeded": False
                    }
                except UnicodeDecodeError:
                    # Binary file
                    return {
                        "success": True,
                        "name": file_path,
                        "type": file_extension,
                        "size": file_size,
                        "lastModified": last_modified,
                        "binary": True,
                        "sizeExceeded": False
                    }
            else:
                return {
                    "success": False,
                    "error": "Unsupported file encoding",
                    "errorType": "decode_error"
                }
                
        except requests.exceptions.Timeout:
            logger.error(f"Timeout fetching file: {file_path}")
            return {
                "success": False,
                "error": "Request timeout",
                "errorType": "network_error"
            }
        except requests.exceptions.RequestException as e:
            logger.error(f"Network error fetching file: {e}")
            return {
                "success": False,
                "error": f"Network error: {str(e)}",
                "errorType": "network_error"
            }
        except Exception as e:
            logger.error(f"Error fetching single file: {e}")
            return {
                "success": False,
                "error": str(e),
                "errorType": "unknown"
            }
