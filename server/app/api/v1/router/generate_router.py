from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import HTMLResponse, StreamingResponse
from app.services.v1.git_service import git_service
from app.core.security import verify_token
from app.utils.model_manager import ModelManager
from app.schemas.v1.generate import (
    GenerateRequest,
    GenerateResponse,
    AvailableModelsResponse,
)
import logging
import uuid
import asyncio
from asyncio import TimeoutError as AsyncTimeoutError

from app.core.exceptions import AppException
from sqlalchemy.orm import Session
from app.models.database import get_db

#import services
from app.models.chat_history import ChatHistory
from app.services.v1.user_service import UserService
from app.services.v1.streaming_service import StreamingService
from app.services.v1 import model_service
from app.services.v1.project_service import ProjectService
from app.services.v1.chat_history_service import ChatHistoryService

#import tables
from app.models.project import Project

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/vibe", tags=["Generation"])

# Initialize model manager instead of model_service
model_manager = ModelManager()


@router.post("/generate", response_model=GenerateResponse)
async def generate_website(
    request: GenerateRequest, user_info: dict = Depends(verify_token)
):
    """
    Generate website content using AI models.

    - **prompt**: Description of the website to generate
    - **model**: AI model to use (openai, claude)
    - **use_fallback**: Whether to use fallback models if primary fails
    """
    logger.info(
        f"User {user_info} requesting website generation with {request.model}"
    )

    response = await model_service.generate_website(request)

    if not response.success:
        logger.error(
            f"Generation failed for user {user_info}: {response.message}"
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=response.message
        )

    logger.info(
        f"Successfully generated website for user {user_info} using {response.model_used}"
    )
    return response


@router.get("/models", response_model=AvailableModelsResponse)
async def get_available_models(user_info: dict = Depends(verify_token)):
    """Get list of available AI models."""
    logger.info(
        "Available models requested", extra={"user_info": user_info}
    )

    # Use model_manager instead of model_service
    available_list = model_manager.get_available_models()
    current_fallback = None

    # Based on your model_manager.py: OpenAI is hardcoded as first fallback
    if "claude" in available_list and "openai" in available_list:
        current_fallback = "openai"
    elif "claude" not in available_list and "openai" in available_list:
        current_fallback = None  # No fallback when OpenAI is primary

    model_response = AvailableModelsResponse(
        available_models=available_list,
        total_count=len(available_list),
        model_info={"primary": "claude", "current_fallback": current_fallback},
    )

    return model_response


@router.post("/preview", response_class=HTMLResponse)
async def preview_website(
    request: GenerateRequest, user_info: dict = Depends(verify_token)
):
    """
    Generate and preview website content directly as HTML.
    """
    logger.info(f"User {user_info} requesting website preview")

    response = await model_service.generate_website(request)

    if not response.success:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=response.message
        )

    # Use the content field for HTML response (not code)
    return HTMLResponse(content=response.content)


@router.post("/generate/stream")
async def generate_website_stream(
    request: GenerateRequest,
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token)
):
    """
    Streaming endpoint with LangChain memory-based context
    
    - **project_uid**: Used by LangChain memory for conversation context
    - **ischat**: Chat mode (true) vs Implementation mode (false)
    - LangChain memory automatically provides context for existing projects
    """
    
    try:
        
        isChat = request.isChat
        project_uid = request.project_uid
        files = request.files or []
        # Simple logging without update/new distinction
        cache_status = "cached" if project_uid else "new"
        mode = "Chat" if isChat else "Implementation"
        logger.info(f"Stream: {user_info} | {mode} | Project: {project_uid} ({cache_status})")

        # GET current user
        service = UserService(db)
        user_id = service.get_user_from_user_info(user_info).id
        project_service = ProjectService(db)
        project = project_service.get_project_by_uuid_and_user_id(project_uid,user_id)
        workspace_id = project.workspace_id

        if workspace_id is None:
            raise AppException(400, f"{workspace_id} Workspace ID NOT FOUND", "BAD_REQUEST") 
         
        logger.info(f"Stream: User ID {user_id}")

        return StreamingResponse(
            StreamingService.generate_sse_events(
                prompt=request.prompt.strip(),
                user_id=user_id,
                model=request.model.lower(),
                project_uid=project_uid,
                project=project,
                workspace_id=workspace_id,
                ischat=isChat,
                selected_element=request.selected_element,
                db=db,
                files=files
            ),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive", 
                "X-Accel-Buffering": "no",
                "Access-Control-Allow-Origin": "*",
                "X-Project-ID": project_uid,
                "X-Cache-Status": cache_status
            }
        )
        
    except Exception as e:
        logger.error(f"Stream request error: {e}")
        raise AppException(400, "Invalid request", "BAD_REQUEST")
    



@router.get("/generate/{project_uid}")
async def get_generated_content(
    project_uid: str,
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token)
):
    """
    Get generated content and chat history for a project.
    Auto-syncs with GitHub development branch before fetching data.
    """
    try:
        # Get user ID and project efficiently
        service = UserService(db)
        project_service = ProjectService(db)
        user_id = service.get_user_from_user_info(user_info).id        
        project = project_service.get_project_by_uuid_and_user_id(project_uid, user_id)
        
        if not project:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Project not found or access denied"
            )
        
        # Extract project data for response
        project_id = project.id
        workspace_id = project.workspace_id
        preview_url = project.preview_url
        project_name = project.name
        
        # Automatically sync with GitHub development branch with timeout
        try:
            sync_result = await asyncio.wait_for(
                git_service.pull_development_branch_async(project_uid),
                timeout=30.0  # 30 second timeout
            )
            
            if not sync_result.get("success"):
                error_msg = sync_result.get('error', 'Unknown error')
                logger.error(f"❌ GitHub sync failed for {project_uid}: {error_msg}")
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Chat history not found"
                )
            
            logger.info(f"✅ Auto-synced {sync_result.get('files_updated', 0)} files for project {project_uid}")
                
        except AsyncTimeoutError:
            logger.error(f"⏱️ GitHub sync timeout for project {project_uid}")
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Chat history not found"
            )
        except HTTPException:
            # Re-raise HTTP exceptions
            raise
        except Exception as sync_error:
            logger.error(f"❌ GitHub sync error for {project_uid}: {sync_error}")
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Chat history not found"
            )

        # Single query to get chat history using project ID and workspace ID
        chat_record = ChatHistoryService.get_chat_history(db, project_id, user_id, workspace_id)
        logger.info(f"Retrieved chat history for project {project_uid}: {chat_record} (project_id={project_id}, workspace_id={workspace_id})")

        if not chat_record:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Chat history not found"
            )
        
        # Debug: Log the chat_history data structure
        logger.info(f"Chat record data structure: {type(chat_record.chat_history)} = {chat_record.chat_history}")
        
        # Extract chat history safely - check both 'messages' and 'chat_history' keys
        chat_history_data = []
        if chat_record.chat_history:
            if isinstance(chat_record.chat_history, dict):
                # Try 'messages' key first (from snapshot service), then 'chat_history' key
                chat_history_data = chat_record.chat_history.get("messages", []) or chat_record.chat_history.get("chat_history", [])
            elif isinstance(chat_record.chat_history, list):
                chat_history_data = chat_record.chat_history
        
        logger.info(f"Extracted chat history: {len(chat_history_data)} messages")
        # Return data (from GitHub if synced, otherwise cached)
        return {
            "project_uid": project_uid,
            "preview_url": preview_url,
            "project_name": project_name,
            "chat_history": chat_history_data,
            "workspace_id": chat_record.workspace_id,
            "created_at": chat_record.created_at.isoformat(),
            "updated_at": chat_record.updated_at.isoformat()
        }
        
    except HTTPException:
        # Re-raise HTTP exceptions as-is
        raise
    except Exception as e:
        logger.error(f"Error Processing project {project_uid}: {e} type: {type(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Internal server error: {str(e)}"
        )
