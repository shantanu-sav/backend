"""
Third-party integration detection schemas
"""
from typing import List, Optional
from pydantic import BaseModel, Field


class DetectedService(BaseModel):
    """Schema for a detected third-party service"""
    service_name: str = Field(..., description="Official service name (e.g., 'Stripe', 'Twilio')")
    npm_package: Optional[str] = Field(None, description="NPM package name if applicable")
    env_variables: List[str] = Field(default_factory=list, description="Required environment variable names")
    credential_message: str = Field(..., description="Instructions for obtaining credentials (max 200 chars)")
    setup_code_summary: Optional[str] = Field(None, description="Brief description of setup code to generate")
    deployment_target: str = Field(..., description="Where secrets should be deployed: 'backend' (Fly.io), 'frontend' (Vercel), or 'both'")
    
    class Config:
        json_schema_extra = {
            "example": {
                "service_name": "Stripe",
                "npm_package": "stripe",
                "env_variables": ["STRIPE_SECRET_KEY", "STRIPE_PUBLIC_KEY"],
                "credential_message": "Get API keys from https://dashboard.stripe.com/apikeys",
                "setup_code_summary": "Initialize Stripe client with secret key",
                "deployment_target": "backend"
            }
        }


class ThirdPartyDetectionResult(BaseModel):
    """Schema for third-party detection result"""
    services: List[DetectedService] = Field(default_factory=list, description="List of detected services")
    total_services: int = Field(0, description="Total number of services detected")
    total_env_vars: int = Field(0, description="Total environment variables needed")
    detection_time_ms: Optional[float] = Field(None, description="Time taken for detection in milliseconds")
    
    class Config:
        json_schema_extra = {
            "example": {
                "services": [
                    {
                        "service_name": "Stripe",
                        "npm_package": "stripe",
                        "env_variables": ["STRIPE_SECRET_KEY", "STRIPE_PUBLIC_KEY"],
                        "credential_message": "Get API keys from https://dashboard.stripe.com/apikeys",
                        "setup_code_summary": "Initialize Stripe client with secret key",
                        "deployment_target": "backend"
                    }
                ],
                "total_services": 1,
                "total_env_vars": 2,
                "detection_time_ms": 487.5
            }
        }
