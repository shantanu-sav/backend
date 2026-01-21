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
from app.core.config import settings
from deployment.vcl.robust_vercel_deployer import VercelDeployer
from app.core.constants import GITHUB_REPO_PREFIX

#import models
from app.models.snapshot import ProjectSnapshot, SnapshotStatus, SnapshotTrigger
from app.models.project import Project
from app.models.chat_history import ChatHistory
from app.models.deployment import Deployment, DeploymentStatus

#import services
from app.services.v1.github_service import github_service
from app.services.v1.redis_memory_service import get_redis_memory_instance
from app.services.v1.context_history_service import context_history_service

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
            
            # Step 3: Create Git backup branch using GitHub service
            project_path = Path(STATIC_FILES_PATH) / project_uid
            git_branch_name = await github_service.create_git_backup_branch_async(project_uid, project_path)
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
                context_data = await self._capture_context_history(project_uid, user_id, workspace_id)
                snapshot.context = context_data
                logger.info(f"🧠 Captured context history")
            except Exception as e:
                logger.warning(f"⚠️ Failed to capture context: {e}")
                snapshot.context = {"context": "", "error": str(e)}
            
            # Step 6: Update Git commit info if available
            try:
                project_path = Path(STATIC_FILES_PATH) / project_uid
                git_info = await github_service.get_git_info_async(project_path)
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
            except Exception as e:
                logger.error(f"❌ Failed to mark snapshot as failed: {e}")
            
            # Rollback database changes
            try:
                self.db.rollback()
            except Exception as e:
                logger.error(f"❌ Failed to rollback database changes: {e}")
            
            return None
    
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

    async def _capture_context_history(self, project_uid: str, user_id: int, workspace_id: int) -> Dict:
        """
        Capture Redis string format - unified format for both Redis and database
        """
        try:
            # Get Redis memory service instance
            memory_service = await get_redis_memory_instance()
            
            # Get all phases memory
            all_phases_context = await memory_service.get_all_phases_memory_new(project_uid, workspace_id=workspace_id, user_id=user_id)
            
            # Get memory stats for metadata
            memory_stats = await memory_service.get_memory_stats()
            
            return {
                "redis_phases": all_phases_context,  # Same format as database stores
                "stats": memory_stats,
                "captured_at": datetime.utcnow().isoformat(),
                "source": "redis_unified"
            }
            
        except Exception as e:
            logger.error(f"❌ Context capture failed: {e}")
            return {
                "redis_phases": {},
                "error": str(e),
                "captured_at": datetime.utcnow().isoformat()
            }
    
    async def list_snapshots(
        self,
        project_id: int,
        project_uid: str,
        user_id: int,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
        trigger: Optional[str] = "user_action"
    ) -> Dict:
        """
        List all snapshots for a project with optional pagination and trigger filtering
        
        Args:
            project_id: Database ID of the project
            project_uid: Project unique identifier for validation
            user_id: ID of the user requesting the list (for authorization)
            limit: Maximum number of snapshots to return (optional)
            offset: Number of snapshots to skip for pagination (optional)
            trigger: Filter by trigger type (default: "user_action", None for all)
            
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
            )
            
            # Apply trigger filter if specified
            if trigger is not None:
                try:
                    # Convert string to SnapshotTrigger enum
                    trigger_enum = SnapshotTrigger(trigger)
                    query = query.filter(ProjectSnapshot.trigger == trigger_enum)
                    logger.info(f"📌 Filtering snapshots by trigger: {trigger}")
                except ValueError:
                    logger.warning(f"⚠️ Invalid trigger value: {trigger}, ignoring filter")
            
            query = query.order_by(ProjectSnapshot.created_at.desc())
            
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
        user_id: int,
        trigger: SnapshotTrigger = SnapshotTrigger.USER_ACTION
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
                user_id=user_id,
                trigger=trigger
            )
            
            # Result will always be a dict now, check for success flag
            if not result or not result.get("success"):
                error_msg = result.get("error", f"Snapshot {snapshot_uid} not found in project {project_uid} or access denied") if result else f"Snapshot {snapshot_uid} not found in project {project_uid} or access denied"
                return {
                    "success": False,
                    "error": error_msg,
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
        user_id: int,
        trigger: SnapshotTrigger = SnapshotTrigger.USER_ACTION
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
                return {
                    "success": False,
                    "error": f"Snapshot {snapshot_uid} not found in project {project_uid}",
                    "snapshot_uid": snapshot_uid,
                    "git_branch": None,
                    "git_branch_deleted": False,
                    "database_record_deleted": False
                }
            
            # Check if user owns this snapshot (security check)
            if snapshot.created_by_id != user_id:
                logger.error(f"❌ User {user_id} not authorized to delete snapshot {snapshot_uid}")
                return {
                    "success": False,
                    "error": f"User {user_id} not authorized to delete snapshot {snapshot_uid}",
                    "snapshot_uid": snapshot_uid,
                    "git_branch": None,
                    "git_branch_deleted": False,
                    "database_record_deleted": False
                }
            
            # Verify project_uid matches (additional security)
            if snapshot.project_uid != project_uid:
                logger.error(f"❌ Project UID mismatch: expected {project_uid}, found {snapshot.project_uid}")
                return {
                    "success": False,
                    "error": f"Project UID mismatch: expected {project_uid}, found {snapshot.project_uid}",
                    "snapshot_uid": snapshot_uid,
                    "git_branch": None,
                    "git_branch_deleted": False,
                    "database_record_deleted": False
                }
            
            # CRITICAL: Verify trigger type matches snapshot trigger (prevents accidental deletion)
            if snapshot.trigger != trigger:
                logger.error(f"❌ Trigger type mismatch: snapshot has trigger '{snapshot.trigger.value}' but deletion requested with trigger '{trigger.value}'")
                logger.error(f"❌ This safety check prevents accidental deletion of snapshots with different trigger types")
                return {
                    "success": False,
                    "error": f"Trigger type mismatch: snapshot has trigger '{snapshot.trigger.value}' but deletion requested with trigger '{trigger.value}'. This safety check prevents accidental deletion of snapshots with different trigger types.",
                    "snapshot_uid": snapshot_uid,
                    "git_branch": snapshot.git_branch,
                    "git_branch_deleted": False,
                    "database_record_deleted": False
                }
            
            git_branch = snapshot.git_branch
            git_branch_deleted = False
            database_record_deleted = False
            
            # Delete Git branch if it exists using GitHub service
            if git_branch:
                try:
                    project_path = Path(STATIC_FILES_PATH) / project_uid
                    if project_path.exists() and (project_path / ".git").exists():
                        git_branch_deleted = await github_service.delete_git_branch_async(project_path, git_branch)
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
            return {
                "success": False,
                "error": f"Failed to delete snapshot: {str(e)}",
                "snapshot_uid": snapshot_uid,
                "git_branch": None,
                "git_branch_deleted": False,
                "database_record_deleted": False
            }

    async def restore_snapshot(
        self,
        project_id: int,
        project_uid: str,
        workspace_id: int,
        user_id: int,
        snapshot_uid: str,
        trigger: SnapshotTrigger = SnapshotTrigger.USER_ACTION
    ) -> dict:
        """
        Restore a snapshot - restore chat history and context from snapshot data
        
        Args:
            project_id: Database ID of the project
            project_uid: Project unique identifier for validation
            workspace_id: Workspace ID for chat history
            user_id: ID of the user requesting restoration (for authorization)
            snapshot_uid: Unique identifier of the snapshot to restore
            
        Returns:
            dict with restoration results
        """
        try:
            logger.info(f"🔄 RESTORE STARTED: Snapshot {snapshot_uid} for project {project_uid}")
            
            # ========================
            # CHECKPOINT 1: VALIDATION
            # ========================
            logger.info(f"🔍 CHECKPOINT 1: Validating snapshot access and permissions")
            
            # Find the snapshot record with validation
            snapshot = self.db.query(ProjectSnapshot).filter(
                ProjectSnapshot.snapshot_uid == snapshot_uid,
                ProjectSnapshot.project_uid == project_uid,
                ProjectSnapshot.project_id == project_id,
                ProjectSnapshot.created_by_id == user_id,
                ProjectSnapshot.status == SnapshotStatus.COMPLETED
            ).first()
            
            if not snapshot:
                logger.error(f"❌ CHECKPOINT 1 FAILED: Snapshot {snapshot_uid} not found or not accessible for user {user_id}")
                return {
                    "success": False,
                    "error": f"Snapshot {snapshot_uid} not found or access denied"
                }
            
            if not snapshot.is_restorable:
                logger.error(f"❌ CHECKPOINT 1 FAILED: Snapshot {snapshot_uid} is not restorable")
                return {
                    "success": False,
                    "error": f"Snapshot {snapshot_uid} is not restorable"
                }
            
            # CRITICAL: Verify trigger type matches snapshot trigger (prevents accidental restoration)
            if snapshot.trigger != trigger:
                logger.error(f"❌ CHECKPOINT 1 FAILED: Trigger type mismatch: snapshot has trigger '{snapshot.trigger.value}' but restoration requested with trigger '{trigger.value}'")
                logger.error(f"❌ This safety check prevents accidental restoration of snapshots with different trigger types")
                return {
                    "success": False,
                    "error": f"Trigger type mismatch: snapshot has trigger '{snapshot.trigger.value}' but restoration requested with trigger '{trigger.value}'. This safety check prevents accidental restoration of snapshots with different trigger types."
                }
            
            logger.info(f"✅ CHECKPOINT 1 SUCCESS: Snapshot validation passed - '{snapshot.snapshot_name}'")
            
            # =============================
            # CHECKPOINT 2: CHAT HISTORY
            # =============================
            logger.info(f"💬 CHECKPOINT 2: Restoring chat history from snapshot")
            
            chat_messages_restored = 0
            if snapshot.chat_history:
                chat_record = self.db.query(ChatHistory).filter(
                    ChatHistory.project_id == project_id,
                    ChatHistory.user_id == user_id,
                    ChatHistory.workspace_id == workspace_id
                ).first()
                
                if chat_record:
                    chat_record.chat_history = snapshot.chat_history
                    logger.info(f"✅ CHECKPOINT 2 SUCCESS: Chat history restored")
                else:
                    logger.info(f"ℹ️ CHECKPOINT 2 SKIPPED: No existing chat record to update")
            else:
                logger.info(f"ℹ️ CHECKPOINT 2 SKIPPED: No chat history in snapshot")
            
            # ===========================
            # CHECKPOINT 3: CONTEXT
            # ===========================
            logger.info(f"🧠 CHECKPOINT 3: Restoring context from snapshot")
            
            context_restored = False
            if snapshot.context and isinstance(snapshot.context, dict):
                redis_phases = snapshot.context.get('redis_phases', {})
                if redis_phases and isinstance(redis_phases, dict):
                    logger.info(f"🔄 CHECKPOINT 3 RESTORE: Found {len(redis_phases)} phases")
                    
                    try:
                        # Clean Redis keys first, then restore
                        memory_service = await get_redis_memory_instance()
                        
                        # CLEAN existing Redis keys for project
                        logger.info(f"🧹 Cleaning Redis keys for project {project_uid}")
                        await memory_service.clear_conversation(project_uid)
                        
                        # Restore phases to Redis
                        for phase, phase_content in redis_phases.items():
                            if phase_content and isinstance(phase_content, str):
                                await memory_service.replace_phase_memory(
                                    project_id=project_id,
                                    project_uid=project_uid,
                                    phase=phase,
                                    user_message="",
                                    ai_response=phase_content,
                                    user_id=user_id,
                                    workspace_id=workspace_id
                                )
                        
                        # Restore to database
                        await context_history_service.restore_context_from_snapshot(
                            project_uid=project_uid,
                            project_id=project_id,
                            user_id=user_id,
                            workspace_id=workspace_id,
                            snapshot_context=redis_phases
                        )
                        
                        context_restored = True
                        logger.info(f"✅ CHECKPOINT 3 SUCCESS: Context restored")
                        
                    except Exception as e:
                        logger.error(f"❌ CHECKPOINT 3 ERROR: {e}")
                else:
                    logger.info(f"ℹ️ CHECKPOINT 3 SKIPPED: No phases in snapshot")
            else:
                logger.info(f"ℹ️ CHECKPOINT 3 SKIPPED: No context data in snapshot")
            
            # ============================
            # CHECKPOINT 4: GIT MERGE
            # ============================
            logger.info(f"🔀 CHECKPOINT 4: Merging Git backup branch to development")
            
            git_branch_merged = False
            if snapshot.git_branch:
                try:
                    logger.info(f"🔀 Starting Git branch merge: {snapshot.git_branch} -> development")
                    project_path = Path(STATIC_FILES_PATH) / project_uid
                    
                    # Merge backup branch to development with backup branch priority
                    merge_result = await github_service.merge_backup_branch_to_development_async(
                        project_uid=project_uid,
                        project_path=project_path,
                        backup_branch=snapshot.git_branch
                    )
                    
                    if merge_result and merge_result.get('success'):
                        git_branch_merged = True
                        logger.info(f"✅ CHECKPOINT 4 SUCCESS: Merged backup branch {snapshot.git_branch} to development")
                    else:
                        error_msg = merge_result.get('error', 'Unknown error') if merge_result else 'Unknown error'
                        logger.warning(f"⚠️ CHECKPOINT 4 WARNING: Failed to merge backup branch: {error_msg}")
                        
                except Exception as e:
                    logger.warning(f"⚠️ CHECKPOINT 4 ERROR: Git branch merge failed: {e}")
            else:
                logger.info(f"ℹ️ CHECKPOINT 4 SKIPPED: No Git branch in snapshot")
            
            # ==================================
            # CHECKPOINT 5: STATIC FOLDER UPDATE
            # ==================================
            logger.info(f"📁 CHECKPOINT 5: Updating static folder with restored code")
            
            static_folder_updated = False
            if git_branch_merged:
                try:
                    logger.info(f"📁 Updating static folder with restored development branch code")
                    
                    # Import git_service to use the same method as generate router
                    from app.services.v1.git_service import git_service
                    
                    # Pull development branch and update static folder (same as generate router flow)
                    pull_result = await git_service.pull_development_branch_async(project_uid)
                    
                    if pull_result and pull_result.get('success'):
                        files_updated = pull_result.get('files_updated', 0)
                        static_folder_updated = True
                        logger.info(f"✅ CHECKPOINT 5 SUCCESS: Updated static folder with {files_updated} files from restored development branch")
                    else:
                        error_msg = pull_result.get('error', 'Unknown error') if pull_result else 'Unknown error'
                        logger.warning(f"⚠️ CHECKPOINT 5 WARNING: Failed to update static folder: {error_msg}")
                        
                except Exception as e:
                    logger.warning(f"⚠️ CHECKPOINT 5 ERROR: Static folder update failed: {e}")
            else:
                logger.info(f"ℹ️ CHECKPOINT 5 SKIPPED: Git merge not successful, skipping static folder update")
            
            # ===============================
            # CHECKPOINT 6: VERCEL DEPLOYMENT
            # ===============================
            logger.info(f"🚀 CHECKPOINT 6: Deploying restored project to Vercel")
            
            deployment_successful = False
            if static_folder_updated:
                try:
                    logger.info(f"🚀 Deploying restored project {project_uid} to Vercel")
                    
                    # Initialize Vercel deployer
                    vercel_deployer = VercelDeployer(
                        token=settings.vercel_token, 
                        team_id=settings.vercel_team_id
                    )
                    
                    # Deploy project (same as streaming service)
                    project_path = Path(STATIC_FILES_PATH) / project_uid
                    vercel_result = vercel_deployer.deploy(
                        project_name=f"{GITHUB_REPO_PREFIX}{project_uid}",
                        repo_path=project_path,
                        target="preview",
                        framework="nextjs",
                        root_directory="client",
                        wait_for_completion=True
                    )
                    
                    if vercel_result and vercel_result['status'] == 'READY':
                        deployed_url = vercel_result['final_url']
                        
                        # Update project preview URL and deployment status
                        project = self.db.query(Project).filter(Project.id == project_id).first()
                        if project:
                            project.preview_url = deployed_url
                            deployment = self.db.query(Deployment).filter(Deployment.project_id == project.id).first()
                            if deployment:
                                deployment.status = DeploymentStatus.DEPLOYED
                                deployment.deployed_url = deployed_url
                            self.db.commit()
                            deployment_successful = True
                            logger.info(f"✅ CHECKPOINT 6 SUCCESS: Vercel deployment successful for {project_uid}")
                        else:
                            logger.warning(f"⚠️ CHECKPOINT 6 WARNING: Project record not found for preview URL update")
                    else:
                        # Update deployment status to FAILED on deployment failure
                        project = self.db.query(Project).filter(Project.id == project_id).first()
                        if project:
                            deployment = self.db.query(Deployment).filter(Deployment.project_id == project.id).first()
                            if deployment:
                                deployment.status = DeploymentStatus.FAILED
                                self.db.commit()
                        logger.warning(f"⚠️ CHECKPOINT 6 WARNING: Vercel deployment failed for {project_uid}: {vercel_result}")
                        
                except Exception as e:
                    logger.warning(f"⚠️ CHECKPOINT 6 ERROR: Vercel deployment failed: {e}")
            else:
                logger.info(f"ℹ️ CHECKPOINT 6 SKIPPED: Static folder not updated, skipping deployment")
            
            # =============================
            # CHECKPOINT 7: FINALIZATION
            # =============================
            logger.info(f"🏁 CHECKPOINT 7: Finalizing restore process")
            
            # Increment restore count
            snapshot.restore_count += 1
            
            # Commit all changes
            self.db.commit()
            
            restored_at = datetime.utcnow().isoformat()
            
            logger.info(f"✅ CHECKPOINT 7 SUCCESS: Database changes committed")
            logger.info(f"🎉 RESTORE COMPLETED: Snapshot {snapshot_uid} restored successfully")
            logger.info(f"📊 RESTORE SUMMARY: {chat_messages_restored} messages, context: {context_restored}, git_merged: {git_branch_merged}, static_updated: {deployment_successful}")
            
            return {
                "success": True,
                "message": f"Snapshot '{snapshot.snapshot_name}' restored successfully",
                "snapshot_name": snapshot.snapshot_name,
                "chat_messages_restored": chat_messages_restored,
                "context_restored": context_restored,
                "git_branch_merged": git_branch_merged,
                "git_branch": snapshot.git_branch,
                "static_folder_updated": static_folder_updated,
                "restored_at": restored_at
            }
            
        except Exception as e:
            logger.error(f"❌ Failed to restore snapshot {snapshot_uid}: {e}")
            try:
                self.db.rollback()
            except:
                pass
            return {
                "success": False,
                "error": f"Failed to restore snapshot: {str(e)}"
            }

def get_snapshot_service(db: Session) -> ProjectSnapshotService:
    """Get snapshot service instance"""
    return ProjectSnapshotService(db)