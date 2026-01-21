"""
Supabase Database API Service Module

This module provides reusable functions for interacting with the Supabase API
to manage database projects, branches, and connection URIs.
"""

import logging
import requests
from typing import Dict, List, Optional, Any
from dataclasses import dataclass
import time

from app.core.config import settings
from app.core.constants import SUPABASE_BASE_URL

logger = logging.getLogger(__name__)


@dataclass
class SupabaseConfig:
    """Configuration class for Supabase API settings"""
    api_key: str
    org_id: str

    @classmethod
    def from_settings(cls) -> 'SupabaseConfig':
        """Create configuration from application settings"""
        return cls(
            api_key=settings.supabase_api_key,
            org_id=settings.supabase_org_id
        )


class SupabaseAPIError(Exception):
    """Custom exception for Supabase API errors"""
    
    def __init__(self, message: str, status_code: int = None, response_body: str = None):
        self.message = message
        self.status_code = status_code
        self.response_body = response_body
        super().__init__(self.message)

    def __str__(self):
        return f"SupabaseAPIError: {self.message} (Status: {self.status_code})"


class SupabaseDBService:
    """Service class for Supabase database operations"""
    
    def __init__(self, config: Optional[SupabaseConfig] = None):
        """Initialize the Supabase DB service with configuration"""
        self.config = config or SupabaseConfig.from_settings()
        self._validate_config()
        self.headers = {
            'Authorization': f'Bearer {self.config.api_key}',
            'Content-Type': 'application/json'
        }
        logger.info("SupabaseDBService initialized successfully")
    
    def _validate_config(self) -> None:
        """Validate the configuration parameters"""
        if not self.config.api_key:
            raise ValueError("SUPABASE_API_KEY is required but not configured")
        if not self.config.org_id:
            raise ValueError("SUPABASE_ORG_ID is required but not configured")
    
    def _make_request(self, method: str, endpoint: str, **kwargs) -> Dict[str, Any]:
        """Make HTTP request to Supabase API with error handling"""
        url = f"{SUPABASE_BASE_URL.rstrip('/')}/{endpoint.lstrip('/')}"
        
        try:
            logger.debug(f"Making {method} request to {url}")
            response = requests.request(method, url, headers=self.headers, timeout=30, **kwargs)
            
            if response.status_code in [200, 201]:
                logger.debug(f"Request successful: {response.status_code}")
                return response.json()
            else:
                error_msg = f"Supabase API error: Status {response.status_code}"
                logger.error(f"{error_msg} - URL: {url} - Response: {response.text}")
                raise SupabaseAPIError(
                    message=error_msg,
                    status_code=response.status_code,
                    response_body=response.text
                )
        except requests.RequestException as e:
            logger.error(f"Request failed: {str(e)} - URL: {url}")
            raise SupabaseAPIError(f"Request failed: {str(e)}")
    
    def create_project(self, project_name: str, db_password: str, region: str = "us-east-1") -> Dict[str, Any]:
        """
        Create a new Supabase project
        
        Args:
            project_name (str): Name for the new project
            db_password (str): Database password (must be at least 6 characters)
            region (str): AWS region for the project (default: us-east-1)
            
        Returns:
            Dict containing project information including project_id
            
        Raises:
            SupabaseAPIError: If project creation fails
        """
        payload = {
            'name': project_name,
            'organization_id': self.config.org_id,
            'db_pass': db_password,
            'region': region
        }
        
        logger.info(f"Creating Supabase project: {project_name} in region {region}")
        response_data = self._make_request('POST', 'projects', json=payload)
        
        project_id = response_data.get('id')
        
        if not project_id:
            raise SupabaseAPIError("Project ID not found in response")
        
        logger.info(f"Project '{project_name}' created successfully with ID: {project_id}")
        
        return {
            'project_id': project_id,
            'project_name': project_name,
            'project_data': response_data
        }
    
    def get_all_projects(self) -> List[Dict[str, Any]]:
        """
        Get all projects for the organization
        
        Returns:
            List of dictionaries containing project information
            
        Raises:
            SupabaseAPIError: If fetching projects fails
        """
        logger.info(f"Fetching all projects for organization {self.config.org_id}")
        response_data = self._make_request('GET', 'projects')
        
        # Response might be a list directly or wrapped in a data key
        projects = response_data if isinstance(response_data, list) else response_data.get('data', [])
        
        logger.info(f"Found {len(projects)} projects")
        return projects
    
    def get_project(self, project_id: str) -> Dict[str, Any]:
        """
        Get project details
        
        Args:
            project_id (str): ID of the project
            
        Returns:
            Dict containing project information
            
        Raises:
            SupabaseAPIError: If fetching project fails
        """
        logger.info(f"Fetching project details for {project_id}")
        response_data = self._make_request('GET', f'projects/{project_id}')
        
        return response_data
    
    def create_branch(self, project_id: str, branch_name: str) -> Dict[str, Any]:
        """
        Create a new branch for a given project
        
        Note: Supabase branches work differently than Neon. This creates a preview branch.
        
        Args:
            project_id (str): ID of the project
            branch_name (str): Name for the new branch
            
        Returns:
            Dict containing branch information including branch_id
            
        Raises:
            SupabaseAPIError: If branch creation fails
        """
        payload = {
            'branch_name': branch_name,
            'git_branch': branch_name  # Git branch to track (if using Git integration)
        }
        
        logger.info(f"Creating preview branch '{branch_name}' for project {project_id}")
        response_data = self._make_request('POST', f'projects/{project_id}/branches', json=payload)
        branch_id = response_data.get('id')
        
        if not branch_id:
            raise SupabaseAPIError("Branch ID not found in response")
        
        logger.info(f"Branch '{branch_name}' created successfully with ID: {branch_id}")
        
        return {
            'branch_id': branch_id,
            'branch_name': branch_name,
            'project_id': project_id,
            'branch_data': response_data
        }
    
    def get_branches(self, project_id: str) -> List[Dict[str, str]]:
        """
        Get all branches for a given project
        
        Args:
            project_id (str): ID of the project
            
        Returns:
            List of dictionaries containing branch information
            
        Raises:
            SupabaseAPIError: If fetching branches fails
        """
        logger.info(f"Fetching branches for project {project_id}")
        response_data = self._make_request('GET', f'projects/{project_id}/branches')
        branches = response_data if isinstance(response_data, list) else response_data.get('branches', [])
        
        branch_list = []
        for branch in branches:
            branch_info = {
                'id': branch.get('id'),
                'name': branch.get('name') or branch.get('branch_name'),
                'created_at': branch.get('created_at'),
                'status': branch.get('status'),
                'is_default': branch.get('is_default', False),
                'project_ref': branch.get('project_ref'),  # Include project_ref for connection URI
                'parent_project_ref': branch.get('parent_project_ref')  # Include parent ref for reference
            }
            branch_list.append(branch_info)
            logger.debug(f"Branch Name: {branch_info['name']}, Branch ID: {branch_info['id']}, Project Ref: {branch_info['project_ref']}")
        
        logger.info(f"Found {len(branch_list)} branches for project {project_id}")
        return branch_list
    
    def get_branch_by_name(self, project_id: str, branch_name: str) -> Optional[Dict[str, str]]:
        """
        Get a specific branch by name
        
        Args:
            project_id (str): ID of the project
            branch_name (str): Name of the branch to find
            
        Returns:
            Dict containing branch information or None if not found
        """
        branches = self.get_branches(project_id)
        
        for branch in branches:
            if branch['name'] == branch_name:
                logger.info(f"Found branch '{branch_name}' with ID: {branch['id']}")
                return branch
        
        logger.warning(f"Branch '{branch_name}' not found in project {project_id}")
        return None
    
    def get_branch_details(self, branch_id_or_ref: str) -> Dict[str, Any]:
        """
        Get detailed branch information including database credentials
        
        Args:
            branch_id_or_ref (str): Branch ID or reference
            
        Returns:
            Dict containing detailed branch information including db_pass
            
        Raises:
            SupabaseAPIError: If fetching branch details fails
        """
        logger.info(f"Fetching branch details for: {branch_id_or_ref}")
        response_data = self._make_request('GET', f'branches/{branch_id_or_ref}')
        
        logger.info(f"Branch details retrieved for ref: {response_data.get('ref')}")
        return response_data
    
    def get_connection_uri(self, project_id: str, branch_name: str = None, branch_data: Dict[str, Any] = None, db_password: str = None) -> str:
        """
        Get connection URI for a specific project/branch using session pooler
        
        Args:
            project_id (str): ID of the project
            branch_name (str): Name of the branch (optional, defaults to main project)
            branch_data (dict): Branch data containing project_ref (optional, used for branches)
            db_password (str): Database password (optional, will use [PASSWORD] placeholder if not provided)
            
        Returns:
            Connection URI string (session pooler format)
            
        Raises:
            SupabaseAPIError: If fetching connection URI fails
        """
        logger.info(f"Fetching connection URI for project {project_id}, branch: {branch_name}")
        
        # Get project details which include connection info
        project_data = self.get_project(project_id)
        
        # Database name and port for pooler connection
        db_name = project_data.get('db_name') or 'postgres'
        db_port = 5432  # Session pooler uses port 5432
        
        # Determine the project reference to use
        if branch_data and branch_data.get('project_ref'):
            # Use branch's own project_ref for the connection
            # Each branch (including main) has its own project_ref
            project_ref = branch_data['project_ref']
        else:
            # Use main project's reference (when no branch data provided)
            project_ref = project_data.get('ref') or project_data.get('project_ref') or project_id
        
        if not project_ref:
            raise SupabaseAPIError("Project reference not found in project or branch data")
        
        # Get the region from project data
        region = project_data.get('region', 'us-east-1')
        
        # Construct the Supabase session pooler connection URI
        # Format: postgresql://postgres.{project_ref}:[PASSWORD]@aws-{provider}-{region}.pooler.supabase.com:5432/postgres
        # The username for pooler is: postgres.{project_ref}
        db_user = f"postgres.{project_ref}"
        db_host = f"aws-1-{region}.pooler.supabase.com"
        
        # Use provided password or placeholder
        password = db_password if db_password else '[PASSWORD]'
        connection_uri = f"postgresql://{db_user}:{password}@{db_host}:{db_port}/{db_name}"
        
        logger.info(f"Connection URI (session pooler) template retrieved: {db_user}@{db_host}:{db_port}/{db_name}")
        return connection_uri
    
    def get_connection_uris_for_all_branches(self, project_id: str, main_branch_password: str = None) -> Dict[str, str]:
        """
        Get connection URIs for all branches in a project
        
        Args:
            project_id (str): ID of the project
            main_branch_password (str): Password for the main branch (uses project creation password)
            
        Returns:
            Dictionary mapping branch names to connection URIs
        """
        branches = self.get_branches(project_id)
        connection_uris = {}
        
        for branch in branches:
            try:
                branch_name = branch['name']
                branch_ref = branch.get('project_ref')
                
                # Determine password based on branch type
                db_password = None
                if branch_name == 'main':
                    # Main branch uses the project creation password
                    db_password = main_branch_password
                    if db_password:
                        logger.info(f"Using project creation password for main branch")
                else:
                    # For non-main branches (like development), fetch branch-specific password
                    if branch_ref:
                        try:
                            branch_details = self.get_branch_details(branch_ref)
                            db_password = branch_details.get('db_pass')
                            logger.info(f"Retrieved password for branch '{branch_name}'")
                        except SupabaseAPIError as e:
                            logger.warning(f"Failed to get password for branch {branch_name}: {e.message}")
                
                uri = self.get_connection_uri(
                    project_id=project_id,
                    branch_name=branch_name,
                    branch_data=branch,
                    db_password=db_password
                )
                connection_uris[branch_name] = uri
            except SupabaseAPIError as e:
                logger.error(f"Failed to get URI for branch {branch['name']}: {e.message}")
                connection_uris[branch['name']] = None
        
        return connection_uris
    
    def get_project_api_keys(self, project_ref: str) -> Dict[str, str]:
        """
        Get API keys for a project or branch
        
        Args:
            project_ref (str): Project reference (can be main project ref or branch project_ref)
            
        Returns:
            Dict containing publishable_key and secret_key (short format keys)
            
        Raises:
            SupabaseAPIError: If fetching API keys fails
        """
        logger.info(f"Fetching API keys for project ref: {project_ref}")

        # Try multiple possible endpoints to get API keys
        try:
            # Try the api-keys endpoint first
            response_data = self._make_request('GET', f'projects/{project_ref}/api-keys')
            print(f"API Keys response data: {response_data}")

            # Extract keys from response
            # Look for new format keys (publishable and secret) - these are shorter
            publishable_key = None
            secret_key = None

            # Also keep legacy keys as fallback
            anon_key = None
            service_role_key = None

            if isinstance(response_data, list):
                # Keys are in a list format
                for key_info in response_data:
                    key_type = key_info.get('type')

                    # Prioritize new publishable/secret keys
                    if key_type == 'publishable':
                        publishable_key = key_info.get('api_key')
                    elif key_type == 'secret':
                        secret_key = key_info.get('api_key')
                    # Fallback to legacy keys
                    elif key_info.get('name') == 'anon':
                        anon_key = key_info.get('api_key')
                    elif key_info.get('name') == 'service_role':
                        service_role_key = key_info.get('api_key')
            elif isinstance(response_data, dict):
                publishable_key = response_data.get('publishable') or response_data.get('publishable_key')
                secret_key = response_data.get('secret') or response_data.get('secret_key')
                anon_key = response_data.get('anon') or response_data.get('anon_key')
                service_role_key = response_data.get('service_role') or response_data.get('service_role_key')

        except SupabaseAPIError as e:
            logger.warning(f"api-keys endpoint failed: {e.message}, trying project details endpoint")

            # Fallback: Try getting from project details
            try:
                project_data = self._make_request('GET', f'projects/{project_ref}')
                publishable_key = project_data.get('publishable_key')
                secret_key = project_data.get('secret_key')
                anon_key = project_data.get('anon_key') or project_data.get('apiKeys', {}).get('anon')
                service_role_key = project_data.get('service_role_key') or project_data.get('apiKeys', {}).get('service_role')
            except SupabaseAPIError as e2:
                logger.error(f"Failed to get API keys from both endpoints: {e2.message}")
                raise SupabaseAPIError(f"Unable to retrieve API keys for {project_ref}")

        api_keys = {
            'publishable_key': publishable_key,
            'secret_key': secret_key,
            'anon_key': anon_key,
            'service_role_key': service_role_key,
            'project_ref': project_ref,
            'api_url': f"https://{project_ref}.supabase.co",
            'rest_url': f"https://{project_ref}.supabase.co/rest/v1/"
        }

        print(f"API keys retrieved for project ref: {project_ref}")
        return api_keys

    def get_api_keys_for_all_branches(self, project_id: str) -> Dict[str, Dict[str, str]]:
        """
        Get API keys for all branches in a project
        
        Args:
            project_id (str): ID of the project
            
        Returns:
            Dictionary mapping branch names to their API keys
        """
        branches = self.get_branches(project_id)
        api_keys = {}

        for branch in branches:
            branch_name = branch['name']
            branch_ref = branch.get('project_ref')

            if branch_ref:
                try:
                    keys = self.get_project_api_keys(branch_ref)
                    api_keys[branch_name] = keys
                    print(f"Retrieved API keys for branch '{branch_name}'")
                except SupabaseAPIError as e:
                    print(f"Failed to get API keys for branch {branch_name}: {e.message}")
                    api_keys[branch_name] = None
            else:
                print(f"Branch '{branch_name}' has no project_ref")
                api_keys[branch_name] = None

        return api_keys


    def create_project_with_branches(self, project_name: str, db_password: str, region: str = "us-east-1") -> Dict[str, Any]:
        """
        Convenience method to create a project with both main and dev branches and test connectivity
        
        Args:
            project_name (str): Name for the new project
            db_password (str): Database password
            region (str): AWS region (default: us-east-1)
            
        Returns:
            Dictionary containing project, branch information, and connectivity test results
        """
        # Create project
        project_info = self.create_project(project_name, db_password, region)
        project_id = project_info['project_id']
        
        # Check project status
        max_retries = 10
        for i in range(max_retries):
            try:
                project_data = self.get_project(project_id)
                status = project_data.get('status')
                
                if status == 'ACTIVE_HEALTHY':
                    logger.info("✅ Project is active and healthy")
                    break
                else:
                    logger.info(f"Project status: {status}, waiting... ({i+1}/{max_retries})")
                    time.sleep(10)
            except Exception as e:
                logger.warning(f"Error checking project status: {e}")
                time.sleep(10)
        
        # Create dev branch
        try:
            main_branch_info = self.create_branch(project_id, 'main')
            logger.info(f"Main branch info: {main_branch_info}")
            
            dev_branch_info = self.create_branch(project_id, 'development')
            logger.info(f"Dev branch info: {dev_branch_info}")
            
            # Wait for branches to be fully deployed
            logger.info("Waiting for branches to be fully deployed...")
            max_branch_retries = 20
            branches_ready = False
            
            for i in range(max_branch_retries):
                branches = self.get_branches(project_id)
                logger.info(f"All branches (attempt {i+1}/{max_branch_retries}): {branches}")
                
                # Check if all branches have status FUNCTIONS_DEPLOYED
                all_deployed = all(
                    branch.get('status') == 'FUNCTIONS_DEPLOYED' 
                    for branch in branches
                )
                
                if all_deployed:
                    logger.info("✅ All branches are fully deployed!")
                    branches_ready = True
                    break
                else:
                    # Show status of each branch
                    for branch in branches:
                        logger.info(f"   Branch '{branch['name']}' status: {branch.get('status')}")
                    
                    logger.info(f"Branches not ready yet, waiting... ({i+1}/{max_branch_retries})")
                    time.sleep(15)
            
            if not branches_ready:
                logger.warning("⚠️ Branches did not reach FUNCTIONS_DEPLOYED status within the timeout period")
            
            # Get connection URIs with branch-specific passwords
            logger.info("Fetching connection URIs with branch-specific passwords...")
            connection_uris = self.get_connection_uris_for_all_branches(project_id, main_branch_password=db_password)
            logger.info(f"Connection URIs: {connection_uris}")
            
            # Fetch API keys for both branches
            logger.info("Fetching API keys for all branches...")
            all_api_keys = self.get_api_keys_for_all_branches(project_id)
            logger.info(f"API keys fetched for {len(all_api_keys)} branches")
            print(f"API keys fetched for {len(all_api_keys)} branches")
            
            # Extract publishable keys for storage
            api_keys_for_storage = {}
            for branch_name, keys in all_api_keys.items():
                if keys:
                    api_keys_for_storage[branch_name] = keys.get('publishable_key') or keys.get('anon_key')
                else:
                    api_keys_for_storage[branch_name] = None
            
            # Test database connectivity for both branches
            connectivity_tests = {}
            database_setup_results = {}
            rls_setup_results = {}
            
            # Test MAIN (PROD) database connectivity
            if connection_uris.get('main'):
                logger.info("Testing MAIN (PROD) database connectivity...")
                main_test_result = self.test_database_connection(connection_uris['main'])
                connectivity_tests['main'] = main_test_result
                
                if main_test_result['success']:
                    logger.info("✅ MAIN (PROD) database connectivity test PASSED!")
                    
                    # Setup database functions for main branch
                    logger.info("Setting up database functions for MAIN (PROD)...")
                    main_setup_result = self.setup_database_functions(connection_uris['main'])
                    database_setup_results['main'] = main_setup_result
                    
                    if main_setup_result['success']:
                        logger.info("✅ MAIN (PROD) database functions setup completed!")
                    else:
                        logger.error(f"❌ MAIN (PROD) database functions setup FAILED: {main_setup_result['error']}")
                    
                    # Setup automatic RLS trigger for main branch
                    logger.info("Setting up automatic RLS for MAIN (PROD)...")
                    main_rls_result = self.setup_auto_rls_trigger(connection_uris['main'])
                    rls_setup_results['main'] = main_rls_result
                    
                    if main_rls_result['success']:
                        logger.info("✅ MAIN (PROD) automatic RLS trigger setup completed!")
                    else:
                        logger.error(f"❌ MAIN (PROD) automatic RLS trigger setup FAILED: {main_rls_result['error']}")
                    
                    # Create default auth user for main branch
                    logger.info("Creating default auth user for MAIN (PROD)...")
                    main_auth_user_result = self.create_default_auth_user(
                        all_api_keys.get('main', {})
                    )
                    if main_auth_user_result['success']:
                        logger.info("✅ MAIN (PROD) default auth user created successfully!")
                    else:
                        logger.warning(f"⚠️ MAIN (PROD) default auth user creation: {main_auth_user_result.get('message', 'Failed')}")
                else:
                    logger.error(f"❌ MAIN (PROD) database connectivity test FAILED: {main_test_result['error']}")
            
            # Test DEVELOPMENT database connectivity
            if connection_uris.get('development'):
                logger.info("Testing DEVELOPMENT database connectivity...")
                dev_test_result = self.test_database_connection(connection_uris['development'])
                connectivity_tests['development'] = dev_test_result
                
                if dev_test_result['success']:
                    logger.info("✅ DEVELOPMENT database connectivity test PASSED!")
                    
                    # Setup database functions for development branch
                    logger.info("Setting up database functions for DEVELOPMENT...")
                    dev_setup_result = self.setup_database_functions(connection_uris['development'])
                    database_setup_results['development'] = dev_setup_result
                    
                    if dev_setup_result['success']:
                        logger.info("✅ DEVELOPMENT database functions setup completed!")
                    else:
                        logger.error(f"❌ DEVELOPMENT database functions setup FAILED: {dev_setup_result['error']}")
                    
                    # Setup automatic RLS trigger for development branch
                    logger.info("Setting up automatic RLS for DEVELOPMENT...")
                    dev_rls_result = self.setup_auto_rls_trigger(connection_uris['development'])
                    rls_setup_results['development'] = dev_rls_result
                    
                    if dev_rls_result['success']:
                        logger.info("✅ DEVELOPMENT automatic RLS trigger setup completed!")
                    else:
                        logger.error(f"❌ DEVELOPMENT automatic RLS trigger setup FAILED: {dev_rls_result['error']}")
                    
                    # Create default auth user for development branch
                    logger.info("Creating default auth user for DEVELOPMENT...")
                    dev_auth_user_result = self.create_default_auth_user(
                        all_api_keys.get('development', {})
                    )
                    if dev_auth_user_result['success']:
                        logger.info("✅ DEVELOPMENT default auth user created successfully!")
                    else:
                        logger.warning(f"⚠️ DEVELOPMENT default auth user creation: {dev_auth_user_result.get('message', 'Failed')}")
                else:
                    logger.error(f"❌ DEVELOPMENT database connectivity test FAILED: {dev_test_result['error']}")
            
            # Determine overall success based on connectivity tests, database setup, and RLS setup
            all_tests_passed = (
                connectivity_tests.get('main', {}).get('success', False) and
                connectivity_tests.get('development', {}).get('success', False) and
                database_setup_results.get('main', {}).get('success', False) and
                database_setup_results.get('development', {}).get('success', False) and
                rls_setup_results.get('main', {}).get('success', False) and
                rls_setup_results.get('development', {}).get('success', False)
            )
            
            if all_tests_passed:
                logger.info("🎉 Project created successfully with working DEVELOPMENT and PROD databases!")
                logger.info("🎉 Database utility functions (list_tables, list_columns) have been created!")
                logger.info("🔒 Automatic RLS (Row Level Security) has been enabled for all new tables!")
                logger.info("👤 Default authentication user created for both branches!")
            else:
                logger.warning("⚠️ Project created but some connectivity tests or setup failed. Check the results for details.")
            
            return {
                'project': project_info,
                'dev_branch': dev_branch_info,
                'all_branches': branches,
                'connection_uris': connection_uris,
                'api_keys': api_keys_for_storage,
                'connectivity_tests': connectivity_tests,
                'database_setup_results': database_setup_results,
                'rls_setup_results': rls_setup_results,
                'all_tests_passed': all_tests_passed,
                'success': True
            }
        
        except SupabaseAPIError as e:
            logger.error(f"Failed to create dev branch: {e.message}")
            
            # Delete the project since branch creation failed
            try:
                logger.info(f"Deleting project {project_id} due to branch creation failure...")
                self.delete_project(project_id)
                logger.info(f"Project {project_id} deleted successfully")
            except Exception as delete_error:
                logger.error(f"Failed to delete project {project_id}: {str(delete_error)}")
            
            return {
                'project': project_info,
                'dev_branch': None,
                'all_branches': [],
                'connection_uris': {},
                'connectivity_tests': {},
                'all_tests_passed': False,
                'success': False,
                'error': f"Failed to create database branches. Project has been deleted. Please try again. Error: {str(e)}"
            }

    def delete_project(self, project_id: str) -> bool:
        """
        Delete a Supabase project
        
        Args:
            project_id (str): ID of the project to delete
            
        Returns:
            bool: True if successful
            
        Raises:
            SupabaseAPIError: If deletion fails
        """
        logger.info(f"Deleting Supabase project: {project_id}")
        self._make_request('DELETE', f'projects/{project_id}')
        logger.info(f"Project {project_id} deleted successfully")
        return True
    
    def test_database_connection(self, connection_string: str) -> Dict[str, Any]:
        """
        Test database connectivity with a simple query
        
        Args:
            connection_string (str): PostgreSQL connection string
            
        Returns:
            Dict containing test results
        """
        try:
            import psycopg2
        except ImportError:
            return {
                'success': False,
                'error': 'psycopg2 library not installed. Install with: pip install psycopg2-binary',
                'details': {}
            }
        
        results = {
            'success': False,
            'connection_test': False,
            'query_test': False,
            'error': None,
            'details': {}
        }
        
        conn = None
        cursor = None
        
        try:
            # Test 1: Connect to database
            logger.info("Testing database connection...")
            conn = psycopg2.connect(connection_string)
            results['connection_test'] = True
            results['details']['connection'] = "Successfully connected to PostgreSQL database"
            logger.info("✓ Connected to PostgreSQL database successfully!")
            
            # Test 2: Execute simple query to verify connectivity
            cursor = conn.cursor()
            logger.info("Testing database query execution...")
            cursor.execute("SELECT 1;")
            result = cursor.fetchone()
            
            if result and result[0] == 1:
                results['query_test'] = True
                results['details']['query_test'] = "Successfully executed test query"
                logger.info("✓ Database query test passed!")
                
                # All tests passed
                results['success'] = True
                results['details']['summary'] = "Database connectivity test passed successfully!"
            else:
                results['error'] = "Query test failed: unexpected result"
                logger.error("❌ Database query test failed: unexpected result")
            
        except psycopg2.Error as e:
            error_msg = f"PostgreSQL error: {str(e)}"
            logger.error(error_msg)
            results['error'] = error_msg
            results['details']['error_details'] = str(e)
            
        finally:
            # Clean up connections
            try:
                if cursor and not cursor.closed:
                    cursor.close()
                if conn and not conn.closed:
                    conn.close()
                logger.info("Database connection closed")
            except Exception as e:
                logger.error(f"Error closing database connection: {e}")
        
        return results
    
    def setup_database_functions(self, connection_string: str) -> Dict[str, Any]:
        """
        Setup database utility functions after successful connection
        
        Creates two functions:
        1. list_tables() - Lists all tables in the public schema
        2. list_columns(table_name) - Lists columns for a given table
        
        Args:
            connection_string (str): PostgreSQL connection string
            
        Returns:
            Dict containing setup results
        """
        try:
            import psycopg2
        except ImportError:
            return {
                'success': False,
                'error': 'psycopg2 library not installed. Install with: pip install psycopg2-binary',
                'functions_created': []
            }
        
        results = {
            'success': False,
            'functions_created': [],
            'error': None
        }
        
        conn = None
        cursor = None
        
        # SQL queries to create utility functions
        create_list_tables_function = """
        CREATE OR REPLACE FUNCTION public.list_tables()
        RETURNS TABLE (table_name text)
        LANGUAGE sql
        SECURITY DEFINER
        AS $$
          SELECT table_name
          FROM information_schema.tables
          WHERE table_schema = 'public'
            AND table_type = 'BASE TABLE';
        $$;
        """
        
        create_list_columns_function = """
        CREATE OR REPLACE FUNCTION public.list_columns(t text)
        RETURNS TABLE (
          column_name text,
          data_type text,
          is_nullable text
        )
        LANGUAGE sql
        SECURITY DEFINER
        AS $$
          SELECT column_name, data_type, is_nullable
          FROM information_schema.columns
          WHERE table_schema = 'public'
            AND table_name = t
          ORDER BY ordinal_position;
        $$;
        """
        
        try:
            logger.info("Setting up database utility functions...")
            conn = psycopg2.connect(connection_string)
            cursor = conn.cursor()
            
            # Create list_tables function
            logger.info("Creating list_tables() function...")
            cursor.execute(create_list_tables_function)
            results['functions_created'].append('list_tables()')
            logger.info("✓ list_tables() function created successfully")
            
            # Create list_columns function
            logger.info("Creating list_columns(t text) function...")
            cursor.execute(create_list_columns_function)
            results['functions_created'].append('list_columns(t text)')
            logger.info("✓ list_columns(t text) function created successfully")
            
            # Commit the changes
            conn.commit()
            logger.info("✓ Database functions setup completed successfully")
            
            results['success'] = True
            
        except psycopg2.Error as e:
            error_msg = f"PostgreSQL error while setting up functions: {str(e)}"
            logger.error(error_msg)
            results['error'] = error_msg
            
            # Rollback on error
            if conn:
                conn.rollback()
            
        except Exception as e:
            error_msg = f"Unexpected error while setting up functions: {str(e)}"
            logger.error(error_msg)
            results['error'] = error_msg
            
        finally:
            # Clean up connections
            try:
                if cursor and not cursor.closed:
                    cursor.close()
                if conn and not conn.closed:
                    conn.close()
                logger.info("Database connection closed")
            except Exception as e:
                logger.error(f"Error closing database connection: {e}")
        
        return results
    
    def setup_auto_rls_trigger(self, connection_string: str) -> Dict[str, Any]:
        """
        Setup an automatic trigger to enable RLS on any newly created table
        
        This creates:
        1. A function that enables RLS on a table
        2. An event trigger that runs whenever a new table is created
        
        Args:
            connection_string (str): PostgreSQL connection string
            
        Returns:
            Dict containing setup results
        """
        try:
            import psycopg2
        except ImportError:
            return {
                'success': False,
                'error': 'psycopg2 library not installed. Install with: pip install psycopg2-binary',
                'components_created': []
            }
        
        results = {
            'success': False,
            'components_created': [],
            'error': None
        }
        
        conn = None
        cursor = None
        
        # SQL to create the trigger function
        create_rls_function = """
        CREATE OR REPLACE FUNCTION public.auto_enable_rls()
        RETURNS event_trigger
        LANGUAGE plpgsql
        SECURITY DEFINER
        AS $$
        DECLARE
            obj record;
            table_name text;
            schema_name text;
            policy_name text;
        BEGIN
            FOR obj IN SELECT * FROM pg_event_trigger_ddl_commands()
            WHERE command_tag = 'CREATE TABLE'
            LOOP
                -- Extract schema and table name
                schema_name := split_part(obj.object_identity, '.', 1);
                table_name := split_part(obj.object_identity, '.', 2);
                
                -- Enable RLS on the newly created table
                EXECUTE format('ALTER TABLE %s ENABLE ROW LEVEL SECURITY', obj.object_identity);
                RAISE NOTICE 'RLS automatically enabled on table: %', obj.object_identity;
                
                -- Create policy name
                policy_name := 'Allow all operations for authenticated users';
                
                -- Drop existing policy if it exists (to avoid conflicts)
                EXECUTE format('DROP POLICY IF EXISTS %I ON %s', policy_name, obj.object_identity);
                
                -- Create policy to allow all operations for authenticated users
                EXECUTE format(
                    'CREATE POLICY %I ON %s FOR ALL TO authenticated USING (true) WITH CHECK (true)',
                    policy_name,
                    obj.object_identity
                );
                RAISE NOTICE 'Policy created on table %: Allow all operations for authenticated users', obj.object_identity;
            END LOOP;
        END;
        $$;
        """
        
        # SQL to create the event trigger
        create_event_trigger = """
        DROP EVENT TRIGGER IF EXISTS auto_enable_rls_trigger;
        CREATE EVENT TRIGGER auto_enable_rls_trigger
        ON ddl_command_end
        WHEN TAG IN ('CREATE TABLE')
        EXECUTE FUNCTION public.auto_enable_rls();
        """
        
        try:
            logger.info("Setting up automatic RLS trigger...")
            conn = psycopg2.connect(connection_string)
            cursor = conn.cursor()
            
            # Create the RLS function
            logger.info("Creating auto_enable_rls() function...")
            cursor.execute(create_rls_function)
            results['components_created'].append('auto_enable_rls() function')
            logger.info("✓ auto_enable_rls() function created successfully")
            
            # Create the event trigger
            logger.info("Creating auto_enable_rls_trigger event trigger...")
            cursor.execute(create_event_trigger)
            results['components_created'].append('auto_enable_rls_trigger event trigger')
            logger.info("✓ auto_enable_rls_trigger event trigger created successfully")
            
            # Commit the changes
            conn.commit()
            logger.info("✓ Automatic RLS trigger setup completed successfully")
            logger.info("🔒 All new tables will now automatically have RLS enabled with authenticated user policies!")
            
            results['success'] = True
            
        except psycopg2.Error as e:
            error_msg = f"PostgreSQL error while setting up RLS trigger: {str(e)}"
            logger.error(error_msg)
            results['error'] = error_msg
            
            # Rollback on error
            if conn:
                conn.rollback()
            
        except Exception as e:
            error_msg = f"Unexpected error while setting up RLS trigger: {str(e)}"
            logger.error(error_msg)
            results['error'] = error_msg
            
        finally:
            # Clean up connections
            try:
                if cursor and not cursor.closed:
                    cursor.close()
                if conn and not conn.closed:
                    conn.close()
            except Exception as e:
                logger.error(f"Error closing database connection: {e}")
        
        return results
    
    def create_default_auth_user(self, branch_api_keys: Dict[str, str]) -> Dict[str, Any]:
        """
        Create a default authentication user for a Supabase branch using Platform API
        
        Args:
            branch_api_keys (dict): Dictionary containing API keys for the branch
            
        Returns:
            Dict containing creation results
        """
        from app.core.config import settings
        
        results = {
            'success': False,
            'user_id': None,
            'email': None,
            'message': None
        }
        
        # Validate branch API keys
        if not branch_api_keys or not branch_api_keys.get('project_ref'):
            results['message'] = 'Branch API keys not available'
            print(results['message'])
            return results
        
        project_ref = branch_api_keys['project_ref']
        
        # Get service role key for authentication
        service_role_key = branch_api_keys.get('service_role_key') or branch_api_keys.get('secret_key')
        
        if not service_role_key:
            results['message'] = 'Service role key not found in branch API keys'
            print(results['message'])
            return results
        
        # Get default user credentials from settings
        email = settings.supabase_default_user_email
        password = settings.supabase_default_user_password
        
        # Use project's Auth Admin API endpoint
        auth_url = f"https://{project_ref}.supabase.co/auth/v1/admin/users"
        
        headers = {
            'Authorization': f'Bearer {service_role_key}',
            'apikey': service_role_key,
            'Content-Type': 'application/json'
        }
        
        payload = {
            'email': email,
            'password': password,
            'email_confirm': True  # Auto-confirm email
        }
        
        try:
            print(f"Creating default auth user '{email}' for project {project_ref}...")
            response = requests.post(auth_url, json=payload, headers=headers, timeout=30)
            
            if response.status_code in [200, 201]:
                user_data = response.json()
                results['success'] = True
                results['user_id'] = user_data.get('id')
                results['email'] = user_data.get('email')
                results['message'] = f"User '{email}' created successfully"
                print(f"✓ Default auth user created: {email} (ID: {results['user_id']})")
            elif response.status_code == 422 or 'already registered' in response.text.lower() or 'already exists' in response.text.lower():
                # User already exists
                results['success'] = True
                results['email'] = email
                results['message'] = f"User '{email}' already exists"
                print(f"✓ Default auth user already exists: {email}")
            else:
                error_msg = f"Failed to create user: Status {response.status_code} - {response.text}"
                results['message'] = error_msg
                print(error_msg)
                
        except requests.RequestException as e:
            error_msg = f"Request failed while creating auth user: {str(e)}"
            results['message'] = error_msg
            print(error_msg)
        except Exception as e:
            error_msg = f"Unexpected error while creating auth user: {str(e)}"
            results['message'] = error_msg
            print(error_msg)
        
        return results
