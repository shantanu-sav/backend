"""
Third-party secrets management schemas
"""
from typing import Dict, List, Optional, Union
from pydantic import BaseModel, Field, validator
from datetime import datetime


class ThirdPartyServiceData(BaseModel):
    """Schema for individual third-party service configuration"""
    service_name: str = Field(..., description="Name of the third-party service")
    env_variables: Union[List[str], Dict[str, str]] = Field(..., description="Environment variables (keys only or key-value pairs)")
    deployment_target: str = Field(..., description="Target deployment (frontend/backend/both)")
    
    @validator('deployment_target')
    def validate_deployment_target(cls, v):
        allowed = ['frontend', 'backend', 'both']
        if v.lower() not in allowed:
            raise ValueError(f"deployment_target must be one of: {', '.join(allowed)}")
        return v.lower()
    
    class Config:
        json_schema_extra = {
            "example": {
                "service_name": "Firebase (Client)",
                "env_variables": ["VITE_FIREBASE_API_KEY", "VITE_FIREBASE_AUTH_DOMAIN"],
                "deployment_target": "frontend"
            }
        }


class ThirdPartySecretCreate(BaseModel):
    """Schema for creating/updating third-party secrets with service information"""
    third_party: List[ThirdPartyServiceData] = Field(..., description="List of third-party service configurations")
    
    @validator('third_party')
    def validate_third_party(cls, v):
        if not v:
            raise ValueError("third_party list cannot be empty")
        return v
    
    class Config:
        json_schema_extra = {
            "example": {
                "third_party": [
                    {
                        "service_name": "Firebase (Client)",
                        "env_variables": ["VITE_FIREBASE_API_KEY", "VITE_FIREBASE_AUTH_DOMAIN"],
                        "deployment_target": "frontend"
                    },
                    {
                        "service_name": "Stripe",
                        "env_variables": {"STRIPE_SECRET_KEY": "sk_test_xxx", "STRIPE_PUBLIC_KEY": "pk_test_xxx"},
                        "deployment_target": "backend"
                    }
                ]
            }
        }


class ThirdPartySecretCreateLegacy(BaseModel):
    """Legacy schema for backward compatibility - simple key-value secrets"""
    secrets: Dict[str, str] = Field(..., description="Key-value pairs of secrets")
    
    @validator('secrets')
    def validate_secrets(cls, v):
        if not v:
            raise ValueError("Secrets dictionary cannot be empty")
        for key, value in v.items():
            if not key or not value:
                raise ValueError("Secret keys and values cannot be empty")
        return v
    
    class Config:
        json_schema_extra = {
            "example": {
                "secrets": {
                    "STRIPE_SECRET_KEY": "sk_test_xxx",
                    "STRIPE_PUBLIC_KEY": "pk_test_xxx",
                    "GITHUB_TOKEN": "ghp_xxx",
                    "SUPABASE_URL": "https://xxx.supabase.co"
                }
            }
        }


class ThirdPartySecretUpdate(BaseModel):
    """Schema for updating existing third-party secrets"""
    secrets: Dict[str, str] = Field(..., description="Key-value pairs of secrets to update/add")
    
    @validator('secrets')
    def validate_secrets(cls, v):
        if not v:
            raise ValueError("Secrets dictionary cannot be empty")
        for key, value in v.items():
            if not key:
                raise ValueError("Secret keys cannot be empty")
        return v
    
    class Config:
        json_schema_extra = {
            "example": {
                "secrets": {
                    "STRIPE_SECRET_KEY": "sk_test_new_xxx",
                    "STRIPE_WEBHOOK_SECRET": "whsec_xxx"
                }
            }
        }


class ThirdPartySecretResponse(BaseModel):
    """Schema for third-party secret response (without actual secret values)"""
    secret_keys: List[str] = Field(..., description="List of secret key names (no values)")
    vault_path: str = Field(..., description="Vault path where secrets are stored")
    environment: str = Field(..., description="Current system environment")
    
    class Config:
        json_schema_extra = {
            "example": {
                "secret_keys": ["STRIPE_SECRET_KEY", "STRIPE_PUBLIC_KEY", "GITHUB_TOKEN"],
                "vault_path": "vibe-dev/abc123",
                "environment": "development"
            }
        }


class ThirdPartySecretDetail(BaseModel):
    """Schema for retrieving secret details with actual values"""
    environment: str = Field(..., description="Current system environment")
    secrets: Dict[str, str] = Field(..., description="Actual secret key-value pairs")
    
    class Config:
        json_schema_extra = {
            "example": {
                "environment": "development",
                "secrets": {
                    "STRIPE_SECRET_KEY": "sk_test_xxx",
                    "STRIPE_PUBLIC_KEY": "pk_test_xxx",
                    "GITHUB_TOKEN": "ghp_xxx"
                }
            }
        }


class ThirdPartySecretsListResponse(BaseModel):
    """Schema for listing all third-party secrets for a project"""
    project_uid: str
    environment: str = Field(..., description="Current system environment")
    secret_keys: List[str] = Field(..., description="All secret keys for this project")
    vault_path: str = Field(..., description="Vault path where secrets are stored")
    
    class Config:
        json_schema_extra = {
            "example": {
                "project_uid": "abc123",
                "environment": "development",
                "secret_keys": ["STRIPE_SECRET_KEY", "STRIPE_PUBLIC_KEY", "GITHUB_TOKEN", "SUPABASE_URL"],
                "vault_path": "vibe-dev/abc123"
            }
        }


class ThirdPartyDataResponse(BaseModel):
    """Response schema for third-party data stored in database"""
    id: int
    project_uid: str
    service_name: str
    env_variables: Optional[Dict] = None
    deployment_target: Optional[str] = None
    frontend_deployment_url: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    
    class Config:
        from_attributes = True
        json_schema_extra = {
            "example": {
                "id": 1,
                "project_uid": "abc123",
                "service_name": "Firebase (Client)",
                "env_variables": {"npm_package": "firebase", "credential_message": "..."},
                "deployment_target": "frontend",
                "created_at": "2026-01-16T10:00:00Z",
                "updated_at": "2026-01-16T10:00:00Z"
            }
        }


class ThirdPartyServicesResponse(BaseModel):
    """Response schema for multiple third-party services"""
    project_uid: str
    services: List[ThirdPartyDataResponse]
    total_count: int
    
    class Config:
        json_schema_extra = {
            "example": {
                "project_uid": "abc123",
                "total_count": 2,
                "services": [
                    {
                        "id": 1,
                        "project_uid": "abc123",
                        "service_name": "Firebase",
                        "env_variables": {},
                        "deployment_target": "frontend",
                        "created_at": "2026-01-16T10:00:00Z",
                        "updated_at": "2026-01-16T10:00:00Z"
                    }
                ]
            }
        }


class DeleteSecretRequest(BaseModel):
    """Schema for deleting specific secret keys"""
    secret_keys: List[str] = Field(..., description="List of secret keys to delete")
    
    @validator('secret_keys')
    def validate_secret_keys(cls, v):
        if not v:
            raise ValueError("secret_keys list cannot be empty")
        return v
    
    class Config:
        json_schema_extra = {
            "example": {
                "secret_keys": ["STRIPE_WEBHOOK_SECRET"]
            }
        }


class SecretOperationResponse(BaseModel):
    """Generic response for secret operations"""
    success: bool
    message: str
    project_uid: str
    environment: str = Field(..., description="Current system environment")
    vault_path: Optional[str] = None
    
    class Config:
        json_schema_extra = {
            "example": {
                "success": True,
                "message": "Secrets stored successfully in HashiCorp Vault",
                "project_uid": "abc123",
                "environment": "development",
                "vault_path": "vibe-dev/abc123"
            }
        }
