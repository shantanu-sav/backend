"""
Test file for Supabase Database Service

This file contains test functions to interact with Supabase API
"""

import logging
from app.services.v1.supabase_db_service import SupabaseDBService, SupabaseAPIError

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)

logger = logging.getLogger(__name__)


def test_get_all_projects():
    """
    Test function to get all Supabase projects
    """
    try:
        print("=" * 80)
        print("Testing Supabase Service - Get All Projects")
        print("=" * 80)
        
        # Initialize service
        print("Initializing SupabaseDBService...")
        service = SupabaseDBService()
        print("✅ SupabaseDBService initialized successfully")
        
        # Get all projects
        print("\n📋 Fetching all projects from Supabase API...")
        projects = service.get_all_projects()
        print(f"Raw API response: {projects}")
        
        if not projects:
            print("⚠️ No projects found")
            return
        
        print(f"\n✅ Found {len(projects)} project(s):")
        print("=" * 80)
        
        for idx, project in enumerate(projects, 1):
            print(f"\n🔷 Project #{idx}:")
            print(f"   ID: {project.get('id')}")
            print(f"   Name: {project.get('name')}")
            print(f"   Status: {project.get('status')}")
            print(f"   Region: {project.get('region')}")
            print(f"   Created At: {project.get('created_at')}")
            print(f"   Organization ID: {project.get('organization_id')}")
            
            # Show database connection info if available
            if project.get('db_host'):
                print(f"   DB Host: {project.get('db_host')}")
                print(f"   DB Port: {project.get('db_port', 5432)}")
                print(f"   DB Name: {project.get('db_name', 'postgres')}")
        
        print("\n" + "=" * 80)
        print("✅ Test completed successfully!")
        
    except SupabaseAPIError as e:
        print(f"❌ Supabase API Error: {e.message}")
        print(f"   Status Code: {e.status_code}")
        print(f"   Response: {e.response_body}")
    except Exception as e:
        print(f"❌ Unexpected error: {str(e)}")
        import traceback
        print(traceback.format_exc())


def test_get_project_details(project_id: str):
    """
    Test function to get details of a specific project
    
    Args:
        project_id (str): The ID of the project to fetch
    """
    try:
        logger.info("=" * 80)
        logger.info(f"Testing Supabase Service - Get Project Details")
        logger.info("=" * 80)
        
        # Initialize service
        service = SupabaseDBService()
        
        # Get project details
        logger.info(f"\n📋 Fetching project details for: {project_id}")
        project = service.get_project(project_id)
        
        logger.info("\n✅ Project Details:")
        logger.info("=" * 80)
        
        for key, value in project.items():
            logger.info(f"   {key}: {value}")
        
        logger.info("\n" + "=" * 80)
        logger.info("✅ Test completed successfully!")
        
    except SupabaseAPIError as e:
        logger.error(f"❌ Supabase API Error: {e.message}")
        logger.error(f"   Status Code: {e.status_code}")
        logger.error(f"   Response: {e.response_body}")
    except Exception as e:
        logger.error(f"❌ Unexpected error: {str(e)}")


def test_get_project_branches(project_id: str):
    """
    Test function to get all branches of a specific project
    
    Args:
        project_id (str): The ID of the project
    """
    try:
        logger.info("=" * 80)
        logger.info(f"Testing Supabase Service - Get Project Branches")
        logger.info("=" * 80)
        
        # Initialize service
        service = SupabaseDBService()
        
        # Get branches
        logger.info(f"\n📋 Fetching branches for project: {project_id}")
        branches = service.get_branches(project_id)
        
        if not branches:
            logger.info("⚠️ No branches found")
            return
        
        logger.info(f"\n✅ Found {len(branches)} branch(es):")
        logger.info("=" * 80)
        
        for idx, branch in enumerate(branches, 1):
            logger.info(f"\n🌿 Branch #{idx}:")
            logger.info(f"   ID: {branch.get('id')}")
            logger.info(f"   Name: {branch.get('name')}")
            logger.info(f"   Status: {branch.get('status')}")
            logger.info(f"   Is Default: {branch.get('is_default')}")
            logger.info(f"   Created At: {branch.get('created_at')}")
        
        logger.info("\n" + "=" * 80)
        logger.info("✅ Test completed successfully!")
        
    except SupabaseAPIError as e:
        logger.error(f"❌ Supabase API Error: {e.message}")
        logger.error(f"   Status Code: {e.status_code}")
    except Exception as e:
        logger.error(f"❌ Unexpected error: {str(e)}")


def test_create_project(project_name: str, db_password: str, region: str = "us-east-1"):
    """
    Test function to create a new Supabase project
    
    Args:
        project_name (str): Name for the new project
        db_password (str): Database password (minimum 6 characters)
        region (str): AWS region (default: us-east-1)
    """
    try:
        print("=" * 80)
        print("Testing Supabase Service - Create New Project")
        print("=" * 80)
        
        # Initialize service
        print("Initializing SupabaseDBService...")
        service = SupabaseDBService()
        print("✅ SupabaseDBService initialized successfully")
        
        # Create project
        print(f"\n🚀 Creating project: {project_name}")
        print(f"   Region: {region}")
        print(f"   Password length: {len(db_password)} characters")
        
        result = service.create_project(project_name, db_password, region)
        print(f"Raw API response: {result}")
        
        print("\n✅ Project created successfully!")
        print("=" * 80)
        print(f"🔷 Project Details:")
        print(f"   Project ID: {result.get('project_id')}")
        print(f"   Project Name: {result.get('project_name')}")
        print(f"   Full Response: {result.get('project_data')}")
        
        print("\n" + "=" * 80)
        print("✅ Test completed successfully!")
        print(f"💡 You can now use project ID '{result.get('project_id')}' for other tests")
        
        return result
        
    except SupabaseAPIError as e:
        print(f"❌ Supabase API Error: {e.message}")
        print(f"   Status Code: {e.status_code}")
        print(f"   Response: {e.response_body}")
    except Exception as e:
        print(f"❌ Unexpected error: {str(e)}")
        import traceback
        print(traceback.format_exc())


def test_create_project_with_dev_branch(project_name: str, db_password: str, region: str = "us-east-1"):
    """
    Test function to create a new Supabase project with dev and production branches
    
    Args:
        project_name (str): Name for the new project
        db_password (str): Database password (minimum 6 characters)
        region (str): AWS region (default: us-east-1)
    """
    import time
    start_time = time.time()
    
    try:
        print("=" * 80)
        print("Testing Supabase Service - Create Project with Dev & Prod Branches")
        print("=" * 80)
        
        # Initialize service
        print("Initializing SupabaseDBService...")
        service = SupabaseDBService()
        print("✅ SupabaseDBService initialized successfully")
        
        # Create project with dev branch
        print(f"\n🚀 Creating project with branches: {project_name}")
        print(f"   Region: {region}")
        print(f"   This will create MAIN (prod) and DEV branches...")
        
        result = service.create_project_with_branches(project_name, db_password, region)
        print(f"Raw API response: {result}")
        
        print("\n" + "=" * 80)
        print("📊 Creation Summary:")
        print("=" * 80)
        
        # Project info
        project_info = result.get('project', {})
        print(f"\n🔷 Project:")
        print(f"   ID: {project_info.get('project_id')}")
        print(f"   Name: {project_info.get('project_name')}")
        
        # Branch info
        dev_branch = result.get('dev_branch')
        if dev_branch:
            print(f"\n🌿 Dev Branch:")
            print(f"   ID: {dev_branch.get('branch_id')}")
            print(f"   Name: {dev_branch.get('branch_name')}")
        
        # All branches
        all_branches = result.get('all_branches', [])
        print(f"\n📋 All Branches ({len(all_branches)}):")
        for branch in all_branches:
            print(f"   - {branch.get('name')} (ID: {branch.get('id')})")
        
        # Connection URIs
        connection_uris = result.get('connection_uris', {})
        print(f"\n🔗 Connection URIs:")
        for branch_name, uri in connection_uris.items():
            if uri:
                # Mask password in display
                masked_uri = uri.replace(db_password, "***PASSWORD***")
                print(f"   {branch_name}: {masked_uri}")
        
        # Connectivity tests
        connectivity_tests = result.get('connectivity_tests', {})
        print(f"\n✅ Connectivity Tests:")
        for branch_name, test_result in connectivity_tests.items():
            status = "✅ PASSED" if test_result.get('success') else "❌ FAILED"
            print(f"   {branch_name}: {status}")
            if not test_result.get('success'):
                print(f"      Error: {test_result.get('error')}")
        
        # Database setup results
        database_setup_results = result.get('database_setup_results', {})
        if database_setup_results:
            print(f"\n🔧 Database Functions Setup:")
            for branch_name, setup_result in database_setup_results.items():
                status = "✅ SUCCESS" if setup_result.get('success') else "❌ FAILED"
                print(f"   {branch_name}: {status}")
                if setup_result.get('success'):
                    functions = setup_result.get('functions_created', [])
                    print(f"      Functions created: {', '.join(functions)}")
                else:
                    print(f"      Error: {setup_result.get('error')}")
        
        # RLS setup results
        rls_setup_results = result.get('rls_setup_results', {})
        if rls_setup_results:
            print(f"\n🔒 RLS (Row Level Security) Setup:")
            for branch_name, rls_result in rls_setup_results.items():
                status = "✅ SUCCESS" if rls_result.get('success') else "❌ FAILED"
                print(f"   {branch_name}: {status}")
                if rls_result.get('success'):
                    components = rls_result.get('components_created', [])
                    print(f"      Components created: {', '.join(components)}")
                    print(f"      Note: All new tables will automatically have RLS enabled!")
                else:
                    print(f"      Error: {rls_result.get('error')}")
        
        # Overall status
        print("\n" + "=" * 80)
        if result.get('all_setup_successful'):
            print("🎉 All tests passed! Project is ready to use!")
            print("🎉 Database utility functions are now available!")
            print("🔒 Automatic RLS is enabled - all new tables will have RLS enabled automatically!")
        else:
            print("⚠️ Some tests failed. Check details above.")
        
        # Display execution time
        end_time = time.time()
        execution_time = end_time - start_time
        minutes = int(execution_time // 60)
        seconds = execution_time % 60
        
        print("\n⏱️  Execution Time:")
        if minutes > 0:
            print(f"   Total: {minutes} minute(s) {seconds:.2f} seconds")
        else:
            print(f"   Total: {seconds:.2f} seconds")
        
        print("=" * 80)
        
        return result
        
    except SupabaseAPIError as e:
        end_time = time.time()
        execution_time = end_time - start_time
        print(f"❌ Supabase API Error: {e.message}")
        print(f"   Status Code: {e.status_code}")
        print(f"   Response: {e.response_body}")
        print(f"   Execution time before error: {execution_time:.2f} seconds")
    except Exception as e:
        end_time = time.time()
        execution_time = end_time - start_time
        print(f"❌ Unexpected error: {str(e)}")
        print(f"   Execution time before error: {execution_time:.2f} seconds")
        import traceback
        print(traceback.format_exc())


# Run tests automatically when module is executed
print("Starting Supabase Service Tests...")
print("=" * 80)

# Test 1: Get all projects
# test_get_all_projects()

# Test 2: Create a simple project (uncomment to use)
# test_create_project("my-test-project", "secure_password_123", "us-east-1")

# Test 3: Create project with dev branch (uncomment to use)
test_create_project_with_dev_branch("my-full-project", "secure_password_123", "us-east-1")

# Test 4: Get specific project details (uncomment and add your project ID)
# test_get_project_details("your-project-id-here")

# Test 5: Get project branches (uncomment and add your project ID)
# test_get_project_branches("your-project-id-here")
