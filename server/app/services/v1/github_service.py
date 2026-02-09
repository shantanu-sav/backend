import asyncio
import logging
import requests
import base64
import re
from typing import Dict, List, Optional, Callable, Any
from pathlib import Path
from datetime import datetime
from app.core.config import settings
from app.core.constants import GITHUB_API_BASE_URL, FILE_CONTENT_SIZE_LIMIT

from git import Repo, GitCommandError, InvalidGitRepositoryError

logger = logging.getLogger(__name__)

class GitHubService:
    """
    GitHub API service for repository management with non-blocking operations
    """
    
    # Files to ignore when fetching project files
    IGNORED_FILES = {
        'inspector.js',
        '.gitignore',
        '.DS_Store',
    }
    
    # Directory prefixes to ignore
    IGNORED_DIR_PREFIXES = {
        '.git/',
        'node_modules/',
    }
    
    def __init__(self):
        self.base_url = GITHUB_API_BASE_URL
        self.username = settings.github_username
        self.token = settings.repo_token
        self.org = getattr(settings, 'github_org', None)  # Optional org setting
        self.repo_prefix = settings.github_repo_prefix
        
        # Headers for GitHub API
        self.headers = {
            "Accept": "application/vnd.github.v3+json",
            "User-Agent": "VibeBuilder/1.0"
        }
        
        if self.token:
            self.headers["Authorization"] = f"token {self.token}"
    
    async def _call_github_api_with_retry(
        self, 
        api_call: Callable, 
        max_retries: int = 3
    ) -> Any:
        """
        Execute GitHub API call with retry logic and exponential backoff
        
        Args:
            api_call: Async callable that performs the API operation
            max_retries: Maximum number of retry attempts (default: 3)
            
        Returns:
            Result from the API call
            
        Raises:
            Exception: If all retries fail
            
        Note:
            Individual API methods have timeout=10 hardcoded in their requests calls
        """
        last_exception = None
        
        for attempt in range(max_retries):
            try:
                # Execute the API call
                result = await api_call()
                
                # Log successful retry if not first attempt
                if attempt > 0:
                    logger.info(f"✅ API call succeeded on attempt {attempt + 1}/{max_retries}")
                
                return result
                
            except requests.exceptions.Timeout as e:
                last_exception = e
                logger.warning(f"⏱️ API call timeout on attempt {attempt + 1}/{max_retries}: {e}")
                
            except requests.exceptions.ConnectionError as e:
                last_exception = e
                logger.warning(f"🔌 Connection error on attempt {attempt + 1}/{max_retries}: {e}")
                
            except requests.exceptions.HTTPError as e:
                last_exception = e
                # Don't retry on client errors (4xx), only server errors (5xx)
                if hasattr(e.response, 'status_code') and 400 <= e.response.status_code < 500:
                    logger.error(f"❌ Client error (won't retry): {e}")
                    raise
                logger.warning(f"🌐 HTTP error on attempt {attempt + 1}/{max_retries}: {e}")
                
            except requests.exceptions.RequestException as e:
                last_exception = e
                logger.warning(f"⚠️ Request error on attempt {attempt + 1}/{max_retries}: {e}")
                
            except Exception as e:
                last_exception = e
                logger.error(f"❌ Unexpected error on attempt {attempt + 1}/{max_retries}: {e}")
                # Don't retry on unexpected errors
                raise
            
            # Don't sleep after the last failed attempt
            if attempt < max_retries - 1:
                wait_time = 2 ** attempt  # Exponential backoff: 1s, 2s, 4s
                logger.info(f"⏳ Waiting {wait_time}s before retry...")
                await asyncio.sleep(wait_time)
        
        # All retries failed
        logger.error(f"❌ All {max_retries} attempts failed. Last error: {last_exception}")
        raise last_exception
    
    def _get_repo_name(self, project_uid: str) -> str:
        """Generate repository name from project UID"""
        return f"{self.repo_prefix}{project_uid}"
    
    def _get_repo_owner(self) -> str:
        """Get repository owner (org or username)"""
        return self.org if self.org else self.username
    
    async def create_repository_async(self, project_uid: str, description: str = None) -> Dict:
        """Create GitHub repository with retry logic (non-blocking)"""
        try:
            if not self.token:
                return {"success": False, "error": "GitHub token not configured"}
            
            repo_name = self._get_repo_name(project_uid)
            owner = self._get_repo_owner()
            
            logger.info(f"🔧 Creating GitHub repository: {owner}/{repo_name}")
            
            # Wrap the sync call in an async function for retry logic
            async def api_call():
                return await asyncio.to_thread(
                    self._create_repository_sync, 
                    repo_name, 
                    description or f"VibeBuilder project: {project_uid}"
                )
            
            result = await self._call_github_api_with_retry(api_call, max_retries=3)
            
            if result['success']:
                logger.info(f"✅ GitHub repository created: {result['repo_url']}")
            else:
                logger.error(f"❌ GitHub repository creation failed: {result.get('error')}")
            
            return result
            
        except Exception as e:
            logger.error(f"❌ GitHub create repo error for {project_uid}: {e}")
            return {"success": False, "error": str(e)}
    
    def _create_repository_sync(self, repo_name: str, description: str) -> Dict:
        """Synchronous GitHub repository creation with timeout"""
        try:
            # Check if repository already exists (with timeout)
            check_url = f"{self.base_url}/repos/{self._get_repo_owner()}/{repo_name}"
            check_response = requests.get(check_url, headers=self.headers, timeout=10)
            
            if check_response.status_code == 200:
                repo_data = check_response.json()
                return {
                    "success": True,
                    "message": "Repository already exists",
                    "repo_url": repo_data["html_url"],
                    "clone_url": repo_data["clone_url"],
                    "ssh_url": repo_data["ssh_url"],
                    "exists": True
                }
            
            # Create new repository (with timeout)
            create_data = {
                "name": repo_name,
                "description": description,
                "private": True,
                "auto_init": False,
                "gitignore_template": None,
                "license_template": None
            }
            
            if self.org:
                create_url = f"{self.base_url}/orgs/{self.org}/repos"
            else:
                create_url = f"{self.base_url}/user/repos"
            
            response = requests.post(create_url, headers=self.headers, json=create_data, timeout=10)
            
            if response.status_code == 201:
                repo_data = response.json()
                return {
                    "success": True,
                    "message": "Repository created successfully",
                    "repo_url": repo_data["html_url"],
                    "clone_url": repo_data["clone_url"],
                    "ssh_url": repo_data["ssh_url"],
                    "exists": False
                }
            else:
                error_msg = response.json().get("message", "Unknown error")
                return {"success": False, "error": f"GitHub API error: {error_msg}"}
                
        except Exception as e:
            return {"success": False, "error": str(e)}
    
    async def add_remote_and_push_async(self, project_uid: str, project_path: Path) -> Dict:
        """Add GitHub remote and push with retry logic (non-blocking)"""
        try:
            repo_name = self._get_repo_name(project_uid)
            owner = self._get_repo_owner()
            
            logger.info(f"🔄 Adding remote and pushing to GitHub: {owner}/{repo_name}")
            
            # Wrap in retry logic
            async def api_call():
                return await asyncio.to_thread(
                    self._add_remote_and_push_sync,
                    project_path,
                    owner,
                    repo_name
                )
            
            result = await self._call_github_api_with_retry(api_call, max_retries=3)
            
            if result['success']:
                logger.info(f"✅ Successfully pushed to GitHub: {result['repo_url']}")
            else:
                logger.error(f"❌ GitHub push failed: {result.get('error')}")
            
            return result
            
        except Exception as e:
            logger.error(f"❌ GitHub push error for {project_uid}: {e}")
            return {"success": False, "error": str(e)}
    
    def _add_remote_and_push_sync(self, project_path: Path, owner: str, repo_name: str) -> Dict:
        """Synchronous GitHub remote add and push"""
        try:
            
            repo = Repo(project_path)
            
            # Construct remote URL with token authentication
            if self.token:
                remote_url = f"https://{self.username}:{self.token}@github.com/{owner}/{repo_name}.git"
            else:
                remote_url = f"https://github.com/{owner}/{repo_name}.git"
            
            # Check if remote already exists
            try:
                origin = repo.remote('origin')
                # Update remote URL if different
                if origin.url != remote_url:
                    origin.set_url(remote_url)
                    logger.info(f"📝 Updated remote URL for {repo_name}")
            except:
                # Add new remote
                origin = repo.create_remote('origin', remote_url)
                logger.info(f"📝 Added remote origin for {repo_name}")
            
            # Create and push branches
            try:
                branches_pushed = []
                current_branch = repo.active_branch.name
                
                # Check if main branch exists on remote (to detect first push)
                is_first_push = False
                try:
                    origin.fetch()
                    remote_branches = [ref.name for ref in origin.refs]
                    is_first_push = 'origin/main' not in remote_branches
                except Exception:
                    # If fetch fails, assume it's first push
                    is_first_push = True
                
                # Ensure main branch exists locally
                if 'main' not in [head.name for head in repo.heads]:
                    # Create main branch from current HEAD
                    main_branch = repo.create_head('main')
                    logger.info(f"📝 Created main branch for {repo_name}")
                
                # Ensure development branch exists  
                if 'development' not in [head.name for head in repo.heads]:
                    # Create development branch from current HEAD
                    dev_branch = repo.create_head('development')
                    logger.info(f"📝 Created development branch for {repo_name}")
                
                # Commit any uncommitted/untracked files before pushing
                if repo.is_dirty() or repo.untracked_files:
                    repo.git.add(A=True)  # Add all files
                    repo.index.commit(f"Auto-commit before GitHub push - {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
                    logger.info(f"✅ Committed local changes")
                
                # Push main branch only on first push
                if is_first_push:
                    origin.push(refspec="main:main", force=True)
                    branches_pushed.append('main')
                    logger.info(f"📤 Pushed main branch (first push)")
                
                # Always push development branch
                origin.push(refspec="development:development", force=True)
                branches_pushed.append('development')
                
                repo_url = f"https://github.com/{owner}/{repo_name}"
                
                return {
                    "success": True,
                    "message": f"Successfully pushed branches: {', '.join(branches_pushed)}",
                    "repo_url": repo_url,
                    "remote_url": remote_url.replace(f":{self.token}@", ":***@") if self.token else remote_url,
                    "branch": current_branch,
                    "branches_pushed": branches_pushed
                }
                
            except Exception as push_error:
                return {"success": False, "error": f"Push failed: {str(push_error)}"}
                
        except Exception as e:
            return {"success": False, "error": str(e)}
    
    async def check_repository_exists_async(self, project_uid: str) -> Dict:
        """Check if GitHub repository exists with retry logic (non-blocking)"""
        try:
            repo_name = self._get_repo_name(project_uid)
            owner = self._get_repo_owner()
            
            # Wrap in retry logic
            async def api_call():
                return await asyncio.to_thread(self._check_repository_exists_sync, owner, repo_name)
            
            result = await self._call_github_api_with_retry(api_call, max_retries=3)
            return result
            
        except Exception as e:
            logger.error(f"❌ GitHub repo check error for {project_uid}: {e}")
            return {"success": False, "error": str(e), "exists": False}
    
    def _check_repository_exists_sync(self, owner: str, repo_name: str) -> Dict:
        """Synchronous GitHub repository existence check with timeout"""
        try:
            if not self.token:
                return {"success": False, "error": "GitHub token not configured", "exists": False}
            
            check_url = f"{self.base_url}/repos/{owner}/{repo_name}"
            response = requests.get(check_url, headers=self.headers, timeout=10)
            
            if response.status_code == 200:
                repo_data = response.json()
                return {
                    "success": True,
                    "exists": True,
                    "repo_url": repo_data["html_url"],
                    "clone_url": repo_data["clone_url"],
                    "private": repo_data["private"],
                    "created_at": repo_data["created_at"]
                }
            elif response.status_code == 404:
                return {
                    "success": True,
                    "exists": False,
                    "message": "Repository not found"
                }
            else:
                return {
                    "success": False,
                    "error": f"GitHub API error: {response.status_code}",
                    "exists": False
                }
                
        except Exception as e:
            return {"success": False, "error": str(e), "exists": False}

    def get_repository_tree(self, project_uid: str, branch: str = "development") -> Dict:
        """
        Get repository tree/files from GitHub branch (synchronous)
        
        Args:
            project_uid: Unique identifier of the project
            branch: Branch name to fetch from (default: development)
            
        Returns:
            Dict with success status and files
        """
        try:
            if not self.token:
                return {"success": False, "error": "GitHub token not configured"}

            repo_name = self._get_repo_name(project_uid)
            owner = self._get_repo_owner()
            
            logger.info(f"📥 Fetching repository tree from {owner}/{repo_name} branch: {branch}")
            
            # Get the tree recursively from the specified branch
            tree_url = f"{self.base_url}/repos/{owner}/{repo_name}/git/trees/{branch}?recursive=1"
            tree_response = requests.get(tree_url, headers=self.headers, timeout=10)
            
            if tree_response.status_code != 200:
                error_msg = tree_response.json().get("message", "Unknown error") if tree_response.content else f"HTTP {tree_response.status_code}"
                return {"success": False, "error": f"Failed to fetch tree: {error_msg}"}
            
            tree_data = tree_response.json()
            files = {}
            
            # Filter for files only (not directories) and fetch their content
            for item in tree_data.get("tree", []):
                if item["type"] == "blob":  # Only files, not directories
                    file_path = item["path"]
                    
                    # Skip certain files
                    if file_path.startswith('.git/') or file_path in ['.gitignore']:
                        continue
                    
                    # Get file content
                    content_url = f"{self.base_url}/repos/{owner}/{repo_name}/contents/{file_path}?ref={branch}"
                    content_response = requests.get(content_url, headers=self.headers, timeout=10)
                    
                    if content_response.status_code == 200:
                        content_data = content_response.json()
                        if content_data.get("encoding") == "base64":
                            try:
                                # Decode base64 content
                                file_content = base64.b64decode(content_data["content"]).decode('utf-8')
                                files[file_path] = file_content
                                logger.debug(f"✅ Fetched file: {file_path}")
                            except UnicodeDecodeError:
                                logger.warning(f"⚠️ Skipping binary file: {file_path}")
                                continue
                            except Exception as decode_error:
                                logger.warning(f"⚠️ Failed to decode file {file_path}: {decode_error}")
                                continue
                    else:
                        logger.warning(f"⚠️ Failed to fetch content for {file_path}: {content_response.status_code}")
                        continue
            
            logger.info(f"✅ Successfully fetched {len(files)} files from {owner}/{repo_name}:{branch}")
            
            return {
                "success": True,
                "files": files,
                "branch": branch,
                "repo_name": repo_name,
                "source": "github_api"
            }
            
        except Exception as e:
            logger.error(f"❌ Failed to get repository tree for {project_uid}: {e}")
            return {"success": False, "error": str(e)}

    def get_project_files_formatted(
        self, 
        project_uid: str, 
        branch: str = "development",
        size_limit_bytes: int = FILE_CONTENT_SIZE_LIMIT
    ) -> Dict:
        """
        Get project files from GitHub with complete metadata and robust error handling
        
        Args:
            project_uid: Unique identifier of the project
            branch: Branch name to fetch from (default: development)
            size_limit_bytes: Maximum file size to fetch content (default: FILE_CONTENT_SIZE_LIMIT)
            
        Returns:
            Dict with files array, error details, and metadata
            Format: {
                "files": [...],
                "totalFiles": 100,
                "fetchedFiles": 98,
                "failedFiles": [{path, error, errorType, retriable}],
                "allSucceeded": False
            }
        """
        files = []
        failed_files = []
        total_files = 0
        rate_limit_info = None
        
        try:
            if not self.token:
                return {"success": False, "error": "GitHub token not configured"}

            repo_name = self._get_repo_name(project_uid)
            owner = self._get_repo_owner()
            
            logger.info(f"📥 Fetching repository files from {owner}/{repo_name} branch: {branch}")
            
            # Get the tree recursively from the specified branch
            tree_url = f"{self.base_url}/repos/{owner}/{repo_name}/git/trees/{branch}?recursive=1"
            tree_response = requests.get(tree_url, headers=self.headers, timeout=10)
            
            # Extract rate limit information from headers
            if 'X-RateLimit-Limit' in tree_response.headers:
                import time
                reset_timestamp = int(tree_response.headers.get('X-RateLimit-Reset', 0))
                remaining = int(tree_response.headers.get('X-RateLimit-Remaining', 0))
                current_time = int(time.time())
                reset_in_seconds = max(0, reset_timestamp - current_time)
                reset_in_minutes = reset_in_seconds // 60
                
                rate_limit_info = {
                    "limit": int(tree_response.headers.get('X-RateLimit-Limit', 0)),
                    "remaining": remaining,
                    "reset": reset_timestamp,
                    "resetIn": f"{reset_in_minutes} minutes" if reset_in_minutes > 0 else "now"
                }
            
            # Handle tree fetch errors
            if tree_response.status_code == 404:
                return {
                    "success": False,
                    "error": f"Repository or branch '{branch}' not found",
                    "errorType": "not_found"
                }
            elif tree_response.status_code == 403:
                if rate_limit_info and rate_limit_info["remaining"] == 0:
                    return {
                        "success": False,
                        "error": f"GitHub API rate limit exceeded. Resets in {rate_limit_info['resetIn']}",
                        "errorType": "rate_limit"
                    }
                return {
                    "success": False,
                    "error": "Access denied to repository",
                    "errorType": "permission_denied"
                }
            elif tree_response.status_code != 200:
                error_msg = tree_response.json().get("message", "Unknown error") if tree_response.content else f"HTTP {tree_response.status_code}"
                return {
                    "success": False,
                    "error": f"Failed to fetch tree: {error_msg}",
                    "errorType": "network_error"
                }
            
            tree_data = tree_response.json()
            
            # Count total files (excluding .git/)
            total_files = sum(1 for item in tree_data.get("tree", []) 
                            if item["type"] == "blob" and not item["path"].startswith('.git/'))
            
            logger.info(f"📊 Found {total_files} files in repository")
            
            # Filter for files only (not directories) and fetch their content
            for item in tree_data.get("tree", []):
                if item["type"] == "blob":  # Only files, not directories
                    file_path = item["path"]
                    file_size = item.get("size", 0)
                    
                    # Skip ignored files and directories
                    file_name = Path(file_path).name
                    if (any(file_path.startswith(prefix) for prefix in self.IGNORED_DIR_PREFIXES) or 
                        file_name in self.IGNORED_FILES):
                        continue
                    
                    # Extract file metadata
                    file_extension = Path(file_path).suffix[1:] if Path(file_path).suffix else "file"
                    
                    # Check if file exceeds size limit
                    if file_size > size_limit_bytes:
                        files.append({
                            "name": file_path,
                            "type": file_extension,
                            "size": file_size,
                            "lastModified": None,
                            "binary": False,
                            "sizeExceeded": True
                        })
                        logger.debug(f"⚠️ Skipping large file: {file_path} ({file_size} bytes)")
                        continue
                    
                    # Get file content with error handling
                    try:
                        content_url = f"{self.base_url}/repos/{owner}/{repo_name}/contents/{file_path}?ref={branch}"
                        content_response = requests.get(content_url, headers=self.headers, timeout=10)
                        
                        if content_response.status_code == 200:
                            content_data = content_response.json()
                            
                            # Get last modified date if available
                            last_modified = None
                            if "last_modified" in content_data:
                                last_modified = content_data["last_modified"]
                            
                            # Try to decode content
                            if content_data.get("encoding") == "base64":
                                try:
                                    # Decode base64 content
                                    file_content = base64.b64decode(content_data["content"]).decode('utf-8')
                                    files.append({
                                        "name": file_path,
                                        "type": file_extension,
                                        "size": file_size,
                                        "lastModified": last_modified,
                                        "value": file_content,
                                        "binary": False,
                                        "sizeExceeded": False
                                    })
                                    logger.debug(f"✅ Fetched file: {file_path}")
                                except UnicodeDecodeError:
                                    # Binary file - cannot decode as UTF-8
                                    files.append({
                                        "name": file_path,
                                        "type": file_extension,
                                        "size": file_size,
                                        "lastModified": last_modified,
                                        "binary": True,
                                        "sizeExceeded": False
                                    })
                                    logger.debug(f"📦 Binary file detected: {file_path}")
                                except Exception as decode_error:
                                    logger.warning(f"⚠️ Failed to decode file {file_path}: {decode_error}")
                                    failed_files.append({
                                        "path": file_path,
                                        "error": f"Failed to decode file: {str(decode_error)}",
                                        "errorType": "decode_error",
                                        "retriable": False,
                                        "statusCode": None
                                    })
                        elif content_response.status_code == 404:
                            logger.warning(f"⚠️ File not found: {file_path}")
                            failed_files.append({
                                "path": file_path,
                                "error": "File not found",
                                "errorType": "not_found",
                                "retriable": False,
                                "statusCode": 404
                            })
                        elif content_response.status_code == 403:
                            logger.warning(f"⚠️ Access denied to file: {file_path}")
                            failed_files.append({
                                "path": file_path,
                                "error": "Access denied or rate limit exceeded",
                                "errorType": "rate_limit" if rate_limit_info and rate_limit_info["remaining"] == 0 else "permission_denied",
                                "retriable": True if rate_limit_info and rate_limit_info["remaining"] == 0 else False,
                                "statusCode": 403
                            })
                        else:
                            logger.warning(f"⚠️ Failed to fetch {file_path}: HTTP {content_response.status_code}")
                            failed_files.append({
                                "path": file_path,
                                "error": f"HTTP {content_response.status_code}",
                                "errorType": "network_error",
                                "retriable": True,
                                "statusCode": content_response.status_code
                            })
                    
                    except requests.exceptions.Timeout:
                        logger.warning(f"⏱️ Timeout fetching file: {file_path}")
                        failed_files.append({
                            "path": file_path,
                            "error": "Request timeout",
                            "errorType": "network_error",
                            "retriable": True,
                            "statusCode": None
                        })
                    except requests.exceptions.RequestException as req_error:
                        logger.warning(f"⚠️ Network error fetching {file_path}: {req_error}")
                        failed_files.append({
                            "path": file_path,
                            "error": f"Network error: {str(req_error)}",
                            "errorType": "network_error",
                            "retriable": True,
                            "statusCode": None
                        })
                    except Exception as e:
                        logger.error(f"❌ Unexpected error fetching {file_path}: {e}")
                        failed_files.append({
                            "path": file_path,
                            "error": f"Unexpected error: {str(e)}",
                            "errorType": "unknown",
                            "retriable": False,
                            "statusCode": None
                        })
            
            fetched_count = len(files)
            failed_count = len(failed_files)
            partial_success = failed_count > 0
            
            logger.info(f"✅ Fetched {fetched_count}/{total_files} files from {owner}/{repo_name}:{branch}")
            if failed_count > 0:
                logger.warning(f"⚠️ Failed to fetch {failed_count} files")
            
            return {
                "files": files,
                "totalFiles": total_files,
                "fetchedFiles": fetched_count,
                "failedFiles": failed_files,
                "allSucceeded": not partial_success
            }
            
        except Exception as e:
            logger.error(f"❌ Failed to get project files for {project_uid}: {e}")
            return {
                "success": False,
                "error": str(e),
                "errorType": "unknown",
                "files": files,
                "totalFiles": total_files,
                "fetchedFiles": len(files),
                "failedFiles": failed_files,
                "allSucceeded": False
            }

    # Git Branch Management Methods
    async def create_git_backup_branch_async(self, project_uid: str, project_path: Path) -> Optional[str]:
        """
        Create a new Git backup branch from development branch (non-blocking)
        Returns branch name like 'dev_backup_20240115_143022'
        
        Args:
            project_uid: Unique identifier of the project
            project_path: Path to the project Git repository
            
        Returns:
            str: Branch name if successful, None otherwise
        """
        try:
            if not project_path.exists() or not (project_path / ".git").exists():
                logger.warning(f"⚠️ No Git repository found for project {project_uid}")
                return None
            
            # Generate unique backup branch name
            branch_name = await self._generate_backup_branch_name_async(project_path)
            
            # Create branch from development
            result = await asyncio.to_thread(
                self._create_branch_from_development_sync,
                project_path,
                branch_name
            )
            
            if result['success']:
                logger.info(f"✅ Created backup branch: {branch_name}")
                return branch_name
            else:
                logger.error(f"❌ Failed to create backup branch: {result.get('error')}")
                return None
                
        except Exception as e:
            logger.error(f"❌ Git backup branch creation failed for {project_uid}: {e}")
            return None
    
    def _create_branch_from_development_sync(self, project_path: Path, branch_name: str) -> Dict:
        """
        Create a new branch from development branch - no commits, no switching
        
        Args:
            project_path: Path to the project Git repository
            branch_name: Name of the new backup branch
            
        Returns:
            Dict with success status and branch information
        """
        try:            
            repo = Repo(project_path)
            
            # Ensure development branch exists
            if 'development' not in [h.name for h in repo.heads]:
                return {"success": False, "error": "Development branch not found"}
            
            development_branch = repo.heads.development
            
            # Validate commit SHA before using it
            commit_sha = development_branch.commit.hexsha
            if not self._is_valid_git_sha(commit_sha):
                logger.error(f"❌ Invalid Git SHA detected: {commit_sha}")
                return {"success": False, "error": "Invalid Git commit SHA"}
            
            # Create new backup branch from development branch commit
            backup_branch = repo.create_head(branch_name, development_branch.commit)
            
            # Force persist the branch reference to disk (.git/refs/heads/)
            ref_path = project_path / ".git" / "refs" / "heads" / branch_name
            
            # Write validated SHA to file
            ref_path.write_text(commit_sha + "\n", encoding='utf-8')
            
            # Verify branch was written to disk
            if not ref_path.exists():
                return {"success": False, "error": "Failed to persist branch reference to disk"}
            
            logger.info(f"✅ Created and persisted backup branch '{branch_name}' from development")
            logger.info(f"💾 Branch reference written to: {ref_path}")
            
            # Push to remote for GitHub visibility
            try:
                repo.remote('origin').push(f"refs/heads/{branch_name}")
                logger.info(f"🚀 Pushed branch '{branch_name}' to GitHub")
            except Exception as push_error:
                logger.warning(f"⚠️ Failed to push branch to remote: {push_error}")
                # Continue - local branch creation is successful
            
            return {
                "success": True,
                "branch_name": branch_name,
                "commit_hash": commit_sha
            }
                
        except ImportError as e:
            logger.error(f"❌ GitPython not installed: {e}")
            return {"success": False, "error": "GitPython library not available"}
        except Exception as e:
            logger.error(f"❌ Branch creation error: {e}")
            return {"success": False, "error": str(e)}
    
    def _is_valid_git_sha(self, sha: str) -> bool:
        """
        Validate that a string is a valid Git SHA-1 hash
        
        Args:
            sha: String to validate
            
        Returns:
            bool: True if valid Git SHA, False otherwise
        """
        if not sha or not isinstance(sha, str):
            return False
        
        # Git SHA-1 hashes are exactly 40 hexadecimal characters
        git_sha_pattern = re.compile(r'^[a-fA-F0-9]{40}$')
        
        return bool(git_sha_pattern.match(sha))
    
    async def _generate_backup_branch_name_async(self, project_path: Path) -> str:
        """
        Generate unique backup branch name (dev_backup_1, dev_backup_2, etc.)
        
        Args:
            project_path: Path to the project Git repository
            
        Returns:
            str: Unique backup branch name
        """
        try:
            result = await asyncio.to_thread(
                self._generate_backup_branch_name_sync,
                project_path
            )
            return result
        except Exception as e:
            logger.error(f"❌ Branch name generation error: {e}")
            # Fallback to timestamp-based name
            timestamp = int(datetime.utcnow().timestamp())
            return f"dev_backup_{timestamp}"
    
    def _generate_backup_branch_name_sync(self, project_path: Path) -> str:
        """
        Synchronously generate unique backup branch name with timestamp
        Format: dev_backup_{timestamp}
        Example: dev_backup_20240115_143022
        """
        try:
            # Generate timestamp in format YYYYMMDD_HHMMSS
            timestamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
            
            branch_name = f"dev_backup_{timestamp}"
            logger.info(f"📝 Generated backup branch name: {branch_name}")
            
            return branch_name
            
        except Exception as e:
            logger.error(f"❌ Branch name generation sync error: {e}")
            # Fallback to timestamp-based name
            timestamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
            return f"dev_backup_{timestamp}"
    
    async def delete_git_branch_async(self, project_path: Path, branch_name: str) -> bool:
        """
        Delete a Git branch from the repository (non-blocking)
        
        Args:
            project_path: Path to the project Git repository
            branch_name: Name of the branch to delete
            
        Returns:
            bool: True if successful, False otherwise
        """
        try:
            result = await asyncio.to_thread(
                self._delete_git_branch_sync,
                project_path,
                branch_name
            )
            return result
        except Exception as e:
            logger.error(f"❌ Git branch deletion failed: {e}")
            return False
    
    def _delete_git_branch_sync(self, project_path: Path, branch_name: str) -> bool:
        """
        Synchronously delete a Git branch
        
        Args:
            project_path: Path to the project Git repository
            branch_name: Name of the branch to delete
            
        Returns:
            bool: True if successful, False otherwise
        """
        try:            
            repo = Repo(project_path)
            
            # Check if branch exists
            if branch_name not in [b.name for b in repo.heads]:
                logger.info(f"ℹ️ Branch '{branch_name}' doesn't exist - considering as deleted")
                return True
            
            # Delete the branch reference
            branch = repo.heads[branch_name]
            repo.delete_head(branch, force=True)
            
            # Also delete the physical reference file
            ref_path = project_path / ".git" / "refs" / "heads" / branch_name
            if ref_path.exists():
                ref_path.unlink()
            
            # Delete from remote if it exists there
            try:
                repo.remote('origin').push(f":refs/heads/{branch_name}")
                logger.info(f"🚀 Deleted branch '{branch_name}' from remote")
            except Exception as push_error:
                logger.warning(f"⚠️ Failed to delete branch from remote: {push_error}")
                # Continue - local deletion is more important
            
            logger.info(f"✅ Deleted Git branch: {branch_name}")
            return True
            
        except Exception as e:
            logger.error(f"❌ Git branch deletion error: {e}")
            return False

    async def get_git_info_async(self, project_path: Path) -> Optional[Dict]:
        """
        Get current Git commit information (non-blocking)
        
        Args:
            project_path: Path to the project Git repository
            
        Returns:
            Dict with Git info or None if failed
        """
        try:
            if not (project_path / ".git").exists():
                return None
            
            result = await asyncio.to_thread(self._get_git_info_sync, project_path)
            return result
            
        except Exception as e:
            logger.error(f"❌ Git info capture failed: {e}")
            return None
    
    def _get_git_info_sync(self, project_path: Path) -> Dict:
        """
        Synchronously get Git information
        
        Args:
            project_path: Path to the project Git repository
            
        Returns:
            Dict with Git commit information
        """
        try:            
            repo = Repo(project_path)
            
            # Get current commit
            current_commit = repo.head.commit
            current_branch = repo.active_branch.name
            
            return {
                "commit_hash": current_commit.hexsha,
                "branch": current_branch,
                "commit_message": current_commit.message.strip(),
                "author": str(current_commit.author),
                "committed_date": current_commit.committed_datetime.isoformat()
            }
            
        except Exception as e:
            logger.error(f"❌ Git info sync failed: {e}")
            return {
                "commit_hash": None,
                "branch": "unknown",
                "error": str(e)
            }

    # GitHub Secrets Management Methods
    async def create_repository_secrets_async(self, project_uid: str, secrets: Dict[str, str]) -> Dict:
        """Create multiple secrets in GitHub repository with retry logic (non-blocking)"""
        try:
            repo_name = self._get_repo_name(project_uid)
            owner = self._get_repo_owner()
            
            logger.info(f"🔐 Creating {len(secrets)} secrets for repository: {owner}/{repo_name}")
            
            # Wrap in retry logic
            async def api_call():
                return await asyncio.to_thread(
                    self._create_repository_secrets_sync,
                    owner,
                    repo_name,
                    secrets
                )
            
            result = await self._call_github_api_with_retry(api_call, max_retries=3)
            
            if result['success']:
                logger.info(f"✅ Successfully created {result['created_count']} secrets in GitHub repository")
            else:
                logger.error(f"❌ Failed to create secrets: {result.get('error')}")
            
            return result
            
        except Exception as e:
            logger.error(f"❌ GitHub secrets creation error for {project_uid}: {e}")
            return {"success": False, "error": str(e)}

    def _create_repository_secrets_sync(self, owner: str, repo_name: str, secrets: Dict[str, str]) -> Dict:
        """Synchronous GitHub repository secrets creation"""
        try:
            if not self.token:
                return {"success": False, "error": "GitHub token not configured"}

            # Get repository public key for encryption
            public_key_result = self._get_repository_public_key_sync(owner, repo_name)
            if not public_key_result['success']:
                return {"success": False, "error": f"Failed to get repository public key: {public_key_result.get('error')}"}

            public_key = public_key_result['public_key']
            key_id = public_key_result['key_id']

            created_secrets = []
            failed_secrets = []

            # Create each secret
            for secret_name, secret_value in secrets.items():
                try:
                    # Encrypt the secret value
                    encrypted_value = self._encrypt_secret_value(secret_value, public_key)
                    
                    # Create/update the secret
                    secret_result = self._create_single_secret_sync(owner, repo_name, secret_name, encrypted_value, key_id)
                    if secret_result['success']:
                        created_secrets.append(secret_name)
                        logger.info(f"✅ Created secret: {secret_name}")
                    else:
                        failed_secrets.append({
                            "name": secret_name,
                            "error": secret_result.get('error', 'Unknown error')
                        })
                        logger.error(f"❌ Failed to create secret {secret_name}: {secret_result.get('error')}")

                except Exception as e:
                    failed_secrets.append({
                        "name": secret_name,
                        "error": str(e)
                    })
                    logger.error(f"❌ Error creating secret {secret_name}: {e}")

            # Determine overall success
            success = len(failed_secrets) == 0
            
            return {
                "success": success,
                "created_count": len(created_secrets),
                "failed_count": len(failed_secrets),
                "created_secrets": created_secrets,
                "failed_secrets": failed_secrets,
                "message": f"Created {len(created_secrets)} of {len(secrets)} secrets successfully"
            }

        except Exception as e:
            return {"success": False, "error": str(e)}

    def _get_repository_public_key_sync(self, owner: str, repo_name: str) -> Dict:
        """Get repository public key for secrets encryption with timeout"""
        try:
            url = f"{self.base_url}/repos/{owner}/{repo_name}/actions/secrets/public-key"
            response = requests.get(url, headers=self.headers, timeout=10)

            if response.status_code == 200:
                data = response.json()
                return {
                    "success": True,
                    "public_key": data["key"],
                    "key_id": data["key_id"]
                }
            else:
                error_msg = response.json().get("message", "Unknown error")
                return {"success": False, "error": f"GitHub API error: {error_msg}"}

        except Exception as e:
            return {"success": False, "error": str(e)}

    def _encrypt_secret_value(self, secret_value: str, public_key_b64: str) -> str:
        """Encrypt secret using PyNaCl or fallback to base64"""
        try:
            from nacl.public import PublicKey, SealedBox
            from nacl.encoding import Base64Encoder
            
            public_key = PublicKey(public_key_b64, encoder=Base64Encoder)
            sealed_box = SealedBox(public_key)
            encrypted = sealed_box.encrypt(secret_value.encode('utf-8'))
            return base64.b64encode(encrypted).decode('utf-8')
            
        except ImportError:
            logger.warning("⚠️ PyNaCl not available, using base64 fallback")
            return base64.b64encode(secret_value.encode('utf-8')).decode('utf-8')
        except Exception as e:
            logger.warning(f"⚠️ Encryption failed: {e}, using base64 fallback")
            return base64.b64encode(secret_value.encode('utf-8')).decode('utf-8')

    def _create_single_secret_sync(self, owner: str, repo_name: str, secret_name: str, encrypted_value: str, key_id: str) -> Dict:
        """Create/update a single repository secret with timeout"""
        try:
            url = f"{self.base_url}/repos/{owner}/{repo_name}/actions/secrets/{secret_name}"
            
            payload = {
                "encrypted_value": encrypted_value,
                "key_id": key_id
            }
            
            response = requests.put(url, headers=self.headers, json=payload, timeout=10)
            
            if response.status_code in [201, 204]:
                return {
                    "success": True,
                    "message": f"Secret {secret_name} created/updated successfully",
                    "secret_name": secret_name,
                    "status_code": response.status_code
                }
            else:
                error_msg = response.json().get("message", "Unknown error") if response.content else f"HTTP {response.status_code}"
                return {"success": False, "error": f"GitHub API error: {error_msg}", "secret_name": secret_name}

        except Exception as e:
            return {"success": False, "error": str(e), "secret_name": secret_name}

    async def list_repository_secrets_async(self, project_uid: str) -> Dict:
        """List all secrets in GitHub repository (non-blocking)"""
        try:
            repo_name = self._get_repo_name(project_uid)
            owner = self._get_repo_owner()
            
            logger.info(f"📋 Listing secrets for repository: {owner}/{repo_name}")
            
            # Wrap in retry logic
            async def api_call():
                return await asyncio.to_thread(
                    self._list_repository_secrets_sync,
                    owner,
                    repo_name
                )
            
            result = await self._call_github_api_with_retry(api_call, max_retries=3)
            
            if result['success']:
                logger.info(f"✅ Listed {result.get('total_count', 0)} secrets for {owner}/{repo_name}")
            else:
                logger.error(f"❌ Failed to list secrets for {owner}/{repo_name}: {result.get('error')}")
            
            return result
            
        except Exception as e:
            logger.error(f"❌ GitHub secrets list error for {project_uid}: {e}")
            return {"success": False, "error": str(e)}

    def _list_repository_secrets_sync(self, owner: str, repo_name: str) -> Dict:
        """Synchronous GitHub repository secrets listing"""
        try:
            if not self.token:
                return {"success": False, "error": "GitHub token not configured"}

            url = f"{self.base_url}/repos/{owner}/{repo_name}/actions/secrets"
            response = requests.get(url, headers=self.headers, timeout=10)

            if response.status_code == 200:
                data = response.json()
                secrets = [{"name": secret["name"], "created_at": secret["created_at"], "updated_at": secret["updated_at"]} 
                          for secret in data.get("secrets", [])]
                return {
                    "success": True,
                    "secrets": secrets,
                    "total_count": data.get("total_count", len(secrets))
                }
            else:
                return {"success": False, "error": f"HTTP {response.status_code}: {response.text}"}

        except Exception as e:
            return {"success": False, "error": str(e)}

    async def delete_repository_secret_async(self, project_uid: str, secret_name: str) -> Dict:
        """Delete a secret from GitHub repository (non-blocking)"""
        try:
            repo_name = self._get_repo_name(project_uid)
            owner = self._get_repo_owner()
            
            logger.info(f"🗑️ Deleting secret '{secret_name}' from repository: {owner}/{repo_name}")
            
            # Wrap in retry logic
            async def api_call():
                return await asyncio.to_thread(
                    self._delete_repository_secret_sync,
                    owner,
                    repo_name,
                    secret_name
                )
            
            result = await self._call_github_api_with_retry(api_call, max_retries=3)
            
            if result['success']:
                logger.info(f"✅ Deleted secret '{secret_name}' from {owner}/{repo_name}")
            else:
                logger.error(f"❌ Failed to delete secret '{secret_name}' from {owner}/{repo_name}: {result.get('error')}")
            
            return result
            
        except Exception as e:
            logger.error(f"❌ GitHub secret deletion error for {project_uid}: {e}")
            return {"success": False, "error": str(e)}

    def _delete_repository_secret_sync(self, owner: str, repo_name: str, secret_name: str) -> Dict:
        """Synchronous GitHub repository secret deletion"""
        try:
            if not self.token:
                return {"success": False, "error": "GitHub token not configured"}

            url = f"{self.base_url}/repos/{owner}/{repo_name}/actions/secrets/{secret_name}"
            response = requests.delete(url, headers=self.headers, timeout=10)

            if response.status_code == 204:
                return {"success": True, "secret_name": secret_name, "message": "Secret deleted successfully"}
            elif response.status_code == 404:
                return {"success": False, "error": f"Secret '{secret_name}' not found"}
            else:
                return {"success": False, "error": f"HTTP {response.status_code}: {response.text}"}

        except Exception as e:
            return {"success": False, "error": str(e)}

    async def update_repository_secret_async(self, project_uid: str, secret_name: str, secret_value: str) -> Dict:
        """Update/create a single secret in GitHub repository (non-blocking)"""
        try:
            repo_name = self._get_repo_name(project_uid)
            owner = self._get_repo_owner()
            
            logger.info(f"🔄 Updating secret '{secret_name}' in repository: {owner}/{repo_name}")
            
            # Wrap in retry logic
            async def api_call():
                return await asyncio.to_thread(
                    self._update_repository_secret_sync,
                    owner,
                    repo_name,
                    secret_name,
                    secret_value
                )
            
            result = await self._call_github_api_with_retry(api_call, max_retries=3)
            
            if result['success']:
                logger.info(f"✅ Updated secret '{secret_name}' in {owner}/{repo_name}")
            else:
                logger.error(f"❌ Failed to update secret '{secret_name}' in {owner}/{repo_name}: {result.get('error')}")
            
            return result
            
        except Exception as e:
            logger.error(f"❌ GitHub secret update error for {project_uid}: {e}")
            return {"success": False, "error": str(e)}

    def _update_repository_secret_sync(self, owner: str, repo_name: str, secret_name: str, secret_value: str) -> Dict:
        """Synchronous GitHub repository secret update/creation"""
        try:
            if not self.token:
                return {"success": False, "error": "GitHub token not configured"}

            # Get repository public key for encryption
            public_key_result = self._get_repository_public_key_sync(owner, repo_name)
            if not public_key_result['success']:
                return {"success": False, "error": f"Failed to get public key: {public_key_result.get('error')}"}

            public_key = public_key_result['public_key']
            key_id = public_key_result['key_id']

            # Encrypt the secret value
            encrypted_value = self._encrypt_secret_value(secret_value, public_key)

            # Create/update the secret
            result = self._create_single_secret_sync(owner, repo_name, secret_name, encrypted_value, key_id)
            
            if result['success']:
                status_code = result.get('status_code')
                action = "created" if status_code == 201 else "updated"
                return {
                    "success": True,
                    "secret_name": secret_name,
                    "action": action,
                    "message": f"Secret '{secret_name}' {action} successfully"
                }
            else:
                return result

        except Exception as e:
            return {"success": False, "error": str(e)}

    async def create_database_secrets_async(self, project_uid: str, connection_uris: Dict[str, str]) -> Dict:
        """Create database secrets in GitHub repository"""
        try:
            if not connection_uris:
                return {"success": False, "error": "No connection URIs provided"}

            # Build secrets dict
            secrets = {}
            for branch_name, uri in connection_uris.items():
                if uri:
                    secrets[f"DATABASE_URL_{branch_name.upper()}"] = uri
                    if branch_name.lower() == 'main':
                        secrets['DATABASE_URL'] = uri

            # Add parsed components from main URI
            if 'main' in connection_uris and connection_uris['main']:
                components = self._parse_database_uri(connection_uris['main'])
                if components:
                    secrets.update({
                        'DB_HOST': components.get('host', ''),
                        'DB_PORT': str(components.get('port', 5432)),
                        'DB_NAME': components.get('database', ''),
                        'DB_USER': components.get('username', ''),
                        'DB_PASSWORD': components.get('password', ''),
                    })

            logger.info(f"🔐 Creating {len(secrets)} secrets for {project_uid}")
            return await self.create_repository_secrets_async(project_uid, secrets)

        except Exception as e:
            logger.error(f"❌ Error creating secrets for {project_uid}: {e}")
            return {"success": False, "error": str(e)}

    def _parse_database_uri(self, uri: str) -> Dict[str, str]:
        """Parse PostgreSQL connection URI into components"""
        try:
            from urllib.parse import urlparse
            
            parsed = urlparse(uri)
            
            return {
                'host': parsed.hostname or '',
                'port': parsed.port or 5432,
                'database': parsed.path.lstrip('/') if parsed.path else '',
                'username': parsed.username or '',
                'password': parsed.password or '',
                'scheme': parsed.scheme or 'postgresql'
            }
            
        except Exception as e:
            logger.error(f"Failed to parse database URI: {e}")
            return {}
    
    async def publish_to_main_async(
        self,
        project_uid: str,
        source_branch: str = "development",
        target_branch: str = "main"
    ) -> Dict:
        """
        Publish changes by merging branches via GitHub API (no local Git needed)
        
        Resets target branch to match source branch exactly using GitHub API.
        Auto-creates target branch if it doesn't exist. Typically used for
        publishing development changes to production (main branch).
        
        Args:
            project_uid: Project unique identifier
            source_branch: Branch to publish from (default: "development")
            target_branch: Branch to publish to (default: "main")
            
        Returns:
            Dict with success/error and commit details
        """
        try:
            logger.info(f"🔀 Merging {source_branch} → {target_branch} via GitHub API for {project_uid}")
            
            repo_name = self._get_repo_name(project_uid)
            owner = self._get_repo_owner()
            
            # Call GitHub API with retry logic
            async def api_call():
                return await asyncio.to_thread(
                    self._reset_branch_via_github_api,
                    owner,
                    repo_name,
                    source_branch,
                    target_branch
                )
            
            result = await self._call_github_api_with_retry(api_call, max_retries=3)
            
            if result['success']:
                logger.info(f"✅ Merged {source_branch} → {target_branch} | SHA: {result.get('commit_sha', 'N/A')[:8]}")
            else:
                logger.error(f"❌ Merge failed: {result.get('error')}")
            
            return result
            
        except Exception as e:
            logger.error(f"❌ Merge error for {project_uid}: {e}")
            return {"success": False, "error": str(e)}

    async def merge_backup_branch_to_development_async(
        self,
        project_uid: str,
        backup_branch: str,
        project_path: Path = None  # Accept but ignore this parameter
    ) -> Dict:
        """
        Restore development branch to backup branch state using hard reset
        
        Args:
            project_uid: Project unique identifier
            backup_branch: Name of the backup branch to restore from
            project_path: Path to project (ignored - using GitHub API instead)
            
        Returns:
            Dict with restore results
        """
        try:
            logger.info(f"Restoring development branch from backup: {backup_branch} for project {project_uid}")
            
            repo_name = self._get_repo_name(project_uid)
            owner = self._get_repo_owner()
            
            # Use GitHub API to reset development branch to backup branch state
            async def api_call():
                return await asyncio.to_thread(
                    self._reset_branch_via_github_api,
                    owner,
                    repo_name,
                    backup_branch,  # source_branch
                    "development"   # target_branch
                )
            
            result = await self._call_github_api_with_retry(api_call, max_retries=3)
            
            if result['success']:
                logger.info(f"✅ Successfully restored development from backup: {backup_branch}")
            else:
                logger.error(f"❌ Failed to restore development: {result.get('error')}")
            
            return result
            
        except Exception as e:
            logger.error(f"Failed to restore development from backup for project {project_uid}: {e}")
            return {
                "success": False,
                "error": f"Failed to restore: {str(e)}"
            }

    def _create_branch_via_github_api(
        self,
        owner: str,
        repo_name: str,
        branch_name: str,
        source_sha: str
    ) -> Dict:
        """
        Create a new branch via GitHub API
        
        Args:
            owner: Repository owner
            repo_name: Repository name
            branch_name: Name of the branch to create
            source_sha: SHA to create the branch from
            
        Returns:
            Dict with success status and branch details
        """
        try:
            create_response = requests.post(
                f"{self.base_url}/repos/{owner}/{repo_name}/git/refs",
                headers=self.headers,
                json={"ref": f"refs/heads/{branch_name}", "sha": source_sha},
                timeout=10
            )
            
            if create_response.status_code == 201:
                logger.info(f"✅ Created branch '{branch_name}' at SHA {source_sha[:8]}")
                return {
                    "success": True,
                    "message": f"Created branch '{branch_name}'",
                    "branch_name": branch_name,
                    "commit_sha": source_sha,
                    "branch_created": True
                }
            else:
                error_msg = create_response.json().get("message", "Failed to create branch")
                return {"success": False, "error": error_msg}
                
        except Exception as e:
            return {"success": False, "error": f"Branch creation failed: {str(e)}"}

    def _reset_branch_via_github_api(
        self, 
        owner: str, 
        repo_name: str, 
        source_branch: str,
        target_branch: str = "development"
    ) -> Dict:
        """Reset target branch to source branch SHA via GitHub API"""
        try:
            base_url = f"{self.base_url}/repos/{owner}/{repo_name}/git/refs/heads"
            
            # Get source branch SHA
            source_response = requests.get(f"{base_url}/{source_branch}", headers=self.headers, timeout=10)
            if source_response.status_code != 200:
                return {"success": False, "error": f"Source branch '{source_branch}' not found"}
            
            source_sha = source_response.json()["object"]["sha"]
            
            # Check if target branch exists
            target_response = requests.get(f"{base_url}/{target_branch}", headers=self.headers, timeout=10)
            
            # Create target branch if it doesn't exist
            if target_response.status_code == 404:
                logger.info(f"Target branch '{target_branch}' not found, creating from '{source_branch}'")
                create_result = self._create_branch_via_github_api(owner, repo_name, target_branch, source_sha)
                
                if create_result["success"]:
                    return {
                        "success": True,
                        "message": f"Created '{target_branch}' from '{source_branch}'",
                        "source_branch": source_branch,
                        "target_branch": target_branch,
                        "commit_sha": source_sha,
                        "branch_created": True,
                        "pushed_to_remote": True
                    }
                else:
                    return create_result
            
            elif target_response.status_code != 200:
                return {"success": False, "error": target_response.json().get("message", "Failed to check target branch")}
            
            # Force update target branch to source SHA
            update_response = requests.patch(
                f"{base_url}/{target_branch}",
                headers=self.headers,
                json={"sha": source_sha, "force": True},
                timeout=10
            )
            
            if update_response.status_code == 200:
                return {
                    "success": True,
                    "message": f"Reset '{target_branch}' to '{source_branch}'",
                    "source_branch": source_branch,
                    "target_branch": target_branch,
                    "commit_sha": source_sha,
                    "commit_hash": source_sha,
                    "pushed_to_remote": True
                }
            else:
                return {"success": False, "error": update_response.json().get("message", "GitHub API error")}
                
        except requests.exceptions.Timeout:
            return {"success": False, "error": "GitHub API timeout"}
        except requests.exceptions.RequestException as e:
            return {"success": False, "error": f"Network error: {str(e)}"}
        except Exception as e:
            return {"success": False, "error": str(e)}

    async def get_commits_async(
        self,
        project_uid: str,
        branch: str = "development",
        per_page: int = 1
    ) -> Dict:
        """
        Get commits from a specific branch via GitHub API
        
        Args:
            project_uid: Project unique identifier
            branch: Branch name to get commits from
            per_page: Number of commits to retrieve (default: 1)
            
        Returns:
            Dict with success status and list of commits
        """
        try:
            repo_name = self._get_repo_name(project_uid)
            owner = self._get_repo_owner()
            
            async def api_call():
                response = requests.get(
                    f"{self.base_url}/repos/{owner}/{repo_name}/commits",
                    headers=self.headers,
                    params={"sha": branch, "per_page": per_page},
                    timeout=10
                )
                
                if response.status_code == 200:
                    commits_data = response.json()
                    commits = []
                    
                    for commit_data in commits_data:
                        commits.append({
                            "sha": commit_data["sha"],
                            "message": commit_data["commit"]["message"],
                            "author": commit_data["commit"]["author"]["name"],
                            "date": commit_data["commit"]["author"]["date"]
                        })
                    
                    return {"success": True, "commits": commits}
                else:
                    error_msg = response.json().get("message", "Failed to fetch commits")
                    return {"success": False, "error": error_msg}
            
            result = await self._call_github_api_with_retry(api_call, max_retries=3)
            return result
            
        except Exception as e:
            logger.error(f"❌ Failed to get commits for {project_uid}: {e}")
            return {"success": False, "error": str(e)}

    async def get_commit_details_async(
        self,
        project_uid: str,
        commit_sha: str
    ) -> Dict:
        """
        Get detailed information about a specific commit including changed files
        
        Args:
            project_uid: Project unique identifier
            commit_sha: Commit SHA to get details for
            
        Returns:
            Dict with success status and list of changed files
        """
        try:
            repo_name = self._get_repo_name(project_uid)
            owner = self._get_repo_owner()
            
            async def api_call():
                response = requests.get(
                    f"{self.base_url}/repos/{owner}/{repo_name}/commits/{commit_sha}",
                    headers=self.headers,
                    timeout=10
                )
                
                if response.status_code == 200:
                    commit_data = response.json()
                    files = []
                    
                    # Extract file paths from the commit
                    if "files" in commit_data:
                        for file_data in commit_data["files"]:
                            files.append(file_data["filename"])
                    
                    return {"success": True, "files": files}
                else:
                    error_msg = response.json().get("message", "Failed to fetch commit details")
                    return {"success": False, "error": error_msg}
            
            result = await self._call_github_api_with_retry(api_call, max_retries=3)
            return result
            
        except Exception as e:
            logger.error(f"❌ Failed to get commit details for {project_uid}: {e}")
            return {"success": False, "error": str(e)}

# Singleton instance
github_service = GitHubService()