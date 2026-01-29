from fastapi import APIRouter, HTTPException, status, Depends
from datetime import timedelta
import logging
from app.schemas.v1.auth import CreateTokenRequest, LoginResponse, RefreshTokenRequest
from app.core.security import (
    verify_credentials,
    create_access_token,
    verify_token,
    verify_refresh_token,
)
from app.core.config import settings

router = APIRouter(prefix="/auth", tags=["Authentication"])


@router.post("/create_token", response_model=LoginResponse)
async def create_token(credentials: CreateTokenRequest):
    """
    Create token endpoint - returns only access token.
    Use this for authentication.
    """
    if not verify_credentials(credentials.username, credentials.password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password",
        )

    access_token_expires = timedelta(minutes=settings.access_token_expire_minutes)

    dict_to_create_token = {'sub': f'user:{credentials.username}:d3edcea1-f411-4965-8bc4-0c60d6a15d4c:registrar:1', 'iat': 1756891499,
                      'nbf': 1756891499, 'jti': '5fa5d5f9-5dc7-4cf7-b53d-b31fc4218cc2',
                      'exp': 1756892099, 'type': 'access', 'fresh': False}
    
    access_token = create_access_token(
        data=dict_to_create_token, expires_delta=access_token_expires
    )
    logging.info(f"Created access token for user!!!: {credentials.username}")
    return {
        "access_token": access_token,
        "token_type": "bearer",
        "expires_in": settings.access_token_expire_minutes * 60,
    }


@router.post("/refresh")
async def refresh_access_token(refresh_request: RefreshTokenRequest):
    """
    Refresh endpoint - only returns new access token.
    Use existing refresh token to get new access token without re-login.
    """
    user_data = verify_refresh_token(refresh_request.refresh_token)

    access_token_expires = timedelta(minutes=settings.access_token_expire_minutes)
    new_access_token = create_access_token(
        data={"sub": user_data["username"]}, expires_delta=access_token_expires
    )

    return {
        "access_token": new_access_token,
        "token_type": "bearer",
        "expires_in": settings.access_token_expire_minutes * 60,
    }

