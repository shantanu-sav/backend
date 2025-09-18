from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import HTMLResponse, StreamingResponse
from app.core.security import verify_token
from app.utils.model_manager import ModelManager
from app.schemas.v1.generate import (
    GenerateRequest,
    GenerateResponse,
    AvailableModelsResponse,
)
import logging
import uuid

from app.core.exceptions import AppException
from sqlalchemy.orm import Session
from app.models.database import get_db

#import services
from app.models.chat_history import ChatHistory
from app.services.v1.user_service import UserService
from app.services.v1.streaming_service import StreamingService
from app.services.v1 import model_service

#import tables
from app.models.project import Project

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["Generation"])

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
    user_info: dict = Depends(verify_token),
    project_id: str = None,
    workspace_id: int = None
):
    """
    Streaming endpoint with LangChain memory-based context
    
    - **project_id**: Used by LangChain memory for conversation context
    - **ischat**: Chat mode (true) vs Implementation mode (false)
    - LangChain memory automatically provides context for existing projects
    """
    
    try:
        if request.workspace_id is None:
            raise AppException(400, f"{request.workspace_id}  or {workspace_id}Workspace ID must be provided in the request body if not in query params", "BAD_REQUEST")  


        final_project_id = (
            project_id or 
            request.project_id or 
            str(uuid.uuid4())[:8] 
        )
        
        session_id = final_project_id
        isChat = request.isChat
        
        # Simple logging without update/new distinction
        cache_status = "cached" if (project_id or request.project_id) else "new"
        mode = "Chat" if isChat else "Implementation"
        logger.info(f"Stream: {user_info} | {mode} | Project: {final_project_id} ({cache_status})")
        
        # GET current user
        service = UserService(db)
        user_id = service.get_user_from_user_info(user_info).id
        
        logger.info(f"Stream: User ID {user_id}")

        return StreamingResponse(
            StreamingService.generate_sse_events(
                prompt=request.prompt.strip(),
                user_id=user_id,
                model=request.model.lower(),
                project_id=final_project_id,
                workspace_id=request.workspace_id,
                ischat=isChat,
                session_id=session_id,
                selected_element=request.selected_element,
                db=db
            ),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive", 
                "X-Accel-Buffering": "no",
                "Access-Control-Allow-Origin": "*",
                "X-Project-ID": final_project_id,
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
    """
    try:
        # Get user ID efficiently
        service = UserService(db)
        user_id = service.get_user_from_user_info(user_info)
        
        # First get project ID from project table using UUID
       
        project_record = db.query(Project).filter(
            Project.project_uid == project_uid,
            Project.user_id == user_id
        ).first()
        
        if not project_record:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Project not found"
            )
        #fetch this data from project table
        project_id = project_record.id
        preview_url = project_record.preview_url
        
        # Single query to get chat history using project ID
        
        chat_record = db.query(ChatHistory).filter(
            ChatHistory.project_id == project_id,
            ChatHistory.user_id == user_id
        ).first()
        
        if not chat_record:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Chat history not found"
            )
        
        
        
        # Return data directly from database
        return {
            "project_uid": project_uid,
            "preview_url": preview_url,
            "project_name": project_record.project_name,
            "chat_history": chat_record.chat_history.get("chat_history", []),
            "workspace_id": chat_record.workspace_id,
            "created_at": chat_record.created_at.isoformat(),
            "updated_at": chat_record.updated_at.isoformat()
        }
        
    except Exception as e:
        logger.error(f"Error fetching project {project_uid}: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to fetch project data"
        )
