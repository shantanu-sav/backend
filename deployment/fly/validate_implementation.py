"""
Quick validation tests for Fly.io deployment module

Run this to verify the implementation is working correctly.
"""

import sys
import os
from pathlib import Path

# Add project root to path
project_root = Path(__file__).parent.parent.parent
sys.path.insert(0, str(project_root))


def test_imports():
    """Test that all imports work correctly"""
    print("🧪 Testing imports...")
    
    try:
        from deployment.fly import FlyBackendDeployer, deploy_backend_to_fly
        print("✅ Deployment module imports successful")
    except Exception as e:
        print(f"❌ Deployment module import failed: {e}")
        return False
    
    try:
        from server.app.api.v1.router.fly_deploy_router import router
        print("✅ API router imports successful")
    except Exception as e:
        print(f"❌ API router import failed: {e}")
        return False
    
    try:
        from server.app.core.config import settings
        print("✅ Config imports successful")
        print(f"   FLY_API_TOKEN configured: {bool(settings.fly_api_token)}")
    except Exception as e:
        print(f"❌ Config import failed: {e}")
        return False
    
    return True


def test_deployer_initialization():
    """Test FlyBackendDeployer initialization"""
    print("\n🧪 Testing deployer initialization...")
    
    try:
        from deployment.fly import FlyBackendDeployer
        
        # Test with no token
        deployer = FlyBackendDeployer()
        print("✅ Deployer initialized without token")
        
        # Test with token
        deployer = FlyBackendDeployer(fly_api_token="test_token")
        print("✅ Deployer initialized with token")
        
        return True
    except Exception as e:
        print(f"❌ Deployer initialization failed: {e}")
        return False


def test_flyctl_check():
    """Test flyctl installation check"""
    print("\n🧪 Testing flyctl check...")
    
    try:
        from deployment.fly import FlyBackendDeployer
        
        deployer = FlyBackendDeployer()
        is_installed = deployer.check_flyctl_installed()
        
        if is_installed:
            print("✅ flyctl is installed and accessible")
        else:
            print("⚠️  flyctl is not installed (this is OK for basic validation)")
            print("   Install from: https://fly.io/docs/hands-on/install-flyctl/")
        
        return True
    except Exception as e:
        print(f"❌ flyctl check failed: {e}")
        return False


def test_file_generation():
    """Test Dockerfile and fly.toml generation"""
    print("\n🧪 Testing file generation...")
    
    try:
        from deployment.fly import FlyBackendDeployer
        import tempfile
        import shutil
        
        deployer = FlyBackendDeployer()
        
        # Create temp directory
        temp_dir = tempfile.mkdtemp(prefix='fly_test_')
        
        try:
            # Test Dockerfile generation
            dockerfile_path = deployer.generate_dockerfile(temp_dir)
            if os.path.exists(dockerfile_path):
                print("✅ Dockerfile generated successfully")
            else:
                print("❌ Dockerfile not generated")
                return False
            
            # Test fly.toml generation
            fly_toml_path = deployer.generate_fly_toml(
                "test-app", 
                temp_dir, 
                environment="production"
            )
            if os.path.exists(fly_toml_path):
                print("✅ fly.toml generated successfully")
            else:
                print("❌ fly.toml not generated")
                return False
            
            return True
            
        finally:
            # Cleanup
            shutil.rmtree(temp_dir)
            
    except Exception as e:
        print(f"❌ File generation failed: {e}")
        return False


def test_api_router_registration():
    """Test that API router is registered"""
    print("\n🧪 Testing API router registration...")
    
    try:
        from server.app.main import app
        
        # Check if fly routes are registered
        routes = [route.path for route in app.routes]
        
        expected_routes = [
            "/fly/projects/{project_uid}/deploy",
            "/fly/projects/{project_uid}/deployment-status",
            "/fly/projects/{project_uid}/deployment"
        ]
        
        all_registered = True
        for expected_route in expected_routes:
            if any(expected_route in route for route in routes):
                print(f"✅ Route registered: {expected_route}")
            else:
                print(f"❌ Route NOT registered: {expected_route}")
                all_registered = False
        
        return all_registered
        
    except Exception as e:
        print(f"❌ Router registration check failed: {e}")
        return False


def test_config_validation():
    """Test configuration validation"""
    print("\n🧪 Testing configuration...")
    
    try:
        from server.app.core.config import settings
        
        # Check fly_api_token field exists
        if hasattr(settings, 'fly_api_token'):
            print("✅ fly_api_token field exists in settings")
        else:
            print("❌ fly_api_token field missing in settings")
            return False
        
        # Check token status
        if settings.fly_api_token:
            print(f"✅ FLY_API_TOKEN is configured")
        else:
            print("⚠️  FLY_API_TOKEN not set (this is OK for validation)")
            print("   Set with: export FLY_API_TOKEN=your_token")
        
        return True
        
    except Exception as e:
        print(f"❌ Config validation failed: {e}")
        return False


def run_all_tests():
    """Run all validation tests"""
    print("=" * 80)
    print("Fly.io Deployment Module Validation")
    print("=" * 80)
    
    tests = [
        ("Imports", test_imports),
        ("Deployer Initialization", test_deployer_initialization),
        ("Flyctl Check", test_flyctl_check),
        ("File Generation", test_file_generation),
        ("API Router Registration", test_api_router_registration),
        ("Configuration", test_config_validation),
    ]
    
    results = []
    for test_name, test_func in tests:
        try:
            result = test_func()
            results.append((test_name, result))
        except Exception as e:
            print(f"\n❌ Test '{test_name}' crashed: {e}")
            results.append((test_name, False))
    
    # Print summary
    print("\n" + "=" * 80)
    print("Test Summary")
    print("=" * 80)
    
    passed = sum(1 for _, result in results if result)
    total = len(results)
    
    for test_name, result in results:
        status = "✅ PASS" if result else "❌ FAIL"
        print(f"{status} - {test_name}")
    
    print("=" * 80)
    print(f"Results: {passed}/{total} tests passed")
    
    if passed == total:
        print("🎉 All tests passed! Implementation is valid.")
        return True
    else:
        print("⚠️  Some tests failed. Please check the errors above.")
        return False


if __name__ == "__main__":
    success = run_all_tests()
    sys.exit(0 if success else 1)
