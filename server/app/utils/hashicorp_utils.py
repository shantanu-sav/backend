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

def get_hashicorp_variables(environment='prod', services: list = []):
    """
    Retrieve all secrets for a given service. Containers will need to retrieve the secrets for common and the container being run.

    :param service: container for which to retrieve secrets in the form 'common'
    :return: Dictionary of secrets retrieved
    """
    try:
        access_token = get_hashicorp_oauth_token()
        headers = {
            "X-Vault-Token": access_token,
            "X-Vault-Namespace": "admin/sav"
        }

        secrets = {}
        for service in services:
            # Add environment suffix (except for service ending with '-all')
            service = service if service.endswith('-all') else f'{service}-{environment}'
            env_variables_url = f"{url}v1/sav/data/{service}"
            r = requests.get(env_variables_url, headers=headers)

            if r.status_code == 200:
                response_json = r.json()
                service_secrets = response_json.get("data", {}).get("data", {})
                logger.info(f"Successfully retrieved {len(service_secrets)} secrets from Vault for service: {service}")
                secrets[service] = service_secrets
            else:
                logger.warning(f"No secrets found in Vault service: {service}")
        return secrets
            
    except Exception as e:
        logger.error(f"Error retrieving environment variables: {str(e)}")
        raise e
