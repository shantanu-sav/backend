#!/usr/bin/env python3
"""
Simple example of using the robust Vercel deployer with the new deploy() method.

This demonstrates the complete deployment workflow in just a few lines of code.
"""

from robust_vercel_deployer import VercelDeployer, get_repo_path_for_project
from vercel_config import load_config

def main():
    """Example deployment using the new deploy method."""
    print("🚀 Vercel Deployment Example")
    print("=" * 40)
    
    # Load configuration
    config = load_config()
    deployer = VercelDeployer(config.token, config.team_id)
    
    # Example 1: Deploy with automatic repository detection
    print("\n📋 Example 1: Automatic Repository Detection")
    try:
        deployment_result = deployer.deploy(
            project_name="my-awesome-project",
            repo_path=get_repo_path_for_project(),  # Auto-detect repo path
            target="production",
            framework="nextjs",
            root_directory="client",
            wait_for_completion=True
        )
        
        print("✅ Deployment successful!")
        print(f"   Live URL: {deployment_result.get('final_url')}")
        print(f"   Status: {deployment_result.get('status')}")
        
    except Exception as e:
        print(f"❌ Deployment failed: {e}")
    
    # Example 2: Deploy with specific repository path
    print("\n📋 Example 2: Specific Repository Path")
    try:
        deployment_result = deployer.deploy(
            project_name="another-project",
            repo_path="/path/to/your/repository",
            target="preview",  # Preview deployment
            framework="react",
            wait_for_completion=False  # Don't wait for completion
        )
        
        print("✅ Deployment started!")
        print(f"   Deployment ID: {deployment_result.get('deployment_id')}")
        print(f"   Preview URL: {deployment_result.get('url')}")
        
    except Exception as e:
        print(f"❌ Deployment failed: {e}")

    # Example 3: Command-line usage
    print("\n📋 Example 3: Command-Line Usage")
    print("Command-line examples:")
    print("  python robust_vercel_deployer.py deploy my-project")
    print("  python robust_vercel_deployer.py deploy my-project /path/to/repo")
    print("  python robust_vercel_deployer.py list")
    print("  python robust_vercel_deployer.py status dpl_123456789")

if __name__ == "__main__":
    main()
