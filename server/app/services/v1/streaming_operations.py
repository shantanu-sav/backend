"""
Checkpoint operations for streaming service.
Separates retryable operations from main streaming logic for better maintainability.
"""

import logging
import json
import asyncio
import subprocess
from pathlib import Path
from typing import Dict, List, Tuple, Optional, AsyncGenerator
from datetime import datetime

from app.core.constants import STATIC_FILES_PATH, GITHUB_REPO_PREFIX
from app.core.config import settings
from app.services.v1.session_service import SessionService
from app.schemas.v1.session import CheckpointStatus
from app.services.v1.git_service import git_service
from app.services.v1.ai_log_service import log_ai_api_call
from app.utils.model_manager import ModelManager
from app.prompts.v1.test_error_extractor_prompt import get_test_error_extraction_prompt
from app.prompts.v1.dev_mode_detection import SYSTEM_PROMPT
from deployment.vcl.robust_vercel_deployer import VercelDeployer

logger = logging.getLogger(__name__)


class StreamingOperations:
    """
    Checkpoint operations for streaming service with retry support.
    
    Each method here can be wrapped with execute_checkpoint_with_retry() for:
    - Automatic retry on failure
    - Checkpoint status tracking
    - Error recovery
    """
    
    @staticmethod
    async def check_backend_required(
        user_prompt: str, 
        preferred_model: str = "openai",
        db = None,
        user_id: int = None,
        project_uid: str = None
    ) -> bool:
        """Check if user prompt requires backend features."""
        try:
            logger.info(f"🔍 Analyzing prompt for backend requirements...")
            full_prompt = f"{SYSTEM_PROMPT}\n\nUser Prompt:\n{user_prompt}\n\nAnalyze and return ONLY 'true' or 'false'."
            
            model_manager = ModelManager()
            # Run in thread to avoid blocking the async event loop (sync HTTP call)
            response, metadata = await asyncio.to_thread(model_manager.query_model_question, prompt=full_prompt, model_type=preferred_model)
            
            # Clean response and parse boolean (expect exact 'true' or 'false')
            cleaned_response = response.strip().lower()
            
            # Parse response - expecting exact 'true' or 'false'
            if cleaned_response == 'true':
                requires_backend = True
            elif cleaned_response == 'false':
                requires_backend = False
            else:
                # Fallback: try to extract true/false if model didn't follow format exactly
                if 'true' in cleaned_response:
                    requires_backend = True
                    logger.warning(f"⚠️ Non-standard response detected: '{cleaned_response}', extracted True")
                elif 'false' in cleaned_response:
                    requires_backend = False
                    logger.warning(f"⚠️ Non-standard response detected: '{cleaned_response}', extracted False")
                else:
                    logger.error(f"❌ Invalid response: '{cleaned_response}', defaulting to False (frontend-only)")
                    requires_backend = True
            
            # Log the AI call for dev mode detection
            if db and user_id:
                try:
                    log_ai_api_call(
                        db=db,
                        user_id=user_id,
                        ai_provider=metadata.get("provider", preferred_model),
                        model=metadata.get("model_name", "gpt-4"),
                        prompt_type="website_generation",
                        execution_seconds=metadata.get("execution_time", 0.0),
                        input_tokens=metadata.get("input_tokens"),
                        output_tokens=metadata.get("output_tokens"),
                        project_uid=project_uid
                    )
                except Exception as log_error:
                    logger.warning(f"⚠️ Failed to log AI call for dev mode detection: {log_error}")
            
            logger.info(f"✅ Detection complete: requires_backend={requires_backend} (response: '{cleaned_response}')")
            return requires_backend
        except Exception as e:
            logger.error(f"❌ Dev mode detection failed: {e}", exc_info=True)
            return False

    @staticmethod
    def get_dev_mode_event(project_uid: str) -> dict:
        """Generate SSE event for dev mode notification."""
        return {
            "event": "devmode",
            "data": {
                "message": (
                    "🔧 Dev Mode Required\n\n"
                    "I've detected that you requested backend features, but Dev Mode is currently disabled. "
                    "I'll create a fully functional frontend application using localStorage for data persistence.\n\n"
                    "To add backend features like:\n"
                    "• PostgreSQL database\n"
                    "• FastAPI server\n"
                    "• User authentication system\n"
                    "• API endpoints\n\n"
                    "Please enable Dev Mode in your settings. This will unlock full-stack capabilities including "
                    "database storage, server-side logic, and authentication."
                ),
                "project_uid": project_uid,
                "requires_dev_mode": True
            }
        }
    
    @staticmethod
    async def file_save_operation(files_dict: Dict[str, str], project_uid: str) -> Tuple[Path, List[str]]:
        """
        Save generated files to disk with proper directory structure.
        
        Args:
            files_dict: Dictionary of {relative_path: content}
            project_uid: Project unique identifier
            
        Returns:
            Tuple of (project_path, saved_files_list)
            
        Raises:
            Exception: If file saving fails
        """
        try:
            base_dir = Path(STATIC_FILES_PATH) / project_uid
            base_dir.mkdir(parents=True, exist_ok=True)

            # Create upload directories for images
            files_dir_public = base_dir / "files" / "public" / "images"
            files_dir_public.mkdir(parents=True, exist_ok=True)

            files_dir_private = base_dir / "files" / "private" / "images"
            files_dir_private.mkdir(parents=True, exist_ok=True)

            if not base_dir.exists():
                raise ValueError(f"Failed to create base directory: {base_dir}")
            
            saved_files = []
            
            logger.info(f"💾 Saving {len(files_dict)} files for project {project_uid}")
            
            for relative_path, content in files_dict.items():
                if not content or not relative_path:
                    logger.warning(f"Skipping empty file: {relative_path}")
                    continue
                    
                # Create full file path
                file_path = base_dir / relative_path
                
                # Create parent directories
                file_path.parent.mkdir(parents=True, exist_ok=True)
                
                # Write file content
                file_path.write_text(content, encoding="utf-8")
                saved_files.append(relative_path)
                logger.debug(f"✅ Saved: {relative_path}")
            
            if not saved_files:
                raise ValueError(f"No files saved for project {project_uid}")
            
            # Create manifest file
            manifest = {
                "project_uid": project_uid,
                "type": "fullstack",
                "files": saved_files,
                "structure": {
                    "client": [f for f in saved_files if f.startswith('client/')],
                    "server": [f for f in saved_files if f.startswith('server/')],
                    "root": [f for f in saved_files if '/' not in f]
                },
                "file_count": len(saved_files),
                "created_at": datetime.utcnow().isoformat()
            }
            
            manifest_path = base_dir / "project.json"
            manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
            
            logger.info(f"✅ Saved {len(saved_files)} files to {base_dir}")
            
            return base_dir, saved_files
            
        except Exception as e:
            logger.error(f"❌ File save operation failed for {project_uid}: {e}")
            raise

    @staticmethod
    async def git_commit_operation(
        project_uid: str, 
        project_path: Path, 
        saved_files: List[str]
    ) -> Dict:
        """
        Initialize Git repository and commit changes.
        
        Args:
            project_uid: Project unique identifier
            project_path: Path to project directory
            saved_files: List of saved file paths
            
        Returns:
            Dict with commit result
            
        Raises:
            Exception: If Git operations fail
        """
        try:
            logger.info(f"🔄 Git commit operation started for {project_uid}")
            
            # Initialize repository if needed
            init_result = await git_service.init_project_repo_async(project_uid, project_path)
            
            if not init_result['success']:
                error_msg = f"Git init failed: {init_result.get('error')}"
                logger.error(f"❌ {error_msg}")
                raise RuntimeError(error_msg)
            
            # Commit changes
            commit_result = await git_service.commit_and_push_async(
                project_uid, 
                saved_files, 
                f"VibeBuilder auto-save: {len(saved_files)} files updated"
            )
            
            if not commit_result['success']:
                error_msg = f"Git commit failed: {commit_result.get('error')}"
                logger.error(f"❌ {error_msg}")
                raise RuntimeError(error_msg)
            
            commit_hash = commit_result.get('commit_hash', 'unknown')
            logger.info(f"✅ Git commit successful: {commit_hash[:8] if commit_hash else 'no-changes'}")
            
            return commit_result
            
        except Exception as e:
            logger.error(f"❌ Git commit operation failed for {project_uid}: {e}")
            raise

    @staticmethod
    async def git_commit_with_checkpoint(
        project_uid: str, 
        project_path: Path, 
        saved_files: List[str]
    ) -> Dict:
        """
        Git commit operation with checkpoint tracking.
        Handles checkpoint status updates automatically.
        
        Args:
            project_uid: Project unique identifier
            project_path: Path to project directory
            saved_files: List of saved file paths
            
        Returns:
            Dict with commit result
        """
        try:
            # Publish git_commit PROCESSING checkpoint
            await SessionService.update_checkpoint(
                project_uid=project_uid,
                checkpoint_name="git_commit",
                status=CheckpointStatus.PROCESSING,
                message="Committing code to Git...",
                job_type="generation"
            )
            
            # Execute Git commit operation
            commit_result = await StreamingOperations.git_commit_operation(
                project_uid, 
                project_path, 
                saved_files
            )
            
            commit_hash = commit_result.get('commit_hash', 'unknown')
            
            # Mark git_commit as COMPLETED
            await SessionService.update_checkpoint(
                project_uid=project_uid,
                checkpoint_name="git_commit",
                status=CheckpointStatus.COMPLETED,
                message=f"Committed: {commit_hash[:8] if commit_hash else 'no-changes'}",
                job_type="generation"
            )
            
            logger.info(f"✅ Git commit with checkpoint successful for {project_uid}")
            return commit_result
            
        except Exception as e:
            logger.error(f"❌ Git commit failed for {project_uid}: {e}")
            await SessionService.update_checkpoint(
                project_uid=project_uid,
                checkpoint_name="git_commit",
                status=CheckpointStatus.FAILED,
                message=f"Commit failed: {str(e)}",
                job_type="generation"
            )
            raise

    @staticmethod
    async def github_deployment_operation(
        project_uid: str, 
        project_path: Path, 
        saved_files: List[str]
    ) -> Dict:
        """
        Create GitHub repository and push code.
        
        Args:
            project_uid: Project unique identifier
            project_path: Path to project directory
            saved_files: List of saved file paths
            
        Returns:
            Dict with GitHub deployment result
            
        Raises:
            Exception: If GitHub operations fail
        """
        try:
            logger.info(f"🌐 GitHub deployment operation started for {project_uid}")
            
            # Create GitHub repo and push
            github_result = await git_service.create_github_repo_and_push_async(
                project_uid, 
                project_path,
                f"VibeBuilder project: {project_uid} - {len(saved_files)} files"
            )
            
            if not github_result['success']:
                error_msg = f"GitHub deployment failed: {github_result.get('error')}"
                logger.error(f"❌ {error_msg}")
                raise RuntimeError(error_msg)
            
            logger.info(f"✅ GitHub deployment successful: {github_result['repo_url']}")
            
            return github_result
            
        except Exception as e:
            logger.error(f"❌ GitHub deployment operation failed for {project_uid}: {e}")
            raise

    @staticmethod
    async def github_push_with_checkpoint(
        project_uid: str, 
        project_path: Path, 
        saved_files: List[str]
    ) -> Dict:
        """
        GitHub push operation with checkpoint tracking.
        Pushes code to GitHub repository (NOT deployment).
        
        Args:
            project_uid: Project unique identifier
            project_path: Path to project directory
            saved_files: List of saved file paths
            
        Returns:
            Dict with GitHub push result
        """
        try:
            # Publish git_commit PROCESSING checkpoint
            await SessionService.update_checkpoint(
                project_uid=project_uid,
                checkpoint_name="git_commit",
                status=CheckpointStatus.PROCESSING,
                message="Pushing to GitHub...",
                job_type="generation"
            )
            
            # Execute GitHub Push operation (Git push only, NOT deployment)
            github_result = await StreamingOperations.github_deployment_operation(
                project_uid, 
                project_path, 
                saved_files
            )
            
            # Mark git_commit as COMPLETED
            await SessionService.update_checkpoint(
                project_uid=project_uid,
                checkpoint_name="git_commit",
                status=CheckpointStatus.COMPLETED,
                message=f"Successfully Pushed or Committed",
                job_type="generation"
            )
            
            logger.info(f"✅ GitHub push successful for {project_uid}")
            return github_result
            
        except Exception as e:
            logger.warning(f"⚠️ GitHub push failed for {project_uid}: {e}")
            await SessionService.update_checkpoint(
                project_uid=project_uid,
                checkpoint_name="git_commit",
                status=CheckpointStatus.FAILED,
                message=f"Push failed: {str(e)}",
                job_type="generation"
            )
            raise

    @staticmethod
    async def vercel_deployment_operation(
        project_uid: str, 
        project_path: Path,
        env_vars: Dict[str, str] = None
    ) -> Dict:
        """
        Deploy to Vercel hosting platform with checkpoint tracking.
        
        Args:
            project_uid: Project unique identifier
            project_path: Path to project directory
            env_vars: Optional environment variables to set before deployment (e.g., {'VITE_API_URL': 'https://...'})
            
        Returns:
            Dict with Vercel deployment result
            
        Raises:
            Exception: If Vercel deployment fails
        """
        try:
            logger.info(f"🚀 Vercel deployment operation started for {project_uid}")
            
            # Mark deployment as PROCESSING
            await SessionService.update_checkpoint(
                project_uid=project_uid,
                checkpoint_name="deployment",
                status=CheckpointStatus.PROCESSING,
                message="Deploying to Vercel...",
                job_type="generation"
            )
            
            # Initialize Vercel deployer
            vercel_deployer = VercelDeployer(
                token=settings.vercel_token, 
                team_id=settings.vercel_team_id
            )
            
            # Set environment variables if provided (only for development branch)
            if env_vars:
                logger.info(f"🔧 Setting {len(env_vars)} environment variable(s) for {project_uid} (development branch only)")
                project_name = f"{GITHUB_REPO_PREFIX}{project_uid}"
                
                for key, value in env_vars.items():
                    try:
                        vercel_deployer.upsert_environment_variable(
                            project_name=project_name,
                            key=key,
                            value=value,
                            target=["preview"]  # Only set for preview (development) deployments
                        )
                        logger.info(f"✅ Set environment variable: {key} (development branch)")
                    except Exception as env_err:
                        logger.error(f"❌ Failed to set environment variable {key}: {env_err}")
                        # Don't fail deployment if env var setting fails - log and continue
            
            # Deploy to Vercel
            vercel_result = vercel_deployer.deploy(
                project_name=f"{GITHUB_REPO_PREFIX}{project_uid}",
                repo_path=project_path,
                target="preview",
                framework=None,
                root_directory="client",
                wait_for_completion=True
            )
            
            if not vercel_result or vercel_result.get('status') != 'READY':
                status = vercel_result.get('status', 'UNKNOWN') if vercel_result else 'NO_RESULT'
                error_logs = vercel_result.get('build_errors') if vercel_result else 'No error logs available'
                
                # Include build errors in exception so frontend receives them
                error_msg = f"Vercel deployment failed with status: {status}\n\nBuild Errors:\n{error_logs}"
                logger.error(f"❌ {error_msg}")
                
                # Mark deployment as FAILED
                await SessionService.update_checkpoint(
                    project_uid=project_uid,
                    checkpoint_name="deployment",
                    status=CheckpointStatus.FAILED,
                    message=f"Deployment failed: {status}",
                    job_type="generation"
                )
                raise RuntimeError(error_msg)
            
            app_url = vercel_result.get('final_url')
            logger.info(f"✅ Vercel deployment successful: {app_url}")
            
            # Mark deployment as COMPLETED
            await SessionService.update_checkpoint(
                project_uid=project_uid,
                checkpoint_name="deployment",
                status=CheckpointStatus.COMPLETED,
                message=f"Successfully deployed",
                job_type="generation"
            )
            
            return vercel_result
            
        except Exception as e:
            logger.error(f"❌ Vercel deployment operation failed for {project_uid}: {e}")
            # Mark deployment as FAILED if not already marked
            await SessionService.update_checkpoint(
                project_uid=project_uid,
                checkpoint_name="deployment",
                status=CheckpointStatus.FAILED,
                message=f"Deployment error: {str(e)}",
                job_type="generation"
            )
            raise

    @staticmethod
    async def recover_generation_state(project_uid: str) -> Optional[Dict]:
        """
        Recover generation state from previous run when resuming.
        
        Used when resuming from checkpoint failure to reconstruct state:
        - Load saved files from disk
        - Read manifest
        - Reconstruct project context
        
        Args:
            project_uid: Project unique identifier
            
        Returns:
            Dict with recovered state or None if no state found:
            {
                "files": {...},  # Dictionary of file paths and contents
                "project_path": Path,
                "saved_files": [...],  # List of file paths
                "file_count": int,
                "manifest": {...}  # Full manifest data
            }
        """
        try:
            logger.info(f"🔄 Attempting to recover state for {project_uid}")
            
            # Check if project directory exists
            base_dir = Path(STATIC_FILES_PATH) / project_uid
            if not base_dir.exists():
                logger.warning(f"⚠️ No project directory found for {project_uid}")
                return None
            
            # Check manifest file
            manifest_path = base_dir / "project.json"
            if not manifest_path.exists():
                logger.warning(f"⚠️ No manifest found for {project_uid}")
                return None
            
            # Load manifest
            manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
            
            # Load saved files
            files = {}
            saved_files = manifest.get("files", [])
            
            for file_item in saved_files:
                # Handle both dict format {"path": "...", "type": "..."} and string format
                if isinstance(file_item, dict):
                    file_path = file_item.get("path", "")
                else:
                    file_path = file_item
                
                if not file_path:
                    continue
                    
                full_path = base_dir / file_path
                if full_path.exists():
                    try:
                        files[file_path] = full_path.read_text(encoding="utf-8")
                    except Exception as e:
                        logger.warning(f"⚠️ Could not read file {file_path}: {e}")
                        continue
                else:
                    logger.warning(f"⚠️ File not found: {file_path}")
            
            recovered_state = {
                "files": files,
                "project_path": base_dir,
                "saved_files": saved_files,
                "file_count": len(files),
                "manifest": manifest,
                "project_uid": project_uid  # Add project_uid for test validation
            }
            
            logger.info(f"✅ Recovered state: {len(files)} files, path: {base_dir}")
            
            return recovered_state
            
        except Exception as e:
            logger.error(f"❌ Failed to recover state for {project_uid}: {e}")
            return None

    @staticmethod
    async def validate_checkpoint_state(
        project_uid: str, 
        checkpoint_name: str
    ) -> Dict[str, bool]:
        """
        Validate that checkpoint has completed successfully and its artifacts exist.
        
        Args:
            project_uid: Project unique identifier
            checkpoint_name: Name of checkpoint to validate
            
        Returns:
            Dict with validation results:
            {
                "valid": bool,
                "exists": bool,
                "message": str
            }
        """
        try:
            base_dir = Path(STATIC_FILES_PATH) / project_uid
            
            if checkpoint_name == "file_saved":
                # Validate files exist on disk
                manifest_path = base_dir / "project.json"
                if manifest_path.exists():
                    manifest = json.loads(manifest_path.read_text())
                    file_count = manifest.get("file_count", 0)
                    return {
                        "valid": file_count > 0,
                        "exists": True,
                        "message": f"Found {file_count} saved files"
                    }
                else:
                    return {
                        "valid": False,
                        "exists": False,
                        "message": "No manifest found"
                    }
            
            elif checkpoint_name == "git_commit":
                # Validate Git repository exists
                git_dir = base_dir / ".git"
                if git_dir.exists():
                    return {
                        "valid": True,
                        "exists": True,
                        "message": "Git repository initialized"
                    }
                else:
                    return {
                        "valid": False,
                        "exists": False,
                        "message": "Git repository not found"
                    }
            
            elif checkpoint_name == "deployment":
                # Validate GitHub deployment
                # This would check session checkpoints for deployment status
                session = await SessionService.get_session(project_uid)
                if session and session.checkpoints:
                    deployment_checkpoint = session.checkpoints.get("website_generation", {}).get("deployment", {})
                    status = deployment_checkpoint.get("status")
                    return {
                        "valid": status == CheckpointStatus.COMPLETED.value,
                        "exists": True,
                        "message": f"Deployment status: {status}"
                    }
                else:
                    return {
                        "valid": False,
                        "exists": False,
                        "message": "No session found"
                    }
            
            else:
                return {
                    "valid": False,
                    "exists": False,
                    "message": f"Unknown checkpoint: {checkpoint_name}"
                }
                
        except Exception as e:
            logger.error(f"❌ Checkpoint validation failed: {e}")
            return {
                "valid": False,
                "exists": False,
                "message": f"Validation error: {str(e)}"
            }
    
    @staticmethod
    async def get_fly_deployment_logs(
        fly_app_name: str,
        project_uid: str
    ) -> Dict[str, str]:
        """
        Fetch Fly.io logs in format compatible with extract_test_errors_operation.
        
        Args:
            fly_app_name: Fly.io app name
            project_uid: Project UID
            
        Returns:
            Dict with 'stdout' and 'stderr' keys
        """
        try:
            logger.info(f"🔍 Fetching Fly.io logs for {fly_app_name}")
            
            cmd = ["fly", "logs", "--app", fly_app_name, "--no-tail"]
            env = {**subprocess.os.environ, "FLY_API_TOKEN": settings.fly_api_token}
            
            process = await asyncio.create_subprocess_exec(
                *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, env=env
            )
            
            stdout, stderr = await process.communicate()
            stdout_text = stdout.decode('utf-8', errors='ignore')
            stderr_text = stderr.decode('utf-8', errors='ignore')
            
            # Get last 100 lines
            lines = stdout_text.strip().split('\n')
            recent = '\n'.join(lines[-100:]) if len(lines) > 100 else stdout_text
            
            logger.info(f"✅ Retrieved Fly logs ({len(recent)} chars)")
            return {"stdout": recent, "stderr": stderr_text}
                
        except Exception as e:
            logger.error(f"❌ Failed to fetch Fly logs: {e}", exc_info=True)
            return {"stdout": "", "stderr": f"Error: {str(e)}"}
    
    @staticmethod
    async def extract_test_errors_operation(
        test_result: Dict,
        project_uid: str,
        db = None,
        user_id: int = None
    ) -> Optional[Dict]:
        """
        Extract clean, structured error information from raw test output using LLM.
        
        Args:
            test_result: Test result dictionary with stdout/stderr
            project_uid: Project unique identifier
            db: Database session for logging
            user_id: User ID for AI call logging
            
        Returns:
            Dict with structured error data or None if extraction fails
        """
        try:
            logger.info(f"🧠 Extracting clean error information using LLM...")
            
            stdout = test_result.get('stdout', '')
            stderr = test_result.get('stderr', '')
            
            # Create extraction prompt
            extraction_prompt = get_test_error_extraction_prompt(stdout, stderr)
            
            # Use OpenAI for fast, structured extraction
            model_manager = ModelManager()
            cleaned_error_json, extraction_metadata = model_manager.query_model_question(
                prompt=extraction_prompt,
                model_type="openai"
            )
            
            # Parse JSON response
            try:
                cleaned_error_data = json.loads(cleaned_error_json)
                logger.info(f"✅ Error extraction successful: {cleaned_error_data.get('error_summary', 'N/A')}")
                
                # Log the extraction AI call
                if db and user_id:
                    log_ai_api_call(
                        db=db,
                        user_id=user_id,
                        ai_provider=extraction_metadata.get("provider", "openai"),
                        model=extraction_metadata.get("model_name", "gpt-4"),
                        prompt_type="test_error_extraction",
                        execution_seconds=extraction_metadata.get("execution_time", 0.0),
                        input_tokens=extraction_metadata.get("input_tokens"),
                        output_tokens=extraction_metadata.get("output_tokens"),
                        project_uid=project_uid
                    )
                
                return cleaned_error_data
                
            except json.JSONDecodeError as parse_err:
                logger.warning(f"⚠️ Failed to parse LLM JSON: {parse_err}")
                logger.warning(f"   Raw response: {cleaned_error_json[:200]}...")
                return None
                
        except Exception as extract_err:
            logger.error(f"❌ Error extraction failed: {extract_err}", exc_info=True)
            return None


# Singleton instance for easy import
streaming_operations = StreamingOperations()
