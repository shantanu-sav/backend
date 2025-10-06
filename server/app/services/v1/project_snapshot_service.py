"""
Project Snapshot Service - Clean and reliable snapshot creation
"""
import asyncio
import json
import logging
from datetime import datetime
from typing import Dict, Optional, List
from pathlib import Path
from sqlalchemy.orm import Session

from app.models.snapshot import ProjectSnapshot, SnapshotStatus, SnapshotTrigger
from app.models.project import Project
from app.models.chat_history import ChatHistory
from app.services.v1.git_service import git_service
from app.core.constants import STATIC_FILES_PATH

logger = logging.getLogger(__name__)


class ProjectSnapshotService:
    """
    Clean and reliable snapshot creation service
    """
    
    def __init__(self, db: Session):
        self.db = db
    
    async def create_snapshot(
        self,
        project_id: int,
        project_uid: str,
        workspace_id: int,
        user_id: int,
        snapshot_name: str,
        trigger: SnapshotTrigger = SnapshotTrigger.USER_ACTION
    ) -> Optional[ProjectSnapshot]:
        """
        Create a clean, reliable snapshot with Git branch backup
        
        Steps:
        1. Validate project exists
        2. Create Git branch (dev_backup_X)
        3. Capture chat history
        4. Capture context history  
        5. Save snapshot record
        """
        start_time = datetime.utcnow()
        
        try:
            logger.info(f"🔄 Creating snapshot '{snapshot_name}' for project {project_uid}")
            
            # Step 1: Validate project exists
            project = self.db.query(Project).filter(Project.id == project_id).first()
            if not project:
                logger.error(f"❌ Project {project_id} not found")
                return None
            
            # Step 1.1: Check snapshot limit (max 4 per project, excluding deleted ones)
            existing_snapshots = self.db.query(ProjectSnapshot).filter(
                ProjectSnapshot.project_id == project_id,
                ProjectSnapshot.status != SnapshotStatus.DELETED,
                ProjectSnapshot.status == SnapshotStatus.COMPLETED
            ).order_by(ProjectSnapshot.created_at.asc()).all()
            
            if len(existing_snapshots) >= 4:
                # Remove the oldest snapshot to make room using soft delete
                oldest_snapshot = existing_snapshots[0]
                try:
                    logger.info(f"🗑️ Soft deleting oldest snapshot '{oldest_snapshot.snapshot_name}' to maintain 4 snapshot limit")
                    delete_result = await self._delete_snapshot_internal(
                        snapshot_uid=oldest_snapshot.snapshot_uid,
                        project_uid=project_uid,
                        user_id=user_id
                    )
                    
                    if delete_result and delete_result["success"]:
                        logger.info(f"✅ Successfully soft deleted oldest snapshot (Git branch and DB record)")
                    else:
                        logger.warning(f"⚠️ Partial deletion of oldest snapshot - continuing with new snapshot creation")
                        
                except Exception as e:
                    logger.error(f"❌ Failed to soft delete oldest snapshot: {e}")
                    # Don't return None - continue with snapshot creation even if cleanup fails
                    logger.warning(f"⚠️ Continuing with snapshot creation despite cleanup failure")
            # Step 2: Create snapshot record (status: CREATING)
            snapshot = ProjectSnapshot(
                project_id=project_id,
                project_uid=project_uid,
                workspace_id=workspace_id,
                snapshot_name=snapshot_name,
                trigger=trigger,
                created_by_id=user_id,
                status=SnapshotStatus.CREATING,
                thumbnail_base64=project.thumbnail_base64
            )
            
            self.db.add(snapshot)
            self.db.flush()  # Get the ID
            snapshot_id = snapshot.id
            
            logger.info(f"📝 Created snapshot record: {snapshot.snapshot_uid}")
            
            # Step 3: Create Git backup branch
            git_branch_name = await self._create_git_backup_branch(project_uid)
            if git_branch_name:
                snapshot.git_branch = git_branch_name
                logger.info(f"🌿 Created Git backup branch: {git_branch_name}")
            else:
                logger.warning(f"⚠️ Failed to create Git backup branch for {project_uid}")
            
            # Step 4: Capture chat history
            try:
                chat_data = await self._capture_chat_history(project_id, user_id, workspace_id)
                snapshot.chat_history = chat_data
                logger.info(f"💬 Captured chat history: {len(chat_data.get('messages', []))} messages")
            except Exception as e:
                logger.warning(f"⚠️ Failed to capture chat history: {e}")
                snapshot.chat_history = {"messages": [], "error": str(e)}
            
            # Step 5: Capture context history
            try:
                context_data = await self._capture_context_history(project_uid)
                snapshot.context = context_data
                logger.info(f"🧠 Captured context history")
            except Exception as e:
                logger.warning(f"⚠️ Failed to capture context: {e}")
                snapshot.context = {"context": "", "error": str(e)}
            
            # Step 6: Update Git commit info if available
            try:
                git_info = await self._get_current_git_info(project_uid)
                if git_info:
                    snapshot.git_commit_hash = git_info.get('commit_hash')
                    logger.info(f"📄 Captured Git commit: {git_info.get('commit_hash', 'unknown')[:8]}")
            except Exception as e:
                logger.warning(f"⚠️ Failed to capture Git info: {e}")
            
            # Step 7: Mark as completed
            end_time = datetime.utcnow()
            duration_ms = int((end_time - start_time).total_seconds() * 1000)
            
            snapshot.status = SnapshotStatus.COMPLETED
            snapshot.is_restorable = True
            
            self.db.commit()
            
            logger.info(f"✅ Snapshot '{snapshot_name}' created successfully in {duration_ms}ms")
            logger.info(f"📊 Snapshot ID: {snapshot.snapshot_uid} | Git Branch: {git_branch_name}")
            
            return snapshot
            
        except Exception as e:
            logger.error(f"❌ Failed to create snapshot: {e}")
            
            # Mark snapshot as failed if it exists
            try:
                if 'snapshot' in locals() and snapshot:
                    snapshot.status = SnapshotStatus.FAILED
                    self.db.commit()
            except:
                pass
            
            # Rollback database changes
            try:
                self.db.rollback()
            except:
                pass
            
            return None
    
    async def _create_git_backup_branch(self, project_uid: str) -> Optional[str]:
        """
        Create a new Git backup branch from development branch
        Returns branch name like 'dev_backup_1', 'dev_backup_2', etc.
        """
        try:
            project_path = Path(STATIC_FILES_PATH) / project_uid
            
            if not project_path.exists() or not (project_path / ".git").exists():
                logger.warning(f"⚠️ No Git repository found for project {project_uid}")
                return None
            
            # Generate unique backup branch name
            branch_name = await self._generate_backup_branch_name(project_path)
            
            # Create branch from development using git service
            result = await asyncio.to_thread(self._create_branch_from_development, project_path, branch_name)
            
            if result['success']:
                return branch_name
            else:
                logger.error(f"❌ Failed to create backup branch: {result.get('error')}")
                return None
                
        except Exception as e:
            logger.error(f"❌ Git backup branch creation failed: {e}")
            return None
    
    def _create_branch_from_development(self, project_path: Path, branch_name: str) -> Dict:
        """
        Simply create a new branch from development branch - no commits, no switching
        """
        try:
            from git import Repo
            
            repo = Repo(project_path)
            
            # Ensure development branch exists
            if 'development' in [h.name for h in repo.heads]:
                development_branch = repo.heads.development
                
                # Create new backup branch from development branch commit
                backup_branch = repo.create_head(branch_name, development_branch.commit)
                
                # Force persist the branch reference to disk (.git/refs/heads/)
                # This is crucial - GitPython sometimes keeps references in memory only
                ref_path = project_path / ".git" / "refs" / "heads" / branch_name
                ref_path.write_text(development_branch.commit.hexsha + "\n", encoding='utf-8')
                
                # No cache clearing needed - direct file write is sufficient
                
                # Verify branch was written to disk (simple check)
                if ref_path.exists():
                    logger.info(f"✅ Created and persisted backup branch '{branch_name}' from development")
                    logger.info(f"💾 Branch reference written to: {ref_path}")
                    
                    # Push to remote for GitHub visibility
                    try:
                        repo.remote('origin').push(f"refs/heads/{branch_name}")
                        logger.info(f"🚀 Pushed to GitHub")
                    except:
                        pass
                    
                    return {
                        "success": True,
                        "branch_name": branch_name,
                        "commit_hash": development_branch.commit.hexsha
                    }
            else:
                return {"success": False, "error": "Development branch not found"}
                
        except ImportError as e:
            logger.error(f"❌ GitPython not installed: {e}")
            return {"success": False, "error": "GitPython library not available"}
        except Exception as e:
            logger.error(f"❌ Branch creation error: {e}")
            logger.error(f"🔍 Project path: {project_path}")
            logger.error(f"🔍 Git repo exists: {(project_path / '.git').exists()}")
            return {"success": False, "error": str(e)}
    
    async def _generate_backup_branch_name(self, project_path: Path) -> str:
        """
        Generate unique backup branch name (dev_backup_1, dev_backup_2, etc.)
        """
        try:
            from git import Repo
            
            repo = Repo(project_path)
            existing_branches = [branch.name for branch in repo.branches]
            
            # Find highest numbered backup branch
            backup_num = 1
            while f"dev_backup_{backup_num}" in existing_branches:
                backup_num += 1
            
            return f"dev_backup_{backup_num}"
            
        except Exception as e:
            logger.error(f"❌ Branch name generation error: {e}")
            # Fallback to timestamp-based name
            timestamp = int(datetime.utcnow().timestamp())
            return f"dev_backup_{timestamp}"
    
    async def _capture_chat_history(self, project_id: int, user_id: int, workspace_id: int) -> Dict:
        """
        Capture chat history from chat_history table
        """
        try:
            # Query chat history for this project
            chat_record = self.db.query(ChatHistory).filter(
                ChatHistory.project_id == project_id,
                ChatHistory.user_id == user_id,
                ChatHistory.workspace_id == workspace_id
            ).first()
            
            if chat_record and chat_record.chat_history:
                chat_data = chat_record.chat_history
                
                # Ensure it's a proper dict with messages
                if isinstance(chat_data, dict):
                    messages = chat_data.get('chat_history', [])
                    
                    return {
                        "messages": messages,
                        "total_messages": len(messages),
                        "captured_at": datetime.utcnow().isoformat(),
                        "source": "chat_history_table"
                    }
            
            logger.info(f"📝 No chat history found for project {project_id}")
            return {
                "messages": [],
                "total_messages": 0,
                "captured_at": datetime.utcnow().isoformat(),
                "source": "empty"
            }
            
        except Exception as e:
            logger.error(f"❌ Chat history capture failed: {e}")
            return {
                "messages": [],
                "error": str(e),
                "captured_at": datetime.utcnow().isoformat()
            }
    
    async def _capture_context_history(self, project_uid: str) -> Dict:
        """
        Capture context from memory service
        """
        try:
            from app.services.v1.memory_service import memory_service
            
            # Get all phases memory
            all_phases_context = memory_service.get_all_phases_memory(project_uid)
            
            # Get memory stats
            memory_stats = memory_service.get_memory_stats()
            
            return {
                "context": all_phases_context,
                "stats": memory_stats,
                "captured_at": datetime.utcnow().isoformat(),
                "source": "memory_service"
            }
            
        except Exception as e:
            logger.error(f"❌ Context capture failed: {e}")
            return {
                "context": "",
                "error": str(e),
                "captured_at": datetime.utcnow().isoformat()
            }
    
    async def _get_current_git_info(self, project_uid: str) -> Optional[Dict]:
        """
        Get current Git commit information
        """
        try:
            project_path = Path(STATIC_FILES_PATH) / project_uid
            
            if not (project_path / ".git").exists():
                return None
            
            result = await asyncio.to_thread(self._get_git_info_sync, project_path)
            return result
            
        except Exception as e:
            logger.error(f"❌ Git info capture failed: {e}")
            return None
    
    def _get_git_info_sync(self, project_path: Path) -> Dict:
        """
        Synchronously get Git information
        """
        try:
            from git import Repo
            
            repo = Repo(project_path)
            
            # Get current commit
            current_commit = repo.head.commit
            current_branch = repo.active_branch.name
            
            return {
                "commit_hash": current_commit.hexsha,
                "branch": current_branch,
                "commit_message": current_commit.message.strip(),
                "author": str(current_commit.author),
                "committed_date": current_commit.committed_datetime.isoformat()
            }
            
        except Exception as e:
            logger.error(f"❌ Git info sync failed: {e}")
            return {
                "commit_hash": None,
                "branch": "unknown",
                "error": str(e)
            }
    
    async def list_snapshots(
        self,
        project_id: int,
        project_uid: str,
        user_id: int,
        limit: Optional[int] = None,
        offset: Optional[int] = None
    ) -> Dict:
        """
        List all snapshots for a project with optional pagination
        
        Args:
            project_id: Database ID of the project
            project_uid: Project unique identifier for validation
            user_id: ID of the user requesting the list (for authorization)
            limit: Maximum number of snapshots to return (optional)
            offset: Number of snapshots to skip for pagination (optional)
            
        Returns:
            Dict with snapshots list and metadata
        """
        try:
            logger.info(f"📋 Listing snapshots for project {project_uid} (user: {user_id})")
            
            # Validate project exists and user has access
            project = self.db.query(Project).filter(Project.id == project_id).first()
            if not project:
                logger.error(f"❌ Project {project_id} not found")
                return {
                    "success": False,
                    "message": f"Project {project_uid} not found",
                    "snapshots": [],
                    "total_count": 0
                }
            
            # Base query for user's completed snapshots in this project
            query = self.db.query(ProjectSnapshot).filter(
                ProjectSnapshot.project_id == project_id,
                ProjectSnapshot.project_uid == project_uid,
                ProjectSnapshot.created_by_id == user_id,
                ProjectSnapshot.status == SnapshotStatus.COMPLETED
            ).order_by(ProjectSnapshot.created_at.desc())
            
            # Get total count first (before applying limit/offset)
            total_count = query.count()
            
            # Apply pagination if provided
            if offset is not None:
                query = query.offset(offset)
            if limit is not None:
                query = query.limit(limit)
            
            # Execute query
            snapshots = query.all()
            
            # Convert to list of dictionaries with chat message counts
            snapshot_list = []
            for snapshot in snapshots:
                # Extract chat message count from snapshot data
                chat_messages_count = 0
                if snapshot.chat_history and isinstance(snapshot.chat_history, dict):
                    chat_messages_count = snapshot.chat_history.get('total_messages', 0)
                
                snapshot_data = {
                    "snapshot_uid": snapshot.snapshot_uid,
                    "snapshot_id": snapshot.id,
                    "snapshot_name": snapshot.snapshot_name,
                    "status": snapshot.status,
                    "trigger": snapshot.trigger,
                    "git_branch": snapshot.git_branch,
                    "git_commit_hash": snapshot.git_commit_hash,
                    "chat_messages_count": chat_messages_count,
                    "is_restorable": snapshot.is_restorable,
                    "restore_count": snapshot.restore_count,
                    "thumbnail_base64": snapshot.thumbnail_base64,
                    "created_at": snapshot.created_at.isoformat() if snapshot.created_at else None,
                    "created_by_id": snapshot.created_by_id
                }
                snapshot_list.append(snapshot_data)
            
            logger.info(f"✅ Found {len(snapshot_list)} snapshots (total: {total_count}) for project {project_uid}")
            
            return {
                "success": True,
                "message": f"Found {total_count} snapshots for project {project_uid}",
                "project_uid": project_uid,
                "snapshots": snapshot_list,
                "total_count": total_count,
                "returned_count": len(snapshot_list),
                "offset": offset or 0,
                "limit": limit
            }
            
        except Exception as e:
            logger.error(f"❌ Failed to list snapshots for project {project_uid}: {e}")
            return {
                "success": False,
                "message": f"Failed to retrieve snapshots: {str(e)}",
                "project_uid": project_uid,
                "snapshots": [],
                "total_count": 0
            }
    
    async def delete_snapshot(
        self,
        snapshot_uid: str,
        project_uid: str,
        user_id: int
    ) -> Dict:
        """
        Delete snapshot with full validation and business logic
        
        Args:
            snapshot_uid: Unique identifier of the snapshot to delete
            project_uid: Project unique identifier for additional validation
            user_id: ID of the user requesting deletion (for authorization)
            
        Returns:
            Dict with validation results and deletion status
        """
        try:
            # Input validation
            if not project_uid or len(project_uid.strip()) == 0:
                return {
                    "success": False,
                    "error": "Project UID cannot be empty",
                    "error_code": "INVALID_PROJECT_UID"
                }
            
            if not snapshot_uid or len(snapshot_uid.strip()) == 0:
                return {
                    "success": False,
                    "error": "Snapshot UID cannot be empty",
                    "error_code": "INVALID_SNAPSHOT_UID"
                }
            
            # Validate project access and ownership
            from app.services.v1.project_service import ProjectService
            project_service = ProjectService(self.db)
            project = project_service.get_project_by_uuid_and_user_id(project_uid.strip(), user_id)
            if not project:
                return {
                    "success": False,
                    "error": f"Project {project_uid} not found or access denied",
                    "error_code": "PROJECT_NOT_FOUND"
                }
            
            # Perform the actual deletion
            result = await self._delete_snapshot_internal(
                snapshot_uid=snapshot_uid.strip(),
                project_uid=project_uid.strip(),
                user_id=user_id
            )
            
            if not result:
                return {
                    "success": False,
                    "error": f"Snapshot {snapshot_uid} not found in project {project_uid} or access denied",
                    "error_code": "SNAPSHOT_NOT_FOUND"
                }
            
            # Create response message
            if result["success"]:
                message = f"Snapshot '{result['git_branch'] or snapshot_uid}' deleted successfully (Git branch removed, database record marked as deleted)"
            else:
                failed_parts = []
                if not result["git_branch_deleted"]:
                    failed_parts.append("Git branch deletion")
                if not result["database_record_deleted"]:
                    failed_parts.append("database soft delete")
                message = f"Snapshot deletion partially failed: {', '.join(failed_parts)}"
            
            return {
                "success": result["success"],
                "message": message,
                "snapshot_uid": snapshot_uid,
                "git_branch": result.get("git_branch"),
                "git_branch_deleted": result["git_branch_deleted"],
                "database_record_deleted": result["database_record_deleted"]
            }
            
        except Exception as e:
            logger.error(f"❌ Unexpected error in delete validation: {e}")
            return {
                "success": False,
                "error": "Internal server error during snapshot deletion",
                "error_code": "INTERNAL_ERROR"
            }

    async def _delete_snapshot_internal(
        self,
        snapshot_uid: str,
        project_uid: str,
        user_id: int
    ) -> Optional[Dict]:
        """
        Internal method: Soft delete a snapshot - deletes Git branch but only marks database record as DELETED
        
        Args:
            snapshot_uid: Unique identifier of the snapshot to delete
            project_uid: Project unique identifier for additional validation
            user_id: ID of the user requesting deletion (for authorization)
            
        Returns:
            Dict with deletion status or None if failed
        """
        try:
            logger.info(f"🗑️ Deleting snapshot: {snapshot_uid} from project {project_uid}")
            
            # Find the snapshot record with project validation
            snapshot = self.db.query(ProjectSnapshot).filter(
                ProjectSnapshot.snapshot_uid == snapshot_uid,
                ProjectSnapshot.project_uid == project_uid
            ).first()
            
            if not snapshot:
                logger.error(f"❌ Snapshot {snapshot_uid} not found in project {project_uid}")
                return None
            
            # Check if user owns this snapshot (security check)
            if snapshot.created_by_id != user_id:
                logger.error(f"❌ User {user_id} not authorized to delete snapshot {snapshot_uid}")
                return None
            
            # Verify project_uid matches (additional security)
            if snapshot.project_uid != project_uid:
                logger.error(f"❌ Project UID mismatch: expected {project_uid}, found {snapshot.project_uid}")
                return None
            
            git_branch = snapshot.git_branch
            git_branch_deleted = False
            database_record_deleted = False
            
            # Delete Git branch if it exists
            if git_branch:
                try:
                    project_path = Path(STATIC_FILES_PATH) / project_uid
                    if project_path.exists() and (project_path / ".git").exists():
                        git_branch_deleted = await self._delete_git_branch(project_path, git_branch)
                    else:
                        logger.warning(f"⚠️ Git repository not found for project {project_uid}")
                        git_branch_deleted = True  # Consider as deleted if repo doesn't exist
                except Exception as e:
                    logger.error(f"❌ Failed to delete Git branch {git_branch}: {e}")
                    git_branch_deleted = False
            else:
                git_branch_deleted = True  # No branch to delete
            
            # Soft delete: Change status to DELETED instead of actually deleting the record
            try:
                snapshot.status = SnapshotStatus.DELETED
                snapshot.is_restorable = False  # Mark as non-restorable
                self.db.commit()
                database_record_deleted = True
                logger.info(f"✅ Soft deleted snapshot (status changed to DELETED): {snapshot_uid}")
            except Exception as e:
                logger.error(f"❌ Failed to soft delete snapshot: {e}")
                self.db.rollback()
                database_record_deleted = False
            
            success = git_branch_deleted and database_record_deleted
            
            logger.info(f"🗑️ Snapshot deletion completed: {snapshot_uid} | Git: {git_branch_deleted} | DB: {database_record_deleted}")
            
            return {
                "success": success,
                "snapshot_uid": snapshot_uid,
                "git_branch": git_branch,
                "git_branch_deleted": git_branch_deleted,
                "database_record_deleted": database_record_deleted
            }
            
        except Exception as e:
            logger.error(f"❌ Failed to delete snapshot {snapshot_uid}: {e}")
            try:
                self.db.rollback()
            except:
                pass
            return None
    
    async def _delete_git_branch(self, project_path: Path, branch_name: str) -> bool:
        """
        Delete a Git branch from the repository
        
        Args:
            project_path: Path to the project Git repository
            branch_name: Name of the branch to delete
            
        Returns:
            bool: True if successful, False otherwise
        """
        try:
            result = await asyncio.to_thread(self._delete_git_branch_sync, project_path, branch_name)
            return result
        except Exception as e:
            logger.error(f"❌ Git branch deletion failed: {e}")
            return False
    
    def _delete_git_branch_sync(self, project_path: Path, branch_name: str) -> bool:
        """
        Synchronously delete a Git branch
        """
        try:
            from git import Repo
            
            repo = Repo(project_path)
            
            # Check if branch exists
            if branch_name not in [b.name for b in repo.heads]:
                logger.info(f"ℹ️ Branch '{branch_name}' doesn't exist - considering as deleted")
                return True
            
            # Delete the branch reference
            branch = repo.heads[branch_name]
            repo.delete_head(branch, force=True)
            
            # Also delete the physical reference file
            ref_path = project_path / ".git" / "refs" / "heads" / branch_name
            if ref_path.exists():
                ref_path.unlink()
            
            # Delete from remote if it exists there
            try:
                repo.remote('origin').push(f":refs/heads/{branch_name}")
                logger.info(f"🚀 Deleted branch '{branch_name}' from remote")
            except Exception as push_error:
                logger.warning(f"⚠️ Failed to delete branch from remote: {push_error}")
                # Continue - local deletion is more important
            
            logger.info(f"✅ Deleted Git branch: {branch_name}")
            return True
            
        except Exception as e:
            logger.error(f"❌ Git branch deletion error: {e}")
            return False


def get_snapshot_service(db: Session) -> ProjectSnapshotService:
    """Get snapshot service instance"""
    return ProjectSnapshotService(db)