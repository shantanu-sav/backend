"""
Code Editor Service for file operations
"""
import logging
import base64
import requests
import json
from typing import Dict, Optional
from pathlib import Path
from app.core.constants import FILE_CONTENT_SIZE_LIMIT
from app.services.v1.github_service import GitHubService
from app.utils.model_manager import ModelManager
from app.prompts.v1.code_editor_validation_prompt import get_code_validation_prompt
from app.services.v1.ai_log_service import log_ai_api_call
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


class CodeEditorService:
    """Service for code editor file operations"""
    
    def __init__(self):
        self.github_service = GitHubService()
    
    def get_project_files(
        self, 
        project_uid: str, 
        branch: str = "development",
        size_limit_bytes: int = FILE_CONTENT_SIZE_LIMIT
    ) -> Dict:
        """
        Get all project files from GitHub repository with complete metadata.
        
        Args:
            project_uid: Unique identifier of the project
            branch: Branch name to fetch from (default: development)
            size_limit_bytes: Maximum file size to fetch content (default: FILE_CONTENT_SIZE_LIMIT)
            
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
                "allSucceeded": False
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
                    "message": f"Branch '{branch}' not found"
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
                    "message": "Failed to get current commit"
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
                    "message": "All file updates failed"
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
                    "message": "Failed to create tree"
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
                    "message": "Failed to create commit"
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
                    "message": "Commit created but failed to update branch reference"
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
                "message": f"Successfully updated {updated_count} file(s) in commit {new_commit_sha[:8]}"
            }
            
        except requests.exceptions.Timeout:
            logger.error("⏱️ Timeout updating files")
            return {
                "success": False,
                "updatedFiles": 0,
                "failedFiles": len(files),
                "results": [{"name": f["name"], "success": False, "error": "Request timeout"} for f in files],
                "commitSha": None,
                "message": "Request timeout"
            }
        except requests.exceptions.RequestException as e:
            logger.error(f"⚠️ Network error updating files: {e}")
            return {
                "success": False,
                "updatedFiles": 0,
                "failedFiles": len(files),
                "results": [{"name": f["name"], "success": False, "error": f"Network error: {str(e)}"} for f in files],
                "commitSha": None,
                "message": f"Network error: {str(e)}"
            }
        except Exception as e:
            logger.error(f"❌ Error updating files: {e}")
            return {
                "success": False,
                "updatedFiles": 0,
                "failedFiles": len(files),
                "results": [{"name": f["name"], "success": False, "error": str(e)} for f in files],
                "commitSha": None,
                "message": str(e)
            }
    
    def validate_files(
        self,
        project_uid: str,
        files: list,
        db: Session = None,
        user_id: int = None
    ) -> Dict:
        """
        Validate code files using AI-assisted validation.
        Creates a temporary validation branch, commits changes, and analyzes them.
        
        Args:
            project_uid: Unique identifier of the project
            files: List of dicts with 'name' and 'value' keys
            db: Database session for logging (optional)
            user_id: User ID for logging (optional)
        
        Returns:
            Dict with validation results
        """
        validation_branch = None
        
        try:
            repo_name = self.github_service._get_repo_name(project_uid)
            owner = self.github_service._get_repo_owner()
            base_branch = "development"
            
            # Generate unique validation branch name
            import time
            timestamp = int(time.time())
            validation_branch = f"validation-{timestamp}"
            
            logger.info(f"🔍 Starting validation for {len(files)} files in {owner}/{repo_name}")
            
            # Step 1: Get development branch reference
            ref_url = f"{self.github_service.base_url}/repos/{owner}/{repo_name}/git/ref/heads/{base_branch}"
            ref_response = requests.get(ref_url, headers=self.github_service.headers, timeout=10)
            
            if ref_response.status_code != 200:
                return {
                    "success": False,
                    "issues": [],
                    "totalIssues": 0,
                    "errors": 0,
                    "warnings": 0,
                    "validationBranch": None,
                    "message": f"Base branch '{base_branch}' not found"
                }
            
            base_commit_sha = ref_response.json()["object"]["sha"]
            
            # Step 2: Create validation branch from development
            create_ref_url = f"{self.github_service.base_url}/repos/{owner}/{repo_name}/git/refs"
            create_ref_data = {
                "ref": f"refs/heads/{validation_branch}",
                "sha": base_commit_sha
            }
            create_ref_response = requests.post(
                create_ref_url,
                headers=self.github_service.headers,
                json=create_ref_data,
                timeout=10
            )
            
            if create_ref_response.status_code != 201:
                logger.error(f"Failed to create validation branch: {create_ref_response.text}")
                return {
                    "success": False,
                    "issues": [],
                    "totalIssues": 0,
                    "errors": 0,
                    "warnings": 0,
                    "validationBranch": None,
                    "message": "Failed to create validation branch"
                }
            
            logger.info(f"✅ Created validation branch: {validation_branch}")
            
            # Step 3: Commit files to validation branch
            commit_result = self._commit_to_branch(
                owner=owner,
                repo_name=repo_name,
                branch=validation_branch,
                files=files,
                commit_message=f"Validation commit - {timestamp}"
            )
            
            if not commit_result["success"]:
                # Clean up branch
                self._delete_branch(owner, repo_name, validation_branch)
                return {
                    "success": False,
                    "issues": [],
                    "totalIssues": 0,
                    "errors": 0,
                    "warnings": 0,
                    "validationBranch": None,
                    "message": f"Failed to commit files: {commit_result.get('message', 'Unknown error')}"
                }
            
            # Step 4: Fetch all repository files from validation branch
            logger.info(f"📥 Fetching all repository files from validation branch")
            all_repo_files = self._fetch_all_files_from_branch(
                owner=owner,
                repo_name=repo_name,
                branch=validation_branch
            )
            
            if not all_repo_files:
                # Clean up branch
                self._delete_branch(owner, repo_name, validation_branch)
                return {
                    "success": False,
                    "issues": [],
                    "totalIssues": 0,
                    "errors": 0,
                    "warnings": 0,
                    "validationBranch": None,
                    "message": "Failed to fetch repository files"
                }
                
            
            logger.info(f"✅ Fetched {len(all_repo_files)} files from repository")
            
            # Step 5: Run AI validation with changed files highlighted
            # Pass changed files separately so LLM focuses on them
            validation_prompt = get_code_validation_prompt(
                changed_files=files,  # Files user is changing (focus here)
                repository_files=all_repo_files  # Full repo context
            )
            logger.info(f"🤖 Sending validation request with {len(files)} changed files and {len(all_repo_files)} context files")
            
            model_manager = ModelManager()
            try:
                ai_response, metadata = model_manager.query_model_question(
                    validation_prompt,
                    model_type="claude"
                )
                # Log the validation AI API call
                if db and user_id:
                    try:
                        log_ai_api_call(
                            db=db,
                            user_id=user_id,
                            ai_provider=metadata.get("provider", "openai"),
                            model=metadata.get("model_name", "gpt-4"),
                            prompt_type="code_validation",
                            execution_seconds=metadata.get("execution_time", 0.0),
                            input_tokens=metadata.get("input_tokens"),
                            output_tokens=metadata.get("output_tokens"),
                            project_uid=project_uid
                        )
                    except Exception as log_error:
                        logger.error(f"Failed to log AI API call: {log_error}")
                
                # Parse AI response (should be JSON array)
                issues = self._parse_validation_response(ai_response)
                
                # Count errors and warnings
                errors = sum(1 for issue in issues if issue.get("severity") == "error")
                warnings = sum(1 for issue in issues if issue.get("severity") == "warning")
                
                logger.info(f"📊 Validation complete: {len(issues)} issues ({errors} errors, {warnings} warnings)")
                
                # Step 6: Clean up validation branch only if no issues found
                if len(issues) == 0:
                    self._delete_branch(owner, repo_name, validation_branch)
                    logger.info(f"🗑️ No issues found - cleaned up validation branch: {validation_branch}")
                    validation_branch = None  # Set to None since branch is deleted
                else:
                    logger.info(f"⚠️ Issues found - keeping validation branch for review: {validation_branch}")
                
                return {
                    "success": True,
                    "issues": issues,
                    "totalIssues": len(issues),
                    "errors": errors,
                    "warnings": warnings,
                    "validationBranch": validation_branch,
                    "message": f"Validation complete: {len(issues)} issue(s) found" if issues else "No issues found"
                }
                
            except Exception as ai_error:
                logger.error(f"AI validation error: {ai_error}")
                # Clean up branch
                self._delete_branch(owner, repo_name, validation_branch)
                return {
                    "success": False,
                    "issues": [],
                    "totalIssues": 0,
                    "errors": 0,
                    "warnings": 0,
                    "validationBranch": None,
                    "message": f"AI validation failed: {str(ai_error)}"
                }
        
        except Exception as e:
            logger.error(f"Validation error: {e}")
            # Clean up branch if it was created
            if validation_branch:
                try:
                    repo_name = self.github_service._get_repo_name(project_uid)
                    owner = self.github_service._get_repo_owner()
                    self._delete_branch(owner, repo_name, validation_branch)
                except Exception as cleanup_error:
                    logger.error(f"Failed to cleanup validation branch: {cleanup_error}")
            
            return {
                "success": False,
                "issues": [],
                "totalIssues": 0,
                "errors": 0,
                "warnings": 0,
                "validationBranch": None,
                "message": str(e)
            }
    
    def _commit_to_branch(self, owner: str, repo_name: str, branch: str, files: list, commit_message: str) -> Dict:
        """Helper method to commit files to a specific branch"""
        try:
            # Get branch reference
            ref_url = f"{self.github_service.base_url}/repos/{owner}/{repo_name}/git/ref/heads/{branch}"
            ref_response = requests.get(ref_url, headers=self.github_service.headers, timeout=10)
            
            if ref_response.status_code != 200:
                return {"success": False, "message": "Branch not found"}
            
            current_commit_sha = ref_response.json()["object"]["sha"]
            
            # Get current commit to get tree SHA
            commit_url = f"{self.github_service.base_url}/repos/{owner}/{repo_name}/git/commits/{current_commit_sha}"
            commit_response = requests.get(commit_url, headers=self.github_service.headers, timeout=10)
            
            if commit_response.status_code != 200:
                return {"success": False, "message": "Failed to get current commit"}
            
            base_tree_sha = commit_response.json()["tree"]["sha"]
            
            # Create blobs and tree items
            tree_items = []
            for file_data in files:
                blob_url = f"{self.github_service.base_url}/repos/{owner}/{repo_name}/git/blobs"
                blob_data = {"content": file_data["value"], "encoding": "utf-8"}
                blob_response = requests.post(blob_url, headers=self.github_service.headers, json=blob_data, timeout=10)
                
                if blob_response.status_code == 201:
                    blob_sha = blob_response.json()["sha"]
                    tree_items.append({
                        "path": file_data["name"],
                        "mode": "100644",
                        "type": "blob",
                        "sha": blob_sha
                    })
            
            if not tree_items:
                return {"success": False, "message": "No files processed"}
            
            # Create tree
            tree_url = f"{self.github_service.base_url}/repos/{owner}/{repo_name}/git/trees"
            tree_data = {"base_tree": base_tree_sha, "tree": tree_items}
            tree_response = requests.post(tree_url, headers=self.github_service.headers, json=tree_data, timeout=10)
            
            if tree_response.status_code != 201:
                return {"success": False, "message": "Failed to create tree"}
            
            new_tree_sha = tree_response.json()["sha"]
            
            # Create commit
            new_commit_url = f"{self.github_service.base_url}/repos/{owner}/{repo_name}/git/commits"
            new_commit_data = {"message": commit_message, "tree": new_tree_sha, "parents": [current_commit_sha]}
            new_commit_response = requests.post(new_commit_url, headers=self.github_service.headers, json=new_commit_data, timeout=10)
            
            if new_commit_response.status_code != 201:
                return {"success": False, "message": "Failed to create commit"}
            
            new_commit_sha = new_commit_response.json()["sha"]
            
            # Update branch reference (this pushes to remote)
            update_ref_url = f"{self.github_service.base_url}/repos/{owner}/{repo_name}/git/refs/heads/{branch}"
            update_ref_data = {"sha": new_commit_sha, "force": False}
            update_ref_response = requests.patch(update_ref_url, headers=self.github_service.headers, json=update_ref_data, timeout=10)
            
            if update_ref_response.status_code != 200:
                logger.error(f"Failed to update branch ref: {update_ref_response.status_code}")
                logger.error(f"Response: {update_ref_response.text}")
                return {"success": False, "message": "Failed to update branch reference"}
            
            logger.info(f"✅ Successfully pushed commit {new_commit_sha[:8]} to branch {branch}")
            
            return {"success": True, "commitSha": new_commit_sha}
            
        except Exception as e:
            logger.error(f"Error committing to branch: {e}")
            return {"success": False, "message": str(e)}
    
    def _delete_branch(self, owner: str, repo_name: str, branch: str) -> bool:
        """Helper method to delete a branch"""
        try:
            delete_url = f"{self.github_service.base_url}/repos/{owner}/{repo_name}/git/refs/heads/{branch}"
            delete_response = requests.delete(delete_url, headers=self.github_service.headers, timeout=10)
            return delete_response.status_code == 204
        except Exception as e:
            logger.error(f"Error deleting branch: {e}")
            return False
    
    def _fetch_all_files_from_branch(self, owner: str, repo_name: str, branch: str) -> list:
        """
        Helper method to fetch all code files from a specific branch.
        Returns list of dicts with 'name' and 'value' keys.
        """
        try:
            all_files = []
            
            # Get repository tree
            tree_url = f"{self.github_service.base_url}/repos/{owner}/{repo_name}/git/trees/{branch}?recursive=1"
            tree_response = requests.get(tree_url, headers=self.github_service.headers, timeout=30)
            
            if tree_response.status_code != 200:
                logger.error(f"Failed to fetch repository tree: {tree_response.status_code}")
                return []
            
            tree_data = tree_response.json()
            file_items = [item for item in tree_data.get("tree", []) if item["type"] == "blob"]
            
            logger.info(f"Found {len(file_items)} files in repository")
            
            # Filter out ignored files and large files
            code_extensions = {'.js', '.jsx', '.ts', '.tsx', '.py', '.java', '.cpp', '.c', '.h', 
                             '.css', '.html', '.json', '.yaml', '.yml', '.xml', '.md', '.sh',
                             '.go', '.rs', '.rb', '.php', '.swift', '.kt', '.sql', '.vue'}
            
            for item in file_items:
                file_path = item["path"]
                file_size = item.get("size", 0)
                
                # Skip ignored files/directories
                if self._should_ignore_file(file_path):
                    continue
                
                # Skip files larger than 100KB
                if file_size > 100 * 1024:
                    logger.debug(f"Skipping large file: {file_path} ({file_size} bytes)")
                    continue
                
                # Skip non-code files
                file_ext = Path(file_path).suffix.lower()
                if file_ext not in code_extensions:
                    continue
                
                # Fetch file content
                content = self._fetch_file_content(owner, repo_name, file_path, branch)
                if content:
                    all_files.append({
                        "name": file_path,
                        "value": content
                    })
                
                # Limit to prevent overwhelming the LLM (max 50 files)
                if len(all_files) >= 50:
                    logger.warning(f"Reached file limit (50), stopping fetch")
                    break
            
            return all_files
            
        except Exception as e:
            logger.error(f"Error fetching all files from branch: {e}")
            return []
    
    def _should_ignore_file(self, file_path: str) -> bool:
        """Check if file should be ignored during validation"""
        # Check against ignored files
        file_name = Path(file_path).name
        if file_name in self.github_service.IGNORED_FILES:
            return True
        
        # Check against ignored directory prefixes
        for prefix in self.github_service.IGNORED_DIR_PREFIXES:
            if file_path.startswith(prefix):
                return True
        
        # Additional validation-specific ignores
        ignore_patterns = [
            'node_modules/', 'dist/', 'build/', '.next/', '__pycache__/',
            'venv/', 'env/', '.venv/', 'coverage/', '.git/',
            'package-lock.json', 'yarn.lock', 'poetry.lock', '.env'
        ]
        
        for pattern in ignore_patterns:
            if pattern.endswith('/') and file_path.startswith(pattern):
                return True
            elif file_path.endswith(pattern):
                return True
        
        return False
    
    def _fetch_file_content(self, owner: str, repo_name: str, file_path: str, branch: str) -> Optional[str]:
        """Helper method to fetch content of a single file"""
        try:
            content_url = f"{self.github_service.base_url}/repos/{owner}/{repo_name}/contents/{file_path}?ref={branch}"
            content_response = requests.get(content_url, headers=self.github_service.headers, timeout=10)
            
            if content_response.status_code != 200:
                logger.debug(f"Failed to fetch {file_path}: {content_response.status_code}")
                return None
            
            content_data = content_response.json()
            
            # Decode base64 content
            if content_data.get("encoding") == "base64":
                try:
                    file_content = base64.b64decode(content_data["content"]).decode('utf-8')
                    return file_content
                except (UnicodeDecodeError, Exception) as e:
                    logger.debug(f"Failed to decode {file_path}: {e}")
                    return None
            
            return None
            
        except Exception as e:
            logger.debug(f"Error fetching {file_path}: {e}")
            return None
    
    def _parse_validation_response(self, ai_response: str) -> list:
        """Parse AI validation response into structured issues"""
        try:
            # Remove markdown code blocks if present
            ai_response = ai_response.strip()
            
            # Handle multiple markdown formats
            if ai_response.startswith("```json"):
                ai_response = ai_response[7:]  # Remove ```json
            elif ai_response.startswith("```"):
                ai_response = ai_response[3:]  # Remove ```
            
            if ai_response.endswith("```"):
                ai_response = ai_response[:-3]  # Remove closing ```
            
            ai_response = ai_response.strip()
            
            # If response is empty or just whitespace, return empty list
            if not ai_response:
                logger.info("AI returned empty response - no issues found")
                return []
            
            # Try to find JSON array in the response
            # Sometimes AI adds explanatory text before/after the JSON
            start_idx = ai_response.find('[')
            end_idx = ai_response.rfind(']')
            
            if start_idx != -1 and end_idx != -1:
                ai_response = ai_response[start_idx:end_idx + 1]
            
            # Parse JSON
            issues = json.loads(ai_response)
            
            # Validate structure
            if not isinstance(issues, list):
                logger.warning("AI response is not a list, returning empty issues")
                return []
            
            # If empty array, no issues found
            if len(issues) == 0:
                logger.info("AI validation found no issues")
                return []
            
            # Ensure all required fields are present
            validated_issues = []
            for issue in issues:
                if all(k in issue for k in ["filePath", "line", "message", "severity"]):
                    validated_issues.append({
                        "filePath": issue["filePath"],
                        "line": issue["line"],
                        "message": issue["message"],
                        "suggestedFix": issue.get("suggestedFix"),
                        "severity": issue["severity"]
                    })
                else:
                    logger.warning(f"Skipping malformed issue: {issue}")
            
            return validated_issues
            
        except json.JSONDecodeError as e:
            logger.error(f"Failed to parse AI response as JSON: {e}")
            logger.error(f"AI response (first 500 chars): {ai_response[:500]}")
            return []
        except Exception as e:
            logger.error(f"Error parsing validation response: {e}")
            logger.error(f"AI response (first 500 chars): {ai_response[:500] if ai_response else 'None'}")
            return []
