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


@router.get("/checkprice/{domain_name}")
async def check_domain_price(
    domain_name: str,
    user_info: dict = Depends(verify_token)
):
    """full
    Check the price for a specific domain name
    """
    try:
        service = DomainService()
        price_info = service.check_domain_price(domain_name)
        return {
            "domain": domain_name,
            "price_info": price_info,
            "success": True
        }
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/check-full-info")
async def check_domain_full_info(
    request: DomainAvailabilityRequest,
    user_info: dict = Depends(verify_token)
):
    """
    Check domain availability and pricing in one call for multiple domains
    Returns availability status with pricing details if available for each domain
    """
    service = DomainService()
    result = service.check_domain_availability_with_pricing(request.domain_names)
    
    if not result.get("success", False):
        raise HTTPException(
            status_code=400, 
            detail=result.get("error", "Failed to check domain information")
        )
    
    return result

