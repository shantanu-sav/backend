from fastapi import APIRouter, Depends
from app.core.security import verify_token

router = APIRouter(prefix="/api", tags=["Generation"])


@router.get("/generate")
async def generate(current_user: dict = Depends(verify_token)):
    """Protected endpoint that requires JWT token."""
    return {"message": f"Hello {current_user['username']}, this is a protected endpoint"}


@router.get("/preview")
async def preview(current_user: dict = Depends(verify_token)):
    """Protected endpoint that requires JWT token."""
    return {"message": f"Hello {current_user['username']}, this is a protected preview endpoint"}