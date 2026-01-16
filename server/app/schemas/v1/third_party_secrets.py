"""
Third-party secrets management schemas
"""
from typing import Dict, List, Optional
from pydantic import BaseModel, Field, validator
from datetime import datetime


class ThirdPartySecretCreate(BaseModel):
    """Schema for creating/updating a third-party secret"""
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
