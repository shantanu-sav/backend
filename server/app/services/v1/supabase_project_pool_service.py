"""
Supabase Project Pool Management Service

This module provides methods for managing the pool of pre-created Supabase projects
"""

import logging
import time
import secrets
import string
import base64
from typing import Dict, List, Optional, Any
from sqlalchemy.orm import Session
from sqlalchemy import func
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from cryptography.hazmat.backends import default_backend

from app.models.supabase_project_pool import SupabaseProjectPool
from app.services.v1.supabase_db_service import SupabaseDBService, SupabaseAPIError
from app.core.config import settings

logger = logging.getLogger(__name__)

# Lazy initialization for Fernet cipher
_fernet_cipher = None


def _get_fernet_cipher() -> Fernet:
    """Get or create the Fernet cipher instance (lazy initialization)"""
    global _fernet_cipher
    if _fernet_cipher is None:
        # Use PBKDF2 to derive a key from the secret key
        kdf = PBKDF2HMAC(
            algorithm=hashes.SHA256(),
            length=32,
            salt=b'supabase_api_keys_salt',  # Fixed salt for consistent key generation
            iterations=100000,
            backend=default_backend()
        )
        key = base64.urlsafe_b64encode(kdf.derive(settings.secret_key.encode()))
        _fernet_cipher = Fernet(key)
    return _fernet_cipher


class SupabaseProjectPoolService:
    """Service class for managing Supabase project pool operations"""
    
    def __init__(self, supabase_db_service):
        """
        Initialize the pool service with a SupabaseDBService instance
        
        Args:
            supabase_db_service: Instance of SupabaseDBService for creating projects
        """
        self.supabase_service = supabase_db_service
    
    @staticmethod
    def encrypt_api_keys(api_keys: Dict[str, str]) -> Dict[str, str]:
        """
        Encrypt API keys using Fernet (symmetric encryption)
        
        Args:
            api_keys (dict): Dictionary of API keys to encrypt
                           Format: {"development": "<key>", "main": "<key>"}
        
        Returns:
            Dict with encrypted API keys
        """
        cipher = _get_fernet_cipher()
        encrypted_keys = {}
        for branch, key in api_keys.items():
            if key:
                # Encrypt the key
                encrypted_keys[branch] = cipher.encrypt(key.encode()).decode()
                logger.info(f"API key for branch '{branch}' encrypted successfully")
            else:
                encrypted_keys[branch] = None
                logger.warning(f"No API key provided for branch '{branch}'")
        return encrypted_keys
    
    @staticmethod
    def decrypt_api_keys(encrypted_keys: Dict[str, str]) -> Dict[str, str]:
        """
        Decrypt API keys using Fernet
        
        Args:
            encrypted_keys (dict): Dictionary of encrypted API keys
                                  Format: {"development": "<encrypted_key>", "main": "<encrypted_key>"}
        
        Returns:
            Dict with decrypted API keys
        """
        cipher = _get_fernet_cipher()
        decrypted_keys = {}
        for branch, encrypted_key in encrypted_keys.items():
            if encrypted_key:
                try:
                    # Decrypt the key
                    decrypted_keys[branch] = cipher.decrypt(encrypted_key.encode()).decode()
                    logger.info(f"API key for branch '{branch}' decrypted successfully")
                except Exception as e:
                    logger.error(f"Failed to decrypt API key for branch '{branch}': {str(e)}")
                    decrypted_keys[branch] = None
            else:
                decrypted_keys[branch] = None
                logger.warning(f"No encrypted API key provided for branch '{branch}'")
        return decrypted_keys
    
    def add_project_to_pool(self, db: Session, supabase_project_id: Dict[str, str], 
                           supabase_project_name: str, connection_config: Dict[str, str],
                           api_keys: Dict[str, str]) -> SupabaseProjectPool:
        """
        Add a Supabase project to the pool
        
        Args:
            db (Session): Database session
            supabase_project_id (dict): Supabase project identifiers for both branches
                                       Format: {"development": "<dev_id>", "main": "<main_id>"}
            supabase_project_name (str): Human-readable project name
            connection_config (dict): Connection URIs for development and main branches
                                     Format: {"development": "<uri>", "main": "<uri>"}
            api_keys (dict): API keys for development and main branches
                            Format: {"development": "<dev_key>", "main": "<main_key>"}
        
        Returns:
            SupabaseProjectPool: The created pool entry
        """
        # Encrypt API keys before storing
        encrypted_api_keys = self.encrypt_api_keys(api_keys)
        
        # Create new pool entry
        pool_entry = SupabaseProjectPool(
            supabase_project_id=supabase_project_id,
            supabase_project_name=supabase_project_name,
            connection_config=connection_config,
            api_keys=encrypted_api_keys,
            project_uid=None  # Not allocated yet
        )
        
        db.add(pool_entry)
        db.commit()
        db.refresh(pool_entry)
        
        logger.info(f"Added Supabase project to pool: main={supabase_project_id.get('main')}, dev={supabase_project_id.get('development')}")
        return pool_entry
    
    def get_unallocated_project(self, db: Session) -> Optional[SupabaseProjectPool]:
        """
        Get an unallocated Supabase project from the pool
        
        Args:
            db (Session): Database session
            
        Returns:
            SupabaseProjectPool or None: An unallocated project if available
        """
        project = db.query(SupabaseProjectPool).filter(
            SupabaseProjectPool.project_uid.is_(None)
        ).order_by(SupabaseProjectPool.created_at).first()
        
        if project:
            logger.info(f"Found unallocated project: {project.supabase_project_id}")
        else:
            logger.warning("No unallocated projects available in pool")
        
        return project
    
    def allocate_project_to_backend(self, db: Session, project_uid: str) -> Optional[SupabaseProjectPool]:
        """
        Allocate an unallocated Supabase project to a backend project
        
        Args:
            db (Session): Database session
            project_uid (str): Backend project UID to allocate to
            
        Returns:
            SupabaseProjectPool or None: The allocated project if successful
            
        Raises:
            ValueError: If no unallocated projects are available
        """
        # Get an unallocated project
        project = self.get_unallocated_project(db)
        
        if not project:
            raise ValueError("No unallocated Supabase projects available in pool")
        
        # Allocate it
        project.project_uid = project_uid
        project.allocated_at = func.now()
        
        db.commit()
        db.refresh(project)
        
        logger.info(f"Allocated project {project.supabase_project_id} to backend project {project_uid}")
        return project
    
    def get_project_by_backend_uid(self, db: Session, project_uid: str) -> Optional[SupabaseProjectPool]:
        """
        Get the Supabase project allocated to a specific backend project
        
        Args:
            db (Session): Database session
            project_uid (str): Backend project UID
            
        Returns:
            SupabaseProjectPool or None: The allocated project if found
        """
        project = db.query(SupabaseProjectPool).filter(
            SupabaseProjectPool.project_uid == project_uid
        ).first()
        
        if project:
            logger.info(f"Found Supabase project {project.supabase_project_id} for backend project {project_uid}")
        else:
            logger.warning(f"No Supabase project found for backend project {project_uid}")
        
        return project
    
    def get_all_pool_projects(self, db: Session, allocated: Optional[bool] = None) -> List[SupabaseProjectPool]:
        """
        Get all projects from the pool with optional filtering
        
        Args:
            db (Session): Database session
            allocated (bool, optional): Filter by allocation status
                                       None = all projects
                                       True = only allocated
                                       False = only unallocated
        
        Returns:
            List of SupabaseProjectPool entries
        """
        query = db.query(SupabaseProjectPool)
        
        if allocated is True:
            query = query.filter(SupabaseProjectPool.project_uid.isnot(None))
        elif allocated is False:
            query = query.filter(SupabaseProjectPool.project_uid.is_(None))
        
        projects = query.order_by(SupabaseProjectPool.created_at).all()
        logger.info(f"Retrieved {len(projects)} projects from pool (allocated={allocated})")
        
        return projects
    
    def get_pool_status(self, db: Session) -> Dict[str, Any]:
        """
        Get the current status of the Supabase project pool
        
        Args:
            db (Session): Database session
            
        Returns:
            Dict containing pool statistics
        """
        total_projects = db.query(SupabaseProjectPool).count()
        allocated_projects = db.query(SupabaseProjectPool).filter(
            SupabaseProjectPool.project_uid.isnot(None)
        ).count()
        unallocated_projects = total_projects - allocated_projects
        
        return {
            'total_projects': total_projects,
            'allocated_projects': allocated_projects,
            'unallocated_projects': unallocated_projects,
            'allocation_rate': (allocated_projects / total_projects * 100) if total_projects > 0 else 0
        }
    
    def bulk_create_and_add_to_pool(self, db: Session, count: int = 10, 
                                   base_name: str = "vibe-db", region: str = "us-east-1") -> Dict[str, Any]:
        """
        Create multiple Supabase projects and add them to the pool
        
        Args:
            db (Session): Database session
            count (int): Number of projects to create (default: 10)
            base_name (str): Base name for projects (will be suffixed with timestamp and index)
            region (str): AWS region for projects
            
        Returns:
            Dict containing results of bulk creation
        """
        results = {
            'requested': count,
            'successful': 0,
            'failed': 0,
            'projects': [],
            'errors': []
        }
        
        timestamp = int(time.time())
        
        for i in range(count):
            try:
                project_name = f"{base_name}-{timestamp}-{i+1}"
                # Generate a secure password (16 characters)
                alphabet = string.ascii_letters + string.digits
                db_password = ''.join(secrets.choice(alphabet) for _ in range(16))
                
                logger.info(f"Creating project {i+1}/{count}: {project_name}")
                
                # Create project with branches using the Supabase service
                result = self.supabase_service.create_project_with_branches(
                    project_name=project_name,
                    db_password=db_password,
                    region=region
                )
                print(f"result: {result}")
                if result.get('success') and result.get('all_tests_passed'):
                    # Extract project_ref (project IDs) for both branches from all_branches
                    branches = result.get('all_branches', [])
                    main_project_id = None
                    dev_project_id = None
                    
                    for branch in branches:
                        if branch.get('name') == 'main':
                            main_project_id = branch.get('project_ref')
                        elif branch.get('name') == 'development':
                            dev_project_id = branch.get('project_ref')
                    
                    # Create project ID JSON structure
                    project_ids = {
                        'main': main_project_id,
                        'development': dev_project_id
                    }
                    
                    # Extract API keys from result (already fetched by supabase service)
                    api_keys_data = result.get('api_keys', {})
                    api_keys = {
                        'main': api_keys_data.get('main'),
                        'development': api_keys_data.get('development')
                    }
                    
                    logger.info(f"Extracted project IDs - Main: {main_project_id}, Dev: {dev_project_id}")
                    logger.info(f"API keys - Main: {'✓' if api_keys['main'] else '✗'}, Dev: {'✓' if api_keys['development'] else '✗'}")
                    
                    # Add to pool
                    pool_entry = self.add_project_to_pool(
                        db=db,
                        supabase_project_id=project_ids,
                        supabase_project_name=project_name,
                        connection_config=result['connection_uris'],
                        api_keys=api_keys
                    )
                    
                    results['successful'] += 1
                    results['projects'].append({
                        'pool_id': pool_entry.id,
                        'supabase_project_id': pool_entry.supabase_project_id,
                        'project_name': project_name
                    })
                    logger.info(f"✅ Successfully created and added project {project_name} to pool")
                else:
                    results['failed'] += 1
                    error = result.get('error', 'Unknown error during project creation')
                    results['errors'].append({
                        'project_name': project_name,
                        'error': error
                    })
                    logger.error(f"❌ Failed to create project {project_name}: {error}")
                
                # Add a small delay between creations to avoid rate limiting
                if i < count - 1:
                    time.sleep(5)
                
            except Exception as e:
                results['failed'] += 1
                error_msg = f"Exception while creating project {i+1}: {str(e)}"
                results['errors'].append({
                    'project_index': i+1,
                    'error': error_msg
                })
                logger.error(error_msg)
        
        logger.info(f"Bulk creation completed: {results['successful']}/{count} successful")
        return results
    
    def remove_from_pool(self, db: Session, supabase_project_id: str) -> bool:
        """
        Remove a project from the pool (typically for cleanup or errors)
        
        Args:
            db (Session): Database session
            supabase_project_id (str): Supabase project ID to remove
            
        Returns:
            bool: True if removed, False if not found
        """
        project = db.query(SupabaseProjectPool).filter(
            SupabaseProjectPool.supabase_project_id == supabase_project_id
        ).first()
        
        if not project:
            logger.warning(f"Project {supabase_project_id} not found in pool")
            return False
        
        db.delete(project)
        db.commit()
        
        logger.info(f"Removed project {supabase_project_id} from pool")
        return True
    
    def deallocate_project(self, db: Session, project_uid: str) -> bool:
        """
        Deallocate a Supabase project from a backend project (make it available again)
        
        Note: Use with caution - this breaks the one-to-one mapping guarantee
        
        Args:
            db (Session): Database session
            project_uid (str): Backend project UID to deallocate from
            
        Returns:
            bool: True if deallocated, False if not found
        """
        project = self.get_project_by_backend_uid(db, project_uid)
        
        if not project:
            logger.warning(f"No allocated project found for backend project {project_uid}")
            return False
        
        project.project_uid = None
        project.allocated_at = None
        
        db.commit()
        
        logger.warning(f"⚠️ Deallocated project {project.supabase_project_id} from backend project {project_uid}")
        return True
