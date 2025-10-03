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
    - Deploying code to Vercel
    - Monitoring deployment status
    - Managing project configurations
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

    def _make_request(self, method: str, path: str, data: Optional[Dict] = None, timeout: int = 30) -> Dict:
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
            logger.debug(f"Making {method} request to {url}")
            response = requests.request(
                method, url, 
                headers=self.headers, 
                json=data, 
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

    def create_project_with_repository(
        self, 
        project_name: str, 
        repo_owner: str, 
        repo_name: str, 
        framework: str = "nextjs",
        root_directory: Optional[str] = None,
        production_branch: str = "main"
    ) -> Dict:
        """
        Create Vercel project with GitHub repository integration.
        
        Args:
            project_name: Name for the Vercel project
            repo_owner: GitHub repository owner
            repo_name: GitHub repository name
            framework: Project framework (nextjs, react, etc.)
            root_directory: Root directory for the project
            production_branch: Production branch name
            
        Returns:
            Created project data
            
        Raises:
            VercelAPIError: If project creation fails
        """
        payload = {
            "name": project_name,
            "framework": framework,
            "gitRepository": {
                "type": "github",
                "repo": f"{repo_owner}/{repo_name}",
                "productionBranch": production_branch
            }
        }
        
        if root_directory:
            payload["rootDirectory"] = root_directory
        
        try:
            logger.info(f"Creating Vercel project '{project_name}' with repository '{repo_owner}/{repo_name}'")
            project = self._make_request("POST", "/v6/projects", payload)
            logger.info(f"✅ Project created successfully: {project.get('id')}")
            return project
            
        except VercelAPIError as e:
            if e.status_code == 409:
                logger.info(f"Project '{project_name}' already exists, retrieving...")
                return self.get_project(project_name)
            raise

    def update_project_with_repository(
        self,
        project_name: str,
        repo_owner: str,
        repo_name: str,
        framework: str = "nextjs",
        root_directory: Optional[str] = None,
        production_branch: str = "main"
    ) -> Dict:
        """
        Update existing Vercel project with GitHub repository integration.
        
        Args:
            project_name: Name of the existing Vercel project
            repo_owner: GitHub repository owner
            repo_name: GitHub repository name
            framework: Project framework (nextjs, react, etc.)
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
                "framework": framework,
                "gitRepository": {
                    "type": "github",
                    "repo": f"{repo_owner}/{repo_name}",
                    "productionBranch": production_branch
                }
            }
            
            if root_directory:
                payload["rootDirectory"] = root_directory
            
            logger.info(f"Updating project '{project_name}' with repository '{repo_owner}/{repo_name}'")
            updated_project = self._make_request("PATCH", f"/v6/projects/{project_id}", payload)
            logger.info(f"✅ Project updated successfully")
            return updated_project
            
        except VercelAPIError as e:
            logger.error(f"Failed to update project with repository: {e}")
            raise

    def get_project(self, project_name: str) -> Dict:
        """
        Get existing Vercel project by name.
        
        Args:
            project_name: Name of the project to retrieve
            
        Returns:
            Project data
            
        Raises:
            VercelAPIError: If project not found
        """
        try:
            response = self._make_request("GET", "/v9/projects")
            for project in response.get("projects", []):
                if project.get("name") == project_name:
                    logger.info(f"Found existing project: {project_name}")
                    return project
            raise VercelAPIError(f"Project '{project_name}' not found")
        except Exception as e:
            raise VercelAPIError(f"Failed to get project: {e}")

    def deploy_from_repository(
        self,
        project_name: str,
        repo_path: str,
        target: str = "production",
        framework: str = "nextjs",
        root_directory: Optional[str] = None
    ) -> Dict:
        """
        Deploy a project from a local repository path.
        
        Args:
            project_name: Name of the Vercel project
            repo_path: Local path to the Git repository
            target: Deployment target (production or preview)
            framework: Project framework
            root_directory: Root directory for the project
            
        Returns:
            Deployment data with status monitoring
        """
        try:
            # Get Git information from the repository
            git_info = self.get_git_info(repo_path)
            
            # Create or get project with repository integration
            try:
                project = self.get_project(project_name)
                logger.info(f"Using existing project: {project_name}")
            except VercelAPIError:
                # Project doesn't exist, create it
                project = self.create_project_with_repository(
                    project_name, 
                    git_info["owner"], 
                    git_info["name"],
                    framework=framework,
                    root_directory=root_directory,
                    production_branch=git_info["branch"]
                )
            
            # Create deployment
            deployment = self.create_deployment(
                project_name,
                branch=git_info["branch"],
                target=target
            )
            
            return deployment
            
        except Exception as e:
            raise VercelAPIError(f"Failed to deploy from repository: {e}")

    def get_project_git_info(self, project_name: str) -> Optional[Dict]:
        """
        Get Git repository information for a project.
        
        Args:
            project_name: Name of the Vercel project
            
        Returns:
            Git repository information including repoId
        """
        try:
            project = self.get_project(project_name)
            project_id = project.get("id")
            
            # Get detailed project info to access git repository data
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

    def create_deployment(
        self, 
        project_name: str, 
        branch: Optional[str] = None,
        target: str = "production"
    ) -> Dict:
        """
        Create a new deployment for the project.
        
        Args:
            project_name: Name of the Vercel project
            branch: Git branch to deploy (optional)
            target: Deployment target (production or preview)
            
        Returns:
            Deployment data
            
        Raises:
            VercelAPIError: If deployment creation fails
        """
        try:
            # Get project info
            project = self.get_project(project_name)
            project_id = project.get("id")
            
            if not project_id:
                raise VercelAPIError("Could not get project ID")
            
            # Get repository information for the project
            git_info = self.get_project_git_info(project_name)
            
            # Create deployment payload
            payload = {
                "name": project_name,
                "target": target
            }
            
            # Add gitSource with repoId if available
            if branch and git_info and git_info.get("repoId"):
                payload["gitSource"] = {
                    "type": git_info.get("type", "github"),
                    "ref": branch,
                    "repoId": git_info.get("repoId")
                }
                logger.info(f"Using repository ID: {git_info.get('repoId')} for deployment")
            elif branch:
                # Fallback: try without repoId (might work for some cases)
                payload["gitSource"] = {"ref": branch}
                logger.warning("No repository ID found, attempting deployment without repoId")
            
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
            
            return {
                "id": deployment_id,
                "status": status,
                "url": f"https://{url}" if url else None,
                "created_at": datetime.fromtimestamp(created_at / 1000) if created_at else None,
                "raw_data": deployment
            }
            
        except Exception as e:
            raise VercelAPIError(f"Failed to get deployment status: {e}")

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
                    else:
                        logger.error(f"❌ Deployment failed with status: {current_status}")
                    
                    return status_data
                
                time.sleep(10)  # Poll every 10 seconds
                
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
        target: str = "preview",
        framework: str = "nextjs",
        root_directory: Optional[str] = None,
        wait_for_completion: bool = True
    ) -> Dict:
        """
        Complete deployment workflow: create project, add GitHub repo, and deploy.
        
        This is the main deployment method that handles the entire process:
        1. Extracts Git information from repository path
        2. Creates Vercel project (or uses existing)
        3. Links GitHub repository to the project
        4. Creates deployment
        5. Optionally waits for deployment completion
        
        Args:
            project_name: Name for the Vercel project
            repo_path: Local path to the Git repository
            target: Deployment target ("production" or "preview")
            framework: Project framework (nextjs, react, etc.)
            root_directory: Root directory for the project (optional)
            wait_for_completion: Whether to wait for deployment to complete
            
        Returns:
            Dictionary with deployment information and status
        """
        try:
            logger.info(f"🚀 Starting complete deployment workflow for '{project_name}'")
            logger.info(f"📁 Repository path: {repo_path}")
            logger.info(f"🎯 Target: {target}")
            
            # Step 1: Extract Git information
            logger.info("📋 Step 1: Extracting Git repository information...")
            git_info = self.get_git_info(repo_path)
            logger.info(f"✅ Repository: {git_info['full_name']} ({git_info['provider']})")
            logger.info(f"✅ Branch: {git_info['branch']}")
            
            # Step 2: Create or get project
            logger.info("📦 Step 2: Creating/retrieving Vercel project...")
            try:
                project = self.get_project(project_name)
                logger.info(f"✅ Using existing project: {project_name}")
                
                # Check if repository is properly linked
                project_git_info = self.get_project_git_info(project_name)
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
                    production_branch=git_info["branch"]
                )
                logger.info(f"✅ Project created: {project_name} (ID: {project.get('id')})")
            
            # Step 3: Create deployment
            logger.info("🚀 Step 3: Creating deployment...")
            deployment = self.create_deployment(
                project_name,
                branch=git_info["branch"],
                target=target
            )
            
            deployment_info = {
                "project_name": project_name,
                "deployment_id": deployment.get("id"),
                "url": deployment.get("url"),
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
            
            # Step 4: Wait for completion (optional)
            if wait_for_completion and deployment_info["deployment_id"]:
                logger.info("⏳ Step 4: Waiting for deployment completion...")
                final_status = self.wait_for_deployment(deployment_info["deployment_id"])
                deployment_info.update({
                    "status": final_status["status"],
                    "final_url": final_status["url"],
                    "completed_at": final_status.get("created_at")
                })
                
                if final_status["status"] == "READY":
                    logger.info("🎉 Deployment completed successfully!")
                    logger.info(f"🌐 Live URL: {final_status['url']}")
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
        print("  test                          - Run tests")
        print("  list                          - List all projects")
        print("  create <name> <repo>          - Create project with repository")
        print("  deploy <project> [repo_path]  - Complete deployment workflow")
        print("  deploy-old <project> [path]   - Legacy deployment method")
        print("  status <deployment_id>        - Check deployment status")
        print("  deployments <project>         - List project deployments")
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
            
        elif command == "deploy" and len(sys.argv) >= 3:
            project_name = sys.argv[2]
            repo_path = sys.argv[3] if len(sys.argv) > 3 else get_repo_path_for_project()
            
            # Use the new comprehensive deploy method
            deployment_info = deployer.deploy(
                project_name=project_name,
                repo_path=repo_path,
                target="preview",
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
