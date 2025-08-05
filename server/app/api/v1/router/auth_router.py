from fastapi import APIRouter, HTTPException, status, Depends
from datetime import timedelta
from ..schemas.auth import CreateTokenRequest, LoginResponse, UserInfo, RefreshTokenRequest
from app.core.security import (
    verify_credentials, 
    create_access_token, 
    verify_token,
    verify_refresh_token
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
            detail="Invalid username or password"
        )
    
    access_token_expires = timedelta(minutes=settings.access_token_expire_minutes)
    access_token = create_access_token(
        data={"sub": credentials.username}, 
        expires_delta=access_token_expires
    )
    
    return {
        "access_token": access_token,
        "token_type": "bearer",
        "expires_in": settings.access_token_expire_minutes * 60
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
        data={"sub": user_data["username"]}, 
        expires_delta=access_token_expires
    )
    
    return {
        "access_token": new_access_token,
        "token_type": "bearer",
        "expires_in": settings.access_token_expire_minutes * 60
    }


@router.post("/verify")
async def verify_token_endpoint(current_user: dict = Depends(verify_token)):
    """
    Verify if the provided token is valid.
    """
    return {
        "valid": True,
        "username": current_user["username"],
        "message": "Token is valid"
    }
