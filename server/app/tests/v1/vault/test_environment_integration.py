import pytest
import os
import json
from unittest.mock import patch, MagicMock
from fastapi.testclient import TestClient
import logging

# Silence warnings during tests
logging.getLogger("app").setLevel(logging.ERROR)


@pytest.fixture
def environment():
    """Fixture to provide the test environment"""
    original_env = os.environ.get("ENVIRONMENT", "local")
    # We'll return the original to restore it later
    return original_env



@pytest.fixture
def mock_hashicorp_client():
    """Fixture to mock HashiCorp Vault client behavior"""
    with patch("app.core.config.get_hashicorp_oauth_token") as mock_token:
        with patch("app.core.config.get_hashicorp_variables") as mock_vars:
            # Set up default return values that can be customized per test
            mock_token.return_value = "test-vault-token"
            mock_vars.return_value = {}  # Default empty dict, will be customized per environment
            yield {
                "token_mock": mock_token,
                "vars_mock": mock_vars,
            }


@pytest.fixture
def test_client():
    """Get a test client for FastAPI app"""
    # We need to patch environment setup functions before importing the app
    with patch("app.core.config.initialize_vault_secrets") as mock_init_vault:
        # We do a late import to ensure any environment setup happens first
        from app.main import app
        return TestClient(app)


class TestEnvironmentVaultIntegration:
    """
    Test end-to-end functionality of HashiCorp Vault integration for JWT-based authorization
    across different environments.
    """

    @pytest.mark.parametrize("env_name,jwt_secret", [
        ("local", "local_test_secret"),
        ("dev", "dev_test_secret"),
        ("prod", "prod_test_secret"),
    ])
    def test_environment_auth_and_api_access(self, env_name, jwt_secret, environment, 
                                           mock_hashicorp_client, test_client, monkeypatch):
        """
        Test JWT-based authorization with HashiCorp Vault secrets across different environments.
        
        This test:
        1. Sets up environment-specific mock responses for HashiCorp Vault
        2. Configures admin credentials through environment variables
        3. Tries to authenticate and get a JWT token
        4. Uses the token to access a protected API endpoint
        """
        # Store original environment to restore it later
        original_env = environment
        print(f"Testing environment: {env_name} (original was {original_env})")
        
        try:
            # 1. Set up the test environment
            monkeypatch.setenv("ENVIRONMENT", env_name)
            
            # Set the admin credentials that match what's expected in your auth system
            # Note: These need to match what's actually defined in the application
            monkeypatch.setenv("ADMIN_USERNAME", "admin")
            monkeypatch.setenv("ADMIN_PASSWORD", "password123") 
            
            # Always set SECRET_KEY directly for tests
            monkeypatch.setenv("SECRET_KEY", jwt_secret)
            
            # Set up HashiCorp mock responses for all environments
            # (We'll skip the assertion for local)
            if env_name != "local":
                # Configure what the HashiCorp Vault mock should return for this environment
                mock_vars = mock_hashicorp_client["vars_mock"]
                mock_vars.return_value = {
                    f"sav-{env_name}": {
                        "JWT_SECRET_KEY": jwt_secret,
                    }
                }
                
                # Force vault initialization to happen for testing
                with patch("app.core.config.environment", env_name):
                    from app.core.config import initialize_vault_secrets
                    initialize_vault_secrets(env_name)
            
            # 2. Try to authenticate to get a JWT token
            # Debugging: Print out the current admin credentials from env
            print(f"Testing with ADMIN_USERNAME={os.environ.get('ADMIN_USERNAME')}")
            print(f"Testing with ADMIN_PASSWORD={os.environ.get('ADMIN_PASSWORD')}")
            
            response = test_client.post("/auth/create_token", json={
                "username": "admin",
                "password": "password123" 
            })
            
            # If auth failed, print the response for debugging
            if response.status_code != 200:
                print(f"Auth failed with status {response.status_code}: {response.text}")
                
            # Check if authentication was successful
            assert response.status_code == 200, f"Authentication failed in {env_name} environment"
            token_data = response.json()
            assert "access_token" in token_data, "No access token returned"
            
            # 3. Try to access a protected API endpoint with the token
            headers = {"Authorization": f"Bearer {token_data['access_token']}"}
            api_response = test_client.get("/vibe/models", headers=headers)
            
            # Verify successful API access
            assert api_response.status_code == 200, f"API access failed in {env_name} environment"
            
            # 4. Check that a protected endpoint rejects without token
            no_auth_response = test_client.get("/vibe/models")
            assert no_auth_response.status_code == 401, "Protected endpoint accessible without auth"
            
            # 5. For non-local environments, verify HashiCorp Vault was used correctly
            if env_name != "local":
                # Check that get_hashicorp_variables was called
                mock_hashicorp_client["vars_mock"].assert_called()
            
        finally:
            # Restore original environment
            monkeypatch.setenv("ENVIRONMENT", original_env)

    def test_no_api_access_with_invalid_token(self, test_client, monkeypatch):
        """Test that the API rejects invalid JWT tokens"""
        # Ensure we have a SECRET_KEY set for JWT validation
        monkeypatch.setenv("SECRET_KEY", "test_secret_key")
        monkeypatch.setenv("ADMIN_USERNAME", "admin")
        monkeypatch.setenv("ADMIN_PASSWORD", "password123")
        
        # Try to access a protected endpoint with an invalid token
        headers = {"Authorization": "Bearer invalid.token.format"}
        response = test_client.get("/vibe/models", headers=headers)
        
        # Should be rejected
        assert response.status_code == 401, "API accepted an invalid token"
        assert response.json()["detail"] == "Invalid token"