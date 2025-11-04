from pydantic import BaseModel,Field
from typing import List


class DomainAvailabilityRequest(BaseModel):
    domain_names: List[str]

class PublishRequest(BaseModel):
    domain_name: str = Field(..., min_length=3, max_length=253)  # For SAV domains (auto DNS record creation)
    external_domain: bool = Field(..., description="For external domains (manual DNS setup)")
