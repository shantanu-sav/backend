"""
Fly.io Backend Deployment Module

A simple module for deploying backend applications to Fly.io with GitHub integration.
Clones GitHub repository and deploys the backend folder to Fly.io.
"""

import os
import sys
import time
import json
import logging
import subprocess
import tempfile
import shutil
from datetime import datetime
from typing import Dict, Optional
from pathlib import Path


# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler('fly_deploy.log')
    ]
)
logger = logging.getLogger(__name__)


class FlyDeployError(Exception):
    """Custom exception for Fly.io deployment errors."""
    def __init__(self, message: str, exit_code: Optional[int] = None):
        super().__init__(message)
        self.exit_code = exit_code
        logger.error(f"FlyDeployError: {message} (Exit code: {exit_code})")


class GitCloneError(Exception):
    """Custom exception for Git clone operations."""
    def __init__(self, message: str):
        super().__init__(message)
        logger.error(f"GitCloneError: {message}")


class FlyBackendDeployer:
    """
    Simple Fly.io backend deployer with GitHub integration.
    
    This class provides:
    - Cloning GitHub repositories
    - Deploying backend applications to Fly.io
    - Managing Fly.io app lifecycle
    """

    def __init__(self, fly_api_token: Optional[str] = None, github_token: Optional[str] = None):
        """
        Initialize the Fly.io deployer.
        
        Args:
            fly_api_token: Fly.io API token (will use FLY_API_TOKEN env var if not provided)
            github_token: GitHub token for private repo access (will use REPO_TOKEN env var if not provided)
        """
        self.fly_api_token = (
            fly_api_token or 
            os.getenv('FLY_API_TOKEN') or
            os.getenv('FLY_API_TOKEN_SECRET')
        )
        
        self.github_token = (
            github_token or
            os.getenv('REPO_TOKEN') or
            os.getenv('repo_token') or
            os.getenv('GITHUB_TOKEN')
        )
        
        if not self.fly_api_token:
            logger.warning("⚠️ No Fly.io API token provided. Some operations may fail.")
        
        if not self.github_token:
            logger.warning("⚠️ No GitHub token provided. Private repo cloning may fail.")
        
        logger.info("Initialized FlyBackendDeployer")

    def _get_env(self) -> Dict[str, str]:
        """Get environment variables for flyctl with API token."""
        env = os.environ.copy()
        if self.fly_api_token:
            env['FLY_API_TOKEN'] = self.fly_api_token
        
        # Ensure flyctl is in PATH
        if '/root/.fly/bin' not in env.get('PATH', ''):
            env['PATH'] = f"/root/.fly/bin:{env.get('PATH', '')}"
        
        return env

    def _run_command(
        self, 
        command: list, 
        cwd: Optional[str] = None, 
        timeout: int = 300
    ) -> Dict[str, any]:
        """
        Run a shell command and return result.
        
        Args:
            command: Command as list of strings
            cwd: Working directory
            timeout: Command timeout in seconds
            
        Returns:
            Dict with success, stdout, stderr, exit_code
        """
        try:
            logger.info(f"Running command: {' '.join(command)}")
            
            result = subprocess.run(
                command,
                cwd=cwd,
                capture_output=True,
                text=True,
                timeout=timeout,
                env=self._get_env()
            )
            
            return {
                'success': result.returncode == 0,
                'stdout': result.stdout,
                'stderr': result.stderr,
                'exit_code': result.returncode
            }
            
        except subprocess.TimeoutExpired as e:
            logger.error(f"Command timeout after {timeout}s")
            return {
                'success': False,
                'stdout': '',
                'stderr': f"Command timeout after {timeout}s",
                'exit_code': -1
            }
        except Exception as e:
            logger.error(f"Command failed: {e}")
            return {
                'success': False,
                'stdout': '',
                'stderr': str(e),
                'exit_code': -1
            }

    def check_flyctl_installed(self) -> bool:
        """Check if flyctl is installed and accessible."""
        result = self._run_command(['flyctl', 'version'])
        if result['success']:
            logger.info(f"✅ flyctl is installed: {result['stdout'].strip()}")
            return True
        else:
            logger.error("❌ flyctl is not installed or not in PATH")
            return False

    def clone_repository(
        self, 
        github_url: str, 
        target_dir: str,
        branch: str = "main"
    ) -> Dict[str, any]:
        """
        Clone GitHub repository to target directory.
        
        Args:
            github_url: GitHub repository URL
            target_dir: Directory to clone into
            branch: Branch to checkout (default: main)
            
        Returns:
            Dict with success status and message
        """
        try:
            logger.info(f"🔄 Cloning repository: {github_url} (branch: {branch})")
            
            # Add GitHub token to URL for authentication if available
            clone_url = github_url
            if self.github_token and 'github.com' in github_url:
                # Convert HTTPS URL to authenticated format
                if github_url.startswith('https://github.com/'):
                    clone_url = github_url.replace(
                        'https://github.com/',
                        f'https://{self.github_token}@github.com/'
                    )
                elif github_url.startswith('https://www.github.com/'):
                    clone_url = github_url.replace(
                        'https://www.github.com/',
                        f'https://{self.github_token}@github.com/'
                    )
                logger.info("🔐 Using authenticated GitHub URL")
            
            # Clone repository
            result = self._run_command([
                'git', 'clone', 
                '--branch', branch,
                '--single-branch',
                '--depth', '1',
                clone_url, 
                target_dir
            ])
            
            if not result['success']:
                raise GitCloneError(f"Failed to clone repository: {result['stderr']}")
            
            logger.info(f"✅ Repository cloned successfully to {target_dir}")
            
            return {
                'success': True,
                'message': 'Repository cloned successfully',
                'path': target_dir
            }
            
        except Exception as e:
            logger.error(f"❌ Clone failed: {e}")
            return {
                'success': False,
                'message': str(e),
                'path': None
            }

    def generate_fly_toml(
        self, 
        app_name: str, 
        backend_path: str,
        port: int = 8000,
        environment: str = "production"
    ) -> str:
        """
        Generate fly.toml configuration for FastAPI backend.
        
        Args:
            app_name: Fly.io app name
            backend_path: Path to backend directory
            port: Backend application port
            environment: Environment (development/staging/production)
            
        Returns:
            Path to generated fly.toml
        """
        # Environment-specific configurations
        config_map = {
            "development": {"memory_mb": 256, "cpus": 1, "min_machines": 0, "max_machines": 1},
            "staging": {"memory_mb": 512, "cpus": 1, "min_machines": 1, "max_machines": 2},
            "production": {"memory_mb": 1024, "cpus": 2, "min_machines": 2, "max_machines": 10}
        }
        
        config = config_map.get(environment, config_map["production"])
        
        fly_toml_content = f"""# Fly.io configuration for {app_name}
app = "{app_name}"
primary_region = "iad"

[build]

[http_service]
  internal_port = {port}
  force_https = true
  auto_stop_machines = {"true" if environment == "development" else "false"}
  auto_start_machines = true
  min_machines_running = {config['min_machines']}

[[vm]]
  cpu_kind = "shared"
  cpus = {config['cpus']}
  memory_mb = {config['memory_mb']}

[env]
  PORT = "{port}"
  ENVIRONMENT = "{environment}"
"""
        
        fly_toml_path = os.path.join(backend_path, 'fly.toml')
        with open(fly_toml_path, 'w') as f:
            f.write(fly_toml_content)
        
        logger.info(f"✅ Generated fly.toml at {fly_toml_path}")
        return fly_toml_path

    def generate_dockerfile(self, backend_path: str) -> str:
        """
        Generate Dockerfile for FastAPI backend if it doesn't exist.
        
        Args:
            backend_path: Path to backend directory
            
        Returns:
            Path to Dockerfile
        """
        dockerfile_path = os.path.join(backend_path, 'Dockerfile')
        
        # Check if Dockerfile already exists
        if os.path.exists(dockerfile_path):
            logger.info(f"ℹ️ Dockerfile already exists at {dockerfile_path}")
            return dockerfile_path
        
        dockerfile_content = """FROM python:3.11-slim

WORKDIR /app

# Copy requirements and install dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY . .

# Expose port
EXPOSE 8000

# Run the application
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
"""
        
        with open(dockerfile_path, 'w') as f:
            f.write(dockerfile_content)
        
        logger.info(f"✅ Generated Dockerfile at {dockerfile_path}")
        return dockerfile_path

    def create_or_get_app(self, app_name: str) -> Dict[str, any]:
        """
        Create Fly.io app or get existing app.
        
        Args:
            app_name: Name for the Fly.io app
            
        Returns:
            Dict with success status and app info
        """
        # Check if app exists
        logger.info(f"🔍 Checking if app '{app_name}' exists...")
        
        list_result = self._run_command(['flyctl', 'apps', 'list'])
        
        if app_name in list_result['stdout']:
            logger.info(f"ℹ️ App '{app_name}' already exists")
            return {'success': True, 'exists': True, 'app_name': app_name}
        
        # Create new app
        logger.info(f"🆕 Creating new app: {app_name}")
        
        create_result = self._run_command(['flyctl', 'apps', 'create', app_name])
        
        if create_result['success']:
            logger.info(f"✅ App '{app_name}' created successfully")
            return {'success': True, 'exists': False, 'app_name': app_name}
        else:
            logger.error(f"❌ Failed to create app: {create_result['stderr']}")
            return {
                'success': False,
                'exists': False,
                'error': create_result['stderr']
            }

    def deploy_to_fly(
        self, 
        app_name: str, 
        backend_path: str,
        environment: str = "production",
        database_url: Optional[str] = None
    ) -> Dict[str, any]:
        """
        Deploy backend application to Fly.io.
        
        Args:
            app_name: Fly.io app name
            backend_path: Path to backend directory
            environment: Environment (development/staging/production)
            database_url: Database connection URL to set as secret (optional)
            
        Returns:
            Dict with deployment status and info
        """
        try:
            logger.info(f"🚀 Deploying {app_name} to Fly.io...")
            
            # Generate deployment files
            self.generate_dockerfile(backend_path)
            self.generate_fly_toml(app_name, backend_path, environment=environment)
            
            # Create or verify app exists
            app_result = self.create_or_get_app(app_name)
            if not app_result['success']:
                raise FlyDeployError(f"Failed to create/verify app: {app_result.get('error')}")
            
            # Set DATABASE_URL secret BEFORE deployment if provided
            if database_url:
                logger.info(f"🔐 Setting DATABASE_URL secret for {app_name}")
                secret_result = self._run_command([
                    'flyctl', 'secrets', 'set',
                    f'DATABASE_URL={database_url}',
                    '--app', app_name
                ])
                
                if secret_result['success']:
                    logger.info(f"✅ DATABASE_URL secret set successfully")
                else:
                    logger.warning(f"⚠️ Failed to set DATABASE_URL secret: {secret_result['stderr']}")
            
            # Deploy with flyctl
            logger.info(f"📦 Deploying to Fly.io (this may take a few minutes)...")
            
            deploy_result = self._run_command(
                ['flyctl', 'deploy', '--remote-only', '--yes'],
                cwd=backend_path,
                timeout=600  # 10 minutes timeout
            )
            
            if not deploy_result['success']:
                raise FlyDeployError(
                    f"Deployment failed: {deploy_result['stderr']}", 
                    deploy_result['exit_code']
                )
            
            logger.info(f"✅ Deployment successful!")
            
            # Get app info
            app_url = f"https://{app_name}.fly.dev"
            
            return {
                'success': True,
                'app_name': app_name,
                'app_url': app_url,
                'environment': environment,
                'message': 'Deployment successful',
                'deployment_output': deploy_result['stdout']
            }
            
        except Exception as e:
            logger.error(f"❌ Deployment failed: {e}")
            return {
                'success': False,
                'app_name': app_name,
                'error': str(e),
                'message': 'Deployment failed'
            }

    def deploy_from_github(
        self,
        github_url: str,
        app_name: str,
        branch: str = "main",
        backend_folder: str = "backend",
        environment: str = "production",
        database_url: Optional[str] = None
    ) -> Dict[str, any]:
        """
        Complete workflow: Clone GitHub repo and deploy backend to Fly.io.
        
        Args:
            github_url: GitHub repository URL
            app_name: Fly.io app name
            branch: Git branch to deploy
            backend_folder: Folder name containing backend code (default: "backend")
            environment: Environment (development/staging/production)
            database_url: Database connection URL to set as secret (optional)
            
        Returns:
            Dict with deployment status and info
        """
        temp_dir = None
        
        try:
            # Validate flyctl is installed
            if not self.check_flyctl_installed():
                raise FlyDeployError("flyctl is not installed. Please install Fly CLI first.")
            
            # Create temporary directory for cloning
            temp_dir = tempfile.mkdtemp(prefix='fly_deploy_')
            logger.info(f"📁 Created temporary directory: {temp_dir}")
            
            # Clone repository
            clone_result = self.clone_repository(github_url, temp_dir, branch)
            if not clone_result['success']:
                raise GitCloneError(clone_result['message'])
            
            # Determine backend path
            backend_path = os.path.join(temp_dir, backend_folder)
            
            if not os.path.exists(backend_path):
                raise FlyDeployError(f"Backend folder '{backend_folder}' not found in repository")
            
            logger.info(f"✅ Found backend folder: {backend_path}")
            
            # Deploy to Fly.io
            deploy_result = self.deploy_to_fly(app_name, backend_path, environment, database_url)
            
            return deploy_result
            
        except Exception as e:
            logger.error(f"❌ Deployment workflow failed: {e}")
            return {
                'success': False,
                'app_name': app_name,
                'error': str(e),
                'message': 'Deployment workflow failed'
            }
            
        finally:
            # Cleanup temporary directory
            if temp_dir and os.path.exists(temp_dir):
                try:
                    shutil.rmtree(temp_dir)
                    logger.info(f"🧹 Cleaned up temporary directory: {temp_dir}")
                except Exception as e:
                    logger.warning(f"⚠️ Failed to cleanup temp directory: {e}")


# Convenience function
def deploy_backend_to_fly(
    github_url: str,
    app_name: str,
    branch: str = "main",
    backend_folder: str = "backend",
    environment: str = "production",
    fly_api_token: Optional[str] = None
) -> Dict[str, any]:
    """
    Deploy backend application to Fly.io from GitHub repository.
    
    Args:
        github_url: GitHub repository URL
        app_name: Fly.io app name
        branch: Git branch to deploy (default: main)
        backend_folder: Folder containing backend code (default: backend)
        environment: Environment (development/staging/production)
        fly_api_token: Fly.io API token (optional, uses env var if not provided)
        
    Returns:
        Dict with deployment result
        
    Example:
        result = deploy_backend_to_fly(
            github_url="https://github.com/user/repo",
            app_name="my-backend-app",
            branch="main",
            environment="production"
        )
    """
    deployer = FlyBackendDeployer(fly_api_token)
    return deployer.deploy_from_github(
        github_url=github_url,
        app_name=app_name,
        branch=branch,
        backend_folder=backend_folder,
        environment=environment
    )


if __name__ == "__main__":
    import argparse
    
    parser = argparse.ArgumentParser(description='Deploy backend to Fly.io from GitHub')
    parser.add_argument('github_url', help='GitHub repository URL')
    parser.add_argument('app_name', help='Fly.io app name')
    parser.add_argument('--branch', '-b', default='main', help='Git branch (default: main)')
    parser.add_argument('--backend-folder', '-f', default='backend', 
                       help='Backend folder name (default: backend)')
    parser.add_argument('--env', '-e', 
                       choices=['development', 'staging', 'production'],
                       default='production',
                       help='Deployment environment')
    
    args = parser.parse_args()
    
    result = deploy_backend_to_fly(
        github_url=args.github_url,
        app_name=args.app_name,
        branch=args.branch,
        backend_folder=args.backend_folder,
        environment=args.env
    )
    
    if result['success']:
        print(f"\n✅ Deployment successful!")
        print(f"🌐 App URL: {result['app_url']}")
        sys.exit(0)
    else:
        print(f"\n❌ Deployment failed!")
        print(f"Error: {result['error']}")
        sys.exit(1)
