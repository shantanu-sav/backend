import asyncio
import logging
import requests
from typing import Dict
from pathlib import Path
from app.core.config import settings
from app.core.constants import GITHUB_API_BASE_URL

logger = logging.getLogger(__name__)

class GitHubService:
    """
    GitHub API service for repository management with non-blocking operations
    """
    
    def __init__(self):
        self.base_url = GITHUB_API_BASE_URL
        self.username = settings.github_username
        self.token = settings.github_token
        self.org = getattr(settings, 'github_org', None)  # Optional org setting
        self.repo_prefix = settings.github_repo_prefix
        
        # Headers for GitHub API
        self.headers = {
            "Accept": "application/vnd.github.v3+json",
            "User-Agent": "VibeBuilder/1.0"
        }
        
        if self.token:
            self.headers["Authorization"] = f"token {self.token}"
    
    def _get_repo_name(self, project_uid: str) -> str:
        """Generate repository name from project UID"""
        return f"{self.repo_prefix}{project_uid}"
    
    def _get_repo_owner(self) -> str:
        """Get repository owner (org or username)"""
        return self.org if self.org else self.username
    
    async def create_repository_async(self, project_uid: str, description: str = None) -> Dict:
        """Create GitHub repository (non-blocking)"""
        try:
            if not self.token:
                return {"success": False, "error": "GitHub token not configured"}
            
            repo_name = self._get_repo_name(project_uid)
            owner = self._get_repo_owner()
            
            logger.info(f"🔧 Creating GitHub repository: {owner}/{repo_name}")
            
            result = await asyncio.to_thread(
                self._create_repository_sync, 
                repo_name, 
                description or f"VibeBuilder project: {project_uid}"
            )
            
            if result['success']:
                logger.info(f"✅ GitHub repository created: {result['repo_url']}")
            else:
                logger.error(f"❌ GitHub repository creation failed: {result.get('error')}")
            
            return result
            
        except Exception as e:
            logger.error(f"❌ GitHub create repo error for {project_uid}: {e}")
            return {"success": False, "error": str(e)}
    
    def _create_repository_sync(self, repo_name: str, description: str) -> Dict:
        """Synchronous GitHub repository creation"""
        try:
            # Check if repository already exists
            check_url = f"{self.base_url}/repos/{self._get_repo_owner()}/{repo_name}"
            check_response = requests.get(check_url, headers=self.headers)
            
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
            
            # Create new repository
            create_data = {
                "name": repo_name,
                "description": description,
                "private": True,  # Create private repositories by default
                "auto_init": False,  # We'll push our own initial commit
                "gitignore_template": None,
                "license_template": None
            }
            
            # Use different endpoint for organization repos
            if self.org:
                create_url = f"{self.base_url}/orgs/{self.org}/repos"
            else:
                create_url = f"{self.base_url}/user/repos"
            
            response = requests.post(create_url, headers=self.headers, json=create_data)
            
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
        """Add GitHub remote and push to repository (non-blocking)"""
        try:
            repo_name = self._get_repo_name(project_uid)
            owner = self._get_repo_owner()
            
            logger.info(f"🔄 Adding remote and pushing to GitHub: {owner}/{repo_name}")
            
            result = await asyncio.to_thread(
                self._add_remote_and_push_sync,
                project_path,
                owner,
                repo_name
            )
            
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
            from git import Repo
            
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
            
            # Create and push both main and development branches
            try:
                branches_pushed = []
                current_branch = repo.active_branch.name
                
                # Ensure main branch exists
                if 'main' not in [head.name for head in repo.heads]:
                    # Create main branch from current HEAD
                    main_branch = repo.create_head('main')
                    logger.info(f"📝 Created main branch for {repo_name}")
                
                # Ensure development branch exists  
                if 'development' not in [head.name for head in repo.heads]:
                    # Create development branch from current HEAD
                    dev_branch = repo.create_head('development')
                    logger.info(f"📝 Created development branch for {repo_name}")
                
                # Push main branch
                origin.push(refspec="main:main")
                branches_pushed.append('main')
                
                # Push development branch
                origin.push(refspec="development:development")  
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
        """Check if GitHub repository exists (non-blocking)"""
        try:
            repo_name = self._get_repo_name(project_uid)
            owner = self._get_repo_owner()
            
            result = await asyncio.to_thread(self._check_repository_exists_sync, owner, repo_name)
            return result
            
        except Exception as e:
            logger.error(f"❌ GitHub repo check error for {project_uid}: {e}")
            return {"success": False, "error": str(e), "exists": False}
    
    def _check_repository_exists_sync(self, owner: str, repo_name: str) -> Dict:
        """Synchronous GitHub repository existence check"""
        try:
            if not self.token:
                return {"success": False, "error": "GitHub token not configured", "exists": False}
            
            check_url = f"{self.base_url}/repos/{owner}/{repo_name}"
            response = requests.get(check_url, headers=self.headers)
            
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

# Singleton instance
github_service = GitHubService()
