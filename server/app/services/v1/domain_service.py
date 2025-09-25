import requests
from typing import List
from app.core.config import settings


class DomainService:
    def __init__(self):
        self.url = settings.domain_microservice_url
        self.api_key = settings.internal_api_key
    
    def check_domain_availability(self, domain_names: List[str]):
        try:
            response = requests.post(
                f"{self.url}/v1/domain/availability/",
                json={"domain_names": domain_names},
                headers={
                    "accept": "application/json",
                    "Content-Type": "application/json",
                    "api_key": self.api_key
                },
                timeout=30
            )
            response.raise_for_status()
            return response.json()
            
        except Exception as e:
            return {"error": str(e), "status": "failed"}