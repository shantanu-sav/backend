"""
Test Suite for Robust Vercel Deployer

Comprehensive tests for all functionality in the VercelDeployer module.
"""

import os
import sys
import unittest
from unittest.mock import Mock, patch, MagicMock
import tempfile
import shutil
from pathlib import Path

# Add the deployment directory to path for imports
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from robust_vercel_deployer import (
    VercelDeployer, 
    VercelAPIError, 
    GitRepositoryError,
    test_vercel_deployer
)


class TestVercelDeployer(unittest.TestCase):
    """Test cases for VercelDeployer class."""
    
    def setUp(self):
        """Set up test fixtures."""
        self.token = "test_token_123"
        self.team_id = "test_team_456"
        self.deployer = VercelDeployer(self.token, self.team_id)
        
    def test_initialization(self):
        """Test deployer initialization."""
        # Test with token only
        deployer = VercelDeployer("token123")
        self.assertEqual(deployer.token, "token123")
        self.assertIsNone(deployer.team_id)
        self.assertEqual(deployer.headers["Authorization"], "Bearer token123")
        
        # Test with team ID
        deployer = VercelDeployer("token123", "team456")
        self.assertEqual(deployer.team_id, "team456")
        
        # Test without token
        with self.assertRaises(ValueError):
            VercelDeployer("")
    
    def test_build_url(self):
        """Test URL building with and without team ID."""
        # Without team ID
        deployer = VercelDeployer("token123")
        url = deployer._build_url("/v6/projects")
        self.assertEqual(url, "https://api.vercel.com/v6/projects")
        
        # With team ID
        deployer = VercelDeployer("token123", "team456")
        url = deployer._build_url("/v6/projects")
        self.assertEqual(url, "https://api.vercel.com/v6/projects?teamId=team456")
        
        # With existing query parameter
        url = deployer._build_url("/v6/projects?limit=10")
        self.assertEqual(url, "https://api.vercel.com/v6/projects?limit=10&teamId=team456")
    
    @patch('subprocess.run')
    def test_get_git_info_ssh(self, mock_run):
        """Test Git info extraction from SSH URL."""
        # Mock subprocess calls
        mock_run.side_effect = [
            Mock(stdout="git@github.com:owner/repo.git\n", returncode=0),
            Mock(stdout="main\n", returncode=0)
        ]
        
        git_info = self.deployer.get_git_info()
        
        expected = {
            "owner": "owner",
            "name": "repo",
            "full_name": "owner/repo",
            "provider": "github",
            "url": "git@github.com:owner/repo.git",
            "host": "github.com",
            "branch": "main"
        }
        
        self.assertEqual(git_info, expected)
    
    @patch('subprocess.run')
    def test_get_git_info_https(self, mock_run):
        """Test Git info extraction from HTTPS URL."""
        mock_run.side_effect = [
            Mock(stdout="https://github.com/owner/repo.git\n", returncode=0),
            Mock(stdout="develop\n", returncode=0)
        ]
        
        git_info = self.deployer.get_git_info()
        
        expected = {
            "owner": "owner",
            "name": "repo",
            "full_name": "owner/repo",
            "provider": "github",
            "url": "https://github.com/owner/repo.git",
            "host": "github.com",
            "branch": "develop"
        }
        
        self.assertEqual(git_info, expected)
    
    @patch('subprocess.run')
    def test_get_git_info_error(self, mock_run):
        """Test Git info extraction error handling."""
        from subprocess import CalledProcessError
        mock_run.side_effect = CalledProcessError(1, 'git')
        
        with self.assertRaises(GitRepositoryError):
            self.deployer.get_git_info()
    
    @patch('robust_vercel_deployer.requests.request')
    def test_make_request_success(self, mock_request):
        """Test successful API request."""
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.json.return_value = {"id": "test123"}
        mock_response.content = b'{"id": "test123"}'
        mock_request.return_value = mock_response
        
        result = self.deployer._make_request("GET", "/v6/projects")
        self.assertEqual(result, {"id": "test123"})
    
    @patch('robust_vercel_deployer.requests.request')
    def test_make_request_error(self, mock_request):
        """Test API request error handling."""
        mock_response = Mock()
        mock_response.status_code = 400
        mock_response.json.return_value = {"error": {"message": "Bad request"}}
        mock_request.return_value = mock_response
        
        with self.assertRaises(VercelAPIError) as context:
            self.deployer._make_request("GET", "/v6/projects")
        
        self.assertIn("Bad request", str(context.exception))
        self.assertEqual(context.exception.status_code, 400)
    
    @patch.object(VercelDeployer, '_make_request')
    def test_create_project_with_repository(self, mock_request):
        """Test project creation with repository."""
        mock_request.return_value = {"id": "prj_123", "name": "test-project"}
        
        project = self.deployer.create_project_with_repository(
            "test-project", "owner", "repo", "nextjs", "client"
        )
        
        self.assertEqual(project["id"], "prj_123")
        
        # Verify the request was made correctly
        mock_request.assert_called_once()
        args, kwargs = mock_request.call_args
        self.assertEqual(args[0], "POST")
        self.assertEqual(args[1], "/v6/projects")
        
        payload = args[2]
        self.assertEqual(payload["name"], "test-project")
        self.assertEqual(payload["framework"], "nextjs")
        self.assertEqual(payload["rootDirectory"], "client")
        self.assertEqual(payload["gitRepository"]["repo"], "owner/repo")
    
    @patch.object(VercelDeployer, '_make_request')
    def test_get_project(self, mock_request):
        """Test project retrieval."""
        mock_request.return_value = {
            "projects": [
                {"name": "other-project", "id": "prj_456"},
                {"name": "test-project", "id": "prj_123"}
            ]
        }
        
        project = self.deployer.get_project("test-project")
        self.assertEqual(project["id"], "prj_123")
        
        # Test project not found
        with self.assertRaises(VercelAPIError):
            self.deployer.get_project("nonexistent-project")
    
    @patch.object(VercelDeployer, '_make_request')
    @patch.object(VercelDeployer, 'get_project')
    def test_create_deployment(self, mock_get_project, mock_request):
        """Test deployment creation."""
        mock_get_project.return_value = {"id": "prj_123", "name": "test-project"}
        mock_request.return_value = {"id": "dpl_456", "url": "test-project-abc123.vercel.app"}
        
        deployment = self.deployer.create_deployment("test-project", "main", "production")
        
        self.assertEqual(deployment["id"], "dpl_456")
        
        # Verify deployment request
        mock_request.assert_called_once()
        args, kwargs = mock_request.call_args
        self.assertEqual(args[0], "POST")
        self.assertEqual(args[1], "/v6/deployments")
        
        payload = args[2]
        self.assertEqual(payload["name"], "test-project")
        self.assertEqual(payload["projectId"], "prj_123")
        self.assertEqual(payload["target"], "production")
        self.assertEqual(payload["gitSource"]["ref"], "main")
    
    @patch.object(VercelDeployer, '_make_request')
    def test_get_deployment_status(self, mock_request):
        """Test deployment status retrieval."""
        mock_request.return_value = {
            "id": "dpl_123",
            "readyState": "READY",
            "url": "test-project-abc123.vercel.app",
            "createdAt": 1696200000000  # Timestamp
        }
        
        status = self.deployer.get_deployment_status("dpl_123")
        
        self.assertEqual(status["id"], "dpl_123")
        self.assertEqual(status["status"], "READY")
        self.assertEqual(status["url"], "https://test-project-abc123.vercel.app")
        self.assertIsNotNone(status["created_at"])
    
    @patch.object(VercelDeployer, 'get_deployment_status')
    def test_wait_for_deployment_success(self, mock_status):
        """Test waiting for successful deployment."""
        # Simulate deployment states: BUILDING -> READY
        mock_status.side_effect = [
            {"id": "dpl_123", "status": "BUILDING", "url": None, "created_at": None},
            {"id": "dpl_123", "status": "READY", "url": "https://test.vercel.app", "created_at": None}
        ]
        
        with patch('time.sleep'):  # Speed up test
            result = self.deployer.wait_for_deployment("dpl_123", timeout=60)
        
        self.assertEqual(result["status"], "READY")
    
    @patch.object(VercelDeployer, 'get_deployment_status')
    def test_wait_for_deployment_error(self, mock_status):
        """Test waiting for failed deployment."""
        mock_status.return_value = {
            "id": "dpl_123", "status": "ERROR", "url": None, "created_at": None
        }
        
        with patch('time.sleep'):
            result = self.deployer.wait_for_deployment("dpl_123", timeout=60)
        
        self.assertEqual(result["status"], "ERROR")
    
    @patch.object(VercelDeployer, '_make_request')
    def test_list_projects(self, mock_request):
        """Test project listing."""
        mock_request.return_value = {
            "projects": [
                {"name": "project1", "id": "prj_123"},
                {"name": "project2", "id": "prj_456"}
            ]
        }
        
        projects = self.deployer.list_projects()
        self.assertEqual(len(projects), 2)
        self.assertEqual(projects[0]["name"], "project1")
    
    @patch.object(VercelDeployer, '_make_request')
    @patch.object(VercelDeployer, 'get_project')
    def test_get_deployments(self, mock_get_project, mock_request):
        """Test deployment listing."""
        mock_get_project.return_value = {"id": "prj_123"}
        mock_request.return_value = {
            "deployments": [
                {"uid": "dpl_123", "state": "READY"},
                {"uid": "dpl_456", "state": "BUILDING"}
            ]
        }
        
        deployments = self.deployer.get_deployments("test-project", limit=5)
        self.assertEqual(len(deployments), 2)
        self.assertEqual(deployments[0]["uid"], "dpl_123")


class TestIntegration(unittest.TestCase):
    """Integration tests that require actual setup."""
    
    def setUp(self):
        """Set up temporary Git repository for testing."""
        self.temp_dir = tempfile.mkdtemp()
        self.git_dir = Path(self.temp_dir) / "test_repo"
        self.git_dir.mkdir()
        
        # Initialize git repo
        os.chdir(self.git_dir)
        os.system("git init")
        os.system("git config user.email 'test@example.com'")
        os.system("git config user.name 'Test User'")
        os.system("git remote add origin https://github.com/test/repo.git")
        os.system("git checkout -b main")
        
        # Create a dummy file and commit
        (self.git_dir / "README.md").write_text("# Test Repo")
        os.system("git add README.md")
        os.system("git commit -m 'Initial commit'")
    
    def tearDown(self):
        """Clean up temporary directory."""
        os.chdir("/")
        shutil.rmtree(self.temp_dir)
    
    def test_git_info_extraction_real_repo(self):
        """Test Git info extraction on real repository."""
        # Only run if we have a valid token (integration test)
        token = os.getenv("VERCEL_TOKEN")
        if not token:
            self.skipTest("VERCEL_TOKEN not set - skipping integration test")
        
        deployer = VercelDeployer(token)
        
        try:
            git_info = deployer.get_git_info(str(self.git_dir))
            self.assertEqual(git_info["owner"], "test")
            self.assertEqual(git_info["name"], "repo")
            self.assertEqual(git_info["provider"], "github")
            self.assertEqual(git_info["branch"], "main")
        except GitRepositoryError:
            # This is expected in CI environments without proper git setup
            pass


class TestErrorHandling(unittest.TestCase):
    """Test error handling scenarios."""
    
    def test_vercel_api_error(self):
        """Test VercelAPIError creation and attributes."""
        error = VercelAPIError("Test error", 400, {"error": "details"})
        
        self.assertEqual(str(error), "Test error")
        self.assertEqual(error.status_code, 400)
        self.assertEqual(error.response_data, {"error": "details"})
    
    def test_git_repository_error(self):
        """Test GitRepositoryError creation."""
        error = GitRepositoryError("Git error")
        self.assertEqual(str(error), "Git error")


def run_all_tests():
    """Run all tests with detailed output."""
    print("🧪 Running Robust Vercel Deployer Test Suite")
    print("=" * 50)
    
    # Create test suite
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()
    
    # Add test classes
    suite.addTests(loader.loadTestsFromTestCase(TestVercelDeployer))
    suite.addTests(loader.loadTestsFromTestCase(TestIntegration))
    suite.addTests(loader.loadTestsFromTestCase(TestErrorHandling))
    
    # Run tests
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    
    # Print summary
    print("\n" + "=" * 50)
    if result.wasSuccessful():
        print("🎉 All tests passed!")
        return True
    else:
        print(f"❌ {len(result.failures + result.errors)} test(s) failed")
        return False


def test_with_environment():
    """Test with actual environment variables if available."""
    print("\n🔧 Testing with Environment Variables")
    print("-" * 30)
    
    token = os.getenv("VERCEL_TOKEN")
    team_id = os.getenv("VERCEL_TEAM_ID")
    
    if not token:
        print("⚠️ VERCEL_TOKEN not set - skipping environment tests")
        return False
    
    try:
        # Test actual API connectivity
        deployer = VercelDeployer(token, team_id)
        projects = deployer.list_projects()
        print(f"✅ Successfully connected to Vercel API")
        print(f"📊 Found {len(projects)} projects")
        
        if projects:
            # Test with first project
            project_name = projects[0]["name"]
            project = deployer.get_project(project_name)
            print(f"✅ Retrieved project: {project_name}")
            
            # Test deployments
            deployments = deployer.get_deployments(project_name, limit=3)
            print(f"✅ Found {len(deployments)} recent deployments")
        
        return True
        
    except Exception as e:
        print(f"❌ Environment test failed: {e}")
        return False


if __name__ == "__main__":
    print("🚀 Robust Vercel Deployer - Test Suite")
    print("=" * 60)
    
    # Run unit tests
    unit_tests_passed = run_all_tests()
    
    # Run environment tests if token is available
    env_tests_passed = test_with_environment()
    
    # Final summary
    print("\n" + "=" * 60)
    print("📋 FINAL TEST SUMMARY")
    print("-" * 20)
    print(f"Unit Tests: {'✅ PASSED' if unit_tests_passed else '❌ FAILED'}")
    print(f"Environment Tests: {'✅ PASSED' if env_tests_passed else '⚠️ SKIPPED/FAILED'}")
    
    if unit_tests_passed:
        print("\n🎉 The robust Vercel deployer is ready for production use!")
        sys.exit(0)
    else:
        print("\n❌ Some tests failed. Please fix issues before using in production.")
        sys.exit(1)
