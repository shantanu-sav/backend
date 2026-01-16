"""
Example usage of Supabase Project Pool Management

This script demonstrates how to use the Supabase project pool system.
Run this after setting up the database migration.
"""

import sys
import os

# Add the server directory to the Python path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', '..'))

from app.models.database import SessionLocal
from app.services.v1.supabase_db_service import SupabaseDBService
from app.services.v1.supabase_project_pool_service import SupabaseProjectPoolService


def main():
    """Main example function"""
    
    # Initialize services
    print("🚀 Initializing services...")
    supabase_service = SupabaseDBService()
    pool_service = SupabaseProjectPoolService(supabase_service)
    
    # Get database session
    db = SessionLocal()
    
    try:
        # Example 1: Check current pool status
        print("\n📊 Checking pool status...")
        status = pool_service.get_pool_status(db)
        print(f"   Total Projects: {status['total_projects']}")
        print(f"   Allocated: {status['allocated_projects']}")
        print(f"   Unallocated: {status['unallocated_projects']}")
        print(f"   Allocation Rate: {status['allocation_rate']:.1f}%")
        
        # Example 2: Create projects if pool is empty
        if status['unallocated_projects'] == 0:
            print("\n🏗️  Pool is empty, creating 3 projects...")
            result = pool_service.bulk_create_and_add_to_pool(
                db=db,
                count=10,
                base_name="vibe-db-example",
                region="us-east-1"
            )
            
            print(f"   ✅ Successfully created: {result['successful']}/{result['requested']}")
            print(f"   ❌ Failed: {result['failed']}")
            
            if result['errors']:
                print("\n   Errors:")
                for error in result['errors']:
                    print(f"      - {error}")
        
        # Example 3: Get an unallocated project
        print("\n🔍 Finding unallocated project...")
        unallocated = pool_service.get_unallocated_project(db)
        
        if unallocated:
            print(f"   Found: {unallocated.supabase_project_name}")
            print(f"   Project ID: {unallocated.supabase_project_id}")
        else:
            print("   No unallocated projects available")
        
        # # Example 4: Allocate a project to a backend
        # if unallocated:
        #     print("\n🎯 Allocating project to backend...")
        #     backend_uid = "test123"
            
        #     # Check if already allocated
        #     existing = pool_service.get_project_by_backend_uid(db, backend_uid)
        #     if existing:
        #         print(f"   Backend {backend_uid} already has project: {existing.supabase_project_name}")
        #     else:
        #         allocated = pool_service.allocate_project_to_backend(db, backend_uid)
        #         print(f"   ✅ Allocated: {allocated.supabase_project_name}")
        #         print(f"   Connection Config:")
        #         print(f"      Development: {allocated.connection_config.get('development', 'N/A')[:80]}...")
        #         print(f"      Main: {allocated.connection_config.get('main', 'N/A')[:80]}...")
        
        # Example 5: List all pool projects
        print("\n📋 Listing all pool projects...")
        all_projects = pool_service.get_all_pool_projects(db)
        
        if all_projects:
            for project in all_projects:
                status_emoji = "🔴" if project.is_allocated() else "🟢"
                allocation_info = f"-> {project.project_uid}" if project.is_allocated() else "(Available)"
                print(f"   {status_emoji} {project.supabase_project_name} {allocation_info}")
        else:
            print("   No projects in pool")
        
        # # Example 6: Get project by backend UID
        # print("\n🔎 Retrieving project by backend UID...")
        # project = pool_service.get_project_by_backend_uid(db, "test123")
        
        # if project:
        #     print(f"   Found: {project.supabase_project_name}")
        #     print(f"   Allocated at: {project.allocated_at}")
        # else:
        #     print("   No project found for backend 'test123'")
        
        # Final status check
        print("\n📊 Final pool status...")
        final_status = pool_service.get_pool_status(db)
        print(f"   Total Projects: {final_status['total_projects']}")
        print(f"   Allocated: {final_status['allocated_projects']}")
        print(f"   Unallocated: {final_status['unallocated_projects']}")
        
        print("\n✅ Example completed successfully!")
        
    except Exception as e:
        print(f"\n❌ Error: {str(e)}")
        import traceback
        traceback.print_exc()
        
    finally:
        db.close()


if __name__ == "__main__":
    print("=" * 60)
    print("  Supabase Project Pool Management - Example Usage")
    print("=" * 60)
    
    main()
