from fastapi import APIRouter

router = APIRouter(prefix="/api", tags=["Generation"])


@router.get("/generate")
async def generate():
    """Protected endpoint that requires API key."""
    return {"message": "This is a protected endpoint"}


@router.get("/preview")
async def preview():
    """Protected endpoint that requires API key."""
    return {"message": "This is a protected preview endpoint"}