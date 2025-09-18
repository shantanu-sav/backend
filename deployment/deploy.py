"""
Automated deployment script for React+Node.js apps
Deploys existing code without any modifications by generating Dockerfile and fly.toml
"""

import os
import sys
import subprocess
import json
import shutil
import tempfile
import argparse
from pathlib import Path

# Add the deployment module to the path
sys.path.append(os.path.join(os.path.dirname(__file__), '..', 'vibe_coder_backend', 'deployment'))

# try:
#     # from fly_deployer import FlyDeployer
#     from config import DeploymentConfig, FlyConfig, FlyVMConfig
# except ImportError:
#     print("Warning: Deployment modules not found. Using direct flyctl approach.")
#     FlyDeployer = None

class ReactNodeDeployer:
    """Universal deployer for React + Node.js projects - no code modifications"""
    
    def __init__(self, fly_api_token=None):
        # Try multiple sources for FLY_API_TOKEN:
        # 1. Explicitly passed parameter
        # 2. Environment variable (GitHub Actions, local development)
        # 3. Fly.io secrets (runtime environment)
        self.fly_api_token = (
            fly_api_token or 
            os.getenv('FLY_API_TOKEN') or
            os.getenv('FLY_API_TOKEN_SECRET')  # Alternative name for Fly secrets
        )
        
    def generate_dockerfile(self, project_path):
        """Generate Dockerfile from template"""
        
        project_path = Path(project_path)
        template_path = Path(__file__).parent / 'templates' / 'Dockerfile.template'
        
        # Read template
        with open(template_path, 'r') as f:
            dockerfile_content = f.read()
        
        # Write Dockerfile
        dockerfile_path = project_path / 'Dockerfile'
        with open(dockerfile_path, 'w') as f:
            f.write(dockerfile_content)
        
        print(f"✅ Generated Dockerfile at {dockerfile_path}")
        return dockerfile_path
    
    def generate_fly_toml(self, project_path, app_name, environment):
        """Generate fly.toml from templates"""
        
        project_path = Path(project_path)
        
        # Environment-specific configurations
        config = {
            "preview": {
                "memory_mb": 256,
                "cpus": 1,
                "min_machines": 0,
                "max_machines": 1,
                "auto_stop": "true",
                "auto_start": "true",
                "health_check_grace_period": "5s",
                "template": "fly.preview.toml"
            },
            "development": {
                "memory_mb": 256,
                "cpus": 1,
                "min_machines": 0,
                "max_machines": 1,
                "auto_stop": "true",
                "auto_start": "true",
                "health_check_grace_period": "10s",
                "template": "fly.production.toml"
            },
            "staging": {
                "memory_mb": 512,
                "cpus": 1,
                "min_machines": 1,
                "max_machines": 2,
                "auto_stop": "false",
                "auto_start": "true",
                "health_check_grace_period": "15s",
                "template": "fly.production.toml"
            },
            "production": {
                "memory_mb": 1024,
                "cpus": 2,
                "min_machines": 2,
                "max_machines": 10,
                "auto_stop": "false",
                "auto_start": "true",
                "health_check_grace_period": "30s",
                "template": "fly.production.toml"
            }
        }
        
        env_config = config.get(environment, config["production"])
        template_name = env_config["template"]
        template_path = Path(__file__).parent / 'templates' / template_name
        
        # Read template
        with open(template_path, 'r') as f:
            fly_toml_content = f.read()
        
        # Replace template variables
        replacements = {
            '{app_name}': app_name,
            '{environment}': environment,
            '{memory_mb}': str(env_config["memory_mb"]),
            '{cpus}': str(env_config["cpus"]),
            '{min_machines}': str(env_config["min_machines"]),
            '{max_machines}': str(env_config["max_machines"]),
            '{auto_stop}': str(env_config["auto_stop"]).lower(),
            '{auto_start}': str(env_config["auto_start"]).lower(),
            '{health_check_grace_period}': env_config["health_check_grace_period"]
        }
        
        for placeholder, value in replacements.items():
            fly_toml_content = fly_toml_content.replace(placeholder, value)
        
        # Write fly.toml
        fly_toml_path = project_path / 'fly.toml'
        with open(fly_toml_path, 'w') as f:
            f.write(fly_toml_content)
        
        print(f"✅ Generated fly.toml at {fly_toml_path}")
        return fly_toml_path
        """Generate production-ready fly.toml configuration"""
        
        # Environment-specific configurations
        config = {
            "preview": {
                "memory_mb": 256,
                "cpus": 1,
                "min_machines": 0,
                "max_machines": 1,
                "auto_stop": True,
                "auto_start": True,
                "health_check_grace_period": "5s",
                "minimal": True
            },
            "development": {
                "memory_mb": 256,
                "cpus": 1,
                "min_machines": 0,
                "max_machines": 1,
                "auto_stop": True,
                "auto_start": True,
                "health_check_grace_period": "10s"
            },
            "staging": {
                "memory_mb": 512,
                "cpus": 1,
                "min_machines": 1,
                "max_machines": 2,
                "auto_stop": False,
                "auto_start": True,
                "health_check_grace_period": "15s"
            },
            "production": {
                "memory_mb": 1024,
                "cpus": 2,
                "min_machines": 2,
                "max_machines": 10,
                "auto_stop": False,
                "auto_start": True,
                "health_check_grace_period": "30s"
            }
        }
        
        env_config = config.get(environment, config["production"])
        
        # Use template-based generation (already implemented above)
        # Template selection and variable substitution handled by template system
        
        fly_toml_path = project_path / 'fly.toml'
        with open(fly_toml_path, 'w') as f:
            f.write(fly_toml_content)
        
        print(f"✅ Generated fly.toml at {fly_toml_path}")
        return fly_toml_path
        
    def deploy(self, project_path, app_name, environment="production"):
        """Deploy the React + Node.js app"""
        
        project_path = Path(project_path).resolve()
        
        if not project_path.exists():
            raise Exception(f"Project directory not found: {project_path}")
        
        print(f"🚀 Starting deployment from {project_path}")
        print(f"📱 App name: {app_name}")
        print(f"🌍 Environment: {environment}")
        print(f"🔧 Zero code modifications - preserving original structure")
        
        # Copy inspector script
        self._copy_inspector_js(project_path)
        # Validate the project structure
        self._validate_structure(project_path)
        
   

        # Generate deployment files
        self.generate_dockerfile(project_path)
        self.generate_fly_toml(project_path, app_name, environment)
        
        # Use direct flyctl deployment
        result = self._deploy_with_flyctl(app_name, environment, project_path)
        
        return result
    
    def _validate_structure(self, project_path):
        """Validate the React + Node.js project structure"""
        
        print(f"🔍 Validating project structure at {project_path}...")
        
        required_files = [
            'package.json',
            'client/package.json', 
            'server/package.json',
            'server/server.js',
            'client/public/inspector.js'
        ]
        
        missing_files = []
        for file_path in required_files:
            full_path = project_path / file_path
            if not full_path.exists():
                missing_files.append(file_path)
        
        if missing_files:
            raise Exception(f"Missing required files: {missing_files}")
        
        print("✅ Project structure validated")

    def _copy_inspector_js(self, project_path):
        """Copy inspector.js to the client's public directory."""
        try:
            inspector_src = Path(__file__).parent / 'templates' / 'inspector.js'
            inspector_dest = project_path / 'client' / 'public' / 'inspector.js'

            if not inspector_src.exists():
                print(f"⚠️ Warning: inspector.js template not found at {inspector_src}")
                return

            inspector_dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(inspector_src, inspector_dest)
            print(f"✅ Copied inspector.js to {inspector_dest}")
        except Exception as e:
            print(f"❌ Failed to copy inspector.js: {e}")
    
    def _deploy_with_flyctl(self, app_name, environment, project_path):
        """Deploy using flyctl directly"""
        
        try:
            # Change to the project directory
            original_dir = os.getcwd()
            os.chdir(project_path)
            
            # Get environment with PATH and tokens
            env = self._get_env()
            
            # Check if flyctl is available
            result = subprocess.run(['flyctl', 'version'], 
                                  capture_output=True, text=True, env=env)
            if result.returncode != 0:
                raise Exception("flyctl not found. Please install Fly CLI first.")
            
            # Check if app exists, create if not
            print(f"🔍 Checking if app {app_name} exists...")
            apps_result = subprocess.run(['flyctl', 'apps', 'list'], 
                                       capture_output=True, text=True,
                                       env=env)
            print(apps_result.stdout)
            if app_name not in apps_result.stdout:
                print(f"🆕 Creating new app: {app_name}")
                create_result = subprocess.run(['flyctl', 'apps', 'create', app_name],
                                             capture_output=True, text=True,
                                             env=env)
                if create_result.returncode != 0:
                    raise Exception(f"Failed to create app: {create_result.stderr}")
            
            # Deploy the app
            print(f"🚀 Deploying {app_name} to Fly.io...")
            deploy_result = subprocess.run(['flyctl', 'deploy', '--remote-only'],
                                         capture_output=True, text=True,
                                         env=env)
            
            if deploy_result.returncode != 0:
                raise Exception(f"Deployment failed: {deploy_result.stderr}")
            
            # Get app info
            info_result = subprocess.run(['flyctl', 'info', '--json'],
                                       capture_output=True, text=True,
                                       env=env)
            
            app_info = {}
            if info_result.returncode == 0:
                try:
                    app_info = json.loads(info_result.stdout)
                except json.JSONDecodeError:
                    pass
            
            return {
                'success': True,
                'app_name': app_name,
                'environment': environment,
                'project_path': str(project_path),
                'urls': {
                    'app_url': f"https://{app_name}.fly.dev",
                    'api_url': f"https://{app_name}.fly.dev/vibe"
                },
                'deployment_output': deploy_result.stdout,
                'app_info': app_info
            }
            
        except Exception as e:
            return {
                'success': False,
                'error': str(e),
                'app_name': app_name,
                'project_path': str(project_path)
            }
        finally:
            # Return to original directory
            os.chdir(original_dir)
    
    def _update_fly_config(self, app_name, environment):
        """Update fly.toml with correct app name and environment settings"""
        
        fly_config = f'''app = "{app_name}"
primary_region = "iad"

[build]

[http_service]
  internal_port = 3000
  force_https = true
  auto_stop_machines = true
  auto_start_machines = true
  min_machines_running = 1

[[vm]]
  cpu_kind = "shared"
  cpus = 1
  memory_mb = {512 if environment == 'production' else 256}

[env]
  NODE_ENV = "{environment}"
  PORT = "5000"
'''
        
        with open('fly.toml', 'w') as f:
            f.write(fly_config)
        
        print(f"✅ Updated fly.toml for {environment} environment")
    
    def _get_env(self):
        """Get environment variables for flyctl"""
        env = os.environ.copy()
        if self.fly_api_token:
            env['FLY_API_TOKEN'] = self.fly_api_token
        
        # Ensure flyctl is in PATH
        if '/root/.fly/bin' not in env.get('PATH', ''):
            env['PATH'] = f"/root/.fly/bin:{env.get('PATH', '')}"
        
        return env


def deploy_react_node_app(project_path, app_name, environment="production"):
    """
    Main function to deploy React + Node.js app without code modifications
    
    Args:
        project_path: path to the React + Node.js project
        app_name: name for the Fly.io app
        environment: deployment environment (development, staging, production)
    """
    
    try:
        deployer = ReactNodeDeployer()
        
        print(f"🚀 Deploying React + Node.js app to {environment}")
        print(f"📁 Project path: {project_path}")
        print(f"📱 App name: {app_name}")
        print(f"🔧 Zero code modifications - generating deployment files")
        
        result = deployer.deploy(
            project_path=project_path,
            app_name=app_name, 
            environment=environment
        )
        
        if result['success']:
            print("\n🎉 Deployment successful!")
            print(f"📁 Project: {result['project_path']}")
            print(f"🌐 App URL: {result['urls']['app_url']}")
            print(f"📡 API URL: {result['urls']['api_url']}")
            print(f"🏗️  Architecture: React frontend + Node.js backend via nginx proxy")
        else:
            print("\n❌ Deployment failed!")
            print(f"📁 Project: {result.get('project_path', project_path)}")
            print(f"Error: {result['error']}")
            
        return result
        
    except Exception as e:
        print(f"💥 Deployment error: {e}")
        return {
            'success': False,
            'error': str(e),
            'project_path': project_path,
            'app_name': app_name
        }


def deploy_mummy_kitchen(environment="production", app_name=None):
    """
    Main function to deploy Mummy Kitchen without code modifications
    
    Args:
        environment: deployment environment (development, staging, production)
        app_name: custom app name (defaults to mummy-kitchen-{env})
    """
    
    if not app_name:
        app_name = f"mummy-kitchen-{environment}" if environment != "production" else "mummy-kitchen"
    
    try:
        deployer = ReactNodeDeployer()
        
        print(f"🚀 Deploying Mummy Kitchen to {environment}")
        print(f"📱 App name: {app_name}")
        print(f"🔧 No code modifications - using existing structure")
        
        # Use the universal deployment method with mummy_kichan path
        project_path = "/root/projects/mummy_kichan"
        result = deployer.deploy(project_path=project_path, app_name=app_name, environment=environment)
        
        if result['success']:
            print("\n🎉 Deployment successful!")
            print(f"🌐 App URL: {result['urls']['app_url']}")
            print(f"� API URL: {result['urls']['api_url']}")
            print(f"🏗️  Architecture: React frontend + Node.js backend via nginx proxy")
        else:
            print("\n❌ Deployment failed!")
            print(f"Error: {result['error']}")
            
        return result
        
    except Exception as e:
        print(f"💥 Deployment error: {e}")
        return {
            'success': False,
            'error': str(e)
        }


if __name__ == "__main__":
    import argparse
    
    parser = argparse.ArgumentParser(description='Deploy React+Node.js app to Fly.io with zero code modifications')
    parser.add_argument('project_path', 
                       help='Path to the React+Node.js project directory')
    parser.add_argument('app_name',
                       help='Name for the Fly.io app (must be unique)')
    parser.add_argument('--env', '-e', 
                       choices=['preview', 'development', 'staging', 'production'],
                       default='production',
                       help='Deployment environment (preview=minimal config for quick testing)')
    parser.add_argument('--dry-run', '-d', action='store_true',
                       help='Validate structure and generate files without deploying')
    parser.add_argument('--generate-only', '-g', action='store_true',
                       help='Only generate Dockerfile and fly.toml without deploying')
    
    args = parser.parse_args()
    
    # Resolve project path
    project_path = Path(args.project_path).resolve()
    
    if not project_path.exists():
        print(f"❌ Project path does not exist: {project_path}")
        sys.exit(1)
    
    if args.dry_run:
        try:
            deployer = ReactNodeDeployer()
            deployer._validate_structure(project_path)
            print("🎯 Dry run successful - project structure is valid")
            print(f"📁 Project directory: {project_path}")
            print(f"🏗️  Would deploy as: {args.app_name}")
            print(f"🌍 Environment: {args.env}")
        except Exception as e:
            print(f"❌ Dry run failed: {e}")
            sys.exit(1)
    elif args.generate_only:
        try:
            deployer = ReactNodeDeployer()
            deployer._validate_structure(project_path)
            deployer.generate_dockerfile(project_path)
            deployer.generate_fly_toml(project_path, args.app_name, args.env)
            print("🎯 Generated deployment files successfully")
            print(f"📁 Project directory: {project_path}")
            print(f"📄 Files created: Dockerfile, fly.toml")
        except Exception as e:
            print(f"❌ Generation failed: {e}")
            sys.exit(1)
    else:
        result = deploy_react_node_app(
            project_path=str(project_path),
            app_name=args.app_name,
            environment=args.env
        )
        
        if not result['success']:
            sys.exit(1)
