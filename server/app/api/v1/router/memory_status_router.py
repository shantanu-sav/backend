from fastapi import APIRouter, Depends, HTTPException, status
from app.core.security import verify_token
from app.services.v1.memory_service import memory_service, MemoryPhase
from app.schemas.v1.memory_schemas import MemoryStatusResponse, ProjectMemoryStatus
import logging
import json
from pathlib import Path
from datetime import datetime
from typing import Dict, Any

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/vibe/memory", tags=["Memory Status"])

# Constants for JSON file storage
MEMORY_STATUS_DIR = "app/data/memory_status"
Path(MEMORY_STATUS_DIR).mkdir(parents=True, exist_ok=True)

@router.get("/status/{project_id}", response_model=MemoryStatusResponse)
async def get_memory_status_by_project(
    project_id: str,
    current_user: dict = Depends(verify_token),
    save_to_file: bool = True
):
    """Get current LangChain memory status for a specific project ID
    
    - **project_id**: The project ID to check memory status for
    - **save_to_file**: Whether to save the status to a JSON file (default: True)
    """
    try:
        logger.info(f"🔍 Getting memory status for project {project_id} by user {current_user.get('username')}")
        
        # Get memory status for all phases
        business_memory = memory_service.get_phase_memory(project_id, MemoryPhase.BUSINESS)
        qa_memory = memory_service.get_phase_memory(project_id, MemoryPhase.QA)
        code_memory = memory_service.get_phase_memory(project_id, MemoryPhase.CODE)
        
        # Get conversation history
        conversation_history = memory_service.get_conversation_history(session_id=project_id, project_id=project_id)
        
        # Get general memory stats
        memory_stats = memory_service.get_memory_stats()
        
        # Prepare status data
        status_data = {
            "project_id": project_id,
            "timestamp": datetime.now().isoformat(),
            "requested_by": current_user.get('username'),
            "phases": {
                "business": {
                    "has_content": bool(business_memory.strip()),
                    "content_length": len(business_memory),
                    "content_preview": business_memory[:200] + "..." if len(business_memory) > 200 else business_memory,
                    "full_content": business_memory
                },
                "qa": {
                    "has_content": bool(qa_memory.strip()),
                    "content_length": len(qa_memory),
                    "content_preview": qa_memory[:200] + "..." if len(qa_memory) > 200 else qa_memory,
                    "full_content": qa_memory
                },
                "code": {
                    "has_content": bool(code_memory.strip()),
                    "content_length": len(code_memory),
                    "content_preview": code_memory[:200] + "..." if len(code_memory) > 200 else code_memory,
                    "full_content": code_memory
                }
            },
            "conversation_summary": {
                "total_messages": conversation_history.get("message_count", 0),
                "has_history": conversation_history.get("message_count", 0) > 0
            },
            "memory_stats": memory_stats,
            "status": "active" if any([business_memory, qa_memory, code_memory]) else "empty"
        }
        
        # Save to JSON file if requested
        if save_to_file:
            file_path = await _save_status_to_file(project_id, status_data)
            status_data["saved_to_file"] = str(file_path)
            logger.info(f"💾 Memory status saved to file: {file_path}")
        
        return MemoryStatusResponse(**status_data)
        
    except Exception as e:
        logger.error(f"❌ Error getting memory status for project {project_id}: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to get memory status: {str(e)}"
        )

@router.get("/status/all/projects")
async def get_all_projects_memory_status(
    current_user: dict = Depends(verify_token),
    save_to_file: bool = True
):
    """Get memory status for all projects with saved files
    
    - **save_to_file**: Whether to save the combined status to a JSON file (default: True)
    """
    try:
        logger.info(f"🔍 Getting memory status for all projects by user {current_user.get('username')}")
        
        # Get all memory status files to identify projects
        status_files = list(Path(MEMORY_STATUS_DIR).glob("project_*.json"))
        projects_status = []
        
        for file_path in status_files:
            try:
                # Extract project ID from filename
                project_id = file_path.stem.replace("project_", "").replace("_status", "")
                
                # Get current memory status
                business_memory = memory_service.get_phase_memory(project_id, MemoryPhase.BUSINESS)
                qa_memory = memory_service.get_phase_memory(project_id, MemoryPhase.QA)
                code_memory = memory_service.get_phase_memory(project_id, MemoryPhase.CODE)
                
                project_status = {
                    "project_id": project_id,
                    "last_updated": datetime.fromtimestamp(file_path.stat().st_mtime).isoformat(),
                    "phases_active": {
                        "business": bool(business_memory.strip()),
                        "qa": bool(qa_memory.strip()),
                        "code": bool(code_memory.strip())
                    },
                    "total_content_length": len(business_memory) + len(qa_memory) + len(code_memory),
                    "status": "active" if any([business_memory, qa_memory, code_memory]) else "empty"
                }
                
                projects_status.append(project_status)
                
            except Exception as e:
                logger.warning(f"⚠️ Could not process status file {file_path}: {e}")
                continue
        
        # Prepare combined status
        combined_status = {
            "timestamp": datetime.now().isoformat(),
            "requested_by": current_user.get('username'),
            "total_projects": len(projects_status),
            "active_projects": len([p for p in projects_status if p["status"] == "active"]),
            "projects": projects_status,
            "memory_stats": memory_service.get_memory_stats()
        }
        
        # Save combined status to file if requested
        if save_to_file:
            file_path = await _save_combined_status_to_file(combined_status)
            combined_status["saved_to_file"] = str(file_path)
            logger.info(f"💾 Combined memory status saved to file: {file_path}")
        
        return combined_status
        
    except Exception as e:
        logger.error(f"❌ Error getting all projects memory status: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to get all projects memory status: {str(e)}"
        )

async def _save_status_to_file(project_id: str, status_data: Dict[Any, Any]) -> Path:
    """Save memory status to JSON file"""
    try:
        # Create filename with timestamp
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"project_{project_id}_status.json"
        file_path = Path(MEMORY_STATUS_DIR) / filename
        
        # Save to file
        with open(file_path, 'w', encoding='utf-8') as f:
            json.dump(status_data, f, indent=2, ensure_ascii=False)
        
        logger.info(f"📁 Saved memory status to {file_path}")
        return file_path
        
    except Exception as e:
        logger.error(f"❌ Error saving status to file: {e}")
        raise

async def _save_combined_status_to_file(combined_status: Dict[Any, Any]) -> Path:
    """Save combined memory status to JSON file"""
    try:
        # Create filename with timestamp
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"all_projects_status_{timestamp}.json"
        file_path = Path(MEMORY_STATUS_DIR) / filename
        
        # Save to file
        with open(file_path, 'w', encoding='utf-8') as f:
            json.dump(combined_status, f, indent=2, ensure_ascii=False)
        
        logger.info(f"📁 Saved combined memory status to {file_path}")
        return file_path
        
    except Exception as e:
        logger.error(f"❌ Error saving combined status to file: {e}")
        raise
        # Create filename with timestamp
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"project_{project_id}_status.json"
        file_path = Path(MEMORY_STATUS_DIR) / filename
        
        # Save to file
        with open(file_path, 'w', encoding='utf-8') as f:
            json.dump(status_data, f, indent=2, ensure_ascii=False)
        
        logger.info(f"📁 Saved memory status to {file_path}")
        return file_path
        
    except Exception as e:
        logger.error(f"❌ Error saving status to file: {e}")
        raise

async def _save_combined_status_to_file(combined_status: Dict[Any, Any]) -> Path:
    """Save combined memory status to JSON file"""
    try:
        # Create filename with timestamp
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"all_projects_status_{timestamp}.json"
        file_path = Path(MEMORY_STATUS_DIR) / filename
        
        # Save to file
        with open(file_path, 'w', encoding='utf-8') as f:
            json.dump(combined_status, f, indent=2, ensure_ascii=False)
        
        logger.info(f"📁 Saved combined memory status to {file_path}")
        return file_path
        
    except Exception as e:
        logger.error(f"❌ Error saving combined status to file: {e}")
        raise
