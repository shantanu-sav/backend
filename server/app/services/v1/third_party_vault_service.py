"""
HashiCorp Vault Service for Third-Party Secrets Management

This service handles storing and retrieving third-party integration secrets
in HashiCorp Vault, organized by project UID and current system environment.

Vault Structure:
  third-party/
    project_{project_uid}/
      {current_environment}/  # Auto-detected from ENVIRONMENT variable
        {service_name_lowercase}
          - All secret key-value pairs for that service

Example:
  third-party/project_abc123/development/stripe
    -> STRIPE_SECRET_KEY: sk_test_xxx
    -> STRIPE_PUBLIC_KEY: pk_test_xxx
"""
import os
import json
import requests
import logging
from typing import Dict, List, Optional
from app.utils.hashicorp_utils import get_hashicorp_oauth_token, url

logger = logging.getLogger(__name__)


class ThirdPartyVaultService:
    """Service for managing third-party secrets in HashiCorp Vault"""
    
    def __init__(self):
        self.vault_url = url
        self.namespace = "admin/sav"
        # Get current environment from system
        self.current_environment = os.environ.get("ENVIRONMENT", "local").lower()
        # Map environment to vault path: dev -> vibe-dev, prod -> vibe-prod, staging -> vibe-stage
        env_mapping = {
            "development": "vibe-dev",
            "dev": "vibe-dev",
            "production": "vibe-prod",
            "prod": "vibe-prod",
            "staging": "vibe-stage",
            "stage": "vibe-stage",
            "local": "vibe-dev"  # Default local to dev
        }
        self.vault_base = env_mapping.get(self.current_environment, "vibe-dev")
    
    def _get_vault_path(self, project_uid: str) -> str:
        """
        Generate Vault path for third-party secrets
        
        Format: {vibe-dev|vibe-prod|vibe-stage}/{project_uid}
        
        Args:
            project_uid: Project unique identifier
            
        Returns:
            Vault path string (e.g., "vibe-dev/zd97w0")
        """
        # Path structure: {vibe-base}/{project_uid}
        return f"{self.vault_base}/{project_uid}"
    
    def _get_headers(self) -> Dict[str, str]:
        """Get headers for Vault API requests"""
        access_token = get_hashicorp_oauth_token()
        if not access_token:
            raise ValueError("Failed to authenticate with HashiCorp Vault")
        
        return {
            "X-Vault-Token": access_token,
            "X-Vault-Namespace": self.namespace,
            "Content-Type": "application/json"
        }
    
    def store_secrets(
        self,
        project_uid: str,
        secrets: Dict[str, str]
    ) -> Dict:
        """
        Store third-party secrets in Vault (uses current system environment)
        
        Args:
            project_uid: Project unique identifier
            secrets: Dictionary of secret key-value pairs
            
        Returns:
            Dict with success status and vault path
            
        Raises:
            Exception: If Vault operation fails
        """
        try:
            vault_path = self._get_vault_path(project_uid)
            print(f"vault path: {vault_path}")
            headers = self._get_headers()
            
            # First, retrieve existing secrets to merge
            api_path = f"{self.vault_url}v1/sav/data/{vault_path}"
            # api_path = f"{self.vault_url}v1/sav/data/vibe-dev/123"
            print(f"api path: {api_path}")
            existing_response = requests.get(api_path, headers=headers)
            print(f"existing response status: {existing_response.json()}")
            existing_secrets = {}
            if existing_response.status_code == 200:
                existing_secrets = existing_response.json().get("data", {}).get("data", {})
            
            # Merge with existing secrets
            existing_secrets.update(secrets)
            
            # Store merged secrets
            payload = {
                "data": existing_secrets
            }
            
            logger.info(f"Storing secrets in Vault at path: {vault_path}")
            
            response = requests.post(api_path, headers=headers, json=payload)
            print(f"store response status: {response.status_code}, body: {response.text}")
            
            if response.status_code in [200, 204]:
                logger.info(f"✅ Successfully stored {len(secrets)} secrets in {self.current_environment}")
                return {
                    "success": True,
                    "vault_path": vault_path,
                    "secret_keys": list(secrets.keys()),
                    "environment": self.current_environment
                }
            else:
                error_msg = f"Failed to store secrets in Vault: {response.status_code} - {response.text}"
                logger.error(error_msg)
                raise Exception(error_msg)
                
        except Exception as e:
            logger.error(f"Error storing secrets in Vault: {str(e)}")
            raise
    
    def retrieve_secrets(
        self,
        project_uid: str
    ) -> Optional[Dict[str, str]]:
        """
        Retrieve third-party secrets from Vault (uses current system environment)
        
        Args:
            project_uid: Project unique identifier
            
        Returns:
            Dictionary of secret key-value pairs or None if not found
        """
        try:
            vault_path = self._get_vault_path(project_uid)
            headers = self._get_headers()
            
            # Use KV v2 API endpoint
            api_path = f"{self.vault_url}v1/sav/data/{vault_path}"
            
            logger.info(f"Retrieving secrets from Vault path: {vault_path}")
            
            response = requests.get(api_path, headers=headers)
            
            if response.status_code == 200:
                response_json = response.json()
                secrets = response_json.get("data", {}).get("data", {})
                logger.info(f"✅ Retrieved {len(secrets)} secrets in {self.current_environment}")
                return secrets
            elif response.status_code == 404:
                logger.warning(f"No secrets found at path: {vault_path}")
                return None
            else:
                logger.error(f"Failed to retrieve secrets: {response.status_code} - {response.text}")
                return None
                
        except Exception as e:
            logger.error(f"Error retrieving secrets from Vault: {str(e)}")
            return None
    
    def update_secrets(
        self,
        project_uid: str,
        new_secrets: Dict[str, str]
    ) -> Dict:
        """
        Update existing secrets (merge with existing values, uses current system environment)
        
        Args:
            project_uid: Project unique identifier
            new_secrets: Dictionary of secrets to add/update
            
        Returns:
            Dict with success status
        """
        try:
            # Retrieve existing secrets
            existing_secrets = self.retrieve_secrets(project_uid) or {}
            
            # Merge with new secrets (new values overwrite existing)
            merged_secrets = {**existing_secrets, **new_secrets}
            
            # Store merged secrets
            return self.store_secrets(project_uid, merged_secrets)
            
        except Exception as e:
            logger.error(f"Error updating secrets: {str(e)}")
            raise
    
    def delete_secrets(
        self,
        project_uid: str,
        secret_keys: Optional[List[str]] = None
    ) -> Dict:
        """
        Delete specific secret keys or all secrets (uses current system environment)
        
        Args:
            project_uid: Project unique identifier
            secret_keys: Optional list of specific keys to delete. If None, deletes all secrets
            
        Returns:
            Dict with success status
        """
        try:
            vault_path = self._get_vault_path(project_uid)
            headers = self._get_headers()
            api_path = f"{self.vault_url}v1/sav/data/{vault_path}"
            
            if secret_keys:
                # Delete specific keys: retrieve, filter, and re-store
                existing_response = requests.get(api_path, headers=headers)
                if existing_response.status_code == 200:
                    all_secrets = existing_response.json().get("data", {}).get("data", {})
                    
                    # Remove specified keys
                    updated_secrets = {k: v for k, v in all_secrets.items() if k not in secret_keys}
                    
                    # Store updated secrets
                    payload = {"data": updated_secrets}
                    response = requests.post(api_path, headers=headers, json=payload)
                    
                    if response.status_code in [200, 204]:
                        logger.info(f"✅ Deleted {len(secret_keys)} keys in {self.current_environment}")
                        return {
                            "success": True,
                            "vault_path": vault_path,
                            "deleted_keys": secret_keys,
                            "environment": self.current_environment
                        }
                    else:
                        error_msg = f"Failed to delete secrets: {response.status_code} - {response.text}"
                        logger.error(error_msg)
                        raise Exception(error_msg)
                else:
                    raise Exception(f"Secrets not found at path: {vault_path}")
            else:
                # Delete all secrets (entire path)
                metadata_path = f"{self.vault_url}v1/sav/metadata/{vault_path}"
                response = requests.delete(metadata_path, headers=headers)
                
                if response.status_code in [200, 204]:
                    logger.info(f"✅ Deleted all secrets in {self.current_environment}")
                    return {
                        "success": True,
                        "vault_path": vault_path,
                        "message": "All secrets deleted",
                        "environment": self.current_environment
                    }
                else:
                    error_msg = f"Failed to delete secrets: {response.status_code} - {response.text}"
                    logger.error(error_msg)
                    raise Exception(error_msg)
            
        except Exception as e:
            logger.error(f"Error deleting secrets: {str(e)}")
            raise
    
    def list_secret_keys(self, project_uid: str) -> List[str]:
        """List all secret keys for a project in current environment"""
        try:
            vault_path = self._get_vault_path(project_uid)
            headers = self._get_headers()
            api_path = f"{self.vault_url}v1/sav/data/{vault_path}"
            
            response = requests.get(api_path, headers=headers)
            
            if response.status_code == 200:
                response_json = response.json()
                all_secrets = response_json.get("data", {}).get("data", {})
                secret_keys = list(all_secrets.keys())
                logger.info(f"✅ Found {len(secret_keys)} secret keys for project {project_uid} in {self.vault_base}")
                return secret_keys
            elif response.status_code == 404:
                logger.info(f"No secrets found for project {project_uid} in {self.vault_base}")
                return []
            else:
                logger.error(f"Failed to list secret keys: {response.status_code} - {response.text}")
                return []
                
        except Exception as e:
            logger.error(f"Error listing secret keys: {str(e)}")
            return []


# Singleton instance
third_party_vault_service = ThirdPartyVaultService()
