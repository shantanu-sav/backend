"""
Example usage of Fly.io Backend Deployer

This script demonstrates how to use the FlyBackendDeployer class
to deploy backend applications to Fly.io from GitHub repositories.
"""

from deployment.fly.fly_backend_deployer import FlyBackendDeployer, deploy_backend_to_fly
import os


def example_basic_deployment():
    """Example 1: Basic deployment with defaults"""
    print("=" * 80)
    print("Example 1: Basic Deployment")
    print("=" * 80)
    
    result = deploy_backend_to_fly(
        github_url="https://github.com/username/my-fullstack-app",
        app_name="my-backend-app",
        branch="main",
        backend_folder="backend",
        environment="production"
    )
    
    if result['success']:
        print(f"✅ Deployment successful!")
        print(f"🌐 App URL: {result['app_url']}")
    else:
        print(f"❌ Deployment failed: {result['error']}")
    
    return result


def example_staging_deployment():
    """Example 2: Deploy to staging environment"""
    print("\n" + "=" * 80)
    print("Example 2: Staging Deployment")
    print("=" * 80)
    
    deployer = FlyBackendDeployer()
    
    result = deployer.deploy_from_github(
        github_url="https://github.com/username/my-fullstack-app",
        app_name="my-backend-staging",
        branch="develop",
        backend_folder="backend",
        environment="staging"
    )
    
    if result['success']:
        print(f"✅ Staging deployment successful!")
        print(f"🌐 App URL: {result['app_url']}")
    else:
        print(f"❌ Deployment failed: {result['error']}")
    
    return result


def example_custom_backend_folder():
    """Example 3: Deploy with custom backend folder name"""
    print("\n" + "=" * 80)
    print("Example 3: Custom Backend Folder")
    print("=" * 80)
    
    result = deploy_backend_to_fly(
        github_url="https://github.com/username/my-app",
        app_name="my-api-app",
        branch="main",
        backend_folder="api",  # Custom folder name
        environment="production"
    )
    
    if result['success']:
        print(f"✅ Deployment successful!")
        print(f"🌐 App URL: {result['app_url']}")
    else:
        print(f"❌ Deployment failed: {result['error']}")
    
    return result


def example_development_deployment():
    """Example 4: Deploy to development with auto-stop enabled"""
    print("\n" + "=" * 80)
    print("Example 4: Development Deployment (Auto-stop)")
    print("=" * 80)
    
    result = deploy_backend_to_fly(
        github_url="https://github.com/username/test-app",
        app_name="test-backend-dev",
        branch="feature/new-api",
        backend_folder="backend",
        environment="development"  # Auto-stop enabled to save costs
    )
    
    if result['success']:
        print(f"✅ Development deployment successful!")
        print(f"🌐 App URL: {result['app_url']}")
        print(f"💡 Auto-stop enabled - app will sleep when inactive")
    else:
        print(f"❌ Deployment failed: {result['error']}")
    
    return result


def example_with_custom_token():
    """Example 5: Using custom Fly API token"""
    print("\n" + "=" * 80)
    print("Example 5: Custom API Token")
    print("=" * 80)
    
    # Use custom token instead of environment variable
    custom_token = "your_custom_fly_api_token"
    
    deployer = FlyBackendDeployer(fly_api_token=custom_token)
    
    result = deployer.deploy_from_github(
        github_url="https://github.com/username/secure-app",
        app_name="secure-backend",
        branch="main",
        backend_folder="backend",
        environment="production"
    )
    
    if result['success']:
        print(f"✅ Deployment successful with custom token!")
        print(f"🌐 App URL: {result['app_url']}")
    else:
        print(f"❌ Deployment failed: {result['error']}")
    
    return result


def example_check_flyctl():
    """Example 6: Check if flyctl is installed"""
    print("\n" + "=" * 80)
    print("Example 6: Check flyctl Installation")
    print("=" * 80)
    
    deployer = FlyBackendDeployer()
    
    if deployer.check_flyctl_installed():
        print("✅ flyctl is installed and accessible")
    else:
        print("❌ flyctl is not installed")
        print("Install it from: https://fly.io/docs/hands-on/install-flyctl/")


def example_step_by_step():
    """Example 7: Manual step-by-step deployment"""
    print("\n" + "=" * 80)
    print("Example 7: Manual Step-by-Step Deployment")
    print("=" * 80)
    
    deployer = FlyBackendDeployer()
    
    # Step 1: Check flyctl
    print("\n📋 Step 1: Checking flyctl...")
    if not deployer.check_flyctl_installed():
        print("❌ flyctl not found. Please install it first.")
        return
    
    # Step 2: Clone repository
    print("\n📋 Step 2: Cloning repository...")
    import tempfile
    temp_dir = tempfile.mkdtemp(prefix='fly_deploy_')
    
    clone_result = deployer.clone_repository(
        github_url="https://github.com/username/my-app",
        target_dir=temp_dir,
        branch="main"
    )
    
    if not clone_result['success']:
        print(f"❌ Clone failed: {clone_result['message']}")
        return
    
    print(f"✅ Repository cloned to {temp_dir}")
    
    # Step 3: Generate deployment files
    print("\n📋 Step 3: Generating deployment files...")
    backend_path = f"{temp_dir}/backend"
    
    deployer.generate_dockerfile(backend_path)
    deployer.generate_fly_toml("my-app", backend_path, environment="production")
    
    # Step 4: Deploy
    print("\n📋 Step 4: Deploying to Fly.io...")
    deploy_result = deployer.deploy_to_fly("my-app", backend_path, "production")
    
    if deploy_result['success']:
        print(f"✅ Deployment successful!")
        print(f"🌐 App URL: {deploy_result['app_url']}")
    else:
        print(f"❌ Deployment failed: {deploy_result['error']}")
    
    # Step 5: Cleanup
    print("\n📋 Step 5: Cleaning up...")
    import shutil
    shutil.rmtree(temp_dir)
    print("✅ Temporary directory cleaned up")


# API Usage Example
def example_api_request():
    """Example 8: Using the API endpoint"""
    print("\n" + "=" * 80)
    print("Example 8: API Request")
    print("=" * 80)
    
    import requests
    
    # Example API request
    api_url = "http://localhost:8000/fly/projects/abc123/deploy"
    headers = {
        "Authorization": "Bearer YOUR_JWT_TOKEN",
        "Content-Type": "application/json"
    }
    payload = {
        "branch": "main",
        "backend_folder": "backend",
        "environment": "production"
    }
    
    print(f"📡 POST {api_url}")
    print(f"📦 Payload: {payload}")
    print("\nNote: Replace YOUR_JWT_TOKEN with actual token")
    
    # Uncomment to actually make the request
    # response = requests.post(api_url, headers=headers, json=payload)
    # result = response.json()
    # print(f"Response: {result}")


if __name__ == "__main__":
    """
    Run examples
    
    Usage:
        python example_usage.py
        
    Environment Variables:
        FLY_API_TOKEN - Fly.io API token (required)
    """
    
    # Check if API token is set
    if not os.getenv('FLY_API_TOKEN'):
        print("⚠️  Warning: FLY_API_TOKEN environment variable not set")
        print("Set it with: export FLY_API_TOKEN=your_token_here")
        print("\nRunning examples without actual deployment...\n")
    
    # Run examples (comment out to skip)
    example_check_flyctl()
    
    # Uncomment to run actual deployments
    # example_basic_deployment()
    # example_staging_deployment()
    # example_custom_backend_folder()
    # example_development_deployment()
    # example_step_by_step()
    
    # Show API usage
    example_api_request()
    
    print("\n" + "=" * 80)
    print("Examples complete!")
    print("=" * 80)
    print("\nTo run actual deployments, uncomment the deployment examples")
    print("and ensure FLY_API_TOKEN is set in your environment.")
