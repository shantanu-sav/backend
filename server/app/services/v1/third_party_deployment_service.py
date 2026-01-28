"""
Third-Party Deployment Service

Handles deployment of third-party secrets to backend (Fly.io) and frontend (Vercel) platforms.
"""
import os
import logging
from typing import Dict, List, Optional
import sys
from pathlib import Path

# Add deployment folder to path
deployment_path = Path(__file__).parent.parent.parent.parent.parent / "deployment"
sys.path.insert(0, str(deployment_path))

from deployment.vcl.robust_vercel_deployer import VercelDeployer
from deployment.fly.fly_backend_deployer import FlyBackendDeployer

logger = logging.getLogger(__name__)


class ThirdPartyDeploymentService:
    """
    Service for deploying third-party secrets to backend and frontend platforms.
    """

    def __init__(self):
        """Initialize deployment service with platform credentials."""
        self.fly_api_token = os.getenv('FLY_API_TOKEN') or os.getenv('FLY_API_TOKEN_SECRET')
        self.vercel_token = os.getenv('vercel_token') or os.getenv('vercel_token')
        self.vercel_team_id = os.getenv('VERCEL_TEAM_ID')
        
        logger.info("Initialized ThirdPartyDeploymentService")

    def deploy_backend_secrets(
        self,
        app_name: str,
        secrets: Dict[str, str]
    ) -> Dict:
        """
        Deploy secrets to Fly.io backend application.
        
        Args:
            app_name: Fly.io app name
            secrets: Dictionary of environment variables to set
            
        Returns:
            Deployment result with success status
        """
        try:
            if not self.fly_api_token:
                logger.error("❌ Fly.io API token not configured")
                return {
                    'success': False,
                    'error': 'Fly.io API token not configured'
                }
            
            logger.info(f"🚀 Deploying {len(secrets)} secrets to Fly.io app: {app_name}")
            
            # Initialize Fly deployer
            deployer = FlyBackendDeployer(fly_api_token=self.fly_api_token)
            
            # Set secrets on Fly.io
            result = deployer.set_fly_secrets(app_name, secrets)
            
            if result.get('success'):
                logger.info(f"✅ Successfully deployed secrets to Fly.io app: {app_name}")
                return {
                    'success': True,
                    'platform': 'fly.io',
                    'app_name': app_name,
                    'secrets_count': len(secrets),
                    'message': f'Deployed {len(secrets)} secrets to Fly.io'
                }
            else:
                logger.error(f"❌ Failed to deploy secrets to Fly.io: {result.get('error')}")
                return {
                    'success': False,
                    'platform': 'fly.io',
                    'error': result.get('error', 'Unknown error')
                }
                
        except Exception as e:
            logger.error(f"❌ Error deploying backend secrets: {str(e)}")
            return {
                'success': False,
                'platform': 'fly.io',
                'error': str(e)
            }

    def deploy_frontend_secrets(
        self,
        project_name: str,
        secrets: Dict[str, str],
        targets: Optional[List[str]] = None,
        branch: Optional[str] = "development"
    ) -> Dict:
        """
        Deploy secrets to Vercel frontend application and trigger redeployment.
        
        Args:
            project_name: Vercel project name
            secrets: Dictionary of environment variables to set
            targets: List of targets (production, preview, development)
            branch: Git branch to deploy from (defaults to 'development')
            
        Returns:
            Deployment result with success status
        """
        try:
            if not self.vercel_token:
                logger.error("❌ Vercel API token not configured")
                return {
                    'success': False,
                    'error': 'Vercel API token not configured'
                }
            
            # Default targets
            if not targets:
                targets = ["production", "preview", "development"]
            
            logger.info(f"🚀 Deploying {len(secrets)} secrets to Vercel project: {project_name}")
            
            # Initialize Vercel deployer
            deployer = VercelDeployer(
                token=self.vercel_token,
                team_id=self.vercel_team_id
            )
            
            # Set each environment variable
            set_results = []
            for key, value in secrets.items():
                try:
                    result = deployer.upsert_environment_variable(
                        project_name=project_name,
                        key=key,
                        value=value,
                        target=["preview"] 
                    )
                    set_results.append({
                        'key': key,
                        'success': True,
                        'skipped': result.get('skipped', False)
                    })
                    logger.info(f"✅ Set environment variable: {key}")
                except Exception as e:
                    logger.error(f"❌ Failed to set {key}: {str(e)}")
                    set_results.append({
                        'key': key,
                        'success': False,
                        'error': str(e)
                    })
            
            logger.info(f"✅ Successfully set {len(secrets)} environment variables for {project_name}")
            
            # Trigger deployment to apply new secrets using create_deployment for branch-wise deployment
            try:
                logger.info(f"🔄 Triggering preview deployment for {project_name} from branch '{branch}'")
                
                # Create preview deployment from specific branch (target=None for preview)
                deployment = deployer.create_deployment(
                    project_name=project_name,
                    branch=branch,
                    target=None  # Omit target for preview deployment
                )
                
                deployment_id = deployment.get("id")
                deployment_url = deployment.get("url")
                
                if deployment_id:
                    logger.info(f"✅ Deployment created: {deployment_id}")
                    
                    # Wait for deployment to complete
                    final_status = deployer.wait_for_deployment(deployment_id)
                    
                    if final_status.get('status') == 'READY':
                        final_url = final_status.get('url')
                        logger.info(f"✅ Successfully deployed to Vercel: {final_url}")
                        
                        return {
                            'success': True,
                            'platform': 'vercel',
                            'project_name': project_name,
                            'branch': branch,
                            'secrets_count': len(secrets),
                            'set_results': set_results,
                            'deployment_id': deployment_id,
                            'deployment_url': final_url,
                            'deployment_status': final_status.get('status'),
                            'message': f'Deployed {len(secrets)} secrets from branch {branch} to Vercel'
                        }
                    else:
                        logger.warning(f"⚠️ Deployment completed with status: {final_status.get('status')}")
                        return {
                            'success': True,
                            'platform': 'vercel',
                            'project_name': project_name,
                            'branch': branch,
                            'secrets_count': len(secrets),
                            'set_results': set_results,
                            'deployment_id': deployment_id,
                            'deployment_status': final_status.get('status'),
                            'message': f'Deployed {len(secrets)} secrets but deployment status: {final_status.get("status")}'
                        }
                else:
                    logger.error(f"❌ Failed to create deployment")
                    return {
                        'success': False,
                        'platform': 'vercel',
                        'error': 'Failed to create deployment - no deployment ID returned'
                    }
                    
            except Exception as deploy_error:
                logger.error(f"❌ Deployment error: {str(deploy_error)}")
                return {
                    'success': True,  # Secrets were set successfully
                    'platform': 'vercel',
                    'project_name': project_name,
                    'secrets_count': len(secrets),
                    'set_results': set_results,
                    'deployment_error': str(deploy_error),
                    'message': f'Deployed {len(secrets)} secrets but deployment failed: {str(deploy_error)}'
                }
                
        except Exception as e:
            logger.error(f"❌ Error deploying frontend secrets: {str(e)}")
            return {
                'success': False,
                'platform': 'vercel',
                'error': str(e)
            }

    def deploy_secrets_by_target(
        self,
        deployment_target: str,
        app_or_project_name,  # Can be str or dict
        secrets: Dict[str, str],
        branch: Optional[str] = "development"
    ) -> Dict:
        """
        Deploy secrets based on deployment target.
        
        Args:
            deployment_target: Target platform (frontend, backend, or both)
            app_or_project_name: App/project name on the platform (str) or dict with backend/frontend keys
            secrets: Dictionary of secrets to deploy
            branch: Git branch for frontend deployment (defaults to 'development')
            
        Returns:
            Deployment result
        """
        target = deployment_target.lower()
        
        if target == "backend":
            backend_name = app_or_project_name if isinstance(app_or_project_name, str) else app_or_project_name.get('backend')
            return self.deploy_backend_secrets(backend_name, secrets)
        elif target == "frontend":
            frontend_name = app_or_project_name if isinstance(app_or_project_name, str) else app_or_project_name.get('frontend')
            return self.deploy_frontend_secrets(frontend_name, secrets, branch=branch)
        elif target == "both":
            if isinstance(app_or_project_name, dict):
                backend_name = app_or_project_name.get('backend')
                frontend_name = app_or_project_name.get('frontend')
            else:
                # Fallback: use same name for both (shouldn't happen with proper naming)
                backend_name = app_or_project_name
                frontend_name = app_or_project_name
                
            backend_result = self.deploy_backend_secrets(backend_name, secrets)
            frontend_result = self.deploy_frontend_secrets(frontend_name, secrets, branch=branch)
            
            return {
                'success': backend_result.get('success') and frontend_result.get('success'),
                'backend': backend_result,
                'frontend': frontend_result,
                'message': 'Deployed to both backend and frontend'
            }
        else:
            return {
                'success': False,
                'error': f'Invalid deployment target: {deployment_target}'
            }


# Singleton instance
third_party_deployment_service = ThirdPartyDeploymentService()
