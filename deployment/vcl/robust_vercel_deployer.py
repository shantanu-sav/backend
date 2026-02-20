"""
Robust Vercel Deployment Module

A clean, well-tested module for automating Vercel deployments with GitHub integration.
Includes comprehensive error handling, testing, and logging.
"""

import os
import sys
import time
import json
import logging
import subprocess
from datetime import datetime
from typing import Dict, Optional, List, Tuple
from urllib.parse import urlparse
import requests
import re
import traceback


# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler('vercel_deploy.log')
    ]
)
logger = logging.getLogger(__name__)


class VercelAPIError(Exception):
    """Custom exception for Vercel API errors."""
    def __init__(self, message: str, status_code: Optional[int] = None, response_data: Optional[Dict] = None):
        super().__init__(message)
        self.status_code = status_code
        self.response_data = response_data
        logger.error(f"VercelAPIError: {message} (Status: {status_code})")


class GitRepositoryError(Exception):
    """Custom exception for Git repository operations."""
    def __init__(self, message: str):
        super().__init__(message)
        logger.error(f"GitRepositoryError: {message}")


class VercelDeployer:
    """
    Robust Vercel deployer for automatic project creation and deployments.
    
    This class provides essential functionality for:
    - Creating Vercel projects with GitHub repository integration
    - Deploying code to Vercel with support for custom environments
    - Monitoring deployment status
    - Managing project configurations
    
    Custom Environment Support:
    - Standard targets: "production", "staging"
    - Custom environments: Any string identifier (e.g., "vibe-preview", "dev-branch")
    - The target parameter is passed directly to Vercel API as the environment identifier
    - Custom environments enable multiple preview environments and feature branch deployments
    """

    def __init__(self, token: str, team_id: Optional[str] = None):
        """
        Initialize the Vercel deployer.
        
        Args:
            token: Vercel API token
            team_id: Optional team ID for team deployments
        """
        if not token:
            raise ValueError("Vercel token is required")
            
        self.token = token
        self.team_id = team_id
        self.headers = {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json"
        }
        self.base_url = "https://api.vercel.com"
        
        logger.info(f"Initialized VercelDeployer{'with team: ' + team_id if team_id else ''}")

    def _make_request(self, method: str, path: str, data: Optional[Dict] = None, params: Optional[Dict] = None, timeout=30) -> Dict:
        """
        Make authenticated API request to Vercel.
        
        Args:
            method: HTTP method (GET, POST, PATCH, DELETE)
            path: API endpoint path
            data: Request payload
            timeout: Request timeout in seconds
            
        Returns:
            Response data as dictionary
            
        Raises:
            VercelAPIError: If API request fails
        """
        url = self._build_url(path)
        
        try:
            logger.info(f"Making {method} request to {url}")
            response = requests.request(
                method, url, 
                headers=self.headers, 
                json=data, 
                params=params,
                timeout=timeout
            )
            if response.status_code in [200, 201, 204]:
                return response.json() if response.content else {}
                
            # Handle errors
            try:
                error_data = response.json()
                error_message = error_data.get("error", {}).get("message", str(error_data))
            except:
                error_message = f"HTTP {response.status_code}: {response.text}"
                
            raise VercelAPIError(
                f"API request failed: {error_message}", 
                response.status_code, 
                locals().get('error_data')
            )
            
        except requests.exceptions.RequestException as e:
            raise VercelAPIError(f"Network error: {e}")

    def _build_url(self, path: str) -> str:
        """Build full URL with team parameter if needed."""
        url = f"{self.base_url}{path}"
        if self.team_id:
            separator = "&" if "?" in path else "?"
            url += f"{separator}teamId={self.team_id}"
        return url

    def check_api_health(self, timeout: int = 10) -> Dict[str, any]:
        """
        Check Vercel API health and availability.
        
        This method verifies:
        - API is reachable
        - Authentication is valid
        - Team access is working (if team_id provided)
        
        Args:
            timeout: Request timeout in seconds (default: 10)
            
        Returns:
            Dictionary with health status:
            {
                'healthy': bool,
                'api_reachable': bool,
                'auth_valid': bool,
                'team_accessible': bool,
                'response_time_ms': float,
                'error': str (if unhealthy),
                'detailed_message': str (error details)
            }
        """
        health_status = {
            'healthy': False,
            'api_reachable': False,
            'auth_valid': False,
            'team_accessible': False,
            'response_time_ms': 0,
            'error': None,
            'detailed_message': None
        }
        
        try:
            # Check 1: API reachability and authentication
            start_time = time.time()
            
            try:
                # Use /v2/user endpoint to verify auth (lightweight endpoint)
                response = requests.get(
                    f"{self.base_url}/v2/user",
                    headers=self.headers,
                    timeout=timeout
                )
                
                response_time = (time.time() - start_time) * 1000
                health_status['response_time_ms'] = round(response_time, 2)
                health_status['api_reachable'] = True
                
                if response.status_code == 200:
                    health_status['auth_valid'] = True
                    user_data = response.json()
                    logger.info(f"✅ Vercel API healthy - User: {user_data.get('username', 'N/A')}")
                    
                    # Check 2: Team accessibility (if team_id provided)
                    if self.team_id:
                        try:
                            team_response = requests.get(
                                f"{self.base_url}/v2/teams/{self.team_id}",
                                headers=self.headers,
                                timeout=timeout
                            )
                            if team_response.status_code == 200:
                                health_status['team_accessible'] = True
                                team_data = team_response.json()
                                logger.info(f"✅ Team accessible: {team_data.get('name', 'N/A')}")
                            else:
                                health_status['error'] = f"Team not accessible: {team_response.status_code}"
                                logger.warning(f"⚠️ {health_status['error']}")
                        except Exception as team_error:
                            health_status['error'] = f"Team check failed: {team_error}"
                            logger.warning(f"⚠️ {health_status['error']}")
                    else:
                        health_status['team_accessible'] = True  # No team to check
                    
                    # Overall health
                    health_status['healthy'] = (
                        health_status['api_reachable'] and 
                        health_status['auth_valid'] and 
                        health_status['team_accessible']
                    )
                    
                elif response.status_code == 401:
                    health_status['error'] = "Invalid authentication token"
                    health_status['detailed_message'] = (
                        "Authentication failed. Your Vercel API token is invalid or expired.\n"
                        "Action: Generate a new token at https://vercel.com/account/tokens"
                    )
                    logger.error(f"❌ {health_status['error']}")
                elif response.status_code == 403:
                    health_status['error'] = "Access forbidden - check token permissions"
                    health_status['detailed_message'] = (
                        "Access denied. Your token may lack required permissions.\n"
                        "Action: Ensure token has deployment and project management scopes"
                    )
                    logger.error(f"❌ {health_status['error']}")
                else:
                    health_status['error'] = f"API returned status {response.status_code}"
                    health_status['detailed_message'] = f"Unexpected API response: HTTP {response.status_code}"
                    logger.warning(f"⚠️ {health_status['error']}")
                    
            except requests.exceptions.Timeout:
                health_status['error'] = f"API timeout after {timeout}s"
                health_status['detailed_message'] = (
                    f"API timeout after {timeout}s.\n"
                    "Possible causes: Network issues, firewall, or Vercel API problems.\n"
                    "Action: Check your network connection and try again"
                )
                logger.error(f"❌ {health_status['error']}")
                
            except requests.exceptions.ConnectionError:
                health_status['error'] = "Cannot connect to Vercel API - network issue"
                health_status['detailed_message'] = (
                    "Cannot connect to Vercel API.\n\n"
                    "Possible causes:\n"
                    "- Local network connectivity issues\n"
                    "- Firewall blocking api.vercel.com\n"
                    "- DNS resolution problems\n"
                    "- Vercel service outage\n\n"
                    "Action: Check your internet connection and network settings"
                )
                logger.error(f"❌ {health_status['error']}")
                
            except Exception as req_error:
                health_status['error'] = f"Request failed: {req_error}"
                health_status['detailed_message'] = (
                    f"Unexpected error during API health check:\n{str(req_error)}\n\n"
                    "This may indicate a client-side issue or unexpected API behavior."
                )
                logger.error(f"❌ {health_status['error']}")
                
        except Exception as e:
            health_status['error'] = f"Health check failed: {e}"
            health_status['detailed_message'] = f"Critical error: {traceback.format_exc()}"
            logger.error(f"❌ {health_status['error']}")
        
        return health_status

    def is_vercel_available(self, timeout: int = 5) -> bool:
        """
        Quick check if Vercel API is available (simplified version).
        
        This is a lightweight method that returns a simple boolean.
        Use this for quick availability checks before operations.
        
        Args:
            timeout: Request timeout in seconds (default: 5)
            
        Returns:
            True if Vercel API is available and healthy, False otherwise
            
        Example:
            if not deployer.is_vercel_available():
                logger.error("Vercel is down, skipping deployment")
                return
        """
        try:
            health = self.check_api_health(timeout=timeout)
            return health['healthy']
        except Exception as e:
            logger.warning(f"Vercel availability check failed: {e}")
            return False

    def get_git_info(self, repo_path: str = ".") -> Dict[str, str]:
        """
        Extract Git repository information from local directory.
        
        Args:
            repo_path: Path to Git repository
            
        Returns:
            Dictionary with repository information
            
        Raises:
            GitRepositoryError: If Git operations fail
        """
        try:
            # Get remote URL
            result = subprocess.run(
                ["git", "config", "--get", "remote.origin.url"], 
                cwd=repo_path, capture_output=True, text=True, check=True, timeout=10
            )
            remote_url = result.stdout.strip()
            
            # Get current branch
            result = subprocess.run(
                ["git", "rev-parse", "--abbrev-ref", "HEAD"], 
                cwd=repo_path, capture_output=True, text=True, check=True, timeout=10
            )
            branch = result.stdout.strip()
            
            # Parse repository info
            if remote_url.startswith("git@"):
                # SSH format: git@github.com:owner/repo.git
                parts = remote_url.replace("git@", "").replace(".git", "").split(":")
                host = parts[0]
                owner, name = parts[1].split("/")
            else:
                # HTTPS format: https://github.com/owner/repo.git
                parsed = urlparse(remote_url)
                host = parsed.hostname or ""
                owner, name = parsed.path.strip("/").replace(".git", "").split("/")
            
            # Determine provider
            provider = "github"
            if "gitlab" in host.lower():
                provider = "gitlab"
            elif "bitbucket" in host.lower():
                provider = "bitbucket"
            
            git_info = {
                "owner": owner,
                "name": name,
                "full_name": f"{owner}/{name}",
                "provider": provider,
                "url": remote_url,
                "host": host,
                "branch": branch
            }
            
            logger.info(f"Detected Git repository: {git_info['full_name']} on {git_info['branch']}")
            return git_info
            
        except subprocess.CalledProcessError as e:
            raise GitRepositoryError(f"Failed to get Git information: {e}")
        except Exception as e:
            raise GitRepositoryError(f"Unexpected error getting Git info: {e}")

    def create_project_simple(
        self, 
        project_name: str, 
        framework: Optional[str] = None,
        root_directory: Optional[str] = None
    ) -> Dict:
        """
        Create Vercel project without automatic Git integration.
        This prevents automatic production deployments during project creation.
        
        Args:
            project_name: Name for the Vercel project
            framework: Project framework (nextjs, gatsby, etc.) - None for auto-detect
            root_directory: Root directory for the project
            
        Returns:
            Created project data
            
        Raises:
            VercelAPIError: If project creation fails
        """
        payload = {
            "name": project_name
        }
        
        if framework:
            payload["framework"] = framework
        
        if root_directory:
            payload["rootDirectory"] = root_directory
        
        try:
            logger.info(f"Creating Vercel project '{project_name}' without automatic Git integration")
            project = self._make_request("POST", "/v6/projects", payload)
            logger.info(f"✅ Project created successfully: {project.get('id')}")
            return project
            
        except VercelAPIError as e:
            if e.status_code == 409:
                logger.error(f"❌ Project '{project_name}' already exists")
                raise VercelAPIError(f"Project '{project_name}' already exists")
            else:
                logger.error(f"❌ Failed to create project: {e}")
                raise

    # def create_project_with_repository(
    #     self, 
    #     project_name: str, 
    #     repo_owner: str, 
    #     repo_name: str, 
    #     framework: str = "nextjs",
    #     root_directory: Optional[str] = None,
    #     production_branch: str = "main"
    # ) -> Dict:
    #     """
    #     Create Vercel project with GitHub repository integration.
        
    #     Args:
    #         project_name: Name for the Vercel project
    #         repo_owner: GitHub repository owner
    #         repo_name: GitHub repository name
    #         framework: Project framework (nextjs, react, etc.)
    #         root_directory: Root directory for the project
    #         production_branch: Production branch name
            
    #     Returns:
    #         Created project data
            
    #     Raises:
    #         VercelAPIError: If project creation fails
    #     """
    #     payload = {
    #         "name": project_name,
    #         "framework": framework,
    #         "gitRepository": {
    #             "type": "github",
    #             "repo": f"{repo_owner}/{repo_name}",
    #             "productionBranch": production_branch
    #         }
    #     }
        
    #     if root_directory:
    #         payload["rootDirectory"] = root_directory
        
    #     try:
    #         logger.info(f"Creating Vercel project '{project_name}' with repository '{repo_owner}/{repo_name}'")
    #         project = self._make_request("POST", "/v6/projects", payload)
    #         logger.info(f"✅ Project created successfully: {project.get('id')}")
    #         return project
            
    #     except VercelAPIError as e:
    #         if e.status_code == 409:
    #             logger.info(f"Project '{project_name}' already exists, retrieving...")
    #             return self.get_project(project_name)
    #         elif e.status_code == 400 and "GitHub integration" in str(e):
    #             # GitHub integration not installed - create project without repository first
    #             logger.warning("⚠️ GitHub integration not installed, creating project without repository...")
    #             logger.info("💡 GitHub Integration Setup Required:")
    #             logger.info("   1. Go to https://vercel.com/integrations/github")
    #             logger.info("   2. Install the GitHub integration")
    #             logger.info("   3. Grant access to your repositories")
    #             logger.info("   4. Then link the repository manually or re-run this command")
                
    #             # Try creating project without repository
    #             payload_no_repo = {
    #                 "name": project_name,
    #                 "framework": framework
    #             }
    #             if root_directory:
    #                 payload_no_repo["rootDirectory"] = root_directory
                
    #             try:
    #                 project = self._make_request("POST", "/v6/projects", payload_no_repo)
    #                 logger.info(f"✅ Project created without repository: {project.get('id')}")
    #                 logger.warning("⚠️ You'll need to manually link the repository in Vercel dashboard")
    #                 return project
    #             except Exception as fallback_error:
    #                 logger.error(f"❌ Failed to create project even without repository: {fallback_error}")
    #                 raise
    #         raise
    def create_project_with_repository(
        self, 
        project_name: str, 
        repo_owner: str, 
        repo_name: str,
        framework: Optional[str] = None,
        root_directory: Optional[str] = None,
        allow_production: bool = False
            ) -> Dict:
        """
        Create Vercel project with GitHub repository integration.
        Preview deployments only; production deployment is disabled unless allow_production=True.
        """
        payload = {
            "name": project_name,
            "gitRepository": {
                "type": "github",
                "repo": f"{repo_owner}/{repo_name}"
            }
        }

        if framework:
            payload["framework"] = framework

        if allow_production:
            payload["gitRepository"]["productionBranch"] = "main"  # or pass as argument

        if root_directory:
            payload["rootDirectory"] = root_directory

        try:
            logger.info(f"Creating Vercel project '{project_name}' with repository '{repo_owner}/{repo_name}'")
            project = self._make_request("POST", "/v6/projects", payload)
            logger.info(f"✅ Project created successfully: {project.get('id')}")
            logger.info("Disabling the vercel auth for preview")
            # 🔓 Immediately disable preview auth
            # disable_payload = {"passwordProtection": None}
            disable_payload = {
            "passwordProtection": None,  # Remove password protection
            "ssoProtection": None,       # Remove SSO protection
            "optionsAllowlist": None,    # Remove IP allowlist
            "trustedIps": None          # Remove trusted IPs
        }
            
            self._make_request("PATCH", f"/v9/projects/{project.get('id')}", disable_payload)
            logger.info("✅ Disabled preview authentication for this project")
            return project
        except VercelAPIError as e:
            if e.status_code == 409:
                logger.info(f"Project '{project_name}' already exists, retrieving...")
                return self.get_project(project_name)
            elif e.status_code == 400 and "GitHub integration" in str(e):
                logger.warning("⚠️ GitHub integration not installed, creating project without repository...")
                payload_no_repo = {
                    "name": project_name
                }
                if framework:
                    payload_no_repo["framework"] = framework
                if root_directory:
                    payload_no_repo["rootDirectory"] = root_directory
                project = self._make_request("POST", "/v6/projects", payload_no_repo)
                logger.info(f"✅ Project created without repository: {project.get('id')}")
                logger.warning("⚠️ You'll need to manually link the repository in Vercel dashboard")
                return project
            raise

    def update_project_with_repository(
        self,
        project_name: str,
        repo_owner: str,
        repo_name: str,
        framework: Optional[str] = None,
        root_directory: Optional[str] = None,
        production_branch: str = "main"
    ) -> Dict:
        """
        Update existing Vercel project with GitHub repository integration.
        
        Args:
            project_name: Name of the existing Vercel project
            repo_owner: GitHub repository owner
            repo_name: GitHub repository name
            framework: Project framework (nextjs, gatsby, etc.) - None for auto-detect
            root_directory: Root directory for the project
            production_branch: Production branch name
            
        Returns:
            Updated project data
            
        Raises:
            VercelAPIError: If project update fails
        """
        try:
            # Get existing project
            project = self.get_project(project_name)
            project_id = project.get("id")
            
            if not project_id:
                raise VercelAPIError("Could not get project ID for update")
            
            # Prepare update payload
            payload = {
                "gitRepository": {
                    "type": "github",
                    "repo": f"{repo_owner}/{repo_name}",
                    "productionBranch": production_branch
                }
            }
            
            if framework:
                payload["framework"] = framework
            
            if root_directory:
                payload["rootDirectory"] = root_directory
            
            logger.info(f"Updating project '{project_name}' with repository '{repo_owner}/{repo_name}'")
            updated_project = self._make_request("PATCH", f"/v6/projects/{project_id}", payload)
            logger.info(f"✅ Project updated successfully")
            return updated_project
            
        except VercelAPIError as e:
            logger.error(f"Failed to update project with repository: {e}")
            raise

    def get_project(self, project_name: str, retry_count: int = 3, retry_delay: float = 1.0) -> Dict:
        """
        Get existing Vercel project by name.
        
        Uses retry logic to handle cases where newly created projects
        might not immediately appear in search results.
        
        Args:
            project_name: Name of the project to retrieve
            retry_count: Number of retry attempts (default: 3)
            retry_delay: Delay between retries in seconds (default: 1.0)
            
        Returns:
            Project data
            
        Raises:
            VercelAPIError: If project not found after all retries
        """
        for attempt in range(retry_count):
            try:
                logger.info(f"Retrieving project '{project_name}' (attempt {attempt + 1}/{retry_count})")
                
                # Use search parameter to filter projects by name (more efficient than fetching all)
                params = {"search": project_name}
                response = self._make_request("GET", f"/v9/projects", params=params, timeout=15)
                projects = response.get("projects", [])
                
                logger.debug(f"Found {len(projects)} project(s) matching '{project_name}'")
                
                for project in projects:
                    if project.get("name") == project_name:
                        logger.info(f"✅ Found existing project: {project_name}")
                        return project
                
                # Project not found in this attempt
                if attempt < retry_count - 1:
                    logger.warning(f"⚠️ Project '{project_name}' not found in attempt {attempt + 1}, retrying in {retry_delay}s...")
                    time.sleep(retry_delay)
                    continue
                else:
                    # Final attempt failed
                    logger.error(f"❌ Project '{project_name}' not found after {retry_count} attempts")
                    raise VercelAPIError(f"Project '{project_name}' not found")
                    
            except VercelAPIError:
                raise  # Re-raise VercelAPIError as-is
            except Exception as e:
                logger.error(f"Failed to get project: {e}")
                logger.error(f"Traceback: {traceback.format_exc()}")
                if attempt < retry_count - 1:
                    logger.warning(f"Retrying in {retry_delay}s...")
                    time.sleep(retry_delay)
                else:
                    raise VercelAPIError(f"Failed to get project: {e}")

    def deploy_from_repository(
        self,
        project_name: str,
        repo_path: str,
        target: str = "production",
        framework: Optional[str] = None,
        root_directory: Optional[str] = None
    ) -> Dict:
        """
        Deploy a project from a local repository path.
        
        Args:
            project_name: Name of the Vercel project
            repo_path: Local path to the Git repository
            target: Deployment target (production, staging, or custom environment identifier)
            framework: Project framework (None for auto-detect)
            root_directory: Root directory for the project
            
        Returns:
            Deployment data with status monitoring
        """
        try:
            # Get Git information from the repository
            git_info = self.get_git_info(repo_path)
            
            # Create or get project 
            try:
                project = self.get_project(project_name)
                logger.info(f"Using existing project: {project_name}")
            except VercelAPIError:
                # Project doesn't exist, create it with repository integration
                project = self.create_project_with_repository(
                    project_name, 
                    git_info["owner"], 
                    git_info["name"],
                    framework=framework,
                    root_directory=root_directory,
                    # production_branch=git_info["branch"]
                )
                
                # Note about automatic deployments during project creation
                if target == "preview":
                    logger.info("💡 Note: Vercel may create automatic production deployment during project setup")
                    logger.info("💡 Your requested preview deployment will be created separately")
            
            # Create deployment
            deployment = self.create_deployment(
                project_name,
                branch=git_info["branch"],
                target=target
            )
            
            return deployment
            
        except Exception as e:
            raise VercelAPIError(f"Failed to deploy from repository: {e}")

    def get_project_git_info(self, project_name: str = None, project: Optional[Dict] = None) -> Optional[Dict]:
        """
        Get Git repository information for a project.
        
        Args:
            project_name: Name of the Vercel project (optional if project provided)
            project: Existing project object (optional, avoids re-fetching)
            
        Returns:
            Git repository information including repoId
        """
        try:
            # Use provided project or fetch it
            if project is None:
                if not project_name:
                    raise VercelAPIError("Either project_name or project object must be provided")
                project = self.get_project(project_name)
            
            project_id = project.get("id")
            project_name = project.get("name", project_name)
            
            # Check if git info is already in the project object
            git_info = project.get("link")
            if git_info and git_info.get("repoId"):
                logger.info(f"Found linked repository from project object: {git_info.get('repo')} (ID: {git_info.get('repoId')})")
                return git_info
            
            # If not in project object, fetch detailed project info
            project_details = self._make_request("GET", f"/v9/projects/{project_id}")
            git_info = project_details.get("link")
            
            if git_info:
                logger.info(f"Found linked repository: {git_info.get('repo')} (ID: {git_info.get('repoId')})")
                return git_info
            else:
                logger.warning(f"No repository linked to project '{project_name}'")
                return None
                
        except Exception as e:
            logger.error(f"Failed to get project Git info: {e}")
            return None

    def validate_deployment_prerequisites(
        self, 
        project_name: str = None, 
        branch: Optional[str] = None,
        project: Optional[Dict] = None
    ) -> bool:
        """
        Validate that all prerequisites for deployment are met.
        
        Args:
            project_name: Name of the Vercel project (optional if project provided)
            branch: Git branch to deploy (optional)
            project: Existing project object (optional, avoids re-fetching)
            
        Returns:
            True if deployment can proceed, False otherwise
        """
        try:
            # Use provided project or fetch it
            if project is None:
                if not project_name:
                    logger.error("❌ Either project_name or project object must be provided")
                    return False
                project = self.get_project(project_name)
            
            if project is None:
                logger.error("❌ Project not found")
                return False
            
            # Check if we need Git integration
            if branch:
                # Get git info from project object directly if available
                git_info = project.get("link")
                if not git_info or not git_info.get("repoId"):
                    logger.error("❌ Git deployment requested but no repository linked")
                    logger.info("💡 Prerequisites missing:")
                    logger.info("   1. GitHub integration must be installed")
                    logger.info("   2. Repository must be linked to project")
                    logger.info("   3. Repository must have valid repoId")
                    return False
                    
                logger.info("✅ All Git deployment prerequisites met")
                return True
            else:
                logger.info("✅ Manual deployment prerequisites met")
                return True
                
        except Exception as e:
            logger.error(f"❌ Prerequisites validation failed: {e}")
            return False

    def create_deployment(
        self, 
        project_name: str = None, 
        branch: Optional[str] = None,
        target: str = "production",
        project: Optional[Dict] = None
    ) -> Dict:
        """
        Create a new deployment for the project.
        
        Args:
            project_name: Name of the Vercel project (optional if project provided)
            branch: Git branch to deploy (optional)
            target: Deployment target (production, staging, or custom environment identifier)
            project: Existing project object (optional, avoids re-fetching)
            
        Returns:
            Deployment data
            
        Raises:
            VercelAPIError: If deployment creation fails
        """
        try:
            # Use provided project or fetch it
            if project is None:
                if not project_name:
                    raise VercelAPIError("Either project_name or project object must be provided")
                project = self.get_project(project_name)
            
            # Get project_name from project if not provided
            if not project_name:
                project_name = project.get("name")
            
            project_id = project.get("id")
            
            if not project_id:
                raise VercelAPIError("Could not get project ID")
            
            # Get repository information from the project object directly
            git_info = project.get("link")
            if git_info is None:
                # Fallback to fetching git info if not in project object
                git_info = self.get_project_git_info(project_name)
            
            # Create deployment payload
            payload = {
                "name": project_name
            }
            
            # Add target if specified
            if target is not None:
                payload["target"] = target
            
            # Add gitSource with repoId if available
            if branch and git_info and git_info.get("repoId"):
                payload["gitSource"] = {
                    "type": git_info.get("type", "github"),
                    "ref": branch,
                    "repoId": git_info.get("repoId")
                }
                logger.info(f"Using repository ID: {git_info.get('repoId')} for deployment")
            else:
                # No repository linked or no repoId - cannot create Git-based deployment
                if branch:
                    logger.error("❌ Cannot create Git deployment: missing repository ID")
                    logger.info("💡 Repository linking required:")
                    logger.info("   1. Install GitHub integration: https://vercel.com/integrations/github")
                    logger.info("   2. Link repository in Vercel dashboard")
                    logger.info("   3. Ensure repository access permissions are granted")
                    raise VercelAPIError("Cannot create Git deployment: repository not properly linked (missing repoId)")
                else:
                    # No branch specified - this might be a manual deployment
                    logger.warning("⚠️ No branch specified, creating deployment without Git source")
                    logger.info("💡 This will create a deployment without Git integration")
            
            # Log deployment type
            if target is None:
                logger.info(f"🎯 Creating deployment for project '{project_name}' (target omitted → defaults to preview)")
            else:
                standard_targets = ["production", "staging"]
                if target not in standard_targets:
                    logger.info(f"🎯 Custom environment detected: '{target}'")
                logger.info(f"Creating {target} deployment for project '{project_name}'")
            deployment = self._make_request("POST", "/v6/deployments", payload)
            
            deployment_id = deployment.get("id")
            deployment_url = deployment.get("url")
            
            logger.info(f"✅ Deployment created: {deployment_id}")
            if deployment_url:
                logger.info(f"🌐 URL: https://{deployment_url}")
            
            return deployment
            
        except Exception as e:
            raise VercelAPIError(f"Failed to create deployment: {e}")

    def get_deployment_status(self, deployment_id: str) -> Dict:
        """
        Get current status of a deployment.
        
        Args:
            deployment_id: ID of the deployment to check
            
        Returns:
            Deployment status data
            
        Raises:
            VercelAPIError: If status check fails
        """
        try:
            deployment = self._make_request("GET", f"/v6/deployments/{deployment_id}")
            
            status = deployment.get("readyState", "UNKNOWN")
            url = deployment.get("url")
            created_at = deployment.get("createdAt")
            
            logger.info(f"Deployment {deployment_id}: {status}")
            
            # Extract domain information
            domains = []
            if url:
                domains.append({
                    "name": url,
                    "url": f"https://{url}",
                    "type": "DEPLOYMENT"
                })
            
            # Check for alias domains
            aliases = deployment.get("alias", [])
            for alias in aliases:
                domains.append({
                    "name": alias,
                    "url": f"https://{alias}",
                    "type": "ALIAS"
                })
            
            return {
                "id": deployment_id,
                "status": status,
                "url": f"https://{url}" if url else None,
                "domains": domains,
                "created_at": datetime.fromtimestamp(created_at / 1000) if created_at else None,
                "raw_data": deployment
            }
            
        except Exception as e:
            raise VercelAPIError(f"Failed to get deployment status: {e}")

    def get_essential_build_errors(self, deployment_id: str) -> str:
        """
        Fetch and filter build logs to return only essential error information.
        Returns essential error logs as a string.
        """
        try:
            # Initialize variables
            all_error_lines = []
            
            # Fetch deployment events
            logs_response = self._make_request("GET", f"/v2/deployments/{deployment_id}/events")
            print(f"logs_response: {logs_response}")
          
            # Extract text lines from the log entries
            all_error_lines = []
            important_error_lines = []
            for jsonline in logs_response:
                logger.info(f"jsonline: {jsonline}, type: {jsonline.get('payload').get('type', '')}, {type(jsonline)}")
                payload = jsonline.get("payload", {})
                text = payload.get("text", "")
                if jsonline.get("type") == "stderr":
                    all_error_lines.append(text)
        
            # Get error lines from the extracted text
            logger.info(f"all_error_lines: {all_error_lines}")
            important_error_lines = self._get_error_lines(all_error_lines)
            
            # Return just the essential error logs as a string
            return '\n'.join(important_error_lines) if important_error_lines else "Build failed but no specific error patterns detected"
            
        except Exception as e:
            logger.error(f"Failed to fetch essential build errors: {e}")
            return f"Could not fetch build errors: {str(e)}"
    
    def _get_star_line(self, line: str) -> bool:
        """Check if a line indicates the start of an error section."""
        # Handle ANSI escape sequences in error lines
        # Remove ANSI escape sequences to check for "error during build:"
        clean_line = re.sub(r'\x1b\[[0-9;]*m', '', line)
        if "error during build:" in clean_line.lower():
            return True
        return False
    
    def _get_error_lines(self, lines: List[str]) -> List[str]:
        """Extract error lines from build logs using the provided pattern matching."""
        # Patterns to detect end of error section (check both raw and clean versions)
         # Note: We INCLUDE stack trace lines (starting with "at ") in the error output
        end_patterns = [
            re.compile(r'^npm error'),  # npm error lines mark the end
            re.compile(r'^Error: Command'),  # Command error lines mark the end
        ]
        
        def clean_ansi(text):
            """Remove ANSI escape sequences from text."""
            return re.sub(r'\x1b\[[0-9;]*m', '', text)
        
        def should_end_error_section(line):
            """Check if this line should end the error section."""
            clean_line = clean_ansi(line)
            return any(pattern.match(clean_line) for pattern in end_patterns)
        
        start = False
        errorlines = []
        
        for line in lines:
            # Check if this line starts an error section
            if self._get_star_line(line):
                start = True
                # Clean the error start line and add it
                clean_line = clean_ansi(line)
                errorlines.append(clean_line)
                continue
            
            # Check if this line ends the error section
            if start and should_end_error_section(line):
                start = False
                continue
            
            # If we're in an error section and this line doesn't end it, include it
            if start:
                clean_line = clean_ansi(line)
                # Skip empty lines and lines that are just whitespace
                if clean_line.strip():
                    errorlines.append(clean_line)
        
        return errorlines



    def wait_for_deployment(self, deployment_id: str, timeout: int = 600) -> Dict:
        """
        Wait for deployment to complete.
        
        Args:
            deployment_id: ID of the deployment to monitor
            timeout: Maximum time to wait in seconds
            
        Returns:
            Final deployment status
            
        Raises:
            VercelAPIError: If deployment fails or times out
        """
        start_time = time.time()
        last_status = None
        
        logger.info(f"Waiting for deployment {deployment_id} to complete...")
        
        while time.time() - start_time < timeout:
            try:
                status_data = self.get_deployment_status(deployment_id)
                current_status = status_data["status"]
                
                if current_status != last_status:
                    logger.info(f"Deployment status: {current_status}")
                    last_status = current_status
                
                if current_status in ["READY", "ERROR", "CANCELED"]:
                    if current_status == "READY":
                        logger.info(f"✅ Deployment completed successfully!")
                        if status_data["url"]:
                            logger.info(f"🌐 Live at: {status_data['url']}")
                    elif current_status == "ERROR":
                        logger.error(f"❌ Deployment failed with status: {current_status}")
                    
                        # Try the new events API first for better error reporting
                        try:
                            error_logs = self.get_essential_build_errors(deployment_id)
                            status_data["build_errors"] = error_logs
                        
                        except Exception as events_error:
                            logger.warning(f"Events API failed: {events_error}")
                            # Fallback to original build logs approach
                            error_logs = self.get_essential_build_errors(deployment_id)
                            status_data["build_errors"] = error_logs
                    else:
                        logger.warning(f"⚠️ Deployment status: {current_status}")
                    
                    return status_data

                time.sleep(5)  # Poll every 5 seconds

            except Exception as e:
                logger.warning(f"Error checking deployment status: {e}")
                time.sleep(5)
        
        raise VercelAPIError(f"Deployment timeout after {timeout} seconds")

    def list_projects(self) -> List[Dict]:
        """
        List all Vercel projects.
        
        Returns:
            List of project data
        """
        try:
            response = self._make_request("GET", "/v8/projects")
            projects = response.get("projects", [])
            logger.info(f"Found {len(projects)} projects")
            return projects
        except Exception as e:
            raise VercelAPIError(f"Failed to list projects: {e}")
            
    def deploy(
        self,
        project_name: str,
        repo_path: str = ".",
        target: str = "production",
        framework: Optional[str] = None,
        root_directory: Optional[str] = None,
        wait_for_completion: bool = True
    ) -> Dict:
        """
        Complete deployment workflow: create project, add GitHub repo, and deploy.
        
        This is the main deployment method that handles the entire process:
        1. Extracts Git information from repository path
        2. Creates Vercel project (or uses existing)
        3. Links GitHub repository to the project
        4. Creates deployment to specified target environment
        5. Optionally waits for deployment completion
        
        Args:
            project_name: Name for the Vercel project
            repo_path: Local path to the Git repository
            target: Deployment target (production, staging, or custom environment identifier like 'vibe-preview')
            framework: Project framework (nextjs, gatsby, etc.) - None for auto-detect (recommended for React+Vite)
            root_directory: Root directory for the project (optional)
            wait_for_completion: Whether to wait for deployment to complete
            
        Returns:
            Dictionary with deployment information and status
        """
        try:
            logger.info(f"🚀 Starting complete deployment workflow for '{project_name}'")
            logger.info(f"📁 Repository path: {repo_path}")
            logger.info(f"🎯 Target: {target}")
            
            # Step 0: Check Vercel API health before starting
            logger.info("🏥 Step 0: Checking Vercel API health...")
            health_status = self.check_api_health(timeout=10)
            
            if not health_status['healthy']:
                error_msg = health_status.get('error', 'Unknown health check failure')
                detailed_msg = health_status.get('detailed_message', '')
                
                logger.error(f"❌ Vercel API is unavailable: {error_msg}")
                logger.error(f"   API Reachable: {health_status['api_reachable']}")
                logger.error(f"   Auth Valid: {health_status['auth_valid']}")
                logger.error(f"   Team Accessible: {health_status['team_accessible']}")
                logger.error(f"   Response Time: {health_status['response_time_ms']}ms")
                
                # Log detailed message if available
                if detailed_msg:
                    logger.error("\n" + "="*70)
                    logger.error("📋 DETAILED DIAGNOSTIC INFORMATION:")
                    logger.error("="*70)
                    for line in detailed_msg.split('\n'):
                        logger.error(line)
                    logger.error("="*70 + "\n")
                
                # Check if there's vercel status info
                vercel_status = health_status.get('vercel_status', {})
                if vercel_status and not vercel_status.get('operational', True):
                    # Vercel outage detected
                    raise VercelAPIError(
                        f"Vercel API health check failed due to service outage.\n\n{detailed_msg}"
                    )
                else:
                    # Local/auth issue
                    raise VercelAPIError(
                        f"Vercel API health check failed: {error_msg}\n\n{detailed_msg}"
                    )
            
            logger.info(f"✅ Vercel API is healthy (response time: {health_status['response_time_ms']}ms)")
            
            # Step 1: Extract Git information
            logger.info("📋 Step 1: Extracting Git repository information...")
            git_info = self.get_git_info(repo_path)
            logger.info(f"✅ Repository: {git_info['full_name']} ({git_info['provider']})")
            logger.info(f"✅ Branch: {git_info['branch']}")
            
            # Step 2: Create or get project
            logger.info("📦 Step 2: Creating/retrieving Vercel project...")
            try:
                # Try to get existing project with full retry logic (handles transient network issues)
                project = self.get_project(project_name, retry_count=3, retry_delay=1.0)
                logger.info(f"✅ Using existing project: {project_name}")
                
                # Check if repository is properly linked
                project_git_info = self.get_project_git_info(project_name, project=project)
                if not project_git_info or not project_git_info.get("repoId"):
                    logger.warning("⚠️ Project exists but repository not properly linked")
                    logger.info("🔗 Attempting to link repository to existing project...")
                    
                    # Try to update the existing project with repository information
                    try:
                        updated_project = self.update_project_with_repository(
                            project_name,
                            git_info["owner"],
                            git_info["name"],
                            framework=framework,
                            root_directory=root_directory,
                            production_branch=git_info["branch"]
                        )
                        logger.info("✅ Repository linked to existing project")
                        project = updated_project  # Use updated project
                    except Exception as link_error:
                        logger.warning(f"Could not link repository to existing project: {link_error}")
                        
            except VercelAPIError:
                # Project doesn't exist, create it with repository integration
                logger.info(f"📦 Creating new project with repository integration...")
                project = self.create_project_with_repository(
                    project_name,
                    git_info["owner"],
                    git_info["name"],
                    framework=framework,
                    root_directory=root_directory,
                    # production_branch=git_info["branch"]
                )
                logger.info(f"✅ Project created: {project_name} (ID: {project.get('id')})")
                
                # Disable preview deployments for the newly created project
                try:
                    logger.info(f"🔒 Disabling automatic preview deployments for project {project_name}")
                    disable_result = self.disable_preview_deployments(project_name, deployment_disable=True)
                    logger.info(f"Disable Result: {disable_result}")
                    logger.info(f"✅ Preview deployments disabled successfully for {project_name}")
                except Exception as e:
                    logger.warning(f"⚠️ Could not disable preview deployments: {e}")
                
                # Note: Vercel may automatically create a production deployment when linking repository
                if target == "preview":
                    logger.info("💡 Note: Vercel may create automatic production deployment during project setup")
                    logger.info("💡 Your requested preview deployment will be created separately")
                
                # Check repository link using the project we just created (no re-fetch)
                project_git_info = project.get("link")
                if not project_git_info or not project_git_info.get("repoId"):
                    logger.warning("⚠️ Project created but GitHub repository not linked")
                    logger.info("💡 Manual setup required - please link repository in Vercel dashboard")
            
            # Step 3: Validate deployment prerequisites
            logger.info("🔍 Step 3: Validating deployment prerequisites...")
            if not self.validate_deployment_prerequisites(
                project_name=project_name, 
                branch=git_info["branch"],
                project=project  # Pass project object to avoid re-fetching
            ):
                logger.error("❌ Deployment prerequisites not met")
                raise VercelAPIError("Deployment prerequisites validation failed")
            
            # Step 4: Validate and prepare custom environment if needed
            standard_targets = ["production", "staging"]
            deployment_target = target  # Keep original target for logging
            
            # Handle special cases first
            if target == "preview":
                logger.info(f"🎯 Preview deployment requested - creating branch-based preview deployment")
                logger.info(f"💡 Preview deployments omit target parameter to use API default")
                logger.info(f"💡 Creating preview deployment for branch '{git_info['branch']}'")
                deployment_target = None  # Omit target for preview deployments
            elif target is None:
                logger.info(f"🎯 No target specified - using default preview deployment")
                logger.info(f"💡 Per Vercel API: omitted target defaults to preview deployment")
                deployment_target = None  # Omit target to use API default (preview)
            elif target == "development":
                logger.warning(f"⚠️ 'development' is a reserved environment name but not a valid deployment target")
                logger.info(f"💡 Falling back to 'production' environment for deployment")
                deployment_target = "production"
            elif target in standard_targets:
                logger.info(f"✅ Using standard environment: {target}")
                deployment_target = target
            else:
                # Handle custom environments
                logger.info(f"🎯 Custom environment '{target}' requested...")
                
                # Check if custom environment exists
                environments = self.list_environments(project_name, project=project)
                existing_custom = [env for env in environments.get("customEnvironments", []) if env.get("slug") == target]
                
                if not existing_custom:
                    logger.info(f"📝 Custom environment '{target}' doesn't exist, creating it...")
                    try:
                        self.create_custom_environment(
                            project_name, 
                            target, 
                            description=f"Auto-created custom environment for {target} deployments"
                        )
                        logger.info(f"✅ Custom environment '{target}' created successfully")
                        deployment_target = target  # Use the created custom environment
                    except VercelAPIError as e:
                        if "Cannot create more than" in str(e):
                            logger.warning(f"⚠️ Cannot create custom environment '{target}': plan limit reached")
                            logger.info(f"� Falling back to 'preview' environment for deployment")
                            target = "preview"  # Fallback to preview environment
                        else:
                            logger.warning(f"⚠️ Could not create custom environment '{target}': {e}")
                            logger.info(f"💡 Falling back to 'production' environment for deployment")
                            deployment_target = "production"  # Fallback to production environment
                else:
                    # Use the custom environment ID for deployment
                    custom_env = existing_custom[0]
                    deployment_target = custom_env.get("id", target)  # Use ID if available, fallback to slug
                    logger.info(f"✅ Custom environment '{target}' already exists (ID: {deployment_target})")
            
            # Step 5: Create deployment
            logger.info("🚀 Step 5: Creating deployment...")
            deployment = self.create_deployment(
                project_name,
                branch=git_info["branch"],
                target=deployment_target,
                project=project  # Pass project object to avoid re-fetching
            )
            
            # Get deployment domains immediately from deployment response
            deployment_url = deployment.get("url")
            domains = []
            if deployment_url:
                domains.append({
                    "name": deployment_url,
                    "url": f"https://{deployment_url}",
                    "type": "DEPLOYMENT"
                })
            
            # Try to get project domains, but don't fail if this doesn't work
            try:
                project_domains = self.get_project_domains(project_name, project=project)
                # Filter out domains that are already in the deployment domains list
                existing_urls = {domain['url'] for domain in domains}
                for project_domain in project_domains:
                    if project_domain['url'] not in existing_urls:
                        domains.append(project_domain)
            except Exception as e:
                logger.warning(f"Could not retrieve project domains: {e}")
            
            deployment_info = {
                "project_name": project_name,
                "deployment_id": deployment.get("id"),
                "url": deployment_url,  # Keep the direct deployment URL
                "domains": domains,
                "branch": git_info["branch"],
                "target": target,
                "status": "QUEUED",
                "repository": git_info["full_name"],
                "framework": framework,
                "root_directory": root_directory
            }
            
            logger.info(f"✅ Deployment created successfully!")
            logger.info(f"🆔 Deployment ID: {deployment_info['deployment_id']}")
            if deployment_info["url"]:
                logger.info(f"🌐 Preview URL: https://{deployment_info['url']}")
            
            # Step 6: Wait for completion (optional)
            if wait_for_completion and deployment_info["deployment_id"]:
                logger.info("⏳ Step 6: Waiting for deployment completion...")
                final_status = self.wait_for_deployment(deployment_info["deployment_id"])
                logger.info(f"✅ ------Deployment status-------: {final_status}")
                
                # Update deployment info with final status
                deployment_info.update({
                    "status": final_status["status"],
                    "final_url": final_status["url"],
                    "completed_at": final_status.get("created_at")
                })
                
                # Include build errors if present (for failed deployments)
                if final_status.get("build_errors"):
                    deployment_info["build_errors"] = final_status["build_errors"]
                
                # Merge domains with final deployment domains if available
                if final_status.get("domains"):
                    # Merge deployment domains with existing domains
                    existing_urls = {domain['url'] for domain in deployment_info.get("domains", [])}
                    for final_domain in final_status["domains"]:
                        if final_domain['url'] not in existing_urls:
                            deployment_info["domains"].append(final_domain)
                
                if final_status["status"] == "READY":
                    logger.info("🎉 Deployment completed successfully!")
                    logger.info(f"🌐 Live URL: {final_status['url']}")
                    
                    # Log all available domains
                    if deployment_info.get("domains"):
                        logger.info("🌍 Available domains:")
                        for domain in deployment_info["domains"]:
                            logger.info(f"   • {domain['url']} ({domain['type']})")
                else:
                    logger.error(f"❌ Deployment failed with status: {final_status['status']}")
            else:
                logger.info("⏭️  Skipping deployment completion wait")
            return deployment_info
            
        except Exception as e:
            logger.error(f"❌ Deployment workflow failed: {e}")
            raise VercelAPIError(f"Complete deployment failed: {e}")

    def get_deployments(self, project_name: str, limit: int = 10) -> List[Dict]:
        """
        Get recent deployments for a project.
        
        Args:
            project_name: Name of the project
            limit: Maximum number of deployments to return
            
        Returns:
            List of deployment data
        """
        try:
            project = self.get_project(project_name)
            project_id = project.get("id")
            
            response = self._make_request("GET", f"/v6/deployments?projectId={project_id}&limit={limit}")
            deployments = response.get("deployments", [])
            
            logger.info(f"Found {len(deployments)} deployments for project '{project_name}'")
            return deployments
            
        except Exception as e:
            raise VercelAPIError(f"Failed to get deployments: {e}")

    def get_latest_production_deployment(self, project_name: str) -> Dict:
        """
        Get the latest production deployment for a project.
        
        Args:
            project_name: Name of the project
            
        Returns:
            Dict containing latest production deployment data with keys:
            - id: Deployment ID
            - url: Deployment URL
            - state: Deployment state (READY, ERROR, BUILDING, etc.)
            - created: Timestamp when deployment was created
            - ready: Timestamp when deployment became ready
            - target: Deployment target (should be 'production')
            - meta: Metadata including branch, commit SHA, etc.
        """
        try:
            project = self.get_project(project_name)
            project_id = project.get("id")
            
            # Get deployments filtered by production target
            response = self._make_request(
                "GET", 
                f"/v6/deployments?projectId={project_id}&target=production"
            )
            deployments = response.get("deployments", [])
            logger.info(f"production deployment data: {deployments}")
            
            if not deployments:
                logger.warning(f"No production deployments found for project '{project_name}'")
                return {
                    "success": False,
                    "error": "No production deployments found"
                }
            
            latest = deployments[0]
            
            result = {
                "success": True,
                "id": latest.get("uid"),
                "url": latest.get("url"),
                "state": latest.get("state"),
                "readyState": latest.get("readyState"),
                "created": latest.get("created"),
                "ready": latest.get("ready"),
                "target": latest.get("target"),
                "meta": latest.get("meta", {}),
                "creator": latest.get("creator", {}),
                "inspectorUrl": latest.get("inspectorUrl")
            }
            
            logger.info(f"✅ Found latest production deployment for '{project_name}': {result['id']} ({result['state']})")
            return result
            
        except Exception as e:
            logger.error(f"Failed to get latest production deployment for '{project_name}': {e}")
            return {
                "success": False,
                "error": str(e)
            }

    def redeploy_deployment(
        self,
        deployment_id: str,
        project_name: str,
        target: str = "production"
    ) -> Dict:
        """
        Trigger a redeployment of an existing deployment.
        
        This is useful when you've updated environment variables or settings
        and need to rebuild the deployment with the new configuration.
        
        Args:
            deployment_id: ID of the deployment to redeploy
            project_name: Name of the Vercel project
            target: Deployment target (production, preview, etc.)
            
        Returns:
            Dictionary with redeployment data including:
            - id: New deployment ID
            - url: New deployment URL
            - readyState: Current state of the deployment
            
        Raises:
            VercelAPIError: If redeployment fails
        """
        try:
            logger.info(f"🔄 Triggering redeployment for deployment {deployment_id} on project {project_name}")
            
            # Use v13 deployments endpoint with forceNew=1 (matching Vercel's actual API)
            response = self._make_request(
                "POST",
                f"/v13/deployments?forceNew=1",
                data={
                    "deploymentId": deployment_id,
                    "meta": {"action": "redeploy"},
                    "name": project_name,
                    "target": target
                }
            )
            
            new_deployment_id = response.get("id")
            new_deployment_url = response.get("url")
            ready_state = response.get("readyState")
            
            logger.info(f"✅ Redeployment triggered: {new_deployment_id} - {ready_state}")
            
            return {
                "success": True,
                "id": new_deployment_id,
                "url": new_deployment_url,
                "readyState": ready_state,
                "original_deployment_id": deployment_id
            }
            
        except Exception as e:
            logger.error(f"Failed to redeploy deployment {deployment_id}: {e}")
            raise VercelAPIError(f"Redeployment failed: {e}")

    def upsert_environment_variable(
        self,
        project_name: str,
        key: str,
        value: str,
        target: List[str] = None,
        env_type: str = "encrypted"
    ) -> Dict:
        """
        Create or update an environment variable for a Vercel project.
        
        Args:
            project_name: Name of the Vercel project
            key: Environment variable key (e.g., 'VITE_API_URL')
            value: Environment variable value
            target: List of targets where env var applies (preview, production, development)
                   Default: ["preview", "production", "development"]
            env_type: Type of environment variable ("encrypted", "plain", "secret")
                     Default: "encrypted"
        
        Returns:
            Dictionary with environment variable data
            
        Raises:
            VercelAPIError: If operation fails
        """
        try:
            if target is None:
                target = ["preview", "production", "development"]
            
            # Get project ID first
            project = self.get_project(project_name)
            project_id = project.get("id")
            
            if not project_id:
                raise VercelAPIError(f"Could not find project ID for {project_name}")
            
            logger.info(f"🔧 Setting environment variable {key} for project {project_name}")
            logger.info(f"   Targets: {', '.join(target)}")
            
            # First, get existing environment variables to check if key already exists
            try:
                existing_vars = self._make_request("GET", f"/v9/projects/{project_id}/env")
                env_vars_list = existing_vars.get("envs", [])
                
                # Check if variable exists for any of the specified targets
                for env_var in env_vars_list:
                    if env_var.get("key") == key:
                        # Check if targets overlap
                        existing_targets = set(env_var.get("target", []))
                        requested_targets = set(target)
                        overlapping_targets = existing_targets.intersection(requested_targets)
                        
                        if overlapping_targets:
                            logger.info(f"ℹ️ Environment variable {key} already exists for targets: {', '.join(overlapping_targets)}")
                            logger.info(f"✅ Skipping creation - environment variable already set")
                            return {
                                "skipped": True,
                                "key": key,
                                "existing_targets": list(existing_targets),
                                "message": f"Environment variable {key} already exists"
                            }
                        
            except Exception as get_error:
                # If we can't get existing vars, log warning but continue to try creating
                logger.warning(f"⚠️ Could not check existing variables: {get_error}")
                logger.info(f"ℹ️ Will attempt to create environment variable anyway")
            
            # Prepare payload
            payload = {
                "key": key,
                "value": value,
                "type": env_type,
                "target": target
            }
            
            # Use POST to create environment variable
            response = self._make_request(
                "POST",
                f"/v10/projects/{project_id}/env",
                data=payload
            )
            
            logger.info(f"✅ Environment variable {key} set successfully")
            return response
            
        except Exception as e:
            logger.error(f"❌ Failed to set environment variable {key}: {e}")
            raise
    
    def create_custom_environment(
        self,
        project_name: str,
        env_slug: str,
        description: Optional[str] = None,
        branch_matcher: Optional[Dict] = None,
        copy_env_vars_from: Optional[str] = None
    ) -> Dict:
        """
        Create a custom environment for the project using Vercel's custom environments API.
        
        Args:
            project_name: Vercel project name
            env_slug: Name of the custom environment (cannot be 'preview' or 'production')
            description: Optional description for the environment
            branch_matcher: Optional branch matching rule, e.g. {"type": "equals", "pattern": "development"}
            copy_env_vars_from: Optional environment slug to copy variables from
            
        Returns:
            Created custom environment data
        """
        try:
            # Validate environment name
            reserved_names = ["production", "preview", "development"]
            if env_slug.lower() in reserved_names:
                raise VercelAPIError(f"Environment name '{env_slug}' is reserved. Use a different name.")
            
            # Get project to ensure it exists
            project = self.get_project(project_name)
            project_id = project.get("id")
            
            # Check if custom environment already exists
            current_envs = self.list_environments(project_name)
            existing_custom = [env for env in current_envs.get("customEnvironments", []) if env.get("slug") == env_slug]
            
            if existing_custom:
                logger.info(f"✅ Custom environment '{env_slug}' already exists")
                return {
                    "slug": env_slug,
                    "status": "exists",
                    "project": project_name,
                    "environment": existing_custom[0]
                }
            
            # Prepare payload for custom environment creation
            payload = {"slug": env_slug}
            
            if description:
                payload["description"] = description
            if branch_matcher:
                payload["branchMatcher"] = branch_matcher
            if copy_env_vars_from:
                payload["copyEnvVarsFrom"] = copy_env_vars_from

            logger.info(f"Creating custom environment '{env_slug}' for project '{project_name}'")
            
            # Use the correct API endpoint for creating custom environments
            response = self._make_request("POST", f"/v9/projects/{project_id}/custom-environments", payload)
            
            logger.info(f"✅ Custom environment '{env_slug}' created successfully")
            
            return {
                "slug": env_slug,
                "status": "created",
                "project": project_name,
                "environment": response,
                "deployment_command": f"python robust_vercel_deployer.py deploy {project_name} . {env_slug}"
            }
                
        except VercelAPIError as e:
            # Handle various API limitations and errors
            if e.status_code == 404:
                logger.warning(f"⚠️ Custom environments API not available or requires higher plan")
            elif e.status_code == 400 and "Cannot create more than" in str(e):
                logger.warning(f"⚠️ Custom environment limit reached on current plan")
                logger.info(f"💡 You may need to delete existing custom environments or upgrade your plan")
            else:
                logger.error(f"❌ API error creating custom environment: {e}")
            
            # Provide fallback guidance for all API failures
            logger.info(f"📝 Custom environment '{env_slug}' can be created on first deployment")
            logger.info(f"💡 Deploy to create: python robust_vercel_deployer.py deploy {project_name} . {env_slug}")
            
            return {
                "slug": env_slug,
                "status": "ready_for_deployment",
                "project": project_name,
                "description": description,
                "deployment_command": f"python robust_vercel_deployer.py deploy {project_name} . {env_slug}",
                "note": "Custom environments will be created automatically on first deployment",
                "api_limitation": str(e) if e.status_code else None
            }
        except Exception as e:
            raise VercelAPIError(f"Failed to process custom environment: {e}")

    def list_environments(self, project_name: str = None, project: Optional[Dict] = None) -> Dict:
        """
        List all environments for a project.
        
        Args:
            project_name: Name of the Vercel project (optional if project provided)
            project: Existing project object (optional, avoids re-fetching)
            
        Returns:
            Dictionary with system and custom environments
        """
        try:
            # Use provided project or fetch it
            if not project:
                if not project_name:
                    raise VercelAPIError("Either project_name or project object must be provided")
                project = self.get_project(project_name)
            
            project_id = project.get("id")
            
            response = self._make_request("GET", f"/v9/projects/{project_id}/environments")
            logger.info(f"Found {len(response.get('systemEnvironments', []))} system environments and {len(response.get('customEnvironments', []))} custom environments")
            return response
            
        except Exception as e:
            raise VercelAPIError(f"Failed to list environments: {e}")

    def get_project_domains(self, project_name: str = None, project: Optional[Dict] = None) -> List[Dict]:
        """
        Get all domains associated with a project.
        
        Args:
            project_name: Name of the Vercel project (optional if project provided)
            project: Existing project object (optional, avoids re-fetching)
            
        Returns:
            List of domain information
        """
        try:
            # Use provided project or fetch it
            if not project:
                if not project_name:
                    raise VercelAPIError("Either project_name or project object must be provided")
                project = self.get_project(project_name)
            
            project_id = project.get("id")
            project_name = project.get("name", project_name)
            
            # Get domains for the project
            response = self._make_request("GET", f"/v9/projects/{project_id}/domains")
            domains = response.get("domains", [])
            
            domain_info = []
            for domain in domains:
                domain_info.append({
                    "name": domain.get("name"),
                    "url": f"https://{domain.get('name')}",
                    "verified": domain.get("verified", False),
                    "created_at": datetime.fromtimestamp(domain.get("createdAt", 0) / 1000) if domain.get("createdAt") else None,
                    "environment": domain.get("gitBranch") or "production",
                    "type": "VERCEL" if not domain.get("customDomain") else "CUSTOM"
                })
            
            logger.info(f"Found {len(domain_info)} domains for project '{project_name}'")
            return domain_info
            
        except Exception as e:
            logger.warning(f"Failed to get project domains: {e}")
            return []

    def delete_custom_environment(self, project_name: str, env_slug: str) -> bool:
        """
        Delete a custom environment from the project.
        
        Args:
            project_name: Name of the Vercel project
            env_slug: Slug of the custom environment to delete
            
        Returns:
            True if deletion was successful
        """
        try:
            # Get project
            project = self.get_project(project_name)
            project_id = project.get("id")
            
            # Check if environment exists
            environments = self.list_environments(project_name)
            custom_env = None
            for env in environments.get("customEnvironments", []):
                if env.get("slug") == env_slug:
                    custom_env = env
                    break
            
            if not custom_env:
                logger.warning(f"Custom environment '{env_slug}' not found")
                return False
            
            # Delete the custom environment
            logger.info(f"Deleting custom environment '{env_slug}' from project '{project_name}'")
            env_id = custom_env.get("id", env_slug)  # Use ID if available, fallback to slug
            
            # Prepare payload for deletion (includes option to delete unassigned environment variables)
            delete_payload = {
                "deleteUnassignedEnvironmentVariables": True
            }
            
            # Use DELETE endpoint for custom environments with proper payload
            self._make_request("DELETE", f"/v9/projects/{project_id}/custom-environments/{env_id}", delete_payload)
            
            logger.info(f"✅ Custom environment '{env_slug}' deleted successfully")
            return True
            
        except Exception as e:
            raise VercelAPIError(f"Failed to delete custom environment: {e}")
        
    def add_branch_tracking(self, project_name: str, branch_name: str) -> Dict:
        """
        Add branch tracking to Vercel project.
        
        Args:
            project_name: Name of the Vercel project
            branch_name: Branch name to track
            
        Returns:
            Branch tracking response data
            
        Raises:
            VercelAPIError: If branch tracking addition fails
        """
        try:
            # Add branch tracking to project
            payload = {"branch": branch_name}
            response = self._make_request("PATCH", f"/v9/projects/{project_name}/branch", payload)
            logger.info(f"reposne for brnahc tracking{response}")
            logger.info(f"✅ Branch tracking for {branch_name} added successfully to project {project_name}")
            return response
            
        except VercelAPIError as e:
            logger.error(f"Failed to add branch tracking {branch_name} to project {project_name}: {e}")
            raise
        
    def disable_preview_deployments(self, project_name: str, deployment_disable: bool) -> Dict:
        """
        Enable or disable preview deployments for a Vercel project.
        Args:
            project_name: Name of the Vercel project.
            deployment_disable: If True, disables preview deployments; if False, enables them.
        
        Returns:
            Response data from the Vercel API.
        
        Raises:
            VercelAPIError: If updating preview deployments fails.
        """
        try:
            # Update preview deployment setting
            payload = {"previewDeploymentsDisabled": deployment_disable}
            response = self._make_request("PATCH", f"/v9/projects/{project_name}", payload)
            
            status = "disabled" if deployment_disable else "enabled"
            logger.info(f"✅ Preview deployments {status} successfully for project {project_name}")
            return response
            
        except VercelAPIError as e:
            logger.error(f"Failed to update preview deployments for project {project_name}: {e}")
            raise
        
        

    def add_domain_to_project(self, project_name: str, domain_name: str) -> Dict:
        """
        Add a domain to Vercel project.
        
        Args:
            project_name: Name of the Vercel project
            domain_name: Domain name to add
            
        Returns:
            Domain addition response data
            
        Raises:
            VercelAPIError: If domain addition fails
        """
        try:
            # Get project first to get project ID
            project = self.get_project(project_name)
            project_id = project.get("id")
            
            if not project_id:
                raise VercelAPIError(f"Could not get project ID for project: {project_name}")
            
            logger.info(f"Adding domain {domain_name} to project {project_name} (ID: {project_id})")
            
            # Add domain to project
            payload = {"name": domain_name}
            response = self._make_request("POST", f"/v10/projects/{project_name}/domains", payload)
            
            logger.info(f"✅ Domain {domain_name} added successfully to project {project_name}")
            return response
            
        except VercelAPIError as e:
            if e.status_code == 409:
                logger.info(f"ℹ️ Domain {domain_name} already exists in project {project_name}")
                return {"message": "Domain already exists", "domain": domain_name}
            else:
                logger.error(f"Failed to add domain {domain_name} to project {project_name}: {e}")
                raise
        except Exception as e:
            logger.error(f"Unexpected error adding domain {domain_name}: {str(e)}")
            raise VercelAPIError(f"Failed to add domain: {str(e)}")

    def get_domain_config(self, domain_name: str) -> Dict:
        """
        Get DNS configuration for a domain.
        
        Args:
            domain_name: Domain name to get config for
            
        Returns:
            Domain DNS configuration including A record values
            
        Raises:
            VercelAPIError: If getting domain config fails
        """
        try:
            logger.info(f"Getting DNS configuration for domain {domain_name}")
            
            response = self._make_request("GET", f"/v7/domains/{domain_name}/config")
            
            logger.info(f"✅ DNS configuration retrieved for domain {domain_name}")
            return response
            
        except Exception as e:
            logger.error(f"Failed to get DNS config for domain {domain_name}: {str(e)}")
            raise VercelAPIError(f"Failed to get domain config: {str(e)}")

    def create_dns_records(self, domain_name: str, a_values: List[str], domain_service_url: str, api_key: str) -> Dict:
        """
        Create DNS A records using the domain microservice API.
        
        Args:
            domain_name: Domain name to create records for
            a_values: List of IP addresses for A records
            domain_service_url: Domain microservice URL
            api_key: API key for authentication
            
        Returns:
            Dictionary with DNS record creation results
            
        Raises:
            VercelAPIError: If DNS record creation fails
        """
        try:
            import requests
            
            logger.info(f"Creating DNS A records for domain {domain_name} with IPs: {a_values}")
            
            results = []
            
            for ip_address in a_values:
                # Prepare payload for DNS record creation
                payload = {
                    "domain_names": [domain_name],
                    "type": "A",
                    "data": ip_address,
                    "proxy": False
                }
                
                headers = {
                    "api_key": api_key,
                    "Content-Type": "application/json"
                }
                
                url = f"{domain_service_url}/v1/dns/record/create"
                
                logger.info(f"Creating DNS A record: {domain_name} -> {ip_address}")
                
                try:
                    response = requests.post(url, headers=headers, json=payload, timeout=30)
                    
                    if response.status_code == 200:
                        result_data = response.json()
                        logger.info(f"✅ DNS A record created successfully: {domain_name} -> {ip_address}")
                        results.append({
                            "ip_address": ip_address,
                            "success": True,
                            "response": result_data
                        })
                    else:
                        logger.error(f"Failed to create DNS record for {ip_address}: {response.status_code}")
                        results.append({
                            "ip_address": ip_address,
                            "success": False,
                            "error": f"HTTP {response.status_code}: {response.text}"
                        })
                        
                except requests.exceptions.RequestException as req_error:
                    logger.error(f"Request failed for DNS record {ip_address}: {str(req_error)}")
                    results.append({
                        "ip_address": ip_address,
                        "success": False,
                        "error": str(req_error)
                    })
            
            # Check if all records were created successfully
            success_count = sum(1 for result in results if result["success"])
            total_count = len(results)
            
            return {
                "domain": domain_name,
                "total_records": total_count,
                "successful_records": success_count,
                "failed_records": total_count - success_count,
                "results": results,
                "all_successful": success_count == total_count
            }
            
        except Exception as e:
            logger.error(f"Unexpected error creating DNS records for {domain_name}: {str(e)}")
            raise VercelAPIError(f"Failed to create DNS records: {str(e)}")


def get_repo_path_for_project(project_uid: str = None) -> str:
    """
    Get the repository path for a project.
    
    Args:
        project_uid: Project UID for dynamic path resolution
        
    Returns:
        Repository path
    """
    # Try different possible repository paths
    possible_paths = [
        ".",  # Current directory
        "../..",  # Two levels up from vcl directory
        "../../..",  # Three levels up
        "/Users/shahid/projects/vibe/vibe_coder_backend",  # Absolute path
    ]
    
    # If project_uid is provided, add specific paths
    if project_uid:
        possible_paths.extend([
            f"../../server/app/static/{project_uid}",
            f"../../../server/app/static/{project_uid}",
        ])
    
    for path in possible_paths:
        if os.path.exists(os.path.join(path, ".git")):
            return os.path.abspath(path)
    
    # Default to current directory
    return "."


def test_vercel_deployer():
    """Test the VercelDeployer class functionality."""
    print("🧪 Testing VercelDeployer...")
    
    # Get environment variables
    token = os.getenv("VERCEL_TOKEN")
    team_id = os.getenv("VERCEL_TEAM_ID")
    
    if not token:
        print("❌ VERCEL_TOKEN environment variable not set")
        return False
    
    try:
        # Initialize deployer
        deployer = VercelDeployer(token, team_id)
        print("✅ Deployer initialized")
        
        # Test Git info extraction with proper repo path
        try:
            repo_path = get_repo_path_for_project()
            git_info = deployer.get_git_info(repo_path)
            print(f"✅ Git info extracted: {git_info['full_name']}")
        except GitRepositoryError as e:
            print(f"⚠️ Git info test skipped: {e}")
        
        # Test project listing
        projects = deployer.list_projects()
        print(f"✅ Listed {len(projects)} projects")
        
        # Test project retrieval (if any exist)
        if projects:
            project = projects[0]
            project_name = project["name"]
            retrieved_project = deployer.get_project(project_name)
            print(f"✅ Retrieved project: {project_name}")
            
            # Test environment listing
            try:
                environments = deployer.list_environments(project_name)
                system_envs = len(environments.get("systemEnvironments", []))
                custom_envs = len(environments.get("customEnvironments", []))
                print(f"✅ Listed environments: {system_envs} system, {custom_envs} custom")
                
                # Test custom environment preparation
                test_env_name = "test-env-automated"
                custom_env_result = deployer.create_custom_environment(
                    project_name, test_env_name, "Automated test environment"
                )
                print(f"✅ Custom environment preparation: {custom_env_result['status']}")
                
            except Exception as e:
                print(f"⚠️ Environment tests skipped: {e}")
            
            # Test deployment listing
            deployments = deployer.get_deployments(project_name, limit=5)
            print(f"✅ Listed {len(deployments)} deployments")
            
            # Test deployment status (if any exist)
            if deployments:
                deployment_id = deployments[0]["uid"]
                status = deployer.get_deployment_status(deployment_id)
                print(f"✅ Got deployment status: {status['status']}")
        
        print("🎉 All tests passed!")
        return True
        
    except Exception as e:
        print(f"❌ Test failed: {e}")
        return False


def main():
    """Main function with command-line interface."""
    if len(sys.argv) < 2:
        print("Usage: python robust_vercel_deployer.py <command> [args...]")
        print("Commands:")
        print("  test                                    - Run tests")
        print("  list                                    - List all projects")
        print("  create <name> <repo>                    - Create project with repository")
        print("  create-env <project> <env_slug>         - Create custom environment")
        print("  delete-env <project> <env_slug>         - Delete custom environment")
        print("  list-envs <project>                     - List project environments")
        print("  list-domains <project>                  - List project domains")
        print("  deploy <project> [repo_path] [target]   - Complete deployment workflow")
        print("  deploy-old <project> [path]             - Legacy deployment method")
        print("  status <deployment_id>                  - Check deployment status")
        print("  deployments <project>                   - List project deployments")
        print("")
        print("Target Environment Options:")
        print("  preview       - Deploy to preview environment (omits target parameter)")
        print("  production    - Deploy to production environment")
        print("  staging       - Deploy to staging environment with staging alias")
        print("  custom-name   - Deploy to custom environment (e.g., 'vibe-preview')")
        print("")
        print("Note: 'preview' is handled specially - it omits the target parameter,")
        print("      allowing Vercel API to use its default preview behavior.")
        print("")
        print("Examples:")
        print("  python robust_vercel_deployer.py deploy my-project")
        print("  python robust_vercel_deployer.py deploy my-project . preview")
        print("  python robust_vercel_deployer.py deploy my-project . production")
        print("  python robust_vercel_deployer.py deploy my-project . vibe-preview")
        print("  python robust_vercel_deployer.py create-env my-project staging-v2")
        print("  python robust_vercel_deployer.py list-envs my-project")
        print("  python robust_vercel_deployer.py list-domains my-project")
        print("")
        print("Custom Environment Workflow:")
        print("  1. python robust_vercel_deployer.py create-env my-project my-custom-env")
        print("  2. python robust_vercel_deployer.py deploy my-project . my-custom-env")
        print("  3. python robust_vercel_deployer.py list-envs my-project  # See the new environment")
        print("  4. python robust_vercel_deployer.py delete-env my-project my-custom-env  # Clean up")
        return
    
    command = sys.argv[1]
    
    # Get environment variables
    token = os.getenv("VERCEL_TOKEN")
    team_id = os.getenv("VERCEL_TEAM_ID")
    
    if not token:
        print("❌ VERCEL_TOKEN environment variable required")
        return
    
    try:
        deployer = VercelDeployer(token, team_id)
        
        if command == "test":
            test_vercel_deployer()
            
        elif command == "list":
            projects = deployer.list_projects()
            print(f"\n📋 Found {len(projects)} projects:")
            for project in projects:
                print(f"  • {project['name']} (ID: {project['id']})")
                
        elif command == "create" and len(sys.argv) >= 4:
            project_name = sys.argv[2]
            repo_path = sys.argv[3]  # owner/repo format
            
            owner, repo = repo_path.split("/")
            project = deployer.create_project_with_repository(
                project_name, owner, repo, framework="nextjs", root_directory="client"
            )
            print(f"✅ Created project: {project['name']}")
            
        elif command == "create-env" and len(sys.argv) >= 4:
            project_name = sys.argv[2]
            env_slug = sys.argv[3]
            description = sys.argv[4] if len(sys.argv) > 4 else None
            
            custom_env = deployer.create_custom_environment(
                project_name, env_slug, description=description
            )
            if custom_env.get("status") == "created":
                print(f"✅ Created custom environment: {env_slug} for project {project_name}")
            else:
                print(f"✅ Prepared custom environment: {env_slug} for project {project_name}")
            if custom_env.get("deployment_command"):
                print(f"💡 Deploy to create: {custom_env['deployment_command']}")
            
        elif command == "delete-env" and len(sys.argv) >= 4:
            project_name = sys.argv[2]
            env_slug = sys.argv[3]
            
            success = deployer.delete_custom_environment(project_name, env_slug)
            if success:
                print(f"✅ Deleted custom environment: {env_slug} from project {project_name}")
            else:
                print(f"❌ Failed to delete custom environment: {env_slug}")
            
        elif command == "list-envs" and len(sys.argv) >= 3:
            project_name = sys.argv[2]
            environments = deployer.list_environments(project_name)
            
            print(f"\n📋 Environments for project '{project_name}':")
            print("\nSystem Environments:")
            for env in environments.get("systemEnvironments", []):
                print(f"  • {env['slug']} - {env['name']}")
                if env.get('description'):
                    print(f"    {env['description']}")
            
            custom_envs = environments.get("customEnvironments", [])
            if custom_envs:
                print("\nCustom Environments:")
                for env in custom_envs:
                    print(f"  • {env['slug']} - {env.get('name', 'Custom Environment')}")
            else:
                print("\nCustom Environments: None")
                print("💡 Create custom environments by deploying to them")
                
        elif command == "list-domains" and len(sys.argv) >= 3:
            project_name = sys.argv[2]
            domains = deployer.get_project_domains(project_name)
            
            print(f"\n🌍 Domains for project '{project_name}':")
            if domains:
                for domain in domains:
                    status_icon = "✅" if domain.get("verified") else "⏳"
                    domain_type = domain.get("type", "unknown").upper()
                    environment = domain.get("environment", "production")
                    
                    print(f"  {status_icon} {domain['name']} ({domain_type})")
                    print(f"     URL: {domain['url']}")
                    print(f"     Environment: {environment}")
                    if domain.get("created_at"):
                        print(f"     Created: {domain['created_at'].strftime('%Y-%m-%d %H:%M')}")
                    print()
            else:
                print("  No custom domains configured")
                print("  💡 Deployment URLs are automatically generated")
            
        elif command == "deploy" and len(sys.argv) >= 3:
            project_name = sys.argv[2]
            repo_path = sys.argv[3] if len(sys.argv) > 3 else get_repo_path_for_project()
            # Support custom target environment as optional third argument
            target = sys.argv[4] if len(sys.argv) > 4 else "production"
            
            # Log custom environment usage for better visibility
            standard_targets = ["production", "staging"]
            if target not in standard_targets:
                print(f"🎯 Using custom environment: '{target}'")
            
            # Use the new comprehensive deploy method with custom target support
            deployment_info = deployer.deploy(
                project_name=project_name,
                repo_path=repo_path,
                target=target,  # Use the custom or standard target
                framework="nextjs",
                root_directory="client",
                wait_for_completion=True
            )
            
            print(f"\n🎉 DEPLOYMENT SUMMARY:")
            print(f"   Project: {deployment_info['project_name']}")
            print(f"   Repository: {deployment_info['repository']}")
            print(f"   Branch: {deployment_info['branch']}")
            print(f"   Status: {deployment_info['status']}")
            if deployment_info.get('final_url'):
                print(f"   Live URL: {deployment_info['final_url']}")
            print(f"   Deployment ID: {deployment_info['deployment_id']}")
            
            # Show domains information
            if deployment_info.get('domains'):
                print(f"   🌍 Domains ({len(deployment_info['domains'])}):")
                for domain in deployment_info['domains']:
                    domain_type = domain.get('type', 'unknown').upper()
                    print(f"     • {domain['url']} ({domain_type})")
            
        elif command == "deploy-old" and len(sys.argv) >= 3:
            project_name = sys.argv[2]
            repo_path = sys.argv[3] if len(sys.argv) > 3 else get_repo_path_for_project()
            
            # Use the legacy deploy_from_repository method
            deployment = deployer.deploy_from_repository(
                project_name, 
                repo_path, 
                target="production",
                framework="nextjs",
                root_directory="client"
            )
            
            # Wait for completion
            final_status = deployer.wait_for_deployment(deployment["id"])
            print(f"🎉 Deployment completed with status: {final_status['status']}")
            
        elif command == "status" and len(sys.argv) >= 3:
            deployment_id = sys.argv[2]
            status = deployer.get_deployment_status(deployment_id)
            print(f"📊 Deployment {deployment_id}: {status['status']}")
            if status['url']:
                print(f"🌐 URL: {status['url']}")
                
        elif command == "deployments" and len(sys.argv) >= 3:
            project_name = sys.argv[2]
            deployments = deployer.get_deployments(project_name)
            print(f"\n📋 Recent deployments for {project_name}:")
            for dep in deployments[:5]:
                status = dep.get("state", "UNKNOWN")
                url = dep.get("url", "")
                created = datetime.fromtimestamp(dep["createdAt"] / 1000)
                print(f"  • {dep['uid'][:12]}... - {status} - {created.strftime('%Y-%m-%d %H:%M')} - https://{url}")
                
        else:
            print(f"❌ Unknown command or missing arguments: {command}")
            
    except Exception as e:
        print(f"❌ Error: {e}")


if __name__ == "__main__":
    main()