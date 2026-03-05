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

    def read_env_example(self, backend_path: str) -> Dict[str, str]:
        """
        Read and parse .env.example file from backend folder.
        
        Args:
            backend_path: Path to backend directory
            
        Returns:
            Dict of environment variables
        """
        env_vars = {}
        env_example_path = os.path.join(backend_path, '.env.example')
        
        if not os.path.exists(env_example_path):
            logger.warning(f"⚠️ .env.example not found at {env_example_path}")
            return env_vars
        
        try:
            with open(env_example_path, 'r') as f:
                for line in f:
                    line = line.strip()
                    # Skip empty lines and comments
                    if not line or line.startswith('#'):
                        continue
                    
                    # Parse KEY=VALUE format
                    if '=' in line:
                        key, value = line.split('=', 1)
                        key = key.strip()
                        value = value.strip()
                        
                        # Remove quotes if present
                        if value.startswith('"') and value.endswith('"'):
                            value = value[1:-1]
                        elif value.startswith("'") and value.endswith("'"):
                            value = value[1:-1]
                        
                        env_vars[key] = value
            
            logger.info(f"✅ Read {len(env_vars)} environment variables from .env.example")
            return env_vars
            
        except Exception as e:
            logger.error(f"❌ Failed to read .env.example: {e}")
            return env_vars

    def set_fly_secrets(self, app_name: str, env_vars: Dict[str, str]) -> Dict[str, any]:
        """
        Set multiple environment variables as Fly secrets.
        
        Args:
            app_name: Fly.io app name
            env_vars: Dictionary of environment variables to set
            
        Returns:
            Dict with success status
        """
        if not env_vars:
            logger.warning("⚠️ No environment variables to set")
            return {'success': False, 'message': 'No environment variables provided'}
        
        try:
            logger.info(f"🔐 Setting {len(env_vars)} secrets for {app_name}...")
            
            # Build secrets command: flyctl secrets set KEY1=VALUE1 KEY2=VALUE2 ...
            secrets_args = [f"{key}={value}" for key, value in env_vars.items()]
            
            # Split into chunks if too many secrets (avoid command line length limits)
            chunk_size = 10
            for i in range(0, len(secrets_args), chunk_size):
                chunk = secrets_args[i:i + chunk_size]
                
                command = ['flyctl', 'secrets', 'set'] + chunk + ['--app', app_name]
                result = self._run_command(command, timeout=120)
                
                if not result['success']:
                    logger.error(f"❌ Failed to set secrets chunk {i//chunk_size + 1}: {result['stderr']}")
                    return {'success': False, 'error': result['stderr']}
                
                logger.info(f"✅ Set secrets chunk {i//chunk_size + 1}/{(len(secrets_args) + chunk_size - 1)//chunk_size}")
            
            logger.info(f"✅ All secrets set successfully for {app_name}")
            return {'success': True, 'message': f'Set {len(env_vars)} secrets'}
            
        except Exception as e:
            logger.error(f"❌ Failed to set secrets: {e}")
            return {'success': False, 'error': str(e)}

    def run_alembic_upgrade(self, app_name: str) -> Dict[str, any]:
        """
        Run alembic upgrade head command in Fly console.
        
        Args:
            app_name: Fly.io app name
            
        Returns:
            Dict with success status
        """
        try:
            logger.info(f"🔄 Running alembic upgrade head for {app_name}...")
            
            # Run alembic upgrade via flyctl ssh console
            result = self._run_command([
                'flyctl', 'ssh', 'console',
                '--app', app_name,
                '--command', 'alembic upgrade head'
            ], timeout=300)
            
            if result['success']:
                logger.info(f"✅ Alembic upgrade completed successfully")
                logger.info(f"Output: {result['stdout']}")
                return {'success': True, 'output': result['stdout']}
            else:
                logger.error(f"❌ Alembic upgrade failed: {result['stderr']}")
                return {'success': False, 'error': result['stderr']}
                
        except Exception as e:
            logger.error(f"❌ Failed to run alembic upgrade: {e}")
            return {'success': False, 'error': str(e)}

    def execute_command_with_report(self, app_name: str, command: str, description: str = "Command") -> Dict[str, any]:
        """
        Execute a command on Fly.io app and return detailed report with errors.
        
        Args:
            app_name: Fly.io app name
            command: Shell command to execute (will be wrapped in sh -c)
            description: Description of the command (for logging)
            
        Returns:
            Dict with success, stdout, stderr, exit_code, and parsed errors
        """
        try:
            logger.info(f"⚡ Executing {description} on {app_name}...")
            
            # Using --pty flag to properly allocate pseudo-terminal and handle machine states
            result = self._run_command([
                'flyctl', 'ssh', 'console',
                '--app', app_name,
                '--pty',
                '--command', f'sh -c "{command}"'
            ], timeout=300)
            
            report = {
                'success': result['success'],
                'exit_code': result['exit_code'],
                'stdout': result['stdout'],
                'stderr': result['stderr'],
                'description': description
            }
            
            # Parse errors if command failed
            if not result['success']:
                report['errors'] = self._parse_command_errors(result['stdout'], result['stderr'])
                logger.error(f"❌ {description} failed with exit code {result['exit_code']}")
            else:
                logger.info(f"✅ {description} completed successfully")
            
            return report
            
        except Exception as e:
            logger.error(f"❌ Failed to execute {description}: {e}")
            return {
                'success': False,
                'error': str(e),
                'description': description
            }
    
    def _parse_command_errors(self, stdout: str, stderr: str) -> Dict[str, any]:
        """Parse errors from command output including assertions and application errors."""
        import re
        
        errors = {
            'assertion_errors': [],
            'application_errors': [],
            'import_errors': [],
            'collection_errors': [],
            'traceback': None,
            'failed_tests': [],
            'summary': None
        }
        
        output = f"{stdout}\n{stderr}"
        
        # Extract failed test assertions with details
        assertion_pattern = r'FAILED (.*?) - (AssertionError|assert .*)'
        for match in re.finditer(assertion_pattern, output):
            errors['assertion_errors'].append({
                'test': match.group(1).strip(),
                'message': match.group(2).strip()
            })
        
        # Extract application errors (exceptions during test execution)
        app_error_patterns = [
            r'(.*?Error): (.*)',
            r'(.*?Exception): (.*)',
            r'FAILED .* - (.*?): (.*)'
        ]
        
        for pattern in app_error_patterns:
            for match in re.finditer(pattern, output):
                if 'AssertionError' not in match.group(0):
                    errors['application_errors'].append({
                        'type': match.group(1).strip(),
                        'message': match.group(2).strip()
                    })
        
        # Extract import/collection errors
        import_pattern = r'ERROR collecting .* - (ImportError|ModuleNotFoundError): (.*)'
        for match in re.finditer(import_pattern, output):
            errors['import_errors'].append({
                'type': match.group(1).strip(),
                'message': match.group(2).strip()
            })
        
        # Extract collection errors
        collection_pattern = r'ERROR collecting (.*?)\n(.*?)(?=ERROR|FAILED|====|$)'
        for match in re.finditer(collection_pattern, output, re.DOTALL):
            errors['collection_errors'].append({
                'file': match.group(1).strip(),
                'error': match.group(2).strip()[:200]  # Limit to 200 chars
            })
        
        # Extract all failed tests
        failed_pattern = r'FAILED (.*?) - (.*?)(?=\n|$)'
        for match in re.finditer(failed_pattern, output):
            errors['failed_tests'].append({
                'test': match.group(1).strip(),
                'reason': match.group(2).strip()
            })
        
        # Extract full traceback
        traceback_match = re.search(r'Traceback \(most recent call last\):(.*?)(?=\n=+|\nFAILED|\Z)', output, re.DOTALL)
        if traceback_match:
            errors['traceback'] = traceback_match.group(0).strip()
        
        # Extract test summary
        summary_patterns = [
            r'=+ (.*?(?:failed|passed|error).*?) in [\d.]+s =+',
            r'=+ (.*?(?:failed|passed|error).*?) =+',
            r'!!!+ (.*?) !!!+'
        ]
        
        for pattern in summary_patterns:
            summary_match = re.search(pattern, output)
            if summary_match:
                errors['summary'] = summary_match.group(1).strip()
                break
        
        return errors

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
            "development": {"memory_mb": 512, "cpus": 1, "min_machines": 0, "max_machines": 1},
            "production": {"memory_mb": 1024, "cpus": 2, "min_machines": 0, "max_machines": 10}
        }
        
        config = config_map.get(environment, config_map["production"])
        
        # Read template from file
        template_path = Path(__file__).parent.parent / 'templates' / 'fly.toml.template'
        
        if not template_path.exists():
            raise FlyDeployError(f"Template file not found: {template_path}")
        
        with open(template_path, 'r') as f:
            template_content = f.read()
        
        # Replace placeholders in template
        fly_toml_content = template_content.format(
            app_name=app_name,
            port=port,
            environment=environment,
            min_machines=config['min_machines']
        )
        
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

# Run migrations and start the application
CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8000"]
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

    def _is_retryable_error(self, deploy_result: Dict[str, any]) -> tuple[bool, str]:
        """
        Determine if a deployment error is retryable.
        
        Args:
            deploy_result: Result dict from _run_command
            
        Returns:
            Tuple of (is_retryable: bool, error_message: str)
        """
        stderr = deploy_result.get('stderr', '')
        
        # Check for VM launch failures (Fly.io infrastructure issues)
        if 'failed to launch VM' in stderr or 'request returned non-2xx status: 500' in stderr:
            return True, "Fly.io VM launch failure (infrastructure issue)"
        
        # Check for other transient errors that might be retryable
        transient_errors = [
            'connection refused',
            'connection timeout',
            'temporary failure',
            'service unavailable'
        ]
        
        stderr_lower = stderr.lower()
        for error_pattern in transient_errors:
            if error_pattern in stderr_lower:
                return True, f"Transient error: {error_pattern}"
        
        # Non-retryable error
        return False, deploy_result.get('stderr', 'Unknown error')

    def deploy_to_fly(
        self, 
        app_name: str, 
        backend_path: str,
        environment: str = "production",
        database_url: Optional[str] = None,
        third_party_secrets: Optional[Dict[str, str]] = None
    ) -> Dict[str, any]:
        """
        Deploy backend application to Fly.io.
        
        Args:
            app_name: Fly.io app name
            backend_path: Path to backend directory
            environment: Environment (development/staging/production)
            database_url: Database connection URL to set as secret (optional)
            third_party_secrets: Third-party integration secrets from Vault (optional)
            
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
            
            # Read .env.example for environment variables BEFORE deployment
            logger.info(f"📋 Reading .env.example for environment variables...")
            env_vars = self.read_env_example(backend_path)
            
            # Prepare all secrets to set before deployment
            secrets_to_set = {}
            
            # Add DATABASE_URL if provided (this takes priority over .env.example)
            if database_url:
                secrets_to_set['DATABASE_URL'] = database_url
                logger.info(f"🔐 Preparing DATABASE_URL secret for {app_name}")
            
            # Add env vars from .env.example (excluding DATABASE_URL)
            if env_vars:
                # Skip DATABASE_URL from .env.example - use only the passed database_url parameter
                filtered_env_vars = {k: v for k, v in env_vars.items() if k != 'DATABASE_URL'}
                secrets_to_set.update(filtered_env_vars)
                
                if 'DATABASE_URL' in env_vars:
                    logger.info(f"ℹ️ Skipping DATABASE_URL from .env.example (using provided database_url)")
                
                logger.info(f"📝 Preparing {len(filtered_env_vars)} environment variables from .env.example")
            
            # Add third-party integration secrets if provided
            if third_party_secrets:
                for key, value in third_party_secrets.items():
                    if key not in secrets_to_set:
                        secrets_to_set[key] = value
                logger.info(f"🔐 Preparing {len(third_party_secrets)} third-party integration secrets")
            
            # Set all secrets BEFORE deployment (so they're available during container startup)
            if secrets_to_set:
                logger.info(f"🔐 Setting {len(secrets_to_set)} secrets before deployment...")
                secrets_result = self.set_fly_secrets(app_name, secrets_to_set)
                if not secrets_result['success']:
                    logger.warning(f"⚠️ Failed to set secrets: {secrets_result.get('error')}")
                else:
                    logger.info(f"✅ All secrets set successfully")
            
            # Deploy with flyctl with retry logic for VM launch failures
            logger.info(f"📦 Deploying to Fly.io (this may take a few minutes)...")
            
            max_retries = 3
            deploy_result = None
            last_error = None
            
            for attempt in range(1, max_retries + 1):
                logger.info(f"🔄 Deployment attempt {attempt}/{max_retries}...")
                
                deploy_result = self._run_command(
                    ['flyctl', 'deploy', '--app', app_name, '--remote-only', '--ha=false', '--verbose', '--yes'],
                    cwd=backend_path,
                    timeout=600  # 10 minutes timeout
                )
                
                logger.info(f"Deployment attempt {attempt} result: success={deploy_result['success']}")
                
                if deploy_result['success']:
                    logger.info(f"✅ Deployment output: {deploy_result}")
                    logger.info(f"✅ Deployment successful on attempt {attempt}!")
                    break
                
                # Check if error is retryable using helper function
                is_retryable, error_msg = self._is_retryable_error(deploy_result)
                last_error = error_msg
                
                if is_retryable:
                    logger.warning(f"⚠️ Attempt {attempt}: {error_msg}")
                    
                    if attempt < max_retries:
                        wait_time = 5  # Exponential backoff: 5s, 10s, 15s
                        logger.info(f"⏳ Waiting {wait_time}s before retry...")
                        time.sleep(wait_time)
                        continue
                else:
                    # Non-retryable error, stop immediately
                    logger.error(f"❌ Deployment failed with non-retryable error: {error_msg}")
                    break
            
            # Check final result
            if not deploy_result or not deploy_result['success']:
                error_msg = last_error or deploy_result.get('stderr', 'Unknown error')
                raise FlyDeployError(f"Deployment failed after {max_retries} attempts: {error_msg}", 
                                    deploy_result.get('exit_code') if deploy_result else None)
            
            # Get app info
            app_url = f"https://{app_name}.fly.dev"
            
            # Wake up the machine before running tests
            logger.info(f"🔄 Waking up machine by hitting app URL: {app_url}")
            try:
                import requests
                wake_response = requests.get(f"{app_url}", timeout=30)
                logger.info(f"✅ Machine wake-up request completed: {wake_response.status_code}")
            except Exception as e:
                logger.warning(f"⚠️ Failed to wake up machine via URL: {e}")
            
            # Wait a few seconds for machine to be fully ready
            logger.info("⏳ Waiting 10 seconds for machine to be fully ready...")
            time.sleep(10)
            
            # Automatically run tests after successful deployment
            logger.info(f"🧪 Running tests after deployment...")
            test_result = self.execute_command_with_report(
                app_name=app_name,
                command='cd /app && pytest tests/ -v --json-report --json-report-file=/tmp/test-report.json && cat /tmp/test-report.json',
                description="Post-deployment tests"
            ) 
            logger.info(f"✅ Test results: {test_result}")
            
            return {
                'success': True,
                'app_name': app_name,
                'app_url': app_url,
                'environment': environment,
                'message': 'Deployment successful',
                'deployment_output': deploy_result['stdout'],
                'test_results': test_result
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
        database_url: Optional[str] = None,
        third_party_secrets: Optional[Dict[str, str]] = None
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
            third_party_secrets: Third-party integration secrets from Vault (optional)
            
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
            deploy_result = self.deploy_to_fly(app_name, backend_path, environment, database_url, third_party_secrets)
            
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