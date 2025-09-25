import requests
import logging
from typing import List, Dict, Any
from app.schemas.v1.domain import DomainInfo, DomainAvailabilityResponse, DomainErrorResponse
from app.core.config import settings

logger = logging.getLogger(__name__)


class DomainService:
    def __init__(self):
        self.url = settings.domain_microservice_url
        self.api_key = settings.internal_api_key
    
    def check_domain_availability(self, domain_names: List[str]) -> DomainAvailabilityResponse:
        if not domain_names:
            return DomainErrorResponse(message="No domain names provided", error="Empty list")
        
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
            
            if response.status_code == 200:
                return self._process_response(response.json(), domain_names)
            else:
                return DomainErrorResponse(
                    message=f"API error: {response.status_code}",
                    error=response.text[:200]
                )
                
        except Exception as e:
            logger.error(f"Domain check failed: {str(e)}")
            return DomainErrorResponse(message="Request failed", error=str(e))
    
    def _process_response(self, data: Dict[str, Any], requested_domains: List[str]) -> DomainAvailabilityResponse:
        try:
            # Build domain lookup map
            domain_map = {}
            for item in data.get('items', []):
                for domain_name, domain_data in item.items():
                    domain_map[domain_name.lower()] = domain_data
            
            domains = []
            available_count = 0
            
            for domain_name in requested_domains:
                domain_data = domain_map.get(domain_name.lower(), {})
                is_available = domain_data.get('is_available', False)
                
                domains.append(DomainInfo(
                    domain_name=domain_name,
                    is_available=is_available,
                    registration_amount=domain_data.get('registration_amount'),
                    renewal_amount=domain_data.get('renewal_amount'),
                    is_premium=domain_data.get('is_premium')
                ))
                
                if is_available:
                    available_count += 1
            
            return DomainAvailabilityResponse(
                success=True,
                message=data.get('message', 'Check completed'),
                domains=domains,
                total_checked=len(requested_domains),
                available_count=available_count,
                unavailable_count=len(requested_domains) - available_count
            )
            
        except Exception as e:
            logger.error(f"Response processing failed: {str(e)}")
            return DomainErrorResponse(message="Processing failed", error=str(e))