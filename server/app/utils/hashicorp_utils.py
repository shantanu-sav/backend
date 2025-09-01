import os
import json
import requests
import logging

logger = logging.getLogger(__name__)

url = "https://sav-development-production-public-vault-4eed6aa4.375b6081.z1.hashicorp.cloud:8200/"

def get_hashicorp_oauth_token() -> str:
    """
    Retrieves the authentication token for Hashicorp

    :returns: access token to access Hashicorp API
    """
    try:
        role_id = os.environ.get("HASHICORP_ROLE_ID")
        secret_id = os.environ.get("HASHICORP_SECRET_ID")

        if not role_id or not secret_id:
            logger.warning("HashiCorp role_id or secret_id not found in environment")
            return None

        access_token_url = f"{url}v1/auth/approle/login"

        payload = json.dumps({
            "role_id": role_id,
            "secret_id": secret_id 
        })

        headers = {
            "X-Vault-Namespace": "admin/sav",
            'content-type': 'application/json',
        }

        r = requests.post(access_token_url, headers=headers, data=payload)
        
        if r.status_code == 200:
            response_json = r.json()
            return response_json["auth"]["client_token"]
        else:
            logger.error(f"Failed to authenticate with Vault: {r.status_code} - {r.text}")
            return None
            
    except Exception as e:
        logger.error(f"Error getting HashiCorp token: {str(e)}")
        # print(f"❌ Vault authentication error: {str(e)}")
        return None

def get_environment_variables(access_token: str, service: str):
    """
    Retrieve all secrets for a given service. Containers will need to retrieve the secrets for common and the container being run.

    :param access_token: JWT access token for Hashicorp
    :param service: container for which to retrieve secrets in the form 'common'
    :return: Dictionary of secrets retrieved
    """
    try:
        headers = {
            "X-Vault-Token": access_token,
            "X-Vault-Namespace": "admin/sav"
        }
        env_variables_url = f"{url}v1/sav/data/{service}"
        
        r = requests.get(env_variables_url, headers=headers)

        if r.status_code == 200:
            response_json = r.json()
            secrets = response_json.get("data", {}).get("data", {})
            if secrets:
                # Append retrieved variables to environment variables 
                os.environ.update(secrets)
                logger.info(f"Successfully retrieved {len(secrets)} secrets from Vault for service: {service}")
            else:
                logger.warning(f"No secrets found in Vault service: {service}")
            return secrets
        else:
            logger.error(f"Failed to get secrets from Vault: {r.status_code} - {r.text}")
            return {}
            
    except Exception as e:
        logger.error(f"Error retrieving environment variables: {str(e)}")
        return {}
