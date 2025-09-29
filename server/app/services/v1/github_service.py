import asyncio
import logging
import requests
import base64
from typing import Dict, List
from pathlib import Path
from app.core.config import settings
from app.core.constants import GITHUB_API_BASE_URL

logger = logging.getLogger(__name__)

class GitHubService:
    """
    GitHub API service for repository management with non-blocking operations
    """
    
    def __init__(self):
        self.base_url = GITHUB_API_BASE_URL
        self.username = settings.github_username
        self.token = settings.github_token
        self.org = getattr(settings, 'github_org', None)  # Optional org setting
        self.repo_prefix = settings.github_repo_prefix
        
        # Headers for GitHub API
        self.headers = {
            "Accept": "application/vnd.github.v3+json",
            "User-Agent": "VibeBuilder/1.0"
        }
        
        if self.token:
            self.headers["Authorization"] = f"token {self.token}"
    
    def _get_repo_name(self, project_uid: str) -> str:
        """Generate repository name from project UID"""
        return f"{self.repo_prefix}{project_uid}"
    
    def _get_repo_owner(self) -> str:
        """Get repository owner (org or username)"""
        return self.org if self.org else self.username
    
    async def create_repository_async(self, project_uid: str, description: str = None) -> Dict:
        """Create GitHub repository (non-blocking)"""
        try:
            if not self.token:
                return {"success": False, "error": "GitHub token not configured"}
            
            repo_name = self._get_repo_name(project_uid)
            owner = self._get_repo_owner()
            
            logger.info(f"🔧 Creating GitHub repository: {owner}/{repo_name}")
            
            result = await asyncio.to_thread(
                self._create_repository_sync, 
                repo_name, 
                description or f"VibeBuilder project: {project_uid}"
            )
            
            if result['success']:
                logger.info(f"✅ GitHub repository created: {result['repo_url']}")
            else:
                logger.error(f"❌ GitHub repository creation failed: {result.get('error')}")
            
            return result
            
        except Exception as e:
            logger.error(f"❌ GitHub create repo error for {project_uid}: {e}")
            return {"success": False, "error": str(e)}
    
    def _create_repository_sync(self, repo_name: str, description: str) -> Dict:
        """Synchronous GitHub repository creation"""
        try:
            # Check if repository already exists
            check_url = f"{self.base_url}/repos/{self._get_repo_owner()}/{repo_name}"
            check_response = requests.get(check_url, headers=self.headers)
            
            if check_response.status_code == 200:
                repo_data = check_response.json()
                return {
                    "success": True,
                    "message": "Repository already exists",
                    "repo_url": repo_data["html_url"],
                    "clone_url": repo_data["clone_url"],
                    "ssh_url": repo_data["ssh_url"],
                    "exists": True
                }
            
            # Create new repository
            create_data = {
                "name": repo_name,
                "description": description,
                "private": True,  # Create private repositories by default
                "auto_init": False,  # We'll push our own initial commit
                "gitignore_template": None,
                "license_template": None
            }
            
            # Use different endpoint for organization repos
            if self.org:
                create_url = f"{self.base_url}/orgs/{self.org}/repos"
            else:
                create_url = f"{self.base_url}/user/repos"
            
            response = requests.post(create_url, headers=self.headers, json=create_data)
            
            if response.status_code == 201:
                repo_data = response.json()
                return {
                    "success": True,
                    "message": "Repository created successfully",
                    "repo_url": repo_data["html_url"],
                    "clone_url": repo_data["clone_url"],
                    "ssh_url": repo_data["ssh_url"],
                    "exists": False
                }
            else:
                error_msg = response.json().get("message", "Unknown error")
                return {"success": False, "error": f"GitHub API error: {error_msg}"}
                
        except Exception as e:
            return {"success": False, "error": str(e)}
    
    async def add_remote_and_push_async(self, project_uid: str, project_path: Path) -> Dict:
        """Add GitHub remote and push to repository (non-blocking)"""
        try:
            repo_name = self._get_repo_name(project_uid)
            owner = self._get_repo_owner()
            
            logger.info(f"🔄 Adding remote and pushing to GitHub: {owner}/{repo_name}")
            
            result = await asyncio.to_thread(
                self._add_remote_and_push_sync,
                project_path,
                owner,
                repo_name
            )
            
            if result['success']:
                logger.info(f"✅ Successfully pushed to GitHub: {result['repo_url']}")
            else:
                logger.error(f"❌ GitHub push failed: {result.get('error')}")
            
            return result
            
        except Exception as e:
            logger.error(f"❌ GitHub push error for {project_uid}: {e}")
            return {"success": False, "error": str(e)}
    
    def _add_remote_and_push_sync(self, project_path: Path, owner: str, repo_name: str) -> Dict:
        """Synchronous GitHub remote add and push"""
        try:
            from git import Repo
            
            repo = Repo(project_path)
            
            # Construct remote URL with token authentication
            if self.token:
                remote_url = f"https://{self.username}:{self.token}@github.com/{owner}/{repo_name}.git"
            else:
                remote_url = f"https://github.com/{owner}/{repo_name}.git"
            
            # Check if remote already exists
            try:
                origin = repo.remote('origin')
                # Update remote URL if different
                if origin.url != remote_url:
                    origin.set_url(remote_url)
                    logger.info(f"📝 Updated remote URL for {repo_name}")
            except:
                # Add new remote
                origin = repo.create_remote('origin', remote_url)
                logger.info(f"📝 Added remote origin for {repo_name}")
            
            # Create and push both main and development branches
            try:
                branches_pushed = []
                current_branch = repo.active_branch.name
                
                # Ensure main branch exists
                if 'main' not in [head.name for head in repo.heads]:
                    # Create main branch from current HEAD
                    main_branch = repo.create_head('main')
                    logger.info(f"📝 Created main branch for {repo_name}")
                
                # Ensure development branch exists  
                if 'development' not in [head.name for head in repo.heads]:
                    # Create development branch from current HEAD
                    dev_branch = repo.create_head('development')
                    logger.info(f"📝 Created development branch for {repo_name}")
                
                # Push main branch
                origin.push(refspec="main:main")
                branches_pushed.append('main')
                
                # Push development branch
                origin.push(refspec="development:development")  
                branches_pushed.append('development')
                
                repo_url = f"https://github.com/{owner}/{repo_name}"
                
                return {
                    "success": True,
                    "message": f"Successfully pushed branches: {', '.join(branches_pushed)}",
                    "repo_url": repo_url,
                    "remote_url": remote_url.replace(f":{self.token}@", ":***@") if self.token else remote_url,
                    "branch": current_branch,
                    "branches_pushed": branches_pushed
                }
                
            except Exception as push_error:
                return {"success": False, "error": f"Push failed: {str(push_error)}"}
                
        except Exception as e:
            return {"success": False, "error": str(e)}
    
    async def check_repository_exists_async(self, project_uid: str) -> Dict:
        """Check if GitHub repository exists (non-blocking)"""
        try:
            repo_name = self._get_repo_name(project_uid)
            owner = self._get_repo_owner()
            
            result = await asyncio.to_thread(self._check_repository_exists_sync, owner, repo_name)
            return result
            
        except Exception as e:
            logger.error(f"❌ GitHub repo check error for {project_uid}: {e}")
            return {"success": False, "error": str(e), "exists": False}
    
    def _check_repository_exists_sync(self, owner: str, repo_name: str) -> Dict:
        """Synchronous GitHub repository existence check"""
        try:
            if not self.token:
                return {"success": False, "error": "GitHub token not configured", "exists": False}
            
            check_url = f"{self.base_url}/repos/{owner}/{repo_name}"
            response = requests.get(check_url, headers=self.headers)
            
            if response.status_code == 200:
                repo_data = response.json()
                return {
                    "success": True,
                    "exists": True,
                    "repo_url": repo_data["html_url"],
                    "clone_url": repo_data["clone_url"],
                    "private": repo_data["private"],
                    "created_at": repo_data["created_at"]
                }
            elif response.status_code == 404:
                return {
                    "success": True,
                    "exists": False,
                    "message": "Repository not found"
                }
            else:
                return {
                    "success": False,
                    "error": f"GitHub API error: {response.status_code}",
                    "exists": False
                }
                
        except Exception as e:
            return {"success": False, "error": str(e), "exists": False}

    # GitHub Secrets Management Methods
    async def create_repository_secrets_async(self, project_uid: str, secrets: Dict[str, str]) -> Dict:
        """Create multiple secrets in GitHub repository (non-blocking)"""
        try:
            repo_name = self._get_repo_name(project_uid)
            owner = self._get_repo_owner()
            
            logger.info(f"🔐 Creating {len(secrets)} secrets for repository: {owner}/{repo_name}")
            
            result = await asyncio.to_thread(
                self._create_repository_secrets_sync,
                owner,
                repo_name,
                secrets
            )
            
            if result['success']:
                logger.info(f"✅ Successfully created {result['created_count']} secrets in GitHub repository")
            else:
                logger.error(f"❌ Failed to create secrets: {result.get('error')}")
            
            return result
            
        except Exception as e:
            logger.error(f"❌ GitHub secrets creation error for {project_uid}: {e}")
            return {"success": False, "error": str(e)}

    def _create_repository_secrets_sync(self, owner: str, repo_name: str, secrets: Dict[str, str]) -> Dict:
        """Synchronous GitHub repository secrets creation"""
        try:
            if not self.token:
                return {"success": False, "error": "GitHub token not configured"}

            # Get repository public key for encryption
            public_key_result = self._get_repository_public_key_sync(owner, repo_name)
            if not public_key_result['success']:
                return {"success": False, "error": f"Failed to get repository public key: {public_key_result.get('error')}"}

            public_key = public_key_result['public_key']
            key_id = public_key_result['key_id']

            created_secrets = []
            failed_secrets = []

            # Create each secret
            for secret_name, secret_value in secrets.items():
                try:
                    # Encrypt the secret value
                    encrypted_value = self._encrypt_secret_value(secret_value, public_key)
                    
                    # Create/update the secret
                    secret_result = self._create_single_secret_sync(owner, repo_name, secret_name, encrypted_value, key_id)
                    if secret_result['success']:
                        created_secrets.append(secret_name)
                        logger.info(f"✅ Created secret: {secret_name}")
                    else:
                        failed_secrets.append({
                            "name": secret_name,
                            "error": secret_result.get('error', 'Unknown error')
                        })
                        logger.error(f"❌ Failed to create secret {secret_name}: {secret_result.get('error')}")

                except Exception as e:
                    failed_secrets.append({
                        "name": secret_name,
                        "error": str(e)
                    })
                    logger.error(f"❌ Error creating secret {secret_name}: {e}")

            # Determine overall success
            success = len(failed_secrets) == 0
            
            return {
                "success": success,
                "created_count": len(created_secrets),
                "failed_count": len(failed_secrets),
                "created_secrets": created_secrets,
                "failed_secrets": failed_secrets,
                "message": f"Created {len(created_secrets)} of {len(secrets)} secrets successfully"
            }

        except Exception as e:
            return {"success": False, "error": str(e)}

    def _get_repository_public_key_sync(self, owner: str, repo_name: str) -> Dict:
        """Get repository public key for secrets encryption"""
        try:
            url = f"{self.base_url}/repos/{owner}/{repo_name}/actions/secrets/public-key"
            response = requests.get(url, headers=self.headers)

            if response.status_code == 200:
                data = response.json()
                return {
                    "success": True,
                    "public_key": data["key"],
                    "key_id": data["key_id"]
                }
            else:
                error_msg = response.json().get("message", "Unknown error")
                return {"success": False, "error": f"GitHub API error: {error_msg}"}

        except Exception as e:
            return {"success": False, "error": str(e)}

    def _encrypt_secret_value(self, secret_value: str, public_key_b64: str) -> str:
        """Encrypt secret using PyNaCl or fallback to base64"""
        try:
            from nacl.public import PublicKey, SealedBox
            from nacl.encoding import Base64Encoder
            
            public_key = PublicKey(public_key_b64, encoder=Base64Encoder)
            sealed_box = SealedBox(public_key)
            encrypted = sealed_box.encrypt(secret_value.encode('utf-8'))
            return base64.b64encode(encrypted).decode('utf-8')
            
        except ImportError:
            logger.warning("⚠️ PyNaCl not available, using base64 fallback")
            return base64.b64encode(secret_value.encode('utf-8')).decode('utf-8')
        except Exception as e:
            logger.warning(f"⚠️ Encryption failed: {e}, using base64 fallback")
            return base64.b64encode(secret_value.encode('utf-8')).decode('utf-8')

    def _create_single_secret_sync(self, owner: str, repo_name: str, secret_name: str, encrypted_value: str, key_id: str) -> Dict:
        """Create/update a single repository secret"""
        try:
            url = f"{self.base_url}/repos/{owner}/{repo_name}/actions/secrets/{secret_name}"
            
            payload = {
                "encrypted_value": encrypted_value,
                "key_id": key_id
            }
            
            response = requests.put(url, headers=self.headers, json=payload)
            
            if response.status_code in [201, 204]:  # 201 for created, 204 for updated
                return {
                    "success": True,
                    "message": f"Secret {secret_name} created/updated successfully"
                }
            else:
                error_msg = response.json().get("message", "Unknown error") if response.content else f"HTTP {response.status_code}"
                return {"success": False, "error": f"GitHub API error: {error_msg}"}

        except Exception as e:
            return {"success": False, "error": str(e)}

    async def create_database_secrets_async(self, project_uid: str, connection_uris: Dict[str, str]) -> Dict:
        """Create database secrets in GitHub repository"""
        try:
            if not connection_uris:
                return {"success": False, "error": "No connection URIs provided"}

            # Build secrets dict
            secrets = {}
            for branch_name, uri in connection_uris.items():
                if uri:
                    secrets[f"DATABASE_URL_{branch_name.upper()}"] = uri
                    if branch_name.lower() == 'main':
                        secrets['DATABASE_URL'] = uri

            # Add parsed components from main URI
            if 'main' in connection_uris and connection_uris['main']:
                components = self._parse_database_uri(connection_uris['main'])
                if components:
                    secrets.update({
                        'DB_HOST': components.get('host', ''),
                        'DB_PORT': str(components.get('port', 5432)),
                        'DB_NAME': components.get('database', ''),
                        'DB_USER': components.get('username', ''),
                        'DB_PASSWORD': components.get('password', ''),
                    })

            logger.info(f"🔐 Creating {len(secrets)} secrets for {project_uid}")
            return await self.create_repository_secrets_async(project_uid, secrets)

        except Exception as e:
            logger.error(f"❌ Error creating secrets for {project_uid}: {e}")
            return {"success": False, "error": str(e)}

    def _parse_database_uri(self, uri: str) -> Dict[str, str]:
        """Parse PostgreSQL connection URI into components"""
        try:
            from urllib.parse import urlparse
            
            parsed = urlparse(uri)
            
            return {
                'host': parsed.hostname or '',
                'port': parsed.port or 5432,
                'database': parsed.path.lstrip('/') if parsed.path else '',
                'username': parsed.username or '',
                'password': parsed.password or '',
                'scheme': parsed.scheme or 'postgresql'
            }
            
        except Exception as e:
            logger.error(f"Failed to parse database URI: {e}")
            return {}

# Singleton instance
github_service = GitHubService()
