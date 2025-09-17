#!/usr/bin/env python3
"""
Example implementation showing how to use the ReactNodeDeployer programmatically
"""

import os
import sys
from pathlib import Path

# Add the deployment module to the path
sys.path.append(os.path.dirname(__file__))

from deploy import ReactNodeDeployer

def example_basic_deployment():
    """Basic deployment example"""
    print("🚀 Example 1: Basic Deployment")
    
    # Initialize the deployer
    deployer = ReactNodeDeployer()
    
    # Define deployment parameters
    project_path = "/root/projects/mummy_kichan"  # Your React+Node.js project path
    app_name = "my-app-example"
    environment = "preview"  # preview, development, staging, production
    
    try:
        # Deploy the application
        result = deployer.deploy(
            project_path=project_path,
            app_name=app_name,
            environment=environment
        )
        
        if result['success']:
            print("✅ Deployment successful!")
            print(f"🌐 App URL: {result['urls']['app_url']}")
            print(f"📡 API URL: {result['urls']['api_url']}")
        else:
            print(f"❌ Deployment failed: {result['error']}")
            
    except Exception as e:
        print(f"💥 Error: {e}")

def example_generate_files_only():
    """Example: Generate Dockerfile and fly.toml without deploying"""
    print("\n🛠️  Example 2: Generate Files Only")
    
    deployer = ReactNodeDeployer()
    project_path = "/root/projects/mummy_kichan"
    
    try:
        # Check if project structure is valid (basic check)
        from pathlib import Path
        path = Path(project_path)
        if (path / "package.json").exists() and (path / "client").exists() and (path / "server").exists():
            print("✅ Project structure is valid")
            
            # Generate deployment files
            dockerfile_path = deployer.generate_dockerfile(project_path)
            fly_toml_path = deployer.generate_fly_toml(
                project_path, 
                app_name="my-app-files", 
                environment="development"
            )
            
            print(f"📄 Generated: {dockerfile_path}")
            print(f"📄 Generated: {fly_toml_path}")
        else:
            print("❌ Invalid project structure")
            
    except Exception as e:
        print(f"💥 Error: {e}")

def example_multiple_environments():
    """Example: Deploy to multiple environments"""
    print("\n🌍 Example 3: Multiple Environment Deployment")
    
    deployer = ReactNodeDeployer()
    project_path = "/root/projects/mummy_kichan"
    base_app_name = "my-multi-env-app"
    
    environments = [
        {"env": "preview", "suffix": "-preview"},
        {"env": "staging", "suffix": "-staging"},
        {"env": "production", "suffix": ""}
    ]
    
    for config in environments:
        env = config["env"]
        app_name = f"{base_app_name}{config['suffix']}"
        
        print(f"\n🚀 Deploying to {env} environment...")
        print(f"📱 App name: {app_name}")
        
        try:
            # For this example, just generate files instead of deploying
            print("📄 Generating deployment files...")
            deployer.generate_dockerfile(project_path)
            deployer.generate_fly_toml(project_path, app_name, env)
            
            print(f"✅ {env.title()} files generated successfully")
                
        except Exception as e:
            print(f"💥 Error generating {env} files: {e}")

def example_custom_configuration():
    """Example: Custom deployment with validation"""
    print("\n⚙️  Example 4: Custom Configuration")
    
    # Custom project validation
    def validate_custom_project(project_path):
        """Custom validation logic"""
        path = Path(project_path)
        
        # Check for required files
        required_files = [
            "package.json",
            "client/package.json",
            "server/server.js"  # or "server/index.js"
        ]
        
        for file in required_files:
            if not (path / file).exists():
                print(f"❌ Missing required file: {file}")
                return False
        
        print("✅ Custom validation passed")
        return True
    
    # Example deployment with custom validation
    project_path = "/root/projects/mummy_kichan"
    
    if validate_custom_project(project_path):
        deployer = ReactNodeDeployer()
        
        try:
            # Generate files only for this example
            deployer.generate_dockerfile(project_path)
            deployer.generate_fly_toml(project_path, "custom-app", "development")
            print("✅ Custom deployment files generated")
            
        except Exception as e:
            print(f"💥 Custom deployment error: {e}")

def main():
    """Run all examples"""
    print("🎯 ReactNodeDeployer Usage Examples")
    print("=" * 50)
    
    # Run examples (comment out any you don't want to run)
    example_basic_deployment()
    example_generate_files_only()
    example_multiple_environments()
    example_custom_configuration()
    
    print("\n✨ Examples completed!")
    print("\n📖 Usage Tips:")
    print("- Set FLY_API_TOKEN environment variable for deployments")
    print("- Use 'preview' environment for quick testing")
    print("- Use 'production' environment for live deployments")
    print("- Always validate project structure before deploying")

if __name__ == "__main__":
    main()
