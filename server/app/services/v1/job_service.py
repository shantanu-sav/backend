"""
Minimal job service for internal tracking of context and generation workers.
"""
from datetime import datetime
from typing import Optional, Dict, Any
from sqlalchemy.orm import Session
from app.models.job import Job, JobType, JobStatus, CheckpointStatus
import logging

logger = logging.getLogger(__name__)


class JobService:
    """Minimal service for job tracking"""
    
    @staticmethod
    def create_job(
        db: Session,
        job_type: JobType,
        job_name: str,
        user_id: int,
        workspace_id: int,
        context_history_id: Optional[int] = None,
        chat_history_id: Optional[int] = None,
        project_id: Optional[int] = None,
        input_data: Optional[Dict[str, Any]] = None,
        description: Optional[str] = None
    ) -> Job:
        """
        Create a new job record.
        
        Args:
            db: Database session
            job_type: Type of job (JobType.CONTEXT or JobType.GENERATION)
            job_name: Human-readable job name
            user_id: User who initiated the job
            workspace_id: Workspace ID
            context_history_id: Optional context history reference
            chat_history_id: Optional chat history reference
            project_id: Optional project reference
            input_data: Optional input parameters as dict
            description: Optional description
            
        Returns:
            Created Job instance
        """
        try:
            job = Job(
                job_type=job_type,
                job_name=job_name,
                description=description,
                job_status=JobStatus.PENDING,
                checkpoint_status=CheckpointStatus.PENDING,
                user_id=user_id,
                workspace_id=workspace_id,
                context_history_id=context_history_id,
                chat_history_id=chat_history_id,
                project_id=project_id,
                input_data=input_data,
                checkpoints_history=[]
            )
            
            db.add(job)
            db.commit()
            db.refresh(job)
            
            logger.info(f"✅ Job created: {job.id} - {job_type.value} - {job_name}")
            return job
            
        except Exception as e:
            db.rollback()
            logger.error(f"❌ Failed to create job: {str(e)}")
            raise
    
    @staticmethod
    def start_job(db: Session, job_id: int) -> Job:
        """Mark job as running"""
        try:
            job = db.query(Job).filter(Job.id == job_id).first()
            if not job:
                raise ValueError(f"Job {job_id} not found")
            
            job.job_status = JobStatus.RUNNING
            job.started_at = datetime.utcnow()
            
            db.commit()
            db.refresh(job)
            
            logger.info(f"🚀 Job started: {job.id} - {job.job_name}")
            return job
            
        except Exception as e:
            db.rollback()
            logger.error(f"❌ Failed to start job {job_id}: {str(e)}")
            raise
    
    @staticmethod
    def start_checkpoint(
        db: Session,
        job_id: int,
        checkpoint_name: str
    ) -> Job:
        """
        Start a new checkpoint.
        
        Args:
            db: Database session
            job_id: Job ID
            checkpoint_name: Name of the checkpoint
            
        Returns:
            Updated Job instance
        """
        try:
            job = db.query(Job).filter(Job.id == job_id).first()
            if not job:
                raise ValueError(f"Job {job_id} not found")
            
            # Update current checkpoint
            job.current_checkpoint = checkpoint_name
            job.checkpoint_status = CheckpointStatus.RUNNING
            
            # Add to history - create new list to trigger SQLAlchemy update
            checkpoint_entry = {
                "checkpoint_name": checkpoint_name,
                "status": "running",
                "started_at": datetime.utcnow().isoformat(),
                "completed_at": None,
                "error": None
            }
            
            if job.checkpoints_history is None:
                job.checkpoints_history = [checkpoint_entry]
            else:
                # Create new list to ensure SQLAlchemy detects the change
                job.checkpoints_history = list(job.checkpoints_history) + [checkpoint_entry]
            
            db.commit()
            db.refresh(job)
            
            logger.debug(f"▶️  Checkpoint started: {job.id} - {checkpoint_name}")
            return job
            
        except Exception as e:
            db.rollback()
            logger.error(f"❌ Failed to start checkpoint {checkpoint_name} for job {job_id}: {str(e)}")
            raise
    
    @staticmethod
    def complete_checkpoint(
        db: Session,
        job_id: int,
        output: Optional[Dict[str, Any]] = None
    ) -> Job:
        """
        Mark current checkpoint as completed.
        
        Args:
            db: Database session
            job_id: Job ID
            output: Optional output data from checkpoint
            
        Returns:
            Updated Job instance
        """
        try:
            job = db.query(Job).filter(Job.id == job_id).first()
            if not job:
                raise ValueError(f"Job {job_id} not found")
            
            # Update checkpoint status
            job.checkpoint_status = CheckpointStatus.COMPLETED
            job.completed_checkpoints = (job.completed_checkpoints or 0) + 1
            
            # Update history - only modify the last checkpoint (O(1) operation)
            if job.checkpoints_history and len(job.checkpoints_history) > 0:
                # Create shallow copy of list for SQLAlchemy change detection
                history = list(job.checkpoints_history)
                last_checkpoint = history[-1]
                
                # Only update if it's actually running
                if last_checkpoint.get("status") == "running":
                    # Create new dict to avoid mutation issues
                    completed_checkpoint = dict(last_checkpoint)
                    completed_checkpoint["status"] = "completed"
                    completed_checkpoint["completed_at"] = datetime.utcnow().isoformat()
                    
                    # Calculate duration
                    if completed_checkpoint.get("started_at"):
                        started = datetime.fromisoformat(completed_checkpoint["started_at"])
                        duration_ms = int((datetime.utcnow() - started).total_seconds() * 1000)
                        completed_checkpoint["duration_ms"] = duration_ms
                    
                    if output:
                        completed_checkpoint["output"] = output
                    
                    # Replace last item
                    history[-1] = completed_checkpoint
                    job.checkpoints_history = history
            
            db.commit()
            db.refresh(job)
            
            logger.debug(f"✅ Checkpoint completed: {job.id} - {job.current_checkpoint}")
            return job
            
        except Exception as e:
            db.rollback()
            logger.error(f"❌ Failed to complete checkpoint for job {job_id}: {str(e)}")
            raise
    
    @staticmethod
    def fail_checkpoint(
        db: Session,
        job_id: int,
        error_message: str
    ) -> Job:
        """
        Mark current checkpoint as failed.
        
        Args:
            db: Database session
            job_id: Job ID
            error_message: Error description
            
        Returns:
            Updated Job instance
        """
        try:
            job = db.query(Job).filter(Job.id == job_id).first()
            if not job:
                raise ValueError(f"Job {job_id} not found")
            
            job.checkpoint_status = CheckpointStatus.FAILED
            job.failed_checkpoints = (job.failed_checkpoints or 0) + 1
            job.error_message = error_message
            
            # Update history
            if job.checkpoints_history and len(job.checkpoints_history) > 0:
                last_checkpoint = job.checkpoints_history[-1]
                last_checkpoint["status"] = "failed"
                last_checkpoint["completed_at"] = datetime.utcnow().isoformat()
                last_checkpoint["error"] = error_message
                
                # Trigger update
                job.checkpoints_history = job.checkpoints_history.copy()
            
            db.commit()
            db.refresh(job)
            
            logger.warning(f"⚠️  Checkpoint failed: {job.id} - {job.current_checkpoint} - {error_message}")
            return job
            
        except Exception as e:
            db.rollback()
            logger.error(f"❌ Failed to mark checkpoint as failed for job {job_id}: {str(e)}")
            raise
    
    @staticmethod
    def complete_job(
        db: Session,
        job_id: int,
        output_data: Optional[Dict[str, Any]] = None
    ) -> Job:
        """
        Mark job as completed successfully.
        
        Args:
            db: Database session
            job_id: Job ID
            output_data: Optional final output data
            
        Returns:
            Updated Job instance
        """
        try:
            job = db.query(Job).filter(Job.id == job_id).first()
            if not job:
                raise ValueError(f"Job {job_id} not found")
            
            job.job_status = JobStatus.COMPLETED
            job.completed_at = datetime.utcnow()
            
            if output_data:
                job.output_data = output_data
            
            db.commit()
            db.refresh(job)
            
            duration = (job.completed_at - job.started_at).total_seconds() if job.started_at else 0
            logger.info(f"✅ Job completed: {job.id} - {job.job_name} - Duration: {duration:.2f}s")
            return job
            
        except Exception as e:
            db.rollback()
            logger.error(f"❌ Failed to complete job {job_id}: {str(e)}")
            raise
    
    @staticmethod
    def fail_job(
        db: Session,
        job_id: int,
        error_message: str
    ) -> Job:
        """
        Mark job as failed.
        
        Args:
            db: Database session
            job_id: Job ID
            error_message: Error description
            
        Returns:
            Updated Job instance
        """
        try:
            job = db.query(Job).filter(Job.id == job_id).first()
            if not job:
                raise ValueError(f"Job {job_id} not found")
            
            job.job_status = JobStatus.FAILED
            job.completed_at = datetime.utcnow()
            job.error_message = error_message
            
            db.commit()
            db.refresh(job)
            
            logger.error(f"❌ Job failed: {job.id} - {job.job_name} - {error_message}")
            return job
            
        except Exception as e:
            db.rollback()
            logger.error(f"❌ Failed to mark job {job_id} as failed: {str(e)}")
            raise
    
    @staticmethod
    def cancel_job(db: Session, job_id: int) -> Job:
        """Mark job as cancelled"""
        try:
            job = db.query(Job).filter(Job.id == job_id).first()
            if not job:
                raise ValueError(f"Job {job_id} not found")
            
            job.job_status = JobStatus.CANCELLED
            job.completed_at = datetime.utcnow()
            
            db.commit()
            db.refresh(job)
            
            logger.info(f"⚠️  Job cancelled: {job.id} - {job.job_name}")
            return job
            
        except Exception as e:
            db.rollback()
            logger.error(f"❌ Failed to cancel job {job_id}: {str(e)}")
            raise
