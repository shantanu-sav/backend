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
    
    def check_domain_price(self, domain_names: List[str], currency: str = "USD"):
        """
        Get pricing information for multiple domains in a single API call
        API expects: /v1/domain/prices/?domain_name=domain1.com&domain_name=domain2.io&currency=USD
        """
        try:
            # Build query string with repeated domain_name parameters
            params = [("domain_name", domain) for domain in domain_names]
            params.append(("currency", currency))
            
            response = requests.get(
                f"{self.url}/v1/domain/prices/",
                params=params,
                headers={
                    "accept": "application/json",
                    "api_key": self.api_key
                },
                timeout=30
            )
            response.raise_for_status()
            return response.json()
            
        except Exception as e:
            return {"error": str(e), "status": "failed"}
    
    def check_domain_availability_with_pricing(self, domain_names: List[str], currency: str = "USD"):
        """
        Check domain availability and get pricing information for multiple domains
        Optimized to make single API calls for bulk operations
        Returns clean response with availability status and pricing details for each domain
        """
        try:
            # First check availability for all domains
            availability_response = requests.post(
                f"{self.url}/v1/domain/availability/",
                json={"domain_names": domain_names},
                headers={
                    "accept": "application/json",
                    "Content-Type": "application/json",
                    "api_key": self.api_key
                },
                timeout=30
            )
            availability_response.raise_for_status()
            availability_data = availability_response.json()
            
            # Extract availability info
            if not availability_data.get("items") or not availability_data["items"]:
                return {
                    "domains": domain_names,
                    "results": [],
                    "error": "No availability data returned",
                    "success": False
                }
            
            # Get all available domains
            available_domains = []
            availability_map = {}
            
            for domain_name in domain_names:
                domain_info = availability_data["items"][0].get(domain_name, {})
                is_available = domain_info.get("is_available", False)
                is_premium = domain_info.get("is_premium", False)
                
                availability_map[domain_name] = {
                    "is_available": is_available,
                    "is_premium": is_premium
                }
                
                if is_available:
                    available_domains.append(domain_name)
            
            # Get pricing for all available domains in a single API call
            pricing_map = {}
            if available_domains:
                try:
                    # Build query string with repeated domain_name parameters
                    params = [("domain_name", domain) for domain in available_domains]
                    params.append(("currency", currency))
                    
                    pricing_response = requests.get(
                        f"{self.url}/v1/domain/prices/",
                        params=params,
                        headers={
                            "accept": "application/json",
                            "api_key": self.api_key
                        },
                        timeout=30
                    )
                    pricing_response.raise_for_status()
                    pricing_data = pricing_response.json()
                    
                    # Extract pricing info for each domain
                    if pricing_data.get("items") and pricing_data["items"]:
                        for domain_name in available_domains:
                            domain_pricing = pricing_data["items"][0].get(domain_name, {})
                            pricing_map[domain_name] = {
                                "registration_price": domain_pricing.get("registration", {}).get("retail_amount_usd", None),
                                "renewal_price": domain_pricing.get("renewal", {}).get("retail_amount_usd", None),
                                "transfer_price": domain_pricing.get("transfer", {}).get("retail_amount_usd", None),
                                "backorder_price": domain_pricing.get("backorder", {}).get("retail_amount_usd", None),
                                "restore_price": domain_pricing.get("restore", {}).get("retail_amount_usd", None),
                                "premium_tier": domain_pricing.get("premium_tier", None)
                            }
                            
                except Exception as pricing_error:
                    # If bulk pricing fails, mark all available domains with error
                    for domain in available_domains:
                        pricing_map[domain] = {"pricing_error": f"Pricing API failed: {str(pricing_error)}"}
            
            # Build final results
            results = []
            for domain_name in domain_names:
                result = {
                    "domain": domain_name,
                    **availability_map[domain_name]
                }
                
                # Add pricing if domain is available
                if domain_name in pricing_map:
                    result.update(pricing_map[domain_name])
                
                results.append(result)
            
            return {
                "domains": domain_names,
                "results": results,
                "success": True
            }
            
        except Exception as e:
            return {
                "domains": domain_names,
                "results": [],
                "error": f"Availability API failed: {str(e)}",
                "success": False
            }