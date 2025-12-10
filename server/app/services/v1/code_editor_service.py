"""
Code Editor Service for file operations
"""
import logging
import base64
import requests
import json
from typing import Dict, Optional, List
from pathlib import Path
from datetime import datetime
from app.core.constants import FILE_CONTENT_SIZE_LIMIT
from app.services.v1.github_service import GitHubService
from app.utils.model_manager import ModelManager
from app.prompts.v1.code_editor_validation_prompt import get_code_validation_prompt
from app.prompts.v1.code_editor_autofix_prompt import get_auto_fix_prompt
from app.services.v1.ai_log_service import log_ai_api_call
from app.utils.secret_stripper import SecretStripper
from app.utils.patch_normalizer import PatchNormalizer
from sqlalchemy.orm import Session
import time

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
        
        def _error_response(message: str, cleanup: bool = False) -> Dict:
            """Helper to generate error response and cleanup if needed"""
            if cleanup and validation_branch:
                self._delete_branch(owner, repo_name, validation_branch)
            return {
                "success": False,
                "issues": [],
                "totalIssues": 0,
                "errors": 0,
                "warnings": 0,
                "validationBranch": None,
                "message": message
            }
        
        try:
            repo_name = self.github_service._get_repo_name(project_uid)
            owner = self.github_service._get_repo_owner()
            timestamp = int(time.time())
            validation_branch = f"validation-{timestamp}"
            
            logger.info(f"🔍 Starting validation for {len(files)} files in {owner}/{repo_name}")
            
            # Step 1: Get base branch SHA
            base_branch = "development"
            ref_response = requests.get(
                f"{self.github_service.base_url}/repos/{owner}/{repo_name}/git/ref/heads/{base_branch}",
                headers=self.github_service.headers,
                timeout=10
            )
            if ref_response.status_code != 200:
                return _error_response(f"Base branch '{base_branch}' not found")
            
            # Step 2: Create validation branch
            create_ref_response = requests.post(
                f"{self.github_service.base_url}/repos/{owner}/{repo_name}/git/refs",
                headers=self.github_service.headers,
                json={"ref": f"refs/heads/{validation_branch}", "sha": ref_response.json()["object"]["sha"]},
                timeout=10
            )
            if create_ref_response.status_code != 201:
                logger.error(f"Failed to create validation branch: {create_ref_response.text}")
                return _error_response("Failed to create validation branch")
            
            logger.info(f"✅ Created validation branch: {validation_branch}")
            
            # Step 3: Commit files to validation branch
            commit_result = self._commit_to_branch(owner, repo_name, validation_branch, files, f"Validation commit - {timestamp}")
            if not commit_result["success"]:
                return _error_response(f"Failed to commit files: {commit_result.get('message', 'Unknown error')}", cleanup=True)
            
            # Step 4: Fetch all repository files
            logger.info(f"📥 Fetching all repository files from validation branch")
            all_repo_files = self._fetch_all_files_from_branch(owner, repo_name, validation_branch)
            if not all_repo_files:
                return _error_response("Failed to fetch repository files", cleanup=True)
            
            logger.info(f"✅ Fetched {len(all_repo_files)} files from repository")
            
            # Step 5: Run AI validation
            validation_prompt = get_code_validation_prompt(changed_files=files, repository_files=all_repo_files)
            logger.info(f"🤖 Sending validation request with {len(files)} changed files and {len(all_repo_files)} context files")
            
            ai_response, metadata = ModelManager().query_model_question(validation_prompt, model_type="claude")
            
            # Log AI API call
            if db and user_id:
                try:
                    log_ai_api_call(
                        db=db, user_id=user_id, project_uid=project_uid,
                        ai_provider=metadata.get("provider", "openai"),
                        model=metadata.get("model_name", "gpt-4"),
                        prompt_type="code_validation",
                        execution_seconds=metadata.get("execution_time", 0.0),
                        input_tokens=metadata.get("input_tokens"),
                        output_tokens=metadata.get("output_tokens")
                    )
                except Exception as log_error:
                    logger.error(f"Failed to log AI API call: {log_error}")
            
            # Parse and count issues
            issues = self._parse_validation_response(ai_response)
            errors = sum(1 for issue in issues if issue.get("severity") == "error")
            warnings = sum(1 for issue in issues if issue.get("severity") == "warning")
            
            logger.info(f"📊 Validation complete: {len(issues)} issues ({errors} errors, {warnings} warnings)")
            
            # Step 6: Cleanup branch if no issues
            if len(issues) == 0:
                self._delete_branch(owner, repo_name, validation_branch)
                logger.info(f"🗑️ No issues found - cleaned up validation branch: {validation_branch}")
                validation_branch = None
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
                
        except Exception as e:
            logger.error(f"Validation error: {e}")
            return _error_response(str(e), cleanup=True)
    
    def _commit_to_branch(self, owner: str, repo_name: str, branch: str, files: list, commit_message: str) -> Dict:
        """Helper method to commit files to a specific branch"""
        try:
            base_url = f"{self.github_service.base_url}/repos/{owner}/{repo_name}"
            headers = self.github_service.headers
            
            # Get current branch SHA and tree SHA
            ref_response = requests.get(f"{base_url}/git/ref/heads/{branch}", headers=headers, timeout=10)
            if ref_response.status_code != 200:
                return {"success": False, "message": "Branch not found"}
            
            current_commit_sha = ref_response.json()["object"]["sha"]
            commit_response = requests.get(f"{base_url}/git/commits/{current_commit_sha}", headers=headers, timeout=10)
            if commit_response.status_code != 200:
                return {"success": False, "message": "Failed to get current commit"}
            
            base_tree_sha = commit_response.json()["tree"]["sha"]
            
            # Create blobs and collect tree items
            tree_items = [
                {"path": f["name"], "mode": "100644", "type": "blob", "sha": blob_resp.json()["sha"]}
                for f in files
                if (blob_resp := requests.post(f"{base_url}/git/blobs", headers=headers, json={"content": f["value"], "encoding": "utf-8"}, timeout=10)).status_code == 201
            ]
            
            if not tree_items:
                return {"success": False, "message": "No files processed"}
            
            # Create tree, commit, and update branch
            tree_resp = requests.post(f"{base_url}/git/trees", headers=headers, json={"base_tree": base_tree_sha, "tree": tree_items}, timeout=10)
            if tree_resp.status_code != 201:
                return {"success": False, "message": "Failed to create tree"}
            
            commit_resp = requests.post(f"{base_url}/git/commits", headers=headers, json={"message": commit_message, "tree": tree_resp.json()["sha"], "parents": [current_commit_sha]}, timeout=10)
            if commit_resp.status_code != 201:
                return {"success": False, "message": "Failed to create commit"}
            
            new_commit_sha = commit_resp.json()["sha"]
            update_resp = requests.patch(f"{base_url}/git/refs/heads/{branch}", headers=headers, json={"sha": new_commit_sha, "force": False}, timeout=10)
            
            if update_resp.status_code != 200:
                logger.error(f"Failed to update branch ref: {update_resp.status_code} - {update_resp.text}")
                return {"success": False, "message": "Failed to update branch reference"}
            
            logger.info(f"✅ Successfully pushed commit {new_commit_sha[:8]} to branch {branch}")
            return {"success": True, "commitSha": new_commit_sha}
            
        except Exception as e:
            logger.error(f"Error committing to branch: {e}")
            return {"success": False, "message": str(e)}
    
    def _delete_branch(self, owner: str, repo_name: str, branch: str) -> bool:
        """Helper method to delete a branch"""
        try:
            return requests.delete(
                f"{self.github_service.base_url}/repos/{owner}/{repo_name}/git/refs/heads/{branch}",
                headers=self.github_service.headers,
                timeout=10
            ).status_code == 204
        except Exception as e:
            logger.error(f"Error deleting branch: {e}")
            return False
    
    def _fetch_all_files_from_branch(self, owner: str, repo_name: str, branch: str) -> list:
        """
        Helper method to fetch all code files from a specific branch.
        Returns list of dicts with 'name' and 'value' keys.
        """
        try:
            # Get repository tree
            tree_response = requests.get(
                f"{self.github_service.base_url}/repos/{owner}/{repo_name}/git/trees/{branch}?recursive=1",
                headers=self.github_service.headers,
                timeout=30
            )
            
            if tree_response.status_code != 200:
                logger.error(f"Failed to fetch repository tree: {tree_response.status_code}")
                return []
            
            file_items = [item for item in tree_response.json().get("tree", []) if item["type"] == "blob"]
            logger.info(f"Found {len(file_items)} files in repository")
            
            # Code file extensions
            code_extensions = {'.js', '.jsx', '.ts', '.tsx', '.py', '.java', '.cpp', '.c', '.h', 
                             '.css', '.html', '.json', '.yaml', '.yml', '.xml', '.md', '.sh',
                             '.go', '.rs', '.rb', '.php', '.swift', '.kt', '.sql', '.vue'}
            
            all_files = []
            for item in file_items:
                file_path, file_size = item["path"], item.get("size", 0)
                
                # Skip if ignored, too large, or wrong extension
                if (self._should_ignore_file(file_path) or 
                    file_size > 100 * 1024 or 
                    Path(file_path).suffix.lower() not in code_extensions):
                    continue
                
                # Fetch and add file content
                if content := self._fetch_file_content(owner, repo_name, file_path, branch):
                    all_files.append({"name": file_path, "value": content})
                
                # Limit to 50 files
                if len(all_files) >= 50:
                    logger.warning("Reached file limit (50), stopping fetch")
                    break
            
            return all_files
            
        except Exception as e:
            logger.error(f"Error fetching all files from branch: {e}")
            return []
    
    def _should_ignore_file(self, file_path: str) -> bool:
        """Check if file should be ignored during validation"""
        # Check against service ignored files and directories
        if (Path(file_path).name in self.github_service.IGNORED_FILES or
            any(file_path.startswith(prefix) for prefix in self.github_service.IGNORED_DIR_PREFIXES)):
            return True
        
        # Additional validation-specific ignore patterns
        ignore_patterns = [
            'node_modules/', 'dist/', 'build/', '.next/', '__pycache__/',
            'venv/', 'env/', '.venv/', 'coverage/', '.git/',
            'package-lock.json', 'yarn.lock', 'poetry.lock', '.env'
        ]
        
        return any(
            file_path.startswith(p) if p.endswith('/') else file_path.endswith(p)
            for p in ignore_patterns
        )
    
    def _fetch_file_content(self, owner: str, repo_name: str, file_path: str, branch: str) -> Optional[str]:
        """Helper method to fetch content of a single file"""
        try:
            response = requests.get(
                f"{self.github_service.base_url}/repos/{owner}/{repo_name}/contents/{file_path}?ref={branch}",
                headers=self.github_service.headers,
                timeout=10
            )
            
            if response.status_code != 200:
                return None
            
            content_data = response.json()
            if content_data.get("encoding") == "base64":
                try:
                    return base64.b64decode(content_data["content"]).decode('utf-8')
                except (UnicodeDecodeError, Exception):
                    return None
            
            return None
        except Exception:
            return None
    
    def _parse_validation_response(self, ai_response: str) -> list:
        """Parse AI validation response into structured issues"""
        try:
            # Remove markdown code blocks
            response = ai_response.strip()
            for marker in ["```json", "```"]:
                if response.startswith(marker):
                    response = response[len(marker):]
                    break
            response = response.rstrip("`").strip()
            
            if not response:
                logger.info("AI returned empty response - no issues found")
                return []
            
            # Extract JSON array from response
            start_idx, end_idx = response.find('['), response.rfind(']')
            if start_idx != -1 and end_idx != -1:
                response = response[start_idx:end_idx + 1]
            
            # Parse and validate JSON
            issues = json.loads(response)
            if not isinstance(issues, list) or len(issues) == 0:
                logger.info("AI validation found no issues")
                return []
            
            # Filter and validate required fields
            required_fields = ["filePath", "line", "message", "severity"]
            return [
                {
                    "filePath": issue["filePath"],
                    "line": issue["line"],
                    "message": issue["message"],
                    "suggestedFix": issue.get("suggestedFix"),
                    "severity": issue["severity"]
                }
                for issue in issues
                if all(k in issue for k in required_fields)
            ]
            
        except json.JSONDecodeError as e:
            logger.error(f"Failed to parse AI response as JSON: {e}")
            logger.error(f"AI response (first 500 chars): {ai_response[:500]}")
            return []
        except Exception as e:
            logger.error(f"Error parsing validation response: {e}")
            return []
    
    def auto_fix_issues(
        self,
        project_uid: str,
        validation_issues: List[Dict],
        validation_branch: str,
        db: Optional[Session] = None,
        user_id: Optional[int] = None,
        max_attempts: int = 3
    ) -> Dict:
        """
        Auto-fix validation issues with up to 3 attempts
        
        Args:
            project_uid: Project unique identifier
            validation_issues: List of validation issues from validate_files
            validation_branch: Branch name from validation that contains the code with issues
            db: Database session for AI logging
            user_id: User ID for AI logging
            max_attempts: Maximum number of fix attempts (default: 3)
            
        Returns:
            Dict with success status, attempts, and final result
        """
        logger.info(f"Starting auto-fix for project {project_uid} with {len(validation_issues)} issues on branch {validation_branch}")
        
        attempts = []
        secret_stripper = SecretStripper()
        patch_normalizer = PatchNormalizer()
        
        # Get GitHub repo details
        try:
            repo_name = self.github_service._get_repo_name(project_uid)
            owner = self.github_service._get_repo_owner()
        except Exception as e:
            logger.error(f"Failed to get GitHub repo details: {e}")
            return {
                "success": False,
                "attempts": [],
                "finalAttempt": 0,
                "fixApplied": False,
                "message": f"Failed to get GitHub repository details: {str(e)}",
                "secretsStripped": 0
            }
        
        # Step 1: Fetch all files from validation branch
        logger.info(f"Fetching files from validation branch: {validation_branch}")
        branch_files = self._fetch_all_files_from_branch(owner, repo_name, validation_branch)
        
        if not branch_files:
            logger.error("Failed to fetch files from validation branch")
            return {
                "success": False,
                "attempts": [],
                "finalAttempt": 0,
                "fixApplied": False,
                "message": "Failed to fetch files from validation branch",
                "secretsStripped": 0
            }
        
        logger.info(f"Fetched {len(branch_files)} files from validation branch")
        
        # Step 2: Strip secrets from files
        stripped_files = []
        total_secrets_stripped = 0
        
        for file_data in branch_files:
            file_name = file_data.get('name', '')
            file_content = file_data.get('value', '')
            
            stripped_content, secrets_count = secret_stripper.strip_secrets(file_content)
            total_secrets_stripped += secrets_count
            
            stripped_files.append({
                'name': file_name,
                'value': stripped_content
            })
        
        logger.info(f"Stripped {total_secrets_stripped} secrets from {len(branch_files)} files")
        
        # Abort if secret stripping failed
        if total_secrets_stripped > 0:
            # Validate all secrets were properly replaced
            for file_data in stripped_files:
                is_safe, violations = secret_stripper.validate_safe(file_data['value'])
                if not is_safe:
                    logger.error(f"Secret stripping validation failed: {violations}")
                    return {
                        "success": False,
                        "attempts": [],
                        "finalAttempt": 0,
                        "fixApplied": False,
                        "message": f"Secret stripping failed: {', '.join(violations)}. Manual intervention required.",
                        "secretsStripped": total_secrets_stripped
                    }
        
        # Step 3: Run fix attempts loop
        current_issues = validation_issues
        
        for attempt_num in range(1, max_attempts + 1):
            logger.info(f"Starting fix attempt {attempt_num}/{max_attempts}")
            
            attempt_result = {
                "attemptNumber": attempt_num,
                "success": False,
                "patches": [],
                "validationResult": None,
                "error": None,
                "timestamp": datetime.utcnow().isoformat()
            }
            
            try:
                # Generate fix prompt with current issues
                prompt = get_auto_fix_prompt(current_issues, stripped_files)
                
                # Call LLM
                start_time = time.time()
                llm_response, metadata = ModelManager().query_model_question(
                    prompt,
                    model_type="claude"
                )
                execution_time = time.time() - start_time
                
                # Log AI call if db available
                if db and user_id:
                    try:
                        log_ai_api_call(
                            db=db,
                            user_id=user_id,
                            project_uid=project_uid,
                            ai_provider=metadata.get("provider", "claude"),
                            model=metadata.get("model_name", "claude-3-sonnet"),
                            prompt_type="code_autofix",
                            execution_seconds=metadata.get("execution_time", execution_time),
                            input_tokens=metadata.get("input_tokens"),
                            output_tokens=metadata.get("output_tokens")
                        )
                    except Exception as e:
                        logger.warning(f"Failed to log AI API call: {e}")
                
                # Normalize LLM response into patches
                success, patches, error_msg = patch_normalizer.normalize_llm_response(llm_response)
                print(f"patches after normalization: {patches}")
                
                if not success:
                    attempt_result["error"] = f"Failed to parse LLM response: {error_msg}"
                    logger.warning(f"Attempt {attempt_num} failed: {error_msg}")
                    attempts.append(attempt_result)
                    continue
                
                # Validate patch safety
                is_safe, violations = patch_normalizer.validate_patch_safety(patches)
                
                if not is_safe:
                    attempt_result["error"] = f"Unsafe patches detected: {', '.join(violations)}"
                    attempt_result["patches"] = patches  # Store for audit
                    logger.warning(f"Attempt {attempt_num} unsafe: {violations}")
                    attempts.append(attempt_result)
                    continue
                
                # Store normalized patches
                attempt_result["patches"] = patches
                logger.info(f"Generated {len(patches)} valid patches")
                
                # Apply patches to original branch files (not stripped versions)
                modified_files = []
                patch_apply_success = True
                
                for file_data in branch_files:
                    file_name = file_data['name']
                    original_content = file_data['value']
                    
                    # Find patch for this file
                    file_patch = next((p for p in patches if p['filePath'] == file_name), None)
                    
                    if file_patch:
                        # Apply patch to original file content
                        success, modified_content, error = patch_normalizer.apply_patch_to_content(
                            original_content,
                            file_patch['patch']
                        )
                        
                        if not success:
                            logger.warning(f"Failed to apply patch to {file_name}: {error}")
                            patch_apply_success = False
                            break
                        
                        modified_files.append({
                            'name': file_name,
                            'value': modified_content
                        })
                    else:
                        # No patch for this file, keep original
                        modified_files.append(file_data)
                
                if not patch_apply_success:
                    attempt_result["error"] = "Failed to apply one or more patches"
                    attempts.append(attempt_result)
                    continue
                
                # Re-validate fixed files
                validation_result = self.validate_files(
                    project_uid=project_uid,
                    files=modified_files,
                    db=db,
                    user_id=user_id
                )
                
                attempt_result["validationResult"] = {
                    "totalIssues": validation_result.get("totalIssues", 0),
                    "errors": validation_result.get("errors", 0),
                    "warnings": validation_result.get("warnings", 0)
                }
                
                # Check if validation passed
                if validation_result.get("totalIssues", 0) == 0:
                    attempt_result["success"] = True
                    attempts.append(attempt_result)
                    logger.info(f"Attempt {attempt_num} succeeded! All issues resolved.")
                    
                    return {
                        "success": True,
                        "attempts": attempts,
                        "finalAttempt": attempt_num,
                        "fixApplied": True,
                        "message": f"Auto-fix succeeded on attempt {attempt_num}. All validation issues resolved.",
                        "secretsStripped": total_secrets_stripped,
                        "fixedFiles": modified_files
                    }
                else:
                    # Still have issues, update for next attempt
                    remaining_issues = validation_result.get("totalIssues", 0)
                    attempt_result["error"] = f"{remaining_issues} issues remain after fix"
                    logger.info(f"Attempt {attempt_num} reduced issues but {remaining_issues} remain")
                    attempts.append(attempt_result)
                    
                    # Update current issues for next attempt
                    if attempt_num < max_attempts and validation_result.get("issues"):
                        current_issues = validation_result["issues"]
            
            except Exception as e:
                attempt_result["error"] = f"Unexpected error: {str(e)}"
                logger.error(f"Attempt {attempt_num} exception: {e}", exc_info=True)
                attempts.append(attempt_result)
                continue
        
        # All attempts failed
        logger.warning(f"All {max_attempts} fix attempts failed")
        return {
            "success": False,
            "attempts": attempts,
            "finalAttempt": max_attempts,
            "fixApplied": False,
            "message": f"Auto-fix failed after {max_attempts} attempts. Manual intervention required.",
            "secretsStripped": total_secrets_stripped
        }
