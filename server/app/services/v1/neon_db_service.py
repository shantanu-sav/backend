"""
Neon Database API Service Module

This module provides reusable functions for interacting with the Neon API
to manage database projects, branches, and connection URIs.
"""

import logging
import requests
from typing import Dict, List, Optional, Any
from dataclasses import dataclass
import time

from app.core.config import settings

logger = logging.getLogger(__name__)


@dataclass
class NeonConfig:
    """Configuration class for Neon API settings"""
    api_key: str
    base_url: str
    org_id: str

    @classmethod
    def from_settings(cls) -> 'NeonConfig':
        """Create configuration from application settings"""
        return cls(
            api_key=settings.neon_api_key,
            base_url=settings.neon_base_url,
            org_id=settings.neon_org_id
        )


class NeonAPIError(Exception):
    """Custom exception for Neon API errors"""
    
    def __init__(self, message: str, status_code: int = None, response_body: str = None):
        self.message = message
        self.status_code = status_code
        self.response_body = response_body
        super().__init__(self.message)

    def __str__(self):
        return f"NeonAPIError: {self.message} (Status: {self.status_code})"


class NeonDBService:
    """Service class for Neon database operations"""
    
    def __init__(self, config: Optional[NeonConfig] = None):
        """Initialize the Neon DB service with configuration"""
        self.config = config or NeonConfig.from_settings()
        self._validate_config()
        self.headers = {
            'Authorization': f'Bearer {self.config.api_key}',
            'Content-Type': 'application/json'
        }
        logger.info("NeonDBService initialized successfully")
    
    def _validate_config(self) -> None:
        """Validate the configuration parameters"""
        if not self.config.api_key:
            raise ValueError("NEON_API_KEY is required but not configured")
        if not self.config.base_url:
            raise ValueError("NEON_BASE_URL is required but not configured")
        if not self.config.org_id:
            raise ValueError("NEON_ORG_ID is required but not configured")
    
    def _make_request(self, method: str, endpoint: str, **kwargs) -> Dict[str, Any]:
        """Make HTTP request to Neon API with error handling"""
        url = f"{self.config.base_url.rstrip('/')}/{endpoint.lstrip('/')}"
        
        try:
            logger.debug(f"Making {method} request to {url}")
            response = requests.request(method, url, headers=self.headers, timeout=30, **kwargs)
            
            if response.status_code in [200, 201]:
                logger.debug(f"Request successful: {response.status_code}")
                return response.json()
            else:
                error_msg = f"Neon API error: Status {response.status_code}"
                logger.error(f"{error_msg} - URL: {url} - Response: {response.text}")
                raise NeonAPIError(
                    message=error_msg,
                    status_code=response.status_code,
                    response_body=response.text
                )
        except requests.RequestException as e:
            logger.error(f"Request failed: {str(e)} - URL: {url}")
            raise NeonAPIError(f"Request failed: {str(e)}")
    
    def create_project(self, project_name: str) -> Dict[str, Any]:
        """
        Create a new Neon project
        
        Args:
            project_name (str): Name for the new project
            
        Returns:
            Dict containing project information including project_id
            
        Raises:
            NeonAPIError: If project creation fails
        """
        payload = {
            'project': {
                'name': project_name,
                'org_id': self.config.org_id
            }
        }
        
        logger.info(f"Creating Neon project: {project_name}")
        response_data = self._make_request('POST', 'projects', json=payload)
        
        project_data = response_data.get('project', {})
        project_id = project_data.get('id')
        
        if not project_id:
            raise NeonAPIError("Project ID not found in response")
        
        logger.info(f"Project '{project_name}' created successfully with ID: {project_id}")
        
        return {
            'project_id': project_id,
            'project_name': project_name,
            'project_data': project_data
        }
    
    def create_branch(self, project_id: str, branch_name: str, parent_branch: str = 'main') -> Dict[str, Any]:
        """
        Create a new branch for a given project
        
        Args:
            project_id (str): ID of the project
            branch_name (str): Name for the new branch
            parent_branch (str): Parent branch name (default: 'main')
            
        Returns:
            Dict containing branch information including branch_id
            
        Raises:
            NeonAPIError: If branch creation fails
        """
        payload = {
            'branch': {
                'name': branch_name,
                'parent_branch': parent_branch  
            }
        }
        
        logger.info(f"Creating branch '{branch_name}' from '{parent_branch}' for project {project_id}")
        response_data = self._make_request('POST', f'projects/{project_id}/branches', json=payload)
        
        branch_data = response_data.get('branch', {})
        branch_id = branch_data.get('id')
        
        if not branch_id:
            raise NeonAPIError("Branch ID not found in response")
        
        logger.info(f"Branch '{branch_name}' created successfully with ID: {branch_id}")
        
        # Create compute endpoint for the branch
        try:
            endpoint_data = self.create_endpoint(project_id, branch_id)
            logger.info(f"Compute endpoint created successfully for branch {branch_id}")
        except NeonAPIError as e:
            logger.error(f"Failed to create compute endpoint for branch {branch_id}: {e.message}")
            # Don't fail the whole operation, just log the error
            endpoint_data = None
        
        return {
            'branch_id': branch_id,
            'branch_name': branch_name,
            'project_id': project_id,
            'parent_branch': parent_branch,
            'branch_data': branch_data,
            'endpoint_data': endpoint_data
        }
    
    def create_endpoint(self, project_id: str, branch_id: str, endpoint_type: str = "read_write") -> Dict[str, Any]:
        """
        Create a compute endpoint for the given branch
        
        Args:
            project_id (str): ID of the project
            branch_id (str): ID of the branch
            endpoint_type (str): Type of endpoint ("read_write" or "read_only")
            
        Returns:
            Dict containing endpoint information
            
        Raises:
            NeonAPIError: If endpoint creation fails
        """
        payload = {
            "endpoint": {
                "type": endpoint_type,  # read_write or read_only
                "branch_id": branch_id,
                "autoscaling_limit_min_cu": 1,
                "autoscaling_limit_max_cu": 1
            }
        }
        
        logger.info(f"Creating {endpoint_type} endpoint for branch {branch_id} in project {project_id}")
        # Try the project-level endpoint creation instead of branch-level
        response_data = self._make_request('POST', f'projects/{project_id}/endpoints', json=payload)
        
        endpoint_data = response_data.get('endpoint', {})
        endpoint_id = endpoint_data.get('id')
        
        if not endpoint_id:
            raise NeonAPIError("Endpoint ID not found in response")
        
        logger.info(f"Endpoint created successfully with ID: {endpoint_id}")
        
        return {
            'endpoint_id': endpoint_id,
            'endpoint_type': endpoint_type,
            'project_id': project_id,
            'branch_id': branch_id,
            'endpoint_data': endpoint_data
        }
    
    def get_branches(self, project_id: str) -> List[Dict[str, str]]:
        """
        Get all branches for a given project
        
        Args:
            project_id (str): ID of the project
            
        Returns:
            List of dictionaries containing branch information (id, name)
            
        Raises:
            NeonAPIError: If fetching branches fails
        """
        logger.info(f"Fetching branches for project {project_id}")
        response_data = self._make_request('GET', f'projects/{project_id}/branches')
        
        branches = response_data.get('branches', [])
        
        branch_list = []
        for branch in branches:
            branch_info = {
                'id': branch.get('id'),
                'name': branch.get('name'),
                'created_at': branch.get('created_at'),
                'updated_at': branch.get('updated_at'),
                'parent_id': branch.get('parent_id')
            }
            branch_list.append(branch_info)
            logger.debug(f"Branch Name: {branch_info['name']}, Branch ID: {branch_info['id']}")
        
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
    


    def get_connection_uri(self, project_id: str, branch_id: str, 
                          database_name: str = 'neondb', 
                          role_name: str = 'neondb_owner') -> str:
        """
        Get connection URI for a specific branch
        
        Args:
            project_id (str): ID of the project
            branch_id (str): ID of the branch
            database_name (str): Name of the database (default: 'neondb')
            role_name (str): Name of the role (default: 'neondb_owner')
            
        Returns:
            Connection URI string
            
        Raises:
            NeonAPIError: If fetching connection URI fails
        """
        params = {
            'database_name': database_name,
            'role_name': role_name,
            'branch_id': branch_id
        }
        
        logger.info(f"Fetching connection URI for project {project_id}, branch {branch_id}")
        response_data = self._make_request('GET', f'projects/{project_id}/connection_uri', params=params)
        
        connection_uri = response_data.get('uri')
        
        if not connection_uri:
            raise NeonAPIError("Connection URI not found in response")
        
        logger.info(f"Connection URI retrieved successfully for branch {branch_id}")
        return connection_uri
    
    def get_connection_uris_for_all_branches(self, project_id: str, 
                                           database_name: str = 'neondb', 
                                           role_name: str = 'neondb_owner') -> Dict[str, str]:
        """
        Get connection URIs for all branches in a project
        
        Args:
            project_id (str): ID of the project
            database_name (str): Name of the database (default: 'neondb')
            role_name (str): Name of the role (default: 'neondb_owner')
            
        Returns:
            Dictionary mapping branch names to connection URIs
        """
        branches = self.get_branches(project_id)
        connection_uris = {}
        
        for branch in branches:
            try:
                uri = self.get_connection_uri(
                    project_id=project_id,
                    branch_id=branch['id'],
                    database_name=database_name,
                    role_name=role_name
                )
                connection_uris[branch['name']] = uri
            except NeonAPIError as e:
                logger.error(f"Failed to get URI for branch {branch['name']}: {e.message}")
                connection_uris[branch['name']] = None
        
        return connection_uris
    
    def create_project_with_dev_branch(self, project_name: str) -> Dict[str, Any]:
        """
        Convenience method to create a project with both main and dev branches and test connectivity
        
        Args:
            project_name (str): Name for the new project
            
        Returns:
            Dictionary containing project, branch information, and connectivity test results
        """
        # Create project
        project_info = self.create_project(project_name)
        project_id = project_info['project_id']
        time.sleep(20)
        
        # Create dev branch
        try:
            dev_branch_info = self.create_branch(project_id, 'dev', 'main')
            
            # Get all branches
            branches = self.get_branches(project_id)
            
            # Get connection URIs
            connection_uris = self.get_connection_uris_for_all_branches(project_id)
            
            # Test database connectivity for both branches
            connectivity_tests = {}
            
            # Test MAIN (PROD) database connectivity
            if connection_uris.get('main'):
                logger.info("Testing MAIN (PROD) database connectivity...")
                main_test_result = self.test_database_connection(connection_uris['main'])
                connectivity_tests['main'] = main_test_result
                
                if main_test_result['success']:
                    logger.info("✅ MAIN (PROD) database connectivity test PASSED!")
                else:
                    logger.error(f"❌ MAIN (PROD) database connectivity test FAILED: {main_test_result['error']}")
            
            # Test DEV database connectivity
            if connection_uris.get('dev'):
                logger.info("Testing DEV database connectivity...")
                dev_test_result = self.test_database_connection(connection_uris['dev'])
                connectivity_tests['dev'] = dev_test_result
                
                if dev_test_result['success']:
                    logger.info("✅ DEV database connectivity test PASSED!")
                else:
                    logger.error(f"❌ DEV database connectivity test FAILED: {dev_test_result['error']}")
            
            # Determine overall success based on branch creation and connectivity tests
            all_tests_passed = (
                connectivity_tests.get('main', {}).get('success', False) and
                connectivity_tests.get('dev', {}).get('success', False)
            )
            
            if all_tests_passed:
                logger.info("🎉 Project created successfully with working DEV and PROD databases!")
            else:
                logger.warning("⚠️ Project created but some connectivity tests failed. Check the connectivity_tests for details.")
            
            return {
                'project': project_info,
                'dev_branch': dev_branch_info,
                'all_branches': branches,
                'connection_uris': connection_uris,
                'connectivity_tests': connectivity_tests,
                'all_tests_passed': all_tests_passed,
                'success': True
            }
        
        except NeonAPIError as e:
            logger.error(f"Failed to create dev branch: {e.message}")
            # Still try to test main branch connectivity if project was created
            connection_uris = self.get_connection_uris_for_all_branches(project_id)
            connectivity_tests = {}
            
            if connection_uris.get('main'):
                logger.info("Testing MAIN (PROD) database connectivity...")
                main_test_result = self.test_database_connection(connection_uris['main'])
                connectivity_tests['main'] = main_test_result
            
            return {
                'project': project_info,
                'dev_branch': None,
                'all_branches': self.get_branches(project_id),
                'connection_uris': connection_uris,
                'connectivity_tests': connectivity_tests,
                'all_tests_passed': False,
                'success': False,
                'error': str(e)
            }

    def delete_project(self, project_id: str) -> bool:
        """
        Delete a Neon project
        
        Args:
            project_id (str): ID of the project to delete
            
        Returns:
            bool: True if successful
            
        Raises:
            NeonAPIError: If deletion fails
        """
        logger.info(f"Deleting Neon project: {project_id}")
        self._make_request('DELETE', f'projects/{project_id}')
        logger.info(f"Project {project_id} deleted successfully")
        return True

    def delete_branch(self, project_id: str, branch_id: str) -> bool:
        """
        Delete a branch from a project
        
        Args:
            project_id (str): ID of the project
            branch_id (str): ID of the branch to delete
            
        Returns:
            bool: True if successful
            
        Raises:
            NeonAPIError: If deletion fails
        """
        logger.info(f"Deleting branch {branch_id} from project {project_id}")
        self._make_request('DELETE', f'projects/{project_id}/branches/{branch_id}')
        logger.info(f"Branch {branch_id} deleted successfully")
        return True
    
    def test_database_connection(self, connection_string: str) -> Dict[str, Any]:
        """
        Test database connectivity by connecting, creating a test table, querying it, and cleaning up
        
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
        
        test_table_name = "neon_test_connectivity_table"
        results = {
            'success': False,
            'connection_test': False,
            'table_creation': False,
            'data_insertion': False,
            'data_query': False,
            'table_cleanup': False,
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
            
            cursor = conn.cursor()
            
            # Test 2: List existing tables
            cursor.execute("""
                SELECT table_name
                FROM information_schema.tables
                WHERE table_schema = 'public'
                ORDER BY table_name;
            """)
            existing_tables = cursor.fetchall()
            results['details']['existing_tables'] = [table[0] for table in existing_tables]
            logger.info(f"Found {len(existing_tables)} existing tables in database")
            
            # Test 3: Create test table
            logger.info(f"Creating test table: {test_table_name}")
            cursor.execute(f"""
                CREATE TABLE IF NOT EXISTS {test_table_name} (
                    id SERIAL PRIMARY KEY,
                    test_message TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
            """)
            conn.commit()
            results['table_creation'] = True
            results['details']['table_creation'] = f"Successfully created table {test_table_name}"
            logger.info("✓ Test table created successfully!")
            
            # Test 4: Insert test data
            logger.info("Inserting test data...")
            cursor.execute(f"""
                INSERT INTO {test_table_name} (test_message) 
                VALUES ('Neon DB connectivity test successful');
            """)
            conn.commit()
            results['data_insertion'] = True
            results['details']['data_insertion'] = "Successfully inserted test data"
            logger.info("✓ Test data inserted successfully!")
            
            # Test 5: Query test data
            logger.info("Querying test data...")
            cursor.execute(f"SELECT * FROM {test_table_name};")
            rows = cursor.fetchall()
            results['data_query'] = True
            results['details']['data_query'] = f"Successfully queried {len(rows)} rows"
            results['details']['queried_data'] = rows
            logger.info(f"✓ Successfully queried {len(rows)} rows from test table!")
            
            # Test 6: Clean up - Drop test table
            logger.info(f"Cleaning up test table: {test_table_name}")
            cursor.execute(f"DROP TABLE IF EXISTS {test_table_name};")
            conn.commit()
            results['table_cleanup'] = True
            results['details']['table_cleanup'] = f"Successfully dropped table {test_table_name}"
            logger.info("✓ Test table cleaned up successfully!")
            
            # All tests passed
            results['success'] = True
            results['details']['summary'] = "All database connectivity tests passed successfully!"
            
        except psycopg2.Error as e:
            error_msg = f"PostgreSQL error: {str(e)}"
            logger.error(error_msg)
            results['error'] = error_msg
            results['details']['error_details'] = str(e)
            
        except Exception as e:
            error_msg = f"Unexpected error during database test: {str(e)}"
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


# Convenience functions for direct usage (following the existing patterns in the codebase)
def create_neon_project(project_name: str) -> Dict[str, Any]:
    """Convenience function to create a Neon project"""
    service = NeonDBService()
    return service.create_project(project_name)


def create_neon_branch(project_id: str, branch_name: str, parent_branch: str = 'main') -> Dict[str, Any]:
    """Convenience function to create a Neon branch"""
    service = NeonDBService()
    return service.create_branch(project_id, branch_name, parent_branch)


def get_neon_branches(project_id: str) -> List[Dict[str, str]]:
    """Convenience function to get Neon branches"""
    service = NeonDBService()
    return service.get_branches(project_id)


def get_neon_connection_uri(project_id: str, branch_id: str, database_name: str = 'neondb', 
                           role_name: str = 'neondb_owner') -> str:
    """Convenience function to get Neon connection URI"""
    service = NeonDBService()
    return service.get_connection_uri(project_id, branch_id, database_name, role_name)


def create_neon_project_with_dev_branch(project_name: str) -> Dict[str, Any]:
    """Convenience function to create a Neon project with dev branch"""
    service = NeonDBService()
    return service.create_project_with_dev_branch(project_name)


def test_neon_database_connection(connection_string: str) -> Dict[str, Any]:
    """Convenience function to test Neon database connectivity"""
    service = NeonDBService()
    return service.test_database_connection(connection_string)