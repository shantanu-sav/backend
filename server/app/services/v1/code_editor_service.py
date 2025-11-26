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
    
    def update_project_files(
        self,
        project_uid: str,
        files: list,
        commit_message: str = "Update files via code editor"
    ) -> Dict:
        """
        Update multiple files in GitHub repository with a single commit.
        Always updates the development branch.
        
        Args:
            project_uid: Unique identifier of the project
            files: List of dicts with 'name' and 'value' keys
            commit_message: Git commit message
        
        Returns:
            Dict with update results and metadata
        """
        try:
            branch = "development"  # Always use development branch
            repo_name = self.github_service._get_repo_name(project_uid)
            owner = self.github_service._get_repo_owner()
            
            logger.info(f"📝 Updating {len(files)} files in {owner}/{repo_name}:{branch}")
            
            # Get current branch reference
            ref_url = f"{self.github_service.base_url}/repos/{owner}/{repo_name}/git/ref/heads/{branch}"
            ref_response = requests.get(ref_url, headers=self.github_service.headers, timeout=10)
            
            if ref_response.status_code != 200:
                return {
                    "success": False,
                    "updatedFiles": 0,
                    "failedFiles": len(files),
                    "results": [{"name": f["name"], "success": False, "error": f"Branch '{branch}' not found"} for f in files],
                    "commitSha": None,
                    "message": f"Branch '{branch}' not found",
                    "githubRateLimit": None
                }
            
            current_commit_sha = ref_response.json()["object"]["sha"]
            
            # Get current commit to get tree SHA
            commit_url = f"{self.github_service.base_url}/repos/{owner}/{repo_name}/git/commits/{current_commit_sha}"
            commit_response = requests.get(commit_url, headers=self.github_service.headers, timeout=10)
            
            if commit_response.status_code != 200:
                return {
                    "success": False,
                    "updatedFiles": 0,
                    "failedFiles": len(files),
                    "results": [{"name": f["name"], "success": False, "error": "Failed to get current commit"} for f in files],
                    "commitSha": None,
                    "message": "Failed to get current commit",
                    "githubRateLimit": None
                }
            
            base_tree_sha = commit_response.json()["tree"]["sha"]
            
            # Create blobs for each file
            results = []
            tree_items = []
            
            for file_data in files:
                file_path = file_data["name"]
                file_content = file_data["value"]
                
                try:
                    # Create blob
                    blob_url = f"{self.github_service.base_url}/repos/{owner}/{repo_name}/git/blobs"
                    blob_data = {
                        "content": file_content,
                        "encoding": "utf-8"
                    }
                    blob_response = requests.post(
                        blob_url,
                        headers=self.github_service.headers,
                        json=blob_data,
                        timeout=10
                    )
                    
                    if blob_response.status_code == 201:
                        blob_sha = blob_response.json()["sha"]
                        tree_items.append({
                            "path": file_path,
                            "mode": "100644",  # Regular file
                            "type": "blob",
                            "sha": blob_sha
                        })
                        results.append({
                            "name": file_path,
                            "success": True,
                            "error": None
                        })
                        logger.debug(f"✅ Created blob for: {file_path}")
                    else:
                        error_msg = blob_response.json().get("message", "Failed to create blob")
                        results.append({
                            "name": file_path,
                            "success": False,
                            "error": error_msg
                        })
                        logger.error(f"❌ Failed to create blob for {file_path}: {error_msg}")
                
                except Exception as file_error:
                    results.append({
                        "name": file_path,
                        "success": False,
                        "error": str(file_error)
                    })
                    logger.error(f"❌ Error processing {file_path}: {file_error}")
            
            # If no files were successfully processed, return early
            if not tree_items:
                return {
                    "success": False,
                    "updatedFiles": 0,
                    "failedFiles": len(files),
                    "results": results,
                    "commitSha": None,
                    "message": "All file updates failed",
                    "githubRateLimit": None
                }
            
            # Create new tree
            tree_url = f"{self.github_service.base_url}/repos/{owner}/{repo_name}/git/trees"
            tree_data = {
                "base_tree": base_tree_sha,
                "tree": tree_items
            }
            tree_response = requests.post(
                tree_url,
                headers=self.github_service.headers,
                json=tree_data,
                timeout=10
            )
            
            if tree_response.status_code != 201:
                return {
                    "success": False,
                    "updatedFiles": 0,
                    "failedFiles": len(files),
                    "results": results,
                    "commitSha": None,
                    "message": "Failed to create tree",
                    "githubRateLimit": None
                }
            
            new_tree_sha = tree_response.json()["sha"]
            
            # Create new commit
            new_commit_url = f"{self.github_service.base_url}/repos/{owner}/{repo_name}/git/commits"
            new_commit_data = {
                "message": commit_message,
                "tree": new_tree_sha,
                "parents": [current_commit_sha]
            }
            new_commit_response = requests.post(
                new_commit_url,
                headers=self.github_service.headers,
                json=new_commit_data,
                timeout=10
            )
            
            if new_commit_response.status_code != 201:
                return {
                    "success": False,
                    "updatedFiles": 0,
                    "failedFiles": len(files),
                    "results": results,
                    "commitSha": None,
                    "message": "Failed to create commit",
                    "githubRateLimit": None
                }
            
            new_commit_sha = new_commit_response.json()["sha"]
            
            # Update branch reference
            update_ref_url = f"{self.github_service.base_url}/repos/{owner}/{repo_name}/git/refs/heads/{branch}"
            update_ref_data = {
                "sha": new_commit_sha,
                "force": False
            }
            update_ref_response = requests.patch(
                update_ref_url,
                headers=self.github_service.headers,
                json=update_ref_data,
                timeout=10
            )
            
            if update_ref_response.status_code != 200:
                return {
                    "success": False,
                    "updatedFiles": 0,
                    "failedFiles": len(files),
                    "results": results,
                    "commitSha": new_commit_sha,
                    "message": "Commit created but failed to update branch reference",
                    "githubRateLimit": None
                }
            
            # Count successes and failures
            updated_count = sum(1 for r in results if r["success"])
            failed_count = len(files) - updated_count
            
            logger.info(f"✅ Successfully updated {updated_count}/{len(files)} files with commit {new_commit_sha[:8]}")
            
            return {
                "success": True,
                "updatedFiles": updated_count,
                "failedFiles": failed_count,
                "results": results,
                "commitSha": new_commit_sha,
                "message": f"Successfully updated {updated_count} file(s) in commit {new_commit_sha[:8]}",
                "githubRateLimit": None
            }
            
        except requests.exceptions.Timeout:
            logger.error("⏱️ Timeout updating files")
            return {
                "success": False,
                "updatedFiles": 0,
                "failedFiles": len(files),
                "results": [{"name": f["name"], "success": False, "error": "Request timeout"} for f in files],
                "commitSha": None,
                "message": "Request timeout",
                "githubRateLimit": None
            }
        except requests.exceptions.RequestException as e:
            logger.error(f"⚠️ Network error updating files: {e}")
            return {
                "success": False,
                "updatedFiles": 0,
                "failedFiles": len(files),
                "results": [{"name": f["name"], "success": False, "error": f"Network error: {str(e)}"} for f in files],
                "commitSha": None,
                "message": f"Network error: {str(e)}",
                "githubRateLimit": None
            }
        except Exception as e:
            logger.error(f"❌ Error updating files: {e}")
            return {
                "success": False,
                "updatedFiles": 0,
                "failedFiles": len(files),
                "results": [{"name": f["name"], "success": False, "error": str(e)} for f in files],
                "commitSha": None,
                "message": str(e),
                "githubRateLimit": None
            }
