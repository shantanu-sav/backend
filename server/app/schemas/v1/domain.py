from pydantic import BaseModel,Field
from typing import List, Optional
from enum import Enum
from app.core.constants import DEPLOYMENT_TYPE_SAV, DEPLOYMENT_TYPE_EXTERNAL, DEPLOYMENT_TYPE_CASE


class DomainAvailabilityRequest(BaseModel):
    domain_names: List[str]

class DeploymentType(str, Enum):
    sav = DEPLOYMENT_TYPE_SAV
    external = DEPLOYMENT_TYPE_EXTERNAL
    case = DEPLOYMENT_TYPE_CASE

class PublishRequest(BaseModel):
    type: DeploymentType = Field(..., description="Deployment type: 'sav' (auto DNS), 'external' (manual DNS), or 'case' (deploy only)")
    domain_name: Optional[str] = Field(None, min_length=3, max_length=253, description="Domain name (required for 'sav' and 'external' types)")
