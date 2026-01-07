from fastapi import APIRouter, HTTPException, Depends, Request
from typing import Dict, Any
from sqlalchemy.orm import Session
from app.services.v1.service_flow import intialize_flow
from app.schemas.v1.user import UserCreate, InitializeUser
from app.models.database import get_db
from app.core.security import verify_token
import logging
logger = logging.getLogger(__name__)
router = APIRouter(prefix="/flow", tags=["Easy Flows"])

@router.post("/initialize")
def initialize(
    data: InitializeUser,
    request: Request,
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token)
) -> Dict[str, Any]:
    """
    Initialize a new flow
    Creates a user, workspace, project, and establishes relations among them
    
    Supports idempotency via Idempotency-Key header for duplicate prevention.
    The idempotency key is extracted by middleware and stored in request.state
    """
    
    try:        
        # Get idempotency key from request state (set by middleware) or header (fallback)
        idempotency_key = getattr(request.state, "idempotency_key", None)
        if not idempotency_key:
            # Fallback: read directly from header if middleware is disabled
            idempotency_key = request.headers.get("idempotency-key")
        
        logger.info(f"🎯 Received idempotency_key: {idempotency_key}")
        
        # Convert Pydantic model to dict for the service function
        user_data = data.dict()
        logger.info(f"🎯 User data: {user_data.get('parent_user_id')}, calling intialize_flow")
        
        result = intialize_flow(user_data, user_info, db, idempotency_key=idempotency_key)
        logger.info(f"✅ Flow initialized successfully, project_uid: {result.get('project_uid')}")
        return {"success": True, "data": result}
    except Exception as e:
        logger.error(f"❌ Error: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))
    

