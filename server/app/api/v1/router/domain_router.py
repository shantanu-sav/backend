from fastapi import APIRouter, HTTPException, Depends
from fastapi.responses import JSONResponse
from app.schemas.v1.domain import DomainAvailabilityRequest, DomainAvailabilityResponse, DomainErrorResponse
from app.services.v1.domain_service import DomainService
from app.core.security import verify_token
import logging

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/domains", tags=["Domains"])


@router.post("/check-availability", response_model=DomainAvailabilityResponse)
async def check_domain_availability(
    request: DomainAvailabilityRequest,
    user_info: dict = Depends(verify_token)
):
    """Check availability of multiple domains."""
    
    # Basic validation
    if not request.domain_names:
        raise HTTPException(status_code=400, detail="Domain names required")
    
    if len(request.domain_names) > 50:
        raise HTTPException(status_code=400, detail="Maximum 50 domains per request")
    
    # Validate domain format
    invalid_domains = [d for d in request.domain_names if not d or len(d) > 253 or '..' in d]
    if invalid_domains:
        raise HTTPException(status_code=400, detail=f"Invalid domains: {', '.join(invalid_domains[:5])}")
    
    try:
        service = DomainService()
        result = service.check_domain_availability(request.domain_names)
        
        if isinstance(result, DomainErrorResponse):
            return JSONResponse(
                status_code=503,
                content={"success": False, "message": result.message, "error": result.error, "domains": []}
            )
        
        logger.info(f"Checked {result.total_checked} domains: {result.available_count} available")
        return result
        
    except Exception as e:
        logger.error(f"Domain check error: {str(e)}")
        return JSONResponse(
            status_code=500,
            content={"success": False, "message": "Internal error", "error": str(e), "domains": []}
        )


