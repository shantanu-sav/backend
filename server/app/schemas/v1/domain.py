from pydantic import BaseModel
from typing import List, Optional


class DomainAvailabilityRequest(BaseModel):
    domain_names: List[str]


class DomainInfo(BaseModel):
    domain_name: str
    is_available: bool
    registration_amount: Optional[float] = None
    renewal_amount: Optional[float] = None
    is_premium: Optional[bool] = None


class DomainAvailabilityResponse(BaseModel):
    success: bool
    message: Optional[str] = None
    domains: List[DomainInfo]
    total_checked: int
    available_count: int
    unavailable_count: int


class DomainErrorResponse(BaseModel):
    success: bool = False
    message: str
    error: str
    domains: List[DomainInfo] = []