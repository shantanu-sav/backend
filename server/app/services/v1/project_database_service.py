"""
Simple Project Database Service

Creates database and GitHub secrets for projects
"""
import logging
import asyncio
from typing import Dict
from app.services.v1.neon_db_service import NeonDBService
from app.services.v1.github_service import github_service

logger = logging.getLogger(__name__)

class ProjectDatabaseService:
    
    def __init__(self):
        self.neon_service = NeonDBService()
    
    async def setup_after_github_creation(self, project_uid: str):
        """Setup database and GitHub secrets after GitHub repo is created"""
        try:
            from app.models.database import SessionLocal
            from app.models.project import Project
            import logging
            
            logger = logging.getLogger(__name__)
            logger.info(f"🗄️ Setting up database for {project_uid}")
            
            # Get project name
            db = SessionLocal()
            try:
                project = db.query(Project).filter(Project.project_uid == project_uid).first()
                if not project:
                    logger.error(f"❌ Project {project_uid} not found")
                    return
                
                # Setup database and secrets
                result = await self.setup_database_and_secrets(project_uid, project.name)
                
                if result.get('success'):
                    logger.info(f"✅ Database setup complete for {project_uid}")
                    logger.info(f"🔐 Created {result.get('secrets_count', 0)} GitHub secrets")
                else:
                    logger.warning(f"⚠️ Database setup failed: {result.get('error')}")
                
            finally:
                db.close()
                
        except Exception as e:
            logger.error(f"❌ Database setup error for {project_uid}: {e}")
    
    async def setup_database_and_secrets(self, project_uid: str, project_name: str) -> Dict:
        """Create database and GitHub secrets"""
        try:
            logger.info(f"🚀 Setting up database for {project_uid}")
            
            # 1. Create database
            db_result = await asyncio.to_thread(
                self.neon_service.create_project_with_dev_branch,
                project_name
            )
            
            if not db_result.get('success'):
                return {"success": False, "error": "Database creation failed"}
            
            connection_uris = db_result.get('connection_uris', {})
            if not connection_uris:
                return {"success": False, "error": "No database connections created"}
            
            logger.info(f"✅ Database created with {len(connection_uris)} branches")
            
            # 2. Create GitHub secrets
            secrets_result = await github_service.create_database_secrets_async(
                project_uid, connection_uris
            )
            
            # Success even if secrets fail (database still works)
            return {
                "success": True,
                "database_created": True,
                "secrets_created": secrets_result.get('success', False),
                "connection_uris": connection_uris,
                "secrets_count": secrets_result.get('created_count', 0)
            }
            
        except Exception as e:
            logger.error(f"❌ Setup failed for {project_uid}: {e}")
            return {"success": False, "error": str(e)}

# Global instance
project_database_service = ProjectDatabaseService()