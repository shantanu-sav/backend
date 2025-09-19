from fastapi import APIRouter, HTTPException, Depends
from typing import Dict, Any
from sqlalchemy.orm import Session
from app.services.v1.service_flow import intialize_flow
from app.schemas.v1.user import UserCreate, InitializeUser
from app.models.database import get_db
from app.core.security import verify_token

router = APIRouter(prefix="/flow", tags=["Easy Flows"])

@router.post("/initialize")
async def initialize(
    data: InitializeUser,
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token)
) -> Dict[str, Any]:
    """
    Initialize a new flow
    Creates a user, workspace, project, and establishes relations among them
    """
    try:
        # Convert Pydantic model to dict for the service function

        user_data = data.dict()
        print(f"User data received for initialization: {user_data}")
        result = intialize_flow(user_data, user_info, db )
        return {"success": True, "data": result}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    

