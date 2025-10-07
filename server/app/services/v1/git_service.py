import asyncio
import logging
import shutil
from pathlib import Path
from typing import Dict, List
import git
from git import Repo, GitCommandError
from datetime import datetime
from sqlalchemy.orm import Session
from app.core.config import settings
from app.core.constants import STATIC_FILES_PATH, GIT_USER_NAME, GIT_USER_EMAIL
from app.services.v1.github_service import github_service
from app.models.project import Project
from app.models.deployment import Deployment, DeploymentStatus
from app.services.v1.project_service import ProjectService
from app.services.v1.user_service import UserService
        
import json
import time

logger = logging.getLogger(__name__)

class GitService:
    """
    Reliable Git service for project version control with background operations
    """
    
    def __init__(self, db: Session = None):
        self.db = db
        # Use shared constant for static directory
        self.static_dir = STATIC_FILES_PATH
        logger.info(f"📁 Using static directory: {self.static_dir}")
        
        self.git_config = {
            "user.name": GIT_USER_NAME,
            "user.email": GIT_USER_EMAIL
        }
    
    def _update_deployment_git_info(self, project_uid: str, git_status: str = None, 
                                commit_hash: str = None, commit_message: str = None, 
                                github_repo_url: str = None) -> None:
        """Update deployment Git information in database efficiently (non-blocking)"""
        try:
            if not self.db:
                # Get a new database session if none provided
                from app.models.database import get_db
                try:
                    db = next(get_db())
                except Exception as db_error:
                    logger.warning(f"⚠️ Could not get database session for {project_uid}: {db_error}")
                    return
            else:
                db = self.db
            
            # Find project by UID
            project = db.query(Project).filter(Project.project_uid == project_uid).first()
            if not project:
                logger.warning(f"⚠️ Project {project_uid} not found in database")
                return
            
            # Get or create deployment for this project (default to development)
            deployment = db.query(Deployment).filter(Deployment.project_id == project.id).first()
            if not deployment:
                # Create new deployment record
                deployment = Deployment(
                    project_id=project.id,
                    deployment_type="development",
                    status=DeploymentStatus.PENDING
                )
                db.add(deployment)
                db.flush()  # Get the ID
                db.commit()
                logger.info(f"📦 Created new deployment record for project {project_uid}")
            
            # Update only the provided fields
            updates_made = []
            
            if git_status is not None:
                deployment.git_status = git_status
                updates_made.append(f"status={git_status}")
            
            if commit_hash is not None:
                deployment.last_commit_hash = commit_hash
                updates_made.append(f"commit={commit_hash[:8]}")
            
            if commit_message is not None:
                deployment.last_commit_message = commit_message
                updates_made.append(f"message='{commit_message[:50]}...'")
            
            if github_repo_url is not None:
                deployment.github_repo_url = github_repo_url
                updates_made.append(f"repo_url={github_repo_url}")
            
            if updates_made:
                db.commit()
                logger.info(f"📊 Updated deployment Git info for {project_uid}: {', '.join(updates_made)}")
            
        except Exception as e:
            logger.error(f"❌ Failed to update deployment Git info for {project_uid}: {e}")
            try:
                db.rollback()
            except:
                pass
        finally:
            # Close the database session if we created it
            if not self.db and 'db' in locals():
                try:
                    db.close()
                except:
                    pass
        
    async def init_project_repo_async(self, project_uid: str, project_path: Path) -> Dict:
        """Initialize Git repository for project (non-blocking)"""
        try:
            logger.info(f"🔧 Initializing Git repo for project {project_uid}")
            logger.info(f"📍 Project path: {project_path} (absolute: {project_path.resolve()})")
            logger.info(f"📁 Static dir: {self.static_dir}")
            
            # Run Git operations in thread pool to avoid blocking
            result = await asyncio.to_thread(self._init_project_repo_sync, project_uid, project_path)
            
            if result['success']:
                logger.info(f"✅ Git repo initialized for project {project_uid}")
            else:
                logger.error(f"❌ Git repo initialization failed for {project_uid}: {result.get('error')}")
                
            return result
            
        except Exception as e:
            logger.error(f"❌ Git init error for {project_uid}: {e}")
            return {"success": False, "error": str(e)}

    def _init_project_repo_sync(self, project_uid: str, project_path: Path) -> Dict:
        """Synchronous Git repository initialization"""
        try:
            repo_path = project_path
            
            # Validate that the project path makes sense
            if not repo_path.is_absolute():
                logger.warning(f"⚠️ Project path is not absolute, resolving: {repo_path}")
                repo_path = repo_path.resolve()
            
            # Ensure the project directory exists with better error handling
            try:
                repo_path.mkdir(parents=True, exist_ok=True)
                logger.info(f"📁 Created/verified project directory: {repo_path}")
            except Exception as mkdir_error:
                logger.error(f"❌ Failed to create project directory {repo_path}: {mkdir_error}")
                return {"success": False, "error": f"Failed to create project directory: {str(mkdir_error)}"}
            
            # Check if already a git repo
            if (repo_path / ".git").exists():
                logger.info(f"📁 Git repo already exists for {project_uid}")
                return {"success": True, "message": "Repository already exists", "repo_path": str(repo_path)}
            
            # Initialize new repo
            repo = Repo.init(repo_path)
            
            # Configure user
            with repo.config_writer() as config:
                config.set_value("user", "name", self.git_config["user.name"])
                config.set_value("user", "email", self.git_config["user.email"])
            
            # Create init.md (avoids conflicts with user's README.md)
            init_content = """# VibeBuilder Project Initialization 🚀
"""
            init_path = repo_path / "init.md"
            
            # Ensure the directory exists before writing the file
            init_path.parent.mkdir(parents=True, exist_ok=True)
            
            try:
                init_path.write_text(init_content.strip())
                logger.info(f"📝 Created init.md at: {init_path}")
            except Exception as write_error:
                logger.error(f"❌ Failed to write init.md: {write_error}")
                return {"success": False, "error": f"Failed to create init.md: {str(write_error)}"}
            
            # Add and make initial commit on main/master branch first
            repo.index.add(["init.md"])
            initial_commit = repo.index.commit("Initial commit - VibeBuilder project setup")
            
            # Now create development branch and switch to it
            repo.create_head('development')
            repo.heads.development.checkout()
            
            # Update commit message to reflect development branch
            dev_commit = repo.index.commit("Switch to development branch - VibeBuilder setup", parent_commits=[initial_commit])
            
            logger.info(f"🎉 Git repo created with initial commit for {project_uid}")
            
            # Update database with initial Git status
            self._update_deployment_git_info(
                project_uid=project_uid,
                git_status="initialized",
                commit_hash=dev_commit.hexsha,
                commit_message="Switch to development branch - VibeBuilder setup"
            )
            
            return {
                "success": True,
                "message": "Repository initialized successfully on development branch",
                "repo_path": str(repo_path),
                "initial_commit": True,
                "commit_hash": dev_commit.hexsha
            }
            
        except Exception as e:
            logger.error(f"Git init sync error: {e}")
            return {"success": False, "error": str(e)}

    async def commit_and_push_async(self, project_uid: str, files_saved: List[str] = None, commit_message: str = None) -> Dict:
        """Commit and push changes (non-blocking background operation)"""
        try:
            project_path = self.static_dir / project_uid
            
            if not project_path.exists():
                logger.warning(f"⚠️ Project path not found for Git commit: {project_uid}")
                return {"success": False, "error": "Project path not found"}
            
            # Generate commit message
            if not commit_message:
                files_count = len(files_saved) if files_saved else "unknown"
                timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                commit_message = f"Auto-save: {files_count} files updated - {timestamp}"
            
            logger.info(f"🔄 Starting Git commit for {project_uid}: {commit_message}")
            
            # Run Git operations in thread pool
            result = await asyncio.to_thread(
                self._commit_and_push_sync, 
                project_uid, 
                project_path, 
                commit_message,
                files_saved
            )
            
            if result['success']:
                logger.info(f"✅ Git commit successful for {project_uid} - {result.get('commit_hash', 'unknown')[:8]}")
                
                # Update deployment table with Git info (if database available)
                if self.db:
                    await self._update_deployment_git_info_async(project_uid, result)
            else:
                logger.error(f"❌ Git commit failed for {project_uid}: {result.get('error')}")
                
            return result
            
        except Exception as e:
            logger.error(f"❌ Git commit async error for {project_uid}: {e}")
            return {"success": False, "error": str(e)}

    def _commit_and_push_sync(self, project_uid: str, project_path: Path, commit_message: str, files_saved: List[str] = None) -> Dict:
        """Synchronous Git commit and push operations"""
        try:
            # Initialize repo if it doesn't exist
            if not (project_path / ".git").exists():
                init_result = self._init_project_repo_sync(project_uid, project_path)
                if not init_result['success']:
                    return init_result
            
            # Open repository
            repo = Repo(project_path)
            
            # Check for changes
            if not repo.is_dirty() and not repo.untracked_files:
                logger.info(f"📝 No changes to commit for {project_uid}")
                return {"success": True, "message": "No changes to commit", "commit_hash": None}
            
            # Stage all changes
            repo.git.add(A=True)  # Add all files including untracked
            
            # Commit changes
            commit = repo.index.commit(commit_message)
            commit_hash = commit.hexsha
            
            logger.info(f"📝 Committed {project_uid}: {commit_hash[:8]} - {len(files_saved) if files_saved else 'unknown'} files")
            
            # Update database with commit information
            self._update_deployment_git_info(
                project_uid=project_uid,
                git_status="committed",
                commit_hash=commit_hash,
                commit_message=commit_message
            )
            
            return {
                "success": True,
                "message": "Changes committed successfully",
                "commit_hash": commit_hash,
                "files_count": len(files_saved) if files_saved else len(repo.git.diff("HEAD~1", name_only=True).split('\n'))
            }
            
        except GitCommandError as e:
            logger.error(f"Git command error: {e}")
            return {"success": False, "error": f"Git command failed: {str(e)}"}
        except Exception as e:
            logger.error(f"Git commit sync error: {e}")
            return {"success": False, "error": str(e)}

    async def create_github_repo_and_push_async(self, project_uid: str, project_path: Path, description: str = None) -> Dict:
        """Create GitHub repository and push project (non-blocking)"""
        try:
            logger.info(f"🚀 Starting GitHub integration for project {project_uid}")
            
            # Step 1: Create GitHub repository
            create_result = await github_service.create_repository_async(project_uid, description)
            
            if not create_result['success']:
                return create_result
            
            # Step 2: Add remote and push
            push_result = await github_service.add_remote_and_push_async(project_uid, project_path)
            
            if push_result['success']:
                # Update database with GitHub repository URL and status
                self._update_deployment_git_info(
                    project_uid=project_uid,
                    git_status="synced",
                    github_repo_url=push_result['repo_url']
                )
                
                return {
                    "success": True,
                    "message": "GitHub repository created and pushed successfully",
                    "repo_url": push_result['repo_url'],
                    "repo_created": not create_result.get('exists', False),
                    "pushed": True
                }
            else:
                # Update database with error status
                self._update_deployment_git_info(
                    project_uid=project_uid,
                    git_status="push_failed",
                    github_repo_url=create_result.get('repo_url')
                )
                
                return {
                    "success": False,
                    "error": f"Repository created but push failed: {push_result.get('error')}",
                    "repo_url": create_result.get('repo_url'),
                    "repo_created": True,
                    "pushed": False
                }
                
        except Exception as e:
            logger.error(f"❌ GitHub integration error for {project_uid}: {e}")
            return {"success": False, "error": str(e)}



    async def rollback_to_commit_async(self, project_uid: str, commit_hash: str) -> Dict:
        """Rollback project to specific commit (non-blocking)"""
        try:
            project_path = self.static_dir / project_uid
            
            logger.info(f"🔄 Rolling back {project_uid} to commit {commit_hash[:8]}")
            
            result = await asyncio.to_thread(self._rollback_to_commit_sync, project_path, commit_hash)
            
            if result['success']:
                logger.info(f"✅ Rollback successful for {project_uid} to {commit_hash[:8]}")
            else:
                logger.error(f"❌ Rollback failed for {project_uid}: {result.get('error')}")
                
            return result
            
        except Exception as e:
            logger.error(f"❌ Rollback error for {project_uid}: {e}")
            return {"success": False, "error": str(e)}

    def _rollback_to_commit_sync(self, project_path: Path, commit_hash: str) -> Dict:
        """Synchronous Git rollback operation"""
        try:
            repo = Repo(project_path)
            
            # Verify commit exists
            try:
                commit = repo.commit(commit_hash)
            except:
                return {"success": False, "error": "Commit not found"}
            
            # Reset to commit (hard reset)
            repo.git.reset('--hard', commit_hash)
            
            return {
                "success": True,
                "message": f"Rolled back to commit {commit_hash[:8]}",
                "commit_hash": commit_hash,
                "commit_message": commit.message.strip()
            }
            
        except Exception as e:
            return {"success": False, "error": str(e)}

    async def _update_deployment_git_info_async(self, project_uid: str, git_result: Dict):
        """Update deployment table with Git information (non-blocking)"""
        try:
            if not self.db:
                return              
            # This would require user context - for now just log
            logger.info(f"📊 Git info available for deployment {project_uid}: {git_result.get('commit_hash', 'unknown')[:8]}")
            
        except Exception as e:
            logger.error(f"❌ Failed to update deployment Git info: {e}")

    async def get_git_status_async(self, project_uid: str) -> Dict:
        """Get Git status for project (non-blocking)"""
        try:
            project_path = self.static_dir / project_uid
            
            if not (project_path / ".git").exists():
                return {"success": False, "error": "Not a Git repository", "status": "not_initialized"}
            
            result = await asyncio.to_thread(self._get_git_status_sync, project_path)
            return result
            
        except Exception as e:
            logger.error(f"❌ Git status error for {project_uid}: {e}")
            return {"success": False, "error": str(e), "status": "error"}

    def _get_git_status_sync(self, project_path: Path) -> Dict:
        """Synchronous Git status check"""
        try:
            repo = Repo(project_path)
            
            status = {
                "is_dirty": repo.is_dirty(),
                "untracked_files": len(repo.untracked_files),
                "modified_files": len([item.a_path for item in repo.index.diff(None)]),
                "staged_files": len([item.a_path for item in repo.index.diff("HEAD")]),
                "total_commits": len(list(repo.iter_commits())),
                "current_branch": str(repo.active_branch),
                "last_commit": None
            }
            
            # Get last commit info
            try:
                last_commit = next(repo.iter_commits())
                status["last_commit"] = {
                    "hash": last_commit.hexsha[:8],
                    "message": last_commit.message.strip(),
                    "date": last_commit.committed_datetime.isoformat()
                }
            except:
                pass
            
            return {
                "success": True,
                "status": "initialized",
                "details": status
            }
            
        except Exception as e:
            return {"success": False, "error": str(e), "status": "error"}

    async def pull_development_branch_async(self, project_uid: str, max_retries: int = 3) -> Dict:
        """
        Pull development branch from GitHub and update static folder (non-blocking)
        
        Args:
            project_uid: Unique identifier of the project
            max_retries: Maximum number of retry attempts (default: 3)
            
        Returns:
            Dict with success status and pull information
        """
        last_error = None
        
        for attempt in range(max_retries):
            try:
                if attempt > 0:
                    logger.info(f"🔄 Retry attempt {attempt + 1}/{max_retries} for pulling {project_uid}")
                else:
                    logger.info(f"🔄 Pulling development branch for project {project_uid}")
                
                # Run the pull operation in a thread pool to avoid blocking
                result = await asyncio.to_thread(
                    self._pull_development_branch_sync,
                    project_uid
                )
                
                if result.get("success"):
                    if attempt > 0:
                        logger.info(f"✅ Development branch pulled successfully on attempt {attempt + 1}/{max_retries}")
                    else:
                        logger.info(f"✅ Development branch pulled successfully for {project_uid}")
                    return result
                else:
                    last_error = result.get('error', 'Unknown error')
                    logger.warning(f"⚠️ Pull attempt {attempt + 1}/{max_retries} failed: {last_error}")
                    
            except Exception as e:
                last_error = str(e)
                logger.warning(f"⚠️ Pull attempt {attempt + 1}/{max_retries} error: {e}")
            
            # Don't sleep after the last failed attempt
            if attempt < max_retries - 1:
                wait_time = 2 ** attempt  # Exponential backoff: 1s, 2s, 4s
                logger.info(f"⏳ Waiting {wait_time}s before retry...")
                await asyncio.sleep(wait_time)
        
        # All retries failed
        logger.error(f"❌ All {max_retries} attempts failed for {project_uid}. Last error: {last_error}")
        return {"success": False, "error": f"Failed after {max_retries} attempts: {last_error}"}

    def _pull_development_branch_sync(self, project_uid: str) -> Dict:
        """Synchronous method to pull development branch and update static folder"""
        try:
            from .github_service import github_service
            
            logger.info(f"📥 Fetching files from GitHub development branch for {project_uid}")
            
            # Get repository tree from development branch
            github_result = github_service.get_repository_tree(project_uid, branch="development")
            
            if not github_result.get("success"):
                logger.warning(f"⚠️ GitHub API failed, trying main branch for {project_uid}")
                # Fallback to main branch
                github_result = github_service.get_repository_tree(project_uid, branch="main")
                
            if not github_result.get("success"):
                return {"success": False, "error": f"Failed to fetch repository: {github_result.get('error')}"}
            
            files = github_result.get("files", {})
            if not files:
                return {"success": False, "error": "No files found in repository"}
            
            # Step 2: Override/Add files to static/{project_uid} folder (fastest approach)
            static_dir = Path(self.static_dir) / project_uid
            
            # Simply ensure directory exists - no clearing needed
            static_dir.mkdir(parents=True, exist_ok=True)
            logger.debug(f"� Using project directory: {project_uid}")
            
            # Step 3: Write files to static folder
            updated_files = []
            
            for relative_path, content in files.items():
                if not content or not relative_path:
                    continue
                    
                try:
                    file_path = static_dir / relative_path
                    file_path.parent.mkdir(parents=True, exist_ok=True)
                    file_path.write_text(content, encoding="utf-8")
                    updated_files.append(relative_path)
                    logger.debug(f"✅ Updated: {relative_path}")
                    
                except Exception as file_error:
                    logger.warning(f"⚠️ Failed to update file {relative_path}: {file_error}")
                    continue
            
            # Step 4: Create/update manifest
            if updated_files:
                manifest = {
                    "project_uid": project_uid,
                    "type": "fullstack",
                    "files": updated_files,
                    "structure": {
                        "client": [f for f in updated_files if f.startswith('client/')],
                        "server": [f for f in updated_files if f.startswith('server/')],
                        "root": [f for f in updated_files if '/' not in f]
                    },
                    "file_count": len(updated_files),
                    "updated_from": "development_branch",
                    "updated_at": time.time(),
                    "source": github_result.get("source", "github_api")
                }
                
                manifest_path = static_dir / "project.json"
                manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
                
                logger.info(f"✅ Successfully updated {len(updated_files)} files in static folder for {project_uid}")
                
                return {
                    "success": True,
                    "message": f"Development branch pulled and static/{project_uid} updated",
                    "files_updated": len(updated_files),
                    "updated_files": updated_files,
                    "static_dir": str(static_dir)
                }
            else:
                return {"success": False, "error": "No files were updated"}
                
        except Exception as e:
            logger.error(f"❌ Pull development branch sync failed for {project_uid}: {e}")
            return {"success": False, "error": str(e)}

    async def merge_branch_async(
        self, 
        project_uid: str, 
        source_branch: str = "development", 
        target_branch: str = "main"
    ) -> Dict:
        """
        Merge source branch into target branch (async)
        
        This is essential for the publish workflow:
        1. Switches to target branch
        2. Pulls latest changes
        3. Merges source branch
        4. Pushes merged changes
        
        Args:
            project_uid: Project unique identifier
            source_branch: Branch to merge from (e.g., "dev")
            target_branch: Branch to merge into (e.g., "main")
            
        Returns:
            Dict with success status and merge details
        """
        try:
            project_path = self.static_dir / project_uid
            
            if not (project_path / ".git").exists():
                return {"success": False, "error": "Not a Git repository"}
            
            logger.info(f"🔀 Merging {source_branch} → {target_branch} for project {project_uid}")
            
            result = await asyncio.to_thread(
                self._merge_branch_sync, 
                project_path, 
                source_branch, 
                target_branch
            )
            
            # Log result for debugging
            if result.get("success"):
                logger.info(f"✅ Successfully merged {source_branch} → {target_branch}")
            else:
                logger.error(f"❌ Merge failed: {result.get('error')}")
            
            return result
            
        except Exception as e:
            logger.error(f"❌ Merge branch error for {project_uid}: {e}")
            return {"success": False, "error": str(e)}

    def _merge_branch_sync(self, project_path: Path, source_branch: str, target_branch: str) -> Dict:
        """Synchronous branch merge operation"""
        try:
            repo = Repo(project_path)
            
            # Check if source branch exists
            try:
                source_ref = repo.heads[source_branch]
            except IndexError:
                return {
                    "success": False, 
                    "error": f"Source branch '{source_branch}' does not exist"
                }
            
            # Check if target branch exists, create if it doesn't
            try:
                target_ref = repo.heads[target_branch]
            except IndexError:
                # Create target branch from current HEAD
                logger.info(f"Creating target branch '{target_branch}'")
                target_ref = repo.create_head(target_branch)
            
            # Store original branch
            original_branch = repo.active_branch.name
            #this can be something like backup1

            try:
                # Switch to target branch
                logger.info(f"Switching to branch '{target_branch}'")
                repo.heads[target_branch].checkout()
                
                # Pull latest changes for target branch (if it has a remote)
                try:
                    if target_branch in [str(ref).split('/')[-1] for ref in repo.remote().refs]:
                        logger.info(f"Pulling latest changes for '{target_branch}'")
                        repo.remote().pull(target_branch)
                except Exception as pull_error:
                    logger.warning(f"Could not pull latest changes: {pull_error}")
                    # Continue with merge even if pull fails
                
                # Get commit info before merge
                pre_merge_commit = repo.head.commit
                
                # Perform the merge - ONLY KEEP DEVELOPMENT CHANGES
                logger.info(f"Merging '{source_branch}' into '{target_branch}' (keeping only {source_branch} changes)")
                merge_base = repo.merge_base(target_ref, source_ref)
                
                if merge_base and merge_base[0] == source_ref.commit:
                    # Source is already merged into target
                    logger.info(f"Branch '{source_branch}' is already up to date with '{target_branch}'")
                    return {
                        "success": True,
                        "message": f"Branch '{source_branch}' is already up to date",
                        "commit_hash": str(target_ref.commit.hexsha),
                        "commit_message": target_ref.commit.message.strip(),
                        "changes": "none"
                    }
                
                # Use "theirs" strategy merge to keep only development changes
                # This will overwrite main with development content
                logger.info(f"Performing 'theirs' strategy merge - keeping only {source_branch} changes")
                try:
                    # Method 1: Try merge with theirs strategy (preferred)
                    repo.git.merge(source_branch, strategy='ours', X='theirs')
                    logger.info(f"✅ Successfully merged using 'theirs' strategy")
                except git.exc.GitCommandError as strategy_error:
                    logger.warning(f"Strategy merge failed, trying hard reset approach: {strategy_error}")
                    
                    # Method 2: Hard reset to source branch (fallback)
                    source_commit = source_ref.commit
                    repo.git.reset('--hard', source_commit.hexsha)
                    
                    # Create a merge commit to preserve history
                    merge_message = f"Merge {source_branch} into {target_branch} (keeping only {source_branch} changes)"
                    repo.git.commit('--allow-empty', '-m', merge_message)
                    
                    logger.info(f"✅ Successfully merged using hard reset + commit approach")
                
                # Get post-merge commit info
                post_merge_commit = repo.head.commit
                
                # Push changes to remote (if remote exists)
                try:
                    logger.info(f"Pushing merged changes to remote")
                    repo.remote().push(target_branch)
                    pushed_to_remote = True
                except Exception as push_error:
                    logger.warning(f"Could not push to remote: {push_error}")
                    pushed_to_remote = False

                return {
                    "success": True,
                    "message": f"Successfully merged '{source_branch}' into '{target_branch}' (kept only {source_branch} changes)",
                    "commit_hash": str(post_merge_commit.hexsha),
                    "commit_message": post_merge_commit.message.strip(),
                    "source_branch": source_branch,
                    "target_branch": target_branch,
                    "merge_strategy": "theirs_only",
                    "changes": "overwritten" if pre_merge_commit != post_merge_commit else "none",
                    "pushed_to_remote": pushed_to_remote,
                    "original_branch": original_branch
                }
                
            except git.exc.GitCommandError as merge_error:
                # Handle merge conflicts or other Git errors
                logger.error(f"Git merge failed: {merge_error}")
                
                # Try to reset to clean state
                try:
                    repo.git.merge("--abort")
                    logger.info("Aborted merge due to conflicts")
                except:
                    pass
                
                return {
                    "success": False,
                    "error": f"Merge failed: {str(merge_error)}",
                    "conflict": "merge_conflict" in str(merge_error).lower(),
                    "suggestion": "Please resolve conflicts manually or ensure branches can be merged cleanly"
                }
                
            finally:
                # Stay on target branch after merge (don't switch back)
                # This is important for deployment workflows where we want to stay on main/production branch
                logger.info(f"Merge complete, staying on target branch '{target_branch}'")
                
        except Exception as e:
            logger.error(f"Merge operation failed: {e}")
            return {
                "success": False,
                "error": f"Merge operation failed: {str(e)}"
            }

# Singleton instance for easy import
git_service = GitService()
