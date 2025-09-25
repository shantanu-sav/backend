from pydantic import BaseModel
from typing import List


class DomainAvailabilityRequest(BaseModel):
    domain_names: List[str]