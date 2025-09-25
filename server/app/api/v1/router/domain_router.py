from fastapi import APIRouter, HTTPException, Depends
from app.schemas.v1.domain import DomainAvailabilityRequest
from app.services.v1.domain_service import DomainService
from app.core.security import verify_token

router = APIRouter(prefix="/domains", tags=["Domains"])


@router.post("/check-availability")
async def check_domain_availability(
    request: DomainAvailabilityRequest,
    user_info: dict = Depends(verify_token)
):
    
    service = DomainService()
    return service.check_domain_availability(request.domain_names)


